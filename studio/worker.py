import json
import subprocess
import threading
import time

from . import flow, media
from .db import db, path, check, one, dump, event, project

STOP = threading.Event()


def status(jid):
    with db() as c:
        return one(c,"SELECT state FROM jobs WHERE id=?",jid)["state"]


def finish(c,jid,state,note="",result=None):
    job = one(c,"SELECT pid,state FROM jobs WHERE id=?",jid)
    c.execute("UPDATE jobs SET state=?,note=?,result=?,updated=? WHERE id=?",
              (state,note,dump(result or {}),time.time(),jid))
    event(c,job["pid"],state,jid)


def work():
    with db(True) as c:
        row = c.execute("SELECT * FROM jobs WHERE state='queued' ORDER BY created LIMIT 1").fetchone()
        if not row:
            return False
        jid,pid,kind = row["id"],row["pid"],row["kind"]
        p = json.loads(row["payload"])
        real = kind.startswith("flow_")
        finish(c,jid,"checking" if real else "running")
    submitted = False
    result = {}
    def run(args):
        check(not STOP.is_set() and status(jid)=="running","任务中止")
        with subprocess.Popen(args,cwd=folder,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE) as proc:
            end = time.monotonic()+1800
            while True:
                try:
                    out,err = proc.communicate(timeout=0.5)
                    break
                except subprocess.TimeoutExpired:
                    if STOP.is_set() or status(jid)=="stopping" or time.monotonic()>end:
                        proc.kill()
                        proc.communicate()
                        raise ValueError("超时或取消")
            result["exit_code"] = proc.returncode
            if real:
                reply = flow.decode(out.decode("utf8","replace"))
                result["media_id"] = flow.first(reply,("media_id","mediaId"),
                    lambda v:isinstance(v,str) and flow.SAFE.fullmatch(v))
                result["quoted"] = flow.first(reply,("credits_quoted","quoted_credits"),lambda v:type(v)is int)
                result["charged"] = flow.first(reply,("credits_charged","charged_credits"),lambda v:type(v)is int)
                check(not any(flow.items(reply,("error",))) and not any(
                    v in ("maybe","unconfirmed","failed","pending") for v in
                    flow.items(reply,("charged","status","state"))),"提交结果待核对")
            check(proc.returncode==0,"命令失败，请检查配置、素材格式和本地工具版本")
    try:
        folder = path(pid,"jobs",jid)
        folder.mkdir(parents=True,exist_ok=False)
        shot = p.get("shot")
        if real:
            with flow.LOCK:
                data = flow.inspect_cli()
                with db(True) as c:
                    check(one(c,"SELECT state FROM jobs WHERE id=?",jid)["state"]=="checking","任务中止")
                    check(project(c,pid)["rev"]==p["rev"],"项目已修改，请重新确认")
                    mode = flow.gate(c,pid,p,data,jid)
                    args = flow.command(p,mode,folder)
                    finish(c,jid,"running")
                submitted = True
                run(args)
                typ = "video" if kind=="flow_video" else "image"
                files = [f for f in folder.rglob("*") if f.suffix.lower() in media.SUFFIXES[typ]]
                check(len(files)==1,"未找到唯一下载文件")
                file = files[0]
        elif kind=="mock":
            typ,file = "video",folder/"mock.mp4"
            media.mock(p,file,run)
        elif kind=="extract":
            typ,file = "image",folder/"frame.png"
            run(media.ff("-ss",p["at"],"-i",path(p["path"]),"-frames:v",1,file))
        elif kind=="export":
            typ,file = "export",media.render(pid,p,folder,run)
        else:
            raise ValueError("未知任务")
        with db(True) as c:
            check(one(c,"SELECT state FROM jobs WHERE id=?",jid)["state"]=="running","任务中止")
            result["asset"] = media.register(c,pid,file,kind+" · "+p.get("code",jid[:8]),typ,shot,jid)
            finish(c,jid,"succeeded",result=result)
    except Exception as exc:
        with db(True) as c:
            stopping = one(c,"SELECT state FROM jobs WHERE id=?",jid)["state"]=="stopping"
            reason = str(exc) if type(exc) is ValueError else type(exc).__name__
            finish(c,jid,"needs_reconcile" if submitted else ("cancelled" if stopping else "failed"),
                   reason[:180],result)
    return True


def loop():
    while not STOP.is_set():
        if not work():
            STOP.wait(0.45)
