import json
import logging
import threading
import time

from . import flow, media
from .db import db, path, check, one, project, transition, recover, merge_receipt, credit_value, dump
from .processes import ChildCancelled, diagnostics, run_child

STOP = threading.Event()
PROGRESS_LOCK = threading.Lock()
PROGRESS = {}
LOG = logging.getLogger(__name__)
MAX_HEARTBEAT_AGE = 90


def heartbeat(phase, error=None):
    with PROGRESS_LOCK:
        PROGRESS.update(phase=phase, monotonic=time.monotonic(),
                        heartbeat_at=time.time(), error=error)


def health(thread):
    with PROGRESS_LOCK:
        data = PROGRESS.copy()
    age = time.monotonic() - data.pop("monotonic") if "monotonic" in data else None
    alive = bool(thread and thread.is_alive() and not STOP.is_set())
    return dict(**data, alive=alive, heartbeat_age=age,
                healthy=alive and age is not None and age < MAX_HEARTBEAT_AGE and not data.get("error"))


def status(jid):
    with db() as c:
        return one(c, "SELECT state FROM jobs WHERE id=?", jid)["state"]


def select_download(folder, kind):
    files = [
        file for file in folder.rglob("*")
        if file.suffix.lower() in media.SUFFIXES[kind]
        and file.is_file() and file.resolve().is_relative_to(folder)
    ]
    check(len(files) == 1, "未找到唯一下载文件")
    return files[0].resolve()


def record_cli_response(jid, response):
    """Store minimal provider evidence before touching the downloaded file."""
    reply = {} if response.truncated else flow.decode(response.stdout)
    media_id = flow.first(reply, ("media_id", "mediaId"),
                         lambda v: isinstance(v, str) and flow.SAFE.fullmatch(v))
    quoted = flow.first(reply, ("credits_quoted", "quoted_credits"),
                        lambda v: credit_value(v) is not None)
    charged = flow.first(reply, ("credits_charged", "charged_credits"),
                         lambda v: credit_value(v) is not None)
    state_values = {value.strip().lower() for value in flow.items(reply, ("charged", "status", "state"))
                    if isinstance(value, str)}
    uncertain = any(flow.items(reply, ("error",))) or bool(state_values & {
        "maybe", "unconfirmed", "failed", "pending", "queued", "running",
        "processing", "in_progress", "cancelled", "error",
    })
    if response.exit_code:
        outcome = "cli_exit"
    elif not isinstance(reply, (dict, list)) or not reply:
        outcome = "invalid_response"
    elif uncertain or not (media_id or state_values & {"completed", "succeeded", "success"}):
        outcome = "unconfirmed"
    else:
        outcome = "completed"
    with db(True) as c:
        merge_receipt(c, jid, dict(outcome=outcome, exit_code=response.exit_code,
                                  media_id=media_id, quoted=quoted, charged=charged,
                                  diagnostics=diagnostics(response)))
    check(outcome == "completed", {
        "cli_exit": "CLI 返回错误，生成与费用待核对",
        "invalid_response": "CLI 没有返回可识别的 JSON，生成与费用待核对",
        "unconfirmed": "CLI 返回的生成结果未确认",
        "completed": "",
    }[outcome])


def register_download(c, pid, jid, kind, payload, file):
    typ = "video" if kind in {"flow_video", "mock"} else ("export" if kind == "export" else "image")
    aid = media.register(c, pid, file, kind + " · " + payload.get("code", jid[:8]),
                         typ, payload.get("shot"), jid)
    if kind == "extract" and payload.get("source_take"):
        row = one(c, "SELECT meta FROM assets WHERE id=?", aid)
        meta = json.loads(row["meta"])
        meta["source_take"] = payload["source_take"]
        c.execute("UPDATE assets SET meta=? WHERE id=?", (dump(meta), aid))
    return aid


def recoverable_job(c, pid, jid):
    row = one(c, "SELECT * FROM jobs WHERE id=? AND pid=?", jid, pid)
    check(row["state"] == "needs_reconcile" and row["kind"] in {"flow_video", "flow_image"},
          "此任务没有待恢复的 Flow 素材")
    receipt = json.loads(row["result"])
    check(receipt.get("outcome") == "completed"
          or receipt.get("remote_check", {}).get("status") == "generated",
          "没有已保存的完成凭证，请在 Flow 核对")
    kind = row["kind"]
    payload = json.loads(row["payload"])
    nodes = project(c, pid)["doc"]["nodes"]
    check(any(node["id"] == payload.get("shot") and node["type"] == "shot" for node in nodes),
          "任务原镜头已移除，请手动导入素材")
    return kind, payload


