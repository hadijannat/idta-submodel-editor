# SPDX-License-Identifier: MPL-2.0
"""Guard the first-use reference and the boundary with the independent verifier."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from first_use import ORDER, PRODUCT, REQUEST, check, classify, digest


def result(delivery="1" * 64):
    return {
        "passed": True,
        "requestMatch": "matched",
        "target": "3.1",
        "format": "aasx-json",
        "original": {"sha256": REQUEST},
        "buyerSha256": REQUEST,
        "sha256": PRODUCT,
        "input": {"kind": "zip", "sha256": delivery},
        "parts": [{}, {}],
        "reader": {
            "status": "passed",
            "modelMatches": True,
            "identifiersMatch": True,
            "attachmentsMatch": True,
            "attachments": 2,
        },
    }


class FirstUseTest(unittest.TestCase):
    def test_exact_request_and_reference(self):
        self.assertEqual(digest(ORDER), REQUEST)
        self.assertEqual(json.loads(ORDER.read_text())["name"], "P-402 buyer trial")
        self.assertEqual(classify(result(), "1" * 64)["outcome"], "reference-match")

    def test_valid_unexpected_product_requires_review(self):
        response = dict(result(), sha256="2" * 64)
        self.assertEqual(classify(response, "1" * 64)["outcome"], "review-difference")

    def test_do_not_trust_a_pass_without_independent_checks(self):
        for changed in (
            {"original": {"sha256": "3" * 64}},
            {"input": {"kind": "zip", "sha256": "4" * 64}},
            {"requestMatch": "different"},
            {"buyerSha256": "2" * 64},
            {"parts": []},
            {"target": "3.0"},
            {"format": "aasx-xml"},
            {"passed": False},
            *(
                {"reader": {**result()["reader"], key: False}}
                for key in result()["reader"]
            ),
        ):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                classify({**result(), **changed}, "1" * 64)

    @patch("first_use.subprocess.run")
    def test_independent_python_and_small_receipt(self, run):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "-product.zip"
            source.write_bytes(b"synthetic zip")
            response = run.return_value
            response.returncode = 0
            response.stdout = json.dumps({**result(digest(source)), "extra": "private"})
            record = check(Path(folder) / "python", source)
            self.assertNotIn("private", str(record))
            self.assertEqual(record["delivery"], digest(source))
            args = run.call_args.args[0]
            self.assertEqual(args[1:5], ["-I", "-m", "idta_smt", "inspect"])
            self.assertEqual(args[5:], [str(ORDER), str(source.absolute())])
            response.returncode = 1
            response.stdout = '{"passed":false}'
            refusal = check(Path(folder) / "python", source)
            self.assertEqual(refusal["outcome"], "buyer-rejected")
            self.assertIsNone(refusal["product"])
            response.returncode = 2
            with self.assertRaises(RuntimeError):
                check(Path(folder) / "python", source)

    @patch("first_use.subprocess.run")
    def test_changed_delivery_or_oversize_file_is_inconclusive(self, run):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "file.zip"
            source.write_bytes(b"first")

            def change(*args, **kwargs):
                source.write_bytes(b"second")
                return run.return_value

            run.return_value.returncode = 0
            run.side_effect = change
            with self.assertRaisesRegex(ValueError, "changed"):
                check(Path("python"), source)
            with patch("first_use.LIMIT", 3), self.assertRaises(ValueError):
                check(Path("python"), source)
            self.assertEqual(run.call_count, 1)
