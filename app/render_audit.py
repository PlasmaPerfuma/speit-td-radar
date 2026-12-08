# -*- coding: utf-8 -*-
"""Structural audit of a generated TD handout.

Every failure so far was a *text* failure the PDF still looked fine with: an
exercise swallowed another one, a question was printed twice, a display-math
block leaked onto the page.  The renderer cannot see any of that, so this module
reads the artefacts it just produced (JSON + .tex) and separates real defects
(errors) from cosmetic leftovers (warnings).

CLI:
    python app/render_audit.py --all data/out
    python app/render_audit.py data/out/xxx_td12
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

MIN_DUP_LEN = 45          # ignore short lines when looking for repetition
LONG_LABEL = 40           # a 法语解答 heading must be a number, not a sentence

CMD = re.compile(r"^\s*\\")
MATH = re.compile(r"\$\$.*?\$\$|\$[^$]*\$")
# XeTeX halts on a second superscript; the only way this reaches the .tex is an
# apostrophe left over right after a prime group (P^{\prime}'), so catch it here.
DOUBLE_SUP = re.compile(r"\^\{[^{}]*\\prime[^{}]*\}\s*'")
LEAKS = [
    (re.compile(r"(?<!\\)\\\[|(?<!\\)\\\]"), r"display math \[ ... \] leaked as text"),
    (re.compile(r"\\(forall|mathbb|frac|int|left|right|mathrm|partial)\b"),
     "LaTeX command printed as text"),
    (re.compile(r"\bPout\b"), "transcription artefact 'Pout'"),
    (re.compile(r"(?<![A-Za-z])Á "), r"transcription artefact 'Á '"),
]
BODY_START = re.compile(r"\\begin\{document\}")


def _norm(text: str) -> str:
    s = str(text or "").replace(r"\,", "").replace(r"\;", "").replace(r"\ ", " ")
    return re.sub(r"\s+", " ", s).strip().lower()


def _strip_math(line: str) -> str:
    return MATH.sub(" ", line)


def _document_lines(tex: str) -> list[str]:
    """Lines the reader actually sees (preamble and pure command lines dropped)."""
    lines = tex.splitlines()
    start = 0
    for idx, line in enumerate(lines):
        if BODY_START.search(line):
            start = idx + 1
            break
    body = []
    for line in lines[start:]:
        raw = line.strip()
        if not raw or CMD.match(raw):
            continue
        body.append(raw)
    return body


def audit_tex(tex: str) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    body = _document_lines(tex)

    # Keep the formulas inside the key: two sub-questions that differ only in
    # their math must not collapse into "printed twice".
    seen: dict[str, int] = {}
    for raw in body:
        key = _norm(raw)
        if len(key) < MIN_DUP_LEN:
            continue
        seen[key] = seen.get(key, 0) + 1
    for key, count in seen.items():
        if count > 1:
            errors.append(f"sentence printed {count}x: {key[:90]}")

    # An apostrophe straight after a superscript group is a second superscript
    # and halts XeTeX ("Double superscript"), which leaves no PDF at all.
    for bad in DOUBLE_SUP.finditer(tex):
        errors.append("double superscript in math: " + bad.group(0)[:60])
        break
    for raw in body:
        plain = _strip_math(raw)
        for pattern, label in LEAKS:
            if pattern.search(plain):
                errors.append(f"{label}: {raw[:110]}")
                break

    for block in re.split(r"\\tdsection\{", tex)[1:]:
        title = block.split("}", 1)[0]
        if "题目" not in block:
            continue
        body_text = block.split("题目", 1)[1].split("读题提示", 1)[0]
        body_text = re.sub(r"\\[a-zA-Z]+\{[^}]*\}", " ", body_text)
        body_text = re.sub(r"\\[a-zA-Z]+", " ", body_text)
        if len(_norm(body_text)) < 15:
            errors.append(f"empty statement block: {title[:60]}")
    return errors, warnings


def audit_json(data: dict) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    # Two exercises rendered under the same heading is invisible in a paginated
    # PDF and silently renumbers everything after it (seen on Algèbre TD13,
    # where the analyser put the book exercise second and labelled it again).
    headings = [str(e.get("no", "")).strip() for e in data.get("exercises", [])]
    dupes = sorted({h for h in headings if h and headings.count(h) > 1})
    if dupes:
        errors.append("duplicate exercise heading(s): " + ", ".join(dupes))
    for exercise in data.get("exercises", []):
        no = str(exercise.get("no", "?"))
        items = exercise.get("statement_items") or []
        texts = [
            ("statement_intro_fr", exercise.get("statement_intro_fr")),
            ("statement_fr", exercise.get("statement_fr")),
        ]
        texts += [(f"item {i}", it.get("text_fr")) for i, it in enumerate(items, 1)]

        seen: dict[str, str] = {}
        for name, value in texts:
            key = _norm(value)
            if len(key) < 20:
                continue
            if key in seen:
                errors.append(f"{no}: {name} repeats {seen[key]}")
            else:
                seen[key] = name
        if not items and not _norm(exercise.get("statement_intro_fr")) \
                and not _norm(exercise.get("statement_fr")):
            errors.append(f"{no}: no statement text at all")

        answered = exercise.get("subquestions") or []
        if items and answered and len(answered) != len(items):
            errors.append(
                f"{no}: {len(items)} statement item(s) but {len(answered)} solution block(s)")
        for sq in answered:
            label = str(sq.get("label_fr") or sq.get("label") or "")
            if len(label) > LONG_LABEL:
                warnings.append(
                    f"{no}: solution heading repeats the question ({len(label)} chars)")
    return errors, warnings


WORD = re.compile(r"[A-Za-zÀ-ÿ]{4,}")


def _words(text: str) -> set[str]:
    """Content words (>=4 letters) of a French sentence, math removed."""
    return {w.lower() for w in WORD.findall(MATH.sub(" ", str(text or "")))}


def audit_source(data: dict, source_text: str) -> list[str]:
    """Every printed statement must come from the extracted/transcribed source.

    70% of a sentence's content words must occur in the source; anything below
    that is the analyser inventing a plausible-looking question.
    """
    errors: list[str] = []
    source_words = _words(source_text)
    if not source_words:
        return errors
    for exercise in data.get("exercises", []):
        no = str(exercise.get("no", "?"))
        candidates = [exercise.get("statement_intro_fr"), exercise.get("statement_fr")]
        candidates += [it.get("text_fr") for it in exercise.get("statement_items") or []]
        for text in candidates:
            words = _words(text)
            if len(words) < 4:
                continue
            hit = len(words & source_words) / len(words)
            if hit < 0.7:
                errors.append(
                    f"{no}: statement not found in source ({hit:.0%} word match): "
                    + str(text)[:80])
    return errors


def audit_output(out_dir: Path) -> dict:
    out_dir = Path(out_dir)
    data_path = next(iter(sorted(out_dir.glob("*_解答.json"))), None)
    if data_path is None:
        return {"dir": str(out_dir), "errors": [], "warnings": [], "ok": True,
                "skipped": "no *_解答.json"}
    errors: list[str] = []
    warnings: list[str] = []
    data = json.loads(data_path.read_text(encoding="utf-8"))
    e1, w1 = audit_json(data)
    errors += e1
    warnings += w1
    tex_path = data_path.with_suffix(".tex")
    if tex_path.is_file():
        e2, w2 = audit_tex(tex_path.read_text(encoding="utf-8"))
        errors += e2
        warnings += w2
    else:
        errors.append("missing .tex")
    for source_name in ("source_vision.txt", "_source.txt"):
        source_path = out_dir / source_name
        if source_path.is_file():
            errors += audit_source(data, source_path.read_text(encoding="utf-8"))
            break
    return {"dir": str(out_dir), "file": data_path.name,
            "errors": errors, "warnings": warnings, "ok": not errors}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("dirs", nargs="*")
    parser.add_argument("--all", dest="root", help="audit every sub-directory of this root")
    parser.add_argument("--verbose", action="store_true", help="also print warnings")
    args = parser.parse_args(argv)

    targets: list[Path] = [Path(d) for d in args.dirs]
    if args.root:
        root = Path(args.root)
        targets += [p for p in sorted(root.iterdir()) if p.is_dir()]
    if not targets:
        parser.error("give at least one output dir, or --all <root>")

    bad = 0
    for target in targets:
        report = audit_output(target)
        status = "SKIP" if report.get("skipped") else ("OK  " if report["ok"] else "FAIL")
        print(f"[{status}] {target}  ({len(report['warnings'])} warning(s))")
        for issue in report["errors"]:
            print(f"       ERROR   {issue}")
        if args.verbose:
            for issue in report["warnings"]:
                print(f"       warning {issue}")
        bad += 0 if report["ok"] else 1
    print(f"\n{len(targets)} dir(s), {bad} with errors")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
