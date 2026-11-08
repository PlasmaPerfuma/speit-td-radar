# -*- coding: utf-8 -*-
"""Render an annotated copy of the original TP PDF.

The original pages are copied unchanged and, after each page that has
annotations, one or more A4 annotation pages are inserted.  This preserves
the French wording, section order, figures and page layout far better than
rewriting the handout as a new guide.
"""
from __future__ import annotations

import re
from pathlib import Path
from xml.sax.saxutils import escape

from pypdf import PdfReader, PdfWriter
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    BaseDocTemplate, Frame, KeepTogether, PageBreak, PageTemplate,
    Paragraph, Spacer, Table, TableStyle,
)

TEAL = colors.HexColor("#2F6F6B")
TEAL_BG = colors.HexColor("#EEF6F5")
AMBER = colors.HexColor("#B7791F")
AMBER_BG = colors.HexColor("#FFF6E5")
BLUE = colors.HexColor("#3C5A8A")
BLUE_BG = colors.HexColor("#EEF3FA")
RED = colors.HexColor("#9B3A35")
RED_BG = colors.HexColor("#FBEDEC")
GREY = colors.HexColor("#666666")

FONT_BODY = "MSYH"
FONT_HEAD = "SIMHEI"
FONT_FR = "Helvetica-Oblique"

_pdfmetrics_ready = False


def _register_fonts() -> None:
    global _pdfmetrics_ready
    if _pdfmetrics_ready:
        return
    candidates = [
        (FONT_BODY, r"C:\Windows\Fonts\msyh.ttc"),
        (FONT_HEAD, r"C:\Windows\Fonts\simhei.ttf"),
    ]
    for name, path in candidates:
        try:
            pdfmetrics.registerFont(TTFont(name, path))
        except Exception:
            # Last resort: a built-in CJK font if present.
            pass
    _pdfmetrics_ready = True


def _styles():
    _register_fonts()
    base = getSampleStyleSheet()["BodyText"]
    return {
        "h1": ParagraphStyle("h1", parent=base, fontName=FONT_HEAD,
                             fontSize=18, leading=23, textColor=TEAL,
                             spaceAfter=3 * mm),
        "h2": ParagraphStyle("h2", parent=base, fontName=FONT_HEAD,
                             fontSize=11.5, leading=16, textColor=colors.black,
                             spaceBefore=2.2 * mm, spaceAfter=1.2 * mm),
        "body": ParagraphStyle("body", parent=base, fontName=FONT_BODY,
                               fontSize=9.1, leading=13.1, textColor=colors.black,
                               alignment=TA_LEFT, spaceAfter=1.2 * mm),
        "small": ParagraphStyle("small", parent=base, fontName=FONT_BODY,
                                fontSize=8.4, leading=12.0, textColor=GREY),
        # Use the CJK font here as well: these lines often have a short
        # Chinese label ("原文定位：") in front of the French anchor.  A
        # Latin-only font would turn the label into missing glyphs.
        "fr": ParagraphStyle("fr", parent=base, fontName=FONT_BODY,
                             fontSize=8.2, leading=11.5, textColor=GREY),
        "label": ParagraphStyle("label", parent=base, fontName=FONT_HEAD,
                                fontSize=8.2, leading=11.5, textColor=TEAL),
        "meta": ParagraphStyle("meta", parent=base, fontName=FONT_BODY,
                               fontSize=8.0, leading=11.0, textColor=GREY),
    }


def _p(text: str, style) -> Paragraph:
    text = escape(str(text or "")).replace("\n", "<br/>")
    return Paragraph(text, style)


def _box(elements, accent=TEAL, fill=TEAL_BG, width=None):
    """A full-width colored annotation box."""
    table = Table([[elements]], colWidths=[width or (A4[0] - 36 * mm)])
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), fill),
        ("BOX", (0, 0), (-1, -1), 0.7, accent),
        ("LEFTPADDING", (0, 0), (-1, -1), 7),
        ("RIGHTPADDING", (0, 0), (-1, -1), 7),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    return table


