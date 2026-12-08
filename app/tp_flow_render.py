# -*- coding: utf-8 -*-
"""Continuous, annotated TP handout: source strips + Chinese translation.

The original French paragraph is kept as a high-resolution image (so formulas,
accents, tables and figures are untouched), and the Chinese translation is
placed immediately below it.  Interpretations are inserted only at the end of a
complete experimental section.  Pages are allowed to grow; no artificial page
cap or forced page break is used.
"""
from __future__ import annotations

import json
from pathlib import Path

from td_render import PREAMBLE, compile_tex, esc

PREAMBLE_FLOW = PREAMBLE.replace(
    r"\usepackage{graphicx}",
    r"\usepackage{graphicx}" "\n"
    r"\usepackage[most]{tcolorbox}" "\n"
    r"\usepackage{xcolor}" "\n"
    r"\definecolor{ink}{HTML}{1F2933}" "\n"
    r"\definecolor{teal}{HTML}{2F6F6B}" "\n"
    r"\definecolor{tealbg}{HTML}{EEF6F5}" "\n"
    r"\definecolor{amber}{HTML}{B7791F}" "\n"
    r"\definecolor{amberbg}{HTML}{FFF7E8}" "\n"
    r"\definecolor{graytext}{HTML}{5B6770}",
)
PREAMBLE_FLOW = PREAMBLE_FLOW.replace(
    r"\pagestyle{plain}",
    r"\pagestyle{plain}" "\n"
    r"\setlength{\parskip}{2.2pt}" "\n"
    r"\setlength{\parindent}{0pt}",
)

SRC_LEFT = 54.693
TEXT_W = 468.0  # slightly inside the 166 mm text width


def _t(text) -> str:
    """Escape ordinary Chinese/French text, preserving $...$ formulas."""
    s = str(text or "").strip()
    if not s:
        return ""
    return esc(s)


def _rich(text) -> str:
    """Escape text while preserving simple $...$ formulas."""
    from td_render import rich
    return rich(str(text or "").strip())


def _src(block: dict) -> str:
    x0, y0, x1, y1 = block["bbox"]
    w = max(1.0, x1 - x0)
    h = max(1.0, y1 - y0)
    offset = max(0.0, x0 - SRC_LEFT)
    avail = max(40.0, TEXT_W - offset)
    scale = min(1.0, avail / w)
    width = w * scale
    height = h * scale
    offset *= scale
    image = (block.get("image") or "").replace("\\", "/")
    if not image:
        return ""
    return (
        f"\\par\\noindent\\hspace*{{{offset:.2f}pt}}"
        f"\\includegraphics[width={width:.2f}pt,height={height:.2f}pt]"
        f"{{\\detokenize{{{image}}}}}\\par\\nopagebreak[3]"
    )


def _translation(block: dict) -> str:
    text = (block.get("translation_zh") or "").strip()
    if not text:
        return ""
    style = "\\bfseries" if block.get("kind") == "heading" else ""
    return (
        "\\begin{tcolorbox}[enhanced,colback=teal!2!white,colframe=white,"
        "boxrule=0pt,arc=0pt,left=2.2mm,right=1.2mm,"
        "top=.35mm,bottom=.35mm,borderline west={1.15pt}{0pt}{teal}]\n"
        f"{{\\fontsize{{8.6pt}}{{12.2pt}}\\selectfont\\color{{graytext}}{style} "
        f"{_rich(text)}}}\\par\n"
        "\\end{tcolorbox}"
    )


def _figure(block: dict) -> str:
    x0, y0, x1, y1 = block["bbox"]
    w = max(1.0, x1 - x0)
    h = max(1.0, y1 - y0)
    scale = min(1.0, TEXT_W / w)
    width = w * scale
    height = h * scale
    image = (block.get("image") or "").replace("\\", "/")
    if not image:
        return ""
    return (
        "\\begin{center}\n"
        f"\\includegraphics[width={width:.2f}pt,height={height:.2f}pt]"
        f"{{\\detokenize{{{image}}}}}\n"
        "\\end{center}\\par\\nopagebreak[3]"
    )


def _task_card(task: dict) -> str:
    label = _rich(task.get("label", ""))
    kind = {"theory": "理论题", "software": "软件操作", "reading": "阅读/预习",
            "submission": "提交项"}.get(task.get("kind"), "任务")
    lines = [
        "\\begin{tcolorbox}[enhanced,colback=tealbg,colframe=teal!55!black,"
        "boxrule=.45pt,arc=1.2mm,left=2mm,right=2mm,top=1mm,bottom=1mm,"
        f"title={{{label} \\;·\\; {kind}}},fonttitle=\\bfseries\\small]"
    ]
    know = [str(x).strip() for x in (task.get("knowledge") or []) if str(x).strip()]
    if know:
        lines.append("\\textbf{相关知识点：}" + "；".join(_rich(x) for x in know) + "\\par\\vspace{1pt}")
    steps = [s for s in (task.get("solution_steps") or []) if str(s).strip()]
    if steps:
        lines.append("\\textbf{解题步骤：}")
        lines.append("\\begin{enumerate}\\setlength{\\itemsep}{.5pt}\\setlength{\\parskip}{0pt}")
        for s in steps:
            lines.append("\\item " + _rich(s))
        lines.append("\\end{enumerate}")
    answer = str(task.get("answer_zh") or "").strip()
    if answer:
        lines.append("\\textbf{结论：}" + _rich(answer))
    lines.append("\\end{tcolorbox}")
    return "\n".join(lines)


