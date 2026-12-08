# -*- coding: utf-8 -*-
"""Generic vector-text TP pipeline.

PDF -> ordered text/table/figure blocks -> one LLM pass -> LaTeX flow PDF.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

import paths
import notify_ledger
import tp_notify
import tp_vector_analyze
import tp_vector_extract
import tp_vector_render

TP_OUT = paths.OUT / "tp"
TP_DATA = paths.DATA_DIR / "tp"


def _slug(text: str) -> str:
    s = re.sub(r"[^0-9A-Za-zÀ-ÿ]+", "_", text.strip())
    return s.strip("_") or "tp"


def _doc_stem(course: str, tp: str) -> str:
    stem = f"{course}_{tp}_实验指南"
    stem = re.sub(r'[\\/:*?"<>|]+', "_", stem)
    return re.sub(r"\s+", "_", stem).strip("_")


def _subject_label(course: str) -> str:
    c = course.casefold()
    if "physique (1)" in c or "phy2301" in c:
        return "物理（热学）"
    if "physique (2)" in c or "phy2305" in c:
        return "物理（电学）"
    return ""


def _resolve_anchor(wanted: str, document, fallback_kind: str = "q") -> str:
    known = {b.id for b in document.blocks}
    if wanted in known:
        return wanted
    # Last question before the first protocol/experiment section.
    for i, b in enumerate(document.blocks):
        t = b.text.lower()
        if b.kind in {"h1", "h2", "h3"} and ("protocole" in t or "étude expérimentale" in t):
            for prev in reversed(document.blocks[:i]):
                if prev.kind == fallback_kind:
                    return prev.id
            break
    for b in reversed(document.blocks):
        if b.kind == fallback_kind:
            return b.id
    return document.blocks[-1].id if document.blocks else ""


def _protocol_anchor(protocol: dict, document) -> str:
    """Where the protocol guide goes: after the intro, before the first question.

    位置由模型判断（它是唯一真能读懂“这一节讲到哪”的角色）：模型给出
    ``section_start``（本节开头）与 ``first_question``（本节第一道编号小题），
    这里只做几何推导——插在 ``first_question`` 前面那一块之后。
    早期版本用正则去找 ``Protocole`` 标题，遇到 "Protocole d'une mesure
    expérimentale" 这种额外小节就会整体错位，已废弃。
    """
    blocks = document.blocks
    index = {b.id: i for i, b in enumerate(blocks)}
    first = str(protocol.get("first_question") or "")
    start = str(protocol.get("section_start") or "")
    if first in index:
        j = index[first]
        lo = index.get(start, 0)
        for k in range(j - 1, max(-1, lo - 1), -1):
            return blocks[k].id
        return blocks[j].id
    wanted = str(protocol.get("guide_after") or "")
    if wanted in index:
        return wanted
    if start in index:
        return blocks[index[start]].id
    return _resolve_anchor("", document)


def _figure_width(block) -> str:
    return ".90\\linewidth" if block.width_frac >= 0.75 else ".55\\linewidth"


def _compose(document, data: dict) -> list[dict]:
    known = {b.id for b in document.blocks}
    trans = data.get("translations") or {}
    pre = data.get("preclass") or {}
    protocols = data.get("protocols") or []
    after_tasks = (_resolve_anchor(pre.get("after_block", ""), document)
                   if pre.get("present") and pre.get("tasks") else "")
    proto_after: dict[str, int] = {}
    item_after: dict[str, list[dict]] = {}
    for idx, p in enumerate(protocols):
        anchor = _protocol_anchor(p, document)
        if anchor:
            proto_after[anchor] = idx
        for it in p.get("items") or []:
            target = it.get("after_block") or ""
            if target not in known:
                # Orphans go to the protocol anchor so no answer is lost.
                target = anchor
            if target:
                item_after.setdefault(target, []).append(it)

    out: list[dict] = []
    # 讲义里的公式常是“句中内联”的（如 Question 4 结尾的 γ=…）。这种公式会被
    # 既有文字块又有数学块覆盖：模型把数学块转录成 LaTeX 之后，截图就成了同一
    # 公式的第二份。记录已转成 LaTeX 的区域，后面的重叠截图直接丢掉。
    latex_boxes: list[tuple[int, tuple]] = []
    for b in document.blocks:
        if b.kind == "formula" or (
            b.kind == "math" and str((data.get("math_latex") or {}).get(b.id) or "").strip()
        ):
            latex_boxes.append((b.page, tuple(b.bbox)))
        elif b.kind in {"q", "p", "list", "item"} and b.bbox:
            # 句中的内联公式：文字块已经把这行排版出来了，再贴同一行的截图
            # 只会压住正文。
            latex_boxes.append((b.page, tuple(b.bbox)))

    def _dup_math(b) -> bool:
        if b.kind not in {"math", "table"} or not b.bbox:
            return False
        # 整行/整段的“数学截图”通常是句中公式被整段框进裁图，贴上只会压住
        # 已经排版好的正文；只保留明显窄于版心的纯公式裁图。
        if b.kind == "math" and (float(b.bbox[2]) - float(b.bbox[0])) > 0.62 * 480:
            return True
        x0, y0, x1, y1 = b.bbox
        for page, box in latex_boxes:
            if page != b.page:
                continue
            ix0, iy0 = max(x0, box[0]), max(y0, box[1])
            ix1, iy1 = min(x1, box[2]), min(y1, box[3])
            if ix1 <= ix0 or iy1 <= iy0:
                continue
            inter = (ix1 - ix0) * (iy1 - iy0)
            area = max(1.0, (x1 - x0) * (y1 - y0))
            other = max(1.0, (box[2] - box[0]) * (box[3] - box[1]))
            if inter / min(area, other) >= 0.55:
                return True
        return False

    for b in document.blocks:
        item: dict = {}
        if b.id != after_tasks and _dup_math(b):
            continue
        if b.kind == "title":
            lines = [x.strip() for x in b.text.split("\n") if x.strip()]
            item["kind"] = "title"
            # 标题在源讲义里可能折成两三行、字号完全相同；合并成一段交给
            # \srctitle 居中排版，行数由版心自然决定，不再把第二行降成小号
            # 副标题（那样会把同一级标题拆成两种字号）。
            item["fr"] = " ".join(lines)
            item["title"] = ""
            item["size"] = float(getattr(b, "size", 0.0) or 0.0)
            item["zh"] = data.get("title_zh") or ""
        elif b.kind in {"h1", "h2", "h3"}:
            item = {"kind": b.kind, "fr": b.text, "zh": trans.get(b.id, ""),
                    "size": float(getattr(b, "size", 0.0) or 0.0)}
        elif b.kind == "formula":
            tex = str((data.get("formulas") or {}).get(b.id) or "").strip()
            if not tex:
                continue
            item = {"kind": "formula", "tex": tex}
        elif b.kind == "figure":
            item = {"kind": "figure", "path": b.image, "width": _figure_width(b)}
        elif b.kind == "table":
            item = {"kind": "table_image", "path": b.image, "width": ".92\\linewidth"}
        elif b.kind == "math":
            tex = str((data.get("math_latex") or {}).get(b.id) or "").strip()
            if tex:
                item = {"kind": "formula", "tex": tex}
            else:
                # 截图按原页宽度还原，句中的小公式不该被拉到 35% 版心宽度，
                # 否则字形被放大 3 倍、看着发虚。
                w = float(b.width_frac or 0.6)
                if b.bbox and len(b.bbox) == 4:
                    w = (float(b.bbox[2]) - float(b.bbox[0])) / 480.0
                w = min(1.0, max(0.10, w))
                item = {"kind": "table_image", "path": b.image,
                        "width": f"{w:.2f}\\linewidth"}
        elif b.kind == "q":
            item = {"kind": "q", "fr": b.text, "zh": trans.get(b.id, "")}
        elif b.kind in {"item", "list"}:
            item = {"kind": "list", "fr": b.text, "zh": trans.get(b.id, "")}
        else:
            item = {"kind": "p", "fr": b.text, "zh": trans.get(b.id, "")}
        if b.id == after_tasks:
            item["after_tasks"] = True
        if b.id in proto_after:
            item["after_protocol"] = proto_after[b.id]
        if b.id in item_after:
            item["after_items"] = item_after[b.id]
        out.append(item)
    return out


def _page_count(pdf: Path) -> int | None:
    try:
        import pymupdf
        with pymupdf.open(pdf) as doc:
            return len(doc)
    except Exception:
        return None


COURSE_CODE = {"Physique (1)": "PHY2301P", "Physique (2)": "PHY2305P"}


def _head_meta(course: str, tp: str) -> str:
    """大标题上方的“课号 · TP 编号”，便于区分同一课程下的多份指南。"""
    code = COURSE_CODE.get(course, "")
    m = re.match(r"^TP[_\s-]?(\d+)$", tp or "", re.I)
    label = ("TP " + m.group(1)) if m else (tp or "").replace("_", " ")
    return " · ".join(x for x in (code, label) if x)


def _attach_specs(analysis: dict, fig_dir: Path) -> int:
    """Draw every ``figure_spec`` the model asked for; return how many."""
    import tp_figspec

    drawn = 0
    for p in analysis.get("protocols") or []:
        for it in p.get("items") or []:
            spec = it.get("figure_spec")
            if it.get("figure") or not tp_figspec.drawable(spec):
                continue
            label = re.sub(r"[^0-9A-Za-z]+", "", str(it.get("label") or "")) or "q"
            name = f"spec_p{len(p.get('items') or [])}_{label}.png"
            try:
                path = tp_figspec.draw(spec, fig_dir / name)
            except Exception as exc:  # noqa: BLE001 - 画不出来不能拦住整份文档
                print(f"  ! figure_spec failed for {label}: {exc}")
                continue
            it["figure"] = path
            # 图内已经带标题，图注留空，避免同一句话出现两次
            it["figure_width"] = ".72\\linewidth"
            drawn += 1
    return drawn


def render_from_json(json_path: str | Path, out_pdf: str | Path,
                     course: str, tp: str, data: dict | None = None) -> dict:
    payload = data or json.loads(Path(json_path).read_text(encoding="utf-8"))
    document_data = payload.get("document") or payload
    blocks = document_data.get("blocks") or []
    # Minimal block wrapper for compose().
    class B:
        def __init__(self, raw):
            self.id = raw.get("id", "")
            self.kind = raw.get("kind", "p")
            self.text = raw.get("text", "")
            self.image = raw.get("image", "")
            self.width_frac = float(raw.get("width_frac", 1.0))
            self.page = int(raw.get("page") or 0)
            self.bbox = tuple(raw.get("bbox") or ())
    doc = type("D", (), {"blocks": [B(b) for b in blocks], "tp": tp})()
    analysis = payload.get("analysis") or payload
    _attach_specs(analysis, Path(out_pdf).parent / "figures")
    render_blocks = _compose(doc, analysis)
    meta = _head_meta(course, tp)
    for item in render_blocks:
        if item.get("kind") == "title":
            item["meta"] = meta
            break
    inline = document_data.get("inline_math") or {}
    tex = Path(out_pdf).with_suffix(".tex")
    target = Path(out_pdf)
    try:
        result = tp_vector_render.render(
            render_blocks, analysis, target, tex,
            header_left=course, header_right="SPEIT", footer_right="SPEIT",
            inline_math=inline)
    except Exception as exc:  # noqa: BLE001 - PermissionError/RuntimeError 都来自占用
        # 看图程序占着规范名时不要整次生成失败：换个名字落盘并说明。
        if "os error 32" not in str(exc) and "另一个程序" not in str(exc):
            raise
        target = Path(out_pdf).with_name(Path(out_pdf).stem + "_new.pdf")
        result = tp_vector_render.render(
            render_blocks, analysis, target, target.with_suffix(".tex"),
            header_left=course, header_right="SPEIT", footer_right="SPEIT",
            inline_math=inline)
        result["locked"] = str(out_pdf)
    result["pages"] = _page_count(target)
    result["pdf"] = str(target)
    return result


def process(pdf_path: str | Path, course: str, tp: str,
            ppt: str | Path | None = None,
            out_dir: str | Path | None = None,
            model: str | None = None,
            max_tokens: int | None = None,
            notify: bool = True) -> dict:
    out = Path(out_dir) if out_dir else TP_OUT / _slug(course) / _slug(tp)
    out.mkdir(parents=True, exist_ok=True)
    image_dir = out / "blocks"

    document = tp_vector_extract.build_document(pdf_path, course, tp, image_dir)
    analysis, raw, usage = tp_vector_analyze.analyze(
        document, model=model, max_tokens=max_tokens)

    stem = _doc_stem(course, tp)
    (out / "llm_raw_vector.json").write_text(raw, encoding="utf-8")
    _attach_specs(analysis, out / "figures")
    payload = {
        "source_pdf": str(pdf_path),
        "course": course,
        "tp": tp,
        "document": document.to_json(),
        "analysis": analysis,
    }
    json_path = out / f"{stem}.json"
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    render_blocks = _compose(document, analysis)
    meta = _head_meta(course, tp)
    for item in render_blocks:
        if item.get("kind") == "title":
            item["meta"] = meta
            break
    pdf_path_out = out / f"{stem}.pdf"
    tex_path = out / f"{stem}.tex"
    inline = document.to_json().get("inline_math") or {}
    try:
        result = tp_vector_render.render(
            render_blocks, analysis, pdf_path_out, tex_path,
            header_left=course, header_right="SPEIT", footer_right="SPEIT",
            inline_math=inline)
    except Exception as exc:  # noqa: BLE001 - 占用的 PDF 不该让整次生成失败
        if "os error 32" not in str(exc) and "另一个程序" not in str(exc):
            raise
        pdf_path_out = out / f"{stem}_new.pdf"
        result = tp_vector_render.render(
            render_blocks, analysis, pdf_path_out, pdf_path_out.with_suffix(".tex"),
            header_left=course, header_right="SPEIT", footer_right="SPEIT",
            inline_math=inline)
        result["locked"] = str(out / f"{stem}.pdf")
    result["pdf"] = str(pdf_path_out)
    result["pages"] = _page_count(pdf_path_out)

    pre = analysis.get("preclass") or {}
    tasks = pre.get("tasks") or []
    pages = result.get("pages")
    page_line = f"{pages} 页" if pages else "页数未知"
    if pre.get("present"):
        labels = "、".join(str(t.get("label")) for t in tasks) or "见讲义"
        body = (f"课前任务：有\n"
                f"内容：{labels}\n"
                f"页数：{page_line}")
    else:
        body = (f"课前任务：无\n"
                f"页数：{page_line}")

    notify_result = None
    if notify:
        if notify_ledger.already_sent(result["pdf"], "tp"):
            notify_result = {"skipped": "already_sent"}
        else:
            subject = _subject_label(course)
            title = f"{subject} / {tp}" if subject else f"{course} / {tp}"
            notify_result = tp_notify.send(title, body,
                                           file=result["pdf"])
            if (notify_result and not notify_result.get("error")
                    and not notify_result.get("skipped")):
                notify_ledger.mark_sent(result["pdf"], "tp", notify_result)

    meta = {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "source_pdf": str(pdf_path),
        "source_ppt": str(ppt) if ppt else None,
        "course": course,
        "tp": tp,
        "title_zh": analysis.get("title_zh"),
        "preclass": {
            "present": bool(pre.get("present")),
            "tasks": [t.get("label") for t in tasks],
            "deadline_zh": pre.get("deadline_zh"),
        },
        "usage": usage,
        "render": result,
        "json": str(json_path),
        "notify": notify_result,
    }
    (out / "meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return meta