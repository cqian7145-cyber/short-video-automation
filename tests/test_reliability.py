import sqlite3
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from studio import db, flow, media, worker
from studio.api import app
from studio.processes import run_child
from test_studio import client, make


def configure_fake(monkeypatch, tmp_path, scenario):
    log = tmp_path / "fake-calls.log"
    script = Path(__file__).with_name("fake_gflow.py").resolve()
    monkeypatch.setattr(flow, "ENABLED", True)
    monkeypatch.setattr(flow, "LOCK_PATH", tmp_path / "test-flow.lock")

    def inspect(tick=lambda: None):
        tick()
        data = dict(status="已认证", balance=40, models=["fixture-model"], version="test",
                    modes=[dict(mode="t2v", output="--out-dir", end=False)],
                    capabilities=[dict(model="fixture-model", mode="t2v", aspect="16:9",
                                       duration=4, frames="none", unit="video_credits")])
        monkeypatch.setattr(flow, "CACHE", data)
        return data

    original_command = flow.command

    def launch(payload, mode, folder):
        # Check parameters from the real adapter before calling the fixture process.
        args = original_command(payload, mode, folder)
        assert args[1:3] == ["video", "t2v"]
        assert args[args.index("--max-credits") + 1] == str(payload["cap"])
        assert Path(args[args.index("--out-dir") + 1]) == folder
        return [sys.executable, str(script), scenario, str(log)]

    monkeypatch.setattr(flow, "refresh", inspect)
    monkeypatch.setattr(flow, "inspect_cli", inspect)
    monkeypatch.setattr(flow, "command", launch)
    monkeypatch.setattr(sys.modules["studio.api"], "TOOLS", {"ffprobe": True})
    return log


def ready_project(client):
    path = make(client)
    payload = client.get(path).json()["doc"]
    payload.update(remote="existing-project", budget=10, cap=8)
    payload["nodes"][-1]["duration"] = 4
    payload["nodes"][-1]["fields"]["模型"] = "fixture-model"
    assert client.put(path + "?rev=1", json=payload).status_code == 200
    preflight = client.post(path + "/plan", json={"kind": "t2v", "shot": "shot", "rev": 2})
    assert preflight.status_code == 200, preflight.text
    return path, preflight.json()["ticket"]


def wait_for(client, path, job_id, expected):
    until = time.monotonic() + 10
    while time.monotonic() < until:
        jobs = client.get(path + "/activity").json()["jobs"]
        for job in jobs:
            if job["id"] == job_id and job["state"] == expected:
                return job
        time.sleep(0.05)
    pytest.fail(f"{job_id} did not reach {expected}")


def test_fake_flow_confirms_once_and_preserves_unknown_charge(client, monkeypatch, tmp_path):
    log = configure_fake(monkeypatch, tmp_path, "charged_without_file")
    path, ticket = ready_project(client)
    assert not log.exists()
    assert client.get(path + "/activity").json()["jobs"] == []
    assert client.post(path + f"/confirm/{ticket}").status_code == 400
    assert not log.exists()

    def confirm():
        return client.post(path + f"/confirm/{ticket}?accept=true").status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = sorted(pool.map(lambda _: confirm(), range(2)))
    assert statuses == [200, 400]
    item = wait_for(client, path, ticket, "needs_reconcile")
    assert item["result"]["media_id"] == "fixture-media"
    assert item["result"]["outcome"] == "cli_exit"
    assert item["billing"]["reported"] == 3
    assert item["billing"]["charged"] is None
    assert item["billing"]["state"] == "unknown"
    assert log.read_text(encoding="utf8").splitlines() == ["charged_without_file"]
    assert client.get(path + "/activity").json()["reserved"] == 8

    url = path + f"/jobs/{ticket}/settlement"
    assert client.post(url, json={"charged": 3, "note": "已查账单"}).status_code == 200
    activity = client.get(path + "/activity").json()
    assert activity["reserved"] == 3
    assert activity["jobs"][0]["state"] == "needs_reconcile"
    assert activity["jobs"][0]["billing"]["state"] == "settled"
    assert client.post(url, json={"charged": 0, "note": "重复修改"}).status_code == 400
    blocked = client.post(path + "/plan", json={"kind": "t2v", "shot": "shot", "rev": 2})
    assert blocked.status_code == 400
    assert "待核对" in blocked.json()["detail"]
    doc = client.get(path).json()["doc"]
    doc["nodes"] = [node for node in doc["nodes"] if node["id"] != "shot"]
    protected = client.put(path + "?rev=2", json=doc)
    assert protected.status_code == 400
    assert "镜头" in protected.json()["detail"]


