# SPDX-License-Identifier: MPL-2.0
"""Exercise the actual optional component in each overlay, without a cluster."""

from __future__ import annotations

import copy
import shlex
import shutil
import tempfile
import unittest
from pathlib import Path

import check_kubernetes_addresses as addresses

PART = "app.kubernetes.io/part-of"
COMPONENT = "app.kubernetes.io/component"


def resources(docs):
    return {(d["kind"], d["metadata"]["name"]): d for d in docs}


def pod(deployment):
    return deployment["spec"]["template"]["spec"]


def container(deployment):
    return pod(deployment)["containers"][0]


def environment(deployment):
    return {entry["name"]: entry for entry in container(deployment)["env"]}


def matches(labels, selector):
    return bool(selector) and all(labels.get(k) == v for k, v in selector.items())


class RenderedComponentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = addresses.MANIFESTS
        cls.renders = {}
        for directory in [root / "base", *addresses.find_overlays(root)]:
            without = resources(addresses.render(directory))
            with tempfile.TemporaryDirectory() as tmp:
                copy = Path(tmp) / "kubernetes"
                shutil.copytree(root, copy)
                target = copy / directory.relative_to(root)
                addresses.switch_components_on(target, [copy / "base" / "dataspace"])
                enabled = resources(addresses.render(target))
            cls.renders[directory.name] = (without, enabled)

    def assert_wait(self, init, probe, host):
        """Check the complete retry command without executing shell from a manifest."""
        command = init["command"]
        self.assertIn(command[:-1], (["sh", "-c"], ["sh", "-ec"]))
        self.assertFalse(init.get("args"))
        # Bind the actual host reference and ignore differences in shell quoting.
        names = [entry["name"] for entry in init["env"]]
        self.assertIn(host, names)
        expanded = addresses.expand(command[-1], {host: "test-service"})
        tokens = shlex.shlex(expanded, posix=True, punctuation_chars=True)
        tokens.whitespace_split = True
        self.assertEqual(list(tokens), ["until", *shlex.split(probe), ";", "do", "sleep", "2", ";", "done"])

    def test_prefixed_resources_and_config_values_stay_in_sync(self):
        for target, prefix in (("base", ""), ("development", "dev-"), ("production", "prod-")):
            before, docs = self.renders[target]
            with self.subTest(target=target):
                self.assertIn(("Service", prefix + "submodel-editor-backend"), before)
                self.assertIn(("PersistentVolumeClaim", prefix + "template-cache-pvc"), before)
                self.assertNotIn(("Service", prefix + "redis-dataspace"), before)
                self.assertNotIn(("Deployment", prefix + "submodel-editor-worker"), before)
                self.assertNotIn(("Deployment", prefix + "submodel-editor-beat"), before)
                self.assertNotIn("REDIS_URL", before["ConfigMap", prefix + "submodel-editor-config"]["data"])
                settings = docs["ConfigMap", prefix + "dataspace-config"]["data"]
                for key, name in (
                    ("BASYX_AAS_SERVER_HOST", "basyx-aas-server"),
                    ("BASYX_REGISTRY_HOST", "basyx-registry"),
                    ("POSTGRES_HOST", "postgres-dataspace"),
                    ("VAULT_HOST", "vault"),
                    ("REDIS_HOST", "redis-dataspace"),
                    ("DTR_HOST", "dtr"),
                    ("EDC_CONTROL_PLANE_HOST", "edc-control-plane"),
                    ("EDC_DATA_PLANE_HOST", "edc-data-plane"),
                    ("MNESTIX_HOST", "mnestix"),
                    ("EDITOR_BACKEND_HOST", "submodel-editor-backend"),
                ):
                    self.assertEqual(settings[key], prefix + name)
                    self.assertIn(("Service", settings[key]), docs)
                for rendered in (before, docs):
                    errors, _, count = addresses.check(list(rendered.values()), set())
                    self.assertEqual(errors, [])
                    # Keep the original minimum so a partially empty scan cannot pass.
                    self.assertGreater(count, 20 if rendered is docs else 0)

    def test_expanded_registry_port_must_be_exposed_by_the_rendered_service(self):
        for target, (_, docs) in self.renders.items():
            with self.subTest(target=target):
                broken = copy.deepcopy(docs)
                api = next(
                    doc
                    for (kind, _), doc in broken.items()
                    if kind == "Deployment" and doc["metadata"]["labels"][COMPONENT] == "backend"
                )
                url = environment(api)["DTR_URL"]
                self.assertEqual(url["value"], "http://$(DTR_HOST):4003")
                url["value"] = "http://$(DTR_HOST):4999"
                errors, _, _ = addresses.check(list(broken.values()), set())
                self.assertEqual(len(errors), 1)
                self.assertIn("DTR_URL", errors[0])
                self.assertIn("does not expose TCP port 4999", errors[0])

    def test_existing_selectors_and_storage_are_preserved(self):
        for target, (before, after) in self.renders.items():
            with self.subTest(target=target):
                self.assertTrue(before.keys() <= after.keys())
                self.assertEqual(len([k for k in before if k[0] == "Service"]), 2)
                for key, original in before.items():
                    updated = after[key]
                    self.assertNotIn(PART, updated["metadata"].get("labels", {}))
                    if key[0] in {"Service", "Deployment"}:
                        self.assertEqual(updated["spec"]["selector"], original["spec"]["selector"])
                    if key[0] == "PersistentVolumeClaim":
                        self.assertEqual(updated["spec"], original["spec"])
                    if key[0] == "Deployment":
                        self.assertNotIn(PART, updated["spec"]["template"]["metadata"]["labels"])
                for key in after.keys() - before.keys():
                    self.assertEqual(after[key]["metadata"]["labels"][PART], "dataspace", key)

    def test_selectors_have_exactly_one_target_and_service_ports_reach_pods(self):
        for target, (_, docs) in self.renders.items():
            templates = {
                name: doc["spec"]["template"] for (kind, name), doc in docs.items() if kind == "Deployment"
            }
            for (kind, name), doc in docs.items():
                if kind not in {"Deployment", "Service"}:
                    continue
                with self.subTest(target=target, resource=name, kind=kind):
                    selector = doc["spec"]["selector"]
                    if kind == "Deployment":
                        selector = selector["matchLabels"]
                    selected = [k for k, t in templates.items() if matches(t["metadata"]["labels"], selector)]
                    self.assertEqual(selected, [name])
                    if doc["metadata"]["labels"].get(PART) == "dataspace":
                        self.assertEqual(selector.get(PART), "dataspace")
                    if kind == "Service":
                        self.assertEqual(doc["spec"].get("type", "ClusterIP"), "ClusterIP")
                        ports = templates[name]["spec"]["containers"][0]["ports"]
                        for p in doc["spec"]["ports"]:
                            self.assertIn(p.get("targetPort", p["port"]), {q["containerPort"] for q in ports})

    def test_worker_schedule_and_shared_storage(self):
        for target, (before, docs) in self.renders.items():
            with self.subTest(target=target):
                deployments = {
                    d["metadata"]["labels"][COMPONENT]: d
                    for (kind, _), d in docs.items()
                    if kind == "Deployment"
                }
                api, worker, beat = (deployments[n] for n in ("backend", "worker", "beat"))
                init = pod(worker)["initContainers"]
                self.assertEqual([c["name"] for c in init], ["wait-for-backend"])
                self.assertEqual(init[0]["image"], container(api)["image"])
                self.assert_wait(
                    init[0],
                    "curl --fail --silent --max-time 5 --output /dev/null http://test-service/health/readiness",
                    "EDITOR_BACKEND_HOST",
                )
                process = container(worker)
                argv = process["command"] + process.get("args", [])
                queues = [arg for arg in argv if arg.startswith(("-Q", "--queues"))]
                self.assertEqual(queues, ["--queues=dataspace"])
                self.assertIn(
                    'inspect ping -d "celery@$HOSTNAME"', process["readinessProbe"]["exec"]["command"][-1]
                )
                # Broker failures affect readiness. Only process exit should restart this worker.
                self.assertNotIn("livenessProbe", process)
                self.assertEqual(pod(worker).get("restartPolicy", "Always"), "Always")
                self.assertEqual(beat["spec"]["replicas"], 1)
                self.assertEqual(beat["spec"]["strategy"]["type"], "Recreate")
                self.assertIn("--schedule=/app/tmp/celerybeat-schedule", container(beat)["command"])
                self.assertFalse(any("persistentVolumeClaim" in v for v in pod(beat)["volumes"]))
                for d in (api, worker, beat):
                    self.assertEqual(container(d)["image"], container(api)["image"])
                    self.assertEqual(container(d)["securityContext"]["runAsUser"], 1000)
                    self.assertEqual(environment(d)["MAGIC_IMPORT_ENABLED"]["value"], "false")
                    for key in ("CELERY_BROKER_URL", "CELERY_RESULT_BACKEND", "REDIS_HOST"):
                        self.assertEqual(environment(d)[key], environment(api)[key])
                    self.assertEqual(
                        environment(d)["CELERY_BROKER_URL"]["value"], "redis://$(REDIS_HOST):6379/0"
                    )
                for key in (
                    "FEATURE_FLAGS_DIR",
                    "DATASPACE_CACHE_DIR",
                    "DATASPACE_ENABLED",
                    "EDC_CONTROL_PLANE_URL",
                    "EDC_CONTROL_PLANE_HOST",
                    "EDC_API_KEY",
                    "VAULT_TOKEN",
                ):
                    self.assertEqual(environment(worker)[key], environment(api)[key])
                self.assertEqual(
                    environment(api)["EDC_CONTROL_PLANE_URL"]["value"],
                    "http://$(EDC_CONTROL_PLANE_HOST):19192",
                )
                self.assertEqual(
                    environment(api)["FEATURE_FLAGS_DIR"]["value"], "/app/cache/dataspace/runtime"
                )
                self.assertEqual(environment(api)["DATASPACE_CACHE_DIR"]["value"], "/app/cache/dataspace")
                claims = []
                for d in (api, worker):
                    volume = next(v for v in pod(d)["volumes"] if v["name"] == "template-cache")
                    claim = volume["persistentVolumeClaim"]["claimName"]
                    claims.append(claim)
                    self.assertIn(
                        "ReadWriteMany", before["PersistentVolumeClaim", claim]["spec"]["accessModes"]
                    )
                    mounts = [m for m in container(d)["volumeMounts"] if m["name"] == "template-cache"]
                    self.assertEqual(len(mounts), 1)
                    if d is api:
                        self.assertEqual(mounts[0]["mountPath"], "/app/cache")
                    else:
                        self.assertEqual(mounts[0]["mountPath"], "/app/cache/dataspace")
                        self.assertEqual(mounts[0]["subPath"], "dataspace")
                self.assertEqual(claims[0], claims[1], "the API and worker must share the same claim")
                self.assertTrue(
                    {"GITHUB_TOKEN", "OPENAI_API_KEY", "ANTHROPIC_API_KEY"}.isdisjoint(environment(worker))
                )
                broker = container(deployments["redis"])
                self.assertEqual(broker["readinessProbe"]["exec"]["command"], ["redis-cli", "-e", "ping"])
                self.assertEqual(broker["livenessProbe"]["exec"]["command"], ["redis-cli", "ping"])
                args = broker["args"]
                self.assertEqual(args[args.index("--appendonly") + 1], "yes")
                self.assertIn("persistentVolumeClaim", pod(deployments["redis"])["volumes"][0])
                self.assertEqual(deployments["redis"]["spec"]["strategy"]["type"], "Recreate")

    def test_stock_service_probes_and_database_initialization(self):
        for target, (_, docs) in self.renders.items():
            with self.subTest(target=target):
                components = {
                    d["metadata"]["labels"][COMPONENT]: d
                    for (kind, _), d in docs.items()
                    if kind == "Deployment"
                }
                dtr = components["dtr"]
                self.assertEqual(environment(dtr)["SPRING_JPA_HIBERNATE_DDL_AUTO"]["value"], "none")
                self.assertEqual(
                    environment(dtr)["REGISTRY_IDM_OWNINGTENANTID"]["valueFrom"]["secretKeyRef"]["key"],
                    "EDC_PARTICIPANT_ID",
                )
                postgres = ("pg_isready -h test-service -p 5432", "POSTGRES_HOST")
                vault = ("wget -q -T 5 -O /dev/null http://test-service:8200/v1/sys/health", "VAULT_HOST")
                control = (
                    "wget -q -T 5 -O /dev/null http://test-service:19191/api/check/readiness",
                    "EDC_CONTROL_PLANE_HOST",
                )
                for component, port, waits in (
                    ("edc-control-plane", 19191, [postgres, vault]),
                    ("edc-data-plane", 19290, [control]),
                    ("dtr", 4003, [postgres]),
                ):
                    dep = components[component]
                    init = pod(dep)["initContainers"]
                    self.assertEqual(len(init), len(waits))
                    for dependency, (check, host) in zip(init, waits, strict=True):
                        self.assert_wait(dependency, check, host)
                    for stage in ("startup", "readiness", "liveness"):
                        probe = container(dep)[stage + "Probe"]["httpGet"]
                        self.assertEqual(probe["port"], port)
                        path = "/actuator/health" if component == "dtr" else "/api/check/" + stage
                        self.assertEqual(probe["path"], path)
                pg = components["postgres-dataspace"]
                init = next(v["configMap"]["name"] for v in pod(pg)["volumes"] if v["name"] == "init-scripts")
                self.assertIn("init-multiple-dbs.sh", docs["ConfigMap", init]["data"])
                for field in ("DTR_DB_USER", "DTR_DB_PASSWORD", "EDC_DB_USER", "EDC_DB_PASSWORD"):
                    self.assertEqual(environment(pg)[field]["valueFrom"]["secretKeyRef"]["key"], field)

    def test_namespace_local_network_policy_covers_the_sandbox(self):
        for target, (before, docs) in self.renders.items():
            with self.subTest(target=target):
                policies = [docs[k]["spec"] for k in docs.keys() - before.keys() if k[0] == "NetworkPolicy"]
                self.assertEqual(len(policies), 1)
                policy = policies[0]
                self.assertEqual(policy["policyTypes"], ["Ingress"])
                allowed = {}
                for rule in policy["ingress"]:
                    self.assertTrue(rule["from"])
                    self.assertTrue(rule["ports"])
                    for peer in rule["from"]:
                        self.assertEqual(set(peer), {"podSelector"})
                        selector = peer["podSelector"]
                        self.assertEqual(
                            selector["matchLabels"]["app.kubernetes.io/name"], "idta-submodel-editor"
                        )
                        self.assertEqual(len(selector["matchExpressions"]), 1)
                        expression = selector["matchExpressions"][0]
                        self.assertEqual((expression["key"], expression["operator"]), (COMPONENT, "In"))
                        for doc in docs.values():
                            if doc["kind"] != "Deployment":
                                continue
                            labels = doc["spec"]["template"]["metadata"]["labels"]
                            if (
                                not matches(labels, selector["matchLabels"])
                                or labels[COMPONENT] not in expression["values"]
                            ):
                                continue
                            for port in rule["ports"]:
                                self.assertEqual(port["protocol"], "TCP")
                                allowed.setdefault(port["port"], set()).add(labels[COMPONENT])
                self.assertEqual(allowed[6379], {"backend", "worker", "beat"})
                self.assertEqual(allowed[5432], {"dtr", "edc-control-plane", "edc-data-plane"})
                for port in (4003, 19192):
                    self.assertEqual(allowed[port], {"backend", "worker"})
                self.assertEqual(allowed[8200], {"backend", "worker", "edc-control-plane", "edc-data-plane"})
                for port in (4001, 4002):
                    self.assertIn("mnestix", allowed[port])
                for port in (19191, 19195):
                    self.assertIn("edc-data-plane", allowed[port])
                for doc in docs.values():
                    if doc["kind"] != "Deployment":
                        continue
                    labels = doc["spec"]["template"]["metadata"]["labels"]
                    part = labels.get(PART) == "dataspace"
                    self.assertEqual(matches(labels, policy["podSelector"]["matchLabels"]), part)
                    if part:
                        self.assertFalse(pod(doc)["automountServiceAccountToken"])


if __name__ == "__main__":
    unittest.main()
