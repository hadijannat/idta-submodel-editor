// SPDX-License-Identifier: MPL-2.0
package lab.exchange;

import com.nimbusds.jose.JWSAlgorithm;
import com.nimbusds.jose.JWSHeader;
import com.nimbusds.jose.crypto.RSASSASigner;
import com.nimbusds.jose.jwk.RSAKey;
import com.nimbusds.jwt.JWTClaimsSet;
import com.nimbusds.jwt.SignedJWT;
import org.eclipse.edc.spi.iam.TokenParameters;
import org.eclipse.edc.spi.iam.TokenRepresentation;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.time.Instant;
import java.util.Date;
import java.util.HexFormat;
import java.util.UUID;

public final class IdentityChecks {
    private static final String AUD = "http://supplier:8185/public";
    private static int count;

    private static void check(boolean ok, String name) {
        if (!ok) throw new AssertionError(name);
        count++;
    }

    private static TokenRepresentation token(LabIdentity from, String aud) {
        var p = TokenParameters.Builder.newInstance().claims("aud", aud).build();
        var r = from.obtainClientCredentials(null, p);
        if (r.failed()) throw new AssertionError("token " + aud);
        return r.getContent();
    }

    private static String proof(RSAKey k, String token, String htm, String product,
                                Instant iat, Instant exp) throws Exception {
        String ath = HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256")
                .digest(token.getBytes(StandardCharsets.UTF_8)));
        var c = new JWTClaimsSet.Builder().issuer("buyer").subject("buyer").audience(AUD)
                .claim("ath", ath).claim("htm", htm).claim("htu", AUD)
                .claim("revision", "r1").claim("product", product)
                .jwtID(UUID.randomUUID().toString())
                .issueTime(Date.from(iat)).expirationTime(Date.from(exp)).build();
        var jwt = new SignedJWT(new JWSHeader.Builder(JWSAlgorithm.RS256).keyID("buyer").build(), c);
        jwt.sign(new RSASSASigner(k));
        return jwt.serialize();
    }

    public static void main(String[] args) throws Exception {
        if (args.length != 1) throw new AssertionError("usage: <key root>");
        Path root = Path.of(args[0]);
        var supplier = new LabIdentity("supplier", root.resolve("supplier"));
        var buyer = new LabIdentity("buyer", root.resolve("buyer"));
        var denied = new LabIdentity("denied", root.resolve("denied"));

        // LabIdentity: authenticated claims
        var t = token(buyer, "supplier");
        var ok = supplier.verifyJwtToken(null, t, null);
        check(ok.succeeded(), "valid token");
        check("buyer".equals(ok.getContent().getStringClaim("client_id")), "client_id");
        check("buyer".equals(ok.getContent().getStringClaim("iss")), "iss");

        // replayed
        check(supplier.verifyJwtToken(null, t, null).failed(), "replay");

        // unrelated audience
        check(supplier.verifyJwtToken(null, token(buyer, "denied"), null).failed(), "audience");
        check(supplier.verifyJwtToken(null, token(denied, "buyer"), null).failed(), "denied aud");

        // unknown audience at creation
        var bad = TokenParameters.Builder.newInstance().claims("aud", "unknown").build();
        check(buyer.obtainClientCredentials(null, bad).failed(), "unknown aud");

        // corrupt signature
        String s = token(buyer, "supplier").getToken();
        char last = s.charAt(s.length() - 1);
        String corrupt = s.substring(0, s.length() - 1) + (last == 'A' ? 'B' : 'A');
        check(supplier.verifyJwtToken(null,
                TokenRepresentation.Builder.newInstance().token(corrupt).build(), null).failed(), "corrupt sig");

        // corrupt claim (payload swapped, signature kept)
        String[] parts = token(buyer, "supplier").getToken().split("\\.");
        String other = token(denied, "supplier").getToken().split("\\.")[1];
        String tampered = parts[0] + "." + other + "." + parts[2];
        check(supplier.verifyJwtToken(null,
                TokenRepresentation.Builder.newInstance().token(tampered).build(), null).failed(), "corrupt claim");
        check(supplier.verifyJwtToken(null,
                TokenRepresentation.Builder.newInstance().token("x.y.z").build(), null).failed(), "garbage");

        // BuyerProof
        var bp = new BuyerProof(root.resolve("supplier").resolve("buyer.public.json"));
        RSAKey buyerKey = RSAKey.parse(Files.readString(root.resolve("buyer").resolve("private.json")));
        RSAKey deniedKey = RSAKey.parse(Files.readString(root.resolve("denied").resolve("private.json")));
        String tok = token(buyer, "supplier").getToken();
        Instant now = Instant.now();
        Instant exp = now.plusSeconds(20);

        String good = proof(buyerKey, tok, "GET", "p1", now, exp);
        check(bp.accept(good, tok, "r1", "p1"), "legit proof");
        check(!bp.accept(good, tok, "r1", "p1"), "proof replay");
        check(!bp.accept(proof(deniedKey, tok, "GET", "p1", now, exp), tok, "r1", "p1"), "denied identity");
        check(!bp.accept(proof(buyerKey, tok, "GET", "p1", now, exp), tok + "x", "r1", "p1"), "token mismatch");
        check(!bp.accept(proof(buyerKey, tok, "POST", "p1", now, exp), tok, "r1", "p1"), "wrong method");
        check(!bp.accept(proof(buyerKey, tok, "GET", "p2", now, exp), tok, "r1", "p1"), "wrong product");
        check(!bp.accept(proof(buyerKey, tok, "GET", "p1", now, exp), tok, "r2", "p1"), "wrong revision");
        check(!bp.accept(proof(buyerKey, tok, "GET", "p1",
                now.minusSeconds(60), now.minusSeconds(35)), tok, "r1", "p1"), "expired");

        System.out.println(count);
    }
}
