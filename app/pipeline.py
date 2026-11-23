# -*- coding: utf-8 -*-
"""Reusable PDF -> quality gate -> LLM -> rendered PDF pipeline."""
from __future__ import annotations

import hashlib
import json
import re
import time
from pathlib import Path

import paths
import notify
import notify_ledger
import figures
import statement_guard
import td_plot_fallback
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
# Bump when the analysis schema/prompt changes so cached JSON is discarded.
ANALYSIS_CACHE_VERSION = 1
# Hard user-facing cap: a retry or corrected render must not flood the chat.
MAX_PUSHES_PER_DOCUMENT = 2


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


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _load_cached(out: Path, data_path: Path, source_pdf: Path | None) -> tuple[dict, dict] | None:
    """Reuse a successful LLM analysis when the source file is unchanged.

    Render failures (missing figure, Tectonic error) must not trigger another
    paid LLM call.  The analysis cache is written before rendering, so the next
    poll can retry only the local steps.
    """
    cache_path = out / "analysis_cache.json"
    if not data_path.is_file() or not cache_path.is_file():
        return None
    try:
        cache = json.loads(cache_path.read_text(encoding="utf-8"))
        if cache.get("version") != ANALYSIS_CACHE_VERSION:
            return None
        if source_pdf is not None:
            if cache.get("source_sha256") != _sha256(source_pdf):
                return None
        if cache.get("data_file") != data_path.name:
            return None
        data = json.loads(data_path.read_text(encoding="utf-8"))
        return data, cache
    except Exception:
        return None


def _finish(text: str, course: str, td: str, *, out: Path,
            model: str | None, max_tokens: int | None,
            source_pdf: Path | None, source_kind: str) -> dict:
    q = gate(text)
    q["enforced"] = QUALITY_GATE_ENFORCE
    if QUALITY_GATE_ENFORCE and not q["good"]:
        raise RuntimeError(f"quality gate failed: {q['reasons']}")

    doc_stem = _doc_stem(course, td)
    data_path = out / f"{doc_stem}.json"
    cached = _load_cached(out, data_path, source_pdf)
    if cached is not None:
        data, cache = cached
        raw = ""
        usage = cache.get("usage") or {}
        validation = cache.get("validation") or {"ok": True, "issues": [], "retried": False}
        cached_analysis = True
    else:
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
                if issues2:
                    (out / "validation.json").write_text(
                        json.dumps(validation, ensure_ascii=False, indent=2),
                        encoding="utf-8")
                    raise RuntimeError(
                        "statement guard failed after automatic retry: "
                        + "; ".join(issues2))
                data, raw, usage = data2, raw2, usage2
        cached_analysis = False
    (out / "validation.json").write_text(
        json.dumps(validation, ensure_ascii=False, indent=2), encoding="utf-8")

    if source_pdf is not None and ATTACH_SOURCE_FIGURES:
        try:
            figures.attach(source_pdf, out, data)
        except Exception:
            # Figure extraction must not block text/PDF generation.
            pass

    # Deterministic local plots for explicit drawing questions.  This avoids a
    # fresh LLM call (and another full analysis) just because a figure is
    # missing; unknown drawing types still remain fail-closed in the audit.
    try:
        fallback_figures = td_plot_fallback.fill_missing(data, out / "figures_fallback")
    except Exception:
        fallback_figures = []

    cache_payload = {
        "version": ANALYSIS_CACHE_VERSION,
        "source_sha256": _sha256(source_pdf) if source_pdf is not None else None,
        "data_file": data_path.name,
        "usage": usage,
        "validation": validation,
    }
    (out / "analysis_cache.json").write_text(
        json.dumps(cache_payload, ensure_ascii=False, indent=2), encoding="utf-8")

    if not cached_analysis:
        (out / "llm_raw.json").write_text(raw, encoding="utf-8")
    (out / f"{doc_stem}.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "td_detail.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    result = render_json(out / f"{doc_stem}.json", out / f"{doc_stem}.pdf")

    notify_result = None
    try:
        pdf = result.get("pdf")
        if pdf and notify_ledger.already_sent(pdf, "td"):
            notify_result = {"skipped": "already_sent"}
        elif pdf and notify_ledger.sent_count_for_document(pdf, "td") >= MAX_PUSHES_PER_DOCUMENT:
            notify_result = {"skipped": "push_limit"}
        else:
            suffix = "（文本回退）" if source_kind == "manual" else ""
            notify_result = notify.send(
                f"{course} {td} 已生成{suffix}",
                f"{len(data.get('exercises', []))} 题，{result.get('pages')} 页，"
                f"缺字 {result.get('missing_chars')}",
                file=pdf,
            )
            if (pdf and notify_result and not notify_result.get("error")
                    and not notify_result.get("skipped")):
                notify_ledger.mark_sent(pdf, "td", notify_result)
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
        "analysis_cached": cached_analysis,
        "figure_fallback": fallback_figures,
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
