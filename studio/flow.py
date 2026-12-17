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

from .db import asset, check, path, reserved, OPEN_JOB_STATES
from .processes import run_child
from .flow_capabilities import build_mode, choices, option
from .schema import CONTEXT_EDGES

IMAGE_MODES = {"t2i", "i2i"}

LOCK = threading.Lock()
LOCK_PATH = Path.home() / "FilmStudio" / ".flow-process.lock"
PROFILE = os.getenv("FLOW_PROFILE","").strip()
ENABLED = os.getenv("ALLOW_FLOW") == "1"
HOME = Path("D:/AI-Tools/gflow-cli")
BIN = os.getenv("GFLOW_BIN") or shutil.which("gflow-cli") or shutil.which("gflow") or next(
    (str(p) for folder in [HOME / ".venv/Scripts", HOME, Path.home()/".local/bin"]
     for name in ("gflow-cli.exe","gflow.exe") if (p:=folder/name).is_file()), None)
SAFE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._/-]{0,95}$")
CACHE = {"status": "待检测" if BIN else "未发现 CLI", "models": [], "balance": None,
         "modes": [], "capabilities": {}, "enabled": ENABLED}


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


def call_result(*args):
    try:
        return run_child([BIN, *args], timeout=12)
    except (OSError, TimeoutError, subprocess.TimeoutExpired):
        return None


def call(*args):
    result = call_result(*args)
    if result and result.exit_code == 0 and not result.truncated:
        return re.sub(r"\x1b\[[0-9;]*m", "", result.stdout)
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
                profile=PROFILE or "CLI 默认",version=None,host=None,checked=time.time(),commands=[], capabilities={})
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
            if PROFILE and option(h, "--profile"):
                opts += ["--profile", PROFILE]
            elif PROFILE and parts[0] != "models":
                return {}
            return decode(probe(*parts,*opts))
        auth = read("auth","status")
        auth_help = probe("auth", "status", "--help")
        verified_by_exit = False
        if not auth and "Exits 0 when the session is verified" in auth_help:
            opts = ["--profile", PROFILE] if PROFILE and option(auth_help, "--profile") else []
            if opts or not PROFILE:
                result = call_result("auth", "status", *opts)
                verified_by_exit = result is not None and result.exit_code == 0
        credits = read("credits","user")
        models = read("models","list")
        ok = first(auth,("authenticated","logged_in","valid","signed_in","is_authenticated"),
                   lambda x: type(x) is bool)
        data["status"] = "已认证" if ok or verified_by_exit else ("未登录" if ok is False else "认证待核实")
        data["host"] = first([auth, credits], ("host", "flow_host"),
                             lambda x: x in ("flow.google.com", "labs.google", "labs.google/fx"))
        data["balance"] = first(credits,("credits","balance","remaining","availableCredits",
            "remaining_credits","credits_remaining","available_credits"),lambda x:type(x) is int and x>=0)
        if not isinstance(models, dict):
            models = {}
        for family in ("image","video","movie","character"):
            if family in top and probe(family,"--help"):
                data["commands"].append(family)
        for mode in ("t2i", "i2i", "t2v", "i2v", "r2v"):
            image = mode in IMAGE_MODES
            h = probe("image" if image else "video", mode, "--help")
            flags = ["--project","--aspect","--model","--json"]
            if PROFILE:
                flags.append("--profile")
            if not image:
                flags += ["--duration","--max-credits"]
            if mode=="i2v":
                flags.append("--initial-frame")
            if mode in {"r2v", "i2i"}:
                flags.append("--ref")
            output = next((flag for flag in ("--out-file", "--out" if image else "--out-dir")
                           if option(h, flag)), None)
            if output and all(option(h, flag) for flag in flags):
                data["modes"].append(dict(mode=mode, output=output, force_flow="flow" in
                                          choices(h, "--provider")))
                for model, rules in build_mode(mode, h, models, SAFE).items():
                    data["capabilities"].setdefault(model, {})[mode] = rules
        data["models"] = sorted(data["capabilities"])
    CACHE = data
    return data


def refresh():
    if not BIN:
        return inspect_cli()
    with claim_cli():
        return inspect_cli()


