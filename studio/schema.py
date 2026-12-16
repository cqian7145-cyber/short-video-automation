from typing import Literal, Annotated
from pydantic import BaseModel, Field, ConfigDict

from .db import check, asset
from .canvas import creative_inputs, validate_edges

ID = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")]
Aspect = Literal["16:9", "9:16"]
Seconds = Annotated[float, Field(ge=0, le=3600)]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, str_max_length=16000)


class Costume(Model):
    id: ID
    title: str = Field(min_length=1, max_length=120)
    description: str = Field("", max_length=3000)
    reference_images: list[ID] = Field(default_factory=list, max_length=8)


class Node(Model):
    id: ID
    type: Literal["project","script","bible","scene","shot","character","location","prop",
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
    reference_images: list[ID] = Field(default_factory=list, max_length=8)
    costumes: list[Costume] = Field(default_factory=list, max_length=16)
    character_costumes: dict[ID, ID] = Field(default_factory=dict, max_length=20)


class Edge(Model):
    id: ID
    source: ID
    target: ID
    label: Literal["contains","derived_from","uses_character","uses_location","uses_prop",
                   "uses_visual_bible","uses_reference","generates","selected_take",
                   "placed_on_timeline","precedes"]


class Clip(Model):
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
    viewport: dict[str,float] = {}
    approvals: list[ID] = []
    reviews: dict[ID,Review] = {}
    cut: Cut
    versions: list[Cut] = Field(default_factory=list, max_length=20)


def validate(c, pid, f):
    nodes = {n.id:n for n in f.nodes}
    check(len(nodes)==len(f.nodes), "重复节点")
    for kind in ("project","script","bible"):
        check(sum(n.type==kind for n in f.nodes)==1, "项目、剧本、视觉规范各需一份")
    document = f.model_dump(mode="json")
    node_data = {node["id"]: node for node in document["nodes"]}
    validate_edges(node_data, document["edges"])
    codes = set()
    for n in f.nodes:
        if n.type in ("shot","scene"):
            check(n.code and n.code not in codes, "镜头和场景编号必须唯一")
            codes.add(n.code)
        if n.type=="shot":
            check(n.scene in nodes and nodes[n.scene].type=="scene", "镜头必须归属场景")
        for a in (n.frame,n.end):
            if a:
                asset(c,pid,a,"image")
        check(not n.reference_images or n.type in {"character", "location", "prop"}, "此节点不支持参考图组")
        check(not n.costumes or n.type == "character", "服装版本只能归属人物")
        check(len({costume.id for costume in n.costumes}) == len(n.costumes), "重复服装版本")
        for aid in n.reference_images:
            asset(c, pid, aid, "image")
        for costume in n.costumes:
            for aid in costume.reference_images:
                asset(c, pid, aid, "image")
        if n.character_costumes:
            check(n.type == "shot", "仅镜头可指定人物服装")
            _, context, _ = creative_inputs(document, n.id)
            characters = {item["id"]: item for item in context if item["type"] == "character"}
            for character_id, costume_id in n.character_costumes.items():
                character = characters.get(character_id)
                check(character and any(c["id"] == costume_id for c in character["costumes"]),
                      "镜头人物服装引用不匹配，请先连接人物并选择其服装")
        if n.selected:
            asset(c,pid,n.selected,"video",n.id)
    for a in f.approvals:
        asset(c,pid,a,"image")
    for a in f.reviews:
        asset(c,pid,a,"video")
    for cut in [f.cut,*f.versions]:
        for clip in cut.clips:
            a = asset(c,pid,clip.asset,"video",clip.shot)
            check(clip.shot in nodes and nodes[clip.shot].type=="shot", "请先移除引用该镜头的剪辑")
            check(clip.start+0.1<=clip.end<=a["meta"]["duration"]+0.02, "入出点超出范围")
        for track in cut.tracks.values():
            asset(c,pid,track.asset,"audio")
