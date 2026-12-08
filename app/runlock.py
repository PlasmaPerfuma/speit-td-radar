# -*- coding: utf-8 -*-
"""Cross-process lock for poll/scan jobs.

Windows Task Scheduler only sees ``wscript.exe``; when the VBS launches the
real poll asynchronously the task is marked finished immediately.  The next
five-minute trigger can then start a second poll while the first one is still
generating PDFs, so both processes process the same Canvas file and send the
same notification twice.  This lock makes the second process exit early.
"""
from __future__ import annotations

import os
import time
from pathlib import Path

import paths


class RunLock:
    def __init__(self, name: str) -> None:
        self.path = paths.DATA_DIR / f"{name}.lock"
        self._fh = None

    def acquire(self) -> bool:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.touch(exist_ok=True)
        self._fh = self.path.open("r+b")
        if self._fh.seek(0, os.SEEK_END) == 0:
            self._fh.write(b"0")
            self._fh.flush()
        self._fh.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self._fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self._fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self._fh.close()
            self._fh = None
            return False
        self._fh.seek(0)
        self._fh.truncate()
        self._fh.write(f"{os.getpid()} {time.strftime('%Y-%m-%d %H:%M:%S')}\n".encode("ascii"))
        self._fh.flush()
        return True

    def release(self) -> None:
        if self._fh is None:
            return
        try:
            self._fh.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self._fh.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(self._fh.fileno(), fcntl.LOCK_UN)
        finally:
            self._fh.close()
            self._fh = None

    def __enter__(self):
        if not self.acquire():
            raise RuntimeError(f"another job holds {self.path.name}")
        return self

    def __exit__(self, *exc):
        self.release()
        return False
