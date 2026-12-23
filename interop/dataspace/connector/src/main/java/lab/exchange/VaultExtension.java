// SPDX-License-Identifier: MPL-2.0
package lab.exchange;

import org.eclipse.edc.runtime.metamodel.annotation.Provider;
import org.eclipse.edc.spi.EdcException;
import org.eclipse.edc.spi.result.Result;
import org.eclipse.edc.spi.security.Vault;
import org.eclipse.edc.spi.system.ServiceExtension;
import org.eclipse.edc.spi.system.ServiceExtensionContext;

import java.io.IOException;
import java.nio.ByteBuffer;
import java.nio.channels.FileChannel;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.nio.file.StandardOpenOption;
import java.nio.file.attribute.PosixFilePermissions;
import java.util.Base64;
import java.util.HashMap;
import java.util.Map;
import java.util.Set;

/**
 * A vault for the lab. A connector in use has a vault product in this place.
 *
 * <p>EDC keeps the address and the token of a transfer in the vault and everything else about
 * it in the database. With {@code lab.vault.file} those addresses are kept in that file, so
 * they are there after a restart like the contracts. All other secrets are read from their
 * own files at each start and never written.
 */
public class VaultExtension implements ServiceExtension {

    @Provider
    public Vault vault(ServiceExtensionContext context) {
        var file = context.getSetting("lab.vault.file", null);
        return new Kept(file == null ? null : Path.of(file));
    }

    static final class Kept implements Vault {
        private static final String ADDRESS = "edr--";
        private final Map<String, String> secrets = new HashMap<>();
        private final Path file;

        Kept(Path file) {
            this.file = file;
            if (file == null || !Files.exists(file, LinkOption.NOFOLLOW_LINKS)) {
                return;
            }
            try {
                for (var line : Files.readAllLines(file, StandardCharsets.US_ASCII)) {
                    var parts = line.split(" ", -1);
                    if (parts.length != 2) {
                        throw new IOException();
                    }
                    secrets.put(text(parts[0]), text(parts[1]));
                }
            } catch (IOException | RuntimeException e) {
                // Going on without it would quietly lose access that was agreed.
                throw new EdcException("vault file unreadable");
            }
        }

        private static String text(String code) {
            return new String(Base64.getDecoder().decode(code), StandardCharsets.UTF_8);
        }

        private static String code(String text) {
            return Base64.getEncoder().encodeToString(text.getBytes(StandardCharsets.UTF_8));
        }

        @Override
        public synchronized String resolveSecret(String key) {
            return secrets.get(key);
        }

        @Override
        public synchronized Result<Void> storeSecret(String key, String value) {
            return change(key, value);
        }

        @Override
        public synchronized Result<Void> deleteSecret(String key) {
            return secrets.containsKey(key) ? change(key, null) : Result.failure("Secret not found");
        }

        // One connector has one participant here, so partitions make no difference.
        @Override
        public String resolveSecret(String partition, String key) {
            return resolveSecret(key);
        }

        @Override
        public Result<Void> storeSecret(String partition, String key, String value) {
            return storeSecret(key, value);
        }

        @Override
        public Result<Void> deleteSecret(String partition, String key) {
            return deleteSecret(key);
        }

        private Result<Void> change(String key, String value) {
            var before = secrets.get(key);
            put(key, value);
            if (file == null || !key.startsWith(ADDRESS)) {
                return Result.success();
            }
            try {
                write();
                return Result.success();
            } catch (IOException | RuntimeException e) {
                put(key, before);
                return Result.failure("vault file not written");
            }
        }

        private void put(String key, String value) {
            if (value == null) {
                secrets.remove(key);
            } else {
                secrets.put(key, value);
            }
        }

        /** The file is the old one or the new one, never half of it. */
        private void write() throws IOException {
            var all = new StringBuilder();
            secrets.forEach((k, v) -> {
                if (k.startsWith(ADDRESS)) {
                    all.append(code(k)).append(' ').append(code(v)).append('\n');
                }
            });
            var next = file.resolveSibling(file.getFileName() + ".new");
            Files.deleteIfExists(next);
            var mine = PosixFilePermissions.asFileAttribute(PosixFilePermissions.fromString("rw-------"));
            try (var out = FileChannel.open(next,
                    Set.of(StandardOpenOption.CREATE_NEW, StandardOpenOption.WRITE), mine)) {
                var bytes = ByteBuffer.wrap(all.toString().getBytes(StandardCharsets.US_ASCII));
                while (bytes.hasRemaining()) {
                    out.write(bytes);
                }
                out.force(true);
            }
            Files.move(next, file, StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING);
        }
    }
}
