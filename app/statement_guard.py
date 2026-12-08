# -*- coding: utf-8 -*-
"""Deterministic source/statement guard for formula-heavy TD PDFs.

The goal is to catch the common failure mode where a two-column PDF is
flattened into text, formulas are split into fragments, and the LLM invents a
different statement.  The guard is local, deterministic, and does not add any
source images to the rendered document.
"""
from __future__ import annotations

import re
from pathlib import Path

import pymupdf

_FUNCS = (
    "sqrt", "ln", "exp", "sin", "cos", "tan",
    "arcsin", "arccos", "arctan", "sinh", "cosh", "tanh",
)
_FUNC_RE = re.compile(r"\\?(" + "|".join(_FUNCS) + r")(?![A-Za-z])", re.I)
_ITEM_RE = re.compile(r"^\s*(\d+)[.)](?:\s+|$)")
_EX_RE = re.compile(r"^\s*Exercice\s+(\d+)(?:\.(\d+))?\b", re.I)
# Some handouts do not print the word "Exercice" at all: the heading is just
# "5.1. Entraˆınement au calcul ...".  Physique 1 TD5 is written that way, so
# without this pattern every exercise reported "no matching source item".
# Two-level numbering is required, otherwise the numbered sub-questions
# ("1. Faites un schéma") would be read as exercise headings.
_EX2_RE = re.compile(r"^\s*(\d+)\.(\d+)\.\s+\S")
_NO_RE = re.compile(r"^\s*Exercice\s+(\d+)(?:\.(\d+))?\b", re.I)


def _blocks(pdf: Path) -> list[tuple[int, str, float, float, str]]:
    """Return (page, column, y, x, text) in column-aware reading order."""
    out = []
    with pymupdf.open(pdf) as doc:
        for pno, page in enumerate(doc, 1):
            mid = page.rect.width / 2
            rows = []
            for b in page.get_text("blocks"):
                x0, y0, x1, y1, text = b[0], b[1], b[2], b[3], b[4]
                if not str(text).strip():
                    continue
                col = "L" if (x0 + x1) / 2 < mid else "R"
                rows.append((0 if col == "L" else 1, y0, x0, str(text).strip()))
            rows.sort(key=lambda r: (r[0], r[1], r[2]))
            for col, y, x, text in rows:
                out.append((pno, "L" if col == 0 else "R", y, x, text))
    return out


def source_items(pdf: str | Path) -> tuple[dict[tuple[int, int], str],
                                        dict[tuple[int, int | None], str]]:
    """Map (exercise, item) -> source text and exercise -> all item text.

    The second dict is keyed by (major, minor) for a single exercise and by
    (major, None) for everything filed under that major number, so both the
    "Exercice 7" and the "5.1." heading styles resolve.
    """
    items: dict[tuple[int, int], str] = {}
    whole: dict[tuple[int, int | None], str] = {}
    ex: int | None = None
    minor: int | None = None
    item: int | None = None
    buf: list[str] = []

    def flush() -> None:
        nonlocal buf
        if ex is not None and buf:
            text = "\n".join(buf)
            if item is not None:
                items[(ex, item)] = text
            whole[(ex, minor)] = whole.get((ex, minor), "") + "\n" + text
            whole[(ex, None)] = whole.get((ex, None), "") + "\n" + text
        buf = []

    pending_ex = False
    for _page, _col, _y, _x, text in _blocks(Path(pdf)):
        # A block can contain several lines (often a heading + a sentence).
        for line in text.splitlines():
            if line.strip() == "Exercice":
                pending_ex = True
                continue
            if pending_ex:
                line = "Exercice " + line.strip()
                pending_ex = False
            m = _EX_RE.match(line)
            if m:
                flush()
                ex = int(m.group(1))
                minor = int(m.group(2)) if m.group(2) else None
                item = None
                continue
            m = _EX2_RE.match(line)
            if m:
                flush()
                ex, minor, item = int(m.group(1)), int(m.group(2)), None
                continue
            m = _ITEM_RE.match(line)
            if m and ex is not None:
                flush()
                item = int(m.group(1))
                buf = [line]
                continue
            if ex is not None:
                buf.append(line)
    flush()
    return items, whole


def _norm(s: str) -> str:
    s = s.replace("√", " sqrt ")
    # Canvas/pdfTeX extraction often turns a radical into a bare "?" before a
    # variable or bracket; treat that as sqrt too.
    s = re.sub(r"\?(?=[A-Za-z(])", " sqrt ", s)
    s = re.sub(r"\\(?:left|right|,|;|!|quad|qquad)", " ", s)
    return re.sub(r"\s+", " ", s).casefold()


def _funcs(s: str) -> set[str]:
    return {m.group(1).lower() for m in _FUNC_RE.finditer(_norm(s))}


def validate_statements(data: dict, pdf: str | Path) -> list[str]:
    """Return human-readable issues; empty list means statements look grounded.

    This is intentionally conservative: it checks function vocabulary, which
    reliably changes when a formula is misread.  Numeric checks are omitted
    because column extraction still contains stray page/quantity fragments.
    It does not try to parse LaTeX semantics.
    """
    items, whole = source_items(pdf)
    issues: list[str] = []
    for ex in data.get("exercises") or []:
        no = str(ex.get("no", ""))
        m = _NO_RE.match(no)
        if not m:
            continue
        major = int(m.group(1))
        minor = int(m.group(2)) if m.group(2) else None
        # Use the whole exercise, not the individual item: formula blocks are
        # often sorted just above their numbered line, so item slicing would
        # drop the actual integrand.  Function vocabulary per exercise is
        # stable enough to catch invented sqrt/ln/sin without false positives.
        src = whole.get((major, minor)) or whole.get((major, None)) or ""
        if not src and minor is not None:
            src = items.get((major, minor), "")
        if not src:
            issues.append(f"{no}: no matching source item")
            continue
        stmt = str(ex.get("statement_fr") or "")
        # Missing function vocabulary: generated math uses a function absent
        # from source.  If the source exercise has no recognizable function at
        # all, extraction is too weak to judge; skip instead of false-blocking.
        source_funcs = _funcs(src)
        missing = sorted(_funcs(stmt) - source_funcs) if source_funcs else []
        if missing:
            issues.append(f"{no}: generated functions not in source: {', '.join(missing)}")
        # Numeric literals are deliberately not compared here: column-aware
        # extraction still contains stray page/quantity fragments, so a
        # numeric difference is not reliable enough to fail a valid exercise.
        # Function vocabulary is a much cleaner signal (e.g. an invented sqrt).
    return issues


def structured_source(pdf: str | Path) -> str:
    """Column-aware source text for the automatic retry pass."""
    lines = []
    for page, col, _y, _x, text in _blocks(Path(pdf)):
        lines.append(f"[[PAGE {page} {col}]] {text}")
    return "\n".join(lines)
