# SPDX-License-Identifier: MPL-2.0
"""A partial keyboard journey must never be reported as a successful run."""

import unittest
from unittest.mock import Mock, patch

import keyboard


def sample(language="en", width=320, height=225, appearance="spaced"):
    return {
        "language": language,
        "browser": "151.0.0.0",
        "appearance": appearance,
        "workspace": {"differentAccount": "refused", "originalAccount": "restored"},
        "errors": [],
        "screens": [
            {
                "label": label,
                "width": width,
                "height": height,
                "overflow": 0,
                "dialogOverflow": 0,
                "violations": [],
            }
            for label in keyboard.STATES
        ],
        "keys": {
            "actions": 43,
            "tabs": 200,
            "longestPath": 24,
            "fileChoosers": 4,
            "textEntries": 2,
            "jumps": {"opened": 1, "unlocked": 2, "restored": 1},
        },
        "reader": "passed",
        **{key: "1" * 64 for key in keyboard.HASHES},
    }


class KeyboardTest(unittest.TestCase):
    def measure(self, run):
        return keyboard.measure(run, "en", 320, 225, "spaced")

    def test_records_only_counts_and_verified_products(self):
        run = sample()
        run["private"] = run["keys"]["extra"] = "unused"
        run["screens"][0]["extra"] = "unused"
        result = self.measure(run)
        self.assertNotIn("unused", str(result))
        self.assertEqual(result["statesChecked"], 15)
        self.assertEqual(result["maxOverflowPx"], 0)

    def test_checks_every_screen(self):
        for key, value in (
            ("width", 640),
            ("height", 226),
            ("label", "01-sign-in"),
            ("overflow", 2),
            ("dialogOverflow", 12),
            ("violations", ["color-contrast"]),
        ):
            with self.subTest(key=key), self.assertRaises(ValueError):
                run = sample()
                run["screens"][-1][key] = value
                self.measure(run)

    def test_checks_file_selection_typing_and_shortcuts(self):
        for key, value in (
            ("fileChoosers", 3),
            ("textEntries", 1),
            ("tabs", 0),
            ("jumps", {"opened": 37}),
        ):
            with self.subTest(key=key), self.assertRaises(ValueError):
                run = sample()
                run["keys"][key] = value
                self.measure(run)

    def test_excludes_partial_runs_and_archives(self):
        for key, value in (
            ("screens", sample()["screens"][:-1]),
            ("appearance", "normal"),
            ("language", "de"),
            ("errors", ["TypeError"]),
            ("archive", {}),
            ("productSha256", "0"),
            ("reader", "failed"),
            ("workspace", {}),
        ):
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.measure({**sample(), key: value})

    def test_delivery_may_vary_but_order_and_product_must_agree(self):
        def journey(lab, *, language, keyboard_viewport, appearance):
            run = sample(language, **keyboard_viewport, appearance=appearance)
            if language == "de":
                run[changed] = "2" * 64
            return run

        with (
            patch.object(keyboard, "AXE", Mock()),
            patch.object(keyboard, "image_id", return_value="image"),
            patch.object(keyboard, "Lab"),
            patch.object(keyboard, "browser", side_effect=journey),
            patch.object(keyboard, "audit", return_value={}),
            patch("builtins.print"),
        ):
            changed = "deliverySha256"
            self.assertEqual(len(keyboard.exercise("local")["runs"]), 10)
            for changed in ("requestSha256", "productSha256"):
                with (
                    self.subTest(changed=changed),
                    self.assertRaisesRegex(ValueError, "changed"),
                ):
                    keyboard.exercise("local")
