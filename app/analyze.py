# -*- coding: utf-8 -*-
"""TD statement -> structured teaching JSON -> LaTeX fiche.

Two modes share one schema:

* ``sujet``  (default): only the handout is available (in-class use, the
  corrigé is not published yet).  The model must teach this lecture's new
  concepts and produce a complete worked solution.
* ``corrige``: the official solution text is supplied and must be followed.

Courseware snippets retrieved from the local Canvas library are passed in so
that "things taught in class" come from the actual slides, not from guesses.
"""
from __future__ import annotations

import json
import os
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from llm import chat
import paths
import readability
from td_figure_audit import DRAWING_RE

SYSTEM = """你是 SPEIT（上海交大巴黎卓越工程师学院）法国预科物理/数学的辅导老师。
读者是一个真实的学生：前面所有课的内容他基本掌握，TD 的常规解题套路也会用；
但**本节课的新内容他完全没学**（他没去上课），马上就要去上习题课。
他要能按顺序读完这份文档，就快速明白：这节课讲了什么 → 这道题在问什么 → 怎么做。

写作第一原则：说人话。
- 任何术语/缩写（虚短、负反馈、饱和、截止频率、传递函数…）第一次出现时，先用一句不含术语的白话解释清楚，之后才允许使用这个词；
- 不许用"显然""易得""由…可得""化简得"跳过一个推理步骤；
- 一句话讲不清就拆成两句，不要为了简洁牺牲可理解性；
- 读者没听过这节课，所以"课上讲过"不能作为理由。

语言规则（硬性）：
- 所有讲解、思路、提示、"为什么这样做"一律用**中文**；
- 只有正式解答正文用法语（考试要用），每句/段后紧跟中文对照；
- 法语专有名词第一次出现写成「中文（français）」；
- 所有数学/物理记号用 LaTeX 的 $...$，不要写 m_1、P_i 这类伪代码。

不许编造：课件页码只能引用提供的片段；没有依据的结论注明"课件未覆盖，按标准定义"。
只输出一个 JSON 对象，前后不要任何文字。"""

LECTURE_TEMPLATE = r"""课程：{course}
TD：{td}

本地课件库检索到的相关片段（可能为空；引用时只能用这些标签）：
----------------
{courseware}
----------------

TD 原文：
----------------
{source}
----------------

第一遍：只写"这节课的知识点"，让没上过课的人从零读懂。输出 JSON：
{
 "title": "极短标题（≤6 词，中文）",
 "lecture_zh": "2–3 句中文：这节课对应哪部分内容、学完能做什么",
 "lecture_notes": [
   {
     "term_zh": "中文术语（简短）",
     "fr": "法语术语（只写术语本身，不要写成整句）",
     "one_line_zh": "一句话定义/这是什么东西（≤35 字）",
     "body": ["1–2 段，每段 ≤70 字：成立条件、怎么用"],
     "formulas": ["1–2 条关键公式（纯 LaTeX，不带 $）"],
     "how_to_use_zh": "一句话：题目里看到什么信号就想到它",
     "source": "课件片段标签，如 CM5 p.12；没有依据写 标准定义"
   }
 ]
}

要求：
- 像物理 TD 的知识点卡片一样写：术语 + 一句话定义 + 1–2 句条件/用法 + 公式，短、可查、能直接背。
- 条数按本节实际用到的工具决定，不要硬凑，也不要为了少写而漏掉后面要用的工具。
- 不写"为什么需要它"的长论述、不写最小例子、不写易错清单；这些放到题目解答里讲。
- 只写本节课的新东西；学生已会的基础不要重复。
- 公式密的地方宁可多列一条公式，也不要把推导写成大段文字。
- 不写解答，不写题目思路；这一遍只讲知识。
"""

