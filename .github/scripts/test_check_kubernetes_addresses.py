from __future__ import annotations

import base64
import importlib.util
import unittest
from pathlib import Path


def load_module():
    module_path = Path(__file__).with_name("check_kubernetes_addresses.py")
    spec = importlib.util.spec_from_file_location("check_kubernetes_addresses", module_path)
    if spec is None or spec.loader is None:
        raise RuntimeError("Unable to load check_kubernetes_addresses module.")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def service(name: str, *ports: int, namespace: str = "default") -> dict:
    return {
        "apiVersion": "v1",
        "kind": "Service",
        "metadata": {"name": name, "namespace": namespace},
        "spec": {"ports": [{"port": port} for port in (ports or [4002])]},
    }


def config_map(name: str, data: dict[str, str]) -> dict:
    return {"apiVersion": "v1", "kind": "ConfigMap", "metadata": {"name": name}, "data": data}


def secret(name: str, data: dict[str, str]) -> dict:
    return {"apiVersion": "v1", "kind": "Secret", "metadata": {"name": name}, "stringData": data}


def deployment(name: str, env: list[dict], **container) -> dict:
    return {
        "apiVersion": "apps/v1",
        "kind": "Deployment",
        "metadata": {"name": name},
        "spec": {"template": {"spec": {"containers": [{"name": "main", "env": env, **container}]}}},
    }


def from_config_map(variable: str, name: str, key: str) -> dict:
    return {"name": variable, "valueFrom": {"configMapKeyRef": {"name": name, "key": key}}}


PLAIN = {"registry", "server"}


class ExpandTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.module = load_module()

    def test_fills_in_a_variable_defined_earlier(self) -> None:
        self.assertEqual(
            self.module.expand("http://$(HOST):4002/x", {"HOST": "prod-registry"}),
            "http://prod-registry:4002/x",
        )

    def test_leaves_an_unknown_variable_as_it_is(self) -> None:
        self.assertEqual(self.module.expand("http://$(HOST):1", {}), "http://$(HOST):1")
        self.assertEqual(self.module.unfilled("http://$(HOST):1", {}), ["HOST"])

    def test_an_escaped_reference_is_text(self) -> None:
        self.assertEqual(self.module.expand("echo $$(HOST)", {"HOST": "x"}), "echo $(HOST)")
        self.assertEqual(self.module.unfilled("echo $$(HOST)", {}), [])

    def test_hosts_of_addresses(self) -> None:
        self.assertEqual(
            list(
                self.module.addresses(
                    "jdbc:postgresql://db:5432/edc and http://a.example.com/x,redis://cache"
                )
            ),
            [("db", 5432), ("a.example.com", 80), ("cache", 6379)],
        )
        self.assertEqual(list(self.module.addresses("urn:connector:edc-control-plane")), [])


class CheckTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.module = load_module()

    def check(self, documents: list[dict]):
        return self.module.check(documents, PLAIN)

    def test_address_built_from_a_renamed_service_passes(self) -> None:
        errors, external, seen = self.check(
            [
                service("prod-registry"),
                service("prod-server"),
                config_map("prod-config", {"REGISTRY_HOST": "prod-registry"}),
                deployment(
                    "prod-server",
                    [
                        from_config_map("REGISTRY_HOST", "prod-config", "REGISTRY_HOST"),
                        {"name": "REGISTRY_URL", "value": "http://$(REGISTRY_HOST):4002"},
                    ],
                ),
            ]
        )
        self.assertEqual(errors, [])
        self.assertEqual(external, set())
        # The ConfigMap key, the variable read from it, and the address built from it.
        self.assertEqual(seen, 3)

    def test_address_with_the_name_before_the_prefix_fails(self) -> None:
        errors, _, _ = self.check(
            [
                service("prod-registry"),
                service("prod-server"),
                deployment("prod-server", [{"name": "REGISTRY_URL", "value": "http://registry:4002"}]),
            ]
        )
        self.assertEqual(len(errors), 1)
        self.assertIn("REGISTRY_URL", errors[0])
        self.assertIn("'registry'", errors[0])

    def test_config_map_address_with_the_name_before_the_prefix_fails(self) -> None:
        errors, _, _ = self.check(
            [
                service("prod-registry"),
                config_map(
                    "prod-config",
                    {"REGISTRY_URL": "http://registry:4002", "SERVER_HOST": "server", "MODE": "registry"},
                ),
            ]
        )
        self.assertEqual(len(errors), 2)
        self.assertTrue(any("REGISTRY_URL" in error for error in errors))
        self.assertTrue(any("SERVER_HOST" in error for error in errors))

    def test_render_without_a_prefix_passes(self) -> None:
        errors, _, _ = self.check(
            [
                service("registry"),
                service("server"),
                deployment("server", [{"name": "REGISTRY_URL", "value": "http://registry:4002"}]),
            ]
        )
        self.assertEqual(errors, [])

    def test_address_with_a_namespace_is_checked(self) -> None:
        documents = [
            {"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": "editor"}},
            service("prod-registry", namespace="editor"),
            {
                "kind": "Ingress",
                "metadata": {"name": "web"},
                "spec": {"rules": [{"host": "registry.example.com"}]},
            },
            config_map(
                "prod-config",
                {
                    "A": "http://prod-registry.editor.svc.cluster.local:4002",
                    "B": "http://prod-registry.editor:4002",
                    "C": "http://registry.editor.svc:4002",
                    "D": "http://registry.editor:4002",
                    "E": "https://registry.example.com",
                },
            ),
        ]
        errors, external, _ = self.check(documents)
        self.assertEqual(len(errors), 2)
        self.assertTrue(any(error.startswith("ConfigMap prod-config, C:") for error in errors))
        self.assertTrue(any(error.startswith("ConfigMap prod-config, D:") for error in errors))
        self.assertEqual(external, set())

    def test_host_that_is_no_service_of_the_manifests_fails(self) -> None:
        errors, external, _ = self.check(
            [
                service("prod-server"),
                config_map(
                    "prod-config", {"REDIS_URL": "redis://redis:6379", "LOCAL": "http://0.0.0.0:8200"}
                ),
            ]
        )
        self.assertEqual(len(errors), 1)
        self.assertIn("redis", errors[0])
        self.assertFalse(external)

    def test_reference_that_kubernetes_would_not_fill_in_fails(self) -> None:
        errors, _, _ = self.check(
            [
                service("prod-registry"),
                deployment(
                    "prod-server",
                    [
                        {"name": "REGISTRY_URL", "value": "http://$(REGISTRY_HOST):4002"},
                        {"name": "REGISTRY_HOST", "value": "prod-registry"},
                    ],
                ),
            ]
        )
        self.assertEqual(len(errors), 1)
        self.assertIn("$(REGISTRY_HOST) is not defined earlier", errors[0])

    def test_variable_from_env_from_counts_as_defined(self) -> None:
        errors, _, _ = self.check(
            [
                service("prod-registry"),
                config_map("prod-config", {"REGISTRY_HOST": "prod-registry"}),
                deployment(
                    "prod-server",
                    [{"name": "REGISTRY_URL", "value": "http://$(REGISTRY_HOST):4002"}],
                    envFrom=[{"configMapRef": {"name": "prod-config"}}],
                ),
            ]
        )
        self.assertEqual(errors, [])

    def test_missing_config_map_or_secret_key_fails(self) -> None:
        errors, _, _ = self.check(
            [
                config_map("prod-config", {"A": "1"}),
                secret("prod-secrets", {"KEY": "placeholder"}),
                deployment(
                    "prod-server",
                    [
                        from_config_map("B", "prod-config", "B"),
                        from_config_map("C", "other-config", "A"),
                        {
                            "name": "D",
                            "valueFrom": {"secretKeyRef": {"name": "prod-secrets", "key": "OTHER"}},
                        },
                        {"name": "E", "valueFrom": {"secretKeyRef": {"name": "prod-secrets", "key": "KEY"}}},
                        {
                            "name": "F",
                            "valueFrom": {
                                "secretKeyRef": {"name": "prod-secrets", "key": "X", "optional": True}
                            },
                        },
                    ],
                ),
            ]
        )
        self.assertEqual(len(errors), 3)
        self.assertTrue(any("ConfigMap prod-config/B" in error for error in errors))
        self.assertTrue(any("ConfigMap other-config/A" in error for error in errors))
        # A missing key of a Secret is reported by its variable, without the
        # name of the Secret or of the key.
        self.assertTrue(any(", D: reads a key of a Secret" in error for error in errors))
        for error in errors:
            self.assertNotIn("prod-secrets", error)
            self.assertNotIn("OTHER", error)

    def test_commands_require_defined_address_variables(self) -> None:
        for field in ("command", "args"):
            with self.subTest(field=field):
                args = {field: ["wait-for", "http://$(REGISTRY_HOST):4002"]}
                errors, _, _ = self.check([service("prod-registry"), deployment("server", [], **args)])
                self.assertTrue(any("$(REGISTRY_HOST) is not defined" in e and field in e for e in errors))
                quoted = {field: ["echo", "$$(REGISTRY_HOST)"]}
                errors, _, _ = self.check([deployment("server", [], **quoted)])
                self.assertFalse(errors)

    def test_address_in_a_command_is_checked(self) -> None:
        errors, _, _ = self.check(
            [
                service("prod-registry"),
                deployment(
                    "prod-server",
                    [{"name": "REGISTRY_HOST", "value": "registry"}],
                    command=["wait-for", "http://$(REGISTRY_HOST):4002"],
                ),
            ]
        )
        # The variable itself and the address in the command.
        self.assertEqual(len(errors), 2)
        self.assertTrue(any("command" in error and "registry" in error for error in errors))

    def test_cron_job_and_init_containers_are_checked(self) -> None:
        pod = {
            "initContainers": [{"name": "wait", "env": [{"name": "URL", "value": "http://registry:4002"}]}],
            "containers": [{"name": "main", "env": [{"name": "URL", "value": "http://server:4001"}]}],
        }
        cron_job = {
            "apiVersion": "batch/v1",
            "kind": "CronJob",
            "metadata": {"name": "prod-job"},
            "spec": {"jobTemplate": {"spec": {"template": {"spec": pod}}}},
        }
        errors, _, _ = self.check([service("prod-registry"), service("prod-server"), cron_job])
        self.assertEqual(len(errors), 2)


