import json
import os
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from dotenv import load_dotenv

BASE = Path(__file__).resolve().parent
load_dotenv(BASE.parent / ".env")
ROOT = Path(os.getenv("STUDIO_ROOT", "~/FilmStudio/workspace")).expanduser().resolve()


def uid():
    return uuid.uuid4().hex


def dump(x):
    return json.dumps(x, ensure_ascii=False, allow_nan=False)


def check(condition, message):
    if not condition:
        raise ValueError(message)


def path(*parts):
    target = ROOT.joinpath(*parts).resolve()
    check(target.is_relative_to(ROOT), "路径越界")
    return target


@contextmanager
def db(write=False):
    conn = sqlite3.connect(path("studio.db"), timeout=12)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        if write:
            conn.execute("BEGIN IMMEDIATE")
        yield conn
        conn.commit()
    finally:
        conn.close()


PENDING_STATES = ("queued", "checking", "running", "stopping", "needs_reconcile", "awaiting_asset")
PENDING_PLACEHOLDERS = ",".join("?" for _ in PENDING_STATES)

JOB_TRANSITIONS = {
    "queued": {"checking", "running", "cancelled"},
    "checking": {"running", "stopping", "failed", "cancelled"},
    "running": {"stopping", "succeeded", "failed", "needs_reconcile"},
    "stopping": {"cancelled", "failed", "needs_reconcile"},
    "needs_reconcile": {"awaiting_asset", "succeeded", "failed"},
    "awaiting_asset": {"succeeded"},
}


def backup_before_upgrade(c, version):
    destination = path(f"studio.pre-v3-from-v{version}-{uid()}.sqlite3")
    partial = destination.with_suffix(".tmp")
    try:
        snapshot = sqlite3.connect(partial)
        try:
            c.backup(snapshot)
            check(snapshot.execute("PRAGMA quick_check").fetchone()[0] == "ok", "升级前数据库备份校验失败")
        finally:
            snapshot.close()
        partial.replace(destination)
    finally:
        partial.unlink(missing_ok=True)


def init():
    ROOT.mkdir(exist_ok=True, parents=True)
    with db() as c:
        c.execute("PRAGMA journal_mode=WAL")
        previous = c.execute("PRAGMA user_version").fetchone()[0]
        check(previous <= 3, "数据版本较新")
        if previous in (1, 2):
            backup_before_upgrade(c, previous)
    with db(True) as c:
        version = c.execute("PRAGMA user_version").fetchone()[0]
        check(version <= 3, "数据版本较新")
        if version == 0:
            # These schema files contain only plain DDL and the version PRAGMA.
            for statement in (BASE / "001.sql").read_text(encoding="utf8").split(";"):
                if statement.strip():
                    c.execute(statement)
            version = 1
        if version == 1:
            c.execute((BASE / "002_credit_ledger.sql").read_text(encoding="utf8"))
            for job in c.execute("SELECT id,state,payload,result FROM jobs WHERE kind='flow_video'"):
                payload = json.loads(job["payload"])
                receipt = json.loads(job["result"])
                cap = payload["cap"]
                state = job["state"]
                if state in {"failed", "cancelled", "cleared"}:
                    billing = "released"
                elif state in {"queued", "checking"}:
                    billing = "reserved"
                else:
                    billing = "unknown"
                c.execute(
                    """INSERT INTO credit_ledger
                       (job_id,cap,state,quoted,reported,updated) VALUES(?,?,?,?,?,?)""",
                    (job["id"], cap, billing, credit_value(receipt.get("quoted")),
                     credit_value(receipt.get("charged")), time.time()),
                )
            version = 2
        if version == 2:
            # Previous versions used billing acknowledgements as execution states.
            for job in c.execute("SELECT id,pid,state FROM jobs WHERE state IN ('accounted','cleared')").fetchall():
                merge_receipt(c, job["id"], {"legacy_execution_state": job["state"]})
                c.execute("UPDATE jobs SET state='needs_reconcile',note=?,updated=? WHERE id=?",
                          ("旧版账单已处理，远程执行结果待核对", time.time(), job["id"]))
                event(c, job["pid"], "迁移：重新核对执行状态", job["id"])
            # Older active jobs could still have a reserved ledger even when the CLI had started.
            c.execute("""UPDATE credit_ledger SET state='unknown',updated=?
                         WHERE state='reserved' AND job_id IN
                           (SELECT id FROM jobs WHERE state IN ('running','stopping','needs_reconcile'))""",
                      (time.time(),))
            c.execute("PRAGMA user_version=3")


def credit_value(value):
    if type(value) is int and 0 <= value <= 2**63 - 1:
        return value
    return None


def merge_receipt(c, jid, evidence):
    current = one(c, "SELECT result FROM jobs WHERE id=?", jid)
    result = json.loads(current["result"])
    result.update(evidence)
    c.execute("UPDATE jobs SET result=?,updated=? WHERE id=?", (dump(result), time.time(), jid))
    c.execute(
        """UPDATE credit_ledger SET quoted=COALESCE(?,quoted),
           reported=COALESCE(?,reported),updated=? WHERE job_id=?""",
        (credit_value(evidence.get("quoted")), credit_value(evidence.get("charged")), time.time(), jid),
    )
    return result