def test_restore_local_output_without_another_cli_call(client, monkeypatch, tmp_path):
    log = configure_fake(monkeypatch, tmp_path, "success")
    path, ticket = ready_project(client)
    res = client.post(path + f"/confirm/{ticket}?accept=true")
    assert res.status_code == 200, res.text
    item = wait_for(client, path, ticket, "needs_reconcile")
    assert item["result"]["outcome"] == "completed"
    assert client.post(path + f"/jobs/{ticket}/settlement",
                       json={"charged": 3, "note": "已查账单"}).status_code == 200
    folder = db.path(path.rsplit("/", 1)[-1], "jobs", ticket)
    artifact = folder / "take.mp4"
    artifact.write_bytes(b"fixture")

    def register(conn, pid, file, name, kind, shot, job):
        assert file == artifact
        assert kind == "video"
        assert job == ticket
        conn.execute("INSERT INTO assets VALUES(?,?,?,?,?,?,?,?,?)",
                     ("fake-asset", pid, job, shot, kind, name, str(file.relative_to(db.path())),
                      "{}", time.time()))
        return "fake-asset"

    monkeypatch.setattr(media, "register", register)
    url = path + f"/jobs/{ticket}/recover-local"
    res = client.post(url)
    assert res.status_code == 200, res.text
    assert res.json()["asset"] == "fake-asset"
    assert client.post(url).status_code == 400
    item = wait_for(client, path, ticket, "succeeded")
    assert item["billing"]["state"] == "settled"
    assert item["billing"]["charged"] == 3
    assert log.read_text(encoding="utf8").splitlines() == ["success"]


def test_worker_death_visible_and_blocks_queue(client, monkeypatch):
    project_path = make(client)
    monkeypatch.setattr(app.state, "worker_thread", threading.Thread())
    health = client.get("/api/system").json()
    assert health["worker"] is False
    assert health["worker_status"]["alive"] is False
    req = client.post(project_path + "/plan", json={"kind": "mock", "shot": "shot", "rev": 1})
    assert req.status_code == 400
    assert "后台任务线程未就绪" in req.json()["detail"]


def test_v1_migration_keeps_project_ids_and_unknown_reservations(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "ROOT", tmp_path)
    with sqlite3.connect(tmp_path / "studio.db") as conn:
        conn.executescript((db.BASE / "001.sql").read_text(encoding="utf8"))
        conn.execute("INSERT INTO projects VALUES('project',1,'{}',0)")
        for job_id, state in (("old", "succeeded"), ("clear", "cleared")):
            conn.execute("INSERT INTO jobs VALUES(?,?,?,?,?,?,?,?,?)",
                         (job_id, "project", "flow_video", state, '{"cap":8}',
                          '{"charged":3}', "", 1, 1))
    db.init()
    db.init()
    with db.db(True) as conn:
        assert db.project(conn, "project")["id"] == "project"
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 3
        assert db.reserved(conn, "project") == 8
        assert conn.execute("SELECT COUNT(*) FROM credit_ledger").fetchone()[0] == 2
        with pytest.raises(ValueError):
            db.transition(conn, "old", "queued")


def test_flow_cli_lock_spans_processes(tmp_path, monkeypatch):
    monkeypatch.setattr(flow, "LOCK_PATH", tmp_path / "shared.lock")
    probe = (
        "from pathlib import Path\nimport sys\n"
        "from studio import flow\nflow.LOCK_PATH = Path(sys.argv[1])\n"
        "try:\n    with flow.claim_cli(): print('acquired')\n"
        "except ValueError:\n    print('busy')\n"
    )
    command = [sys.executable, "-c", probe, str(flow.LOCK_PATH)]
    with flow.claim_cli():
        assert subprocess.check_output(command, text=True, timeout=10).strip() == "busy"
    assert subprocess.check_output(command, text=True, timeout=10).strip() == "acquired"


def test_fake_cli_timeout_and_invalid_output(tmp_path):
    script = Path(__file__).with_name("fake_gflow.py").resolve()
    log = tmp_path / "calls"
    with pytest.raises(TimeoutError):
        run_child([sys.executable, str(script), "timeout", str(log)], timeout=0.1)
    response = run_child([sys.executable, str(script), "invalid", str(log)], timeout=5)
    assert response.exit_code == 0
    assert flow.decode(response.stdout) == {}

def test_preflight_snapshot_rejects_changed_cli_contract(client, monkeypatch, tmp_path):
    log = configure_fake(monkeypatch, tmp_path, "success")
    path, ticket = ready_project(client)
    monkeypatch.setattr(flow, "CACHE", {**flow.CACHE, "version": "changed"})
    assert client.post(path + f"/confirm/{ticket}?accept=true").status_code == 400
    assert not log.exists()

def test_remote_check_requires_verified_profile_and_read_only_flags(tmp_path, monkeypatch):
    monkeypatch.setattr(flow, "BIN", "test-cli")
    monkeypatch.setattr(flow, "PROFILE", "fixture-profile")
    monkeypatch.setattr(flow, "LOCK_PATH", tmp_path / "test-flow.lock")
    calls = []

    def fake_call(*args):
        calls.append(args)
        if args[-1] == "--help":
            return "--check --output --profile"
        return '{"flow_status":"generated","credits_charged":30}'

    monkeypatch.setattr(flow, "call", fake_call)
    with pytest.raises(ValueError):
        flow.check_media_status("fixture-media", "different-profile")
    assert not calls
    result = flow.check_media_status("fixture-media", "fixture-profile")
    assert result["status"] == "generated"
    assert "charged" not in result
    assert calls == [
        ("data", "media", "--help"),
        ("data", "media", "fixture-media", "--check", "--output", "json", "--profile", "fixture-profile"),
    ]
    monkeypatch.setattr(flow, "call", lambda *args: "--output --profile")
    with pytest.raises(ValueError, match="远程只读"):
        flow.check_media_status("fixture-media", "fixture-profile")

