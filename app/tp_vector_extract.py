# -*- coding: utf-8 -*-
"""Build an ordered, vector-text block model for a TP handout.

Unlike ``tp_document`` this module never rasterises text.  It uses PyMuPDF
spans for the source paragraphs, keeps only real figures and framed tables as
images, and classifies headings / numbered questions / bullets for the
LaTeX flow renderer.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pymupdf

from tp_document import (
    CONTENT_BOTTOM,
    CONTENT_LEFT,
    CONTENT_RIGHT,
    CONTENT_TOP,
    Block,
    TPDocument,
    _is_bullet,
    _is_heading,
    _is_numbered,
    _pixmap,
    _table_ranges,
    _page_lines,
    clean_text,
)

_NUM_HEAD = re.compile(r"^\s*\d+(?:\.\d+)*\s+\S")
_NUM_HEAD_DOT = re.compile(r"^\s*\d+\.\d+\s+")
_PROTO = re.compile(r"^\s*protocole\b", re.I)
_TITLE_FRAG = re.compile(r"^\s*\d+(?:\.\d+)*\s*$")


_BULLET_CHARS = "▷►■□"
_BULLET_HEAD = re.compile(r"^\s*[" + _BULLET_CHARS + r"]\s*")


def _normalize_bullet(text: str) -> str:
    """FR handouts use '▷' as a list marker; make it a normal bullet."""
    m = _BULLET_HEAD.match(text)
    if m:
        return "• " + text[m.end():].strip()
    return text


def _same_row(lines: list[dict]) -> list[list[dict]]:
    rows: list[list[dict]] = []
    for line in lines:
        if rows:
            last = rows[-1]
            if abs(line["bbox"][1] - last[0]["bbox"][1]) <= 1.6:
                last.append(line)
                continue
        rows.append([line])
    return rows


def _join_row(lines: list[dict]) -> dict:
    lines = sorted(lines, key=lambda x: x["bbox"][0])
    # PDF often exports "1" and its title as two separate lines at the same y.
    # Put the bare numbering fragment first.
    nums = [x for x in lines if _TITLE_FRAG.match(x["text"])]
    rest = [x for x in lines if not _TITLE_FRAG.match(x["text"])]
    if nums and rest:
        lines = nums + rest
    text = " ".join(x["text"].strip() for x in lines if x["text"].strip())
    x0 = min(x["bbox"][0] for x in lines)
    y0 = min(x["bbox"][1] for x in lines)
    x1 = max(x["bbox"][2] for x in lines)
    y1 = max(x["bbox"][3] for x in lines)
    return {
        "text": _normalize_bullet(clean_text(text)),
        "bbox": [float(x0), float(y0), float(x1), float(y1)],
        "size": max(float(x.get("size") or 0) for x in lines),
        "bold": any(bool(x.get("bold")) for x in lines),
        "math": all(bool(x.get("math")) for x in lines),
        "math_ratio": max(float(x.get("math_ratio") or 0.0) for x in lines),
    }


def _math_run_rows(rows: list[dict]) -> tuple[list[dict], list[list[dict]]]:
    """Split rows whose text is mostly math glyphs out of the prose flow.

    Computer Modern math fonts usually carry no ToUnicode map, so a paragraph
    with display formulas extracts as "´ T q 1 ... s2(t)dt".  Those rows are
    kept as a small crop of the original page instead of fake text.
    """
    text_rows: list[dict] = []
    runs: list[list[dict]] = []
    cur: list[dict] = []
    prev_text: dict | None = None
    for row in rows:
        heavy = float(row.get("math_ratio") or 0.0) >= 0.18
        # 句中的短公式行（“… est de l'ordre” 换行接 “de λ/4.”）是上一句的续行，
        # 不是独立公式；裁成图片会让这句话断成两截、图上还被行框削掉一截。
        # 判据只看几何与长度，语义仍交给模型：长度≤16、窄于版面六成、
        # 上一行没有以冒号等标点收尾。
        if heavy and cur == [] and prev_text is not None:
            text = (row.get("text") or "").strip()
            narrow = (row["bbox"][2] - row["bbox"][0]) < 0.60 * (CONTENT_RIGHT - CONTENT_LEFT)
            gap = row["bbox"][1] - prev_text["bbox"][3]
            tail = (prev_text.get("text") or "").rstrip()
            if (narrow and gap < 8.0 and len(text) <= 16
                    and re.search(r"[a-zà-ÿ]{2,}", text)
                    and not tail.endswith((":", "：", ".", "。", "?", "!", "？", "！"))):
                text_rows.append(row)
                prev_text = row
                continue
        if heavy:
            # 15pt 才切：分式的分子行与分母行相距 9–12pt，用 8pt 会把一个公式
            # 拆成“分子一块、分母一块”，模型只能分别转录，正文里就多出一条
            # 只剩分母的公式。相邻的独立行间公式一般相距 20pt 以上，不受影响。
            if cur and row["bbox"][1] - cur[-1]["bbox"][3] > 15.0:
                runs.append(cur)
                cur = []
            cur.append(row)
        else:
            if cur:
                runs.append(cur)
                cur = []
            text_rows.append(row)
            prev_text = row
    if cur:
        runs.append(cur)
    # A display fraction extracts as several rows: the numerator row is mostly
    # math glyphs, the denominator row is ordinary letters.  Keep the whole
    # formula together, otherwise the crop loses half of it.
    def _neighbour(row: dict) -> bool:
        text = row["text"].strip()
        if not text or len(text) > 60:
            return False
        words = [w for w in re.split(r"\s+", text) if len(w) >= 4 and w.isalpha()]
        return not words

    expanded: list[list[dict]] = []
    for run in runs:
        y0, y1 = run[0]["bbox"][1], run[-1]["bbox"][3]
        extra = [r for r in text_rows
                 if r["bbox"][3] > y0 - 11 and r["bbox"][1] < y1 + 11
                 and _neighbour(r)]
        for r in extra:
            text_rows.remove(r)
        expanded.append(sorted(run + extra, key=lambda r: r["bbox"][1]))

    # 一句话夹在分式的分子行与分母行之间时，公式会被 flush 成两个 run，
    # 两块裁图覆盖同一处公式，模型就会各转录一遍、正文里出现重复公式。
    # 纵向相接（含轻微重叠）且横向重叠过半的相邻 run 合并回一个。
    merged: list[list[dict]] = []
    for run in expanded:
        if merged:
            prev = merged[-1]
            px0 = min(r["bbox"][0] for r in prev)
            px1 = max(r["bbox"][2] for r in prev)
            nx0 = min(r["bbox"][0] for r in run)
            nx1 = max(r["bbox"][2] for r in run)
            overlap = min(px1, nx1) - max(px0, nx0)
            narrow = max(1.0, min(px1 - px0, nx1 - nx0))
            if run[0]["bbox"][1] - prev[-1]["bbox"][3] <= 6 and overlap / narrow >= 0.5:
                merged[-1] = sorted(prev + run, key=lambda r: r["bbox"][1])
                continue
        merged.append(run)
    return text_rows, merged


def _is_formula_row(row: dict) -> bool:
    text = row["text"].strip()
    if not text or len(text) > 150:
        return False
    if row.get("math"):
        return True
    return bool(re.match(r"^[=+\-−]\s*", text)) and not re.search(r"[.!?;:]$", text)


def _dehyphenate(prev: str, nxt: str) -> str:
    """Join wrapped source lines, repairing words broken by a trailing hyphen.

    “élec-” + “tromagnétiques” must become “électromagnétiques”; a plain space
    join renders as “élec- tromagnétiques”, which reads like a typo.
    """
    head = prev.rstrip()
    tail = nxt.strip()
    if (head.endswith(("-", "\u2010", "\u00ad"))
            and not head.endswith(("--", "—", "- "))
            and tail[:1].islower() and head[-2:-1].isalpha()):
        return (head[:-1] + tail).strip()
    return (head + " " + tail).strip()


def _merge_groups(rows: list[dict]) -> list[dict]:
    groups: list[dict] = []
    for row in rows:
        text = row["text"].strip()
        heading = _is_heading(text, row["size"], row["bold"])
        new = not groups
        if groups:
            cur = groups[-1]
            gap = row["bbox"][1] - cur["bbox"][3]
            if heading or _is_heading(cur["text"], cur["size"], cur["bold"]):
                new = True
            elif _is_bullet(text) or _is_numbered(text):
                new = True
            elif gap > 14.0:
                new = True
        if new:
            groups.append({
                "text": text, "bbox": list(row["bbox"]),
                "size": row["size"], "bold": row["bold"],
                "kind": "heading" if heading else (
                    "list" if (_is_bullet(text) or _is_numbered(text)) else "paragraph"),
            })
        else:
            cur = groups[-1]
            cur["text"] = _dehyphenate(cur["text"], text)
            cur["bbox"][0] = min(cur["bbox"][0], row["bbox"][0])
            cur["bbox"][1] = min(cur["bbox"][1], row["bbox"][1])
            cur["bbox"][2] = max(cur["bbox"][2], row["bbox"][2])
            cur["bbox"][3] = max(cur["bbox"][3], row["bbox"][3])
            cur["size"] = max(cur["size"], row["size"])
            cur["bold"] = cur["bold"] or row["bold"]
            if _is_bullet(text):
                cur["kind"] = "list"
    return groups


def _classify(group: dict) -> str:
    text = group["text"].strip()
    kind = group["kind"]
    size = float(group.get("size") or 0)
    # 讲义的三级标题靠字号区分：I. 级 17.2、1. 级 14.35、
    # Objectifs / Protocole n / Simulation n 这类小标题 11.96。
    if _PROTO.match(text):
        return "h3"
    if _NUM_HEAD_DOT.match(text):
        return "h2" if size >= 13.0 else "h3"
    if re.match(r"^\s*\d+\s+\S", text) and not re.match(r"^\s*\d+[.)]\s", text):
        return "h1"
    if kind == "heading":
        # 带粗体引导句的正文（“Mesures au voltmètre : on rappelle … Un voltmètre a”）
        # 常被整体判成粗体；标题必须短，长句一律降级为段落，否则整句会被
        # 排成小标题、译文插在句子中间。
        if len(text) > 90:
            return "p"
        if size >= 16.5:
            return "h1"
        if size >= 13.0:
            return "h2"
        return "h3"
    if kind == "formula":
        return "formula"
    if kind == "list":
        return "q" if _is_numbered(text) else "item"
    return "p"


def _fix_heading_order(group: dict) -> None:
    """Move a trailing section number in front: 'Étude ... 1.2' -> '1.2 Étude ...'."""
    text = group["text"].strip()
    if re.match(r"^\s*\d+(?:\.\d+)*\s", text):
        return
    m = re.search(r"\s(\d+(?:\.\d+)+)\s*$", text)
    if m and (group["kind"] == "heading" or group.get("bold") and group.get("size", 0) >= 10.9):
        group["text"] = (m.group(1) + " " + text[:m.start()].strip()).strip()
        group["kind"] = "heading"


def _split_heading_body(group: dict) -> list[dict]:
    """Split PDF lines that glued a section heading and its body together."""
    text = group["text"].strip()
    if not text:
        return [group]

    # Protocole 4 Prendre quelques glaçons...
    m = re.match(r"^(?P<head>Protocole\s+\d+)\s+(?P<body>[A-ZÀ-Ý].+)$", text)
    if m:
        a = dict(group)
        a["text"] = m.group("head")
        a["kind"] = "heading"
        b = dict(group)
        b["text"] = m.group("body")
        b["kind"] = "paragraph"
        return [a, b]

    # Étude théorique 1.2 L'expérience...
    # Échauffement ... 2.2 l'eau On dispose...
    m = re.match(r"^(?P<title>.+?)\s+(?P<num>\d+(?:\.\d+)+)\s+(?P<rest>\S.*)$", text)
    if m and len(m.group("title")) <= 95:
        title = m.group("title").strip()
        num = m.group("num")
        rest = m.group("rest").strip()
        # A lowercase tail after the number belongs to the heading
        # ("... 2.2 l'eau On dispose...").
        words = rest.split()
        while words and (words[0][:1].islower() or words[0].startswith(("l'", "d'"))):
            title += " " + words.pop(0)
        if words:
            a = dict(group)
            a["text"] = (num + " " + title).strip()
            a["kind"] = "heading"
            b = dict(group)
            b["text"] = " ".join(words)
            b["kind"] = "paragraph"
            return [a, b]
    return [group]


def _split_formula_text(group: dict) -> list[dict]:
    """Separate a display relation that was glued to its question sentence."""
    text = group["text"].strip()
    if not text or text.count("=") == 0:
        return [group]
    # "... relation : Pi - P0 = gamma dV" or "... que Pi = P0 + rho g z_i"
    m = re.match(r"^(?P<before>.*[:：])\s*(?P<formula>.+[=≈∝→].+)$", text)
    if not m:
        # No colon: "... permet d'écrire que Pi = P0 + ..."
        m = re.match(r"^(?P<before>.*\bque\s+)\s*(?P<formula>.+[=≈∝→].+)$", text)
    if not m:
        return [group]
    before = m.group("before").strip()
    formula = m.group("formula").strip()
    if len(before) < 8 or len(formula) < 4:
        return [group]
    a = dict(group)
    a["text"] = before
    a["kind"] = "paragraph"
    b = dict(group)
    b["text"] = formula
    b["kind"] = "formula"
    # A following explanatory clause is not part of the display equation.
    mm = re.match(r"^(?P<eq>.+?)\s+avec\s+(?P<tail>.+)$", formula)
    if mm:
        b["text"] = mm.group("eq").strip()
        c = dict(group)
        c["text"] = "avec " + mm.group("tail").strip()
        c["kind"] = "paragraph"
        return [a, b, c]
    return [a, b]


def _merge_items(blocks: list[Block]) -> list[Block]:
    """Consecutive bullets belong to one list, not one block per bullet.

    A per-bullet split forces the renderer to interleave French and Chinese
    line by line; the guide must keep the original list intact and put one
    translation paragraph after it.
    """
    out: list[Block] = []
    for b in blocks:
        prev = out[-1] if out else None
        if b.kind == "item" and prev is not None and prev.kind == "list":
            prev.text = prev.text.rstrip() + "\n" + b.text.strip()
            prev.bbox[0] = min(prev.bbox[0], b.bbox[0])
            prev.bbox[1] = min(prev.bbox[1], b.bbox[1])
            prev.bbox[2] = max(prev.bbox[2], b.bbox[2])
            prev.bbox[3] = max(prev.bbox[3], b.bbox[3])
        elif b.kind == "item":
            out.append(Block(id=b.id, page=b.page, kind="list",
                             text=b.text.strip(), bbox=list(b.bbox),
                             image="", width_frac=1.0))
        else:
            out.append(b)
    return out


def _segments(page):
    """Long horizontal / vertical strokes: the skeleton of a drawn grid."""
    hs: list[pymupdf.Rect] = []
    vs: list[pymupdf.Rect] = []
    for d in page.get_drawings():
        for item in d.get("items") or []:
            if item[0] == "l":
                r = pymupdf.Rect(item[1], item[2]).normalize()
            elif item[0] == "re":
                r = pymupdf.Rect(item[1]).normalize()
            else:
                continue
            if r.height < 1.8 and r.width > 28:
                hs.append(r)
            elif r.width < 1.8 and r.height > 18:
                vs.append(r)
    return hs, vs


def _grid_rect(page, cluster: pymupdf.Rect) -> pymupdf.Rect | None:
    """Inner grid of a drawn table, ignoring the outer rounded frame."""
    hs, vs = _segments(page)
    pad = 5.0
    inner_h = [r for r in hs if _inside(r, (cluster.x0, cluster.y0, cluster.x1, cluster.y1), pad)]
    inner_v = [r for r in vs if _inside(r, (cluster.x0, cluster.y0, cluster.x1, cluster.y1), pad)]
    if len(inner_h) < 3 or len(inner_v) < 3:
        return None
    rect = pymupdf.Rect(inner_h[0])
    for r in inner_h + inner_v:
        rect |= r
    if rect.width < 80 or rect.height < 30:
        return None
    return rect


def _chars_inside(lines: list[dict], box) -> int:
    return sum(len(ln.get("text") or "") for ln in lines if _center_inside(ln, box))


def _longest_line_inside(lines: list[dict], box) -> int:
    return max([len(ln.get("text") or "") for ln in lines if _center_inside(ln, box)] or [0])


def _max_size_inside(lines: list[dict], box) -> float:
    return max([float(ln.get("size") or 0) for ln in lines if _center_inside(ln, box)] or [0])


def _figure_blocks(page, page_no: int, counter: int, img_root: Path):
    out = []
    for block in page.get_text("dict").get("blocks") or []:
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
        _pixmap(page, clip, path, dpi=220)
        wf = max(0.30, min(1.0, (bbox[2] - bbox[0] + 4) / (CONTENT_RIGHT - CONTENT_LEFT)))
        out.append(Block(id=bid, page=page_no, kind="figure", text="",
                         bbox=clip, image=str(path), width_frac=round(wf, 3),
                         label="figure"))
    return out, counter


def _inside(rect, box, pad: float = 0.0) -> bool:
    return (rect.x0 >= box[0] - pad and rect.y0 >= box[1] - pad
            and rect.x1 <= box[2] + pad and rect.y1 <= box[3] + pad)


def _center_inside(line: dict, box, pad: float = 1.0) -> bool:
    x0, y0, x1, y1 = line["bbox"][:4]
    cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
    return box[0] - pad <= cx <= box[2] + pad and box[1] - pad <= cy <= box[3] + pad


def _table_blocks(page, page_no: int, counter: int, img_root: Path):
    """Genuine tables (dipole reference tables, measurement grids) as crops."""
    out: list[Block] = []
    try:
        found = page.find_tables()
    except Exception:  # noqa: BLE001 - older/newer API differences
        return out, counter
    for tab in getattr(found, "tables", []) or []:
        bbox = [float(v) for v in tab.bbox]
        if bbox[3] < CONTENT_TOP or bbox[1] > CONTENT_BOTTOM:
            continue
        if (bbox[2] - bbox[0]) < 60 or (bbox[3] - bbox[1]) < 30:
            continue
        try:
            rows = tab.extract() or []
        except Exception:  # noqa: BLE001
            rows = []
        cells = [str(c or "").strip() for row in rows for c in row]
        if len(rows) < 2 or len(cells) < 4:
            continue
        filled = sum(1 for c in cells if c)
        if filled / max(1, len(cells)) < 0.35:
            continue
        counter += 1
        bid = f"p{page_no}_b{counter}"
        path = img_root / f"{bid}.png"
        clip = [max(0, bbox[0] - 3), max(0, bbox[1] - 3),
                min(page.rect.width, bbox[2] + 3), min(page.rect.height, bbox[3] + 3)]
        _pixmap(page, clip, path, dpi=300)
        out.append(Block(id=bid, page=page_no, kind="table", text="tableau",
                         bbox=clip, image=str(path), width_frac=1.0, label="tableau"))
    return out, counter


def _has_long_line_between(lines: list[dict] | None, y0: float, y1: float,
                           x0: float, x1: float) -> bool:
    """两条横线之间是否夹着正文（长句）；表格单元格里的短标签不算。"""
    for ln in lines or []:
        bb = ln.get("bbox") or (0, 0, 0, 0)
        cy = (bb[1] + bb[3]) / 2
        if not (y0 < cy < y1):
            continue
        if len(ln.get("text") or "") < 40:
            continue
        overlap = min(bb[2], x1) - max(bb[0], x0)
        if overlap >= 0.5 * (bb[2] - bb[0]):
            return True
    return False


def _rule_boxes(page, lines: list[dict] | None = None) -> list[tuple[float, float, float, float]]:
    """找出“用横线+竖线画出来”的表格区域：返回 (y_top, y_bottom, x_left, x_right)。

    讲义里让学生填写的表格不是表格对象，`find_tables()` 返回空；但它们的框线
    是矢量路径。这里按几何特征找：一组等距长横线，配上贯穿其中的若干竖线。
    整版圆角外框（整幅宽的横线）会被排除，避免把正文段落吞进表里。
    """
    content_w = CONTENT_RIGHT - CONTENT_LEFT
    hs: list[tuple[float, float, float]] = []
    vs: list[tuple[float, float, float]] = []
    for d in page.get_drawings():
        r = pymupdf.Rect(d.get("rect") or (0, 0, 0, 0))
        if r.y0 < CONTENT_TOP or r.y1 > CONTENT_BOTTOM:
            continue
        if r.height <= 2.5 and r.width > 0.55 * content_w:
            if r.width >= 0.96 * content_w:      # 整版外框/分节横线
                continue
            hs.append((r.y0, r.x0, r.x1))
        elif r.width <= 2.5 and r.height > 25:
            vs.append((r.x0, r.y0, r.y1))
    hs.sort()
    boxes: list[tuple[float, float, float, float]] = []
    i = 0
    while i < len(hs):
        j = i
        while j + 1 < len(hs) and 0.5 <= hs[j + 1][0] - hs[j][0] <= 130:
            if _has_long_line_between(lines, hs[j][0], hs[j + 1][0],
                                      min(hs[j][1], hs[j + 1][1]), max(hs[j][2], hs[j + 1][2])):
                break
            j += 1
        if j - i >= 2:                      # 至少 3 条横线才像表格
            top, bottom = hs[i][0], hs[j][0]
            x0 = min(h[1] for h in hs[i:j + 1])
            x1 = max(h[2] for h in hs[i:j + 1])
            inner = [v for v in vs if x0 - 4 <= v[0] <= x1 + 4
                     and v[2] > top and v[1] < bottom]
            if len(inner) >= 2:
                bx0 = min([x0] + [v[0] for v in inner]) - 3
                bx1 = max([x1] + [v[0] for v in inner]) + 3
                boxes.append((top - 3, bottom + 3, bx0, bx1))
        i = j + 1 if j > i else i + 1
    # 同一张表常被拆成几段（行距很小时分成多个 run），合并相互重叠的框
    merged: list[list[float]] = [list(b) for b in boxes]
    changed = True
    while changed:
        changed = False
        for i in range(len(merged)):
            for j in range(i + 1, len(merged)):
                a, b = merged[i], merged[j]
                near_y = (a[0] <= b[1] + 2 and b[0] <= a[1] + 2) or abs(a[1] - b[0]) <= 25 or abs(b[1] - a[0]) <= 25
                near_x = (a[2] <= b[3] + 2 and b[2] <= a[3] + 2) or (
                    min(a[3], b[3]) - max(a[2], b[2]) >= 0.6 * min(a[3] - a[2], b[3] - b[2]))
                if near_y and near_x:
                    merged[i] = [min(a[0], b[0]), min(a[1], b[1]),
                                 min(a[2], b[2]), max(a[3], b[3])]
                    merged[i][3] = max(a[3], b[3])
                    merged[i][2] = min(a[2], b[2])
                    merged[i][1] = max(a[1], b[1])
                    merged.pop(j)
                    changed = True
                    break
            if changed:
                break
    return [(m[0], m[1], m[2], m[3]) for m in merged]


def _covered(r: pymupdf.Rect, boxes: list[list[float]], frac: float = 0.4) -> bool:
    """r 的面积有多大比例落在已有表格/图片框里（用于避免重复裁同一块）。"""
    area = max(1.0, r.width * r.height)
    for bx in boxes:
        inter = (max(0.0, min(r.x1, bx[2]) - max(r.x0, bx[0]))
                 * max(0.0, min(r.y1, bx[3]) - max(r.y0, bx[1])))
        if inter >= frac * area:
            return True
    return False


def _cluster(items: list[pymupdf.Rect], tol: float) -> list[pymupdf.Rect]:
    """把相交（含 tol 误差）的矩形聚成簇，反复合并直到稳定。"""
    clusters: list[pymupdf.Rect] = []
    for r in items:
        for i, c in enumerate(clusters):
            if c.intersects(r + (-tol, -tol, tol, tol)):
                clusters[i] = c | r
                break
        else:
            clusters.append(pymupdf.Rect(r))
    changed = True
    while changed:
        changed = False
        for i in range(len(clusters)):
            for j in range(i + 1, len(clusters)):
                if clusters[i].intersects(clusters[j] + (-tol, -tol, tol, tol)):
                    clusters[i] = clusters[i] | clusters[j]
                    clusters.pop(j)
                    changed = True
                    break
            if changed:
                break
    return clusters


def _drawing_blocks(page, page_no: int, counter: int, img_root: Path,
                    exclude: list[list[float]], lines: list[dict] | None = None):
    """Vector schematics (circuit diagrams drawn as strokes, not images)."""
    content_w = CONTENT_RIGHT - CONTENT_LEFT
    rects: list[pymupdf.Rect] = []
    for d in page.get_drawings():
        r = pymupdf.Rect(d.get("rect") or (0, 0, 0, 0))
        if r.width < 2 and r.height < 2:
            continue
        if r.y0 < CONTENT_TOP or r.y1 > CONTENT_BOTTOM:
            continue
        if r.width > 0.8 * content_w and r.height < 5:
            continue
        if any(_inside(r, box) for box in exclude):
            continue
        rects.append(r)
    if len(rects) < 6:
        return [], counter

    out: list[Block] = []
    free: list[pymupdf.Rect] = []
    taken: list[list[float]] = []

    def emit_figure(rect: pymupdf.Rect) -> None:
        nonlocal counter
        counter += 1
        bid = f"p{page_no}_b{counter}"
        path = img_root / f"{bid}.png"
        clip = [max(0, rect.x0 - 10), max(0, rect.y0 - 8),
                min(page.rect.width, rect.x1 + 10), min(page.rect.height, rect.y1 + 8)]
        _pixmap(page, clip, path, dpi=300)
        wf = max(0.35, min(1.0, (rect.width + 12) / content_w))
        out.append(Block(id=bid, page=page_no, kind="figure", text="",
                         bbox=clip, image=str(path), width_frac=round(wf, 3),
                         label="schema"))

    # 先按 2pt 拆成独立图元簇：整版圆角框、表格网格、电路图会各自成形。
    for c in _cluster(rects, 2):
        if c.width < 30 or c.height < 25:
            continue
        if lines is not None and _longest_line_inside(lines, c) > 26:
            # 文字版式框：先看里面有没有真正的表格网格
            grid = _grid_rect(page, c)
            if grid is not None and sum(1 for r in rects if _inside(r, grid, 2)) >= 6:
                counter += 1
                bid = f"p{page_no}_b{counter}"
                path = img_root / f"{bid}.png"
                clip = [max(0, grid.x0 - 3), max(0, grid.y0 - 3),
                        min(page.rect.width, grid.x1 + 3), min(page.rect.height, grid.y1 + 3)]
                _pixmap(page, clip, path, dpi=300)
                out.append(Block(id=bid, page=page_no, kind="table", text="tableau",
                                 bbox=clip, image=str(path), width_frac=1.0,
                                 label="tableau"))
                taken.append(clip)
                continue
            # 文字框里也可能嵌着电路图：只用“窄小图元”重新聚合，避开整版外框
            subs = [r for r in rects
                    if _inside(r, [c.x0, c.y0, c.x1, c.y1], 1.0)
                    and r.width < 170 and r.height < 170]
            for sc in _cluster(subs, 12):
                if sc.width < 55 or sc.height < 40:
                    continue
                if _longest_line_inside(lines, sc) > 14:
                    continue
                if sum(1 for r in subs if _inside(r, sc, 1.0)) < 6:
                    continue
                if _covered(sc, exclude):
                    continue
                emit_figure(sc)
            continue
        free.append(c)

    # 再把相邻的“无字图元”合并（一张电路图常被拆成几段）
    for c in _cluster(free, 10):
        if c.width < 55 or c.height < 40:
            continue
        members = sum(1 for r in rects if _inside(r, [c.x0, c.y0, c.x1, c.y1], 1.0))
        if members < 6:
            continue
        if lines is not None and _chars_inside(lines, c) > 80:
            continue
        if _covered(c, exclude):
            continue
        emit_figure(c)
    return out, counter


def _is_inline_math(run: list[dict], text_rows: list[dict]) -> bool:
    """True when a math run is a phrase inside a sentence, not a display formula.

    A display equation is either tall (fractions, sums) or occupies most of the
    line width.  An inline formula is short, one text line high, and sits
    between two prose rows of the same paragraph — cropping it as its own block
    splits the sentence in two.
    """
    y0 = min(r["bbox"][1] for r in run)
    y1 = max(r["bbox"][3] for r in run)
    x0 = min(r["bbox"][0] for r in run)
    x1 = max(r["bbox"][2] for r in run)
    if y1 - y0 > 16.0:
        return False
    if (x1 - x0) > 0.45 * (CONTENT_RIGHT - CONTENT_LEFT):
        return False
    above = [r for r in text_rows if r["bbox"][3] <= y0 + 2.0]
    below = [r for r in text_rows if r["bbox"][1] >= y1 - 2.0]
    if not above or not below:
        return False
    prev = max(above, key=lambda r: r["bbox"][3])
    nxt = min(below, key=lambda r: r["bbox"][1])
    return (y0 - prev["bbox"][3]) < 8.0 and (nxt["bbox"][1] - y1) < 8.0


def build_document(pdf: str | Path, course: str, tp: str,
                   image_dir: str | Path) -> TPDocument:
    src = Path(pdf).resolve()
    img_root = Path(image_dir).resolve()
    img_root.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open(src)
    all_blocks: list[Block] = []
    counter = 0
    inline_no = 0
    inline_images: dict[str, str] = {}

    for page_no, page in enumerate(doc, 1):
        lines = _page_lines(page)

        # 1) genuine tables, whatever their caption
        tblocks, counter = _table_blocks(page, page_no, counter, img_root)
        all_blocks.extend(tblocks)
        boxes: list[list[float]] = [b.bbox for b in tblocks]

        # 2) framed "Mesures :" blocks that find_tables cannot see (open borders)
        for a, b in _table_ranges(lines):
            probe = [CONTENT_LEFT, a, CONTENT_RIGHT, b]
            if any(_center_inside({"bbox": [(probe[0] + probe[2]) / 2, (a + b) / 2,
                                            (probe[0] + probe[2]) / 2, (a + b) / 2]}, box)
                   for box in boxes):
                continue
            counter += 1
            bid = f"p{page_no}_b{counter}"
            path = img_root / f"{bid}.png"
            clip = [CONTENT_LEFT - 4, a - 1, CONTENT_RIGHT + 4, b + 1]
            _pixmap(page, clip, path, dpi=300)
            all_blocks.append(Block(id=bid, page=page_no, kind="table",
                                    text="Mesures (tableau original)", bbox=clip,
                                    image=str(path), width_frac=1.0, label="tableau"))
            boxes.append(clip)

        # 2.5) 用横线+竖线画出来的表格（标题带、整版外框不算）
        rule_tables: list[tuple[Block, list[float]]] = []
        for a, b, x0, x1 in _rule_boxes(page, lines):
            if _max_size_inside(lines, [x0, a, x1, b]) >= 13:
                continue                     # 标题/横幅一类的大字区域
            probe = [(x0 + x1) / 2, (a + b) / 2, (x0 + x1) / 2, (a + b) / 2]
            if any(_center_inside({"bbox": [probe[0], probe[1], probe[0], probe[1]]}, box)
                   for box in boxes):
                continue
            counter += 1
            bid = f"p{page_no}_b{counter}"
            path = img_root / f"{bid}.png"
            clip = [max(0, x0 - 4), max(0, a - 2),
                    min(page.rect.width, x1 + 4), min(page.rect.height, b + 2)]
            _pixmap(page, clip, path, dpi=300)
            blk = Block(id=bid, page=page_no, kind="table", text="tableau", bbox=clip,
                        image=str(path), width_frac=1.0, label="tableau")
            all_blocks.append(blk)
            boxes.append(clip)
            rule_tables.append((blk, clip))

        # 3) 矢量电路图；若某个“图”其实紧贴上面某张表（表格缺线的行），并进那张表
        dblocks, counter = _drawing_blocks(page, page_no, counter, img_root, boxes, lines)
        for blk in dblocks:
            target = None
            for tb, tclip in rule_tables:
                overlap = min(blk.bbox[2], tclip[2]) - max(blk.bbox[0], tclip[0])
                if overlap < 0.4 * (blk.bbox[2] - blk.bbox[0]):
                    continue
                gap = max(blk.bbox[1] - tclip[3], tclip[1] - blk.bbox[3])
                if -60 <= gap <= 26:
                    target = (tb, tclip)
                    break
            if target is None:
                all_blocks.append(blk)
                boxes.append(blk.bbox)
                continue
            tb, tclip = target
            grown = [min(tb.bbox[0], blk.bbox[0]), min(tb.bbox[1], blk.bbox[1]),
                     max(tb.bbox[2], blk.bbox[2]), max(tb.bbox[3], blk.bbox[3])]
            tb.bbox = grown
            tclip[:] = grown
            _pixmap(page, grown, Path(tb.image), dpi=300)
            Path(blk.image).unlink(missing_ok=True)

        usable = [ln for ln in lines
                  if not any(_center_inside(ln, box) for box in boxes)]
        rows = [_join_row(r) for r in _same_row(usable)]
        text_rows, math_runs = _math_run_rows(rows)
        for run in math_runs:
            if _is_inline_math(run, text_rows):
                # 句子中间的公式：不单独成块，在原句位置留一个标记，
                # 排版时换成高度约一个汉字的小图，句子不会被劈开。
                inline_no += 1
                marker = f"⟦M{inline_no}⟧"
                ix0 = min(r["bbox"][0] for r in run) - 2
                ix1 = max(r["bbox"][2] for r in run) + 2
                iclip = [max(0, ix0),
                         min(r["bbox"][1] for r in run) - 2,
                         min(page.rect.width, ix1),
                         max(r["bbox"][3] for r in run) + 2]
                ipath = img_root / f"inline_{inline_no}.png"
                _pixmap(page, iclip, ipath, dpi=400)
                inline_images[marker] = str(ipath)
                above = [r for r in text_rows if r["bbox"][3] <= iclip[1] + 2.0]
                if above:
                    host = max(above, key=lambda r: r["bbox"][3])
                    host["text"] = (host["text"].rstrip() + " " + marker).strip()
                continue
            counter += 1
            bid = f"p{page_no}_b{counter}"
            x0 = min(r["bbox"][0] for r in run) - 2
            x1 = max(r["bbox"][2] for r in run) + 2
            # 同一行的公式右边常紧挨着电路图的元件标注（C、L、u…），
            # 裁图会把图的一角带进来，形成“C|u”这种碎片。
            # 若裁框与某个表格/图框横向重叠，就把重叠段让给图。
            for box in boxes:
                if min(x1, box[2]) - max(x0, box[0]) <= 0:
                    continue
                if box[0] <= x0 < box[2]:
                    x0 = max(x0, box[2] + 2)
                elif box[0] < x1 <= box[2]:
                    x1 = min(x1, box[0] - 2)
            if x1 - x0 < 40:
                continue
            # 上下各留 6pt：数学字形的 bbox 不含分式横线两侧的留白，紧贴裁切会
            # 把分子/分母削掉半行。
            clip = [x0,
                    min(r["bbox"][1] for r in run) - 6,
                    x1,
                    max(r["bbox"][3] for r in run) + 6]
            path = img_root / f"{bid}.png"
            _pixmap(page, clip, path, dpi=300)
            frac = (clip[2] - clip[0]) / max(1.0, CONTENT_RIGHT - CONTENT_LEFT)
            all_blocks.append(Block(id=bid, page=page_no, kind="math",
                                    text="formule (image)", bbox=clip,
                                    image=str(path),
                                    width_frac=min(1.0, max(0.10, frac)),
                                    label="formule"))
        groups = _merge_groups(text_rows)
        split: list[dict] = []
        for group in groups:
            for part in _split_heading_body(group):
                split.extend(_split_formula_text(part))
        for group in split:
            _fix_heading_order(group)
        # Join consecutive fragments of one display equation.
        groups = []
        for group in split:
            if (groups and group["kind"] == "formula"
                    and groups[-1]["kind"] == "formula"):
                groups[-1]["text"] = (groups[-1]["text"].rstrip() + " " + group["text"].strip()).strip()
                groups[-1]["bbox"][2] = max(groups[-1]["bbox"][2], group["bbox"][2])
                groups[-1]["bbox"][3] = max(groups[-1]["bbox"][3], group["bbox"][3])
            else:
                groups.append(group)
        groups.sort(key=lambda g: (g["bbox"][1], g["bbox"][0]))

        for group in groups:
            counter += 1
            bid = f"p{page_no}_b{counter}"
            kind = _classify(group)
            all_blocks.append(Block(
                id=bid, page=page_no, kind=kind, text=group["text"],
                bbox=[float(v) for v in group["bbox"]],
                image="", width_frac=1.0,
                size=float(group.get("size") or 0.0),
            ))

        figs, counter = _figure_blocks(page, page_no, counter, img_root)
        all_blocks.extend(figs)

    all_blocks.sort(key=lambda b: (b.page, b.bbox[1] if b.bbox else 0,
                                   b.bbox[0] if b.bbox else 0))
    # Decorative rules and dashed separators extract as bare punctuation; they
    # are not content and would otherwise become a line of "– – –" in the guide.
    all_blocks = [b for b in all_blocks
                  if b.kind in {"table", "figure", "math"}
                  or re.search(r"[0-9A-Za-z\u00c0-\u024f\u0370-\u03ff"
                               r"\u4e00-\u9fff]", b.text or "")]
    all_blocks = _merge_items(all_blocks)

    # The top title band is text, not a screenshot.  Combine its fragments.
    # 公式/图/表的占位文本绝不能进标题（否则标题变成 “formule (image)”。
    top = [b for b in all_blocks
           if b.page == 1 and b.bbox and b.bbox[1] < 95
           and b.kind not in {"math", "figure", "table"}]
    if top:
        text = "\n".join(b.text for b in top if b.text).strip()
        if text:
            title_block = Block(
                id="p1_title", page=1, kind="title", text=text,
                bbox=[min(b.bbox[0] for b in top), min(b.bbox[1] for b in top),
                      max(b.bbox[2] for b in top), max(b.bbox[3] for b in top)],
                image="", width_frac=1.0, label="title",
                size=max((b.size for b in top), default=0.0))
            all_blocks = [b for b in all_blocks if b not in top]
            all_blocks.insert(0, title_block)
            # A long title can wrap onto a second, centered heading-like line
            # (e.g. "TP 5. ... à l'entrée de" / "l'oscilloscope").
            if len(all_blocks) > 1:
                nxt = all_blocks[1]
                if (nxt.page == 1 and nxt.kind in {"h1", "h2", "h3"}
                        and nxt.bbox and title_block.bbox
                        and nxt.bbox[1] - title_block.bbox[3] < 12
                        and nxt.bbox[0] > 140
                        and nxt.text[:1].islower()):
                    title_block.text = (title_block.text.rstrip() + " "
                                        + nxt.text.lstrip()).strip()
                    all_blocks.pop(1)

    title = ""
    try:
        title = (doc.metadata or {}).get("title") or ""
    except Exception:
        pass
    document = TPDocument(pdf=src, course=course, tp=tp, title=title,
                          page_count=len(doc), blocks=all_blocks,
                          inline_math=dict(inline_images))
    doc.close()
    (img_root / "document.json").write_text(
        json.dumps(document.to_json(), ensure_ascii=False, indent=2), encoding="utf-8")
    return document