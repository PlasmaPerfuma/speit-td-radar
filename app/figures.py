# -*- coding: utf-8 -*-
"""Extract figures (raster or vector) from a TD PDF and attach them to exercises.

The old implementation used ``pdfimages`` and therefore missed vector circuit
diagrams. This version uses PyMuPDF to:

* collect embedded images and vector drawing bounds;
* merge nearby bounds into one visual figure;
* crop the rendered page around each figure (including its caption);
* assign the crop to the exercise heading immediately before it.

The cropped PNG is inserted by ``td_render`` directly below the translated
statement, so the original circuit / graph appears in the right question.
"""
from __future__ import annotations

import re
import shutil
import unicodedata
from pathlib import Path

import pymupdf


HEADING_RE = re.compile(r"(?i)^\s*(?:exercice|exercise)\b")
NUMBERED_HEADING_RE = re.compile(r"^\s*[0-9]+(?:\.[0-9]+)+\.\s+\S")
CAPTION_RE = re.compile(r"(?i)^\s*figure\s*\d+")
NUMBER_RE = re.compile(r"([0-9]+(?:\.[0-9]+)?)")

# A figure is usually at least this large; smaller marks are labels/formulas.
MIN_WIDTH = 50.0
MIN_HEIGHT = 35.0
MIN_AREA = 2000.0
MERGE_GAP = 24.0
RENDER_ZOOM = 2.5


def _line_text(line: dict) -> str:
    return "".join(span.get("text", "") for span in line.get("spans", [])).strip()


def _iter_lines(page: pymupdf.Page):
    for block in page.get_text("dict").get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            text = _line_text(line)
            if text:
                yield line, text, pymupdf.Rect(line["bbox"])


def _headings(doc: pymupdf.Document) -> list[dict]:
    headings: list[dict] = []
    for page_no, page in enumerate(doc, 1):
        for line, text, rect in _iter_lines(page):
            if len(text) > 180:
                continue
            size = max((span.get("size", 0) for span in line.get("spans", [])), default=0)
            is_named = bool(HEADING_RE.match(text))
            is_numbered = bool(NUMBERED_HEADING_RE.match(text)) and size >= 12
            if not (is_named or is_numbered):
                continue
            match = re.match(
                r"(?i)\s*(?:exercice|exercise)\s*([0-9]+(?:\.[0-9]+)?)", text
            )
            if match is None and is_numbered:
                match = re.match(r"\s*([0-9]+(?:\.[0-9]+)?)", text)
            headings.append(
                {
                    "page": page_no,
                    "y": rect.y0,
                    "text": text,
                    "number": match.group(1) if match else "",
                }
            )
    return headings


def _exercise_number(no: object) -> str:
    match = NUMBER_RE.search(str(no))
    return match.group(1) if match else ""


def _heading_owners(headings: list[dict], exercises: list[dict]) -> list[int]:
    """Map each source heading to the best matching LLM exercise."""
    owners: list[int] = []
    sequential = 0
    for heading in headings:
        target: int | None = None
        number = heading.get("number") or ""
        if number:
            for idx, exercise in enumerate(exercises):
                if _exercise_number(exercise.get("no", "")) == number:
                    target = idx
                    break
            if target is None:
                prefix = number + "."
                for idx, exercise in enumerate(exercises):
                    if _exercise_number(exercise.get("no", "")).startswith(prefix):
                        target = idx
                        break
        if target is None:
            target = min(sequential, len(exercises) - 1)
            sequential += 1
        else:
            sequential = max(sequential, target + 1)
        owners.append(target)
    return owners


