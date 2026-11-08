# -*- coding: utf-8 -*-
"""TP Radar end-to-end pipeline: source -> LLM annotations -> annotated PDF."""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

import paths
import tp_analyze
import tp_extract
import tp_notify
import tp_render

TP_OUT = paths.OUT / "tp"
TP_DATA = paths.DATA_DIR / "tp"


def _slug(text: str) -> str:
    s = re.sub(r"[^0-9A-Za-zÀ-ÿ]+", "_", text.strip())
    return s.strip("_") or "tp"


def _doc_stem(course: str, tp: str) -> str:
    stem = f"{course}_{tp}_实验指南"
    stem = re.sub(r'[\\/:*?"<>|]+', "_", stem)
    return re.sub(r"\s+", "_", stem).strip("_")


def process(pdf_path: str | Path, course: str, tp: str,
            ppt: str | Path | None = None,
            out_dir: str | Path | None = None,
            model: str | None = None,
            max_tokens: int | None = None,
            notify: bool = True) -> dict:
    src = tp_extract.extract(pdf_path, course, tp, ppt=ppt)
    out = Path(out_dir) if out_dir else TP_OUT / _slug(course) / _slug(tp)
    out.mkdir(parents=True, exist_ok=True)

    data, raw, usage = tp_analyze.analyze(src, model=model, max_tokens=max_tokens)
    stem = _doc_stem(course, tp)
    (out / "llm_raw.json").write_text(raw, encoding="utf-8")
    (out / f"{stem}.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    result = tp_render.render_annotated(
        pdf_path, data, out / f"{stem}.pdf", course, tp)

    pre = data.get("preclass") or {}
    tasks = pre.get("tasks") or []
    if pre.get("present"):
        status = "【有课前任务】"
        labels = "、".join(str(t.get("label")) for t in tasks) or "见讲义"
        body = (f"{status} {course} / {tp}\n"
                f"{pre.get('summary_zh') or '请按讲义完成课前准备。'}\n"
                f"任务：{labels}\n"
                f"提交/截止：{pre.get('deadline_zh') or '原文未给出'}\n"
                f"已生成注释版 PDF：{result['pages']} 页")
    else:
        status = "【无课前任务】"
        body = (f"{status} {course} / {tp}\n"
                f"{pre.get('summary_zh') or '本份讲义未发现明确的课前提交任务。'}\n"
                f"已生成注释版 PDF：{result['pages']} 页")

    notify_result = None
    if notify:
        notify_result = tp_notify.send(f"{status} {course} / {tp}", body,
                                       file=result["pdf"])

    meta = {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "source_pdf": str(pdf_path),
        "source_ppt": str(ppt) if ppt else None,
        "course": course,
        "tp": tp,
        "title_zh": data.get("title_zh"),
        "preclass": {
            "present": bool(pre.get("present")),
            "tasks": [t.get("label") for t in tasks],
            "deadline_zh": pre.get("deadline_zh"),
        },
        "usage": usage,
        "render": result,
        "notify": notify_result,
    }
    (out / "meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return meta
