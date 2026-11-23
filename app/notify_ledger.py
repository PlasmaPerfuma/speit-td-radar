# -*- coding: utf-8 -*-
"""Persistent notification ledger.

Prevents the same generated PDF from being pushed again after a
state reset, a failed-render retry, or an overlapping poll.  The key is
the SHA-256 of the PDF bytes, not its path: a corrected PDF has new bytes
and is still sent normally.
"""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

import paths

LEDGER_PATH = paths.DATA_DIR / "notify_sent.json"


def _load() -> dict:
    if not LEDGER_PATH.exists():
        return {"version": 1, "channels": {}}
    try:
        data = json.loads(LEDGER_PATH.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return {"version": 1, "channels": {}}
        data.setdefault("version", 1)
        data.setdefault("channels", {})
        return data
    except Exception:
        return {"version": 1, "channels": {}}


def _save(data: dict) -> None:
    LEDGER_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = LEDGER_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(LEDGER_PATH)


def file_hash(path: str | Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def sent_count_for_document(path: str | Path, channel: str) -> int:
    """Count distinct hashes already sent for the same document stem.

    A regenerated PDF has a new hash, so the hash-only ledger would allow it
    again.  The user-facing rule is at most two pushes per TD/TP document, even
    if a retry produced slightly different bytes.
    """
    p = Path(path)
    stem = p.stem
    entries = _load()["channels"].get(channel) or {}
    count = 0
    for item in entries.values():
        try:
            if Path(item.get("path", "")).stem == stem:
                count += 1
        except (TypeError, ValueError):
            continue
    return count


def already_sent(path: str | Path, channel: str) -> bool:
    p = Path(path)
    if not p.exists():
        return False
    digest = file_hash(p)
    return digest in (_load()["channels"].get(channel) or {})


def mark_sent(path: str | Path, channel: str, result: dict | None = None) -> str:
    p = Path(path)
    digest = file_hash(p)
    data = _load()
    ch = data["channels"].setdefault(channel, {})
    ch[digest] = {
        "path": str(p),
        "sent_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "result": result or {},
    }
    _save(data)
    return digest
