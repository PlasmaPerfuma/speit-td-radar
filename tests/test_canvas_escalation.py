from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

import canvas  # noqa: E402


class FailureEscalationTest(unittest.TestCase):
    def test_attempts_below_limit_stay_automatic(self) -> None:
        entry: dict = {}
        for _ in range(canvas.MAX_AUTO_ATTEMPTS - 1):
            canvas._mark_failure(entry, RuntimeError("boom"))
        self.assertFalse(entry.get("needs_human"))
        self.assertIsNotNone(entry.get("next_attempt_ts"))

    def test_limit_parks_the_file(self) -> None:
        entry: dict = {}
        for _ in range(canvas.MAX_AUTO_ATTEMPTS):
            canvas._mark_failure(entry, RuntimeError("boom"))
        self.assertEqual(entry["process_attempts"], canvas.MAX_AUTO_ATTEMPTS)
        self.assertTrue(entry["needs_human"])
        self.assertIsNone(entry["next_attempt_ts"])

    def test_success_clears_parking(self) -> None:
        entry = {"process_attempts": canvas.MAX_AUTO_ATTEMPTS, "needs_human": True}
        canvas._mark_success(entry, {"render": {"pdf": "x.pdf"}})
        self.assertFalse(entry["needs_human"])
        self.assertEqual(entry["process_attempts"], 0)
        self.assertTrue(entry["processed"])


if __name__ == "__main__":
    unittest.main()
