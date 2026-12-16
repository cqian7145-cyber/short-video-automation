import json

import pytest

from studio import db, flow
from studio.capabilities import combination_for, load_matching
from test_studio import client, film, make


def registry_entry(**overrides):
    return dict({"model": "fixture-model", "mode": "i2v", "aspect": "9:16", "duration": 6,
                 "frames": "first_last", "unit": "video_credits",
                 "source": "local_contract_validation", "evidence_id": "fixture-evidence",
                 "verified_at": "2025-01-01T00:00:00Z"}, **overrides)


def test_registry_matches_exact_combination_and_environment(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "ROOT", tmp_path)
    discovery = dict(version="0.1.0", host="flow.google.com", profile="local",
                     models=["fixture-model", "listed-only"],
                     modes=[dict(mode="i2v", end=True), dict(mode="t2i", end=False)])
    file = tmp_path / "flow-capabilities.json"
    assert load_matching(discovery) == ("missing", [])
    image = registry_entry(mode="t2i", duration=None, frames="none", unit="image_quota")
    file.write_text(json.dumps(dict(schema_version=1, version="0.1.0", host="flow.google.com",
                                    profile="local", entries=[registry_entry(), image])), encoding="utf8")
    state, rows = load_matching(discovery)
    assert state == "ready"
    assert len(rows) == 2
    data = dict(discovery, capabilities=rows)
    video = dict(model="fixture-model", mode="i2v", aspect="9:16", duration=6, frames=[{}, {}])
    assert combination_for(video, data)["unit"] == "video_credits"
    for changes in ({"duration": 8}, {"aspect": "16:9"}, {"frames": [{}]}, {"model": "listed-only"}):
        assert combination_for({**video, **changes}, data) is None
    assert combination_for(dict(video, mode="t2i", frames=[]), data)["unit"] == "image_quota"
    assert load_matching(dict(discovery, profile="changed")) == ("mismatch", [])
    assert load_matching(dict(discovery, modes=[dict(mode="i2v", end=False)])) == (
        "no_matching_combination", []
    )
    file.write_text('{"invalid":true}', encoding="utf8")
    assert load_matching(discovery) == ("invalid", [])


def link(eid, source, target, label):
    return dict(id=eid, source=source, target=target, label=label)


def node(nid, kind, **extra):
    return dict(id=nid, type=kind, x=0, y=0, title=nid, **extra)


def test_canvas_rejects_invalid_duplicate_and_cyclic_edges(client):
    path = make(client)
    doc = client.get(path).json()["doc"]
    doc["nodes"] += [node("actor", "character"), node("next", "shot", scene="scene", code="S002")]
    for edges in (
        [link("bad", "shot", "scene", "uses_character")],
        [link("one", "shot", "actor", "uses_character"), link("two", "actor", "shot", "uses_character")],
        [link("one", "shot", "next", "precedes"), link("two", "next", "shot", "precedes")],
    ):
        doc["edges"] = edges
        failed = client.put(path + "?rev=1", json=doc)
        assert failed.status_code == 400
    doc["edges"] = [link("ok", "actor", "shot", "uses_character")]
    assert client.put(path + "?rev=1", json=doc).status_code == 200


def test_snapshot_tracks_costume_and_ignores_unrelated_nodes(client):
    doc = film()
    doc["nodes"] += [
        node("actor", "character", fields={"身份": "诗人"},
             costumes=[dict(id="blue", title="青色长衫", description="布料", reference_images=[])]),
        node("unrelated", "prop", fields={"描述": "不应写入提示词"}),
    ]
    doc["nodes"][4]["character_costumes"] = {"actor": "blue"}
    doc["edges"] = [link("real", "shot", "actor", "uses_character")]
    saved = client.post("/api/projects", json=doc)
    assert saved.status_code == 200, saved.text
    pid = saved.json()["id"]
    with db.db() as conn:
        current = db.project(conn, pid)["doc"]
        snapshot = flow.snapshot(conn, pid, current, "shot", "t2v")
    assert "青色长衫" in snapshot["prompt"]
    assert "不应写入" not in snapshot["prompt"]
    actor = next(item for item in snapshot["context_references"] if item["node_id"] == "actor")
    assert actor["costume"] == "blue"
    assert actor["identity_level"] == "L4"
    assert actor["sent_as_model_reference"] is False


def test_upstream_change_marks_take_stale_without_queuing_generation(client):
    path = make(client)
    pid = path.rsplit("/", 1)[-1]
    with db.db(True) as conn:
        doc = db.project(conn, pid)["doc"]
        snapshot = flow.snapshot(conn, pid, doc, "shot", "mock")
        db.queue(conn, pid, "mock", snapshot, "test-take")
        db.transition(conn, "test-take", "running")
        db.transition(conn, "test-take", "succeeded")

    doc["nodes"][-1]["x"] = 99
    assert client.put(path + "?rev=1", json=doc).status_code == 200
    first = client.get(path + "/activity").json()["jobs"]
    assert first[0]["input_stale"] is False
    doc["nodes"][2]["fields"]["光线"] = "夜色"
    assert client.put(path + "?rev=2", json=doc).status_code == 200
    jobs = client.get(path + "/activity").json()["jobs"]
    assert len(jobs) == 1
    assert jobs[0]["state"] == "succeeded"
    assert jobs[0]["input_stale"] is True