def _bullet_lines(items: list[str], st) -> list:
    out = []
    for item in items:
        if not str(item).strip():
            continue
        out.append(_p("• " + str(item), st))
    return out or [_p("原文未给出。", st)]


def _task_flow(task: dict, st, width) -> list:
    elements = []
    label = str(task.get("label") or "Question")
    kind = str(task.get("kind") or "unknown")
    kind_label = {"theory": "理论", "software": "软件操作",
                  "reading": "阅读", "submission": "提交材料"}.get(kind, "任务")
    elements.append(_p(f"课前任务 · {label}（{kind_label}）", st["h2"]))
    if task.get("prompt_fr"):
        elements.append(_p("原文定位：" + str(task["prompt_fr"]), st["fr"]))
    if task.get("translation_zh"):
        elements.append(_p("题意：" + str(task["translation_zh"]), st["body"]))
    knowledge = task.get("knowledge") or []
    if knowledge:
        elements.append(_p("相关知识点", st["label"]))
        elements.extend(_bullet_lines(knowledge, st["body"]))
    steps = task.get("solution_steps") or []
    if steps:
        elements.append(_p("解题/操作步骤", st["label"]))
        for i, step in enumerate(steps, 1):
            elements.append(_p(f"{i}. {step}", st["body"]))
    if task.get("answer_zh"):
        elements.append(_p("结论：" + str(task["answer_zh"]), st["body"]))
    sw = task.get("software") or {}
    if isinstance(sw, dict):
        sw_text = " ".join(
            [str(x) for x in (sw.get("steps") or [])]
            + [str(x) for x in (sw.get("key_points") or [])]
            + [str(sw.get("method") or "")]
        ).strip()
        if not sw_text or "不适用" in sw_text or sw_text in {"无", "None"}:
            sw = {}
    if isinstance(sw, dict) and (sw.get("steps") or sw.get("key_points") or sw.get("method")):
        elements.append(_p("软件操作卡（文字版）", st["label"]))
        if sw.get("method"):
            elements.append(_p(str(sw["method"]), st["body"]))
        if sw.get("steps"):
            for i, step in enumerate(sw["steps"], 1):
                elements.append(_p(f"{i}. {step}", st["body"]))
        if sw.get("key_points"):
            elements.append(_p("关键设置：", st["body"]))
            elements.extend(_bullet_lines(list(sw["key_points"]), st["body"]))
        if sw.get("legend"):
            elements.append(_p("图例/符号：", st["body"]))
            elements.extend(_bullet_lines(list(sw["legend"]), st["body"]))
    return [_box(elements, TEAL, TEAL_BG, width), Spacer(1, 3 * mm)]


def _note_flow(note: dict, st, width) -> list:
    heading = str(note.get("heading_fr") or "")
    kind = str(note.get("kind") or "note")
    accent, bg = TEAL, TEAL_BG
    if kind == "warning":
        accent, bg = RED, RED_BG
    elif kind == "protocol":
        accent, bg = AMBER, AMBER_BG
    elif kind == "note":
        accent, bg = BLUE, BLUE_BG
    elements = []
    if heading:
        elements.append(_p("原文：" + heading, st["fr"]))
    if note.get("translation_zh"):
        elements.append(_p(str(note["translation_zh"]), st["body"]))
    if note.get("note_zh"):
        elements.append(_p("提示：" + str(note["note_zh"]), st["small"]))
    return [_box(elements, accent, bg, width), Spacer(1, 3 * mm)]


