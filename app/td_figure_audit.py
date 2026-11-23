# -*- coding: utf-8 -*-
"""Fail-fast audit for TD questions that explicitly require a drawing.

The LLM sometimes answers "Faire un schéma..." with prose only.  Text is not a
substitute for the required figure, so rendering is blocked until the answer
contains an existing figure block.  This keeps a missing drawing from being
pushed silently to the phone.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

DRAWING_RE = re.compile(
    r"\b(sch[ée]ma(?:tiser)?|tracer|repr[ée]senter|diagramme|graphique|"
    r"figure|draw|plot|graph)\b",
    re.IGNORECASE,
)


def _figure_blocks(steps) -> list[dict]:
    found = []
    for step in steps or []:
        if not isinstance(step, dict):
            continue
        for block in step.get("blocks") or []:
            if not isinstance(block, dict) or block.get("type") != "figure":
                continue
            path = Path(block.get("path", ""))
            if path.is_file():
                found.append(block)
    return found


def _required(item: dict, label: str, *, legacy: bool) -> bool:
    marked = item.get("requires_figure")
    if marked is not None:
        return bool(marked)
    # Old JSON produced before the schema change has no marker.  Keep the
    # heuristic available for a separate legacy report, but do not block a
    # re-render of those already-reviewed files.
    return bool(legacy and DRAWING_RE.search(label or ""))


def audit(data: dict, *, legacy: bool = False) -> list[dict]:
    """Return one entry per explicit drawing question without an answer figure."""
    missing: list[dict] = []
    for exercise in data.get("exercises", []):
        ex_no = exercise.get("no", "?")
        subs = exercise.get("subquestions") or []
        if subs:
            for sq in subs:
                label = sq.get("label_fr") or sq.get("label_zh") or ""
                if _required(sq, label, legacy=legacy) and not _figure_blocks(sq.get("solution")):
                    missing.append({
                        "exercise": ex_no,
                        "question": label,
                        "reason": "requires_figure=true，但 solution 中没有可用的 figure 块",
                    })
        else:
            label = exercise.get("statement_fr", "")
            if (_required(exercise, label, legacy=legacy)
                    and not _figure_blocks(exercise.get("solution"))):
                missing.append({
                    "exercise": ex_no,
                    "question": "（题干中的作图要求）",
                    "reason": "requires_figure=true，但 solution 中没有可用的 figure 块",
                })
    return missing


def require_figures(data: dict) -> None:
    problems = audit(data)
    if not problems:
        return
    lines = ["作图题缺少解答图，已阻止渲染/推送："]
    for p in problems:
        lines.append(f"- {p['exercise']} / {p['question']}")
        lines.append(f"  {p['reason']}")
    lines.append("请在 solution 中加入 type=figure 的图片块，或先人工补图。")
    raise RuntimeError("\n".join(lines))


if __name__ == "__main__":
    import sys

    path = Path(sys.argv[1])
    data = json.loads(path.read_text(encoding="utf-8"))
    problems = audit(data, legacy="--legacy" in sys.argv[2:])
    print(json.dumps(problems, ensure_ascii=False, indent=2))
    raise SystemExit(1 if problems else 0)
