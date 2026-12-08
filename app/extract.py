# -*- coding: utf-8 -*-
"""PDF -> text.

Sources, in order:

1. ``pdftotext -layout``.  It keeps the *visual* layout, and on the LaTeX
   handouts used here it is also the only reader that keeps the math glyphs
   (``pdftotext -bbox-layout`` drops them: 695 chars vs 5638 on Séries TD11).
2. PyMuPDF text, only if pdftotext itself fails (Windows + non-ASCII paths).

The character-grid gutter rebuild that used to live here was removed on
2026-12-07: measured over the whole Canvas corpus it never changed the order of
any *trusted* document (algebra handouts are single-column; the "1" that appears
again at the end is a back-reference), while every document it did fix was a
Séries handout whose text layer is unrecoverable anyway.  Those are now
transcribed per exercise by ``vision_source`` -- see ``text_trust()`` below:
the layout of a broken text layer cannot be repaired, because the glyphs are
missing, not merely out of order.

Every decision is logged to ``logs/extract.log``: the previous version fell
back silently, which is why a badly ordered document reached the LLM unnoticed.
"""
from __future__ import annotations

import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

import paths

FALLBACKS = [
    r"C:\Users\admin\AppData\Local\Programs\MiKTeX\miktex\bin\x64\pdftotext.exe",
    r"C:\Users\admin\AppData\Local\Microsoft\WinGet\Packages\oschwartz10612.Poppler_Microsoft.Winget.Source_8wekyb3d8bbwe\poppler-25.07.0\Library\bin\pdftotext.exe",
]

_EX_RE = re.compile(r"(?i)exercice\s*(\d+)")


def log(message: str) -> None:
    """Append one line to logs/extract.log (best effort, never fatal)."""
    try:
        paths.LOGS.mkdir(parents=True, exist_ok=True)
        with (paths.LOGS / "extract.log").open("a", encoding="utf-8") as fh:
            fh.write(f"{datetime.now().isoformat(timespec='seconds')} {message}\n")
    except OSError:
        pass


def find_pdftotext() -> str:
    exe = shutil.which("pdftotext")
    if exe:
        return exe
    for candidate in FALLBACKS:
        if Path(candidate).is_file():
            return candidate
    raise RuntimeError("pdftotext not found")


def _pymupdf_text(pdf: Path | str) -> str:
    try:
        import pymupdf
    except Exception:  # noqa: BLE001
        return ""
    try:
        doc = pymupdf.open(str(pdf))
        parts = [page.get_text("text") for page in doc]
        doc.close()
        return "\n".join(parts)
    except Exception:  # noqa: BLE001
        return ""


def exercise_order(text: str) -> list[int]:
    return [int(m.group(1)) for m in _EX_RE.finditer(text)]


def inversions(text: str) -> int:
    """How many times the exercise number goes backwards (0 = reading order ok)."""
    nums = exercise_order(text)
    return sum(1 for a, b in zip(nums, nums[1:]) if b < a)


def extract(pdf: Path | str, txt: Path | str) -> str:
    pdf, txt = Path(pdf), Path(txt)
    txt.parent.mkdir(parents=True, exist_ok=True)
    cmd = [find_pdftotext(), "-layout", "-enc", "UTF-8", str(pdf), str(txt)]
    proc = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if proc.returncode:
        # Poppler on Windows cannot open some paths with non-ASCII names
        # ("I/O Error: Couldn't open file").  Fall back to PyMuPDF instead of
        # failing the whole document.
        fallback = _pymupdf_text(pdf)
        if fallback.strip():
            log(f"{pdf.name}: pdftotext failed rc={proc.returncode}; PyMuPDF fallback "
                f"({len(fallback)} chars, order={exercise_order(fallback)})")
            txt.write_text(fallback, encoding="utf-8")
            return fallback
        raise RuntimeError(f"pdftotext failed with exit code {proc.returncode}")
    layout = txt.read_text(encoding="utf-8", errors="replace")
    before = inversions(layout)

    ordered = _pymupdf_text(pdf)
    if ordered and before and not inversions(ordered) \
            and len(ordered) >= 0.6 * len(layout):
        log(f"{pdf.name}: using PyMuPDF text (order {exercise_order(layout)} -> "
            f"{exercise_order(ordered)})")
        txt.write_text(ordered, encoding="utf-8")
        return ordered

    if before:
        log(f"{pdf.name}: WARNING keeping scrambled order {exercise_order(layout)}")
    return layout
