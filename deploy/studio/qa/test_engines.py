# SPDX-License-Identifier: MPL-2.0
"""A complete browser matrix must prove the original and the rebuilt delivery."""

import itertools
import unittest
from unittest.mock import patch

import engines


def proof(language="en", replay=None):
    labels = engines.INSPECT if replay else engines.STATES
    roles = {
        "denied": 403,
        "monitor": 403,
        "author": ["author"],
        "inspect": ["inspect"],
    }
    if not replay:
        roles["issue"] = ["issue"]
    run = {
        "language": language,
        "browser": "153.0",
        "roles": roles,
        "errors": [],
        "permissions": {
            name: dict.fromkeys(("issue", "author", "inspect", "monitor"), 403)
            for name in roles
        },
        "reader": "passed",
        "productSha256": "a" * 64,
        "requestSha256": "b" * 64,
        "deliverySha256": ("d" if replay else "c") * 64,
        "backupBytes": 123,
        "screens": [],
    }
    for role in roles:
        if role != "denied":
            run["permissions"][role][role] = 200 if role == "monitor" else 415
    for label in labels:
        width, height = engines.SIZES.get(label, (1440, 900))
        run["screens"].append(
            {
                "label": label,
                "width": width,
                "height": height,
                "overflow": 0,
                "dialogOverflow": 0,
                "violations": [],
            }
        )
    if replay:
        run["recovered"] = {"originalDelivery": "c" * 64, "regenerated": "d" * 64}
    else:
        run["workspace"] = {
            "differentAccount": "refused",
            "originalAccount": "restored",
        }
    return run


class EngineChecks(unittest.TestCase):
    def test_six_real_transfers_are_required_and_private_inputs_are_removed(self):
        consumed = []

        def driver(lab, *, language, engine, witness, replay=None):
            run = proof(language, replay)
            if replay:
                sender, source = replay
                self.assertNotEqual(source, language)
                consumed.append((sender, engine))
            else:
                run["archive"] = (engine, language)
            witness.append(engine)
            return run

        with patch.object(
            engines, "audit", side_effect=lambda _, witness: len(witness)
        ):
            result = engines.exercise(None, driver)
        self.assertCountEqual(consumed, itertools.permutations(engines.ENGINES, 2))
        self.assertEqual(len(result["exchanges"]), 6)
        self.assertEqual(result["audit"], 12)
        self.assertNotIn("archive", repr(result))
        self.assertNotIn("witness", repr(result))

    def test_common_request_and_product_cannot_depend_on_language(self):
        for key in ("requestSha256", "productSha256"):

            def driver(lab, *, language, engine, witness, field=key):
                run = dict(proof(language), archive={})
                if language == "de" and engine == "firefox":
                    run[field] = "1" * 64
                return run

            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "changed"):
                engines.exercise(None, driver)

    def test_mismatch_refused_for_both_delivery_digests_and_the_original(self):
        for field in (
            "originalDelivery",
            "regenerated",
            "productSha256",
            "requestSha256",
            "backupBytes",
        ):
            run = proof("de", replay=True)
            if field in run["recovered"]:
                run["recovered"][field] = "e" * 64
            else:
                run[field] = 321 if field == "backupBytes" else "e" * 64
            with self.subTest(field=field), self.assertRaises(ValueError):
                engines.validate(run, "de", proof())

    def test_incomplete_or_private_evidence_is_rejected(self):
        for change in (
            lambda run: run.update(archive={"secret": "unreported"}),
            lambda run: run.update(witness=[]),
            lambda run: run.update(browser=""),
            lambda run: run["permissions"]["denied"].update(author=200),
            lambda run: run["workspace"].update(differentAccount="restored"),
            lambda run: run["screens"].pop(),
            lambda run: run["screens"][1].update(width=1400),
            lambda run: run["screens"][2].update(dialogOverflow=4),
            lambda run: run["screens"][2].update(violations=["color-contrast"]),
            lambda run: run["screens"][3].update(contents="private"),
        ):
            run = proof()
            change(run)
            with self.subTest(change=change), self.assertRaises(ValueError):
                engines.validate(run, "en")
