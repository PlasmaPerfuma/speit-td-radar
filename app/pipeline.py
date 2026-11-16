# -*- coding: utf-8 -*-
"""Reusable PDF -> quality gate -> LLM -> rendered PDF pipeline."""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

import paths
import notify
import figures
import statement_guard
from analyze import analyze
from extract import extract
from quality import gate
from td_render import render_json


# Quality metrics are kept for diagnostics, but no longer block generation.
# Set to True to restore the old hard gate behaviour.
QUALITY_GATE_ENFORCE = False
# Deterministic statement guard: catches formula changes such as an invented
# sqrt in a misread two-column PDF.  It is local and fully automatic.
STATEMENT_GUARD_ENFORCE = True
# Do not insert screenshots of the text statement.  Genuine diagrams,
# circuits and other explanatory source figures are still useful and must
# remain in the revision PDF.
ATTACH_SOURCE_FIGURES = True


def _slug(text: str) -> str:
    s = re.sub(r"[^0-9A-Za-zÀ-ÿ]+", "_", text.strip())
    return s.strip("_").lower() or "td"


def _doc_stem(course: str, td: str) -> str:
    stem = f"{course}_{td}_解答"
    stem = re.sub(r'[\\/:*?"<>|]+', "_", stem)
    return re.sub(r"\s+", "_", stem).strip("_")


def manual_path(course: str, td: str) -> Path:
    """Optional human/OCR transcription used when the PDF text layer is broken."""
    return paths.DATA_DIR / "manual" / f"{_slug(course)}_{td.lower()}.txt"


def _finish(text: str, course: str, td: str, *, out: Path,
            model: str | None, max_tokens: int | None,
            source_pdf: Path | None, source_kind: str) -> dict:
    q = gate(text)
    q["enforced"] = QUALITY_GATE_ENFORCE
    if QUALITY_GATE_ENFORCE and not q["good"]:
        raise RuntimeError(f"quality gate failed: {q['reasons']}")

    data, raw, usage = analyze(course, td, text, model=model, max_tokens=max_tokens)

    validation = {"ok": True, "issues": [], "retried": False}
    if source_pdf is not None and source_kind == "pdf" and STATEMENT_GUARD_ENFORCE:
        issues = statement_guard.validate_statements(data, source_pdf)
        if issues:
            # Automatic local retry: column-aware source text, no manual pass.
            structured = statement_guard.structured_source(source_pdf)
            data2, raw2, usage2 = analyze(
                course, td, structured, model=model, max_tokens=max_tokens)
            issues2 = statement_guard.validate_statements(data2, source_pdf)
            validation = {
                "ok": not issues2,
                "issues": issues2,
                "first_attempt_issues": issues,
                "retried": True,
            }
            (out / "validation.json").write_text(
                json.dumps(validation, ensure_ascii=False, indent=2),
                encoding="utf-8")
            if issues2:
                raise RuntimeError(
                    "statement guard failed after automatic retry: "
                    + "; ".join(issues2))
            data, raw, usage = data2, raw2, usage2
        (out / "validation.json").write_text(
            json.dumps(validation, ensure_ascii=False, indent=2),
            encoding="utf-8")

    if source_pdf is not None and ATTACH_SOURCE_FIGURES:
        try:
            figures.attach(source_pdf, out, data)
        except Exception:
            # Figure extraction must not block text/PDF generation.
            pass

    doc_stem = _doc_stem(course, td)
    (out / "llm_raw.json").write_text(raw, encoding="utf-8")
    (out / f"{doc_stem}.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "td_detail.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    result = render_json(out / f"{doc_stem}.json", out / f"{doc_stem}.pdf")

    notify_result = None
    try:
        suffix = "（文本回退）" if source_kind == "manual" else ""
        notify_result = notify.send(
            f"{course} {td} 已生成{suffix}",
            f"{len(data.get('exercises', []))} 题，{result.get('pages')} 页，"
            f"缺字 {result.get('missing_chars')}",
            file=result.get("pdf"),
        )
    except Exception as exc:  # noqa: BLE001
        notify_result = {"error": str(exc)}

    meta = {
        "source_pdf": str(source_pdf) if source_pdf is not None else None,
        "source_kind": source_kind,
        "course": course,
        "td": td,
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "quality_gate": q,
        "statement_guard": validation,
        "usage": usage,
        "render": result,
        "notify": notify_result,
        "exercises": [e.get("no") for e in data.get("exercises", [])],
    }
    (out / "meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return meta


def process_text(text: str, course: str, td: str,
                 out_dir: str | Path | None = None,
                 model: str | None = None,
                 max_tokens: int | None = None,
                 source_pdf: str | Path | None = None,
                 source_kind: str = "text") -> dict:
    out = Path(out_dir) if out_dir else paths.OUT / f"{_slug(course)}_{td.lower()}"
    out.mkdir(parents=True, exist_ok=True)
    return _finish(text, course, td, out=out, model=model,
                   max_tokens=max_tokens,
                   source_pdf=Path(source_pdf) if source_pdf else None,
                   source_kind=source_kind)


def process_pdf(pdf_path: str | Path, course: str, td: str,
                out_dir: str | Path | None = None,
                model: str | None = None,
                max_tokens: int | None = None) -> dict:
    pdf = Path(pdf_path)
    out = Path(out_dir) if out_dir else paths.OUT / f"{_slug(course)}_{td.lower()}"
    out.mkdir(parents=True, exist_ok=True)

    txt = paths.INBOX / f"{_slug(course)}_{td.lower()}_{pdf.stem}.txt"
    text = extract(pdf, txt)
    q = gate(text)
    if QUALITY_GATE_ENFORCE and not q["good"]:
        fallback = manual_path(course, td)
        if fallback.exists():
            text = fallback.read_text(encoding="utf-8", errors="replace")
            return _finish(text, course, td, out=out, model=model,
                           max_tokens=max_tokens, source_pdf=pdf,
                           source_kind="manual")
        raise RuntimeError(f"quality gate failed: {q['reasons']}")

    return _finish(text, course, td, out=out, model=model,
                   max_tokens=max_tokens, source_pdf=pdf, source_kind="pdf")
