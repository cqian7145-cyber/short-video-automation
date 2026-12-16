import json
import os
import time
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, HTTPException, UploadFile
from fastapi.responses import JSONResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware
from pydantic import BaseModel, Field
from typing import Literal
from .db import (
    BASE, db, init, recover, check, dump, uid, event, project, asset, queue,
    reserved, one, path, transition, settle, release_unsubmitted, apply_remote_observation,
    PENDING_STATES, PENDING_PLACEHOLDERS,
)
from . import flow, media, worker
from .schema import Film, validate, ID
from .canvas import EDGE_RULES, REVERSIBLE, creative_inputs, input_signature

TOOLS = {}


@asynccontextmanager
async def lifespan(app):
    path().mkdir(parents=True, exist_ok=True)
    lock = path("worker.lock").open("a+b")
    try:
        import sys
        if sys.platform=="win32":
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        init()
        recover()
        TOOLS.update(ffmpeg=media.available(media.FF),ffprobe=media.available(media.PROBE))
        worker.STOP.clear()
        thread = threading.Thread(target=worker.loop,daemon=True)
        app.state.worker_thread = thread
        thread.start()
        threading.Thread(target=warm_flow_status, daemon=True).start()
        try:
            yield
        finally:
            worker.STOP.set()
            thread.join()
    finally:
        lock.close()


def warm_flow_status():
    try:
        flow.refresh()
    except (ValueError, OSError):
        # Another workspace can own the CLI at startup. Settings can refresh later.
        pass


app = FastAPI(lifespan=lifespan,docs_url=None,redoc_url=None,openapi_url=None)
app.add_middleware(TrustedHostMiddleware,allowed_hosts=["127.0.0.1","localhost","testserver"])


@app.middleware("http")
async def guard(request:Request,call_next):
    if request.method not in ("GET","HEAD"):
        port = os.getenv("STUDIO_PORT", "8000")
        local_origin = f"http://127.0.0.1:{port}"
        if request.headers.get("origin") != local_origin or request.headers.get("x-studio") != "1":
            return JSONResponse({"detail":"仅允许工作台本地写入"},403)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"]="nosniff"
    response.headers["Content-Security-Policy"]="default-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; object-src 'none'"
    return response


@app.exception_handler(ValueError)
async def invalid(req,exc):
    return JSONResponse({"detail":str(exc)},400)


@app.get("/api/system")
def system(request: Request):
    progress = worker.health(getattr(request.app.state, "worker_thread", None))
    with db() as c:
        counts = {row["state"]: row["count"] for row in
                  c.execute("SELECT state,COUNT(*) AS count FROM jobs GROUP BY state")}
    return dict(**TOOLS, flow=flow.CACHE, root=str(path()),
                worker=progress["healthy"], worker_status=progress, queue=counts,
                checkout=str(BASE.parent), canvas_rules=EDGE_RULES, canvas_reversible=sorted(REVERSIBLE),
                instance=os.getenv("STUDIO_INSTANCE_ID"), pid=os.getpid())


@app.post("/api/refresh")
def refresh():
    check(not flow.LOCK.locked(),"CLI 正忙")
    return flow.refresh()


@app.get("/api/projects")
def projects():
    with db() as c:
        return [dict(id=r["id"],title=json.loads(r["doc"])["title"],rev=r["rev"])
                for r in c.execute("SELECT * FROM projects ORDER BY updated DESC")]


@app.post("/api/projects")
def create(f:Film):
    pid = uid()
    with db(True) as c:
        validate(c,pid,f)
        c.execute("INSERT INTO projects VALUES(?,1,?,?)",(pid,f.model_dump_json(),time.time()))
        event(c,pid,"创建项目",f.title)
    return {"id":pid}


@app.get("/api/p/{pid}")
def read(pid: ID):
    with db() as c:
        return project(c,pid)


@app.put("/api/p/{pid}")
def save(pid: ID,rev:int,f:Film):
    with db(True) as c:
        old = project(c,pid)
        if rev!=old["rev"]:
            raise HTTPException(409,"另一窗口已更新，请先备份当前项目 JSON，再刷新")
        validate(c,pid,f)
        shots = {n.id for n in f.nodes if n.type=="shot"}
        for r in c.execute("SELECT DISTINCT shot FROM assets WHERE pid=? AND shot IS NOT NULL",(pid,)):
            check(r[0] in shots,"含素材的镜头受保护，请保留镜头")
        for r in c.execute(f"SELECT payload FROM jobs WHERE pid=? AND state IN ({PENDING_PLACEHOLDERS})",
                           (pid, *PENDING_STATES)):
            sid = json.loads(r[0]).get("shot")
            check(not sid or sid in shots,"任务关联的镜头不能移除")
        c.execute("UPDATE projects SET rev=rev+1,doc=?,updated=? WHERE id=?",(f.model_dump_json(),time.time(),pid))
        event(c,pid,"保存版本",str(rev+1))
        if old["doc"]["approvals"]!=f.approvals:
            event(c,pid,"关键帧审核",dump(f.approvals))
        previous = {n["id"]:n for n in old["doc"]["nodes"]}
        for n in f.nodes:
            if n.type=="shot" and previous.get(n.id,{}).get("selected")!=n.selected:
                event(c,pid,"选片",n.code+" "+str(n.selected))
    return {"rev":rev+1}


