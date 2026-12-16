"""Fail-closed adapter. Never return raw provider stdout or account data to the browser."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import threading
from contextlib import contextmanager
import time
from pathlib import Path

from .db import asset, check, path, reserved, PENDING_STATES, PENDING_PLACEHOLDERS
from .processes import run_child
from .capabilities import load_matching, combination_for
from .canvas import creative_inputs, input_signature

LOCK = threading.Lock()
LOCK_PATH = Path.home() / "FilmStudio" / ".flow-process.lock"
PROFILE = os.getenv("FLOW_PROFILE","").strip()
ENABLED = os.getenv("ALLOW_FLOW") == "1"
HOME = Path("D:/AI-Tools/gflow-cli")
BIN = os.getenv("GFLOW_BIN") or shutil.which("gflow-cli") or shutil.which("gflow") or next(
    (str(p) for folder in [HOME / ".venv/Scripts", HOME, Path.home()/".local/bin"]
     for name in ("gflow-cli.exe","gflow.exe") if (p:=folder/name).is_file()), None)
SAFE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._/-]{0,95}$")
CACHE = {"status":"检测中","models":[],"balance":None,"modes":[],"enabled":ENABLED}


@contextmanager
def claim_cli():
    """Serialize Flow CLI calls across workspaces belonging to this OS account."""
    check(LOCK.acquire(blocking=False), "Flow CLI 正在处理其他任务")
    try:
        LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
        with LOCK_PATH.open("a+b") as lock:
            lock.seek(0)
            try:
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                raise ValueError("此系统账户下已有工作台在使用 Flow CLI") from exc
            yield
    finally:
        LOCK.release()


def call(*args):
    try:
        result = run_child([BIN, *args], timeout=12)
        if result.exit_code == 0 and not result.truncated:
            return re.sub(r"\x1b\[[0-9;]*m", "", result.stdout)
    except (OSError, TimeoutError, subprocess.TimeoutExpired):
        pass
    return ""


def decode(raw):
    try:
        return json.loads(raw)
    except ValueError:
        return {}


def items(obj, keys):
    if isinstance(obj,dict):
        for k,v in obj.items():
            if k in keys:
                yield v
        for k in ("data","result","account","user","video","image","models","media","outputs"):
            yield from items(obj.get(k),keys)
    elif isinstance(obj,list):
        for v in obj:
            yield from items(v,keys)


def first(obj, keys, test):
    return next((v for v in items(obj,keys) if test(v)), None)


def has(help_text, flag):
    return bool(re.search(r"(?<![\w-])"+re.escape(flag)+r"(?![\w-])",help_text))


def inspect_cli(tick=lambda: None):
    global CACHE

    def probe(*args):
        tick()
        return call(*args)

    data = dict(status="未发现 CLI",models=[],balance=None,modes=[],enabled=ENABLED,
                profile=PROFILE or "CLI 默认",version=None,host=None,checked=time.time(),commands=[])
    if BIN:
        top = probe("--help")
        version = probe("--version")
        match = re.search(r"\d+\.\d+(?:\.\d+)?",version)
        data["version"] = match[0] if match else None
        if has(top,"--json"):
            probe("--help","--json")
        def read(*parts):
            h = probe(*parts,"--help")
            if not has(h,"--json"):
                return {}
            opts = ["--json"]
            if PROFILE and parts[0]!="models":
                if not has(h,"--profile"):
                    return {}
                opts += ["--profile",PROFILE]
            return decode(probe(*parts,*opts))
        auth = read("auth","status")
        credits = read("credits","user")
        models = read("models","list")
        ok = first(auth,("authenticated","logged_in","valid","signed_in","is_authenticated"),
                   lambda x: type(x) is bool)
        data["status"] = "已认证" if ok else ("未登录" if ok is False else "认证待核实")
        data["host"] = first(auth,("host","flow_host"),lambda x:x in ("flow.google.com","labs.google"))
        data["balance"] = first(credits,("credits","balance","remaining","availableCredits",
            "remaining_credits","credits_remaining","available_credits"),lambda x:type(x) is int and x>=0)
        data["models"] = sorted(set(v for v in items(models,("alias","id","key","model","name"))
                                    if isinstance(v,str) and SAFE.fullmatch(v)))
        for family in ("image","video","movie","character"):
            if family in top and probe(family,"--help"):
                data["commands"].append(family)
        for mode in ("t2i","t2v","i2v"):
            h = probe("image" if mode=="t2i" else "video",mode,"--help")
            flags = ["--project","--aspect","--model","--json"]
            if PROFILE:
                flags.append("--profile")
            if mode!="t2i":
                flags += ["--duration","--max-credits"]
            if mode=="i2v":
                flags.append("--initial-frame")
            output = next((f for f in ("--out-file","--out" if mode=="t2i" else "--out-dir") if has(h,f)),None)
            if output and all(has(h,f) for f in flags):
                data["modes"].append(dict(mode=mode,output=output,end=has(h,"--end-frame")))
    data["registry_state"], data["capabilities"] = load_matching(data)
    CACHE = data
    return data


def refresh():
    if not BIN:
        return inspect_cli()
    with claim_cli():
        return inspect_cli()


def snapshot(c,pid,doc,shot,mode):
    n, context, links = creative_inputs(doc, shot)
    prompt_lines = [
        node["title"]+" · "+"，".join(key+"="+value for key,value in node["fields"].items()
                                     if value and key not in ("模型","备注"))
        for node in [*context, n]
    ]
    references = []
    for node in context:
        variant_id = n.get("character_costumes", {}).get(node["id"]) if node["type"] == "character" else None
        variant = next((item for item in node.get("costumes", []) if item["id"] == variant_id), None)
        if variant:
            prompt_lines.append(node["title"] + " · 服装：" + variant["title"] + " · " + variant["description"])
        images = list(dict.fromkeys([*([node["frame"]] if node.get("frame") else []),
                                     *node.get("reference_images", []),
                                     *(variant["reference_images"] if variant else [])]))
        references.append({"node_id": node["id"], "kind": node["type"], "asset_ids": images,
                           "costume": variant_id, "identity_level": "L4" if node["type"] == "character" else None,
                           "sent_as_model_reference": False})
    prompt = "\n".join(prompt_lines)
    check(len(prompt)<=7000,"提示词过长，请精简到 7000 字符以内")
    frames = []
    if mode=="i2v":
        check(n["frame"],"图生视频需要首帧")
        for aid in (n["frame"],n["end"]):
            if aid:
                check(aid in doc["approvals"],"首尾帧须先在资产库批准")
                a = asset(c,pid,aid,"image")
                frames.append(dict(id=aid,path=a["path"],sha256=a["meta"]["sha256"]))
    elif mode=="t2v":
        check(not n["frame"] and not n["end"],"已设置关键帧，请用图生视频")
    return dict(shot=shot,code=n["code"],title=n["title"],prompt=prompt,mode=mode,
                prompt_hash=hashlib.sha256(prompt.encode()).hexdigest(),frames=frames,
                input_signature=input_signature(doc, n, context, links),
                context_links=links, context_references=references,
                duration=n["duration"],aspect=n["aspect"] or doc["aspect"],
                model=n["fields"].get("模型",""),remote=doc["remote"],
                profile=PROFILE or "CLI 默认",cap=doc["cap"] if mode!="t2i" else 0)


def capability_snapshot(payload, data):
    return {
        "version": data.get("version"),
        "host": data.get("host"),
        "profile": data.get("profile"),
        "mode": next((mode for mode in data.get("modes", []) if mode["mode"] == payload["mode"]), None),
        "combination": combination_for(payload, data),
    }


def gate(c,pid,p,data,exclude=""):
    check(ENABLED,"请在 .env 中明确开启 ALLOW_FLOW 并重启")
    check(data["status"]=="已认证","登录状态未确认")
    if "contract" in p:
        check(p["contract"] == capability_snapshot(p, data), "Flow CLI 会话或能力发生变化，请重新预检")
    check(p["remote"] and not p["remote"].startswith("-"),"请在项目页填写已有 Flow Project ID")
    check(p["model"] in data["models"],"模型未在 CLI 清单中找到")
    mode = next((m for m in data["modes"] if m["mode"]==p["mode"]),None)
    check(mode and (len(p["frames"])<2 or mode["end"]),"当前 CLI 缺少所需参数或首尾帧支持")
    pending = c.execute(f"""SELECT 1 FROM jobs WHERE id!=? AND kind LIKE 'flow_%'
                             AND state IN ({PENDING_PLACEHOLDERS}) LIMIT 1""",
                         (exclude, *PENDING_STATES)).fetchone()
    check(not pending, "有生成任务未结束或待核对")
    verified = combination_for(p, data)
    check(verified, "模型、模式、画幅、时长或参考帧组合没有已匹配的验证记录")
    if p["mode"]!="t2i":
        check(data["balance"] is not None and 0<p["cap"]<=data["balance"],"余额未知、余额不足或上限未设置")
        budget = json.loads(c.execute("SELECT doc FROM projects WHERE id=?",(pid,)).fetchone()[0])["budget"]
        check(reserved(c,pid)+(0 if exclude else p["cap"])<=budget,"超过项目预算")
    return mode


def command(p,mode,folder):
    image = p["mode"]=="t2i"
    dest = folder / ("frame.png" if image else "take.mp4") if mode["output"]=="--out-file" else folder
    args = [BIN,"image" if image else "video",p["mode"],p["prompt"],"--project",p["remote"],
            "--model",p["model"],"--aspect",p["aspect"],mode["output"],str(dest),"--json"]
    if PROFILE:
        args.extend(["--profile",PROFILE])
    if not image:
        args.extend(["--duration",str(p["duration"]),"--max-credits",str(p["cap"])])
    for key,f in zip(("--initial-frame","--end-frame"),p["frames"]):
        file = path(f["path"])
        check(hashlib.sha256(file.read_bytes()).hexdigest()==f["sha256"],"参考图已变化")
        args.extend([key,str(file)])
    check(not p["prompt"].lstrip().startswith("-"),"标题不能以选项开头")
    return args


def check_media_status(media_id, original_profile):
    """Check a previously recorded media ID without starting a new generation."""
    check(BIN, "未发现 Flow CLI")
    check(isinstance(media_id, str) and SAFE.fullmatch(media_id), "任务没有可核对的 Media ID")
    check(PROFILE and original_profile == PROFILE, "请选用提交任务时的明确 Flow Profile")
    with claim_cli():
        help_text = call("data", "media", "--help")
        check(all(has(help_text, flag) for flag in ("--check", "--output", "--profile")),
              "当前 CLI 未验证支持指定 Profile 的远程只读核对")
        reply = decode(call("data", "media", media_id, "--check", "--output", "json", "--profile", PROFILE))
    status = first(reply, ("flow_status", "generation_status", "status"),
                   lambda value: isinstance(value, str))
    normalized = status.strip().lower().replace(" ", "_") if status else "unknown"
    if normalized not in {"generated", "running", "failed", "not_found"}:
        normalized = "unknown"
    return {"status": normalized, "checked_at": time.time()}
