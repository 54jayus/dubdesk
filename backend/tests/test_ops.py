"""第四批：健康监测、备份恢复、空闲卸载、耗时统计。"""

import zipfile

from tests.conftest import make_wav, wait_job


def _voice(client, name="王老师"):
    voice = client.post("/api/v1/voices", json={"name": name}).json()
    r = client.post(
        f"/api/v1/voices/{voice['id']}/references",
        files={"file": ("ref.wav", make_wav(10), "audio/wav")},
        data={"transcript": "同学们好", "style": "explanation"},
    )
    assert r.status_code == 201
    return voice


def test_system_status(client, monkeypatch):
    from app.services import monitor

    s = client.get("/api/v1/system/status").json()
    assert not any("备份" in a["message"] for a in s["alerts"])  # 刚启动，还没到自动备份的时间
    monkeypatch.setattr(monitor, "BACKUP_GRACE_SECONDS", -1)
    s = client.get("/api/v1/system/status").json()
    assert s["disk"]["free_gb"] > 0
    assert [e["id"] for e in s["engines"]] == ["mock"]
    assert s["asr"] == {"enabled": False, "available": False, "reason": "未启用", "loaded": False}
    assert s["queue_size"] == 0 and s["worker_alive"]
    # 还没有备份 → 提醒自动备份可能没运行
    assert any("备份" in a["message"] for a in s["alerts"])
    client.headers.pop("Authorization")
    assert client.get("/api/v1/system/status").status_code == 401


def test_recent_errors_are_reported(client):
    import logging

    logging.getLogger("app.test").error("测试错误：模型进程意外退出\n第二行不显示")
    errors = client.get("/api/v1/system/status").json()["recent_errors"]
    assert errors[0]["message"] == "测试错误：模型进程意外退出"
    assert errors[0]["level"] == "ERROR"


def test_backup_create_download_delete(client, monkeypatch):
    from app.services import monitor

    monkeypatch.setattr(monitor, "BACKUP_GRACE_SECONDS", -1)
    _voice(client)
    r = client.post("/api/v1/system/backups", json={})
    assert r.status_code == 201
    b = r.json()
    assert b["kind"] == "manual" and not b["include_audio"] and b["files"] == 1
    listed = client.get("/api/v1/system/backups").json()
    assert [x["name"] for x in listed] == [b["name"]]
    data = client.get(f"/api/v1/system/backups/{b['name']}")
    assert data.status_code == 200
    import io

    with zipfile.ZipFile(io.BytesIO(data.content)) as zf:
        names = zf.namelist()
    assert "database/app.db" in names and "manifest.json" in names
    assert any(n.startswith("voices/") for n in names)
    assert client.get("/api/v1/system/backups/..%2F..%2Fapp.db").status_code == 404
    assert client.delete(f"/api/v1/system/backups/{b['name']}").status_code == 204
    assert client.get("/api/v1/system/backups").json() == []
    # 有了备份后不再提醒
    client.post("/api/v1/system/backups", json={})
    alerts = client.get("/api/v1/system/status").json()["alerts"]
    assert not any("备份" in a["message"] for a in alerts)


def test_auto_backup_prune_and_schedule(client):
    from app.core.config import get_settings
    from app.services import backup
    from app.services.maintenance import Maintenance

    settings = get_settings().model_copy(update={"backup_keep": 2})
    m = Maintenance(settings)
    m.backup_if_due()  # 没有备份 → 立即备份
    m.backup_if_due()  # 刚备份过 → 不重复
    assert len(backup.list_backups(settings)) == 1
    for _ in range(3):
        backup.create_backup(settings, "auto")
    backup.create_backup(settings, "manual")
    kinds = [b["kind"] for b in backup.list_backups(settings)]
    assert kinds.count("auto") == 2 and kinds.count("manual") == 1  # 手动备份不会被清理


def test_restore_roundtrip(client):
    from app.core.config import get_settings
    from app.core.db import _engine, init_engine
    from app.services import backup

    settings = get_settings()
    voice = _voice(client, "要保留的音色")
    path = backup.create_backup(settings, "manual", include_audio=True)
    client.delete(f"/api/v1/voices/{voice['id']}")
    _voice(client, "备份之后新建的")
    assert [v["name"] for v in client.get("/api/v1/voices").json()] == ["备份之后新建的"]

    _engine.dispose()  # 相当于停止服务
    result = backup.restore_backup(settings, path)
    assert result["safety_backup"].startswith("pre-restore-")
    init_engine(settings.db_path)
    voices = client.get("/api/v1/voices").json()
    assert [v["name"] for v in voices] == ["要保留的音色"]
    ref = voices[0]["references"][0]
    assert client.get(f"/api/v1/voices/{voice['id']}/references/{ref['id']}/audio").status_code == 200

    # 恢复前的安全备份可以再恢复回去
    init_engine(settings.db_path).dispose()
    backup.restore_backup(settings, settings.backups_path / result["safety_backup"])
    init_engine(settings.db_path)
    assert [v["name"] for v in client.get("/api/v1/voices").json()] == ["备份之后新建的"]


def test_restore_rejects_foreign_zip(tmp_path, client):
    from app.core.config import get_settings
    from app.services import backup

    bad = tmp_path / "x.zip"
    with zipfile.ZipFile(bad, "w") as zf:
        zf.writestr("manifest.json", '{"app": "other"}')
    try:
        backup.restore_backup(get_settings(), bad)
    except backup.BackupError as e:
        assert "不是本系统的备份" in str(e)
    else:
        raise AssertionError("应拒绝")


def test_idle_unload(client):
    from app.engines.registry import get_manager

    manager = get_manager()
    engine = manager.acquire("mock")
    assert engine.loaded
    assert manager.unload_idle(3600) == []  # 刚用过，不卸载
    assert manager.unload_idle(0) == ["mock"]
    assert not engine.loaded
    assert manager.acquire("mock").loaded  # 下次使用时自动重新加载


def test_job_timing_and_eta(client):
    from app.models import Job, JobItem

    voice = _voice(client)
    project = client.post(
        "/api/v1/projects",
        json={"title": "计时", "voice_id": voice["id"],
              "segments": [{"text": "同学们好。"}, {"text": "今天学习电路。"}]},
    ).json()
    job = wait_job(client, client.post(f"/api/v1/projects/{project['id']}/generate", json={}).json()["id"])
    assert job["started_at"] and job["eta_seconds"] is None
    # 模拟引擎可能在一个时钟刻度（Windows 约 15 ms）内完成，只检查已记录
    assert all(i["elapsed"] is not None and i["elapsed"] >= 0 for i in job["items"])
    seg = client.get(f"/api/v1/projects/{project['id']}").json()["segments"][0]
    assert seg["current_audio"]["synth_seconds"] is not None and seg["current_audio"]["synth_seconds"] >= 0

    j = Job(status="running", items=[
        JobItem(segment_id=1, status="done", elapsed=10.0),
        JobItem(segment_id=2, status="done", elapsed=0.01),  # 缓存命中，不计入平均
        JobItem(segment_id=3, status="done", elapsed=20.0),
        JobItem(segment_id=4, status="running"),
        JobItem(segment_id=5, status="queued"),
    ])
    assert j.eta_seconds == 30.0
