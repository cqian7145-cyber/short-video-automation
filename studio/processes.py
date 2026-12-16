"""Bounded subprocess execution for Studio's local media and provider tools."""

import os
import signal
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

MAX_OUTPUT = 1024 * 1024


@dataclass(frozen=True)
class ChildResult:
    exit_code: int
    stdout: str
    truncated: bool


class ChildCancelled(Exception):
    pass


def stop_child_tree(proc):
    if proc.poll() is not None:
        return
    if os.name == "nt":
        tool = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "taskkill.exe"
        try:
            subprocess.run([str(tool), "/PID", str(proc.pid), "/T", "/F"],
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=5,
                           creationflags=subprocess.CREATE_NO_WINDOW)
        except (OSError, subprocess.TimeoutExpired):
            pass
        if proc.poll() is None:
            proc.kill()
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    proc.wait(timeout=5)


def run_child(args, *, timeout, cwd=None, cancelled=lambda: False, tick=lambda: None,
              started=lambda: None):
    flags = ({"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt"
             else {"start_new_session": True})
    # Temporary files avoid a pipe held open by a descendant keeping this Worker stuck.
    with tempfile.TemporaryFile() as stdout:
        proc = subprocess.Popen(args, cwd=cwd, stdin=subprocess.DEVNULL, stdout=stdout,
                                stderr=subprocess.DEVNULL, **flags)
        try:
            started()
            deadline = time.monotonic() + timeout
            while proc.poll() is None:
                tick()
                if cancelled():
                    raise ChildCancelled()
                if time.monotonic() >= deadline:
                    raise TimeoutError("CLI 超时")
                try:
                    proc.wait(timeout=0.35)
                except subprocess.TimeoutExpired:
                    continue
            stdout.seek(0)
            raw = stdout.read(MAX_OUTPUT + 1)
            return ChildResult(proc.returncode, raw[:MAX_OUTPUT].decode("utf8", "replace"),
                               len(raw) > MAX_OUTPUT)
        finally:
            stop_child_tree(proc)
