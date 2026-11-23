# -*- coding: utf-8 -*-
"""Offline test: identical PDF bytes are only sent once per channel."""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

import notify_ledger  # noqa: E402

with tempfile.TemporaryDirectory() as td:
    root = Path(td)
    pdf = root / "answer.pdf"
    pdf.write_bytes(b"first-version")
    notify_ledger.LEDGER_PATH = root / "notify_sent.json"

    assert not notify_ledger.already_sent(pdf, "td")
    notify_ledger.mark_sent(pdf, "td", {"file": True})
    assert notify_ledger.already_sent(pdf, "td")
    assert not notify_ledger.already_sent(pdf, "tp")

    pdf.write_bytes(b"corrected-version")
    assert not notify_ledger.already_sent(pdf, "td")
