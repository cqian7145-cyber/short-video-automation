import json
import subprocess
import time

import pytest
from fastapi.testclient import TestClient

from studio import db, flow, media
from studio.api import app

HEADERS = {"Origin": "http://127.0.0.1:8000", "X-Studio": "1"}


def film():
    return dict(title="Test film",template="test",goal=8,aspect="16:9",fps=24,
                nodes=[dict(id=i,type=t,title=t,x=0,y=0,**fields) for i,t,fields in
                       [("project","project",{}),("script","script",{}),("bible","bible",{}),
                        ("scene","scene",{"code":"C001"}),
                        ("shot","shot",{"code":"S001","scene":"scene","duration":2})]],
                edges=[],cut={"clips":[]})


@pytest.fixture
def client(tmp_path,monkeypatch):
    monkeypatch.delenv("STUDIO_PORT", raising=False)
    monkeypatch.setattr(db,"ROOT",tmp_path)
    monkeypatch.setattr(flow,"BIN",None)
    monkeypatch.setattr(flow,"ENABLED",False)
    with TestClient(app,headers=HEADERS) as c:
        yield c


def make(c):
    r = c.post("/api/projects",json=film())
    assert r.status_code==200,r.text
    return "/api/p/"+r.json()["id"]


def done(c,p,j):
    end=time.monotonic()+45
    while time.monotonic()<end:
        a=c.get(p+"/activity").json()
        job=next(x for x in a["jobs"] if x["id"]==j)
        if job["state"] not in ("queued","running","checking","stopping"):
            assert job["state"]=="succeeded",job
            return next(x for x in a["assets"] if x["id"]==job["result"]["asset"])
        time.sleep(.15)
    pytest.fail("Worker timeout")


def test_version_and_origin(client):
    p=make(client)
    f=client.get(p).json()["doc"]
    assert client.put(p+"?rev=1",json=f,headers={"Origin":"http://example.com"}).status_code==403
    assert client.put(p+"?rev=1",json=f).json()["rev"]==2
    assert client.put(p+"?rev=1",json=f).status_code==409
    f["nodes"][-1]["scene"]="missing"
    assert client.put(p+"?rev=2",json=f).status_code==400


def test_custom_port_allows_same_origin_writes_only(client, monkeypatch):
    monkeypatch.setenv("STUDIO_PORT", "8010")
    origin = "http://127.0.0.1:8010"
    assert client.post("/api/projects", json=film()).status_code == 403
    assert client.post("/api/projects", json=film(),
                       headers={"Origin": origin, "X-Studio": ""}).status_code == 403
    assert client.post("/api/projects", json=film(),
                       headers={"Origin": "http://example.com:8010"}).status_code == 403
    created = client.post("/api/projects", json=film(), headers={"Origin": origin})
    assert created.status_code == 200, created.text
    path = "/api/p/" + created.json()["id"]
    saved = client.put(path + "?rev=1", json=film(), headers={"Origin": origin})
    assert saved.json()["rev"] == 2


def test_real_jobs_disabled_and_no_ticket(client):
    p=make(client)
    assert client.post(p+"/plan",json={"kind":"t2v","shot":"shot","rev":1}).status_code==400
    assert client.post(p+"/confirm/missing?accept=true").status_code==400
    assert client.get(p+"/activity").json()["jobs"]==[]


def test_recover_charged_unknown(tmp_path,monkeypatch):
    monkeypatch.setattr(db,"ROOT",tmp_path)
    db.init()
    with db.db(True) as c:
        c.execute("INSERT INTO projects VALUES('p',1,'{}',0)")
        for kind,state,jid in (
            ("flow_video","running","external"),("flow_image","queued","not_sent"),("mock","running","local")
        ):
            db.queue(c,"p",kind,{"cap":5},jid)
            c.execute("UPDATE jobs SET state=? WHERE id=?",(state,jid))
    db.recover()
    with db.db() as c:
        rows={r["id"]:r["state"] for r in c.execute("SELECT id,state FROM jobs")}
        assert rows=={"external":"needs_reconcile","not_sent":"cancelled","local":"failed"}
        assert db.reserved(c,"p")==5


def test_flow_flag_boundaries():
    assert flow.has("--max-credits INT", "--max-credits")
    assert not flow.has("--no-max-credits", "--max-credits")
    assert flow.first({"account":{"credits":0}},("credits",),lambda v:type(v) is int)==0


def test_path_escape(tmp_path,monkeypatch):
    monkeypatch.setattr(db,"ROOT",tmp_path)
    with pytest.raises(ValueError):
        db.path("..","outside.mp4")


def test_mock_to_silent_export(client):
    available=client.get("/api/system").json()
    if not (available["ffmpeg"] and available["ffprobe"]):
        pytest.skip("FFmpeg and FFprobe required for media pipeline")
    p=make(client)
    r=client.post(p+"/plan",json={"kind":"mock","shot":"shot","rev":1})
    assert r.status_code==200,r.text
    take=done(client,p,r.json()["id"])
    assert take["meta"]["duration"]==pytest.approx(2,abs=.1)
    f=client.get(p).json()["doc"]
    f["nodes"][-1]["selected"]=take["id"]
    f["cut"]["clips"]=[dict(shot="shot",asset=take["id"],start=0,end=1.5)]
    save=client.put(p+"?rev=1",json=f)
    assert save.status_code==200,save.text
    r=client.post(p+"/plan",json={"kind":"export","preset":"静音","rev":2})
    assert r.status_code==200,r.text
    export=done(client,p,r.json()["id"])
    file=p+"/file/"+export["id"]
    assert client.get(file).content[4:8]==b"ftyp"
    assert client.get(file+"?extra=cover.jpg").status_code==200
    assert client.get(file+"?extra=export-manifest.json").json()["sha256"]==export["meta"]["sha256"]
    info=subprocess.check_output([media.PROBE,"-v","error","-show_streams","-of","json",str(db.path(export["path"]))])
    assert [s["codec_type"] for s in json.loads(info)["streams"]]==["video"]
    assert export["meta"]["duration"]==pytest.approx(1.5,abs=.1)
