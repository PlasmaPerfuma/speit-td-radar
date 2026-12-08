# -*- coding: utf-8 -*-
"""Rebuild a handout's exercise statements from the page image.

Why this exists.  The Séries handouts (TD7–TD12) are typeset with Type3 fonts
that carry no ToUnicode map: the PDF text layer loses every binary operator.
"∫_0^{+∞}(arctan(x+1)−arctan(x))dx" extracts as "parctanpx 1q / arctanpxqqdx.",
and a language model handed that text does not report "unreadable" -- it
rewrites the exercise as the textbook problem it resembles.  Séries TD12 came
out with 5 of 6 exercises wrong this way (Ex5 vanished, Ex1 swallowed Ex5).

So when the text layer is provably broken we do not hand it to the analyser at
all.  We crop each exercise by page geometry, transcribe it with the vision
model (statements.py), and hand *that* verbatim text to the analyser.  After
the analysis we overwrite the displayed statement with the transcript, so the
French the student reads is always what the page says; the model only supplies
the reasoning and the solutions, and every exercise/sub-question must line up.

Geometry.  Lines are grouped the way the PDF stores blocks (left column blocks,
then right column blocks, in stream order), and an exercise owns every block
from its "Exercice N" heading to the next heading.  Sorting blocks by y instead
would put Exercice 2's integral (it rises above the heading line) into
Exercice 1 -- that is exactly the bug this module replaces.
"""
from __future__ import annotations

import io
import json
import re
from pathlib import Path

import pymupdf
from PIL import Image

import statements

HEAD_RE = re.compile(r"^\s*Exercice\s+(\d+)\s*[.:]?", re.I)
LABEL_RE = re.compile(r"^\s*(\d+)\s*[.)]\s")
DPI = 180
FOOTER_FRACTION = 0.90   # "SPEIT / page number / Shanghai" live below this line
GAP_PX = 10
PAD_X = 3.0
PAD_Y = 4.0

MATH_HINTS = re.compile(
    r"(?i)\barctan\b|\blim\b|intégrale|\bsin\b|\bcos\b|\bln\b|\bexp\b|\bsuite\b")


def text_trust(text: str) -> dict:
    """Is the pdftotext layer usable?

    The Type3 handouts lose every "+" and every "=" -- the operators are drawn
    from a font whose glyphs have no character code.  On a page that clearly
    contains mathematics, a text layer with zero "+" is not a page without
    additions, it is a text layer that dropped them.
    """
    chars = len(text) or 1
    plus = text.count("+")
    eq = text.count("=")
    math = len(MATH_HINTS.findall(text))
    trusted = not (math >= 3 and plus == 0)
    reason = ""
    if not trusted:
        reason = f"数学符号丢失（+ 出现 {plus} 次、= 出现 {eq} 次，数学线索 {math} 处）"
    return {"chars": chars, "plus": plus, "eq": eq, "math": math,
            "trusted": trusted, "reason": reason}


def _blocks(page) -> list[dict]:
    height = page.rect.height
    mid = page.rect.width / 2.0
    out: list[dict] = []
    for block in page.get_text("dict").get("blocks", []):
        lines = []
        size = 0.0
        for line in block.get("lines", []):
            text = "".join(s.get("text", "") for s in line.get("spans", [])).strip()
            if text:
                lines.append((text, tuple(line["bbox"])))
            for span in line.get("spans", []):
                size = max(size, float(span.get("size") or 0.0))
        if not lines:
            continue
        x0, y0, x1, y1 = block["bbox"]
        if y0 > height * FOOTER_FRACTION:
            continue
        out.append({"bbox": (float(x0), float(y0), float(x1), float(y1)),
                    "lines": lines, "size": size,
                    "col": 0 if (x0 + x1) / 2 < mid else 1})
    return out


def _is_section_title(block: dict) -> bool:
    """A bold divider ("Équivalents", "Suites de fonctions"), not a question."""
    if len(block["lines"]) != 1:
        return False
    text = block["lines"][0][0]
    if block.get("size", 0) < 11.5 or len(text) > 60:
        return False
    return not text.rstrip().endswith((".", "?", ":", "！"))


