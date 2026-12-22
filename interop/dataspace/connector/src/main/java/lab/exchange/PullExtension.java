// SPDX-License-Identifier: MPL-2.0
package lab.exchange;

import jakarta.ws.rs.GET;
import jakarta.ws.rs.Path;
import jakarta.ws.rs.container.ContainerRequestContext;
import jakarta.ws.rs.core.Context;
import jakarta.ws.rs.core.HttpHeaders;
import jakarta.ws.rs.core.Response;
import org.eclipse.edc.connector.dataplane.spi.Endpoint;
import org.eclipse.edc.connector.dataplane.spi.iam.DataPlaneAuthorizationService;
import org.eclipse.edc.connector.dataplane.spi.iam.PublicEndpointGeneratorService;
import org.eclipse.edc.runtime.metamodel.annotation.Inject;
import org.eclipse.edc.spi.system.ServiceExtension;
import org.eclipse.edc.spi.system.ServiceExtensionContext;
import org.eclipse.edc.web.spi.WebService;
import org.eclipse.edc.web.spi.configuration.PortMapping;
import org.eclipse.edc.web.spi.configuration.PortMappingRegistry;

import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.attribute.BasicFileAttributes;
import java.security.MessageDigest;
import java.util.HexFormat;
import java.util.regex.Pattern;

import static java.util.Collections.emptyMap;
import static org.eclipse.edc.spi.constants.CoreConstants.EDC_NAMESPACE;

public class PullExtension implements ServiceExtension {
    private static final String CTX = "public";
    private static final String URL = "http://supplier:8185/public";

    @Inject private DataPlaneAuthorizationService authorizationService;
    @Inject private PublicEndpointGeneratorService generatorService;
    @Inject private PortMappingRegistry portMappingRegistry;
    @Inject private WebService webService;

    @Override
    public void initialize(ServiceExtensionContext context) {
        portMappingRegistry.register(new PortMapping(CTX, 8185, "/public"));
        generatorService.addGeneratorFunction("HttpData", a -> Endpoint.url(URL));
        webService.registerResource(CTX, new Controller(authorizationService,
                new BuyerProof(java.nio.file.Path.of("/keys/buyer.public.json"))));
    }

    @Path("{any:.*}")
    public static class Controller {
        private static final Pattern SRC = Pattern.compile(
                "^http://repository/revisions/([0-9a-f]{64})/([0-9a-f]{64})(?:/([0-9]{1,12}))?$");
        private static final int MAX = 32 * 1024 * 1024;
        private static final java.nio.file.Path ROOT = java.nio.file.Path.of("/exchange");
        private final DataPlaneAuthorizationService auth;
        private final BuyerProof proofs;

        Controller(DataPlaneAuthorizationService auth, BuyerProof proofs) {
            this.auth = auth;
            this.proofs = proofs;
        }

        @GET
        public Response get(@Context ContainerRequestContext req) {
            var token = req.getHeaderString(HttpHeaders.AUTHORIZATION);
            if (token == null || token.isBlank()) {
                return reject(401);
            }
            try {
                var res = auth.authorize(token, emptyMap());
                if (res.failed() || res.getContent() == null) {
                    return deny();
                }
                var src = res.getContent().getStringProperty(EDC_NAMESPACE + "baseUrl");
                var m = src == null ? null : SRC.matcher(src);
                if (m == null || !m.matches()) {
                    return deny();
                }
                var rev = m.group(1);
                var prod = m.group(2);
                if (over(m.group(3))) {
                    return deny();
                }
                var proof = req.getHeaderString("X-Buyer-Proof");
                if (proof == null || !proofs.accept(proof, token, rev, prod)) {
                    return deny();
                }
                var dir = ROOT.resolve(rev);
                var file = dir.resolve(prod + ".aasx");
                if (!live(dir, prod)) {
                    return deny();
                }
                var attrs = Files.readAttributes(file, BasicFileAttributes.class, LinkOption.NOFOLLOW_LINKS);
                if (!attrs.isRegularFile() || attrs.size() > MAX) {
                    return deny();
                }
                byte[] data;
                try (var in = Files.newInputStream(file, LinkOption.NOFOLLOW_LINKS)) {
                    data = in.readNBytes(MAX + 1);
                }
                if (data.length > MAX || !live(dir, prod)) {
                    return deny();
                }
                var hash = HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(data));
                if (!MessageDigest.isEqual(hash.getBytes(), prod.getBytes()) || !live(dir, prod)) {
                    return deny();
                }
                return Response.ok(data)
                        .header(HttpHeaders.CONTENT_LENGTH, Integer.toString(data.length))
                        .type("application/octet-stream")
                        .header("Cache-Control", "no-store")
                        .header("X-Content-Type-Options", "nosniff")
                        .build();
            } catch (Exception e) {
                return deny();
            }
        }

        /** The approved terms may name a last second. Access that was granted before ends too. */
        static boolean over(String end) {
            return end != null
                    && java.time.Instant.now().isAfter(java.time.Instant.ofEpochSecond(Long.parseLong(end)));
        }

        private static boolean live(java.nio.file.Path dir, String prod) {
            try {
                if (!Files.readAttributes(dir, BasicFileAttributes.class, LinkOption.NOFOLLOW_LINKS).isDirectory()
                        || !gone(dir.resolve("withdrawn"))) {
                    return false;
                }
                var mk = dir.resolve("enabled");
                var a = Files.readAttributes(mk, BasicFileAttributes.class, LinkOption.NOFOLLOW_LINKS);
                if (!a.isRegularFile() || a.size() != 64) {
                    return false;
                }
                byte[] v;
                try (var in = Files.newInputStream(mk, LinkOption.NOFOLLOW_LINKS)) {
                    v = in.readNBytes(65);
                }
                return MessageDigest.isEqual(v, prod.getBytes(java.nio.charset.StandardCharsets.US_ASCII))
                        && gone(dir.resolve("withdrawn"));
            } catch (Exception e) {
                return false;
            }
        }

        // true only if definitely absent; any entry or error = withdrawn/ambiguous
        private static boolean gone(java.nio.file.Path p) throws java.io.IOException {
            try {
                Files.readAttributes(p, BasicFileAttributes.class, LinkOption.NOFOLLOW_LINKS);
                return false;
            } catch (java.nio.file.NoSuchFileException e) {
                return true;
            }
        }

        private static Response deny() {
            return reject(403);
        }

        private static Response reject(int status) {
            return Response.status(status)
                    .entity("denied\n")
                    .type("text/plain; charset=UTF-8")
                    .header("Cache-Control", "no-store")
                    .header("Pragma", "no-cache")
                    .header("X-Content-Type-Options", "nosniff")
                    .build();
        }
    }
}
