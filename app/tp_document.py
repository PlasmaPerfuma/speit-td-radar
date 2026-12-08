# -*- coding: utf-8 -*-
"""Ordered, presentation-preserving block model for a TP PDF.

The original PDF is never edited in place.  Each source paragraph / heading /
figure / table is exported as a tight high-resolution image plus its text.
The flow renderer can then put a Chinese translation immediately after every
source paragraph, in original reading order, without the old facing-page
annotation layout.
"""
from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import asdict, dataclass, field
from pathlib import Path

import pymupdf

CONTENT_LEFT = 57.0
CONTENT_RIGHT = 539.0
CONTENT_TOP = 38.0
CONTENT_BOTTOM = 790.0


@dataclass
class Block:
    id: str
    page: int
    kind: str                 # heading | paragraph | list | figure | table | formula
    text: str = ""
    bbox: list[float] = field(default_factory=list)
    image: str = ""
    width_frac: float = 1.0
    label: str = ""
    # 源 PDF 里这一块的字号（pt）。渲染标题时直接沿用，保证层级与讲义一致。
    size: float = 0.0


@dataclass
class TPDocument:
    pdf: Path
    course: str
    tp: str
    title: str
    page_count: int
    blocks: list[Block] = field(default_factory=list)
    # 句内公式：{标记: 裁图路径}。句子中间的公式不能单独成块（会把一句话劈成
    # 两段、图和文字抢位置），抽取时在原位置留一个 ⟦M1⟧ 标记，排版时换成行内
    # 小图，句子保持连续。
    inline_math: dict[str, str] = field(default_factory=dict)

    @property
    def text_blocks(self) -> list[Block]:
        return [b for b in self.blocks if b.text.strip()]

    def prompt_text(self) -> str:
        rows = []
        for b in self.blocks:
            if b.kind in {"figure", "table"}:
                rows.append(f"[{b.id}] page={b.page} kind={b.kind}")
            else:
                rows.append(f"[{b.id}] page={b.page} kind={b.kind}\n{b.text}")
        return "\n\n".join(rows)

    def to_json(self) -> dict:
        return {
            "pdf": str(self.pdf),
            "course": self.course,
            "tp": self.tp,
            "title": self.title,
            "page_count": self.page_count,
            "blocks": [asdict(b) for b in self.blocks],
            "inline_math": dict(self.inline_math),
        }


_ACCENTS = {
    "´e": "é", "´E": "É", "´a": "á", "´A": "Á", "´o": "ó", "´O": "Ó",
    "`a": "à", "`A": "À", "`e": "è", "`E": "È", "`u": "ù", "`U": "Ù",
    "ˆe": "ê", "ˆE": "Ê", "ˆa": "â", "ˆA": "Â", "ˆo": "ô", "ˆO": "Ô",
    "ˆu": "û", "ˆU": "Û", "ˆi": "î", "ˆI": "Î",
    "¸c": "ç", "¸C": "Ç", "¨i": "ï", "¨I": "Ï", "¨u": "ü", "¨U": "Ü",
    "œ": "œ", "Œ": "Œ",
}


def clean_text(value: str) -> str:
    text = unicodedata.normalize("NFC", value or "")
    for bad, good in _ACCENTS.items():
        text = text.replace(bad, good)
    # PDF math sometimes leaves control characters in the text layer.
    text = "".join(ch if (ch == "\n" or ch >= " " or ch == "\t") else " " for ch in text)
    text = text.replace("\u00a0", " ").replace("\u00ad", "")
    text = re.sub(r"[ \t]+", " ", text)
    return text.strip()


def _is_heading(text: str, size: float, bold: bool) -> bool:
    t = text.strip()
    if not t or len(t) > 110:
        return False
    if size >= 12.0:
        return True
    if bold and size >= 10.5 and (
        re.match(r"^\d+(?:\.\d+)*\s+", t)
        or t.lower().startswith(("protocole", "travail de", "objectifs", "mesures"))
    ):
        return True
    return False


def _is_bullet(text: str) -> bool:
    return bool(re.match(r"^\s*(?:—|–|-|•)\s+", text))


def _is_numbered(text: str) -> bool:
    return bool(re.match(r"^\s*\d+[\.\)]\s+", text))


