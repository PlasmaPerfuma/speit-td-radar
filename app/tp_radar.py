# -*- coding: utf-8 -*-
"""TP Radar CLI.

Examples:
  python app/tp_radar.py generate --pdf ../thermo_tp/PHY2301P_thermodynamique_TP_P2025_questions.pdf \
      --course "Physique (1)" --tp TP_Thermodynamique --no-notify
  python app/tp_radar.py render --pdf ... --json data/out/tp/...json \
      --course "Physique (1)" --tp TP_Thermodynamique
  python app/tp_radar.py doctor
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import paths
import tp_canvas
import tp_extract
import tp_pipeline
import tp_vector_pipeline

sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def cmd_generate(args) -> int:
    pdf = Path(args.pdf).expanduser().resolve()
    if not pdf.exists():
        raise SystemExit(f"PDF not found: {pdf}")
    tp = args.tp or tp_extract.guess_tp_label(pdf.name)
    meta = tp_pipeline.process(
        pdf, args.course, tp, ppt=args.ppt, out_dir=args.out,
        model=args.model, max_tokens=args.max_tokens,
        notify=not args.no_notify,
    )
    print(json.dumps(meta, ensure_ascii=False, indent=2))
    return 0


def cmd_render(args) -> int:
    pdf = Path(args.pdf).expanduser().resolve()
    json_path = Path(args.json).expanduser().resolve()
    if not pdf.exists() or not json_path.exists():
        raise SystemExit("PDF or JSON not found")
    data = json.loads(json_path.read_text(encoding="utf-8"))
    tp = args.tp or tp_extract.guess_tp_label(pdf.name)
    out = Path(args.out) if args.out else json_path.with_suffix(".pdf")
    if "document" in data and "analysis" in data:
        result = tp_vector_pipeline.render_from_json(
            json_path, out, args.course, tp, data=data)
    else:
        import tp_render
        result = tp_render.render_annotated(pdf, data, out, args.course, tp)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def cmd_scan(args) -> int:
    result = tp_canvas.scan(
        process=not args.no_process, notify=not args.no_notify,
        force=args.force, only=args.only, limit=args.limit,
        download_only=args.download_only)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def cmd_doctor(args) -> int:
    report = {"data_dir": str(paths.DATA_DIR), "ok": True, "checks": {}}
    try:
        import pymupdf
        report["checks"]["pymupdf"] = pymupdf.__doc__.splitlines()[0]
    except Exception as exc:  # noqa: BLE001
        report["ok"] = False
        report["checks"]["pymupdf"] = f"missing: {exc}"
    try:
        import reportlab
        report["checks"]["reportlab"] = reportlab.Version
    except Exception as exc:  # noqa: BLE001
        report["ok"] = False
        report["checks"]["reportlab"] = f"missing: {exc}"
    try:
        import pypdf
        report["checks"]["pypdf"] = pypdf.__version__
    except Exception as exc:  # noqa: BLE001
        report["ok"] = False
        report["checks"]["pypdf"] = f"missing: {exc}"
    report["checks"]["tp_notify"] = (
        "configured" if (paths.DATA_DIR / "tp_notify.json").exists() else "missing")
    report["checks"]["llm_config"] = (
        "configured" if paths.LLM_CONFIG.exists() else "missing")
    report["checks"]["tp_state"] = (
        "present" if (paths.DATA_DIR / "tp_state.json").exists() else "not yet scanned")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="TP Radar: annotated TP guides")
    sub = parser.add_subparsers(dest="command", required=True)

    g = sub.add_parser("generate", help="LLM analyze + render + push")
    g.add_argument("--pdf", required=True)
    g.add_argument("--course", required=True)
    g.add_argument("--tp", default="")
    g.add_argument("--ppt", default=None)
    g.add_argument("--out", default=None)
    g.add_argument("--model", default=None)
    g.add_argument("--max-tokens", type=int, default=None)
    g.add_argument("--no-notify", action="store_true")
    g.set_defaults(func=cmd_generate)

    r = sub.add_parser("render", help="re-render from an existing JSON")
    r.add_argument("--pdf", required=True)
    r.add_argument("--json", required=True)
    r.add_argument("--course", required=True)
    r.add_argument("--tp", default="")
    r.add_argument("--out", default=None)
    r.set_defaults(func=cmd_render)

    s = sub.add_parser("scan", help="scan Canvas TP handouts and process")
    s.add_argument("--no-process", action="store_true")
    s.add_argument("--no-notify", action="store_true")
    s.add_argument("--download-only", action="store_true")
    s.add_argument("--force", action="store_true")
    s.add_argument("--only", default="")
    s.add_argument("--limit", type=int, default=0)
    s.set_defaults(func=cmd_scan)

    d = sub.add_parser("doctor", help="check dependencies/config")
    d.set_defaults(func=cmd_doctor)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
