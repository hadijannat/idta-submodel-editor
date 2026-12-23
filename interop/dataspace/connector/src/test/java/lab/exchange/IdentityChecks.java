// SPDX-License-Identifier: MPL-2.0
package lab.exchange;

import com.nimbusds.jose.JWSAlgorithm;
import com.nimbusds.jose.JWSHeader;
import com.nimbusds.jose.crypto.RSASSASigner;
import com.nimbusds.jose.jwk.RSAKey;
import com.nimbusds.jwt.JWTClaimsSet;
import com.nimbusds.jwt.SignedJWT;
import org.eclipse.edc.policy.model.Action;
import org.eclipse.edc.policy.model.AtomicConstraint;
import org.eclipse.edc.policy.model.LiteralExpression;
import org.eclipse.edc.policy.model.Operator;
import org.eclipse.edc.policy.model.Permission;
import org.eclipse.edc.policy.model.Policy;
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

    private static AtomicConstraint limit(String left, Operator op, Object right) {
        return AtomicConstraint.Builder.newInstance().leftExpression(new LiteralExpression(left))
                .operator(op).rightExpression(new LiteralExpression(right)).build();
    }

    private static boolean exact(AtomicConstraint... limits) {
        var rule = Permission.Builder.newInstance()
                .action(Action.Builder.newInstance().type("http://www.w3.org/ns/odrl/2/use").build());
        for (var l : limits) rule.constraint(l);
        return LabExtension.exactBuyerPolicy(Policy.Builder.newInstance().permission(rule.build()).build());
    }

    private static void ends() {
        String at = "2027-01-31T12:00:00Z";
        var end = Instant.parse(at);
        check(LabExtension.within(at, end), "the last second counts");
        check(!LabExtension.within(at, end.plusNanos(1)), "after the end");
        for (Object other : new Object[]{"2027-01-31T12:00:00.000Z", "2027-01-31T13:00:00+01:00", "2027-01-31",
                "2027-01-31T12:00Z", "+12027-01-31T12:00:00Z", "", null, 1801396800}) {
            check(!LabExtension.within(other, end.minusSeconds(60)), "not one exact time: " + other);
        }

        var who = limit("urn:studio:recipient", Operator.EQ, "buyer");
        var until = limit("http://www.w3.org/ns/odrl/2/dateTime", Operator.LEQ, at);
        check(exact(who) && exact(who, until), "the two known rules");
        check(!exact(until) && !exact(until, who) && !exact() && !exact(who, until, until), "other forms");
        check(!exact(who, who), "no end");
        check(!exact(who, limit("http://www.w3.org/ns/odrl/2/dateTime", Operator.GEQ, at)), "a beginning");
        check(!exact(who, limit("http://www.w3.org/ns/odrl/2/purpose", Operator.LEQ, at)), "a purpose");
        check(!exact(limit("urn:studio:recipient", Operator.EQ, "denied"), until), "another recipient");

        long now = Instant.now().getEpochSecond();
        check(!PullExtension.Controller.over(null), "no end in the address");
        check(!PullExtension.Controller.over(String.valueOf(now + 60)), "before the end");
        check(PullExtension.Controller.over(String.valueOf(now - 1)), "download after the end");
    }

    private static void vault() throws Exception {
        var dir = Files.createTempDirectory("vault");
        var file = dir.resolve("vault");
        var one = new VaultExtension.Kept(file);
        check(one.storeSecret("private-key", "secret").succeeded() && !Files.exists(file), "keys stay in memory");
        check(one.storeSecret("p", "edr--1", "a\nb").succeeded(), "address stored");
        check(one.storeSecret("edr--2", "c").succeeded(), "second address");
        check(one.deleteSecret("p", "edr--2").succeeded() && one.deleteSecret("edr--2").failed(), "deleted once");
        check("rw-------".equals(java.nio.file.attribute.PosixFilePermissions.toString(
                Files.getPosixFilePermissions(file))), "owner only");
        var two = new VaultExtension.Kept(file);
        check("a\nb".equals(two.resolveSecret("edr--1")), "address kept");
        check(two.resolveSecret("private-key") == null && two.resolveSecret("p", "edr--2") == null, "nothing else kept");
        Files.writeString(file, "nonsense");
        try {
            new VaultExtension.Kept(file);
            check(false, "damaged file accepted");
        } catch (org.eclipse.edc.spi.EdcException expected) {
            check(true, "damaged file");
        }
        var memory = new VaultExtension.Kept(null);
        check(memory.storeSecret("edr--1", "x").succeeded() && "x".equals(memory.resolveSecret("edr--1")), "memory");
        Files.delete(file);
        Files.delete(dir);
        check(one.storeSecret("edr--3", "x").failed() && one.resolveSecret("edr--3") == null, "unwritten is refused");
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
        var publicKey = root.resolve("supplier").resolve("buyer.public.json");
        var bp = new BuyerProof(publicKey, Instant.now().minusSeconds(60));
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

        // The connector was started again and no longer knows which ones were used.
        check(!new BuyerProof(publicKey).accept(good, tok, "r1", "p1"), "proof from before the start");
        check(!new BuyerProof(publicKey, now.minusSeconds(2)).accept(good, tok, "r1", "p1"), "clock ahead");
        check(new BuyerProof(publicKey, now.minusSeconds(5)).accept(good, tok, "r1", "p1"), "fresh after a start");

        vault();
        ends();
        System.out.println(count);
    }
}
