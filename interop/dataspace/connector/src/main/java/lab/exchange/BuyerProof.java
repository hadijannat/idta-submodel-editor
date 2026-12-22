// SPDX-License-Identifier: MPL-2.0
package lab.exchange;

import com.nimbusds.jose.JWSAlgorithm;
import com.nimbusds.jose.JWSHeader;
import com.nimbusds.jose.crypto.RSASSAVerifier;
import com.nimbusds.jose.jwk.RSAKey;
import com.nimbusds.jwt.JWTClaimsSet;
import com.nimbusds.jwt.SignedJWT;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.security.interfaces.RSAPublicKey;
import java.time.Duration;
import java.time.Instant;
import java.util.HexFormat;
import java.util.List;
import java.util.concurrent.ConcurrentHashMap;

public final class BuyerProof {
    private static final String BUYER = "buyer";
    private static final String AUD = "http://supplier:8185/public";
    private static final Duration SKEW = Duration.ofSeconds(3);
    private static final Duration MAX_LIFETIME = Duration.ofSeconds(30);
    private static final int MAX_JTI = 100_000;

    private final RSAPublicKey key;
    private final Instant earliest;
    private final ConcurrentHashMap<String, Instant> seen = new ConcurrentHashMap<>();

    public BuyerProof(Path buyerPublicJwk) {
        this(buyerPublicJwk, Instant.now());
    }

    /**
     * Which proofs were used is known only since {@code start}. An older one may have been
     * used before that, so none is accepted. The buyer's clock may be a little ahead.
     */
    BuyerProof(Path buyerPublicJwk, Instant start) {
        this.earliest = start.plus(SKEW);
        try {
            RSAKey jwk = RSAKey.parse(Files.readString(buyerPublicJwk, StandardCharsets.UTF_8));
            this.key = jwk.toPublicJWK().toRSAPublicKey();
        } catch (Exception e) {
            throw new IllegalStateException("Invalid buyer key");
        }
    }

    public boolean accept(String proof, String token, String revision, String product) {
        try {
            if (proof == null || token == null || revision == null || product == null) return false;
            SignedJWT jwt = SignedJWT.parse(proof);
            JWSHeader h = jwt.getHeader();
            if (!JWSAlgorithm.RS256.equals(h.getAlgorithm()) || h.getJWK() != null
                    || h.getJWKURL() != null || h.getX509CertURL() != null
                    || h.getX509CertChain() != null || h.getCustomParam("crit") != null) return false;
            if (!jwt.verify(new RSASSAVerifier(key))) return false;

            JWTClaimsSet c = jwt.getJWTClaimsSet();
            List<String> aud = c.getAudience();
            if (!BUYER.equals(c.getIssuer()) || !BUYER.equals(c.getSubject())
                    || aud == null || aud.size() != 1 || !AUD.equals(aud.get(0))) return false;

            String ath = HexFormat.of().formatHex(
                    MessageDigest.getInstance("SHA-256").digest(token.getBytes(StandardCharsets.UTF_8)));
            if (!ath.equals(c.getStringClaim("ath"))
                    || !"GET".equals(c.getStringClaim("htm"))
                    || !AUD.equals(c.getStringClaim("htu"))
                    || !revision.equals(c.getStringClaim("revision"))
                    || !product.equals(c.getStringClaim("product"))) return false;

            Instant now = Instant.now();
            if (c.getIssueTime() == null || c.getExpirationTime() == null) return false;
            Instant iat = c.getIssueTime().toInstant();
            Instant exp = c.getExpirationTime().toInstant();
            if (!iat.isAfter(earliest)) return false;
            if (iat.isAfter(now.plus(SKEW)) || !exp.isAfter(now) || !exp.isAfter(iat)
                    || Duration.between(iat, exp).compareTo(MAX_LIFETIME) > 0) return false;

            String jti = c.getJWTID();
            if (jti == null || jti.isBlank() || jti.length() > 256) return false;

            seen.entrySet().removeIf(e -> !e.getValue().isAfter(now));
            if (seen.size() >= MAX_JTI) return false;
            return seen.putIfAbsent(jti, exp.plus(SKEW)) == null;
        } catch (Exception e) {
            return false;
        }
    }
}
