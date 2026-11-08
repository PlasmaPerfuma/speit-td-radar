# -*- coding: utf-8 -*-
"""Extract text from a TP sujet PDF (and optional PPT handout PDF).

The TP Radar keeps the original PDF as the visual base.  This module only
produces a page-numbered transcript for the LLM and for locating annotations.
No OCR is attempted here; Canvas TP sujets are normally native-text PDFs.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class TPSource:
    pdf: Path
    course: str
    tp: str
    pages: list[str] = field(default_factory=list)
    ppt_pages: list[str] = field(default_factory=list)
    title: str = ""

    @property
    def text(self) -> str:
        out = []
        for i, page in enumerate(self.pages, 1):
            out.append(f"[[PAGE {i}]]\n{page.strip()}")
        return "\n\n".join(out)

    @property
    def ppt_text(self) -> str:
        out = []
        for i, page in enumerate(self.ppt_pages, 1):
            out.append(f"[[PPT PAGE {i}]]\n{page.strip()}")
        return "\n\n".join(out)


def _page_text(page) -> str:
    # "text" preserves line order and is generally cleaner than "blocks"
    # for two-column layouts; fall back to sorted blocks if empty.
    text = page.get_text("text") or ""
    if text.strip():
        return text
    blocks = page.get_text("blocks") or []
    blocks.sort(key=lambda b: (round(b[1], 1), round(b[0], 1)))
    return "\n".join(str(b[4]) for b in blocks if len(b) > 4)


def read_pdf(path: str | Path) -> tuple[list[str], str]:
    import pymupdf

    pdf = Path(path)
    with pymupdf.open(pdf) as doc:
        pages = [_page_text(page) for page in doc]
        title = ""
        try:
            title = (doc.metadata or {}).get("title") or ""
        except Exception:
            pass
    return pages, title


def extract(pdf: str | Path, course: str, tp: str,
            ppt: str | Path | None = None) -> TPSource:
    pages, title = read_pdf(pdf)
    ppt_pages: list[str] = []
    if ppt:
        ppt_pages, _ = read_pdf(ppt)
    return TPSource(pdf=Path(pdf), course=course, tp=tp,
                    pages=pages, ppt_pages=ppt_pages, title=title)


def guess_tp_label(filename: str, title: str = "") -> str:
    """Best-effort TP identifier; the caller can always override --tp."""
    stem = Path(filename).stem
    m = re.search(r"(?i)(?:^|[_\-\s])TP[_\-\s]?(\d+|[A-Za-z]+)", stem)
    if m:
        return "TP" + m.group(1)
    m = re.search(r"(?i)TP[_\-\s]?(\d+|[A-Za-z]+)", stem)
    if m:
        return "TP" + m.group(1)
    for text in (title, stem):
        m = re.search(r"(?i)TP\s*(?:de\s+)?([A-Za-zÀ-ÿ]+)", text)
        if m:
            return "TP_" + m.group(1).strip("_- ")
    return "TP"