def regions(pdf: Path | str) -> list[dict]:
    """One region per exercise: (page, column) rectangles in reading order."""
    doc = pymupdf.open(str(pdf))
    found: list[dict] = []
    current: dict | None = None
    for page_no, page in enumerate(doc):
        for block in _blocks(page):
            match = HEAD_RE.match(block["lines"][0][0])
            if match:
                current = {"no": int(match.group(1)), "pages": set(), "blocks": []}
                found.append(current)
            elif _is_section_title(block):
                continue
            if current is None:
                continue
            current["blocks"].append((page_no, block))
            current["pages"].add(page_no)
    doc.close()
    for region in found:
        rects: dict[tuple[int, int], list[float]] = {}
        labels: list[str] = []
        for page_no, block in region["blocks"]:
            key = (page_no, block["col"])
            x0, y0, x1, y1 = block["bbox"]
            box = rects.get(key)
            if box is None:
                rects[key] = [x0, y0, x1, y1]
            else:
                box[0] = min(box[0], x0)
                box[1] = min(box[1], y0)
                box[2] = max(box[2], x1)
                box[3] = max(box[3], y1)
            for text, _bbox in block["lines"]:
                hit = LABEL_RE.match(text)
                if hit:
                    labels.append(f"{hit.group(1)}.")
        region["rects"] = [(page_no, col, box) for (page_no, col), box in sorted(rects.items())]
        region["labels"] = labels
        region.pop("blocks", None)
        region["pages"] = sorted(region["pages"])
    found.sort(key=lambda r: r["no"])
    return found


def crop(pdf: Path | str, region: dict, out_png: Path | str, dpi: int = DPI) -> Path:
    """Stack the region's column crops into one image, top to bottom."""
    out_png = Path(out_png)
    out_png.parent.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open(str(pdf))
    tiles: list[Image.Image] = []
    for page_no, _col, box in region["rects"]:
        page = doc[page_no]
        mid = page.rect.width / 2.0
        x0, y0, x1, y1 = box
        x0 = max(0.0, x0 - PAD_X)
        x1 = min(page.rect.width, x1 + PAD_X)
        if _col == 0:
            x1 = min(x1, mid)
        else:
            x0 = max(x0, mid)
        rect = pymupdf.Rect(x0, max(0.0, y0 - PAD_Y), x1, min(page.rect.height, y1 + PAD_Y))
        pix = page.get_pixmap(clip=rect, dpi=dpi)
        tiles.append(Image.open(io.BytesIO(pix.tobytes("png"))).convert("RGB"))
    doc.close()
    width = max(tile.width for tile in tiles)
    height = sum(tile.height for tile in tiles) + GAP_PX * (len(tiles) - 1)
    canvas = Image.new("RGB", (width, height), "white")
    offset = 0
    for tile in tiles:
        canvas.paste(tile, (0, offset))
        offset += tile.height + GAP_PX
    canvas.save(str(out_png))
    return out_png


def check_transcript(region: dict, data: dict) -> list[str]:
    items = data.get("statement_items") or []
    problems: list[str] = []
    blob = json.dumps(items, ensure_ascii=False)
    if "[[UNREADABLE]]" in blob or "[[UNREADABLE]]" in str(data.get("note_fr") or ""):
        problems.append("含 [[UNREADABLE]]")
    expected = len(region.get("labels") or [])
    if expected and len(items) != expected:
        problems.append(f"图上 {expected} 个小问，转录 {len(items)} 个")
    if not items and not (data.get("statement_intro_fr") or "").strip():
        problems.append("转录为空")
    return problems


# Vision transcription slips that are never valid French in a maths handout.
# Kept deliberately short: only wrong word forms, never maths.
FRENCH_FIXES = [
    ("Pout ", "Pour "),
    ("Á l'aide", "À l'aide"),
    ("Á ", "À "),
]


