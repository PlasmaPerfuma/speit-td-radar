# -*- coding: utf-8 -*-
"""Daily TP Radar scan via Windows Task Scheduler.

Kept separate from scheduler.py so the TD poll cadence (Monday/Tuesday,
every 5 minutes) and the TP daily scan cannot overwrite each other.
"""
from __future__ import annotations

import json
from pathlib import Path

import paths

CONFIG_PATH = paths.DATA_DIR / "tp_schedule.json"
TASK_NAME = "TP Radar Daily"
DEFAULT = {
    "task_name": TASK_NAME,
    "command": "",
    "arguments": "tp-scan",
    "time": "08:00",
}


def _default_command() -> str:
    import sys
    if getattr(sys, "frozen", False):
        return sys.executable
    for candidate in (paths.ROOT / "dist" / "tdradar" / "tdradar.exe",
                      paths.DATA_DIR.parent / "tdradar" / "tdradar.exe"):
        if candidate.exists():
            return str(candidate)
    return f'"{sys.executable}" "{paths.APP / "tdradar.py"}"'


def load() -> dict:
    cfg = json.loads(json.dumps(DEFAULT))
    if CONFIG_PATH.exists():
        try:
            data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                cfg.update(data)
        except Exception:
            pass
    if not cfg.get("command"):
        cfg["command"] = _default_command()
    return cfg


def save(cfg: dict) -> Path:
    CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2),
                           encoding="utf-8")
    return CONFIG_PATH


def _vbs_path() -> Path | None:
    import sys
    candidates = [
        paths.ROOT / "run_tp_hidden.vbs",
        paths.ROOT.parent / "run_tp_hidden.vbs",
    ]
    if getattr(sys, "frozen", False):
        candidates.insert(0, Path(sys.executable).resolve().parent / "run_tp_hidden.vbs")
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return None


def _ps_quote(text: str) -> str:
    return "'" + str(text).replace("'", "''") + "'"


def install(cfg: dict | None = None) -> str:
    import scheduler

    cfg = cfg or load()
    name = cfg["task_name"]
    vbs = _vbs_path()
    if vbs:
        execute = "wscript.exe"
        argument = f'"{vbs}"'
    else:
        execute = cfg["command"] or _default_command()
        argument = cfg.get("arguments") or "tp-scan"
    at = cfg.get("time") or "08:00"
    lines = [
        "$ErrorActionPreference='Stop'",
        f"$exe = {_ps_quote(execute)}",
        f"$arg = {_ps_quote(argument)}",
        "$action = New-ScheduledTaskAction -Execute $exe -Argument $arg",
        f"$trigger = New-ScheduledTaskTrigger -Daily -At '{at}'",
        "$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable "
        "-DontStopIfGoingOnBatteries -AllowStartIfOnBatteries "
        "-MultipleInstances IgnoreNew",
        "$principal = New-ScheduledTaskPrincipal -UserId \"$env:USERNAME\" "
        "-LogonType Interactive",
        f"Register-ScheduledTask -TaskName {_ps_quote(name)} -Action $action "
        "-Trigger $trigger -Settings $settings -Principal $principal -Force | Out-Null",
        "Write-Output 'installed'",
    ]
    code, out = scheduler._run_ps("\n".join(lines))
    if "installed" not in out:
        raise RuntimeError(f"Register-ScheduledTask failed ({code}):\n{out}")
    return name


def uninstall(cfg: dict | None = None) -> bool:
    import scheduler

    cfg = cfg or load()
    script = (
        "$ErrorActionPreference='SilentlyContinue';"
        f"schtasks.exe /Delete /TN {_ps_quote(cfg['task_name'])} /F | Out-Null;"
        "Write-Output 'removed'"
    )
    code, out = scheduler._run_ps(script)
    if "removed" not in out:
        raise RuntimeError(f"schtasks /Delete failed ({code}):\n{out}")
    return True


def status(cfg: dict | None = None) -> dict:
    import scheduler

    cfg = cfg or load()
    name = cfg["task_name"]
    script = (
        "$ErrorActionPreference='Stop';"
        f"$t = Get-ScheduledTask -TaskName {_ps_quote(name)};"
        f"$i = Get-ScheduledTaskInfo -TaskName {_ps_quote(name)};"
        "@{installed=$true; state=$t.State; last=$i.LastRunTime;"
        "next=$i.NextRunTime; result=$i.LastTaskResult} | ConvertTo-Json -Compress"
    )
    code, out = scheduler._run_ps(script)
    try:
        data = json.loads(out.strip() or "{}")
        data["installed"] = bool(data.get("installed"))
        return data
    except Exception:
        return {"installed": False, "error": out.strip()[-500:]}