EXERCISE_TEMPLATE = r"""课程：{course}
TD：{td}

本节课已讲的知识点（术语清单，供你复用同一套叫法）：
{notes}

TD 原文：
----------------
{source}
----------------

第二遍：拆题 + 全题思路预告 + 完整解答。输出 JSON：
{
 "exercises": [
  {
   "no": "Exercice 1",
   "theme_zh": "一句话：这题在练什么",
   "statement_intro_fr": "题干总起句（如 On étudie le filtre...），没有就空字符串",
   "statement_intro_zh": "总起句的中文",
   "statement_items": [
     {"label_fr": "1.", "text_fr": "原文这一问，公式用 $...$", "text_zh": "中文翻译"}
   ],
   "reading_hints": [
     {"term_fr": "pulsation de coupure", "note_zh": "不解释就读不懂题面的词（只解释，不给结论）"}
   ],
   "preview_zh": "全题思路预告 4–8 句：这题整体要干什么、会用到上面哪几条知识点、分几步走、每步产出什么。只能用已讲过的知识解释，不得提前给出最终数值答案，也不得引用还没出现的解答步骤。",
   "strategy_zh": "整体路线 3–6 句散文：为什么按这个顺序做、关键那一步为什么成立",
   "knowledge": [],
   "idea": [{"type": "para", "text": "无 subquestions 时的中文思路"}],
   "solution": [{"blocks": [{"type": "text", "fr": "法语正式作答", "zh": "中文对照"}, {"type": "math", "tex": "关键公式"}]}],
   "subquestions": [
     {
       "label_fr": "原题问句",
       "label_zh": "第 1 问",
       "requires_figure": false,
       "figure_hint": "",
       "idea": [
         {"type": "para", "text": "2–5 句连续说明：这问要什么、为什么想到这个方法、前提是什么"},
         {"type": "step", "text": "只有确有先后操作时才用：做什么 + 依据"},
         {"type": "check", "text": "算完后的量纲/极限/符号自检"}
       ],
       "solution": [{"blocks": []}]
     }
   ]
  }
 ]
}

规则：
- statement_items 必须覆盖题干所有小问，逐条拆开，绝不把多问塞进一个字符串。
- knowledge 是这道题要用的知识点卡片，条数按实际需要（通常 1–3 条），格式与物理 TD 一致：{"title","fr"(只写法语术语),"body":["1–2 句，每句 ≤70 字：定义＋成立条件/用法"],"formulas":["0–2 条纯 LaTeX"]}；写成可背的卡片，不写长段落、不写最小例子。
- reading_hints 只放"不解释就读不懂题面"的术语/记号，0–4 条；禁止写结论（如"低频被阻断"），那属于思路。
- preview_zh 是给"还没看解答"的人看的路线图：讲清做什么、为什么，不许出现最终数值。
- idea 用自然语言写，不要强行一条一句：
  * type=para：2–5 句连续说明（背景、为什么想到这个方法、前提条件）；
  * type=step：确实存在先后操作时才用（如"先求等效电阻，再代分压"），且必须写依据；
  * type=check：算完后的自检。
  每个小问的 idea 篇幅不得少于该问解答正文的 40%；宁可多写前提，也不要写"由…可得"。
- solution 的 text 块：fr 是法语正式作答，zh 是中文对照；公式若在下一个 math 块出现，法语句在 on a / on obtient / d'où 处结束。
- solution 的 math 块：每步最多一条关键公式，纯 LaTeX，不带 $。
- 物理题必须写清：选什么系统、用什么定律、什么假设、代入、结果、单位。
- 作图题（资料明确要求 tracer/représenter）才把 requires_figure 设为 true，并给出可画的 figure_hint。
- 不要输出 Markdown 表格，不要输出 JSON 以外的任何字符。
"""


