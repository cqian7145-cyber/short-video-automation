"""Bounded subprocess execution for Studio's local media and provider tools."""

import os
import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass

MAX_OUTPUT = 1024 * 1024

# The wrapper waits until its Job Object is active before creating the real CLI.
WINDOWS_LAUNCH = """
import subprocess
import sys

if sys.stdin.buffer.read(1) != b"1":
    sys.exit(125)
sys.exit(subprocess.call(sys.argv[1:], stdin=subprocess.DEVNULL))
"""


@dataclass(frozen=True)
class ChildResult:
    exit_code: int
    stdout: str
    truncated: bool
    stderr: str = ""
    stderr_truncated: bool = False


class ChildCancelled(Exception):
    pass


class BoundedOutput:
    def __init__(self, stream):
        self.stream = stream
        self.data = bytearray()
        self.thread = threading.Thread(target=self.read, daemon=True)
        self.thread.start()

    def read(self):
        with self.stream:
            while chunk := self.stream.read(65536):
                self.data.extend(chunk[:MAX_OUTPUT + 1 - len(self.data)])

    def result(self):
        self.thread.join(timeout=2)
        return (bytes(self.data[:MAX_OUTPUT]).decode("utf8", "replace"),
                len(self.data) > MAX_OUTPUT or self.thread.is_alive())


def diagnostics(response):
    # Raw output stays in memory. Persist a fixed vocabulary so credential
    # formats, local paths, prompts and user data never make it into the log.
    markers = {
        "invalid_argument": ("invalid argument", "no such option", "invalid value"),
        "missing_file": ("no such file", "file not found"),
        "authentication": ("authentication", "unauthorized", "not logged in"),
        "quota": ("not enough credits", "insufficient credits", "quota exceeded"),
        "codec": ("unknown encoder", "decoder not found", "invalid data found"),
        "access": ("access is denied", "permission denied"),
        "timeout": ("timed out", "timeout"),
    }
    result = {}
    for name in ("stdout", "stderr"):
        raw = getattr(response, name)
        lowered = raw.lower()
        codes = [code for code, strings in markers.items() if any(value in lowered for value in strings)]
        result[name] = dict(present=bool(raw), categories=codes,
                            truncated=response.truncated if name == "stdout" else response.stderr_truncated)
    return result


def run_child(args, *, timeout, cwd=None, cancelled=lambda: False, tick=lambda: None,
              started=lambda: None):
    windows = os.name == "nt"
    flags = ({"creationflags": subprocess.CREATE_NO_WINDOW} if windows
             else {"start_new_session": True})
    launch = [sys._base_executable, "-I", "-S", "-c", WINDOWS_LAUNCH, *args] if windows else args
    proc = subprocess.Popen(launch, cwd=cwd, stdin=subprocess.PIPE if windows else subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, **flags)
    stdout, stderr = BoundedOutput(proc.stdout), BoundedOutput(proc.stderr)
    close_job = None
    try:
        if windows:
            from .windows_job import attach

            close_job = attach(proc.pid)
        started()
        if windows:
            with proc.stdin:
                proc.stdin.write(b"1")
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
    finally:
        if close_job:
            close_job()
        elif windows:
            proc.kill()
            proc.stdin.close()
        else:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        proc.wait(timeout=5)
        out, out_truncated = stdout.result()
        err, err_truncated = stderr.result()
    return ChildResult(proc.returncode, out, out_truncated, err, err_truncated)
