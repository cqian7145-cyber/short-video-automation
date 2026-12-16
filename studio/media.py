import hashlib
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

from .db import path, check, dump, uid, asset, db

FF = os.getenv("FFMPEG_BIN") or shutil.which("ffmpeg")
PROBE = os.getenv("FFPROBE_BIN") or shutil.which("ffprobe")
SUFFIXES = {"image":{".png",".jpg",".jpeg",".webp"},"video":{".mp4",".mov",".webm"},
            "audio":{".mp3",".wav",".m4a",".aac",".flac",".ogg"}}


def available(binary):
    try:
        return bool(binary) and subprocess.run([binary,"-version"],capture_output=True,timeout=5).returncode==0
    except (OSError, subprocess.TimeoutExpired):
        return False


def checksum(file):
    with file.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def register(c,pid,file,name,kind,shot=None,job=None):
    file = path(file)
    media = "video" if kind=="export" else kind
    check(file.suffix.lower() in SUFFIXES[media] and file.is_file(), "文件格式不支持")
    check(PROBE, "需要 FFprobe 读取文件")
    r = subprocess.run([PROBE,"-v","error","-protocol_whitelist","file,pipe",
        "-format_whitelist","mov,matroska,webm,mp3,wav,aac,flac,ogg,png_pipe,jpeg_pipe,webp_pipe",
        "-show_streams","-show_format","-of","json",str(file)],capture_output=True,timeout=25)
    check(r.returncode==0,"无法验证媒体格式")
    data = json.loads(r.stdout)
    stream = next((s for s in data["streams"] if s["codec_type"]==("audio" if media=="audio" else "video")),None)
    check(stream,"未发现需要的媒体流")
    if media=="image":
        check(stream["codec_name"] in ("mjpeg","png","webp"),"仅接受 JPG / PNG / WebP")
    duration = float(stream.get("duration") or data["format"].get("duration") or 0)
    check(media=="image" or 0.1<=duration<=86400,"素材时长异常")
    meta = dict(duration=duration,width=stream.get("width"),height=stream.get("height"),
                codec=stream["codec_name"],bytes=file.stat().st_size,sha256=checksum(file))
    aid = uid()
    c.execute("INSERT INTO assets VALUES(?,?,?,?,?,?,?,?,?)",
              (aid,pid,job,shot,kind,name,str(file.relative_to(path())),dump(meta),time.time()))
    return aid


def ff(*args):
    check(FF,"找不到 FFmpeg")
    return [FF,"-nostdin","-hide_banner","-loglevel","error","-n",*map(str,args)]


def mock(p,out,run):
    w,h = (768,432) if p["aspect"]=="16:9" else (432,768)
    base = ("0x192c3e","0x3c2432","0x1f3a39")[int(p["prompt_hash"][:2],16)%3]
    args = ["-f","lavfi","-i",f"color=c={base}:s={w}x{h}:r=24:d={p['duration']}"]
    if p["frames"]:
        args = ["-loop","1","-framerate","24","-i",path(p["frames"][0]["path"])]
    grid = f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1"
    if not p["frames"]:
        grid += ",drawgrid=w=48:h=48:t=1:c=white@0.12,drawbox=x=iw*0.2:y=ih*0.2:w=iw*0.6:h=ih*0.6:c=white@0.4:t=1"
    run(ff(*args,"-vf",grid+",fade=in:d=0.4","-t",p["duration"],"-an","-c:v","libx264",
           "-pix_fmt","yuv420p","-movflags","+faststart",out))


def render(pid,p,folder,run):
    cut = p["cut"]
    clips = cut["clips"]
    check(clips,"时间线为空")
    h = p["height"]
    w = h*16//9
    if p["aspect"]=="9:16":
        w,h = h,w
    fps = p["fps"]
    args,filters,inputs = [],[],[]
    elapsed = 0
    def source(aid):
        with db() as c:
            a = asset(c,pid,aid)
        check(checksum(path(a["path"]))==a["meta"]["sha256"],"素材校验失败")
        inputs.append(a)
        return path(a["path"])
    for i,clip in enumerate(clips):
        dur = clip["end"]-clip["start"]
        args.extend(["-ss",clip["start"],"-t",dur,"-i",source(clip["asset"])])
        filters.append(f"[{i}:v]scale={w}:{h}:force_original_aspect_ratio=decrease,"
                       f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={fps},format=yuv420p,"
                       f"settb=AVTB,setpts=PTS-STARTPTS[v{i}]")
        if i==0:
            last = "v0"
        else:
            if clip["fade"]:
                check(min(dur,prev)>0.6,"转场两侧需大于 0.6 秒")
                elapsed -= 0.4
                join = f"xfade=transition=fade:duration=0.4:offset={elapsed:.6f}"
            else:
                join = "concat=n=2:v=1:a=0"
            filters.append(f"[{last}][v{i}]{join},fps={fps},settb=AVTB[j{i}]")
            last = f"j{i}"
        elapsed += dur
        prev = dur
    if cut["subtitles"].strip():
        (folder/"captions.srt").write_text(cut["subtitles"],encoding="utf8")
        if cut["burn"]:
            filters.append(f"[{last}]subtitles=captions.srt[sub]")
            last = "sub"
    audio = []
    if not p["silent"]:
        for track in cut["tracks"].values():
            if track["mute"]:
                continue
            idx = len(inputs)
            args.extend(["-i",source(track["asset"])])
            delay = int(track["offset"]*1000)
            length = min(elapsed-track["offset"],inputs[-1]["meta"]["duration"])
            check(length>0,"音轨超出影片")
            fade = min(length/2,track["fade"])
            fx = f"afade=t=in:d={fade},afade=t=out:st={length-fade}:d={fade}," if fade else ""
            filters.append(f"[{idx}:a]aresample=48000,volume={track['gain']},{fx}adelay={delay}:all=1[a{idx}]")
            audio.append(f"[a{idx}]")
    maps = ["-map",f"[{last}]","-an"]
    if audio:
        filters.append("".join(audio)+f"amix=inputs={len(audio)}:normalize=0,alimiter=limit=0.95,apad[mix]")
        maps = maps[:-1]+["-map","[mix]","-c:a","aac","-b:a","192k"]
    out = folder/"film.mp4"
    run(ff(*args,"-filter_complex_threads","1","-filter_complex",";".join(filters),*maps,
           "-c:v","libx264","-crf",p["crf"],"-pix_fmt","yuv420p","-movflags","+faststart","-t",elapsed,out))
    run(ff("-i",out,"-frames:v","1",folder/"cover.jpg"))
    (folder/"export-manifest.json").write_text(dump(dict(settings=p,inputs=inputs,
            created=time.time(),sha256=checksum(out))),encoding="utf8")
    return out
