"""Subprocess supervision with bounded diagnostics and descendant cleanup."""

import os
import signal
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

MAX_OUTPUT = 1024 * 1024
MAX_DIAGNOSTIC = 32 * 1024


@dataclass(frozen=True)
class ChildResult:
    exit_code: int
    stdout: str
    truncated: bool
    diagnostic: str | None = None


class ChildCancelled(Exception):
    pass


def stderr_category(raw):
    # Emit a fixed category, never arbitrary provider text, paths or credentials.
    text = raw.decode("utf8", "replace").lower()
    if not text.strip():
        return None
    if any(tag in text for tag in ("unauthorized", "not logged in", "login required")):
        return "authentication"
    if any(tag in text for tag in ("insufficient credit", "credit cap", "quota exceeded")):
        return "quota_or_cap"
    if any(tag in text for tag in ("unrecognized argument", "unknown option", "no such option")):
        return "cli_arguments"
    if any(tag in text for tag in ("connection refused", "network error", "connection timed out")):
        return "connection"
    return "stderr_present"


def stop_group(proc):
    # A CLI can exit before its children. The group ID remains usable while they exist.
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    proc.wait(timeout=5)


def run_child(args, *, timeout, cwd=None, cancelled=lambda: False, tick=lambda: None,
              started=lambda: None):
    with tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stderr:
        if os.name == "nt":
            from .windows_job import WindowsJob
            job = WindowsJob()
            proc = None
            try:
                # Use the real interpreter, bypassing a venv launcher that could create
                # a child before the OS job is assigned.
                launcher = Path(sys.base_prefix) / "python.exe"
                gate = Path(__file__).with_name("process_entry.py")
                proc = subprocess.Popen([str(launcher), str(gate), *args], cwd=cwd,
                                        stdin=subprocess.PIPE, stdout=stdout, stderr=stderr,
                                        creationflags=subprocess.CREATE_NO_WINDOW)
                job.attach(proc.pid)
                started()
                proc.stdin.write(b"1")
                proc.stdin.close()
                code = wait_for_child(proc, timeout, cancelled, tick)
            finally:
                job.close()
                if proc is not None:
                    if not proc.stdin.closed:
                        proc.stdin.close()
                    if proc.poll() is None:
                        proc.kill()
                    proc.wait(timeout=5)
        else:
            proc = subprocess.Popen(args, cwd=cwd, stdin=subprocess.DEVNULL, stdout=stdout,
                                    stderr=stderr, start_new_session=True)
            try:
                started()
                code = wait_for_child(proc, timeout, cancelled, tick)
            finally:
                stop_group(proc)
        stdout.seek(0)
        stderr.seek(0)
        raw = stdout.read(MAX_OUTPUT + 1)
        diagnostic = stderr_category(stderr.read(MAX_DIAGNOSTIC))
        return ChildResult(code, raw[:MAX_OUTPUT].decode("utf8", "replace"),
                           len(raw) > MAX_OUTPUT, diagnostic)


def wait_for_child(proc, timeout, cancelled, tick):
    deadline = time.monotonic() + timeout
    while proc.poll() is None:
        tick()
        if cancelled():
            raise ChildCancelled()
        if time.monotonic() >= deadline:
            raise TimeoutError("CLI 超时")
        try:
            return proc.wait(timeout=0.35)
        except subprocess.TimeoutExpired:
            continue
    return proc.returncode