def _fix_french(text: str) -> str:
    for wrong, right in FRENCH_FIXES:
        text = text.replace(wrong, right)
    # Display-math delimiters are not used anywhere downstream: normalise them
    # to inline $...$ so the statement matches the rest of the pipeline.
    text = re.sub(r"\\\[(.+?)\\\]",
                  lambda m: "$" + re.sub(r"\s+", " ", m.group(1)).strip() + "$",
                  text, flags=re.S)
    text = re.sub(r"\\\((.+?)\\\)",
                  lambda m: "$" + re.sub(r"\s+", " ", m.group(1)).strip() + "$",
                  text, flags=re.S)
    return text


def _normalize_transcript(region: dict, data: dict) -> dict:
    """A single unnumbered question belongs to the intro, not to item "1."."""
    data["statement_intro_fr"] = _fix_french(data.get("statement_intro_fr") or "")
    for item in data.get("statement_items") or []:
        item["text_fr"] = _fix_french(item.get("text_fr") or "")
    items = data.get("statement_items") or []
    if not region.get("labels") and len(items) == 1:
        if not (items[0].get("label_fr") or "").strip():
            intro = (data.get("statement_intro_fr") or "").strip()
            text = (items[0].get("text_fr") or "").strip()
            data["statement_intro_fr"] = (intro + " " + text).strip()
            data["statement_items"] = []
    return data


def transcribe_region(pdf: Path | str, region: dict, outdir: Path | str,
                      td: str = "", model: str | None = None) -> dict:
    outdir = Path(outdir)
    png = crop(pdf, region, outdir / f"ex{region['no']}.png")
    no = f"Exercice {region['no']}"
    data, usage = statements.transcribe(png, no, td, model)
    data = _normalize_transcript(region, data)
    problems = check_transcript(region, data)
    if problems:
        retry, usage2 = statements.transcribe(png, no, td, model)
        retry = _normalize_transcript(region, retry)
        for key, val in usage2.items():
            if isinstance(val, int) and isinstance(usage.get(key), int):
                usage[key] += val
        retry_problems = check_transcript(region, retry)
        if len(retry_problems) < len(problems):
            data, problems = retry, retry_problems
    return {"no": region["no"], "image": str(png), "transcript": data,
            "usage": usage, "problems": problems}


def _pdf_sha(pdf: Path | str) -> str:
    import hashlib
    return hashlib.sha256(Path(pdf).read_bytes()).hexdigest()


def build_source(pdf: Path | str, course: str, td: str, outdir: Path | str,
                 model: str | None = None, log=print) -> tuple[str, list[dict], dict]:
    """Transcribe every exercise and return the analyser source text."""
    outdir = Path(outdir)
    vision_dir = outdir / "vision"
    vision_dir.mkdir(parents=True, exist_ok=True)
    sha = _pdf_sha(pdf)
    cache_path = vision_dir / "transcripts.json"
    if cache_path.exists():
        try:
            cache = json.loads(cache_path.read_text(encoding="utf-8"))
        except ValueError:
            cache = None
        if isinstance(cache, dict) and cache.get("pdf_sha256") == sha:
            cached = cache.get("results") or []
            if cached and not any(item.get("problems") for item in cached):
                log(f"[vision] reuse transcripts for {len(cached)} exercises")
                return to_source(cached), cached, {
                    "prompt_tokens": 0, "completion_tokens": 0,
                    "total_tokens": 0, "calls": 0}
    regions_list = regions(pdf)
    results: list[dict] = []
    usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "calls": 0}
    for region in regions_list:
        item = transcribe_region(pdf, region, vision_dir, td, model)
        for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
            usage[key] += int(item["usage"].get(key) or 0)
        usage["calls"] += 1
        log(f"[vision] Exercice {region['no']}: {len(item['transcript'].get('statement_items') or [])} "
            f"小问，问题 {item['problems'] or '无'}")
        results.append(item)
    text = to_source(results)
    (outdir / "source_vision.txt").write_text(text, encoding="utf-8")
    (vision_dir / "transcripts.json").write_text(
        json.dumps({"pdf_sha256": sha, "results": results},
                   ensure_ascii=False, indent=2), encoding="utf-8")
    return text, results, usage