def from_secret(variable: str, name: str, key: str) -> dict:
    return {"name": variable, "valueFrom": {"secretKeyRef": {"name": name, "key": key}}}


class SecretValueTests(unittest.TestCase):
    """A value of a Secret is checked, and no message shows it."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.module = load_module()

    def check(self, documents: list[dict]):
        return self.module.check(documents, PLAIN)

    def test_host_after_a_user_and_password_is_found(self) -> None:
        self.assertEqual(
            list(
                self.module.addresses(
                    "postgresql://app:fictional-password@db:5432/edc and http://user@a.example.com/x"
                )
            ),
            [("db", 5432), ("a.example.com", 80)],
        )

    def test_wrong_address_in_a_secret_fails_without_its_value(self) -> None:
        errors, external, _ = self.check(
            [
                service("prod-registry"),
                secret("prod-secrets", {"URL": "postgresql://app:fictional-password@registry:5432/db"}),
                deployment("prod-server", [from_secret("DATABASE_URL", "prod-secrets", "URL")]),
            ]
        )
        # Check both the stored value and its use by the workload.
        self.assertEqual(len(errors), 2)
        self.assertTrue(any("DATABASE_URL" in e and "read from a Secret" in e for e in errors))
        for hidden in ("prod-secrets", "registry", "fictional-password"):
            self.assertNotIn(hidden, str(errors))
        self.assertEqual(external, set())

    def test_encoded_secret_is_checked_and_redacted_for_both_env_sources(self) -> None:
        raw = "postgresql://app:fictional-password@registry:5432/db"
        encoded = base64.b64encode(raw.encode()).decode()
        private = secret("private-source", {})
        private["data"] = {"PRIVATE_NAME": encoded, "BINARY": "/w=="}
        for source in (
            deployment("server", [from_secret("DB_URL", "private-source", "PRIVATE_NAME")]),
            deployment("server", [], envFrom=[{"secretRef": {"name": "private-source"}}]),
        ):
            with self.subTest(source=source):
                errors, external, seen = self.check([service("prod-registry"), private, source])
                self.assertEqual((len(errors), seen), (2, 2))
                self.assertFalse(external)
                for hidden in [encoded, "fictional-password", "private-source", "PRIVATE_NAME"]:
                    self.assertNotIn(hidden, str(errors))

    def test_string_data_overrides_encoded_data(self) -> None:
        private = secret("private-source", {"URL": "http://prod-registry:4002"})
        private["data"] = {"URL": base64.b64encode(b"http://registry:4002").decode()}
        errors, external, seen = self.check(
            [
                service("prod-registry"),
                private,
                deployment("server", [from_secret("URL", "private-source", "URL")]),
            ]
        )
        self.assertEqual((errors, external, seen), ([], set(), 2))

    def test_invalid_secret_encoding_fails_without_exposing_material(self) -> None:
        private = secret("private-source", {})
        private["data"] = {"PRIVATE_NAME": "invalid+encoded-value"}
        errors, external, _ = self.check([private])
        self.assertEqual(len(errors), 1)
        self.assertIn("base64", errors[0])
        for hidden in ("private-source", "PRIVATE_NAME", "invalid+encoded-value"):
            self.assertNotIn(hidden, str(errors))
        self.assertFalse(external)

    def test_value_built_from_a_secret_is_redacted_at_each_use(self) -> None:
        documents = [
            service("prod-registry"),
            secret("prod-secrets", {"TOKEN": "fictional-token"}),
        ]
        by_key = deployment(
            "prod-server",
            [
                from_secret("TOKEN", "prod-secrets", "TOKEN"),
                {"name": "URL", "value": "http://registry:4002/?token=$(TOKEN)"},
                {"name": "COPY", "value": "$(URL)"},
            ],
            args=["--url", "http://registry:4002/?token=$(TOKEN)"],
        )
        by_env_from = deployment(
            "prod-other",
            [{"name": "URL", "value": "http://registry:4002/?token=$(TOKEN)"}],
            envFrom=[{"secretRef": {"name": "prod-secrets"}}],
        )
        errors, _, _ = self.check([*documents, by_key, by_env_from])
        # URL, COPY and the argument of the first, URL of the second.
        self.assertEqual(len(errors), 4)
        for error in errors:
            self.assertNotIn("fictional-token", error)
            self.assertNotIn("http://", error)
        for field in ("URL", "COPY", "args"):
            self.assertTrue(any(field in error for error in errors))

    def test_host_in_a_secret_that_is_no_service_is_not_listed(self) -> None:
        errors, external, _ = self.check(
            [
                service("prod-server"),
                secret("prod-secrets", {"HOOK": "https://hooks.example.test/fictional-hook-token"}),
                config_map("prod-config", {"REDIS_URL": "redis://redis:6379"}),
                deployment(
                    "prod-server",
                    [
                        from_secret("HOOK", "prod-secrets", "HOOK"),
                        {"name": "NOTIFY", "value": "$(HOOK)/notify"},
                    ],
                ),
            ]
        )
        self.assertEqual(len(errors), 4)
        self.assertFalse(external)
        for hidden in ("hooks.example.test", "fictional-hook-token", "prod-secrets"):
            self.assertNotIn(hidden, str(errors))


class ServiceResolutionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.module = load_module()

    def errors(self, *documents: dict, **kwargs) -> list[str]:
        return self.module.check(list(documents), PLAIN, **kwargs)[0]

    def test_explicit_and_default_port_must_be_exposed_by_the_service(self) -> None:
        web = service("web", 80, 4002)
        web["spec"]["ports"][0]["targetPort"] = 9000
        for url in ("http://web", "http://web:4002/app", "http://WEB:80", "web:4002"):
            with self.subTest(url=url):
                self.assertFalse(self.errors(web, config_map("cfg", {"URL": url})))
        for url in (
            "https://web",
            "http://web:9000",
            "web:4999",
            "http://web:bad",
            "http://web:65536",
            "http://web:",
            "http://:80",
            "http://[oops",
        ):
            with self.subTest(url=url):
                self.assertTrue(self.errors(web, config_map("cfg", {"URL": url})))

    def test_only_exact_service_names_and_namespaces_work(self) -> None:
        svc = service("queue", 6379, namespace="shop")
        for host in ("queue.shop", "queue.shop.svc", "queue.shop.svc.cluster.local"):
            self.assertFalse(self.errors(svc, config_map("cfg", {"URL": f"redis://{host}:6379/0"})))
        for host in ("queue", "queue.other.svc", "qeue.shop", "queue.shop.svc.bogus"):
            self.assertTrue(self.errors(svc, config_map("cfg", {"URL": f"redis://{host}:6379/0"})))

    def test_absolute_service_names_do_not_use_the_pod_search_list(self) -> None:
        queue = service("queue", 6379)
        for host in ("queue.", "queue.default.", "queue.default.svc.", "queue.default.svc.cluster.local.."):
            with self.subTest(host=host):
                self.assertTrue(self.errors(queue, config_map("cfg", {"URL": f"redis://{host}:6379/0"})))
        fqdn = "queue.default.svc.cluster.local."
        self.assertFalse(self.errors(queue, config_map("cfg", {"URL": f"redis://{fqdn}:6379/0"})))
        self.assertTrue(self.errors(queue, config_map("cfg", {"URL": f"redis://{fqdn}:6380/0"})))

    def test_host_port_pair_uses_effective_values_in_either_order(self) -> None:
        db = service("db", 5432)
        for key in ("HOST", "DB_HOST", "DB_HOSTNAME"):
            port = key.split("HOST")[0] + "PORT"
            for value in ("5433", "no", "0"):
                with self.subTest(key=key, value=value):
                    self.assertTrue(self.errors(db, config_map("cfg", {key: "db", port: value})))
                    env = [{"name": key, "value": "db"}, {"name": port, "value": value}]
                    for entries in (env, env[::-1]):
                        self.assertTrue(self.errors(db, deployment("app", entries)))
            self.assertFalse(self.errors(db, config_map("cfg", {key: "db", port: "5432"})))

    def test_bare_host_port_jdbc_auth_lists_and_unrelated_text(self) -> None:
        db = service("db", 5432)
        for value in (
            "db:5432",
            "jdbc:postgresql://db:5432/shop",
            "amqp://user:pass@db:5432",
            "urn:connector:edc-control-plane",
            "http://[::1]:8000",
            "16:9 wide",
            "",
        ):
            with self.subTest(value=value):
                self.assertFalse(self.errors(db, config_map("cfg", {"VALUE": value})))
        for value in (
            "db:6543",
            "jdbc:postgresql://db:6543/shop",
            "amqp://user:private@db:6543",
            "http://localhost:8000,https://wrong:443,https://db:5432",
        ):
            with self.subTest(value=value):
                errors = self.errors(db, config_map("cfg", {"VALUE": value}))
                self.assertEqual(len(errors), 1)
                self.assertNotIn("private", str(errors))

    def test_only_explicit_external_names_are_allowed(self) -> None:
        cfg = config_map("cfg", {"URL": "https://templates.example.org"})
        self.assertTrue(self.errors(cfg))
        self.assertFalse(self.errors(cfg, external_hosts={"templates.example.org": "template source"}))
        self.assertTrue(self.errors(cfg, external_hosts={"example.org": "a different host"}))

    def test_references_and_env_from_are_namespace_local_and_respect_optional(self) -> None:
        for kind, doc in (
            ("configMap", config_map("cfg", {"A": "1"})),
            ("secret", secret("cfg", {"A": "1"})),
        ):
            doc["metadata"]["namespace"] = "elsewhere"
            for optional in (True, False):
                ref = {"name": "cfg", "optional": optional}
                env = [{"name": "VALUE", "valueFrom": {kind + "KeyRef": {**ref, "key": "A"}}}]
                app = deployment("pod", env, envFrom=[{kind + "Ref": ref}])
                errors = self.errors(doc, app)
                self.assertEqual(len(errors), 0 if optional else 2)
                if kind == "secret":
                    self.assertNotIn("cfg", str(errors))

    def test_unused_secret_and_secret_port_are_checked_without_disclosure(self) -> None:
        env = [{"name": "DB_HOST", "value": "db"}, from_secret("DB_PORT", "hidden", "PRIVATE_PORT")]
        errors = self.errors(
            service("db", 5432),
            secret("hidden", {"PRIVATE_PORT": "8765", "UNUSED": "http://missing:8888"}),
            deployment("app", env),
        )
        self.assertEqual(len(errors), 2)
        for hidden in ("8765", "8888", "missing", "hidden", "PRIVATE_PORT", "UNUSED"):
            self.assertNotIn(hidden, str(errors))

    def test_env_from_prefix_and_explicit_override_are_applied_before_checks(self) -> None:
        host = config_map("cfg", {"HOST": "db"})
        env = [{"name": "DB_PORT", "value": "9999"}]
        source = [{"configMapRef": {"name": "cfg"}, "prefix": "DB_"}]
        self.assertTrue(self.errors(service("db", 5432), host, deployment("app", env, envFrom=source)))
        env.append({"name": "DB_HOST", "value": "other"})
        self.assertFalse(
            self.errors(
                service("db", 5432), service("other", 9999), host, deployment("app", env, envFrom=source)
            )
        )

    def test_identity_placeholders_are_specific_to_their_own_keys(self):
        for key, host in self.module.SANDBOX_IDENTITY.items():
            value = "http://" + host
            self.assertFalse(self.errors(config_map("settings", {key: value})))
            self.assertTrue(self.errors(config_map("settings", {key: "http://other.invalid"})))
            self.assertTrue(self.errors(config_map("settings", {"REGISTRY_URL": value})))

    def test_secret_diagnostics_never_print_actual_metadata_or_credentials(self):
        document = secret("excluded-store", {"HIDDEN_HOST": "secret-target", "HIDDEN_PORT": "1234"})
        command = "http://$(HIDDEN_HOST):$(HIDDEN_PORT)/"
        app = deployment("editor", [], args=[command], envFrom=[{"secretRef": {"name": "excluded-store"}}])
        errors = self.errors(document, app)
        self.assertEqual(len(errors), 3)
        for hidden in ("secret-target", "1234", "HIDDEN_HOST", "HIDDEN_PORT", "excluded-store"):
            self.assertNotIn(hidden, str(errors))

    def test_service_port_and_namespace_checked_after_expansion(self):
        svc = service("dev-queue", 6379)
        cfg = config_map("cfg", {"REDIS_HOST": "dev-queue"})
        for value in ("http://$(REDIS_HOST):9999", "http://$(REDIS_HOST).other:6379"):
            app = deployment("pod", [from_config_map("REDIS_HOST", "cfg", "REDIS_HOST")], args=[value])
            self.assertEqual(len(self.errors(svc, cfg, app)), 1)

    def test_broken_key_or_reference_does_not_log_credentials(self):
        doc = deployment("api", [{"name": "SETTINGS", "value": "http://user:example@$(MISSING):9000"}])
        self.assertNotIn("example", str(self.errors(doc)))
        self.assertIn("MISSING", str(self.errors(doc)))

    def test_bad_host_value_does_not_expose_user_information(self):
        for value in ("a:private@missing", "https://a:private@missing:4999"):
            with self.subTest(value_type="url" if "://" in value else "host"):
                errors = self.errors(config_map("settings", {"EDITOR_HOST": value}))
                self.assertEqual(len(errors), 1)
                self.assertNotIn("private", str(errors))

    def test_escaped_dollar_pairs_do_not_hide_a_later_unresolved_variable(self):
        expand = self.module.expand
        self.assertEqual(expand("$$(DB)", {"DB": "name"}), "$(DB)")
        self.assertEqual(expand("$$$(DB)", {"DB": "name"}), "$name")
        self.assertEqual(expand("$$$$(DB)", {"DB": "name"}), "$$(DB)")
        self.assertEqual(self.module.unfilled("$$$(DB)", {}), ["DB"])

    def test_number_of_rejected_ports_does_not_depend_on_credentials(self):
        doc = config_map("settings", {"URL": "https://user:password@example.org:0/path"})
        errors = self.errors(doc, external_hosts={"example.org": "external API"})
        self.assertEqual(len(errors), 1)
        self.assertNotIn("password", str(errors))


if __name__ == "__main__":
    unittest.main()
