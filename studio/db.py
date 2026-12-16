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


def init():
    ROOT.mkdir(exist_ok=True, parents=True)
    with db() as c:
        c.execute("PRAGMA journal_mode=WAL")
        check(c.execute("PRAGMA user_version").fetchone()[0] <= 1, "数据版本较新")
        c.executescript((BASE / "001.sql").read_text(encoding="utf8"))


def recover():
    with db(True) as c:
        c.execute("""UPDATE jobs SET state=CASE
            WHEN kind LIKE 'flow_%' AND state IN ('running','stopping') THEN 'needs_reconcile'
            WHEN kind LIKE 'flow_%' OR state='stopping' THEN 'cancelled'
            ELSE 'failed' END, note='服务重启，未自动重试', updated=?
            WHERE state IN ('running','stopping','checking') OR
            (state='queued' AND kind LIKE 'flow_%')""", (time.time(),))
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
    return sum(json.loads(r[0])["cap"] for r in c.execute(
        """SELECT payload FROM jobs WHERE pid=? AND kind='flow_video'
        AND state NOT IN ('cancelled','failed','cleared')""", (pid,)))


def queue(c, pid, kind, payload, jid=None):
    jid = jid or uid()
    now = time.time()
    c.execute("INSERT INTO jobs(id,pid,kind,state,payload,created,updated) VALUES(?,?,?,'queued',?,?,?)",
              (jid, pid, kind, dump(payload), now, now))
    event(c, pid, kind, jid)
    return {"id": jid}
