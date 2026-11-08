# -*- coding: utf-8 -*-
"""TP Radar push notification (separate tp-radar robot/webhook)."""
from __future__ import annotations

import json
from pathlib import Path

import paths
import notify

CONFIG_PATH = paths.DATA_DIR / "tp_notify.json"


def load_config() -> dict:
    if not CONFIG_PATH.exists():
        return {"enabled": False}
    try:
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {"enabled": False}
    return data if isinstance(data, dict) else {"enabled": False}


def send(title: str, body: str, file: str | Path | None = None) -> dict:
    cfg = load_config()
    if not cfg.get("enabled", False):
        return {"skipped": "disabled"}
    prefix = str(cfg.get("title_prefix") or "TP Radar").strip()
    full_title = f"{prefix} | {title}" if prefix else title
    try:
        return notify.send(full_title, body, file=file, cfg=cfg)
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc)}