def _candidate_boxes(page: pymupdf.Page) -> list[pymupdf.Rect]:
    """Collect image and drawing bounds that could belong to a figure."""
    boxes: list[pymupdf.Rect] = []
    page_height = page.rect.height

    for block in page.get_text("dict").get("blocks", []):
        if block.get("type") != 1:
            continue
        rect = pymupdf.Rect(block["bbox"])
        if rect.width >= 25 and rect.height >= 15:
            boxes.append(rect)

    for drawing in page.get_drawings():
        rect = pymupdf.Rect(drawing.get("rect", (0, 0, 0, 0)))
        if rect.width < 1 or rect.height < 1:
            continue
        # Drop running headers/footers, borders and horizontal rules.
        if rect.y0 < 70 or rect.y1 > page_height - 35:
            continue
        if rect.width > 500 and rect.height < 4:
            continue
        if rect.height > 700 and rect.width < 4:
            continue
        boxes.append(rect)

    return boxes


def _merge_boxes(boxes: list[pymupdf.Rect]) -> list[pymupdf.Rect]:
    """Merge overlapping or nearby boxes into figure-sized clusters."""
    merged = [pymupdf.Rect(box) for box in boxes]
    changed = True
    while changed:
        changed = False
        result: list[pymupdf.Rect] = []
        used = [False] * len(merged)
        for i, box in enumerate(merged):
            if used[i]:
                continue
            current = pymupdf.Rect(box)
            used[i] = True
            for j in range(i + 1, len(merged)):
                if used[j]:
                    continue
                other = merged[j]
                probe = pymupdf.Rect(
                    other.x0 - MERGE_GAP,
                    other.y0 - MERGE_GAP,
                    other.x1 + MERGE_GAP,
                    other.y1 + MERGE_GAP,
                )
                if current.intersects(probe):
                    current |= other
                    used[j] = True
                    changed = True
            result.append(current)
        merged = result
    return merged


def _figure_clusters(page: pymupdf.Page) -> list[pymupdf.Rect]:
    page_area = abs(page.rect.width * page.rect.height)
    figures: list[pymupdf.Rect] = []
    for rect in _merge_boxes(_candidate_boxes(page)):
        if rect.width < MIN_WIDTH or rect.height < MIN_HEIGHT:
            continue
        if abs(rect.width * rect.height) < MIN_AREA:
            continue
        # A whole-page scan or a large table is not a question figure.
        if abs(rect.width * rect.height) > page_area * 0.55:
            continue
        # Wide short bands are headers, frames or section rules, not figures.
        if (
            rect.width > page.rect.width * 0.78
            and rect.height < page.rect.height * 0.12
        ):
            continue
        figures.append(rect)
    figures.sort(key=lambda item: (round(item.y0, 1), round(item.x0, 1)))
    return figures


def _caption(page: pymupdf.Page, figure: pymupdf.Rect) -> tuple[str, pymupdf.Rect] | None:
    """Find a caption immediately below a figure and return text + bounds."""
    candidates: list[tuple[str, pymupdf.Rect]] = []
    for _line, text, rect in _iter_lines(page):
        if not CAPTION_RE.match(text):
            continue
        if rect.y0 < figure.y1 - 3 or rect.y0 > figure.y1 + 45:
            continue
        if rect.x1 < figure.x0 or rect.x0 > figure.x1:
            continue
        candidates.append((text, rect))
    if not candidates:
        return None
    return min(candidates, key=lambda item: item[1].y0)


def _owner_for(
    page_no: int,
    figure: pymupdf.Rect,
    headings: list[dict],
    owners: list[int],
) -> int:
    owner = owners[0] if owners else 0
    for heading, heading_owner in zip(headings, owners):
        if heading["page"] < page_no or (
            heading["page"] == page_no and heading["y"] <= figure.y0 + 6
        ):
            owner = heading_owner
    return owner