def transition(c, jid, state, note="", result=None):
    job = one(c, "SELECT pid,state FROM jobs WHERE id=?", jid)
    check(state in JOB_TRANSITIONS.get(job["state"], ()), "不允许该任务状态转换")
    if result is not None:
        merge_receipt(c, jid, result)
    c.execute("UPDATE jobs SET state=?,note=?,updated=? WHERE id=?", (state, note, time.time(), jid))
    event(c, job["pid"], state, jid)


def reserve_possible_charge(c, jid):
    c.execute("""UPDATE credit_ledger SET state='unknown',updated=?
                 WHERE job_id=? AND state='reserved'""", (time.time(), jid))


def release_unsubmitted(c, jid):
    # Call only when the local executor can prove no provider subprocess was started.
    c.execute("""UPDATE credit_ledger SET state='released',updated=?
                 WHERE job_id=? AND state IN ('reserved','unknown')""", (time.time(), jid))


def apply_remote_observation(c, jid, media_id, observation):
    job = one(c, "SELECT pid,state,result FROM jobs WHERE id=?", jid)
    result = json.loads(job["result"])
    check(result.get("media_id") == media_id, "任务媒体标识已改变，请重新核对")
    previous = result.get("remote_check")
    if previous and previous["checked_at"] > observation["checked_at"]:
        return previous
    merge_receipt(c, jid, {"remote_check": observation})
    event(c, job["pid"], "Flow 只读核对", jid)
    if job["state"] == "needs_reconcile":
        if observation["status"] == "failed":
            transition(c, jid, "failed", "Flow 已确认执行失败，费用按账本核对")
        elif observation["status"] == "generated":
            transition(c, jid, "awaiting_asset", "Flow 已生成，等待登记本地素材")
    return observation


def settle(c, jid, charged, note):
    amount = credit_value(charged)
    check(amount is not None, "请输入已核实的非负积分数")
    row = one(c, """SELECT l.state,j.pid,j.state AS job_state FROM credit_ledger l
                     JOIN jobs j ON j.id=l.job_id WHERE l.job_id=?""", jid)
    check(row["state"] == "unknown", "费用不在待结算状态")
    check(row["job_state"] in {"succeeded", "failed", "needs_reconcile", "awaiting_asset"},
          "任务尚未进入可结算状态")
    c.execute("""UPDATE credit_ledger SET state='settled', charged=?,
                 settlement_note=?, settled_at=?, updated=? WHERE job_id=?""",
              (amount, note, time.time(), time.time(), jid))
    event(c, row["pid"], "人工费用结算", jid)


def recover(startup=True):
    with db(True) as c:
        for job in c.execute("SELECT id,kind,state FROM jobs WHERE state IN ('queued','checking','running','stopping')").fetchall():
            real = job["kind"].startswith("flow_")
            state = job["state"]
            if state in {"running", "stopping"} and real:
                next_state = "needs_reconcile"
            elif state == "stopping" or (startup and real and state == "queued"):
                next_state = "cancelled"
            elif state in {"running", "checking"}:
                next_state = "failed"
            else:
                continue
            transition(c, job["id"], next_state, "服务中断，未自动重试")
            if next_state == "needs_reconcile":
                reserve_possible_charge(c, job["id"])
            else:
                release_unsubmitted(c, job["id"])
        if startup:
            c.execute("DELETE FROM tickets")


def one(c, sql, *args):
    row = c.execute(sql, args).fetchone()
    check(row, "记录不存在")
    return dict(row)


def project(c, pid):
    p = one(c, "SELECT * FROM projects WHERE id=?", pid)
    p["doc"] = json.loads(p["doc"])
    return p


def asset(c, pid, aid, kind=None, shot=None):
    a = one(c, "SELECT * FROM assets WHERE pid=? AND id=?", pid, aid)
    check(not kind or a["kind"] == kind, "素材类型不匹配")
    check(not shot or a["shot"] == shot, "素材与镜头不匹配")
    check(path(a["path"]).is_file(), "找不到素材，请恢复原文件或重新导入")
    a["meta"] = json.loads(a["meta"])
    return a


def event(c, pid, action, detail):
    c.execute("INSERT INTO events VALUES(?,?,?,?)", (pid, time.time(), action, detail))


def reserved(c, pid):
    # This value is the budget already committed, including manual settlements.
    return c.execute(
        """SELECT COALESCE(SUM(CASE l.state WHEN 'settled' THEN l.charged
                         WHEN 'released' THEN 0 ELSE l.cap END),0)
           FROM credit_ledger l JOIN jobs j ON j.id=l.job_id WHERE j.pid=?""", (pid,),
    ).fetchone()[0]


def queue(c, pid, kind, payload, jid=None):
    jid = jid or uid()
    now = time.time()
    c.execute("INSERT INTO jobs(id,pid,kind,state,payload,created,updated) VALUES(?,?,?,'queued',?,?,?)",
              (jid, pid, kind, dump(payload), now, now))
    if kind == "flow_video":
        cap = credit_value(payload.get("cap"))
        check(cap is not None, "缺少有效的积分上限")
        c.execute("INSERT INTO credit_ledger(job_id,cap,state,updated) VALUES(?,?,'reserved',?)",
                  (jid, cap, now))
    event(c, pid, kind, jid)
    return {"id": jid}