def snapshot(c, pid, doc, shot, mode):
    nodes = {node["id"]: node for node in doc["nodes"]}
    n = nodes.get(shot)
    check(n and n["type"] == "shot", "请选择镜头")
    bible = next(v["id"] for v in nodes.values() if v["type"] == "bible")
    scope = dict.fromkeys([bible, n["scene"], shot])
    dependencies = {}
    wardrobes = {}
    for edge in doc["edges"]:
        if edge["source"] == shot and edge["label"] == "generates" and nodes[edge["target"]]["type"] == "generation":
            scope[edge["target"]] = None
        if edge["label"] in CONTEXT_EDGES:
            dependencies.setdefault(edge["source"], []).append(edge["target"])
        if edge["label"] == "wears":
            wardrobes.setdefault(edge["source"], set()).add(edge["target"])
    shot_wardrobes = wardrobes.get(shot, set())
    pending = list(scope)
    for source in pending:
        for target in dependencies.get(source, []):
            available = wardrobes.get(source, set())
            if nodes[source]["type"] == "character" and target in available:
                if shot_wardrobes and target not in shot_wardrobes or not shot_wardrobes and len(available) > 1:
                    continue
            if target not in scope:
                scope[target] = None
                pending.append(target)
    context = [v for v in nodes.values() if v["id"] in scope and v["id"] != shot]
    prompt = "\n".join(v["title"] + " · " + "，".join(k + "=" + value for k, value in v["fields"].items()
                       if value and k not in ("模型", "备注")) for v in [*context, n])
    check(len(prompt) <= 7000, "提示词过长，请精简到 7000 字符以内")

    def image_snapshot(aid):
        a = asset(c, pid, aid, "image")
        return dict(id=aid, path=a["path"], sha256=a["meta"]["sha256"],
                    source_take=a["meta"].get("source_take"))

    approved = set(doc["approvals"])
    frames = []
    if mode == "i2v":
        check(n["frame"], "图生视频需要首帧")
        for aid in (n["frame"], n["end"]):
            if aid:
                check(aid in approved, "首尾帧须先在资产库批准")
                frames.append(image_snapshot(aid))
    elif mode in {"t2v", "r2v"}:
        check(not n["frame"] and not n["end"], "已设置关键帧，请用图生视频")

    references = {}
    owners = {}
    for node in [*context, n]:
        ids = list(node.get("references", []))
        if node["type"] not in {"shot", "bible"} and node.get("frame"):
            ids.insert(0, node["frame"])
        for aid in dict.fromkeys(ids):
            owners.setdefault(node["id"], set()).add(aid)
            if aid in approved and aid not in references:
                references[aid] = image_snapshot(aid)
    # Usable reference jobs explicitly choose i2i/r2v. Frame interpolation has its own inputs.
    sent = list(references.values()) if mode in {"i2i", "r2v"} else frames
    if mode in {"i2i", "r2v"}:
        check(sent, "请先给镜头或关联节点绑定已审核的参考图")
    selected_takes = {node.get("selected") for node in nodes.values() if node["type"] == "shot"}
    anchors = []
    for character in (node for node in context if node["type"] == "character"):
        character_wardrobes = wardrobes.get(character["id"], set())
        chosen_wardrobes = character_wardrobes & shot_wardrobes if shot_wardrobes else (
            character_wardrobes if len(character_wardrobes) == 1 else set())
        anchored_nodes = {character["id"], *chosen_wardrobes,
                          *(target for target in dependencies.get(character["id"], [])
                            if nodes[target]["type"] == "keyframe")}
        source_ids = {aid for key in anchored_nodes for aid in owners.get(key, ())}
        used = [ref for ref in sent if ref["id"] in source_ids
                and (not ref["source_take"] or ref["source_take"] in selected_takes)]
        level = "L2" if any(not ref["source_take"] for ref in used) else "L3" if used else "L4"
        reason = "Flow 人物实体的账户能力待验证" if character.get("flow_character") else "未绑定可核验的 Flow 人物实体"
        if not used:
            reason += "；本次未发送该人物的审核参考图"
        if len(character_wardrobes) > 1 and not chosen_wardrobes:
            reason += "；镜头未选择人物的服装版本"
        anchors.append(dict(character=character["id"], level=level, wardrobes=sorted(chosen_wardrobes),
                            assets=[ref["id"] for ref in used], reason=reason))
    return dict(shot=shot, code=n["code"], title=n["title"], prompt=prompt, mode=mode,
                prompt_hash=hashlib.sha256(prompt.encode()).hexdigest(), frames=frames,
                references=list(references.values()) if mode in {"i2i", "r2v"} else [],
                dependencies=list(scope), anchors=anchors, duration=n["duration"],
                aspect=n.get("aspect") or doc["aspect"], model=n["fields"].get("模型", ""),
                remote=doc["remote"], profile=PROFILE or "CLI 默认",
                cap=doc["cap"] if mode not in IMAGE_MODES else 0)