def to_source(results: list[dict]) -> str:
    parts: list[str] = []
    for item in sorted(results, key=lambda r: r["no"]):
        data = item["transcript"]
        lines = [f"Exercice {item['no']}."]
        intro = (data.get("statement_intro_fr") or "").strip()
        if intro:
            lines.append(intro)
        for position, sub in enumerate(data.get("statement_items") or [], 1):
            label = (sub.get("label_fr") or "").strip() or f"{position}."
            text = (sub.get("text_fr") or "").strip()
            if text:
                lines.append(f"{label} {text}")
        note = (data.get("note_fr") or "").strip()
        if note:
            lines.append(note)
        parts.append("\n".join(lines))
    return "\n\n".join(parts) + "\n"


def _number(label: object) -> int | None:
    hit = re.search(r"\d+", str(label or ""))
    return int(hit.group(0)) if hit else None


def reconcile(data: dict, results: list[dict]) -> list[str]:
    """Make the displayed statement equal to the transcript.

    The analyser is only trusted for reasoning and solutions.  Anything it says
    about the French statement is replaced, and its sub-questions must still
    cover every numbered item of the page.
    """
    issues: list[str] = []
    by_no = {item["no"]: item["transcript"] for item in results}
    seen: set[int] = set()
    for exercise in data.get("exercises", []):
        number = _number(exercise.get("no"))
        if number is None or number not in by_no:
            issues.append(f"多出图之外的题：{exercise.get('no')}")
            continue
        seen.add(number)
        verified = by_no[number]
        intro = (verified.get("statement_intro_fr") or "").strip()
        items = [sub for sub in (verified.get("statement_items") or [])
                 if (sub.get("text_fr") or "").strip()]

        old_items = exercise.get("statement_items") or []
        new_items: list[dict] = []
        for position, sub in enumerate(items):
            label = (sub.get("label_fr") or f"{position + 1}.").strip()
            item = {"label_fr": label, "text_fr": (sub.get("text_fr") or "").strip()}
            if position < len(old_items) and old_items[position].get("text_zh"):
                item["text_zh"] = old_items[position]["text_zh"]
            new_items.append(item)
        exercise["statement_intro_fr"] = intro
        exercise["statement_items"] = new_items
        if not items:
            # Single-question exercise: the whole statement is the intro.
            exercise["statement_fr"] = intro
            if not (exercise.get("statement_intro_zh") or "").strip():
                zh_parts = [str(item.get("text_zh") or "").strip() for item in old_items]
                zh_parts = [part for part in zh_parts if part]
                if zh_parts:
                    exercise["statement_intro_zh"] = " ".join(zh_parts)
                    exercise["statement_zh"] = " ".join(zh_parts)
            subquestions = exercise.get("subquestions") or []
            if len(subquestions) == 1 and not (subquestions[0].get("label_fr") or "").strip():
                subquestions[0]["label_fr"] = intro

        by_label = {}
        for position, sub in enumerate(items, 1):
            key = _number(sub.get("label_fr")) or position
            by_label[key] = sub
        used: set[int] = set()
        for position, sub in enumerate(exercise.get("subquestions") or [], 1):
            key = _number(sub.get("label_fr")) or position
            verified_item = by_label.get(key)
            if verified_item is None:
                continue
            label = (verified_item.get("label_fr") or "").strip()
            text = (verified_item.get("text_fr") or "").strip()
            sub["label_fr"] = f"{label} {text}".strip()
            used.add(key)
        missing = sorted(set(by_label) - used)
        if items and missing:
            issues.append(f"Exercice {number}：小问 {missing} 没有对应解答"
                          f"（模型给了 {len(exercise.get('subquestions') or [])} 问，图上 {len(items)} 问）")
    for number in sorted(set(by_no) - seen):
        issues.append(f"Exercice {number} 整题缺失")
    return issues