@app.get("/api/p/{pid}/activity")
def activity(pid: ID):
    with db() as c:
        assets,jobs = [],[]
        for r in c.execute("SELECT * FROM assets WHERE pid=? ORDER BY created DESC",(pid,)):
            assets.append({**dict(r),"meta":json.loads(r["meta"]),"missing":not path(r["path"]).is_file()})
        ledger = {row["job_id"]: dict(row) for row in c.execute(
            """SELECT l.* FROM credit_ledger l JOIN jobs j ON j.id=l.job_id WHERE j.pid=?""", (pid,)
        )}
        document = project(c, pid)["doc"]
        current_signatures = {}
        for r in c.execute("SELECT * FROM jobs WHERE pid=? ORDER BY created DESC",(pid,)):
            payload = json.loads(r["payload"])
            signature = payload.get("input_signature")
            is_stale = None
            if r["state"] == "succeeded" and signature:
                shot_id = payload["shot"]
                if shot_id not in current_signatures:
                    try:
                        shot, context, links = creative_inputs(document, shot_id)
                        current_signatures[shot_id] = input_signature(document, shot, context, links)
                    except ValueError:
                        current_signatures[shot_id] = None
                is_stale = signature != current_signatures[shot_id]
            jobs.append({**dict(r),"payload":payload, "input_stale":is_stale,
                         "result":json.loads(r["result"]),"billing":ledger.get(r["id"])})
        return dict(assets=assets,jobs=jobs,reserved=reserved(c,pid),events=[dict(x) for x in
            c.execute("SELECT * FROM events WHERE pid=? ORDER BY ts DESC LIMIT 80",(pid,))])


@app.get("/api/p/{pid}/file/{aid}")
def file(pid:ID,aid:ID,extra:Literal["cover.jpg","export-manifest.json","captions.srt"]|None=None):
    with db() as c:
        a = asset(c,pid,aid)
    f = path(a["path"])
    if extra:
        check(a["kind"]=="export","无导出记录")
        f = path(f.parent,extra)
    check(f.is_file(),"附件不存在")
    return FileResponse(f)


@app.post("/api/p/{pid}/upload")
def upload(pid: ID,file:UploadFile,shot:ID|None=None):
    name = (file.filename or "upload")[:200]
    ext = "."+name.rsplit(".",1)[-1].lower()
    kind = next((k for k,v in media.SUFFIXES.items() if ext in v),None)
    check(kind,"格式不支持")
    with db() as c:
        doc = project(c,pid)["doc"]
        if kind=="video":
            check(any(n["id"]==shot and n["type"]=="shot" for n in doc["nodes"]),"先选取目标镜头")
    dest = path(pid,"source",uid()+ext)
    dest.parent.mkdir(parents=True,exist_ok=True)
    try:
        with dest.open("xb") as fp:
            while chunk:=file.file.read(1024*1024):
                check(fp.tell()+len(chunk)<=1024**3,"单文件限制 1 GiB")
                fp.write(chunk)
        with db(True) as c:
            if kind=="video":
                current = project(c,pid)["doc"]
                check(any(n["id"]==shot and n["type"]=="shot" for n in current["nodes"]), "目标镜头已变更")
            aid = media.register(c,pid,dest,name,kind,shot if kind=="video" else None)
            event(c,pid,"导入素材",aid)
        return {"id":aid}
    except Exception:
        dest.unlink(missing_ok=True)
        raise


class Task(BaseModel):
    kind: Literal["mock","extract","export","t2i","t2v","i2v"]
    shot: ID|None = None
    aid: ID|None = None
    at: float = Field(0,ge=0,le=86400)
    preset: Literal["横屏","竖屏","静音","朗诵","母版","代理"] = "静音"
    rev: int