def clean_source(text: str) -> str:
    text = text.replace("ﬁ", "fi").replace("ﬂ", "fl").replace("ﬀ", "ff")
    text = text.replace("ﬃ", "ffi").replace("ﬄ", "ffl")
    text = re.sub(r"SPEIT 巴院.*?Page\s*\d+\s*/\s*\d+", "", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def parse_json(raw: str) -> dict:
    raw = raw.strip()
    raw = re.sub(r"^```(?:json)?\s*", "", raw)
    raw = re.sub(r"\s*```$", "", raw)
    start, end = raw.find("{"), raw.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("no JSON object found")
    return json.loads(raw[start:end + 1])


def _pairs(value) -> list[dict]:
    out = []
    for item in value or []:
        if isinstance(item, dict):
            out.append({"fr": str(item.get("fr", "")).strip(),
                        "zh": str(item.get("zh", "")).strip()})
        elif isinstance(item, (list, tuple)) and len(item) >= 2:
            out.append({"fr": str(item[0]).strip(), "zh": str(item[1]).strip()})
        elif isinstance(item, str):
            out.append({"fr": item.strip(), "zh": ""})
    return out


def _str_list(value) -> list[str]:
    if isinstance(value, str):
        value = [value]
    return [str(x).strip() for x in (value or []) if str(x).strip()]


def _normalize_knowledge(items) -> list[dict]:
    out = []
    for item in items or []:
        if isinstance(item, str):
            out.append({"title": item, "term_zh": item, "fr": "", "one_line_zh": "",
                        "terms": [], "why_zh": "", "body": [], "formulas": [],
                        "example_zh": "", "how_to_use_zh": "", "pitfalls_zh": "",
                        "source": ""})
            continue
        if not isinstance(item, dict):
            continue
        term_zh = str(item.get("term_zh") or item.get("title") or item.get("zh") or "").strip()
        terms = []
        for term in item.get("terms") or []:
            if not isinstance(term, dict):
                continue
            name = str(term.get("name_zh") or term.get("name") or "").strip()
            if not name:
                continue
            terms.append({"name_zh": name,
                          "fr": str(term.get("fr", "")).strip(),
                          "plain_zh": str(term.get("plain_zh") or term.get("plain") or "").strip()})
        out.append({
            "title": term_zh,
            "term_zh": term_zh,
            "fr": str(item.get("fr", "")).strip(),
            "one_line_zh": str(item.get("one_line_zh") or item.get("one_line") or "").strip(),
            "terms": terms,
            "why_zh": str(item.get("why_zh", "")).strip(),
            "body": _str_list(item.get("body")),
            "formulas": _str_list(item.get("formulas")),
            "example_zh": str(item.get("example_zh") or item.get("example") or "").strip(),
            "how_to_use_zh": str(item.get("how_to_use_zh", "")).strip(),
            "pitfalls_zh": str(item.get("pitfalls_zh", "")).strip(),
            "source": str(item.get("source", "")).strip(),
        })
    return out


def _normalize_steps(steps) -> list[dict]:
    out = []
    for item in steps or []:
        if isinstance(item, dict):
            blocks = []
            for block in item.get("blocks") or []:
                if not isinstance(block, dict):
                    continue
                kind = block.get("type")
                if kind == "math":
                    blocks.append({"type": "math", "tex": str(block.get("tex", "")).strip()})
                elif kind == "figure":
                    blocks.append({"type": "figure",
                                   "path": str(block.get("path", "")).strip(),
                                   "caption": str(block.get("caption", "")).strip()})
                else:
                    blocks.append({"type": "text",
                                   "fr": str(block.get("fr", "")).strip(),
                                   "zh": str(block.get("zh", "")).strip()})
            out.append({"label": str(item.get("label", "")).strip(),
                        "fr": str(item.get("fr", "")).strip(),
                        "zh": str(item.get("zh", "")).strip(),
                        "formula": str(item.get("formula", "")).strip(),
                        "blocks": blocks})
        else:
            out.append({"label": "", "fr": str(item).strip(), "zh": "", "formula": "", "blocks": []})
    return out


def _normalize_idea(steps) -> list[dict]:
    """Ordered prose blocks: para / step / check.

    Older JSON used plain numbered strings; those are upgraded to `para` so a
    cached document still renders (the readability gate will ask for a rewrite
    the next time the analysis actually runs).
    """
    if isinstance(steps, dict):
        steps = [steps]
    out = []
    for item in steps or []:
        if isinstance(item, dict):
            text = re.sub(r"^\s*\d+[.)、]\s*", "", str(item.get("text", "")).strip())
            if not text:
                continue
            kind = str(item.get("type") or "para").strip().lower()
            if kind not in ("para", "step", "check"):
                kind = "para"
            out.append({"type": kind, "text": text,
                        "formula": str(item.get("formula", "")).strip()})
        elif str(item).strip():
            text = re.sub(r"^\s*\d+[.)、]\s*", "", str(item).strip())
            out.append({"type": "para", "text": text, "formula": ""})
    return out


def _normalize_statement_items(items) -> list[dict]:
    out = []
    for item in items or []:
        if isinstance(item, dict):
            text_fr = str(item.get("text_fr") or item.get("fr") or "").strip()
            text_zh = str(item.get("text_zh") or item.get("zh") or "").strip()
            if not (text_fr or text_zh):
                continue
            out.append({"label_fr": str(item.get("label_fr", "")).strip(),
                        "text_fr": text_fr, "text_zh": text_zh})
        elif isinstance(item, str) and item.strip():
            out.append({"label_fr": "", "text_fr": item.strip(), "text_zh": ""})
    return out


def _dedupe_exercises(exercises: list) -> list:
    """Drop duplicate exercise numbers produced by the analyser.

    TD13's LLM pass emitted two different problems both labelled
    "Exercice 3": the real one (product of uniformly convergent sequences)
    and a hallucinated series exercise.  Keeping both made the renderer print
    a duplicate heading and the audit hard-fail, so no PDF was ever produced.
    Keep the richer of the two; when they are equally rich keep the first.
    """
    def weight(ex: dict) -> int:
        try:
            return len(json.dumps(ex, ensure_ascii=False))
        except Exception:  # noqa: BLE001
            return 0

    kept: dict[str, dict] = {}
    order: list[str] = []
    loose: list[dict] = []
    for ex in exercises:
        if not isinstance(ex, dict):
            continue
        no = str(ex.get("no") or "").strip().lower()
        if not no:
            loose.append(ex)
            continue
        if no not in kept:
            kept[no] = ex
            order.append(no)
        elif weight(ex) > weight(kept[no]):
            kept[no] = ex
    return [kept[no] for no in order] + loose


def normalize(data: dict, course: str, td: str) -> dict:
    data.setdefault("title", "TD")
    data.setdefault("course", course)
    data.setdefault("td", td)
    data["lecture_zh"] = str(data.get("lecture_zh", "")).strip()
    data["lecture_notes"] = _normalize_knowledge(data.get("lecture_notes"))
    data["exercises"] = data.get("exercises") or []
    # Keep exercise order identical to the handout, even if the PDF text layer
    # (or a repair pass) returns them shuffled.
    data["exercises"].sort(key=lambda ex: _ex_num(str(ex.get("no", "")) if isinstance(ex, dict) else ""))
    data["exercises"] = _dedupe_exercises(data["exercises"])
    for index, exercise in enumerate(data["exercises"], 1):
        exercise.setdefault("no", f"Exercice {index}")
        exercise.setdefault("theme_zh", exercise.get("theme", ""))
        exercise.setdefault("statement_fr", exercise.get("statement", ""))
        exercise.setdefault("statement_zh", "")
        exercise["statement_intro_fr"] = str(exercise.get("statement_intro_fr", "")).strip()
        exercise["statement_intro_zh"] = str(exercise.get("statement_intro_zh", "")).strip()
        exercise["statement_items"] = _normalize_statement_items(exercise.get("statement_items"))
        hints = []
        for item in exercise.get("reading_hints") or []:
            if isinstance(item, dict):
                term = str(item.get("term_fr") or item.get("term") or "").strip()
                note = str(item.get("note_zh") or item.get("note") or "").strip()
                if term or note:
                    hints.append({"term_fr": term, "note_zh": note})
            elif str(item).strip():
                hints.append({"term_fr": "", "note_zh": str(item).strip()})
        exercise["reading_hints"] = hints
        # Legacy field kept for old cached JSON; rendering prefers reading_hints.
        notes = exercise.get("statement_notes") or []
        if isinstance(notes, str):
            notes = [notes]
        exercise["statement_notes"] = [str(x).strip() for x in notes if str(x).strip()]
        exercise["preview_zh"] = str(exercise.get("preview_zh") or exercise.get("preview") or "").strip()
        exercise["strategy_zh"] = str(exercise.get("strategy_zh") or exercise.get("strategy") or "").strip()
        exercise["knowledge"] = _normalize_knowledge(exercise.get("knowledge"))
        exercise["idea"] = _normalize_idea(exercise.get("idea"))
        exercise["solution"] = _normalize_steps(exercise.get("solution"))

        subquestions = []
        for sq in exercise.get("subquestions") or []:
            if not isinstance(sq, dict):
                continue
            label_fr = str(sq.get("label_fr", "")).strip()
            marked = sq.get("requires_figure")
            # Deterministic fallback: a forgotten marker must not silently turn
            # a drawing question into prose.
            requires_figure = bool(DRAWING_RE.search(label_fr)) if marked is None else bool(marked)
            subquestions.append({
                "label_zh": str(sq.get("label_zh", "")).strip(),
                "label_fr": label_fr,
                "requires_figure": requires_figure,
                "figure_hint": str(sq.get("figure_hint", "")).strip(),
                "idea": _normalize_idea(sq.get("idea")),
                "solution": _normalize_steps(sq.get("solution")),
            })
        exercise["subquestions"] = subquestions
    return data


def _debug_dump(course: str, td: str, tag: str, raw: str) -> None:
    """Keep each pass's raw answer so a failed run can be inspected/replayed."""
    try:
        folder = paths.LOGS / "analyze_debug"
        folder.mkdir(parents=True, exist_ok=True)
        name = f"{course}_{td}_{tag}.txt".replace(" ", "_").replace("(", "").replace(")", "")
        (folder / name).write_text(raw, encoding="utf-8")
    except OSError:
        pass


# Per-completion output budget ceiling.  This is our own guard against one
# runaway answer -- NOT a gateway limit: a 50000-token request to the local
# Bifrost gateway returns 200 OK, and 35k-token completions have succeeded.
# Keeping the ceiling generous is cheap because max_tokens is a cap, not a
# spend; the model stops on its own.
MAX_COMPLETION = int(os.environ.get("TD_RADAR_MAX_COMPLETION", "64000"))


def _call_json(messages: list[dict], model: str | None, max_tokens: int,
               timeout: int, effort: str | None = None) -> tuple[dict, str, dict]:
    """One LLM call that must yield JSON.

    Reasoning tokens count against ``max_tokens``; with a tight budget the
    answer is cut mid-JSON (TD11 burned 11k reasoning tokens out of 12k and
    returned a truncated object).  So an unparsable answer is retried once
    with a larger budget, and only then with a repair turn.
    """
    raw, usage = chat(messages, model=model, max_tokens=max_tokens,
                      timeout=timeout, reasoning_effort=effort)
    try:
        return parse_json(raw), raw, usage
    except Exception:
        pass
    bigger = min(MAX_COMPLETION, max(int(max_tokens * 1.8), 32000))
    raw2, usage2 = chat(messages, model=model, max_tokens=bigger,
                        timeout=timeout, reasoning_effort=effort)
    try:
        return parse_json(raw2), raw2, usage2
    except Exception:
        pass
    repair = messages + [
        {"role": "assistant", "content": raw2[:12000]},
        {"role": "user", "content": "Ta réponse n'est pas un JSON valide. "
                                    "Réponds uniquement avec le JSON demandé, sans commentaire."},
    ]
    raw3, usage3 = chat(repair, model=model, max_tokens=bigger,
                        timeout=timeout, reasoning_effort=effort)
    try:
        return parse_json(raw3), raw3, usage3
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(
            f"LLM pass returned unparsable JSON ({exc}); "
            f"usage={usage3}; head={raw3[:300]!r}"
        ) from exc


def _progress(message: str) -> None:
    """Flush progress to stdout so a background run shows where it is stuck."""
    print(f"[analyze] {message}", flush=True)


def _merge_usage(a: dict, b: dict) -> dict:
    keys = ("prompt_tokens", "completion_tokens", "total_tokens")
    out = {k: (a.get(k) or 0) + (b.get(k) or 0) for k in keys}
    out["latency_s"] = round((a.get("latency_s") or 0) + (b.get("latency_s") or 0), 1)
    out["model"] = b.get("model") or a.get("model")
    out["passes"] = 2
    return out


EXERCISE_HEAD_RE = re.compile(r"(?im)(exercice\s*\d+|^\s*\d+\.\d+\.\s+\S)")


def _ex_num(label: str) -> int:
    m = re.search(r"(\d+)", label or "")
    return int(m.group(1)) if m else 10**6


def _split_exercises(source: str) -> list[tuple[str, str]]:
    """Cut the handout at "Exercice N" so each one gets its own LLM call.

    Two-column PDFs can extract in a scrambled order (TD11 came out
    3,1,4,2,5), and the chunk order was preserved into the JSON.  Sort the
    chunks by exercise number so the rendered handout always reads 1..N.
    """
    hits = list(EXERCISE_HEAD_RE.finditer(source))
    if len(hits) < 2:
        return []
    out: list[tuple[str, str]] = []
    for i, hit in enumerate(hits):
        end = hits[i + 1].start() if i + 1 < len(hits) else len(source)
        body = source[hit.start():end].strip()
        label = hit.group(1).strip()
        num = re.match(r"\d+\.\d+", label)
        if num:
            label = f"Exercice {num.group(0)}"
        if len(body) > 60:
            out.append((label, body))
    out.sort(key=lambda item: _ex_num(item[0]))
    return out



ITEM_RE = re.compile(r"(?m)^\s*(\d+)[\.\)]\s+")


def _split_items(chunk: str) -> list[str]:
    """Cut one exercise at its numbered sub-questions.

    A single exercise with six surfaces (Physique 1 TD5) can need more output
    than one completion budget carries (statement, translation, hint and
    solution for every question).  The gateway has no such ceiling -- the
    budget is ours (see MAX_COMPLETION) -- so when a whole-exercise call still
    truncates the JSON mid-object, the pieces are requested separately and
    merged.
    """
    hits = list(ITEM_RE.finditer(chunk))
    if len(hits) < 2:
        return []
    head = chunk[:hits[0].start()].strip()
    parts: list[str] = []
    for i, hit in enumerate(hits):
        end = hits[i + 1].start() if i + 1 < len(hits) else len(chunk)
        body = chunk[hit.start():end].strip()
        if not body:
            continue
        parts.append((head + "\n" if i == 0 and head else "") + body)
    return parts


def _merge_exercises(items: list[dict]) -> dict:
    """Merge per-sub-question results back into one exercise object."""
    base = json.loads(json.dumps(items[0]))
    for extra in items[1:]:
        for key in ("statement_items", "reading_hints", "knowledge", "idea",
                    "solution", "subquestions"):
            if extra.get(key):
                base.setdefault(key, [])
                base[key] = list(base[key]) + list(extra[key])
    return base


def _repair(data: dict, issues: list[dict], model: str | None,
            max_tokens: int) -> tuple[dict | None, str, dict]:
    """One repair pass: hand the readability findings back to the model."""
    payload = json.dumps(data, ensure_ascii=False)
    prompt = (readability.repair_prompt(issues) + "\n\n当前 JSON：\n" + payload)
    messages = [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": prompt},
    ]
    try:
        fixed, raw, usage = _call_json(messages, model, max_tokens, 1200, effort="none")
    except Exception as exc:  # noqa: BLE001
        _debug_dump(data.get("course", ""), data.get("td", ""), "repair_failed", str(exc))
        return None, "", {}
    return fixed, raw, usage

def analyze(course: str, td: str, source: str, model: str | None = None,
            max_tokens: int | None = None, courseware: str = "",
            mode: str = "sujet") -> tuple[dict, str, dict]:
    """Three-ish passes: the lesson's concepts, then one call per exercise.

    A single call asking for concepts plus every solution reliably ran out of
    completion tokens on hidden reasoning (24000/24000 spent thinking, empty
    content). Splitting by exercise keeps each pass short enough that the
    visible answer fits, and lets a failed exercise be retried alone.
    """
    source = clean_source(source)
    cw = courseware or "（无）"
    # One exercise with six surfaces needs >30k output tokens; the old 12000
    # base (and its 21600 retry) is what used to truncate TD5/Exercice 5.1.
    budget = min(MAX_COMPLETION, max_tokens or 32000)

    lecture_prompt = (LECTURE_TEMPLATE.replace("{course}", course)
                                       .replace("{td}", td)
                                       .replace("{courseware}", cw)
                                       .replace("{source}", source))
    lecture_messages = [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": lecture_prompt},
    ]
    _progress(f"pass1 lecture: {course} {td} source={len(source)} chars")
    # This gateway's reasoning model spends the whole max_tokens budget on
    # reasoning_content before writing anything: "medium" cost 145 s and 11k
    # reasoning tokens per exercise, and with a 12k budget the JSON came back
    # truncated.  These passes only restate/derive known material, so thinking
    # is disabled entirely.
    lecture, raw1, usage1 = _call_json(lecture_messages, model, min(budget, 24000), 900,
                                       effort="none")
    _progress(f"pass1 done: {len(raw1)} chars, {usage1.get('latency_s')}s")
    _debug_dump(course, td, "pass1", raw1)

    notes = lecture.get("lecture_notes") or []
    notes_brief = "；".join(
        f"{n.get('term_zh', '')}（{n.get('fr', '')}）" for n in notes if n.get("term_zh")
    ) or "（无）"

    def ask_exercises(chunk: str, label: str, compact: bool = False) -> tuple[list[dict], str, dict]:
        prompt = (EXERCISE_TEMPLATE.replace("{course}", course)
                                   .replace("{td}", td)
                                   .replace("{notes}", notes_brief)
                                   .replace("{source}", chunk))
        if label:
            prompt += f"\n\n本次只处理 {label}：exercises 数组只放这一题。"
        if compact:
            prompt += ("\n\n上一次输出因长度上限被截断。保持 JSON 结构完整，但压缩篇幅："
                       "knowledge 最多 3 条、每问 solution 最多 3 个块、idea 最多 3 段，"
                       "不要复述原文题干，确保整个 JSON 一次性写完。")
        messages = [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": prompt},
        ]
        part, raw, usage = _call_json(messages, model, budget,
                                      1800, effort="none")
        return list(part.get("exercises") or []), raw, usage

    chunks = _split_exercises(source)
    collected: list[dict] = []
    raw_parts: list[str] = []
    usages: list[dict] = [usage1]
    workers = int(os.environ.get("TD_RADAR_ANALYZE_WORKERS", "4") or 4)
    if chunks:

        def first_pass(item: tuple[str, str]):
            label, chunk = item
            _progress(f"pass2 {label}: {len(chunk)} chars")
            try:
                items, raw, usage = ask_exercises(chunk, label)
                return label, chunk, items, raw, usage, None
            except RuntimeError as exc:  # noqa: BLE001
                return label, chunk, [], "", {}, exc

        if workers > 1 and len(chunks) > 1:
            with ThreadPoolExecutor(max_workers=min(workers, len(chunks))) as pool:
                results = list(pool.map(first_pass, chunks))
        else:
            results = [first_pass(item) for item in chunks]

        for label, chunk, items, raw, usage, err in results:
            if err is not None:
                _progress(f"pass2 {label}: {err}")
                try:
                    items, raw, usage = ask_exercises(chunk, label, compact=True)
                    _progress(f"pass2 {label}: compact retry ok")
                except RuntimeError:
                    parts = _split_items(chunk)
                    if len(parts) < 2:
                        raise err
                    _progress(f"pass2 {label}: retry in {len(parts)} parts")
                    got: list[dict] = []
                    for idx, part in enumerate(parts, 1):
                        _progress(f"pass2 {label} part {idx}/{len(parts)}: {len(part)} chars")
                        sub, raw_i, usage_i = ask_exercises(part, label, compact=True)
                        got.extend(sub)
                        raw_parts.append(raw_i)
                        usages.append(usage_i)
                    raw = json.dumps({"exercises": got}, ensure_ascii=False)
                    usage = {}
                    items = [_merge_exercises(got)] if got else []
            _progress(f"pass2 {label} done: {len(items)} exercise(s), {usage.get('latency_s')}s")
            collected.extend(items)
            raw_parts.append(raw)
            usages.append(usage)
            _debug_dump(course, td, f"pass2_{label.replace(' ', '')}", raw)
    else:
        items, raw, usage = ask_exercises(source, "")
        collected.extend(items)
        raw_parts.append(raw)
        usages.append(usage)
        _debug_dump(course, td, "pass2", raw)

    merged: dict = {}
    merged.update(lecture)
    merged["exercises"] = collected
    data = normalize(merged, course, td)

    issues = readability.lint(data)
    repaired = False
    # Only hard issues justify a full-document repair call.  Soft notes
    # (e.g. a knowledge card without a micro-example) used to trigger another
    # 2–4 minute pass over the whole TD for no real gain.
    if readability.hard_issues(issues):
        fixed, raw3, usage3 = _repair(data, issues, model, budget)
        if fixed is not None:
            data = normalize(fixed, course, td)
            repaired = True
            raw_parts.append(raw3)
            usages.append(usage3)
            _debug_dump(course, td, "repair", raw3)
            issues = readability.lint(data)
    hard = readability.hard_issues(issues)
    data["readability"] = {
        "ok": not hard,
        "repaired": repaired,
        "issues": readability.summary(issues)[:12],
        "hard": readability.summary(hard)[:8],
    }
    if hard:
        raise RuntimeError("readability gate failed: " + "; ".join(readability.summary(hard)[:5]))

    total = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0,
             "latency_s": 0.0, "passes": len(usages)}
    for u in usages:
        for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
            total[key] += u.get(key) or 0
        total["latency_s"] = round(total["latency_s"] + (u.get("latency_s") or 0), 1)
        total["model"] = u.get("model") or total.get("model")
    raw = raw1 + "\n\n=== PASS 2 ===\n\n" + "\n\n--- next exercise ---\n\n".join(raw_parts)
    return data, raw, total


