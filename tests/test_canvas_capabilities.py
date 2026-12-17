import hashlib
from studio import db, flow
from studio.flow_capabilities import build_mode
from studio.schema import migrate_film
from test_studio import client, make


CATALOGUE = {
    "video": {
        "models": [
            {"name": "omni_1_2_flash", "aliases": ["omni-1.2"], "ref_cap": 7, "durations": [4, 8, 11]},
            {"name": "veo_lite", "aliases": ["veo-lite"], "ref_cap": 3, "durations": [4, 8]},
            {"name": "veo_quality", "aliases": ["veo-quality"], "ref_cap": 0, "durations": [4, 8]},
        ],
        "aspects": [{"ratio": "16:9"}],
    },
}
HELP = """
  --aspect [16:9|9:16]
  --model [omni-1.2|veo-lite|veo-quality|other]
    omni-1.2-flash takes any --duration from 3 to 15 (at most 10 with --end-
    frame).
  --duration [4|6|8|11]
  --end-frame TEXT
"""


def test_model_aspect_duration_references_and_end_frame_matrix():
    i2v = build_mode("i2v", HELP, CATALOGUE, flow.SAFE)
    assert set(i2v) == {"omni-1.2", "veo-lite", "veo-quality"}
    assert i2v["omni-1.2"]["end_durations"] == [4, 8]
    assert i2v["omni-1.2"]["durations"] == [4, 8, 11]
    assert i2v["veo-lite"]["end_durations"] == []
    assert i2v["veo-lite"]["aspects"] == ["16:9"]
    assert i2v["veo-lite"]["account"] == "unverified"
    r2v = build_mode("r2v", HELP + "  --ref FILE\n", CATALOGUE, flow.SAFE)
    assert r2v["veo-lite"]["reference_limit"] == 3
    assert "veo-quality" not in r2v


def test_canvas_rejects_wrong_direction_duplicate_and_cycles(client):
    url = make(client)
    doc = client.get(url).json()["doc"]
    doc["nodes"].append(dict(id="second", type="shot", title="second", x=0, y=0,
                             code="S002", scene="scene"))
    first = dict(id="a", source="shot", target="second", label="precedes")
    for invalid, expected in [
        (dict(id="b", source="scene", target="shot", label="uses_character"), "不匹配"),
        ({**first, "id": "b"}, "重复连线"),
        (dict(id="b", source="second", target="shot", label="precedes"), "循环"),
    ]:
        doc["edges"] = [first, invalid]
        response = client.put(url + "?rev=1", json=doc)
        assert response.status_code == 400 and expected in response.json()["detail"]
    doc["edges"] = [first]
    assert client.put(url + "?rev=1", json=doc).status_code == 200


def test_approved_character_reference_reaches_command_and_stale_check(client, monkeypatch):
    url = make(client)
    pid = url.rsplit("/", 1)[-1]
    doc = client.get(url).json()["doc"]
    ref = db.path("character.png")
    ref.write_bytes(b"fixture reference")
    meta = db.dump({"sha256": hashlib.sha256(ref.read_bytes()).hexdigest()})
    with db.db(True) as c:
        c.execute("INSERT INTO assets VALUES('face',?,NULL,NULL,'image','Face','character.png',?,0)", (pid, meta))
    doc["nodes"].extend([
        dict(id="lead", type="character", title="Lead", x=0, y=0,
             fields={"身份":"court painter"}, references=["face"], flow_character="remote-lead"),
        dict(id="other", type="character", title="Other", x=0, y=0),
    ])
    doc["edges"] = [dict(id="character-edge", source="shot", target="lead", label="uses_character")]
    doc["approvals"] = ["face"]
    doc["nodes"][-3]["fields"]["模型"] = "veo-lite"
    assert client.put(url + "?rev=1", json=doc).status_code == 200
    with db.db(True) as c:
        persisted = db.project(c, pid)["doc"]
        payload = flow.snapshot(c, pid, persisted, "shot", "r2v")
        assert "court painter" in payload["prompt"] and "Other" not in payload["prompt"]
        assert payload["anchors"][0]["level"] == "L2"
        assert payload["anchors"][0]["assets"] == ["face"]
        monkeypatch.setattr(flow, "BIN", "fake-cli")
        args = flow.command(payload, {"output": "--out-dir"}, db.path())
        assert args[args.index("--ref") + 1] == str(ref)
        payload["inputs_hash"] = flow.inputs_hash(payload)
        db.queue(c, pid, "flow_video", payload, "completed")
        db.transition(c, "completed", "checking")
        db.transition(c, "completed", "running")
        db.transition(c, "completed", "succeeded")
    assert client.get(url + "/activity").json()["jobs"][0]["stale"] is False
    doc["nodes"][-2]["x"] = 100
    assert client.put(url + "?rev=2", json=doc).status_code == 200
    assert client.get(url + "/activity").json()["jobs"][0]["stale"] is False
    doc["nodes"][-2]["fields"]["身份"] = "traveller"
    assert client.put(url + "?rev=3", json=doc).status_code == 200
    assert client.get(url + "/activity").json()["jobs"][0]["stale"] is True


def test_document_migration_preserves_valid_links_and_clip_identity():
    nodes = [{"id": "first", "type": "shot"}, {"id": "second", "type": "shot"}]
    valid = {"id": "good", "source": "first", "target": "second", "label": "precedes"}
    cyclic = {"id": "cycle", "source": "second", "target": "first", "label": "precedes"}
    doc = {"nodes": nodes, "edges": [valid, cyclic], "cut": {"clips": [{"shot": "first"}]}}
    assert migrate_film(doc) == 1
    assert doc["edges"] == [valid]
    assert doc["archived_edges"] == [cyclic]
    clip_id = doc["cut"]["clips"][0]["id"]
    assert migrate_film(doc) == 0
    assert doc["cut"]["clips"][0]["id"] == clip_id
