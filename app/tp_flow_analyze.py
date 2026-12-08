# -*- coding: utf-8 -*-
"""Translate an ordered TP block document into inline Chinese notes.

This is intentionally a translation pass, not a rewrite pass.  The source
French text is exported as images by ``tp_document`` and remains visually
untouched; the model only supplies one Chinese paragraph per source block.
"""
from __future__ import annotations

import json
import re

import llm
from tp_document import TPDocument


PROMPT = r"""你是巴黎卓越工程师学院（SPEIT）的法语实验课助教。下面是一份法语 TP 讲义的**按阅读顺序编号的块**。请逐块翻译成中文，供中国学生对照阅读。

要求：
1. 每个有文字内容的块单独翻译；标题、列表项、段落都要译。不要合并块，不要改变顺序。
2. 忠实翻译，不概括、不补充、不写解题过程；保留原文中的数学符号、变量名、单位、仪器名。
3. 纯公式块、页码块、图片块、表格块可以不译，返回空字符串。
4. 原文中的 `—` 保留为中文项目符号或破折号；数字编号保留。
5. 只输出一个合法 JSON 对象，不要 Markdown，不要解释：
{"translations": {"p1_b1": "中文翻译", "p1_b2": "..."}}

块列表：
{blocks}
"""


def _clean_json(text: str) -> str:
    text = (text or "").strip()
    text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.I)
    text = re.sub(r"\s*```$", "", text)
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        text = text[start:end + 1]
    return text


def translate(document: TPDocument, model: str | None = None,
              max_tokens: int | None = None) -> tuple[dict, str, dict]:
    blocks = []
    for b in document.blocks:
        if b.kind in {"figure", "table"}:
            continue
        blocks.append(f"[{b.id}] {b.text}")
    prompt = PROMPT.replace("{blocks}", "\n\n".join(blocks))
    messages = [
        {"role": "system", "content": "你是严谨的法语学术翻译，只输出合法 JSON。"},
        {"role": "user", "content": prompt},
    ]
    raw, usage = llm.chat(
        messages, model=model, max_tokens=max_tokens or 30000,
        temperature=0.1, timeout=240, response_format={"type": "json_object"},
    )
    try:
        data = json.loads(_clean_json(raw))
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"translation JSON invalid: {exc}; head={raw[:200]!r}") from exc
    trans = data.get("translations") if isinstance(data, dict) else None
    if not isinstance(trans, dict):
        trans = {}
    # Keep only known ids, strip stray newlines, never invent content.
    known = {b.id for b in document.blocks}
    clean = {}
    for key, value in trans.items():
        if key in known:
            clean[key] = str(value or "").strip()
    return clean, raw, usage


def attach_translations(document: TPDocument, translations: dict) -> dict:
    fallback_title = f"{document.course} · {document.tp}"
    return {
        "pdf": str(document.pdf),
        "course": document.course,
        "tp": document.tp,
        "title": document.title,
        "page_count": document.page_count,
        "blocks": [
            {**b.__dict__, "translation_zh": (
                translations.get(b.id, "")
                or (fallback_title if b.kind == "title" else "")
            )}
            for b in document.blocks
        ],
    }
