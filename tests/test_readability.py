# -*- coding: utf-8 -*-
"""Readability gate: catches walls of jargon and telegraphic hints."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

import readability  # noqa: E402


def note(**kwargs) -> dict:
    base = {
        "term_zh": "理想运放",
        "fr": "AOP idéal",
        "one_line_zh": "一种把两个输入端电压差放大很多倍的器件。",
        "terms": [{"name_zh": "虚短", "fr": "", "plain_zh": "两个输入端电压被迫相等。"}],
        "why_zh": "没有它就没法把电路化简成电阻分压。",
        "body": ["运放工作在线性区时，输出通过反馈回到反相端，于是两端电压被拉平。"],
        "formulas": ["v_+ = v_-"],
        "example_zh": "取 R=1kΩ、R'=9kΩ，则增益为 10。",
        "how_to_use_zh": "看到运放加反馈就先想虚短。",
        "pitfalls_zh": "",
        "source": "CM5 p.3",
    }
    base.update(kwargs)
    return base


def solution(size: int) -> list[dict]:
    return [{"blocks": [{"type": "text", "fr": "x" * size, "zh": ""}]}]


class LintNotesTest(unittest.TestCase):
    def test_clean_note_passes(self):
        self.assertEqual(readability.lint_notes([note()]), [])

    def test_missing_one_line_is_hard(self):
        issues = readability.lint_notes([note(one_line_zh="")])
        self.assertTrue(any(i["code"] == "note_no_one_line" and i["hard"] for i in issues))

    def test_missing_example_is_soft(self):
        # Physics-style knowledge cards carry term + conditions + formulas;
        # the worked micro-example lives in the exercise solution.
        issues = readability.lint_notes([note(example_zh="")])
        hit = [i for i in issues if i["code"] == "note_no_example"]
        self.assertTrue(hit)
        self.assertFalse(hit[0]["hard"])

    def test_over_budget_is_hard(self):
        issues = readability.lint_notes([note(body=["很长" * 500])])
        codes = {i["code"] for i in issues}
        self.assertIn("note_over_budget", codes)
        self.assertIn("paragraph_too_long", codes)

    def test_term_in_one_line_is_soft(self):
        issues = readability.lint_notes([note(one_line_zh="虚短让两端电压相等。")])
        hit = [i for i in issues if i["code"] == "term_before_definition"]
        self.assertTrue(hit)
        self.assertFalse(hit[0]["hard"])


class LintExerciseTest(unittest.TestCase):
    def _exercise(self, idea_chars: int, solution_chars: int, preview: bool = True) -> dict:
        return {
            "no": "Exercice 1",
            "preview_zh": "先判断滤波类型，再写传递函数。" * (10 if preview else 0),
            "strategy_zh": "整体先定性再定量。",
            "subquestions": [
                {"label_zh": "第 1 问",
                 "idea": [{"type": "para", "text": "字" * idea_chars}],
                 "solution": solution(solution_chars)},
                {"label_zh": "第 2 问",
                 "idea": [{"type": "para", "text": "因为电容串联，所以低频被挡住。"}],
                 "solution": solution(60)},
            ],
        }

    def test_idea_too_short_is_soft(self):
        issues = readability.lint_exercises([self._exercise(idea_chars=20, solution_chars=400)])
        hit = [i for i in issues if i["code"] == "idea_too_short"]
        self.assertTrue(hit)
        self.assertFalse(hit[0]["hard"])

    def test_idea_proportional_passes(self):
        issues = readability.lint_exercises([self._exercise(idea_chars=260, solution_chars=400)])
        self.assertEqual([i for i in issues if i["hard"]], [])

    def test_missing_preview_is_hard(self):
        issues = readability.lint_exercises([self._exercise(200, 200, preview=False)])
        self.assertTrue(any(i["code"] == "preview_missing" and i["hard"] for i in issues))

    def test_step_without_reason_is_soft(self):
        ex = self._exercise(200, 200)
        ex["subquestions"][0]["idea"] = [{"type": "step", "text": "先求等效电阻。"}]
        issues = readability.lint_exercises([ex])
        hit = [i for i in issues if i["code"] == "step_without_reason"]
        self.assertTrue(hit)
        self.assertFalse(hit[0]["hard"])

    def test_hard_issues_filter(self):
        issues = [{"code": "a", "hard": True}, {"code": "b", "hard": False}]
        self.assertEqual([i["code"] for i in readability.hard_issues(issues)], ["a"])


if __name__ == "__main__":
    unittest.main()