def test_recovery_rejects_a_removed_target_shot(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "ROOT", tmp_path)
    db.init()
    with db.db(True) as conn:
        conn.execute("INSERT INTO projects VALUES('project',1,'{\"nodes\":[]}',0)")
        db.queue(conn, "project", "flow_video", {"shot": "removed", "cap": 8}, "job")
        db.transition(conn, "job", "checking")
        db.transition(conn, "job", "running")
        db.reserve_possible_charge(conn, "job")
        db.merge_receipt(conn, "job", {"outcome": "completed", "media_id": "fixture"})
        db.transition(conn, "job", "needs_reconcile")
        db.settle(conn, "job", 3, "核对测试账单")
        with pytest.raises(ValueError, match="原镜头已移除"):
            worker.recover_download(conn, "project", "job")
        assert db.reserved(conn, "project") == 3

@pytest.mark.parametrize("status, execution", [
    ("running", "needs_reconcile"), ("not_found", "needs_reconcile"),
    ("unknown", "needs_reconcile"), ("failed", "failed"), ("generated", "awaiting_asset"),
])
def test_remote_observation_never_settles_bill(tmp_path, monkeypatch, status, execution):
    monkeypatch.setattr(db, "ROOT", tmp_path)
    db.init()
    with db.db(True) as conn:
        conn.execute("INSERT INTO projects VALUES('p',1,'{}',0)")
        db.queue(conn, "p", "flow_video", {"cap": 8}, "job")
        db.transition(conn, "job", "running")
        db.reserve_possible_charge(conn, "job")
        db.merge_receipt(conn, "job", {"media_id": "receipt"})
        db.transition(conn, "job", "needs_reconcile")
        db.apply_remote_observation(conn, "job", "receipt", {"status": status, "checked_at": 2})
        db.apply_remote_observation(conn, "job", "receipt", {"status": "failed", "checked_at": 1})
        assert db.one(conn, "SELECT state FROM jobs WHERE id=?", "job")["state"] == execution
        assert db.one(conn, "SELECT state FROM credit_ledger WHERE job_id=?", "job")["state"] == "unknown"
        assert db.reserved(conn, "p") == 8
        if status == "failed":
            db.settle(conn, "job", 2, "核对了失败任务账单")
            assert db.reserved(conn, "p") == 2
            assert db.one(conn, "SELECT state FROM jobs WHERE id=?", "job")["state"] == "failed"


def test_v2_upgrade_backs_up_before_reopening_unverified_execution(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "ROOT", tmp_path)
    db.init()
    with db.db(True) as conn:
        conn.execute("INSERT INTO projects VALUES('p',1,'{}',0)")
        db.queue(conn, "p", "flow_video", {"cap": 8}, "legacy")
        db.transition(conn, "legacy", "running")
        db.reserve_possible_charge(conn, "legacy")
        db.transition(conn, "legacy", "needs_reconcile")
        db.settle(conn, "legacy", 3, "真实账单")
        conn.execute("UPDATE jobs SET state='accounted' WHERE id='legacy'")
        conn.execute("PRAGMA user_version=2")
    db.init()
    db.init()
    backups = list(tmp_path.glob("studio.pre-v3-from-v2-*.sqlite3"))
    assert len(backups) == 1
    with sqlite3.connect(backups[0]) as snapshot:
        assert snapshot.execute("PRAGMA user_version").fetchone()[0] == 2
        assert snapshot.execute("SELECT state FROM jobs").fetchone()[0] == "accounted"
    with db.db() as conn:
        assert db.one(conn, "SELECT state FROM jobs WHERE id=?", "legacy")["state"] == "needs_reconcile"
        assert db.reserved(conn, "p") == 3
        assert db.one(conn, "SELECT charged FROM credit_ledger WHERE job_id=?", "legacy")["charged"] == 3

def test_process_cleanup_after_parent_already_exits(tmp_path):
    escaped = tmp_path / "child-outlived-parent"
    child = "import sys,time; from pathlib import Path; time.sleep(1.5); Path(sys.argv[1]).touch()"
    parent = "import subprocess,sys; subprocess.Popen([sys.executable,'-c',sys.argv[1],sys.argv[2]])"
    response = run_child([sys.executable, "-c", parent, child, str(escaped)], timeout=5)
    assert response.exit_code == 0
    time.sleep(1.8)
    assert not escaped.exists()


def test_stderr_category_never_contains_credentials():
    script = "import sys; print('login required private-secret-value', file=sys.stderr); sys.exit(7)"
    response = run_child([sys.executable, "-c", script], timeout=5)
    assert response.exit_code == 7
    assert response.diagnostic == "authentication"
    assert "private-secret-value" not in repr(response)
