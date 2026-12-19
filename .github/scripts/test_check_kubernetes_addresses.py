from __future__ import annotations

import importlib.util
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[2]
KUBERNETES_DIR = REPOSITORY / "kubernetes"


def load_module():
    module_path = Path(__file__).with_name("check_kubernetes_addresses.py")
    spec = importlib.util.spec_from_file_location(
        "check_kubernetes_addresses", module_path
    )
    if spec is None or spec.loader is None:
        raise RuntimeError("Unable to load check_kubernetes_addresses module.")
    module = importlib.util.module_from_spec(spec)
    # dataclasses looks the module up by name while the classes are created.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def service(name: str, *ports: int, namespace: str = "shop") -> dict:
    return {
        "kind": "Service",
        "metadata": {"name": name, "namespace": namespace},
        "spec": {"ports": [{"port": port} for port in ports]},
    }


def config_map(name: str = "settings", namespace: str = "shop", **data: str) -> dict:
    return {
        "kind": "ConfigMap",
        "metadata": {"name": name, "namespace": namespace},
        "data": data,
    }


def deployment(
    *env: dict, namespace: str = "shop", args: list[str] | None = None
) -> dict:
    container = {"name": "app", "env": list(env)}
    if args is not None:
        container["args"] = args
    return {
        "kind": "Deployment",
        "metadata": {"name": "app", "namespace": namespace},
        "spec": {"template": {"spec": {"containers": [container]}}},
    }


class AddressCheckTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.module = load_module()

    def failures(
        self, *docs: dict, external_hosts: dict[str, str] | None = None
    ) -> list[str]:
        addresses, references = self.module.check(list(docs), external_hosts or {})
        return [
            f"{finding.text} -> {finding.note}"
            for finding in addresses + references
            if not finding.ok
        ]

    def found(self, *docs: dict) -> list[tuple[str, int | None]]:
        addresses, _references = self.module.collect(list(docs))
        return [(address.host, address.port) for address in addresses]

    def test_address_of_a_service_of_the_render_passes(self) -> None:
        self.assertEqual(
            self.failures(
                service("registry", 4002),
                config_map(REGISTRY_URL="http://registry:4002"),
            ),
            [],
        )

    def test_address_fails_when_the_service_got_a_prefix(self) -> None:
        failures = self.failures(
            service("prod-registry", 4002),
            config_map(REGISTRY_URL="http://registry:4002"),
        )
        self.assertEqual(
            failures,
            ["http://registry:4002 -> no Service named registry in namespace shop"],
        )

    def test_address_fails_without_any_service(self) -> None:
        failures = self.failures(config_map(REDIS_URL="redis://redis:6379"))
        self.assertEqual(
            failures, ["redis://redis:6379 -> no Service named redis in namespace shop"]
        )

    def test_address_fails_on_a_port_the_service_does_not_offer(self) -> None:
        failures = self.failures(
            service("registry", 4002, 4003), config_map(URL="http://registry:4004/api")
        )
        self.assertEqual(
            failures,
            [
                "http://registry:4004 -> Service registry has no port 4004 (it has 4002, 4003)"
            ],
        )

    def test_address_without_a_port_uses_the_port_of_its_scheme(self) -> None:
        self.assertEqual(
            self.failures(service("web", 80), config_map(URL="http://web/start")), []
        )
        self.assertEqual(
            self.failures(service("web", 80), config_map(URL="https://web/start")),
            ["https://web -> Service web has no port 443 (it has 80)"],
        )

    def test_service_of_another_namespace_needs_its_namespace_in_the_address(
        self,
    ) -> None:
        other = service("registry", 4002, namespace="other")
        self.assertEqual(
            self.failures(other, config_map(URL="http://registry:4002")),
            ["http://registry:4002 -> no Service named registry in namespace shop"],
        )
        for host in (
            "registry.other",
            "registry.other.svc",
            "registry.other.svc.cluster.local",
        ):
            self.assertEqual(
                self.failures(other, config_map(URL=f"http://{host}:4002")), [], host
            )

    def test_jdbc_address_in_a_container_setting_is_checked(self) -> None:
        setting = {
            "name": "DATASOURCE_URL",
            "value": "jdbc:postgresql://database:5432/shop",
        }
        self.assertEqual(
            self.failures(service("database", 5432), deployment(setting)), []
        )
        self.assertEqual(
            self.failures(service("prod-database", 5432), deployment(setting)),
            [
                "postgresql://database:5432 -> no Service named database in namespace shop"
            ],
        )

    def test_address_with_credentials_is_checked_by_its_host(self) -> None:
        self.assertEqual(
            self.found(config_map(URL="amqp://user:secret@queue:5672/shop")),
            [("queue", 5672)],
        )

    def test_every_address_of_a_list_is_checked(self) -> None:
        document = config_map(
            ORIGINS="http://localhost:8080,https://shop.example.com,http://missing:1"
        )
        ingress = {
            "kind": "Ingress",
            "metadata": {"name": "shop", "namespace": "shop"},
            "spec": {"rules": [{"host": "shop.example.com"}]},
        }
        self.assertEqual(
            self.failures(document, ingress),
            ["http://missing:1 -> no Service named missing in namespace shop"],
        )

    def test_host_key_is_checked_with_the_port_key_next_to_it(self) -> None:
        document = config_map(DATABASE_HOST="database", DATABASE_PORT="5432")
        self.assertEqual(self.found(document), [("database", 5432)])
        self.assertEqual(self.failures(service("database", 5432), document), [])
        self.assertEqual(
            self.failures(service("database", 5433), document),
            ["database (port 5432) -> Service database has no port 5432 (it has 5433)"],
        )

    def test_host_and_port_without_a_scheme_is_checked(self) -> None:
        setting = {"name": "BOOTSTRAP", "value": "broker:9092"}
        self.assertEqual(
            self.failures(deployment(setting)),
            ["broker:9092 -> no Service named broker in namespace shop"],
        )
        self.assertEqual(
            self.failures(deployment({"name": "LISTEN", "value": "0.0.0.0:8200"})), []
        )

    def test_address_in_a_secret_and_in_an_argument_is_checked(self) -> None:
        secret = {
            "kind": "Secret",
            "metadata": {"name": "keys", "namespace": "shop"},
            "data": {"ENCODED": "aHR0cDovL2VuY29kZWQ6MQ=="},  # http://encoded:1
            "stringData": {"PLAIN": "http://plain:2"},
        }
        self.assertEqual(
            self.found(secret, deployment(args=["--peer=http://argument:3"])),
            [("encoded", 1), ("plain", 2), ("argument", 3)],
        )

    def test_values_that_are_no_address_are_ignored(self) -> None:
        document = config_map(
            REPOSITORY="admin-shell-io/submodel-templates",
            IDENTIFIER="urn:connector:edc-control-plane",
            DATABASES="edc,dtr",
            ISSUER_URL="",
            RATIO="16:9 wide",
        )
        self.assertEqual(self.found(document), [])

    def test_external_host_passes_only_when_it_is_listed(self) -> None:
        document = config_map(URL="https://templates.example.org/list")
        self.assertEqual(
            self.failures(document),
            [
                "https://templates.example.org -> no Service named templates.example.org in namespace shop"
            ],
        )
        self.assertEqual(
            self.failures(
                document, external_hosts={"templates.example.org": "template source"}
            ),
            [],
        )

    def test_reference_to_a_missing_key_fails(self) -> None:
        def reference(kind: str, name: str, key: str, **more: bool) -> dict:
            return {
                "name": key,
                "valueFrom": {kind: {"name": name, "key": key, **more}},
            }

        document = config_map(PRESENT="1")
        self.assertEqual(
            self.failures(
                document,
                deployment(reference("configMapKeyRef", "settings", "PRESENT")),
            ),
            [],
        )
        self.assertEqual(
            self.failures(
                document,
                deployment(reference("configMapKeyRef", "settings", "REDIS_URL")),
            ),
            ["ConfigMap/settings REDIS_URL -> the render has no such ConfigMap key"],
        )
        self.assertEqual(
            self.failures(
                document, deployment(reference("secretKeyRef", "keys", "TOKEN"))
            ),
            ["Secret/keys TOKEN -> the render has no such Secret key"],
        )
        self.assertEqual(
            self.failures(
                document,
                deployment(reference("secretKeyRef", "keys", "TOKEN", optional=True)),
            ),
            [],
        )