def inputs_hash(payload):
    relevant = {key: payload[key] for key in
                ("shot", "prompt", "mode", "frames", "references", "anchors",
                 "dependencies", "duration", "aspect", "model")}
    return hashlib.sha256(json.dumps(relevant, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def capability_snapshot(payload, data):
    return {
        "version": data.get("version"),
        "host": data.get("host"),
        "profile": data.get("profile"),
        "mode": next((mode for mode in data.get("modes", []) if mode["mode"] == payload["mode"]), None),
        "model_rules": data.get("capabilities", {}).get(payload["model"], {}).get(payload["mode"]),
    }


def gate(c,pid,p,data,exclude=""):
    check(ENABLED,"请在 .env 中明确开启 ALLOW_FLOW 并重启")
    check(data["status"]=="已认证","登录状态未确认")
    if "contract" in p:
        check(p["contract"] == capability_snapshot(p, data), "Flow CLI 会话或能力发生变化，请重新预检")
    check(p["remote"] and not p["remote"].startswith("-"),"请在项目页填写已有 Flow Project ID")
    check(p["model"] in data["models"], "模型未在已验证的 CLI 模型清单中找到")
    contract = capability_snapshot(p, data)
    mode, rules = contract["mode"], contract["model_rules"]
    check(mode and rules, "当前 CLI 未验证该模型和生成模式的组合")
    check(p["aspect"] in rules["aspects"], "当前模式未验证支持该画幅")
    check(len(p.get("references", [])) <= rules["reference_limit"], "参考图数量超过当前模型上限")
    if p["mode"] not in IMAGE_MODES:
        check(p["duration"] in (rules["end_durations"] if len(p["frames"]) == 2 else rules["durations"]),
              "当前 CLI 未验证该模型、时长和首尾帧的组合")
    check(not c.execute(f"""SELECT 1 FROM jobs WHERE id!=? AND kind IN ('flow_image','flow_video')
          AND state IN {OPEN_JOB_STATES}""",(exclude,)).fetchone(),
          "有生成任务未结束或待核对")
    if p["mode"] not in IMAGE_MODES:
        check(data["balance"] is not None and 0<p["cap"]<=data["balance"],"余额未知、余额不足或上限未设置")
        budget = json.loads(c.execute("SELECT doc FROM projects WHERE id=?",(pid,)).fetchone()[0])["budget"]
        check(reserved(c,pid)+(0 if exclude else p["cap"])<=budget,"超过项目预算")
    return mode


def command(p,mode,folder):
    image = p["mode"] in IMAGE_MODES
    dest = folder / ("frame.png" if image else "take.mp4") if mode["output"]=="--out-file" else folder
    args = [BIN,"image" if image else "video",p["mode"],p["prompt"],"--project",p["remote"],
            "--model",p["model"],"--aspect",p["aspect"],mode["output"],str(dest),"--json"]
    if PROFILE:
        args.extend(["--profile",PROFILE])
    if image and mode.get("force_flow"):
        args.extend(["--provider", "flow"])
    if not image:
        args.extend(["--duration",str(p["duration"]),"--max-credits",str(p["cap"])])
    files = [*zip(("--initial-frame", "--end-frame"), p["frames"]),
             *(("--ref", ref) for ref in p.get("references", []))]
    for key, f in files:
        file = path(f["path"])
        with file.open("rb") as source:
            check(hashlib.file_digest(source, "sha256").hexdigest() == f["sha256"], "参考图已变化")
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
    provider_status = first(reply, ("flow_status", "generation_status"), lambda value: isinstance(value, str))
    status = provider_status or first(reply, ("status",), lambda value: isinstance(value, str))
    normalized = status.strip().lower().replace(" ", "_") if status else "unknown"
    if normalized not in {"generated", "running", "failed", "not_found"}:
        normalized = "unknown"
    if normalized in {"generated", "failed"} and not provider_status:
        normalized = "unknown"
    return {"status": normalized, "checked_at": time.time()}
