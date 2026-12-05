from __future__ import annotations

import io
import os
import sys
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import get_settings  # noqa: E402

TOKEN = "test-token"


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path / "storage"))
    monkeypatch.setenv("APP_ACCESS_TOKEN", TOKEN)
    monkeypatch.setenv("LLM_ENABLED", "false")
    monkeypatch.setenv("FRONTEND_DIST", str(tmp_path / "no-dist"))
    # 测试只用 mock 引擎，不受本机 .env（真实模型、预加载）影响
    monkeypatch.setenv("ENABLED_ENGINES", "mock")
    monkeypatch.setenv("DEFAULT_ENGINE", "mock")
    monkeypatch.setenv("PRELOAD_ENGINE", "false")
    monkeypatch.setenv("ASR_ENABLED", "false")
    # 仓库不再自带词典种子；测试用固定的种子数据
    monkeypatch.setenv("PRONUNCIATION_SEED", str(Path(__file__).parent / "data" / "pronunciation_test_seed.json"))
    get_settings.cache_clear()
    from app.main import create_app

    with TestClient(create_app()) as c:
        c.headers["Authorization"] = f"Bearer {TOKEN}"
        yield c
    get_settings.cache_clear()
    for key in ("STORAGE_DIR", "APP_ACCESS_TOKEN", "LLM_ENABLED", "FRONTEND_DIST", "ENABLED_ENGINES", "DEFAULT_ENGINE", "PRELOAD_ENGINE"):
        os.environ.pop(key, None)


def make_wav(seconds: float = 10.0, sr: int = 24000) -> bytes:
    t = np.arange(int(seconds * sr)) / sr
    audio = 0.2 * np.sin(2 * np.pi * 220 * t) * (0.6 + 0.4 * np.sin(2 * np.pi * 3 * t))
    buf = io.BytesIO()
    sf.write(buf, audio.astype(np.float32), sr, format="WAV", subtype="PCM_16")
    return buf.getvalue()


def wait_job(client: TestClient, job_id: int) -> dict:
    from app.workers.generation import get_worker

    get_worker().wait_idle()
    return client.get(f"/api/v1/jobs/{job_id}").json()
