# -*- coding: utf-8 -*-
r"""Readability gate for the TD teaching document.

The failure mode this guards against is not "wrong maths" but "unreadable":
knowledge notes that are a wall of undefined jargon, and solution hints that
are three telegraphic numbered lines.  Both are detectable from the data,
so they are checked here instead of hoping the prompt is obeyed.

Two severities:
  hard -> blocks rendering/pushing (the document is unusable as designed)
  soft -> recorded as a warning, one repair pass is still attempted
"""
from __future__ import annotations

import re

NOTE_BUDGET = 1000          # one A4 page, including the worked micro-example
PARA_MAX = 320              # a paragraph longer than this reads as a wall
PREVIEW_MIN = 60
IDEA_RATIO_MIN = 0.25       # idea length / solution length (soft: 25% floor)

_REASON = re.compile(r"(因为|由于|依据|根据|所以|因此|从而|于是|由此|理由|前提|条件|才能|否则|不然|如果)")
_LEADING_NO = re.compile(r"^\s*(?:\d+[.)、]|[（(]\d+[)）])\s*")


def _chars(value) -> int:
    return len(re.sub(r"\s+", "", str(value or "")))


def _note_text(note: dict) -> str:
    parts = [note.get("one_line_zh", ""), note.get("why_zh", "")]
    parts += list(note.get("body") or [])
    parts.append(note.get("example_zh", ""))
    parts.append(note.get("how_to_use_zh", ""))
    parts.append(note.get("pitfalls_zh", ""))
    return "".join(parts)


def _issue(code: str, msg: str, hard: bool) -> dict:
    return {"code": code, "msg": msg, "hard": hard}


def lint_notes(notes: list[dict]) -> list[dict]:
    issues: list[dict] = []
    term_names: list[str] = []
    for note in notes or []:
        for term in note.get("terms") or []:
            name = str(term.get("name_zh") or "").strip()
            if name:
                term_names.append(name)

    for note in notes or []:
        title = note.get("term_zh") or note.get("title") or "?"
        if not str(note.get("one_line_zh") or "").strip():
            issues.append(_issue("note_no_one_line", f"知识点「{title}」缺少一句话白话解释", True))
        else:
            head = str(note["one_line_zh"])
            if _chars(head) > 90:
                issues.append(_issue("note_one_line_long", f"知识点「{title}」的一句话解释超过 90 字", False))
            # A term may not appear in the plain-language lead-in: that is
            # exactly the "starts with 虚短虚断" failure the user reported.
            for name in term_names:
                if name and name in head:
                    issues.append(_issue(
                        "term_before_definition",
                        f"知识点「{title}」的一句话解释里直接用了未解释的术语「{name}」", False))
        if not str(note.get("example_zh") or "").strip():
            # Not fatal: knowledge cards follow the physics-TD format
            # (term + definition + conditions + formulas), where the worked
            # micro-example lives in the exercise solution instead.
            issues.append(_issue("note_no_example", f"知识点「{title}」没有最小例子", False))
        total = _chars(_note_text(note))
        if total > NOTE_BUDGET:
            issues.append(_issue(
                "note_over_budget", f"知识点「{title}」正文 {total} 字，超过一页预算 {NOTE_BUDGET}", True))
        for paragraph in note.get("body") or []:
            if _chars(paragraph) > PARA_MAX:
                issues.append(_issue(
                    "paragraph_too_long", f"知识点「{title}」有一段 {_chars(paragraph)} 字，超过 {PARA_MAX}", True))
    return issues


def _solution_size(steps) -> int:
    total = 0
    for step in steps or []:
        for block in step.get("blocks") or []:
            total += _chars(block.get("fr")) + _chars(block.get("zh")) + _chars(block.get("tex"))
        if not step.get("blocks"):
            total += _chars(step.get("fr")) + _chars(step.get("zh")) + _chars(step.get("formula"))
    return total


def _idea_size(blocks) -> int:
    total = 0
    for block in blocks or []:
        total += _chars(block.get("text") if isinstance(block, dict) else block)
    return total


def lint_exercises(exercises: list[dict]) -> list[dict]:
    issues: list[dict] = []
    for exercise in exercises or []:
        no = exercise.get("no") or "?"
        preview = str(exercise.get("preview_zh") or "").strip()
        if _chars(preview) < PREVIEW_MIN:
            issues.append(_issue(
                "preview_missing", f"{no} 缺少全题思路预告（至少 {PREVIEW_MIN} 字）", True))
        subs = exercise.get("subquestions") or []
        if len(subs) >= 2 and not str(exercise.get("strategy_zh") or "").strip():
            issues.append(_issue("strategy_missing", f"{no} 有多个小问但没有整体路线说明", True))

        pairs = [(sq.get("label_zh") or sq.get("label_fr") or f"第{i}问", sq) for i, sq in enumerate(subs, 1)]
        if not subs:
            pairs = [(no, exercise)]
        for label, holder in pairs:
            idea = holder.get("idea") or []
            solution = holder.get("solution") or []
            if not idea:
                if solution:
                    issues.append(_issue("idea_missing", f"{no} {label} 有解答但没有思路", True))
                continue
            for block in idea:
                if isinstance(block, dict) and block.get("type") == "step":
                    text = str(block.get("text") or "")
                    if not _REASON.search(text):
                        issues.append(_issue(
                            "step_without_reason", f"{no} {label} 的某一步只给了动作，没给依据", False))
            sol = _solution_size(solution)
            if sol >= 120:
                ratio = _idea_size(idea) / sol
                if ratio < IDEA_RATIO_MIN:
                    issues.append(_issue(
                        "idea_too_short",
                        f"{no} {label} 思路 {_idea_size(idea)} 字，只有解答的 {ratio:.0%}（要求 ≥{IDEA_RATIO_MIN:.0%}）",
                        False))
    return issues


def lint(data: dict) -> list[dict]:
    issues = lint_notes(data.get("lecture_notes") or [])
    issues += lint_exercises(data.get("exercises") or [])
    return issues


def hard_issues(issues) -> list[dict]:
    return [i for i in issues or [] if i.get("hard")]


def summary(issues) -> list[str]:
    return [str(i.get("msg")) for i in issues or []]


def repair_prompt(issues) -> str:
    lines = ["下面这份 JSON 的可读性检查没通过，请只修改有问题的字段，其余内容原样保留。", "", "问题清单："]
    for index, issue in enumerate(issues or [], 1):
        lines.append(f"{index}. {issue.get('msg')}")
    lines += [
        "",
        "修改要求：",
        "- 知识点：一句话解释里不许出现未解释的术语；每条给出定义、成立条件和 1–2 条公式即可；单段不超过 300 字。",
        "- 思路：用 para（2–5 句散文，讲清前提和依据）、step（确有先后时）、check（自检）混排，篇幅不少于解答正文的 40%。",
        "- 全题思路预告：讲整体路线与知识点用法，不得出现最终数值结论。",
        "- 保持 JSON 结构不变，不要输出 JSON 以外的任何字符。",
    ]
    return "\n".join(lines)
