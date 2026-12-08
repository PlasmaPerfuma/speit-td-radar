# -*- coding: utf-8 -*-
"""Statement extraction from the page image, for review and (later) for the pipeline.

Why images.  On these handouts the text layer cannot represent the formulas:
pdftotext renders them as fragments ("3^1 sinp x1 q" for sin(1/x)/x), and a
language model handed that text does not say "I cannot read it" — it rewrites
the exercise as the textbook problem it resembles.  Séries TD11 came out with
5 of 15 sub-questions unrecognisable this way.  The printed page itself is
unambiguous, so we crop the exercise and let the model read the image.

What the model is allowed to do here: transcribe.  Every deviation (invented
bound, dropped exponent, guessed integrand) is a bug, so the prompt forbids
completion, requires [[UNREADABLE]] where the image is unclear, and the review
report puts the crop next to the transcription so a human can check it.

Usage:
    python -c "import statements; statements.review('TD-11.pdf', 'out/_review/td11')"
    tdradar check --pdf TD-11.pdf --review
"""
from __future__ import annotations

import base64
import json
import re
from pathlib import Path

import pymupdf

import llm

HEAD_RE = re.compile(r"^\s*Exercice\s+(\d+)", re.I)
DPI = 180
UP_MARGIN = 34      # displayed integrals often sit above the heading line
DOWN_MARGIN = 4

SYSTEM = """你是一个严谨的排版转录员。你只做一件事：把图像里的法语数学题目逐字抄成文本。
你绝不改写、绝不补全、绝不猜测。看不清就写 [[UNREADABLE]]。"""

TEMPLATE = """下面是法国预科（SPEIT）练习题的一次裁剪图，出自《{td}》。

请逐字转写这道题（{no}）的题面：
- 只抄图上真正印出的内容，不翻译、不解释、不解答、不补全；
- 数字、上下限、指数、分母、括号一律照抄，不得改成更常见的题；
- 公式用 LaTeX：行内用美元符号包裹；
- 图上模糊或裁掉的部分写 [[UNREADABLE]]，宁可留空也不要猜；
- 小问逐条拆开，label_fr 用原文的 "1."、"2."；
- 题里没有编号的句子（例如 "On note ensuite pour n ≥ 1, g_n = f - f_n."）绝对不能丢：
  接在它前面那条小问的 text_fr 末尾；如果它出现在第一条小问之前，就写进 statement_intro_fr；
- note_fr 只用来写「哪里看不清 / 与本题无关」，不要往里塞题目内容；
- 如果图上其实没有这道题（跨页或裁剪错位），把 statement_items 留空并在 note_fr 说明。

只输出一个 JSON 对象，不要加代码块标记，不要写注释：
{"no": "{no}", "statement_intro_fr": "题干总起句，原文照抄；没有就空字符串",
 "statement_items": [{"label_fr": "1.", "text_fr": "原文，公式用美元符号包裹"}],
 "note_fr": ""}"""


def _lines(page) -> list[dict]:
    out = []
    for block in page.get_text("dict").get("blocks", []):
        for line in block.get("lines", []):
            text = "".join(span.get("text", "") for span in line.get("spans", [])).strip()
            if not text:
                continue
            x0, y0, x1, y1 = line["bbox"]
            out.append({"x0": x0, "y0": y0, "x1": x1, "y1": y1, "text": text})
    return out


def regions(pdf: Path | str) -> list[dict]:
    """One region per "Exercice N" heading, in native reading order.

    Delegates to vision_source: the column-major cut here used to drag the next
    exercise's statement into the previous crop and to lose questions that
    continue at the top of the right column.
    """
    import vision_source
    return vision_source.regions(pdf)


def crop(pdf: Path | str, region: dict, out_png: Path | str) -> Path:
    import vision_source
    return vision_source.crop(pdf, region, out_png)


def _json_from(text: str) -> dict:
    text = text.strip()
    fence = chr(96) * 3
    if text.startswith(fence):
        text = text.split("\n", 1)[1] if "\n" in text else text[len(fence):]
        text = text.rsplit(fence, 1)[0]
    first, last = text.find("{"), text.rfind("}")
    if first >= 0 and last > first:
        text = text[first:last + 1]
    return json.loads(text)


def transcribe(png: Path | str, no: str, td: str = "", model: str | None = None) -> tuple[dict, dict]:
    payload = base64.b64encode(Path(png).read_bytes()).decode()
    messages = [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": [
            {"type": "text", "text": TEMPLATE.replace("{td}", td or "TD").replace("{no}", no)},
            {"type": "image_url", "image_url": {"url": "data:image/png;base64," + payload}},
        ]},
    ]
    raw, usage = llm.chat(messages, model=model, max_tokens=3000, reasoning_effort="none")
    try:
        data = _json_from(raw)
    except Exception:  # noqa: BLE001
        retry = messages + [{"role": "user", "content": "上一条不是合法 JSON（可能被截断）。"
                             "只重新输出那个 JSON 对象，缩到最少字段，不要任何其他文字。"}]
        try:
            raw2, usage2 = llm.chat(retry, model=model, max_tokens=3000,
                                    reasoning_effort="none")
            data = _json_from(raw2)
            for key, val in usage2.items():
                if isinstance(val, int) and isinstance(usage.get(key), int):
                    usage[key] += val
        except Exception:  # noqa: BLE001
            data = {"no": no, "statement_intro_fr": "", "statement_items": [],
                    "note_fr": "JSON 解析失败：" + raw[:300]}
    return data, usage


def review(pdf: Path | str, outdir: Path | str, td: str = "", model: str | None = None,
           max_exercises: int = 0) -> dict:
    """Crop every exercise, transcribe it, and write review.md + review.json."""
    pdf, outdir = Path(pdf), Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    regs = regions(pdf)
    if max_exercises:
        regs = regs[:max_exercises]
    results: list[dict] = []
    tokens = 0
    for region in regs:
        no = f"Exercice {region['no']}"
        png = crop(pdf, region, outdir / f"ex{region['no']}.png")
        data, usage = transcribe(png, no, td, model)
        tokens += int(usage.get("prompt_tokens") or 0) + int(usage.get("completion_tokens") or 0)
        items = data.get("statement_items") or []
        results.append({"no": no, "region": region, "image": png.name,
                        "transcript": data, "items": len(items),
                        "unreadable": sum(1 for item in items
                                          if "[[UNREADABLE]]" in str(item.get("text_fr", ""))) })

    lines = [f"# {td or pdf.stem} 抽题核对", "",
             f"来源：{pdf}　题块图：同一目录下 exN.png", ""]
    for item in results:
        lines.append(f"## {item['no']}")
        lines.append(f"![{item['no']}]({item['image']})")
        lines.append("")
        if item["transcript"].get("statement_intro_fr"):
            lines.append("> " + item["transcript"]["statement_intro_fr"])
            lines.append("")
        for sub in item["transcript"].get("statement_items") or []:
            lines.append(f"{sub.get('label_fr', '')} {sub.get('text_fr', '')}")
            lines.append("")
        if item["transcript"].get("note_fr"):
            lines.append(f"*note*：{item['transcript']['note_fr']}")
            lines.append("")
    (outdir / "review.md").write_text("\n".join(lines), encoding="utf-8")

    summary = {"pdf": str(pdf), "exercises": len(results), "tokens": tokens,
               "results": [{k: v for k, v in r.items() if k != "image"} for r in results]}
    (outdir / "review.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2),
                                        encoding="utf-8")
    return summary