def _protocol_flow(proto: dict, st, width) -> list:
    elements = [_p("实验速览 · " + str(proto.get("name") or "Protocole"), st["h2"])]
    if proto.get("goal_zh"):
        elements.append(_p("目标：" + str(proto["goal_zh"]), st["body"]))
    if proto.get("steps_zh"):
        elements.append(_p("操作顺序", st["label"]))
        for i, step in enumerate(proto["steps_zh"], 1):
            elements.append(_p(f"{i}. {step}", st["body"]))
    if proto.get("data_zh"):
        elements.append(_p("要记录的数据", st["label"]))
        elements.extend(_bullet_lines(list(proto["data_zh"]), st["body"]))
    if proto.get("cautions_zh"):
        elements.append(_p("注意/安全", st["label"]))
        elements.extend(_bullet_lines(list(proto["cautions_zh"]), st["body"]))
    return [_box(elements, AMBER, AMBER_BG, width), Spacer(1, 3 * mm)]


def _annotation_flow(data: dict, page_no: int, st, width) -> list:
    flow = []
    # 1) pre-class tasks belonging to this page
    for task in data.get("preclass", {}).get("tasks", []):
        if int(task.get("page") or 0) == page_no:
            flow.extend(_task_flow(task, st, width))
    # 2) page notes
    for note in data.get("page_notes", []):
        if int(note.get("page") or 0) == page_no:
            flow.extend(_note_flow(note, st, width))
    # 3) protocol quick views
    for proto in data.get("protocols", []):
        if int(proto.get("page") or 0) == page_no:
            flow.extend(_protocol_flow(proto, st, width))
    return flow


def _build_annotation_pdf(data: dict, page_no: int, path: Path,
                          course: str, tp: str) -> bool:
    st = _styles()
    flow = []
    title = str(data.get("title_zh") or tp)
    flow.append(_p(f"TP Radar · 第 {page_no} 页注释", st["meta"]))
    flow.append(_p(f"{course} / {tp} · {title}", st["h1"]))
    body = _annotation_flow(data, page_no, st, A4[0] - 36 * mm)
    if not body:
        return False
    flow.extend(body)
    flow.append(Spacer(1, 2 * mm))
    flow.append(_p("原页保留在上方；本页只补充中文注释，不替代原讲义。", st["small"]))

    doc = BaseDocTemplate(
        str(path), pagesize=A4,
        leftMargin=18 * mm, rightMargin=18 * mm,
        topMargin=16 * mm, bottomMargin=15 * mm,
        title=f"{course} {tp} 第{page_no}页注释",
        author="TP Radar",
    )
    frame = Frame(doc.leftMargin, doc.bottomMargin,
                  doc.width, doc.height, id="normal")
    doc.addPageTemplates([PageTemplate(id="main", frames=[frame])])
    doc.build(flow)
    return True


def _build_cover(data: dict, path: Path, course: str, tp: str,
                 source_pages: int) -> None:
    st = _styles()
    pre = data.get("preclass") or {}
    present = bool(pre.get("present"))
    flow = [
        _p("TP Radar · 课前速览", st["meta"]),
        _p(str(data.get("title_zh") or tp), st["h1"]),
        _p(f"{course} / {tp} · 原讲义 {source_pages} 页", st["small"]),
        Spacer(1, 4 * mm),
    ]
    badge = _box([
        _p("【有课前任务】" if present else "【无课前任务】", st["h2"]),
        _p(str(pre.get("summary_zh") or ("请按原文要求完成课前准备。" if present
                                         else "本份讲义未发现明确的课前提交任务。")), st["body"]),
        _p("提交/截止：" + str(pre.get("deadline_zh") or "原文未给出"), st["small"]),
    ], TEAL if present else BLUE, TEAL_BG if present else BLUE_BG,
        A4[0] - 36 * mm)
    flow.append(KeepTogether([badge]))
    if data.get("overview_zh"):
        flow.append(_p("整份 TP", st["h2"]))
        flow.append(_p(str(data["overview_zh"]), st["body"]))
    if present and pre.get("tasks"):
        flow.append(_p("课前任务清单", st["h2"]))
        for task in pre["tasks"]:
            flow.append(_p(
                f"• {task.get('label')}（{task.get('kind')}，原第 {task.get('page')} 页）",
                st["body"]))
    if data.get("protocols"):
        flow.append(_p("实验方案", st["h2"]))
        for proto in data["protocols"]:
            flow.append(_p(f"• {proto.get('name')}（原第 {proto.get('page')} 页）："
                           f"{proto.get('goal_zh') or ''}", st["body"]))
    flow.append(Spacer(1, 5 * mm))
    flow.append(_p("阅读顺序：原页 → 紧随其后的注释页。注释页使用颜色区分："
                   "青色=课前任务，蓝色=理解提示，橙色=实验速览，红色=注意。",
                   st["small"]))
    doc = BaseDocTemplate(
        str(path), pagesize=A4,
        leftMargin=18 * mm, rightMargin=18 * mm,
        topMargin=16 * mm, bottomMargin=15 * mm,
        title=f"{course} {tp} 课前速览",
        author="TP Radar",
    )
    frame = Frame(doc.leftMargin, doc.bottomMargin,
                  doc.width, doc.height, id="normal")
    doc.addPageTemplates([PageTemplate(id="main", frames=[frame])])
    doc.build(flow)