@unittest.skipUnless(
    shutil.which("kubectl") or shutil.which("kustomize"), "needs kubectl or kustomize"
)
class RepositoryManifestTests(unittest.TestCase):
    """The manifests of this repository, rendered as the check script renders them."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.module = load_module()

    def failures(
        self, kubernetes_dir: Path, target: str, with_component: bool
    ) -> list[str]:
        addresses, references = self.module.check(
            self.module.render(kubernetes_dir, target, with_component)
        )
        return [
            f"{finding.where}: {finding.text}"
            for finding in addresses + references
            if not finding.ok
        ]

    def test_every_render_has_only_addresses_that_lead_somewhere(self) -> None:
        for target in self.module.TARGETS:
            for with_component in (False, True):
                with self.subTest(target=target, with_component=with_component):
                    self.assertEqual(
                        self.failures(KUBERNETES_DIR, target, with_component), []
                    )

    def test_component_adds_its_services_and_addresses(self) -> None:
        for target in self.module.TARGETS:
            with self.subTest(target=target):
                without = self.module.render(KUBERNETES_DIR, target, False)
                with_component = self.module.render(KUBERNETES_DIR, target, True)
                self.assertEqual(len(self.module.services_of(without)), 2)
                names = {
                    name for _namespace, name in self.module.services_of(with_component)
                }
                self.assertLessEqual(
                    {
                        "basyx-aas-server",
                        "basyx-registry",
                        "postgres-dataspace",
                        "vault",
                    },
                    names,
                )
                self.assertGreater(len(self.module.collect(with_component)[0]), 20)

    def test_name_prefix_in_an_overlay_is_reported(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            copy = Path(temporary) / "kubernetes"
            shutil.copytree(KUBERNETES_DIR, copy)
            with (copy / "overlays/production/kustomization.yaml").open(
                "a", encoding="utf-8"
            ) as handle:
                handle.write("\nnamePrefix: prod-\n")
            self.assertEqual(self.failures(copy, "overlays/production", False), [])
            failures = self.failures(copy, "overlays/production", True)
        self.assertIn(
            "ConfigMap/prod-dataspace-config BASYX_REGISTRY_URL: http://basyx-registry:4002",
            failures,
        )
        self.assertIn(
            "Deployment/prod-dtr container dtr env SPRING_DATASOURCE_URL: postgresql://postgres-dataspace:5432",
            failures,
        )
        self.assertEqual(len(failures), 21)


if __name__ == "__main__":
    unittest.main()