def _trim_top_sliver(page: pymupdf.Page, clip: pymupdf.Rect) -> pymupdf.Rect:
    """Drop a short stray text run (e.g. a question number) above the drawing.

    The figure cluster sometimes swallows a line that sits just above the
    drawing.  Rasterising that line produces a cut-off sliver at the top of the
    crop.  Probe the clip at 1 px/pt, and if a thin ink band is followed by a
    clear gap and then the real drawing, start the clip after the gap.
    """
    probe = page.get_pixmap(clip=clip, matrix=pymupdf.Matrix(1, 1), alpha=False)
    width, height, stride, channels = probe.width, probe.height, probe.stride, probe.n
    samples = probe.samples

    def row_has_ink(y: int) -> bool:
        base = y * stride
        for x in range(0, width, 2):
            i = base + x * channels
            if samples[i] < 235 or samples[i + 1] < 235 or samples[i + 2] < 235:
                return True
        return False

    rows = [row_has_ink(y) for y in range(height)]
    y = 0
    while y < height and not rows[y]:
        y += 1
    run_start = y
    while y < height and rows[y]:
        y += 1
    gap_start = y
    while y < height and not rows[y]:
        y += 1
    if y >= height:
        return clip
    band = gap_start - run_start
    gap = y - gap_start
    if band <= 14 and gap >= 5 and run_start < height * 0.35:
        return pymupdf.Rect(clip.x0, clip.y0 + y - 1, clip.x1, clip.y1)
    return clip


def attach(pdf: Path, out: Path, data: dict) -> list[dict]:
    """Extract visual figures and attach them to their exercise.

    Returns a compact summary for logging. Any failure is left to the caller;
    figure extraction must never block text/PDF generation.
    """
    exercises = data.get("exercises") or []
    if not exercises:
        return []
    # Cached analysis JSON already carries the figures of a previous run.
    # Re-attaching would append the same crop twice with an identical path,
    # which is exactly the "same figure printed twice" bug.  Rebuild from the
    # source PDF every time instead of trusting the cache.
    for exercise in exercises:
        exercise.pop("figures", None)

    doc = pymupdf.open(str(pdf))
    try:
        if doc.page_count <= 0:
            return []
        headings = _headings(doc)
        owners = _heading_owners(headings, exercises)

        figdir = out / "figures"
        if figdir.exists():
            shutil.rmtree(figdir, ignore_errors=True)
        figdir.mkdir(parents=True, exist_ok=True)

        attached: list[dict] = []
        for page_no, page in enumerate(doc, 1):
            for index, figure in enumerate(_figure_clusters(page), 1):
                caption = _caption(page, figure)
                # Do not rasterise the caption itself: ``td_render`` prints the
                # same caption below the image, and including it here duplicates
                # it. Keep a small bottom margin that stops before the caption.
                bottom = 6.0
                if caption is not None:
                    bottom = min(6.0, max(0.0, caption[1].y0 - figure.y1 - 1.0))
                clip = pymupdf.Rect(
                    figure.x0 - 6, figure.y0 - 6, figure.x1 + 6, figure.y1 + bottom
                )
                clip = clip & page.rect
                if clip.is_empty:
                    continue
                clip = _trim_top_sliver(page, clip)

                path = figdir / f"p{page_no}_{index}.png"
                pixmap = page.get_pixmap(
                    clip=clip,
                    matrix=pymupdf.Matrix(RENDER_ZOOM, RENDER_ZOOM),
                    alpha=False,
                )
                pixmap.save(str(path))

                target_index = _owner_for(page_no, figure, headings, owners)
                target_index = max(0, min(target_index, len(exercises) - 1))
                caption_text = (
                    unicodedata.normalize("NFKC", caption[0])
                    if caption
                    else f"原题图（第 {page_no} 页）"
                )
                item = {
                    "path": str(path.resolve()),
                    "page": page_no,
                    "width": round(clip.width, 1),
                    "height": round(clip.height, 1),
                    "caption": caption_text,
                }
                exercises[target_index].setdefault("figures", []).append(item)
                attached.append(
                    {"exercise": exercises[target_index].get("no", ""), **item}
                )
        return attached
    finally:
        doc.close()
