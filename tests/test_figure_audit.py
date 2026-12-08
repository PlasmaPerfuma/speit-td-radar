# -*- coding: utf-8 -*-
"""Offline test: marked drawing questions must carry an existing answer figure."""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

from td_figure_audit import audit, require_figures  # noqa: E402


def make_data(figure_path: str | None, *, marked: bool = True) -> dict:
    blocks = [{"type": "text", "fr": "Faire un schéma.", "zh": "画出示意图。"}]
    if figure_path:
        blocks.append({"type": "figure", "path": figure_path, "caption": "示意图"})
    return {
        "exercises": [{
            "no": "Exercice 4.3",
            "subquestions": [{
                "label_fr": "Question 1. Faire un schéma du dispositif.",
                "requires_figure": marked,
                "solution": [{"blocks": blocks}],
            }],
        }],
    }


with tempfile.TemporaryDirectory() as td:
    image = Path(td) / "schema.png"
    image.write_bytes(b"not-a-real-png-but-an-existing-path")

    assert audit(make_data(str(image))) == []
    problems = audit(make_data(None))
    assert len(problems) == 1 and "4.3" in problems[0]["exercise"]

    # Advisory (default): render anyway, but leave a visible placeholder note.
    import os
    os.environ.pop("TD_RADAR_FIGURE_GATE", None)
    advisory = make_data(None)
    require_figures(advisory)
    notes = [b for b in advisory["exercises"][0]["subquestions"][0]["solution"][-1]["blocks"]
             if b.get("type") == "text" and "没有生成示意图" in (b.get("zh") or "")]
    assert notes, advisory

    # Strict: a missing drawing blocks the render.
    os.environ["TD_RADAR_FIGURE_GATE"] = "strict"
    try:
        try:
            require_figures(make_data(None))
        except RuntimeError as exc:
            assert "阻止渲染" in str(exc)
        else:
            raise AssertionError("missing figure should block rendering in strict mode")
    finally:
        os.environ.pop("TD_RADAR_FIGURE_GATE", None)

    # A false marker must not be guessed from the wording.
    assert audit(make_data(None, marked=False)) == []

print("figure audit test: OK")