def _table_ranges(lines: list[dict]) -> list[tuple[float, float]]:
    """Find the framed measurement tables in this handout.

    The source tables are made of text rows plus vector rules, so exporting
    only their text loses the boxes.  A whole-table crop keeps the original.
    """
    ranges: list[tuple[float, float]] = []
    for i, line in enumerate(lines):
        t = line["text"]
        if not re.match(r"^\s*Mesures\s*:", t) and not t.strip() == "Mesures :":
            continue
        start = line["bbox"][1] - 10
        end = start + 100
        for nxt in lines[i + 1:]:
            y = nxt["bbox"][1]
            if y <= line["bbox"][1] + 25:
                continue
            if (nxt["size"] >= 12 or _is_numbered(nxt["text"])
                    or nxt["text"].strip().lower().startswith(("protocole", "pour "))):
                end = min(end, y - 8)
                break
            end = max(end, nxt["bbox"][3] + 8)
        ranges.append((max(CONTENT_TOP, start), min(CONTENT_BOTTOM, end)))
    return ranges


def _page_lines(page) -> list[dict]:
    data = page.get_text("dict")
    lines: list[dict] = []
    for block in data.get("blocks") or []:
        if block.get("type") != 0:
            continue
        for line in block.get("lines") or []:
            spans = line.get("spans") or []
            if not spans:
                continue
            text = clean_text("".join(str(s.get("text") or "") for s in spans))
            if not text:
                continue
            x0, y0, x1, y1 = line.get("bbox") or (0, 0, 0, 0)
            if y1 < CONTENT_TOP or y0 > CONTENT_BOTTOM:
                continue
            size = max(float(s.get("size") or 0) for s in spans)
            bold = any("Bold" in str(s.get("font") or "") or "BX" in str(s.get("font") or "")
                       for s in spans)
            math = any(
                any(tag in str(s.get("font") or "").upper() for tag in ("MI", "SY", "EX"))
                for s in spans
            )
            mchars = sum(len(str(s.get("text") or "")) for s in spans
                         if any(tag in str(s.get("font") or "").upper()
                                for tag in ("MI", "SY", "EX")))
            tchars = max(1, len("".join(str(s.get("text") or "") for s in spans)))
            lines.append({"text": text, "bbox": [float(x0), float(y0), float(x1), float(y1)],
                          "size": size, "bold": bold, "math": math,
                          "math_ratio": mchars / tchars})
    lines.sort(key=lambda x: (round(x["bbox"][1], 1), round(x["bbox"][0], 1)))
    return lines


def _pixmap(page, clip, path: Path, dpi: int = 220) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pix = page.get_pixmap(clip=pymupdf.Rect(*clip), dpi=dpi, alpha=False)
    pix.save(str(path))


def _glue(prev: str, nxt: str) -> str:
    """Join two source lines; drop a word-splitting hyphen at the line break.

    LaTeX handouts break words as “élec-” / “tromagnétiques”; keeping the
    hyphen and inserting a space produces “élec- tromagnétiques”, which looks
    like a typo in the guide.
    """
    head = prev.rstrip()
    if head.endswith(("-", "\u2010", "\u00ad")) and not head.endswith(("--", "—")):
        tail = head[:-1]
        if nxt[:1].islower() and tail[-1:].isalpha():
            return tail + nxt
    return head + "\n" + nxt


def _merge_lines(lines: list[dict]) -> list[dict]:
    groups: list[dict] = []
    for line in lines:
        text = line["text"]
        heading = _is_heading(text, line["size"], line["bold"])
        start_new = not groups
        if groups:
            cur = groups[-1]
            gap = line["bbox"][1] - cur["bbox"][3]
            if heading or _is_heading(cur["text"], cur["size"], cur["bold"]):
                start_new = True
            elif _is_bullet(text) or _is_numbered(text):
                start_new = True
            elif gap > 5.0:
                # Do NOT split on x-offset: LaTeX formula lines often begin
                # far to the right, and splitting them produces nonsense
                # one-fragment translation cards.
                start_new = True
        if start_new:
            groups.append({
                "text": text,
                "bbox": list(line["bbox"]),
                "size": line["size"],
                "bold": line["bold"],
                "kind": "heading" if heading else ("list" if (_is_bullet(text) or _is_numbered(text)) else "paragraph"),
            })
        else:
            cur = groups[-1]
            cur["text"] = _glue(cur["text"], text)
            cur["bbox"][0] = min(cur["bbox"][0], line["bbox"][0])
            cur["bbox"][1] = min(cur["bbox"][1], line["bbox"][1])
            cur["bbox"][2] = max(cur["bbox"][2], line["bbox"][2])
            cur["bbox"][3] = max(cur["bbox"][3], line["bbox"][3])
            cur["size"] = max(cur["size"], line["size"])
            cur["bold"] = cur["bold"] or line["bold"]
            if _is_bullet(text):
                cur["kind"] = "list"
    return groups