@app.post("/api/p/{pid}/plan")
def plan(pid:ID,t:Task,request:Request):
    check(worker.health(getattr(request.app.state, "worker_thread", None))["healthy"], "后台任务线程未就绪")
    real = t.kind in ("t2i","t2v","i2v")
    if real:
        check(flow.ENABLED and not flow.LOCK.locked(),"Flow 未启用或正忙")
        data = flow.refresh()
    check(TOOLS.get("ffprobe"),"请配置 FFprobe")
    if not real:
        check(TOOLS.get("ffmpeg"),"请配置 FFmpeg")
    with db(True) as c:
        row = project(c,pid)
        check(row["rev"]==t.rev,"请刷新项目后重新提交")
        f = row["doc"]
        if t.kind=="export":
            check(f["cut"]["clips"],"时间线为空")
            validate(c,pid,Film.model_validate(f))
            return queue(c,pid,"export",dict(cut=f["cut"],preset=t.preset,fps=f["fps"],rev=t.rev,
                height=360 if t.preset=="代理" else 1080 if t.preset=="母版" else f["resolution"],
                aspect={"横屏":"16:9","竖屏":"9:16"}.get(t.preset,f["aspect"]),
                silent=t.preset=="静音",crf=16 if t.preset=="母版" else 21))
        if t.kind=="extract":
            a = asset(c,pid,t.aid,"video")
            check(t.at<a["meta"]["duration"],"时间超出素材")
            return queue(c,pid,"extract",dict(shot=a["shot"],at=t.at,path=a["path"]))
        p = flow.snapshot(c,pid,f,t.shot,t.kind)
        if not real:
            s = next(n for n in f["nodes"] if n["id"]==t.shot)
            if s["frame"]:
                p["frames"]=[{"id":s["frame"],"path":asset(c,pid,s["frame"],"image")["path"]}]
            p.update(cap=0,model="Mock")
            return queue(c,pid,"mock",p)
        flow.gate(c,pid,p,data)
        p.update(balance=data["balance"], version=data["version"], rev=t.rev,
                 contract=flow.capability_snapshot(p, data))
        ticket = uid()
        c.execute("DELETE FROM tickets WHERE expires<? OR pid=?",(time.time(),pid))
        c.execute("INSERT INTO tickets VALUES(?,?,?,?,?)",(ticket,pid,t.rev,dump(p),time.time()+120))
        return dict(ticket=ticket,preview=p)


@app.post("/api/p/{pid}/confirm/{ticket}")
def confirm(pid:ID,ticket:ID,request:Request,accept:bool=False):
    check(accept,"未确认")
    check(worker.health(getattr(request.app.state, "worker_thread", None))["healthy"], "后台任务线程未就绪")
    with db(True) as c:
        t = one(c,"SELECT * FROM tickets WHERE pid=? AND id=?",pid,ticket)
        check(t["expires"]>time.time() and project(c,pid)["rev"]==t["rev"],"请求已过期或发生修改")
        p = json.loads(t["payload"])
        flow.gate(c,pid,p,flow.CACHE)
        c.execute("DELETE FROM tickets WHERE id=?",(ticket,))
        event(c,pid,"人工确认",ticket)
        return queue(c,pid,"flow_image" if p["mode"]=="t2i" else "flow_video",p,ticket)


class Settlement(BaseModel):
    charged: int = Field(ge=0, le=1_000_000, strict=True)
    note: str = Field(min_length=1, max_length=200)


@app.post("/api/p/{pid}/jobs/{jid}/settlement")
def settle_job(pid: ID, jid: ID, entry: Settlement):
    note = entry.note.strip()
    check(note, "请填写账单核对依据")
    with db(True) as c:
        one(c, "SELECT id FROM jobs WHERE pid=? AND id=?", pid, jid)
        settle(c, jid, entry.charged, note)
    return {"ok": True}


@app.post("/api/p/{pid}/jobs/{jid}/check-remote")
def check_job_status(pid: ID, jid: ID):
    with db() as c:
        job = one(c, "SELECT kind,state,payload,result FROM jobs WHERE pid=? AND id=?", pid, jid)
    check(job["kind"] in {"flow_video", "flow_image"} and job["state"] in {
        "needs_reconcile", "awaiting_asset", "failed", "succeeded"
    }, "此任务无需核对 Flow 媒体")
    media_id = json.loads(job["result"]).get("media_id")
    provider = flow.check_media_status(media_id, json.loads(job["payload"]).get("profile"))
    with db(True) as c:
        return apply_remote_observation(c, jid, media_id, provider)


@app.post("/api/p/{pid}/jobs/{jid}/recover-local")
def recover_job_asset(pid: ID, jid: ID):
    with db(True) as c:
        return {"asset": worker.recover_download(c, pid, jid)}


@app.post("/api/p/{pid}/jobs/{jid}/{action}")
def control(pid:ID,jid:ID,action:Literal["cancel","clear","account"]):
    with db(True) as c:
        s = one(c,"SELECT state FROM jobs WHERE pid=? AND id=?",pid,jid)["state"]
        if action=="cancel":
            check(s in ("queued","running","checking"),"任务已结束")
            transition(c, jid, "cancelled" if s == "queued" else "stopping")
            if s == "queued":
                release_unsubmitted(c, jid)
        elif action == "clear":
            # Legacy frontend shortcut for recording zero. Execution remains unchanged.
            settle(c, jid, 0, "用户人工确认未扣费")
        else:
            raise HTTPException(409, "请使用账单结算入口。记账不会改变任务执行状态。")
    return {"ok":True}


if (BASE.parent/"dist").is_dir():
    app.mount("/",StaticFiles(directory=BASE.parent/"dist",html=True))
