from collections import defaultdict, deque
import json
from typing import Literal, Annotated
from pydantic import BaseModel, Field, ConfigDict

from .db import BASE, check, asset, uid

ID = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")]
Aspect = Literal["16:9", "9:16"]
Seconds = Annotated[float, Field(ge=0, le=3600)]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, str_max_length=16000)


class Node(Model):
    id: ID
    type: Literal["project","script","bible","scene","shot","character","location","prop","wardrobe",
                  "keyframe","generation","take","audio","timeline","export"]
    title: str
    x: float
    y: float
    width: int = Field(216, ge=160, le=600)
    folded: bool = False
    fields: dict[str, str] = {}
    scene: ID | None = None
    code: str = ""
    duration: int = Field(8, ge=1, le=30)
    frame: ID | None = None
    end: ID | None = None
    selected: ID | None = None
    aspect: Aspect | None = None
    references: list[ID] = Field(default_factory=list, max_length=16)
    flow_character: ID | None = None


class Edge(Model):
    id: ID
    source: ID
    target: ID
    label: Literal["contains","derived_from","uses_character","uses_location","uses_prop",
                   "uses_visual_bible","uses_reference","generates","selected_take",
                   "placed_on_timeline","precedes","wears"]


class Clip(Model):
    id: ID = Field(default_factory=uid)
    shot: ID
    asset: ID
    start: Seconds
    end: Seconds
    fade: bool = False


class Audio(Model):
    asset: ID
    gain: float = Field(1, ge=0, le=3)
    offset: Seconds = 0
    mute: bool = False
    fade: Seconds = 0


class Cut(Model):
    clips: list[Clip] = Field(default_factory=list,max_length=100)
    tracks: dict[Literal["旁白","配乐","音效"], Audio] = {}
    subtitles: str = ""
    burn: bool = False


class Review(Model):
    scores: dict[str, Annotated[int, Field(ge=1, le=5)]] = {}
    note: str = ""


class Film(Model):
    title: str = Field(min_length=1,max_length=120)
    template: str
    goal: int = Field(32,ge=1,le=7200)
    aspect: Aspect
    fps: Literal[24,25,30,60]
    resolution: Literal[720,1080] = 1080
    budget: int = Field(0,ge=0,le=100000)
    cap: int = Field(0,ge=0,le=100000)
    remote: str = Field("",pattern=r"^[a-zA-Z0-9_-]{0,128}$")
    nodes: list[Node] = Field(max_length=600)
    edges: list[Edge] = Field(max_length=3000)
    archived_edges: list[Edge] = Field(default_factory=list, max_length=3000)
    viewport: dict[str,float] = {}
    approvals: list[ID] = []
    reviews: dict[ID,Review] = {}
    cut: Cut
    versions: list[Cut] = Field(default_factory=list, max_length=20)


EDGE_RULES = json.loads((BASE / "edge-rules.json").read_text(encoding="utf8"))
CONTEXT_EDGES = {"uses_character", "uses_location", "uses_prop", "uses_visual_bible",
                 "uses_reference", "wears"}


def edge_dependency(edge):
    source, target = edge["source"], edge["target"]
    return (target, source) if edge["label"] in CONTEXT_EDGES else (source, target)


def validate_edges(nodes, edges):
    seen, ids = set(), set()
    children = defaultdict(set)
    parents = dict.fromkeys(nodes, 0)
    for edge in edges:
        source, target, label = edge["source"], edge["target"], edge["label"]
        check(source in nodes and target in nodes and source != target, "连线端点无效")
        check(any(nodes[source]["type"] == parent and nodes[target]["type"] in targets
                  for parent, targets in EDGE_RULES[label]), f"连线类型与节点不匹配：{label}")
        key = (source, target, label)
        check(key not in seen and edge["id"] not in ids, "重复连线")
        seen.add(key)
        ids.add(edge["id"])
        before, after = edge_dependency(edge)
        if after not in children[before]:
            children[before].add(after)
            parents[after] += 1
        if nodes[source]["type"] == "scene" and nodes[target]["type"] == "shot":
            check(nodes[target].get("scene") == source, "画布连线与镜头所属场景不一致")
    ready = deque(node for node, count in parents.items() if count == 0)
    visited = 0
    while ready:
        node = ready.popleft()
        visited += 1
        for child in children[node]:
            parents[child] -= 1
            if not parents[child]:
                ready.append(child)
    check(visited == len(nodes), "画布连线形成依赖循环")


def migrate_film(doc):
    """Keep historical invalid links available in the document without using them."""
    nodes = {node["id"]: node for node in doc.get("nodes", [])}
    valid, archived = [], []
    edges = doc.get("edges", [])
    if edges:
        try:
            validate_edges(nodes, edges)
        except ValueError:
            for edge in edges:
                try:
                    validate_edges(nodes, [*valid, edge])
                except ValueError:
                    archived.append(edge)
                else:
                    valid.append(edge)
            doc["edges"] = valid
            doc["archived_edges"] = [*doc.get("archived_edges", []), *archived]
    for cut in [doc.get("cut", {}), *doc.get("versions", [])]:
        for clip in cut.get("clips", []):
            clip.setdefault("id", uid())
    return len(archived)


def validate(c, pid, f):
    nodes = {n.id:n for n in f.nodes}
    check(len(nodes)==len(f.nodes), "重复节点")
    for kind in ("project","script","bible"):
        check(sum(n.type==kind for n in f.nodes)==1, "项目、剧本、视觉规范各需一份")
    codes = set()
    for n in f.nodes:
        if n.type in ("shot","scene"):
            check(n.code and n.code not in codes, "镜头和场景编号必须唯一")
            codes.add(n.code)
        if n.type=="shot":
            check(n.scene in nodes and nodes[n.scene].type=="scene", "镜头必须归属场景")
        check(not n.flow_character or n.type == "character", "Flow 人物 ID 只能绑定人物节点")
        check(not n.references or n.type in {"character", "wardrobe", "scene", "location", "prop", "shot"},
              "该节点不能设置参考图组")
        check(len(n.references) == len(set(n.references)), "参考图不能重复")
        for a in (n.frame, n.end, *n.references):
            if a:
                asset(c,pid,a,"image")
        if n.selected:
            asset(c,pid,n.selected,"video",n.id)
    for a in f.approvals:
        asset(c,pid,a,"image")
    for a in f.reviews:
        asset(c,pid,a,"video")
    validate_edges({node.id: node.model_dump() for node in f.nodes},
                   [edge.model_dump() for edge in f.edges])
    for cut in [f.cut,*f.versions]:
        check(len({clip.id for clip in cut.clips}) == len(cut.clips), "重复剪辑 ID")
        for clip in cut.clips:
            a = asset(c,pid,clip.asset,"video",clip.shot)
            check(clip.shot in nodes and nodes[clip.shot].type=="shot", "请先移除引用该镜头的剪辑")
            check(clip.start+0.1<=clip.end<=a["meta"]["duration"]+0.02, "入出点超出范围")
        for track in cut.tracks.values():
            asset(c,pid,track.asset,"audio")