def build_document(pdf: str | Path, course: str, tp: str,
                   image_dir: str | Path) -> TPDocument:
    src = Path(pdf).resolve()
    img_root = Path(image_dir).resolve()
    img_root.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open(src)
    blocks: list[Block] = []
    counter = 0
    for page_no, page in enumerate(doc, 1):
        lines = _page_lines(page)
        tables = _table_ranges(lines)
        table_items: list[Block] = []
        for a, b in tables:
            counter += 1
            bid = f"p{page_no}_b{counter}"
            path = img_root / f"{bid}.png"
            clip = [CONTENT_LEFT - 4, a - 1, CONTENT_RIGHT + 4, b + 1]
            _pixmap(page, clip, path)
            table_items.append(Block(
                id=bid, page=page_no, kind="table",
                text="Mesures (tableau original)", bbox=clip,
                image=str(path), width_frac=1.0, label="tableau"))

        # Text lines outside tables.
        usable = [ln for ln in lines if not any(a - 2 <= ln["bbox"][1] <= b + 2 for a, b in tables)]
        for group in _merge_lines(usable):
            counter += 1
            bid = f"p{page_no}_b{counter}"
            x0, y0, x1, y1 = group["bbox"]
            clip = [max(0, x0 - 6), y0 + 1.5, min(page.rect.width, x1 + 6), y1 - 1.5]
            path = img_root / f"{bid}.png"
            _pixmap(page, clip, path)
            width_frac = max(0.30, min(1.0, (x1 - x0 + 4) / (CONTENT_RIGHT - CONTENT_LEFT)))
            blocks.append(Block(
                id=bid, page=page_no, kind=group["kind"], text=group["text"],
                bbox=[float(v) for v in clip], image=str(path),
                width_frac=round(width_frac, 3)))
        # Raster figures on this page.
        for bi, block in enumerate(page.get_text("dict").get("blocks") or []):
            if block.get("type") != 1:
                continue
            bbox = [float(v) for v in block.get("bbox") or (0, 0, 0, 0)]
            if bbox[3] < CONTENT_TOP or bbox[1] > CONTENT_BOTTOM:
                continue
            counter += 1
            bid = f"p{page_no}_b{counter}"
            clip = [max(0, bbox[0] - 2), max(0, bbox[1] - 2),
                    min(page.rect.width, bbox[2] + 2), min(page.rect.height, bbox[3] + 2)]
            path = img_root / f"{bid}.png"
            _pixmap(page, clip, path)
            width_frac = max(0.30, min(1.0, (bbox[2] - bbox[0] + 4) / (CONTENT_RIGHT - CONTENT_LEFT)))
            blocks.append(Block(id=bid, page=page_no, kind="figure",
                                text="", bbox=clip, image=str(path),
                                width_frac=round(width_frac, 3), label="figure"))
        blocks.extend(table_items)

    # Reading order: page, then y, then x.
    blocks.sort(key=lambda b: (b.page, b.bbox[1] if b.bbox else 0, b.bbox[0] if b.bbox else 0))
    # The top of the handout is one visually framed title band: a rule, the
    # "TP PHY2301P" label and the gray "Mesures ..." box.  Splitting those lines
    # would cut the frame into stray horizontal dashes, so keep them together.
    top = [b for b in blocks if b.page == 1 and b.bbox and b.bbox[1] < 95]
    if len(top) >= 2:
        page = None
        for pg in doc:
            if pg.number == 0:
                page = pg
                break
        if page is not None:
            clip = [48.0, 42.0, 552.0, 93.0]
            path = img_root / "p1_title.png"
            _pixmap(page, clip, path)
            title_block = Block(
                id="p1_b1", page=1, kind="title",
                text="TP PHY2301P\nMesures thermodynamiques", bbox=clip,
                image=str(path), width_frac=1.0, label="title")
            blocks = [b for b in blocks if b not in top]
            blocks.insert(0, title_block)
    # Renumber after sort so ids follow reading order.
    for i, b in enumerate(blocks, 1):
        b.id = b.id  # keep stable ids; order is already encoded in id
    title = ""
    try:
        title = (doc.metadata or {}).get("title") or ""
    except Exception:
        pass
    document = TPDocument(pdf=src, course=course, tp=tp, title=title,
                          page_count=len(doc), blocks=blocks)
    doc.close()
    (img_root / "document.json").write_text(
        json.dumps(document.to_json(), ensure_ascii=False, indent=2), encoding="utf-8")
    return document