def _short_title(data: dict) -> str:
    title = data.get("title") or "TD"
    title = title.split(":", 1)[0].strip()
    return title[:60] or "TD"


def to_markdown(data: dict, mode: str = "detail") -> str:
    """Debug/plain-text export (the PDF is produced by td_render)."""
    lines = [f"# {data.get('course', '')} · {data.get('td', '')} · {_short_title(data)}", ""]
    if data.get("lecture_zh"):
        lines += ["## 本节内容", "", data["lecture_zh"], ""]
    for note in data.get("lecture_notes") or []:
        lines.append(f"### {note.get('term_zh')}（{note.get('fr')}）")
        if note.get("why_zh"):
            lines.append(note["why_zh"])
        lines.extend(note.get("body") or [])
        for formula in note.get("formulas") or []:
            lines.append("$" + formula + "$")
        if note.get("how_to_use_zh"):
            lines.append(note["how_to_use_zh"])
        lines.append("")
    for exercise in data["exercises"]:
        lines.append(f"## {exercise['no']} · {exercise.get('theme_zh', '')}")
        lines.append("")
        if exercise.get("statement_intro_fr"):
            lines.append(exercise["statement_intro_fr"])
            lines.append(exercise.get("statement_intro_zh", ""))
            lines.append("")
        for item in exercise.get("statement_items") or []:
            lines.append(f"{item.get('label_fr', '')} {item.get('text_fr', '')}")
            lines.append(item.get("text_zh", ""))
            lines.append("")
        if not exercise.get("statement_items") and exercise.get("statement_fr"):
            lines.append(exercise["statement_fr"])
            lines.append(exercise.get("statement_zh", ""))
            lines.append("")
        for hint in exercise.get("reading_hints") or []:
            lines.append(f"- {hint.get('term_fr', '')}：{hint.get('note_zh', '')}")
        lines.append("")
        for step in exercise.get("idea") or []:
            lines.append(f"- {step['text']}")
        lines.append("")
    return "\n".join(lines).strip() + "\n"
