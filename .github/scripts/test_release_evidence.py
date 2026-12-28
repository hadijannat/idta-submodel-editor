# SPDX-License-Identifier: MPL-2.0
import json
import unittest
from unittest import mock

import release_evidence as rel

COMMIT, VERSION, COMP = "c" * 40, "1.2.3", "backend"
INDEX, IMAGE, CONFIG, ATT, SBOM, PROV = ("sha256:" + c * 64 for c in "123456")
BUILD_TYPE = "https://github.com/moby/buildkit/blob/master/docs/attestations/slsa-definitions.md"


def registry(subject=IMAGE[7:], revision=COMMIT, kinds=(rel.SPDX, rel.SLSA)):
    spdx = {"spdxVersion": "SPDX-2.3", "packages": [{"name": "pkg"}]}
    slsa = {
        "buildDefinition": {
            "buildType": BUILD_TYPE,
            "resolvedDependencies": [{"uri": "x"}],
            "internalParameters": {"targetPlatform": "linux/amd64"},
        },
        "runDetails": {
            "metadata": {"buildkit_metadata": {"vcs": {"revision": revision, "localdir:context": COMP}}}
        },
    }
    labels = {
        f"org.opencontainers.image.{k}": v
        for k, v in {
            "revision": COMMIT,
            "version": VERSION,
            "source": f"https://github.com/{rel.REPOSITORY}",
            "title": f"IDTA Submodel Editor {COMP}",
        }.items()
    }
    blobs = {rel.SPDX: (SBOM, spdx), rel.SLSA: (PROV, slsa)}
    reg = {
        (INDEX, "manifest"): {
            "manifests": [
                {"platform": {"os": "linux", "architecture": "amd64"}, "digest": IMAGE},
                {
                    "platform": {"os": "unknown", "architecture": "unknown"},
                    "digest": ATT,
                    "annotations": {
                        "vnd.docker.reference.type": "attestation-manifest",
                        "vnd.docker.reference.digest": IMAGE,
                    },
                },
            ]
        },
        (IMAGE, "manifest"): {"config": {"digest": CONFIG}},
        (CONFIG, "blob"): {"config": {"Labels": labels}},
        (ATT, "manifest"): {
            "layers": [
                {
                    "mediaType": "application/vnd.in-toto+json",
                    "digest": blobs[k][0],
                    "annotations": {"in-toto.io/predicate-type": k},
                }
                for k in kinds
            ]
        },
    }
    for kind, (dig, pred) in blobs.items():
        reg[dig, "blob"] = {
            "_type": "https://in-toto.io/Statement/v1",
            "predicateType": kind,
            "subject": [{"digest": {"sha256": subject}}],
            "predicate": pred,
        }
    return reg


class EvidenceTest(unittest.TestCase):
    def run_evidence(self, **kw):
        reg = registry(**kw)

        def fake_fetch(repo, sha, kind):
            self.assertEqual(repo, f"{rel.IMAGE_PREFIX}-{COMP}")
            return reg[sha, kind]

        with mock.patch.object(rel, "fetch", side_effect=fake_fetch):
            return rel.evidence(COMP, INDEX, VERSION, COMMIT)

    def test_valid_image(self):
        out = self.run_evidence()
        prefix = f"idta-submodel-editor-{COMP}-{VERSION}"
        self.assertEqual(set(out), {f"{prefix}.spdx.json", f"{prefix}.provenance.json"})
        self.assertEqual(json.loads(out[f"{prefix}.spdx.json"])["packages"], [{"name": "pkg"}])
        prov = json.loads(out[f"{prefix}.provenance.json"])
        self.assertEqual(prov["runDetails"]["metadata"]["buildkit_metadata"]["vcs"]["revision"], COMMIT)

    def test_invalid_subject(self):
        with self.assertRaisesRegex(ValueError, "invalid statement or subject"):
            self.run_evidence(subject="0" * 64)

    def test_wrong_revision(self):
        with self.assertRaisesRegex(ValueError, "unexpected BuildKit provenance or source revision"):
            self.run_evidence(revision="d" * 40)

    def test_missing_inventory_or_provenance(self):
        for kinds in ((rel.SPDX,), (rel.SLSA,)):
            with (
                self.subTest(kinds=kinds),
                self.assertRaisesRegex(ValueError, "missing SPDX inventory or SLSA provenance"),
            ):
                self.run_evidence(kinds=kinds)

    def test_digest_must_match_raw_registry_bytes(self):
        with mock.patch.object(rel.subprocess, "check_output", return_value=b"{}"):
            with self.assertRaisesRegex(ValueError, "wrong manifest digest"):
                rel.fetch("local", INDEX, "manifest")

    def test_rejects_duplicate_and_unexpected_predicates(self):
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.run_evidence(kinds=(rel.SPDX, rel.SPDX, rel.SLSA))

    def test_rejects_changed_label_empty_packages_and_wrong_platform(self):
        for key in ("label", "packages", "platform", "binding", "extra"):
            reg = registry()
            index = reg[INDEX, "manifest"]["manifests"]
            if key == "label":
                reg[CONFIG, "blob"]["config"]["Labels"]["org.opencontainers.image.title"] = "other"
            elif key == "packages":
                reg[SBOM, "blob"]["predicate"]["packages"] = []
            elif key == "platform":
                index[0]["platform"]["architecture"] = "arm64"
            elif key == "binding":
                index[1]["annotations"]["vnd.docker.reference.digest"] = ATT
            else:
                index.append(index[0])
            with (
                self.subTest(key=key),
                mock.patch.object(rel, "fetch", side_effect=lambda repo, sha, kind: reg[sha, kind]),
                self.assertRaises(ValueError),
            ):
                rel.evidence(COMP, INDEX, VERSION, COMMIT)


class StudioIndexTest(unittest.TestCase):
    def test_platform_context_and_oci_subject_are_explicit(self):
        reg = registry()
        reg[INDEX, "manifest"]["manifests"][0]["platform"]["architecture"] = "arm64"
        reg[CONFIG, "blob"]["config"]["Labels"]["org.opencontainers.image.title"] = "IDTA Submodel Editor studio"
        slsa = reg[PROV, "blob"]["predicate"]
        slsa["buildDefinition"]["internalParameters"]["targetPlatform"] = "linux/arm64"
        vcs = slsa["runDetails"]["metadata"]["buildkit_metadata"]["vcs"]
        vcs.update({"localdir:context": ".", "localdir:dockerfile": "deploy/studio"})
        binding = reg[ATT, "manifest"]
        binding["subject"] = {"digest": IMAGE}

        def read(platform="linux/arm64"):
            return rel.index_evidence("studio", INDEX, VERSION, COMMIT, platform, lambda key, kind: reg[key, kind])

        self.assertEqual(len(read()), 2)
        with self.assertRaisesRegex(ValueError, "linux/amd64"):
            read("linux/amd64")
        binding["subject"]["digest"] = INDEX
        with self.assertRaisesRegex(ValueError, "OCI subject"):
            read()
        binding["subject"]["digest"] = IMAGE
        vcs["localdir:dockerfile"] = "frontend"
        with self.assertRaisesRegex(ValueError, "unexpected BuildKit"):
            read()
