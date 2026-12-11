from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]
REPO_DIR = BACKEND_DIR.parent

APP_VERSION = "0.1.0"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    # 访问口令；为空时不鉴权（仅限本机开发）
    app_access_token: str = ""
    # 本机调试免口令：仅对本机回环地址（127.0.0.1 / ::1）跳过口令校验，不修改已保存的口令
    dev_no_auth: bool = False
    cookie_name: str = "dubdesk_session"

    storage_dir: Path = REPO_DIR / "storage"
    frontend_dist: Path = REPO_DIR / "frontend" / "dist"
    pronunciation_seed: Path = REPO_DIR / "config" / "pronunciation.seed.json"

    # 引擎：逗号分隔启用列表，第一个可用的作为默认
    enabled_engines: str = "mock"
    default_engine: str = "mock"
    # IndexTTS 模型目录（含 .venv 与 checkpoints）
    indextts_dir: Path | None = None

    # 云端 LLM（OpenAI 兼容接口）；llm_provider 只用于网页上显示选中的服务商预设
    llm_enabled: bool = False
    llm_provider: str = "custom"
    llm_base_url: str = "https://api.openai.com/v1"
    llm_api_key: str = ""
    llm_model: str = ""
    llm_timeout: float = 120.0
    llm_chunk_chars: int = 1500
    llm_mask_sensitive: bool = True

    # 自动质检：ASR 回检（FunASR Paraformer，独立环境，默认用 CPU，不占 GPU）
    asr_enabled: bool = False
    asr_dir: Path | None = None  # 含 .venv 的目录
    asr_device: str = "cpu"
    # 未通过回检时自动换随机种子重试一次
    qc_auto_retry: bool = True
    qc_speaker_check: bool = False  # 用 CAM++ 比较合成音频和参考录音的说话人相似度（首次使用下载约 30 MB）
    speaker_min_similarity: float = 0.6  # 低于这个提醒「音色可能跑偏」，校准见 docs/engines/funasr.md
    qc_max_retries: int = 3  # 回检不通过时最多换几次种子重试

    # 引擎空闲多少分钟后卸载、释放显存（下次生成时自动重新加载）；0 表示不卸载
    engine_idle_unload_minutes: int = 30

    # 备份：默认放在 storage/backups；每隔多少小时自动备份一次（0 关闭），自动备份保留几份
    backup_dir: Path | None = None
    backup_interval_hours: int = 24
    backup_keep: int = 7
    backup_include_audio: bool = False
    # 磁盘剩余空间低于此值（GB）时提醒
    disk_warn_gb: float = 5.0

    max_upload_mb: int = 20
    target_lufs: float = -16.0
    peak_dbfs: float = -1.0

    start_worker: bool = True
    # 启动时就加载默认引擎（真实模型加载需 1–4 分钟），避免首次生成时等待
    preload_engine: bool = False

    @property
    def db_path(self) -> Path:
        return self.storage_dir / "database" / "app.db"

    @property
    def engine_ids(self) -> list[str]:
        return [e.strip() for e in self.enabled_engines.split(",") if e.strip()]

    @property
    def backups_path(self) -> Path:
        return self.backup_dir or self.storage_dir / "backups"

    def ensure_dirs(self) -> None:
        for sub in ("database", "voices", "audio", "exports", "logs", "models", "tmp"):
            (self.storage_dir / sub).mkdir(parents=True, exist_ok=True)
        self.backups_path.mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    return Settings()
