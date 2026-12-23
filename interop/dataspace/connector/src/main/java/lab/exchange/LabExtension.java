// SPDX-License-Identifier: MPL-2.0
package lab.exchange;

import org.eclipse.edc.spi.EdcException;
import org.eclipse.edc.spi.security.Vault;
import java.io.ByteArrayInputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.security.KeyFactory;
import java.security.cert.CertificateFactory;
import java.security.cert.X509Certificate;
import java.security.spec.PKCS8EncodedKeySpec;
import java.util.Base64;
import org.eclipse.edc.connector.controlplane.catalog.spi.policy.CatalogPolicyContext;
import org.eclipse.edc.connector.controlplane.contract.spi.policy.ContractNegotiationPolicyContext;
import org.eclipse.edc.connector.controlplane.contract.spi.policy.TransferProcessPolicyContext;
import org.eclipse.edc.participant.spi.ParticipantAgent;
import org.eclipse.edc.participant.spi.ParticipantAgentPolicyContext;
import org.eclipse.edc.policy.engine.spi.PolicyEngine;
import org.eclipse.edc.policy.engine.spi.RuleBindingRegistry;
import org.eclipse.edc.policy.model.AtomicConstraint;
import org.eclipse.edc.policy.model.LiteralExpression;
import org.eclipse.edc.policy.model.Policy;
import org.eclipse.edc.policy.model.Operator;
import org.eclipse.edc.policy.model.Permission;
import org.eclipse.edc.protocol.spi.DefaultParticipantIdExtractionFunction;
import org.eclipse.edc.runtime.metamodel.annotation.Extension;
import org.eclipse.edc.runtime.metamodel.annotation.Inject;
import org.eclipse.edc.runtime.metamodel.annotation.Provider;
import org.eclipse.edc.runtime.metamodel.annotation.Provides;
import org.eclipse.edc.spi.iam.AudienceResolver;
import org.eclipse.edc.spi.iam.IdentityService;
import org.eclipse.edc.spi.result.Result;
import org.eclipse.edc.spi.system.ServiceExtension;
import org.eclipse.edc.spi.system.ServiceExtensionContext;

import java.net.URI;
import java.nio.file.Path;
import java.time.Instant;
import java.util.Set;

@Provides(IdentityService.class)
@Extension(value = LabExtension.NAME)
public class LabExtension implements ServiceExtension {

    public static final String NAME = "Lab Exchange";
    static final String RECIPIENT = "urn:studio:recipient";
    static final String BUYER = "buyer";
    static final String DATE_TIME = "http://www.w3.org/ns/odrl/2/dateTime";
    static final String ODRL_USE = "http://www.w3.org/ns/odrl/2/use";
    private static final Set<String> HOSTS = Set.of("supplier", "buyer", "denied");

    @Inject
    private Vault vault;

    private void loadTransferKeys() {
        try {
            String keyPem = Files.readString(Path.of("/keys/transfer-key.pem"), StandardCharsets.US_ASCII);
            String certPem = Files.readString(Path.of("/keys/transfer-cert.pem"), StandardCharsets.US_ASCII);
            X509Certificate cert = (X509Certificate) CertificateFactory.getInstance("X.509")
                    .generateCertificate(new ByteArrayInputStream(certPem.getBytes(StandardCharsets.US_ASCII)));
            cert.checkValidity();
            String b64 = keyPem.replace("-----BEGIN PRIVATE KEY-----", "")
                    .replace("-----END PRIVATE KEY-----", "").replaceAll("\\s", "");
            if (!keyPem.contains("-----BEGIN PRIVATE KEY-----") || b64.isEmpty()) {
                throw new EdcException("transfer keys invalid");
            }
            String alg = cert.getPublicKey().getAlgorithm();
            var pk = KeyFactory.getInstance(alg)
                    .generatePrivate(new PKCS8EncodedKeySpec(Base64.getDecoder().decode(b64)));
            String sa = "RSA".equals(alg) ? "SHA256withRSA" : "EC".equals(alg) ? "SHA256withECDSA" : null;
            if (sa == null) {
                throw new EdcException("transfer keys invalid");
            }
            byte[] probe = new byte[32];
            new java.security.SecureRandom().nextBytes(probe);
            var s = java.security.Signature.getInstance(sa);
            s.initSign(pk);
            s.update(probe);
            byte[] sig = s.sign();
            var v = java.security.Signature.getInstance(sa);
            v.initVerify(cert.getPublicKey());
            v.update(probe);
            if (!v.verify(sig)) {
                throw new EdcException("transfer keys mismatch");
            }
            if (vault.storeSecret("private-key", keyPem).failed()
                    || vault.storeSecret("public-key", certPem).failed()) {
                vault.deleteSecret("private-key");
                throw new EdcException("transfer keys unavailable");
            }
        } catch (EdcException e) {
            throw e;
        } catch (Exception e) {
            throw new EdcException("transfer keys unavailable");
        }
    }