def _protocol_card(proto: dict) -> str:
    name = _rich(proto.get("name") or "Protocole")
    lines = [
        "\\begin{tcolorbox}[enhanced,colback=amberbg,colframe=amber!55!black,"
        "boxrule=.45pt,arc=1.2mm,left=2mm,right=2mm,top=1mm,bottom=1mm,"
        f"title={{{name} \\;·\\; 实验解读}},fonttitle=\\bfseries\\small]"
    ]
    goal = str(proto.get("goal_zh") or "").strip()
    if goal:
        lines.append("\\textbf{目标：}" + _rich(goal) + "\\par\\vspace{1pt}")
    steps = [s for s in (proto.get("steps_zh") or []) if str(s).strip()]
    if steps:
        lines.append("\\textbf{操作步骤：}")
        lines.append("\\begin{enumerate}\\setlength{\\itemsep}{.4pt}\\setlength{\\parskip}{0pt}")
        for s in steps:
            lines.append("\\item " + _rich(s))
        lines.append("\\end{enumerate}")
    data = [str(s).strip() for s in (proto.get("data_zh") or []) if str(s).strip()]
    if data:
        lines.append("\\textbf{要记录：}" + "；".join(_rich(s) for s in data) + "\\par")
    cautions = [str(s).strip() for s in (proto.get("cautions_zh") or []) if str(s).strip()]
    if cautions:
        lines.append("\\textbf{注意：}")
        lines.append("\\begin{itemize}\\setlength{\\itemsep}{.3pt}\\setlength{\\parskip}{0pt}")
        for s in cautions:
            lines.append("\\item " + _rich(s))
        lines.append("\\end{itemize}")
    lines.append("\\end{tcolorbox}")
    return "\n".join(lines)


def build_latex(translated: dict, base: dict | None = None) -> str:
    base = base or {}
    pre = base.get("preclass") or {}
    protocols = base.get("protocols") or []
    tasks = [t for t in (pre.get("tasks") or []) if isinstance(t, dict)]
    proto_after = ["p3_b49", "p4_b68", "p5_b77", "p5_b82"]

    lines = [PREAMBLE_FLOW]
    # A compact running title, not a separate cover page.
    course_name = base.get("course", "") or translated.get("course", "")
    tp_name = base.get("tp", "") or translated.get("tp", "")
    lines.append(
        "\\begin{flushleft}\n"
        "{\\footnotesize\\color{graytext}TP Radar · 对照注释版 \\quad "
        + _rich(course_name) + " · " + _rich(tp_name) + "}\\par\n"
        "\\vspace{2pt}\\hrule height .5pt\\vspace{2mm}\n"
        "\\end{flushleft}"
    )


    for block in translated.get("blocks") or []:
        kind = block.get("kind")
        if not (block.get("translation_zh") or "").strip() and \
                str(block.get("text") or "").lstrip().startswith("="):
            # A display fraction can leave a detached "= numerator" line when
            # PyMuPDF splits a multi-line formula; it duplicates the full
            # formula already present in the neighbouring line image.
            continue
        if kind == "figure":
            lines.append(_figure(block))
        elif kind == "table":
            lines.append(_figure(block))
        else:
            # Source + translation must stay on the same page when possible.
            x0, y0, x1, y1 = block["bbox"]
            h = max(1.0, (y1 - y0) * min(1.0, TEXT_W / max(1.0, x1 - x0)))
            trans_len = len(block.get("translation_zh") or "")
            need = h + 12 + min(40, trans_len / 2.1)
            lines.append(f"\\glNeedspace{{{need:.1f}pt}}")
            lines.append(_src(block))
            lines.append(_translation(block))

        bid = block.get("id")
        if bid == "p2_b29" and tasks:
            lines.append("\\glNeedspace{30mm}")
            lines.append(
                "\\begin{tcolorbox}[enhanced,blanker,left=0mm,right=0mm,top=0mm,bottom=0mm]"
                "{\\large\\bfseries\\color{teal} 课前任务解答 \\quad "
                "{\\small " + _rich(pre.get("summary_zh", "")) + "}}\\par"
                "\\end{tcolorbox}\\vspace{1mm}"
            )
            if pre.get("deadline_zh"):
                lines.append("{\\small\\color{graytext}" + _rich(pre["deadline_zh"]) + "}\\par\\vspace{1.5mm}")
            for t in tasks:
                lines.append(_task_card(t))
                lines.append("\\vspace{1.2mm}")

        if bid in proto_after:
            idx = proto_after.index(bid)
            if idx < len(protocols):
                lines.append("\\glNeedspace{28mm}")
                lines.append(_protocol_card(protocols[idx]))
                lines.append("\\vspace{1.2mm}")

    lines.append("\\end{document}")
    return "\n".join(lines)


def render_flow(translated_json: Path, out_pdf: Path, base_json: Path | None = None,
                tex_path: Path | None = None) -> dict:
    translated = json.loads(Path(translated_json).read_text(encoding="utf-8"))
    base = {}
    if base_json and Path(base_json).exists():
        base = json.loads(Path(base_json).read_text(encoding="utf-8"))
    tex = Path(tex_path) if tex_path else Path(out_pdf).with_suffix(".tex")
    tex.parent.mkdir(parents=True, exist_ok=True)
    tex.write_text(build_latex(translated, base), encoding="utf-8")
    return compile_tex(tex, Path(out_pdf))


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("translated")
    ap.add_argument("out_pdf")
    ap.add_argument("--base")
    args = ap.parse_args()
    print(json.dumps(render_flow(Path(args.translated), Path(args.out_pdf),
                                 Path(args.base) if args.base else None),
                     ensure_ascii=False, indent=2))
