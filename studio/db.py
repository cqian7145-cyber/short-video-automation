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


JOB_TRANSITIONS = {
    "queued": {"checking", "running", "cancelled"},
    "checking": {"running", "stopping", "failed", "cancelled"},
    "running": {"stopping", "succeeded", "failed", "needs_reconcile"},
    "stopping": {"cancelled", "failed", "needs_reconcile"},
    "needs_reconcile": {"resolved", "remote_failed", "succeeded"},
}


OPEN_JOB_STATES = "('queued','checking','running','stopping','needs_reconcile')"


def init():
    ROOT.mkdir(exist_ok=True, parents=True)
    with db() as c:
        c.execute("PRAGMA journal_mode=WAL")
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
            c.execute("PRAGMA user_version=2")
            version = 2
        if version == 2:
            from .schema import migrate_film

            for statement in (BASE / "003_reconciliation.sql").read_text(encoding="utf8").split(";"):
                if statement.strip():
                    c.execute(statement)
            for row in c.execute("SELECT id,doc FROM projects").fetchall():
                doc = json.loads(row["doc"])
                archived = migrate_film(doc)
                c.execute("UPDATE projects SET doc=? WHERE id=?", (dump(doc), row["id"]))
                if archived:
                    event(c, row["id"], "迁移归档不兼容的画布连线", str(archived))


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
           reported=COALESCE(?,reported),updated=? WHERE job_id=? AND unit='video_credits'""",
        (credit_value(evidence.get("quoted")), credit_value(evidence.get("charged")), time.time(), jid),
    )
    return result


def transition(c, jid, state, note="", result=None):
    job = one(c, "SELECT pid,state FROM jobs WHERE id=?", jid)
    check(state in JOB_TRANSITIONS.get(job["state"], ()), "不允许该任务状态转换")
    if result is not None:
        merge_receipt(c, jid, result)
    c.execute("UPDATE jobs SET state=?,note=?,updated=? WHERE id=?", (state, note, time.time(), jid))
    billing = {
        "cancelled": "released", "failed": "released",
        "needs_reconcile": "unknown", "succeeded": "unknown",
    }.get(state)
    if billing:
        c.execute("UPDATE credit_ledger SET state=?,updated=? WHERE job_id=? AND state!='settled'",
                  (billing, time.time(), jid))
    event(c, job["pid"], state, jid)


def settle(c, jid, charged, note):
    amount = credit_value(charged)
    check(amount is not None, "请输入已核实的非负积分数")
    row = one(c, """SELECT l.state,j.pid,j.state AS job_state FROM credit_ledger l
                     JOIN jobs j ON j.id=l.job_id WHERE l.job_id=?""", jid)
    check(row["state"] == "unknown", "费用不在待结算状态")
    check(row["job_state"] in {"succeeded", "needs_reconcile", "resolved", "remote_failed"},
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
           FROM credit_ledger l JOIN jobs j ON j.id=l.job_id
           WHERE j.pid=? AND l.unit='video_credits'""", (pid,),
    ).fetchone()[0]


def queue(c, pid, kind, payload, jid=None):
    jid = jid or uid()
    now = time.time()
    c.execute("INSERT INTO jobs(id,pid,kind,state,payload,created,updated) VALUES(?,?,?,'queued',?,?,?)",
              (jid, pid, kind, dump(payload), now, now))
    if kind in {"flow_video", "flow_image"}:
        video = kind == "flow_video"
        cap = credit_value(payload.get("cap")) if video else 1
        check(cap is not None, "缺少有效的积分上限")
        c.execute("""INSERT INTO credit_ledger(job_id,cap,state,updated,unit)
                     VALUES(?,?,'reserved',?,?)""",
                  (jid, cap, now, "video_credits" if video else "image_quota"))
    event(c, pid, kind, jid)
    return {"id": jid}
