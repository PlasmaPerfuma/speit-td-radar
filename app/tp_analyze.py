# -*- coding: utf-8 -*-
"""LLM annotation pass for TP Radar.

One call analyses the whole sujet.  The model identifies pre-class work
(including theory questions and software manipulations) and produces
page-anchored Chinese annotations.  The original PDF is never rewritten:
the renderer keeps it intact and puts these annotations on facing pages.
"""
from __future__ import annotations

import json
import re

import llm
from tp_extract import TPSource


PROMPT = r"""你是巴黎卓越工程师学院（SPEIT）的实验课助教。输入是一份法语 TP（Travaux Pratiques）讲义，按原 PDF 页码分段。请只输出一个 JSON 对象，不要 Markdown，不要解释。

任务：
1. 判断是否存在“课前任务”（préparation / avant le TP / à rendre sur Canvas / questions à préparer）。课前任务可以是理论题、软件操作、阅读或提交材料。不要把“TP 进行中才做的题”误判为课前任务。
2. 对每个课前任务：给出法语题干的中文翻译、相关知识点、可直接提交的解题步骤与结论。理论题要逐步推导；数值题给出公式和结果；软件题（如 LTspice）只写文字版操作步骤、关键设置、方法和图例说明，不要生成或引用图片、不要依赖网络图片。
3. 对原 PDF 每页中值得插入的段落/操作/提醒，给出页码锚定的中文注释。注释是“增量”：帮助理解或操作，不要重抄整页。
4. 对每个 Protocole 给出中文速览：目标、4–7 个短步骤、需要记录的数据、注意事项/安全。保留原顺序和原意，不要改写原文结论。

严格要求：
- 所有 `page` 必须是输入中 `[[PAGE n]]` 的真实页码，从 1 开始。
- `page_notes` 按页码升序；同一页可有 1–3 条，避免重复。
- 原讲义是法语；`prompt_fr` 只摘录定位用的短句，不要大段复制。
- 不知道或原文没有的数据写“原文未给出”，不要编造数值、设备或软件版本。
- 不要输出图片 URL、不要建议下载图片。
- 输出必须是合法 JSON，字符串内不要出现未转义换行。

JSON 结构：
{
  "title_zh": "标题中文",
  "overview_zh": "2–4 句整份 TP 的中文总览：做什么、分几部分、课前要交什么",
  "preclass": {
    "present": true,
    "summary_zh": "一句话说明课前任务",
    "deadline_zh": "原文给出的截止/提交方式；没有则写原文未给出",
    "tasks": [
      {
        "label": "Question 1",
        "page": 2,
        "kind": "theory|software|reading|submission|unknown",
        "prompt_fr": "短法语定位句",
        "translation_zh": "题干完整中文翻译",
        "knowledge": ["知识点1", "知识点2"],
        "solution_steps": ["步骤1", "步骤2", "步骤3"],
        "answer_zh": "最终结论；没有数值则给公式",
        "software": {
          "steps": ["操作步骤1", "操作步骤2"],
          "key_points": ["关键设置/参数"],
          "method": "方法说明",
          "legend": ["图例/符号说明"]
        }
      }
    ]
  },
  "page_notes": [
    {
      "page": 1,
      "heading_fr": "Travail de préparation",
      "kind": "translation|note|warning|protocol",
      "translation_zh": "该段的中文翻译/解释",
      "note_zh": "补充说明；没有可留空"
    }
  ],
  "protocols": [
    {
      "page": 3,
      "name": "Protocole 1",
      "goal_zh": "这个方案要测什么",
      "steps_zh": ["步骤1", "步骤2", "步骤3", "步骤4"],
      "data_zh": ["要记录 zi、zf 等"],
      "cautions_zh": ["注意/安全"]
    }
  ]
}

输入：
课程：{course}
TP：{tp_short}

{source}
{ppt}"""


def _clean_json(text: str) -> str:
    text = (text or "").strip()
    text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.I)
    text = re.sub(r"\s*```$", "", text)
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        text = text[start:end + 1]
    return text


def _int(value, default: int = 1, maximum: int = 999) -> int:
    try:
        n = int(value)
    except Exception:
        return default
    return max(1, min(maximum, n))


