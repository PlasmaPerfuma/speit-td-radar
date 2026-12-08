# -*- coding: utf-8 -*-
"""Backward-compatible entry point for the TP pipeline.

The implementation moved to ``tp_vector_pipeline`` when the hand-built
Thermo sample was generalised.  Canvas and the CLI keep calling this module.
"""
from __future__ import annotations

from pathlib import Path

import tp_vector_pipeline


def process(pdf_path: str | Path, course: str, tp: str,
            ppt: str | Path | None = None,
            out_dir: str | Path | None = None,
            model: str | None = None,
            max_tokens: int | None = None,
            notify: bool = True) -> dict:
    return tp_vector_pipeline.process(
        pdf_path, course, tp, ppt=ppt, out_dir=out_dir,
        model=model, max_tokens=max_tokens, notify=notify)