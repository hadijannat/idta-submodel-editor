/*
 * SPDX-License-Identifier: MPL-2.0
 *
 * Isolated lab identity service. Not for production use.
 */
package lab.exchange;

import com.nimbusds.jose.JOSEObjectType;
import com.nimbusds.jose.JWSAlgorithm;
import com.nimbusds.jose.JWSHeader;
import com.nimbusds.jose.crypto.RSASSASigner;
import com.nimbusds.jose.crypto.RSASSAVerifier;
import com.nimbusds.jose.jwk.RSAKey;
import com.nimbusds.jwt.JWTClaimsSet;
import com.nimbusds.jwt.SignedJWT;
import org.eclipse.edc.spi.iam.ClaimToken;
import org.eclipse.edc.spi.iam.IdentityService;
import org.eclipse.edc.spi.iam.TokenParameters;
import org.eclipse.edc.spi.iam.TokenRepresentation;
import org.eclipse.edc.spi.iam.VerificationContext;
import org.eclipse.edc.spi.result.Result;

import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.time.Instant;
import java.util.Date;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;

public class LabIdentity implements IdentityService {
    private static final List<String> PEERS = List.of("supplier", "buyer", "denied");
    private static final Duration LIFETIME = Duration.ofSeconds(60);
    private static final Duration SKEW = Duration.ofSeconds(5);
    private static final String FAIL = "Unauthorized";
    private static final int MAX_JTI = 100_000;

    private final String id;
    private final RSAKey privateKey;
    private final Map<String, RSAKey> peerKeys = new ConcurrentHashMap<>();
    private final Map<String, Instant> seenJti = new ConcurrentHashMap<>();

    public LabIdentity(String id, Path dir) {
        if (id == null || !PEERS.contains(id)) {
            throw new IllegalArgumentException("Invalid participant");
        }
        this.id = id;
        try {
            var own = RSAKey.parse(Files.readString(dir.resolve("private.json")));
            if (!own.isPrivate()) {
                throw new IllegalStateException("Invalid key material");
            }
            this.privateKey = own;
            for (var peer : PEERS) {
                var pub = RSAKey.parse(Files.readString(dir.resolve(peer + ".public.json")));
                if (pub.isPrivate()) {
                    throw new IllegalStateException("Invalid key material");
                }
                peerKeys.put(peer, pub);
            }
        } catch (IllegalStateException e) {
            throw e;
        } catch (Exception e) {
            throw new IllegalStateException("Key loading failed");
        }
    }

    @Override
    public Result<TokenRepresentation> obtainClientCredentials(String participantContextId, TokenParameters parameters) {
        try {
            var aud = parameters == null ? null : parameters.getStringClaim("aud");
            if (aud == null || !peerKeys.containsKey(aud)) {
                return Result.failure("Token creation failed");
            }
            var now = Instant.now();
            var claims = new JWTClaimsSet.Builder()
                    .issuer(id).subject(id).audience(aud)
                    .claim("client_id", id)
                    .jwtID(UUID.randomUUID().toString())
                    .issueTime(Date.from(now))
                    .expirationTime(Date.from(now.plus(LIFETIME)))
                    .build();
            var header = new JWSHeader.Builder(JWSAlgorithm.RS256)
                    .type(JOSEObjectType.JWT).keyID(id).build();
            var jwt = new SignedJWT(header, claims);
            jwt.sign(new RSASSASigner(privateKey));
            return Result.success(TokenRepresentation.Builder.newInstance().token(jwt.serialize()).build());
        } catch (Exception e) {
            return Result.failure("Token creation failed");
        }
    }

    @Override
    public Result<ClaimToken> verifyJwtToken(String participantContextId, TokenRepresentation tokenRepresentation, VerificationContext context) {
        try {
            if (tokenRepresentation == null || tokenRepresentation.getToken() == null) {
                return Result.failure(FAIL);
            }
            var jwt = SignedJWT.parse(tokenRepresentation.getToken());
            var header = jwt.getHeader();
            if (!JWSAlgorithm.RS256.equals(header.getAlgorithm())
                    || header.getJWK() != null || header.getJWKURL() != null
                    || header.getX509CertURL() != null || header.getX509CertChain() != null) {
                return Result.failure(FAIL);
            }
            var claims = jwt.getJWTClaimsSet();
            var iss = claims.getIssuer();
            var key = iss == null ? null : peerKeys.get(iss);
            if (key == null || !iss.equals(header.getKeyID()) || !jwt.verify(new RSASSAVerifier(key))) {
                return Result.failure(FAIL);
            }
            var clientId = claims.getStringClaim("client_id");
            var aud = claims.getAudience();
            if (!iss.equals(claims.getSubject()) || !iss.equals(clientId)
                    || aud == null || aud.size() != 1 || !id.equals(aud.get(0))) {
                return Result.failure(FAIL);
            }
            var now = Instant.now();
            var exp = claims.getExpirationTime();
            var iat = claims.getIssueTime();
            if (exp == null || iat == null) {
                return Result.failure(FAIL);
            }
            var expI = exp.toInstant();
            var iatI = iat.toInstant();
            if (!expI.isAfter(iatI) || Duration.between(iatI, expI).compareTo(LIFETIME) > 0
                    || iatI.isAfter(now.plus(SKEW)) || !expI.plus(SKEW).isAfter(now)) {
                return Result.failure(FAIL);
            }
            var jti = claims.getJWTID();
            if (jti == null || jti.isBlank()) {
                return Result.failure(FAIL);
            }
            seenJti.entrySet().removeIf(e -> e.getValue().isBefore(now));
            if (seenJti.size() >= MAX_JTI) {
                return Result.failure(FAIL);
            }
            if (seenJti.putIfAbsent(iss + "|" + jti, expI.plus(SKEW)) != null) {
                return Result.failure(FAIL);
            }
            return Result.success(ClaimToken.Builder.newInstance()
                    .claim("client_id", clientId)
                    .claim("iss", iss)
                    .claim("sub", iss)
                    .build());
        } catch (Exception e) {
            return Result.failure(FAIL);
        }
    }
}