def _find_page(pages: list[str], needle: str) -> int | None:
    if not needle:
        return None
    needle = needle.strip()
    for i, page in enumerate(pages, 1):
        if needle and needle.lower() in page.lower():
            return i
    # try a distinctive prefix / short anchor
    words = re.findall(r"[\wÀ-ÿ]{4,}", needle)
    for word in words[:3]:
        for i, page in enumerate(pages, 1):
            if word.lower() in page.lower():
                return i
    return None


def normalize(data: dict, source: TPSource) -> dict:
    if not isinstance(data, dict):
        data = {}
    pages = source.pages
    total = max(1, len(pages))
    data["title_zh"] = str(data.get("title_zh") or source.tp)
    data["overview_zh"] = str(data.get("overview_zh") or "")

    pre = data.get("preclass")
    if not isinstance(pre, dict):
        pre = {}
    tasks = []
    for raw in pre.get("tasks") or []:
        if not isinstance(raw, dict):
            continue
        task = dict(raw)
        task["label"] = str(task.get("label") or "Question")
        label_page = _find_page(pages, task["label"])
        task["page"] = _int(task.get("page"), label_page or 1, total)
        task["kind"] = str(task.get("kind") or "unknown").lower()
        if task["kind"] not in {"theory", "software", "reading", "submission", "unknown"}:
            task["kind"] = "unknown"
        task["translation_zh"] = str(task.get("translation_zh") or "")
        task["knowledge"] = [str(x) for x in (task.get("knowledge") or []) if str(x).strip()]
        task["solution_steps"] = [str(x) for x in (task.get("solution_steps") or []) if str(x).strip()]
        task["answer_zh"] = str(task.get("answer_zh") or "")
        sw = task.get("software")
        task["software"] = sw if isinstance(sw, dict) else {}
        tasks.append(task)
    pre["present"] = bool(pre.get("present", bool(tasks)))
    pre["summary_zh"] = str(pre.get("summary_zh") or "")
    pre["deadline_zh"] = str(pre.get("deadline_zh") or "")
    pre["tasks"] = tasks
    data["preclass"] = pre

    notes = []
    for raw in data.get("page_notes") or []:
        if not isinstance(raw, dict):
            continue
        note = dict(raw)
        heading = str(note.get("heading_fr") or "")
        page_hint = _find_page(pages, heading)
        note["page"] = _int(note.get("page"), page_hint or 1, total)
        note["heading_fr"] = heading
        note["kind"] = str(note.get("kind") or "note").lower()
        note["translation_zh"] = str(note.get("translation_zh") or "")
        note["note_zh"] = str(note.get("note_zh") or "")
        if note["translation_zh"] or note["note_zh"]:
            notes.append(note)
    data["page_notes"] = notes

    protocols = []
    for raw in data.get("protocols") or []:
        if not isinstance(raw, dict):
            continue
        proto = dict(raw)
        name = str(proto.get("name") or "Protocole")
        proto["name"] = name
        proto["page"] = _int(proto.get("page"), _find_page(pages, name) or 1, total)
        proto["goal_zh"] = str(proto.get("goal_zh") or "")
        for key in ("steps_zh", "data_zh", "cautions_zh"):
            proto[key] = [str(x) for x in (proto.get(key) or []) if str(x).strip()]
        protocols.append(proto)
    data["protocols"] = protocols
    return data


def analyze(source: TPSource, model: str | None = None,
            max_tokens: int | None = None) -> tuple[dict, str, dict]:
    prompt = PROMPT.replace("{course}", source.course).replace("{tp_short}", source.tp)
    prompt = prompt.replace("{source}", source.text)
    if source.ppt_text:
        prompt = prompt.replace(
            "{ppt}",
            "\n补充 PPT 文本（只用于补充重要实验信息/要求；不要改变原讲义顺序）：\n"
            + source.ppt_text,
        )
    else:
        prompt = prompt.replace("{ppt}", "")
    messages = [
        {"role": "system", "content": "你是严谨的法语实验课助教，只输出合法 JSON。"},
        {"role": "user", "content": prompt},
    ]
    raw, usage = llm.chat(
        messages,
        model=model,
        max_tokens=max_tokens or 22000,
        temperature=0.1,
        response_format={"type": "json_object"},
    )
    raw = raw or ""
    try:
        data = json.loads(_clean_json(raw))
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"LLM returned invalid JSON: {exc}; head={raw[:200]!r}") from exc
    return normalize(data, source), raw, usage
