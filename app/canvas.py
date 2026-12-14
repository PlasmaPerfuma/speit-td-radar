# -*- coding: utf-8 -*-
"""Canvas poller: discover TD files and download signed URLs.

Typical use:
  python app/canvas.py list
  python app/canvas.py poll --once --bootstrap   # first run: mark current, no download
  python app/canvas.py poll --once --download    # later: download newly discovered
  python app/canvas.py poll --interval 300 --download
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path

import paths
import pipeline
from runlock import RunLock

BASE = "https://oc.sjtu.edu.cn/api/v1"
COURSES = {
    95175: ("algebre", "Algèbre I"),
    95173: ("series", "Séries"),
    95166: ("physique1", "Physique (1)"),
    95168: ("physique2", "Physique (2)"),
}

sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def log(msg: str) -> None:
    line = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
    print(line, flush=True)
    try:
        paths.LOGS.mkdir(parents=True, exist_ok=True)
        with (paths.LOGS / "canvas_poll.log").open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        # Logging must never take down a poll run.
        pass


def token() -> str:
    raw = paths.TOKEN.read_text(encoding="utf-8", errors="replace").strip()
    if not raw or "PASTE" in raw:
        raise SystemExit(f"empty/placeholder token: {paths.TOKEN}")
    return raw


def api_get(path: str) -> dict:
    req = urllib.request.Request(
        BASE + path,
        headers={"Authorization": "Bearer " + token(), "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:300]
        raise RuntimeError(f"HTTP {exc.code}: {body}") from exc


def normalize(name: str) -> str:
    return "".join(
        ch for ch in unicodedata.normalize("NFKD", name)
        if not unicodedata.combining(ch)
    )


def match_file(name: str) -> tuple[str, str] | None:
    n = normalize(name)
    m = re.match(r"^PHY2301P_P2025_TD(\d+)_(questions|solutions)\.pdf$", n, re.I)
    if m:
        return f"TD{m.group(1)}", "sujet" if m.group(2).lower() == "questions" else "corrige"
    m = re.match(r"^Sujet_TD(\d+)\.pdf$", n, re.I)
    if m:
        return f"TD{m.group(1)}", "sujet"
    m = re.match(r"^Algebre_TD(\d+)_(e|c)\.pdf$", n, re.I)
    if m:
        return f"TD{m.group(1)}", "sujet" if m.group(2).lower() == "e" else "corrige"
    m = re.match(r"^TD(\d+)-(.+)\.pdf$", n, re.I)
    if m:
        suffix = m.group(2).lower()
        return f"TD{m.group(1)}", "corrige" if "cor" in suffix else "sujet"
    # Séries publishes "TD-10.pdf" (number after the hyphen, no title).
    m = re.match(r"^TD[-_](\d+)\.pdf$", n, re.I)
    if m:
        return f"TD{m.group(1)}", "sujet"
    return None


def discover(course_id: int) -> list[dict]:
    files = api_get(f"/courses/{course_id}/files?per_page=100&sort=updated_at&order=desc")
    # Canvas can publish a file in a module while omitting it from the course
    # Files listing (observed for Séries TD-10).  Merge module File items so a
    # module-only handout is still discovered, without duplicating normal files.
    seen = {f.get("id") for f in files}
    try:
        modules = api_get(f"/courses/{course_id}/modules?include[]=items&per_page=100")
        for module in modules:
            for item in module.get("items", []) or []:
                if item.get("type") != "File":
                    continue
                fid = item.get("content_id")
                if not fid or fid in seen:
                    continue
                try:
                    detail = api_get(f"/files/{fid}")
                except Exception:
                    continue
                if not isinstance(detail, dict) or "display_name" not in detail:
                    continue
                files.append(detail)
                seen.add(fid)
    except Exception:
        # The Files API is still authoritative if modules are unavailable.
        pass
    out = []
    for f in files:
        name = str(f.get("display_name") or f.get("filename") or "")
        parsed = match_file(name)
        if not parsed:
            continue
        td, kind = parsed
        out.append({
            "course_id": course_id,
            "course_key": COURSES.get(course_id, (str(course_id), str(course_id)))[0],
            "id": f.get("id"),
            "name": name,
            "td": td,
            "kind": kind,
            "size": f.get("size"),
            "updated_at": f.get("updated_at"),
            "url": f.get("url"),
        })
    return out


def load_state() -> dict:
    if paths.STATE.exists():
        try:
            data = json.loads(paths.STATE.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("files"), dict):
                for entry in data["files"].values():
                    if "baseline" not in entry and not entry.get("downloaded"):
                        entry["baseline"] = True
                return data
        except Exception:
            pass
    return {"version": 1, "files": {}}


def save_state(state: dict) -> None:
    tmp = paths.STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(paths.STATE)


def safe_name(name: str) -> str:
    return re.sub(r'[\\/:*?"<>|]', "_", name).strip() or "file.pdf"


def download(f: dict) -> Path:
    target = paths.CANVAS_INBOX / f["course_key"] / f["td"] / safe_name(f["name"])
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists() and target.stat().st_size == f.get("size"):
        log(f"skip existing {target}")
        return target
    url = f.get("url")
    if not url:
        detail = api_get(f"/files/{f['id']}")
        url = detail.get("url")
    if not url:
        raise RuntimeError(f"no download URL for {f['name']}")
    # Signed Canvas URL must be fetched WITHOUT Authorization.
    req = urllib.request.Request(url)
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = resp.read()
    tmp = target.with_suffix(target.suffix + ".part")
    tmp.write_bytes(data)
    tmp.replace(target)
    log(f"downloaded {target} ({len(data)} bytes)")
    return target


RETRY_BASE_SECONDS = 300
RETRY_MAX_SECONDS = 6 * 3600
# After this many automatic attempts the file is parked: a further retry cannot
# fix a prompt/render bug by itself, so we stop burning money and push a
# "needs a human" message instead of failing silently for two weeks (TD13).
MAX_AUTO_ATTEMPTS = 3


def _retry_delay(attempts: int) -> int:
    """Exponential backoff for a failed local/PDF attempt.

    A render or figure failure must not trigger a full pipeline every polling
    interval.  The analysis cache already avoids paid LLM calls; this delay
    also avoids spending CPU and log noise on an unfixable file.
    """
    return min(RETRY_MAX_SECONDS, RETRY_BASE_SECONDS * (2 ** max(0, attempts - 1)))


def _retry_waiting(entry: dict | None) -> bool:
    if not entry:
        return False
    try:
        return float(entry.get("next_attempt_ts") or 0) > time.time()
    except (TypeError, ValueError):
        return False


def _mark_failure(entry: dict, exc: Exception) -> None:
    attempts = int(entry.get("process_attempts") or 0) + 1
    entry.update({
        "processed": False,
        "process_error": str(exc)[:500],
        "process_attempts": attempts,
        "next_attempt_ts": time.time() + _retry_delay(attempts),
    })
    if attempts >= MAX_AUTO_ATTEMPTS:
        # Parked until the user fixes the cause or forces a rerun.
        entry["needs_human"] = True
        entry["next_attempt_ts"] = None


_PLAIN_PROMPT = (
    "你是后台自动化任务的运维助手。下面是一条报错。请用一两句简体中文，"
    "向完全不懂技术的用户说明：大概哪里出了问题、他需要做什么。"
    "不要出现代码、文件路径、状态码、变量名、日志等术语；不确定时只说"
    "“请检查配置或稍后重新运行”。总长不超过 80 字，只输出这句话，不要解释过程。"
)


def _plain_error(raw: str) -> str | None:
    """One plain-Chinese sentence for a human; None when the LLM cannot help."""
    raw = (raw or "").strip()
    if not raw:
        return None
    try:
        import llm
        text, _usage = llm.chat(
            [{"role": "system", "content": _PLAIN_PROMPT},
             {"role": "user", "content": raw[:1500]}],
            max_tokens=240, temperature=0.2, timeout=45,
            reasoning_effort="none")
        text = (text or "").strip().strip('"“”')
        return text.splitlines()[0][:120] if text else None
    except Exception as exc:  # noqa: BLE001
        log(f"plain error explanation failed: {exc}")
        return None


def _notify_failure(entry: dict, exc: Exception, label: str, td: str, name: str) -> None:
    """Push a failure once per attempt series, then escalate once.

    A failed render used to exist only in the log: the TD simply never arrived
    and nothing said so (TD13, two weeks silent).  First failure sends a short
    notice; when automatic retries are exhausted it sends a loud
    "需要人工干预" push with an LLM-written plain-Chinese reason, then stops
    retrying so an unfixable file cannot spam the phone every 15 minutes.
    """
    attempts = int(entry.get("process_attempts") or 0)
    if attempts == 1:
        try:
            import notify
            notify.send(f"⚠️ {label} {td} 生成失败（会自动重试）",
                        f"文件：{name}\n\n这次自动生成没成功，程序稍后会再试；"
                        f"如果连续失败，会再提醒你人工处理。")
            log(f"failure notified for {name}")
        except Exception as notify_exc:  # noqa: BLE001
            log(f"failure notification failed: {notify_exc}")
    elif attempts == MAX_AUTO_ATTEMPTS:
        reason = _plain_error(str(exc))
        lines = ["━" * 12, "🚨 需要人工干预 🚨", "━" * 12, "", f"文件：{name}", ""]
        if reason:
            lines += [f"问题：{reason}", ""]
        else:
            lines += ["自动处理多次都没有成功。", "", "请检查后再重新运行。"]
        try:
            import notify
            notify.send(f"🚨【需要人工干预】{label} {td}", "\n".join(lines))
            log(f"escalation notified for {name}")
        except Exception as notify_exc:  # noqa: BLE001
            log(f"escalation notification failed: {notify_exc}")


def _mark_success(entry: dict, meta: dict) -> None:
    entry.update({
        "processed": True,
        "processed_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "output_path": meta.get("render", {}).get("pdf"),
        "process_error": None,
        "process_attempts": 0,
        "next_attempt_ts": None,
        "needs_human": False,
    })


HEARTBEAT = paths.DATA_DIR / "heartbeat.json"
STALE_AFTER_SECONDS = 36 * 3600
ALERT_EVERY_SECONDS = 24 * 3600


def _load_heartbeat() -> dict:
    try:
        return json.loads(HEARTBEAT.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def _save_heartbeat(hb: dict) -> None:
    try:
        HEARTBEAT.write_text(json.dumps(hb, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass


def _alert_needs_human(title: str, body: str) -> None:
    try:
        import notify
        notify.send(f"🚨【需要人工干预】{title}", body)
        log("needs-human alert pushed")
    except Exception as exc:  # noqa: BLE001
        log(f"needs-human alert failed: {exc}")


def _check_stale(hb: dict) -> None:
    """Alert when no poll has succeeded for STALE_AFTER_SECONDS.

    The scheduled task can keep "running" while every run fails (missing exe,
    broken token, unparked render bug); refused permissions or a disabled task
    also stay silent.  One push per day is enough to get a human to look.
    """
    last_ok = float(hb.get("last_ok") or 0)
    if not last_ok:
        # First run ever: start the clock instead of alerting immediately.
        hb["last_ok"] = time.time()
        _save_heartbeat(hb)
        return
    if time.time() - last_ok < STALE_AFTER_SECONDS:
        return
    if time.time() - float(hb.get("last_alert") or 0) < ALERT_EVERY_SECONDS:
        return
    hours = (time.time() - last_ok) / 3600
    reason = _plain_error(str(hb.get("last_error") or "")) if hb.get("last_error") else None
    lines = ["━" * 12, "🚨 需要人工干预 🚨", "━" * 12, "",
             f"自动扫描已有 {hours:.0f} 小时没有成功运行。", ""]
    if reason:
        lines += [f"问题：{reason}", ""]
    else:
        lines += ["请检查电脑上的自动任务是否还在正常运行。"]
    _alert_needs_human("TD Radar 已停止正常工作", "\n".join(lines))
    hb["last_alert"] = time.time()
    _save_heartbeat(hb)


def run_once(download_new: bool = False, bootstrap: bool = False,
             force: bool = False, process_new: bool = False) -> list[dict]:
    lock = RunLock("canvas_poll")
    if not lock.acquire():
        log("another poll is already running; skip")
        return []
    hb = _load_heartbeat()
    try:
        _check_stale(hb)
        items = _run_once_locked(download_new=download_new, bootstrap=bootstrap,
                                 force=force, process_new=process_new)
        hb.update({"last_run": time.time(), "last_ok": time.time(), "last_error": None})
        _save_heartbeat(hb)
        log("POLLING: heartbeat=ok")
        return items
    except Exception as exc:  # noqa: BLE001
        hb.update({"last_run": time.time(), "last_error": str(exc)[:300]})
        _save_heartbeat(hb)
        raise
    finally:
        lock.release()


def _run_once_locked(download_new: bool = False, bootstrap: bool = False,
                     force: bool = False, process_new: bool = False) -> list[dict]:
    state = load_state()
    state_dirty = False
    new_items = []
    for cid in COURSES:
        try:
            files = discover(cid)
        except Exception as exc:  # noqa: BLE001
            log(f"course {cid} discover failed: {exc}")
            continue
        for f in files:
            key = f"{cid}:{f['id']}"
            old = state["files"].get(key)
            is_new = old is None
            file_changed = old is not None and old.get("updated_at") != f["updated_at"]
            if is_new or file_changed:
                new_items.append(f)

            if bootstrap and not force:
                if is_new:
                    log(f"baseline {COURSES[cid][1]} {f['td']} {f['kind']} {f['name']}")
                state["files"][key] = {
                    "course_id": cid, "file_id": f["id"], "name": f["name"],
                    "td": f["td"], "kind": f["kind"], "updated_at": f["updated_at"],
                    "downloaded": bool(old and old.get("downloaded")),
                    "baseline": True,
                    "processed": bool(old and old.get("processed")),
                    "processed_at": (old or {}).get("processed_at"),
                    "output_path": (old or {}).get("output_path"),
                }
                state_dirty = True
                continue

            target = None
            needs_download = download_new and (
                is_new or file_changed or force or
                (old is not None and not old.get("downloaded") and not old.get("baseline"))
            )
            if needs_download:
                try:
                    target = download(f)
                    entry = {
                        "course_id": cid, "file_id": f["id"], "name": f["name"],
                        "td": f["td"], "kind": f["kind"], "updated_at": f["updated_at"],
                        "downloaded": True, "baseline": False, "path": str(target),
                        "processed": False, "processed_at": None,
                        "output_path": None, "process_error": None,
                    }
                    if not (is_new or file_changed or force) and old:
                        entry["processed"] = bool(old.get("processed"))
                        entry["processed_at"] = old.get("processed_at")
                        entry["output_path"] = old.get("output_path")
                    state["files"][key] = entry
                    state_dirty = True
                except Exception as exc:  # noqa: BLE001
                    log(f"download failed {f['name']}: {exc}")
            elif is_new or file_changed:
                log(f"new/updated (not downloaded) {COURSES[cid][1]} {f['td']} {f['kind']} {f['name']}")
                state["files"][key] = {
                    "course_id": cid, "file_id": f["id"], "name": f["name"],
                    "td": f["td"], "kind": f["kind"], "updated_at": f["updated_at"],
                    "downloaded": False, "baseline": False,
                    "processed": False, "processed_at": None,
                    "output_path": None, "process_error": None,
                }
                state_dirty = True

            if process_new and f["kind"] == "sujet":
                path = target
                if path is None and old and old.get("path"):
                    path = Path(old["path"])
                if path is None or not Path(path).exists():
                    continue
                already_done = bool(old and old.get("processed") and not file_changed and not force)
                if already_done:
                    continue
                if old and old.get("needs_human") and not force:
                    log(f"skip {f['name']}: parked, needs human intervention")
                    continue
                if force or file_changed:
                    # A new upload or an explicit --force starts a clean attempt
                    # series; otherwise a parked file would stay parked forever.
                    prior = state["files"].get(key)
                    if prior:
                        prior.update({"process_attempts": 0, "needs_human": False,
                                      "next_attempt_ts": None, "process_error": None})
                if _retry_waiting(old):
                    log(f"retry postponed {f['name']}: next attempt after backoff")
                    continue
                log(f"process {COURSES[cid][1]} {f['td']} {path}")
                try:
                    meta = pipeline.process_pdf(path, COURSES[cid][1], f["td"])
                    entry = state["files"].setdefault(key, {
                        "course_id": cid, "file_id": f["id"], "name": f["name"],
                        "td": f["td"], "kind": f["kind"], "updated_at": f["updated_at"],
                        "downloaded": True, "baseline": False, "path": str(path),
                    })
                    _mark_success(entry, meta)
                    state_dirty = True
                    log(f"processed -> {entry['output_path']}")
                except Exception as exc:  # noqa: BLE001
                    entry = state["files"].setdefault(key, {
                        "course_id": cid, "file_id": f["id"], "name": f["name"],
                        "td": f["td"], "kind": f["kind"], "updated_at": f["updated_at"],
                        "downloaded": True, "baseline": False, "path": str(path),
                    })
                    _mark_failure(entry, exc)
                    state_dirty = True
                    log(f"process failed {f['name']}: {exc}; "
                        f"retry #{entry['process_attempts']} after backoff")
                    _notify_failure(entry, exc, COURSES[cid][1], f["td"], f["name"])

    if state_dirty:
        save_state(state)
    log(f"poll done; {len(new_items)} new item(s)")
    return new_items


def cmd_list(_args) -> int:
    for cid, (_, label) in COURSES.items():
        try:
            files = discover(cid)
        except Exception as exc:  # noqa: BLE001
            print(f"{label}: ERROR {exc}")
            continue
        print(f"\n{label} ({cid}) — {len(files)} TD file(s)")
        for f in files:
            print(f"  {f['td']:4} {f['kind']:7} {f['updated_at']} {f['size']:>9} {f['name']}")
    return 0


def cmd_download(args) -> int:
    state = load_state()
    files = []
    for cid in ([args.course] if args.course else COURSES):
        files.extend(discover(cid))
    hits = [f for f in files if args.match.lower() in normalize(f["name"]).lower()]
    if not hits:
        print("no matching file")
        return 1
    for f in hits:
        target = download(f)
        entry = {
            "course_id": f["course_id"], "file_id": f["id"], "name": f["name"],
            "td": f["td"], "kind": f["kind"], "updated_at": f["updated_at"],
            "downloaded": True, "baseline": False, "path": str(target),
            "processed": False, "processed_at": None,
            "output_path": None, "process_error": None,
        }
        if getattr(args, "process", False) and f["kind"] == "sujet":
            try:
                meta = pipeline.process_pdf(target, COURSES[f["course_id"]][1], f["td"])
                _mark_success(entry, meta)
                log(f"processed -> {entry['output_path']}")
            except Exception as exc:  # noqa: BLE001
                _mark_failure(entry, exc)
                log(f"process failed {f['name']}: {exc}; "
                    f"retry #{entry['process_attempts']} after backoff")
                _notify_failure(entry, exc, COURSES[f["course_id"]][1], f["td"], f["name"])
        state["files"][f"{f['course_id']}:{f['id']}"] = entry
    save_state(state)
    return 0


def cmd_poll(args) -> int:
    while True:
        run_once(download_new=args.download, bootstrap=args.bootstrap,
                 force=args.force, process_new=args.process)
        if args.once:
            return 0
        time.sleep(max(30, args.interval))


def cmd_health(args) -> int:
    hb = _load_heartbeat()
    last_ok = float(hb.get("last_ok") or 0)
    last_run = float(hb.get("last_run") or 0)
    stale_hours = (time.time() - last_ok) / 3600 if last_ok else None
    print(json.dumps({
        "last_ok": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(last_ok)) if last_ok else None,
        "last_run": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(last_run)) if last_run else None,
        "stale_hours": round(stale_hours, 1) if stale_hours is not None else None,
        "last_error": hb.get("last_error"),
        "healthy": bool(last_ok and time.time() - last_ok < STALE_AFTER_SECONDS),
    }, ensure_ascii=False, indent=2))
    if getattr(args, "alert", False):
        _check_stale(hb)
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="TD Radar Canvas poller")
    sub = p.add_subparsers(dest="cmd", required=True)

    pl = sub.add_parser("list", help="list matching TD files")
    pl.set_defaults(func=cmd_list)

    pp = sub.add_parser("poll", help="poll Canvas and optionally download")
    pp.add_argument("--once", action="store_true")
    pp.add_argument("--interval", type=int, default=300)
    pp.add_argument("--download", action="store_true")
    pp.add_argument("--process", action="store_true",
                    help="after download, run the LLM->PDF pipeline for sujets")
    pp.add_argument("--bootstrap", action="store_true", help="mark current files as seen, no download")
    pp.add_argument("--force", action="store_true", help="download even if already seen")
    pp.set_defaults(func=cmd_poll)

    pd = sub.add_parser("download", help="download files matching a name substring")
    pd.add_argument("--course", type=int, default=None)
    pd.add_argument("--match", required=True)
    pd.add_argument("--process", action="store_true",
                    help="run the LLM->PDF pipeline for matching sujets")
    pd.set_defaults(func=cmd_download)

    ph = sub.add_parser("health", help="show the last successful poll; alert if stale")
    ph.add_argument("--alert", action="store_true", help="push a WeCom alert when stale")
    ph.set_defaults(func=cmd_health)

    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
