from __future__ import annotations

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


def service(name: str) -> dict:
    return {"apiVersion": "v1", "kind": "Service", "metadata": {"name": name}}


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
            self.module.hosts("jdbc:postgresql://db:5432/edc and http://a.example.com/x,redis://cache"),
            ["db", "a.example.com", "cache"],
        )
        self.assertEqual(self.module.hosts("urn:connector:edc-control-plane"), [])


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
        self.assertIn("REGISTRY_URL = http://registry:4002", errors[0])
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
            service("prod-registry"),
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
        self.assertTrue(any(error.startswith("ConfigMap prod-config, C ") for error in errors))
        self.assertTrue(any(error.startswith("ConfigMap prod-config, D ") for error in errors))
        self.assertEqual(external, {"registry.example.com"})

    def test_host_that_is_no_service_of_the_manifests_is_listed(self) -> None:
        errors, external, _ = self.check(
            [
                service("prod-server"),
                config_map("prod-config", {"REDIS_URL": "redis://redis:6379", "LOCAL": "http://0.0.0.0:8200"}),
            ]
        )
        self.assertEqual(errors, [])
        self.assertEqual(external, {"redis"})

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
                        {"name": "D", "valueFrom": {"secretKeyRef": {"name": "prod-secrets", "key": "OTHER"}}},
                        {"name": "E", "valueFrom": {"secretKeyRef": {"name": "prod-secrets", "key": "KEY"}}},
                        {
                            "name": "F",
                            "valueFrom": {"secretKeyRef": {"name": "prod-secrets", "key": "X", "optional": True}},
                        },
                    ],
                ),
            ]
        )
        self.assertEqual(len(errors), 3)
        self.assertTrue(any("ConfigMap prod-config/B" in error for error in errors))
        self.assertTrue(any("ConfigMap other-config/A" in error for error in errors))
        self.assertTrue(any("Secret prod-secrets/OTHER" in error for error in errors))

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
        self.assertTrue(any("command http://registry:4002" in error for error in errors))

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


if __name__ == "__main__":
    unittest.main()