def recover_download(c, pid, jid, file=None):
    kind, payload = recoverable_job(c, pid, jid)
    if file is None:
        file = select_download(path(pid, "jobs", jid), "video" if kind == "flow_video" else "image")
    aid = register_download(c, pid, jid, kind, payload, file)
    transition(c, jid, "succeeded", "已登记恢复素材；费用单独核对", {"asset": aid})
    return aid


def work():
    with db(True) as c:
        row = c.execute("SELECT * FROM jobs WHERE state='queued' ORDER BY created LIMIT 1").fetchone()
        if not row:
            return False
        jid, pid, kind = row["id"], row["pid"], row["kind"]
        payload = json.loads(row["payload"])
        real = kind.startswith("flow_")
        transition(c, jid, "checking" if real else "running")

    started = False
    result = {}

    def mark_started():
        nonlocal started
        started = True
        if real:
            with db(True) as c:
                merge_receipt(c, jid, {"provider_started_at": time.time()})

    def run(args):
        check(not STOP.is_set() and status(jid) == "running", "任务中止")
        response = run_child(args, cwd=folder, timeout=1800,
                             cancelled=lambda: STOP.is_set() or status(jid) == "stopping",
                             tick=lambda: heartbeat("running"), started=mark_started)
        if real:
            record_cli_response(jid, response)
        else:
            result.update(exit_code=response.exit_code, diagnostics=diagnostics(response))
            check(response.exit_code == 0, "本地处理失败，请检查素材和 FFmpeg 配置")

    try:
        folder = path(pid, "jobs", jid)
        folder.mkdir(parents=True, exist_ok=False)
        if real:
            with flow.claim_cli():
                data = flow.inspect_cli(tick=lambda: heartbeat("checking"))
                with db(True) as c:
                    check(one(c, "SELECT state FROM jobs WHERE id=?", jid)["state"] == "checking", "任务中止")
                    check(project(c, pid)["rev"] == payload["rev"], "项目已修改，请重新确认")
                    mode = flow.gate(c, pid, payload, data, jid)
                    args = flow.command(payload, mode, folder)
                    transition(c, jid, "running")
                run(args)
                file = select_download(folder, "video" if kind == "flow_video" else "image")
        elif kind == "mock":
            file = folder / "mock.mp4"
            media.mock(payload, file, run)
        elif kind == "extract":
            file = folder / "frame.png"
            run(media.ff("-ss", payload["at"], "-i", path(payload["path"]), "-frames:v", 1, file))
        elif kind == "export":
            file = media.render(pid, payload, folder, run)
        else:
            raise ValueError("未知任务")
        heartbeat("registering")
        with db(True) as c:
            check(one(c, "SELECT state FROM jobs WHERE id=?", jid)["state"] == "running", "任务中止")
            result["asset"] = register_download(c, pid, jid, kind, payload, file)
            transition(c, jid, "succeeded", result=result)
    except Exception as exc:
        with db(True) as c:
            stopping = one(c, "SELECT state FROM jobs WHERE id=?", jid)["state"] == "stopping"
            if type(exc) in (ValueError, TimeoutError):
                reason = str(exc)
            elif isinstance(exc, ChildCancelled):
                reason = "任务已取消"
            else:
                reason = type(exc).__name__
            outcome = "needs_reconcile" if real and started else ("cancelled" if stopping else "failed")
            transition(c, jid, outcome, reason[:180], result)
    return True


def loop():
    recover_pending = False
    heartbeat("starting")
    while not STOP.is_set():
        try:
            if recover_pending:
                recover(startup=False)
                recover_pending = False
            heartbeat("polling")
            if not work():
                heartbeat("idle")
                STOP.wait(0.45)
        except Exception as exc:
            # Avoid emitting raw provider paths, arguments or process output.
            LOG.error("Worker cycle failed (%s)", type(exc).__name__)
            heartbeat("retrying", error=type(exc).__name__)
            recover_pending = True
            STOP.wait(1)
    heartbeat("stopped")