def render_annotated(pdf_path: str | Path, data: dict, out_pdf: str | Path,
                     course: str, tp: str) -> dict:
    """Create ``out_pdf`` = cover + original pages + facing annotation pages."""
    import pymupdf

    src = Path(pdf_path)
    out = Path(out_pdf)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp_dir = out.parent / "_tp_build"
    tmp_dir.mkdir(parents=True, exist_ok=True)

    src_reader = PdfReader(str(src))
    cover_path = tmp_dir / "cover.pdf"
    _build_cover(data, cover_path, course, tp, len(src_reader.pages))

    anno_paths: dict[int, Path] = {}
    for i in range(1, len(src_reader.pages) + 1):
        p = tmp_dir / f"anno_p{i}.pdf"
        if p.exists():
            p.unlink()
        if _build_annotation_pdf(data, i, p, course, tp):
            anno_paths[i] = p

    writer = PdfWriter()
    for page in PdfReader(str(cover_path)).pages:
        writer.add_page(page)
    page_map = []
    out_index = 1  # cover is page 0
    for i, page in enumerate(src_reader.pages, 1):
        writer.add_page(page)
        page_map.append((i, out_index))
        out_index += 1
        if i in anno_paths:
            for ap in PdfReader(str(anno_paths[i])).pages:
                writer.add_page(ap)
                out_index += 1
    tmp_out = out.with_suffix(".tmp.pdf")
    with tmp_out.open("wb") as fh:
        writer.write(fh)
    tmp_out.replace(out)

    # Small colored tab on the original page, so the reader can see that a
    # facing annotation page exists.  No content is covered.
    try:
        doc = pymupdf.open(out)
        for src_no, out_no in page_map:
            if src_no not in anno_paths:
                continue
            page = doc[out_no]
            rect = page.rect
            page.draw_rect(pymupdf.Rect(0, 0, 4.2, rect.height),
                           color=TEAL, fill=TEAL, width=0)
            try:
                page.insert_text((7, rect.height - 18), f"注释 P{src_no}",
                                 fontsize=6.5, fontname="china-s", color=TEAL)
            except Exception:
                pass
        tabbed = out.with_name(out.stem + ".tab.pdf")
        doc.save(str(tabbed))
        doc.close()
        tabbed.replace(out)
    except Exception:
        # A decorative tab must never fail an otherwise valid PDF.
        pass

    total = len(PdfReader(str(out)).pages)
    return {
        "pdf": str(out),
        "pages": total,
        "original_pages": len(src_reader.pages),
        "annotation_pages": sum(len(PdfReader(str(p)).pages) for p in anno_paths.values()),
        "annotated_original_pages": sorted(anno_paths),
    }