    @Inject
    private PolicyEngine policyEngine;
    @Inject
    private RuleBindingRegistry ruleBindingRegistry;

    @Override
    public String name() {
        return NAME;
    }

    @Override
    public void initialize(ServiceExtensionContext context) {
        loadTransferKeys();
        context.registerService(IdentityService.class,
                new LabIdentity(context.getSetting("edc.participant.id", ""), Path.of("/keys")));
        if ("supplier".equals(context.getSetting("edc.participant.id", ""))) {
            register(CatalogPolicyContext.class, CatalogPolicyContext.CATALOG_SCOPE);
            register(ContractNegotiationPolicyContext.class, ContractNegotiationPolicyContext.NEGOTIATION_SCOPE);
            register(TransferProcessPolicyContext.class, TransferProcessPolicyContext.TRANSFER_SCOPE);
        }
    }

    private <C extends ParticipantAgentPolicyContext> void register(Class<C> type, String scope) {
        ruleBindingRegistry.bind(ODRL_USE, scope);
        // Pre-validation sees the original policy, before EDC filters unbound actions.
        policyEngine.registerPreValidator(type, (Policy policy, C ctx) ->
                exactBuyerPolicy(policy) && ctx.participantAgent() != null
                        && BUYER.equals(ctx.participantAgent().getIdentity()));
        ruleBindingRegistry.bind(RECIPIENT, scope);
        policyEngine.registerFunction(type, Permission.class, RECIPIENT,
                (Operator op, Object right, Permission rule, C ctx) -> {
                    if (op != Operator.EQ || !BUYER.equals(right) || ctx == null) {
                        return false;
                    }
                    ParticipantAgent agent = ctx.participantAgent();
                    return agent != null && BUYER.equals(agent.getIdentity());
                });
        ruleBindingRegistry.bind(DATE_TIME, scope);
        policyEngine.registerFunction(type, Permission.class, DATE_TIME,
                (Operator op, Object right, Permission rule, C ctx) ->
                        op == Operator.LEQ && within(right, Instant.now()));
    }

    /** Whether an exact UTC time to the second, such as 2027-01-31T12:00:00Z, is not over. */
    static boolean within(Object end, Instant now) {
        try {
            var at = Instant.parse((String) end);
            // Only the one form the supplier writes, so both sides mean the same moment.
            return at.toString().equals(end) && ((String) end).length() == 20 && !now.isAfter(at);
        } catch (RuntimeException e) {
            return false;
        }
    }

    static boolean exactBuyerPolicy(Policy p) {
        if (p == null || p.getPermissions().size() != 1
                || !p.getProhibitions().isEmpty() || !p.getObligations().isEmpty()) {
            return false;
        }
        var perm = p.getPermissions().get(0);
        if (perm.getAction() == null || !ODRL_USE.equals(perm.getAction().getType())
                || !perm.getDuties().isEmpty()
                || perm.getConstraints().isEmpty() || perm.getConstraints().size() > 2) {
            return false;
        }
        // A second condition may only shorten the access. Its value is evaluated as a constraint.
        if (perm.getConstraints().size() == 2
                && !(perm.getConstraints().get(1) instanceof AtomicConstraint end
                && end.getLeftExpression() instanceof LiteralExpression name && DATE_TIME.equals(name.asString())
                && end.getOperator() == Operator.LEQ)) {
            return false;
        }
        return perm.getConstraints().get(0) instanceof AtomicConstraint ac
                && ac.getLeftExpression() instanceof LiteralExpression l && RECIPIENT.equals(l.asString())
                && ac.getOperator() == Operator.EQ
                && ac.getRightExpression() instanceof LiteralExpression r && BUYER.equals(r.getValue());
    }

    @Provider(isDefault = true)
    public DefaultParticipantIdExtractionFunction defaultParticipantIdExtractionFunction() {
        return token -> {
            Object v = token == null ? null : token.getClaim("client_id");
            return v instanceof String s && !s.isBlank() ? s : null;
        };
    }

    @Provider
    public AudienceResolver audienceResolver() {
        return msg -> {
            try {
                String addr = msg == null ? null : msg.getCounterPartyAddress();
                if (addr == null) {
                    return Result.failure("denied");
                }
                URI u = new URI(addr);
                String path = u.getPath();
                boolean ok = u.isAbsolute()
                        && "http".equals(u.getScheme())
                        && u.getRawUserInfo() == null
                        && u.getRawQuery() == null
                        && u.getRawFragment() == null
                        && u.getHost() != null && HOSTS.contains(u.getHost())
                        && u.getPort() == 8184
                        && path != null
                        && (path.equals("/protocol") || (path.startsWith("/protocol/") && !path.contains("..")));
                return ok ? Result.success(u.getHost()) : Result.failure("denied");
            } catch (Exception e) {
                return Result.failure("denied");
            }
        };
    }
}
