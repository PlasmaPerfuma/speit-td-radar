# -*- coding: utf-8 -*-
"""Dry-run extraction check: how will this PDF be read, and does it split cleanly?

`tdradar check --pdf X.pdf` runs the *exact* pipeline text path
(`extract.extract`: pdftotext -layout, then the column rebuild when the page
is two-column), then reports every chunk that looks structurally wrong.
The previous version rebuilt the text itself with PyMuPDF, so it validated a
text the pipeline never used — Séries TD11 looked fine here and was garbage in
the run.  No LLM call, no render.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

EX_HEAD = re.compile(r"(?i)exercice\s*(\d+)")
GUTTER_LO, GUTTER_HI = 0.34, 0.66
CROSS_MAX = 0.20
HALF_MIN = 0.22
MIN_CHUNK = 120
COLUMN_GAP = 0.06   # a horizontal gap wider than this share of page width splits a line


def _spans(page):
    out = []
    for block in page.get_text("dict").get("blocks", []):
        for line in block.get("lines", []):
            for span in line.get("spans", []):
                text = span.get("text", "")
                if text.strip():
                    out.append((span["bbox"], text, span.get("size") or 10.0))
    return out


def _segment(group, width):
    """Split one visual row into segments at a gutter-sized gap."""
    gap = COLUMN_GAP * width
    segments, cur = [], []
    for item in group:
        if cur and item[0][0] - cur[-1][0][2] > gap:
            segments.append(cur)
            cur = []
        cur.append(item)
    if cur:
        segments.append(cur)
    return segments


def _lines(spans, width, tol=3.0):
    spans = sorted(spans, key=lambda s: (round((s[0][1] + s[0][3]) / 2 / tol), s[0][0]))
    groups, cur, cur_y = [], [], None
    for bbox, text, size in spans:
        y = (bbox[1] + bbox[3]) / 2
        if cur and abs(y - cur_y) > tol:
            groups.append(cur)
            cur = []
        if not cur:
            cur_y = y
        cur.append((bbox, text, size))
    if cur:
        groups.append(cur)

    lines = []
    for group in groups:
        group.sort(key=lambda s: s[0][0])
        for segment in _segment(group, width):
            x0 = min(s[0][0] for s in segment)
            x1 = max(s[0][2] for s in segment)
            y0 = min(s[0][1] for s in segment)
            y1 = max(s[0][3] for s in segment)
            size = max(s[2] for s in segment)
            parts, prev_x1 = [], None
            for bbox, text, _sz in segment:
                if prev_x1 is not None and bbox[0] - prev_x1 > 0.25 * size:
                    parts.append(" ")
                parts.append(text)
                prev_x1 = bbox[2]
            text = "".join(parts).strip()
            if text:
                lines.append({"x0": x0, "x1": x1, "y0": y0, "y1": y1,
                              "text": text, "size": size})
    return lines


def detect_columns(page):
    width = page.rect.width
    lines = _lines(_spans(page), width)
    if not lines:
        return {"columns": 1, "lines": 0, "reason": "no text layer"}
    lo, hi = GUTTER_LO * width, GUTTER_HI * width
    cross = sum(1 for l in lines if l["x0"] < lo and l["x1"] > hi)
    total = sum(len(l["text"]) for l in lines) or 1
    left = sum(len(l["text"]) for l in lines if l["x1"] <= hi) / total
    right = sum(len(l["text"]) for l in lines if l["x0"] >= lo) / total
    two = (cross / len(lines) <= CROSS_MAX and left >= HALF_MIN and right >= HALF_MIN)
    return {"columns": 2 if two else 1, "lines": len(lines), "cross": cross,
            "left_share": round(left, 2), "right_share": round(right, 2),
            "width": round(width, 1)}


def _ordered(lines, columns, mode, width):
    key = lambda l: (round(l["y0"] / 3), l["x0"])
    if columns == 1 or mode == "row":
        return sorted(lines, key=key)
    mid = width / 2
    left = [l for l in lines if (l["x0"] + l["x1"]) / 2 < mid]
    right = [l for l in lines if (l["x0"] + l["x1"]) / 2 >= mid]
    return sorted(left, key=key) + sorted(right, key=key)


def _order_stats(text):
    nums = [int(m.group(1)) for m in EX_HEAD.finditer(text)]
    inversions = sum(1 for a, b in zip(nums, nums[1:]) if b < a)
    return nums, inversions


def build(pdf, mode=None):
    import pymupdf

    doc = pymupdf.open(str(pdf))
    pages, texts = [], []
    for page in doc:
        info = detect_columns(page)
        lines = _lines(_spans(page), page.rect.width)
        pages.append(info)
        chosen = mode or ("col" if info["columns"] == 2 else "row")
        texts.append("\n".join(l["text"] for l in
                                _ordered(lines, info["columns"], chosen, page.rect.width)))
    doc.close()
    return pages, "\n".join(texts)


def _resolve(pdf: Path) -> Path:
    """macOS-synced names are often NFD; match by normalised name."""
    if pdf.exists():
        return pdf
    import unicodedata

    want = unicodedata.normalize("NFC", pdf.name)
    for cand in pdf.parent.glob("*"):
        if unicodedata.normalize("NFC", cand.name) == want:
            return cand
    return pdf


def pipeline_text(pdf: Path | str) -> str:
    """The text the pipeline will actually send to the model."""
    import extract

    import paths

    pdf = _resolve(Path(pdf))
    out = paths.DATA_DIR / "_tmp" / (pdf.stem + ".txt")
    return extract.extract(pdf, out)


def check(pdf: Path | str) -> dict:
    pdf = _resolve(Path(pdf))
    row_pages, row_text = build(pdf, "row")
    col_pages, col_text = build(pdf, "col")
    row_nums, row_inv = _order_stats(row_text)
    col_nums, col_inv = _order_stats(col_text)
    two_col = any(p["columns"] == 2 for p in col_pages)
    # The chunks below are cut from the text the pipeline really uses; the two
    # rebuilds above only supply the column statistics in the report.
    text = pipeline_text(pdf)
    mode = "pipeline"
    nums = [int(m.group(1)) for m in EX_HEAD.finditer(text)]

    hits = list(EX_HEAD.finditer(text))
    chunks = []
    for i, hit in enumerate(hits):
        end = hits[i + 1].start() if i + 1 < len(hits) else len(text)
        body = text[hit.start():end].strip()
        inner = len(EX_HEAD.findall(body))
        flags = []
        if inner > 1:
            flags.append("block_contains_another_exercise")
        if len(body) < MIN_CHUNK:
            flags.append("block_too_short")
        if re.search(r"\?\?", body):
            flags.append("question_marks")
        rows = [r for r in body.split("\n") if r.strip()]
        short = sum(1 for r in rows if len(r.strip()) <= 2)
        if len(rows) >= 6 and short / len(rows) > 0.35:
            flags.append("formula_fragmented")
        chunks.append({"label": hit.group(1), "chars": len(body),
                       "flags": flags, "head": body[:70].replace("\n", " ")})

    seen = {}
    for c in chunks:
        seen[c["label"]] = seen.get(c["label"], 0) + 1
    dup = [k for k, v in seen.items() if v > 1]
    order = [int(m.group(1)) for m in hits]
    issues = []
    if not hits:
        issues.append("no_exercise_heading")
    if order != sorted(order):
        issues.append("exercise_order_not_monotonic")
    if dup:
        issues.append("duplicate_heading")
    if any("block_contains_another_exercise" in c["flags"] for c in chunks):
        issues.append("chunk_bleed")
    return {"pdf": str(pdf), "pages": col_pages, "two_column": two_col,
            "mode": mode, "row_inversions": row_inv, "col_inversions": col_inv,
            "exercises": order, "chunks": chunks, "issues": issues}


def report(info: dict) -> int:
    print(f"file   : {info['pdf']}")
    for i, p in enumerate(info["pages"], 1):
        print(f"page {i} : {p['columns']} column(s), {p['lines']} lines, "
              f"cross={p.get('cross', 0)}, left={p.get('left_share')}, right={p.get('right_share')}")
    print(f"reading: {info['mode']} text (raw layout inversions={info['row_inversions']}, "
          f"column rebuild inversions={info['col_inversions']})")
    print(f"found  : {len(info['chunks'])} exercise block(s) {info['exercises']}")
    for c in info["chunks"]:
        flag = ("  <-- " + ", ".join(c["flags"])) if c["flags"] else ""
        print(f"  Exercice {c['label']:<3} {c['chars']:>5} chars  {c['head'][:60]}{flag}")
    if info["issues"]:
        print("issues : " + ", ".join(info["issues"]))
        return 2
    print("issues : none")
    return 0


if __name__ == "__main__":
    import sys

    print(json.dumps(check(sys.argv[1]), ensure_ascii=False, indent=2))
