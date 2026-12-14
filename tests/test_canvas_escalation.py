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

    def test_escalation_banner_and_plain_reason(self) -> None:
        """The push must be visibly marked and hide the raw traceback."""
        import notify
        sent: list[tuple[str, str]] = []
        orig_plain, orig_send = canvas._plain_error, notify.send
        canvas._plain_error = lambda raw: "有一处公式写错了，排版失败。"
        notify.send = lambda title, body, file=None: sent.append((title, body)) or {"text": True}
        try:
            canvas._notify_failure(
                {"process_attempts": canvas.MAX_AUTO_ATTEMPTS},
                RuntimeError("hidden traceback detail"), "Séries", "TD13", "TD13.pdf")
        finally:
            canvas._plain_error, notify.send = orig_plain, orig_send
        title, body = sent[0]
        self.assertIn("🚨", title)
        self.assertIn("需要人工干预", title)
        self.assertIn("有一处公式写错了", body)
        self.assertNotIn("hidden traceback detail", body)

    def test_escalation_without_reason_keeps_advice(self) -> None:
        import notify
        sent: list[tuple[str, str]] = []
        orig_plain, orig_send = canvas._plain_error, notify.send
        canvas._plain_error = lambda raw: None
        notify.send = lambda title, body, file=None: sent.append((title, body)) or {"text": True}
        try:
            canvas._notify_failure({"process_attempts": canvas.MAX_AUTO_ATTEMPTS},
                                   RuntimeError("x"), "Séries", "TD13", "TD13.pdf")
        finally:
            canvas._plain_error, notify.send = orig_plain, orig_send
        self.assertIn("重新运行", sent[0][1])
        self.assertNotIn("x\n", sent[0][1])


if __name__ == "__main__":
    unittest.main()
