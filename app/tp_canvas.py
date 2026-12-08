# -*- coding: utf-8 -*-
"""TP Radar Canvas scanner.

Discovers TP handouts from Canvas *modules* as well as the Files API, so old
TP releases remain discoverable after the course file list has moved on.
Downloads the sujet and optional PPT, then runs the annotation pipeline when
asked.

Typical use:
  python app/tp_canvas.py list
  python app/tp_canvas.py scan --only TP4 --no-notify
  python app/tp_canvas.py scan --process --notify
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.request
from pathlib import Path

import canvas
import paths
import tp_pipeline
from runlock import RunLock

COURSES = {
    95166: ("physique1", "Physique (1)"),
    95168: ("physique2", "Physique (2)"),
}
STATE_PATH = paths.DATA_DIR / "tp_state.json"
LOG_PATH = paths.LOGS / "tp_scan.log"
TP_INBOX = paths.CANVAS_INBOX / "tp"

sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def log(msg: str) -> None:
    line = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
    print(line, flush=True)
    try:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with LOG_PATH.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        pass


def _normalize(text: str) -> str:
    return canvas.normalize(text)


def _looks_like_tp(name: str) -> bool:
    low = _normalize(name).lower()
    return bool(re.search(r"(?<![a-z])tp(?:[_\s-]|\d)", low)
                or "tp_" in low or "tp-" in low)


def _parse(name: str) -> tuple[str, str] | None:
    """Return (TP label, 'sujet'|'ppt') or None."""
    n = _normalize(name)
    low = n.lower()
    if not _looks_like_tp(n):
        return None
    # TD files sometimes include the word TP in a course code; reject TD.
    if "td" in low and not re.search(r"\btp", low):
        return None
    m = re.search(r"(?i)(?:^|[_\s(])TP[_\s-]?(\d+)", n)
    if m:
        label = f"TP{m.group(1)}"
    elif "thermo" in low:
        label = "TP_Thermodynamique"
    else:
        return None
    if any(k in low for k in ("diapo", "ppt", "presentation", "présentation")):
        return label, "ppt"
    if any(k in low for k in ("enonce", "énoncé", "sujet", "question")):
        return label, "sujet"
    # A bare TP PDF is usually the sujet; PPT files normally say PPT/diapo.
    return label, "sujet"


def _entry(course_id: int, meta: dict, source: str) -> dict | None:
    name = str(meta.get("display_name") or meta.get("filename") or "")
    parsed = _parse(name)
    if not parsed:
        return None
    tp, kind = parsed
    key, label = COURSES[course_id]
    return {
        "course_id": course_id,
        "course_key": key,
        "course": label,
        "file_id": meta.get("id"),
        "name": name,
        "tp": tp,
        "kind": kind,
        "size": meta.get("size"),
        "updated_at": meta.get("updated_at"),
        "url": meta.get("url"),
        "source": source,
    }


def _file_meta(course_id: int, file_id: int) -> dict | None:
    try:
        return canvas.api_get(f"/files/{file_id}")
    except Exception as exc:  # noqa: BLE001
        log(f"file {file_id} metadata failed: {exc}")
        return None


def discover_course(course_id: int) -> dict[str, dict]:
    """Return {file_id: entry}, merging module items and the Files API."""
    found: dict[int, dict] = {}

    # 1) Modules: this is where old TP1..TP4 stay after Files is pruned.
    try:
        modules = canvas.api_get(
            f"/courses/{course_id}/modules?include[]=items&per_page=100")
        for module in modules or []:
            for item in module.get("items") or []:
                if item.get("type") != "File":
                    continue
                title = str(item.get("title") or "")
                if not _parse(title):
                    continue
                fid = item.get("content_id")
                if not fid:
                    continue
                meta = _file_meta(course_id, int(fid))
                if not meta:
                    continue
                entry = _entry(course_id, meta, f"module:{module.get('name', '')}")
                if entry:
                    found[int(entry["file_id"])] = entry
    except Exception as exc:  # noqa: BLE001
        log(f"course {course_id} modules failed: {exc}")

    # 2) Files API: catches newly uploaded files not yet added to a module.
    try:
        files = canvas.api_get(
            f"/courses/{course_id}/files?per_page=100&sort=updated_at&order=desc")
        for meta in files or []:
            entry = _entry(course_id, meta, "files")
            if entry and int(entry["file_id"]) not in found:
                found[int(entry["file_id"])] = entry
    except Exception as exc:  # noqa: BLE001
        log(f"course {course_id} files failed: {exc}")

    return found


def discover() -> dict[str, dict]:
    """Group files into {course_id:tp: {sujet, ppt}}."""
    groups: dict[str, dict] = {}
    for cid in COURSES:
        entries = discover_course(cid)
        for f in entries.values():
            key = f"{cid}:{f['tp']}"
            g = groups.setdefault(key, {
                "key": key, "course_id": cid, "course": f["course"],
                "tp": f["tp"], "sujet": None, "ppt": None,
            })
            # Keep the newest file for each role.
            slot = g["sujet" if f["kind"] == "sujet" else "ppt"]
            if slot is None or str(f.get("updated_at") or "") > str(slot.get("updated_at") or ""):
                g["sujet" if f["kind"] == "sujet" else "ppt"] = f
    return groups


def _target(entry: dict) -> Path:
    return (TP_INBOX / entry["course_key"] / canvas.safe_name(entry["tp"])
            / canvas.safe_name(entry["name"]))


def download(entry: dict) -> Path:
    target = _target(entry)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists() and target.stat().st_size == entry.get("size"):
        log(f"skip existing {target}")
        return target
    url = entry.get("url")
    if not url:
        detail = _file_meta(entry["course_id"], int(entry["file_id"]))
        url = (detail or {}).get("url")
    if not url:
        raise RuntimeError(f"no signed URL for {entry['name']}")
    # Canvas signed download URLs must NOT carry the Bearer token.
    req = urllib.request.Request(url)
    with urllib.request.urlopen(req, timeout=120) as resp:
        data = resp.read()
    tmp = target.with_suffix(target.suffix + ".part")
    tmp.write_bytes(data)
    tmp.replace(target)
    log(f"downloaded {target} ({len(data)} bytes)")
    return target


def load_state() -> dict:
    if STATE_PATH.exists():
        try:
            data = json.loads(STATE_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("tps"), dict):
                return data
        except Exception:
            pass
    return {"version": 1, "tps": {}}


def save_state(state: dict) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(STATE_PATH)


def _signature(g: dict) -> str:
    def one(f):
        return f"{f['file_id']}:{f.get('updated_at')}:{f.get('size')}" if f else "-"
    return one(g.get("sujet")) + "|" + one(g.get("ppt"))


def scan(process: bool = True, notify: bool = True, force: bool = False,
         only: str = "", limit: int = 0, download_only: bool = False) -> list[dict]:
    lock = RunLock("tp_scan")
    if not lock.acquire():
        log("another TP scan is already running; skip")
        return []
    try:
        return _scan_locked(process=process, notify=notify, force=force,
                            only=only, limit=limit, download_only=download_only)
    finally:
        lock.release()


def _scan_locked(process: bool = True, notify: bool = True, force: bool = False,
                 only: str = "", limit: int = 0, download_only: bool = False) -> list[dict]:
    groups = discover()
    keys = sorted(groups, key=lambda k: (groups[k]["course"], groups[k]["tp"]))
    if only:
        needle = only.lower()
        keys = [k for k in keys if needle in k.lower() or needle in groups[k]["tp"].lower()]
    if limit:
        keys = keys[:limit]
    state = load_state()
    results = []
    for key in keys:
        g = groups[key]
        if not g.get("sujet"):
            log(f"skip {g['course']} {g['tp']}: no sujet")
            continue
        sig = _signature(g)
        old = state["tps"].get(key) or {}
        unchanged = old.get("signature") == sig
        if unchanged and old.get("processed") and not force:
            log(f"skip {key}: already processed")
            results.append({"key": key, "status": "skipped", "output": old.get("output_path")})
            continue
        if download_only:
            sujet_path = download(g["sujet"])
            ppt_path = download(g["ppt"]) if g.get("ppt") else None
            results.append({"key": key, "status": "downloaded",
                            "sujet": str(sujet_path), "ppt": str(ppt_path) if ppt_path else None})
            continue

        sujet_path = download(g["sujet"])
        ppt_path = download(g["ppt"]) if g.get("ppt") else None
        if not process:
            results.append({"key": key, "status": "downloaded",
                            "sujet": str(sujet_path), "ppt": str(ppt_path) if ppt_path else None})
            continue

        log(f"process {g['course']} / {g['tp']} / {sujet_path.name}")
        try:
            meta = tp_pipeline.process(
                sujet_path, g["course"], g["tp"], ppt=ppt_path,
                notify=notify)
            out = (meta.get("render") or {}).get("pdf")
            state["tps"][key] = {
                "course_id": g["course_id"], "course": g["course"], "tp": g["tp"],
                "signature": sig, "sujet_id": g["sujet"]["file_id"],
                "sujet_path": str(sujet_path),
                "ppt_id": (g.get("ppt") or {}).get("file_id"),
                "ppt_path": str(ppt_path) if ppt_path else None,
                "processed": True,
                "processed_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                "output_path": out,
                "preclass": (meta.get("preclass") or {}).get("present"),
                "error": None,
            }
            results.append({"key": key, "status": "processed", "output": out,
                            "preclass": (meta.get("preclass") or {}).get("present")})
            log(f"processed -> {out}")
        except Exception as exc:  # noqa: BLE001
            state["tps"][key] = {
                "course_id": g["course_id"], "course": g["course"], "tp": g["tp"],
                "signature": sig, "sujet_id": g["sujet"]["file_id"],
                "sujet_path": str(sujet_path),
                "ppt_id": (g.get("ppt") or {}).get("file_id"),
                "ppt_path": str(ppt_path) if ppt_path else None,
                "processed": False,
                "processed_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                "output_path": None,
                "error": str(exc)[:800],
            }
            results.append({"key": key, "status": "failed", "error": str(exc)})
            log(f"process failed {key}: {exc}")
        save_state(state)
    save_state(state)
    log(f"scan done: {len(results)} TP(s)")
    return results


def cmd_list(_args) -> int:
    groups = discover()
    for key in sorted(groups, key=lambda k: (groups[k]["course"], groups[k]["tp"])):
        g = groups[key]
        s = g.get("sujet") or {}
        p = g.get("ppt") or {}
        print(f"{g['course']:12} {g['tp']:18} sujet={s.get('name') or '-':45} "
              f"ppt={p.get('name') or '-'}")
    return 0


def cmd_scan(args) -> int:
    result = scan(process=not args.no_process, notify=not args.no_notify,
                  force=args.force, only=args.only, limit=args.limit,
                  download_only=args.download_only)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def cmd_doctor(_args) -> int:
    groups = {k: g for k, g in discover().items() if g.get("sujet")}
    print(json.dumps({
        "courses": {str(k): v[1] for k, v in COURSES.items()},
        "tp_count": len(groups),
        "tps": [{
            "key": k, "sujet": (g.get("sujet") or {}).get("name"),
            "ppt": (g.get("ppt") or {}).get("name"),
        } for k, g in sorted(groups.items())],
        "state": str(STATE_PATH),
    }, ensure_ascii=False, indent=2))
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="TP Radar Canvas scanner")
    sub = p.add_subparsers(dest="cmd", required=True)

    pl = sub.add_parser("list", help="list TP groups without downloading")
    pl.set_defaults(func=cmd_list)

    ps = sub.add_parser("scan", help="download new/changed TP files and process")
    ps.add_argument("--no-process", action="store_true")
    ps.add_argument("--no-notify", action="store_true")
    ps.add_argument("--download-only", action="store_true")
    ps.add_argument("--force", action="store_true")
    ps.add_argument("--only", default="")
    ps.add_argument("--limit", type=int, default=0)
    ps.set_defaults(func=cmd_scan)

    pd = sub.add_parser("doctor", help="show discovered TP groups")
    pd.set_defaults(func=cmd_doctor)

    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
