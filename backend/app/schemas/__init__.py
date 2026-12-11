"""API 请求/响应模型。OpenAPI 文档与前端类型都由这里生成。"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Style = Literal["explanation", "question", "emphasis", "example", "reasoning", "summary"]
Mode = Literal["conservative", "natural"]
Subject = Literal["general", "math", "electrical"]
EmoMode = Literal["style", "vector", "text"]
Kind = Literal["lecture", "drama"]  # 文稿类型：讲课 / 情景剧
# 情绪向量：8 个 0–1 的权重，顺序 [高兴, 生气, 悲伤, 害怕, 厌恶, 低落, 惊讶, 平静]（engines.base.EMOTION_KEYS）
EmoVector = Annotated[list[Annotated[float, Field(ge=0, le=1)]], Field(min_length=8, max_length=8)]
EntryKind = Literal["pinyin", "reading"]


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---- 系统 -----------------------------------------------------------------
class EngineCapabilitiesOut(BaseModel):
    emotion_control: str
    separate_emotion_reference: bool
    speed_control: bool
    pinyin_input: bool
    native_pause: bool
    requires_reference: bool
    requires_reference_text: bool
    sample_rate: int
    reference_seconds: tuple[float, float]
    max_chars: int
    emotions: list[str]


class EngineOut(BaseModel):
    id: str
    name: str
    version: str
    description: str
    available: bool
    unavailable_reason: str
    loaded: bool
    is_default: bool
    capabilities: EngineCapabilitiesOut


class HealthOut(BaseModel):
    status: str
    version: str
    auth_required: bool
    dev_no_auth: bool = False
    llm_configured: bool
    ffmpeg: bool
    default_engine: str
    queue_size: int


class GPUStatus(BaseModel):
    name: str
    memory_used_mb: float | None
    memory_total_mb: float | None
    utilization: float | None
    temperature: float | None


class DiskStatus(BaseModel):
    path: str
    free_gb: float
    total_gb: float


class EngineStatus(BaseModel):
    id: str
    name: str
    available: bool
    reason: str
    loaded: bool
    is_default: bool
    idle_seconds: float | None


class ASRStatus(BaseModel):
    enabled: bool
    available: bool
    reason: str
    loaded: bool


class BackupStatus(BaseModel):
    last_at: datetime | None
    interval_hours: int
    count: int


class LogEntry(BaseModel):
    time: datetime
    level: str
    source: str
    message: str


class Alert(BaseModel):
    level: Literal["error", "warn"]
    message: str


class SystemStatus(BaseModel):
    version: str
    gpu: list[GPUStatus] | None
    disk: DiskStatus
    engines: list[EngineStatus]
    asr: ASRStatus
    queue_size: int
    worker_alive: bool
    worker_busy: bool
    ffmpeg: bool
    idle_unload_minutes: int
    backup: BackupStatus
    recent_errors: list[LogEntry]
    alerts: list[Alert]


class BackupOut(BaseModel):
    name: str
    kind: str
    size_mb: float
    created_at: datetime
    include_audio: bool
    files: int


class BackupIn(BaseModel):
    include_audio: bool = False


class LoginIn(BaseModel):
    token: str


class AuthStatus(BaseModel):
    authenticated: bool
    auth_required: bool


# ---- 音色 -----------------------------------------------------------------
class VoiceReferenceOut(ORM):
    id: int
    transcript: str
    style: str
    duration: float
    sample_rate: int
    is_default: bool
    warnings: list[str]
    created_at: datetime


class VoiceReferencePatch(BaseModel):
    transcript: str | None = None
    style: Style | None = None
    is_default: bool | None = None


class VoiceIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str = ""
    engine_id: str | None = None
    default_speed: float = Field(1.0, ge=0.5, le=2.0)
    consent_note: str = ""


class VoicePatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=100)
    description: str | None = None
    engine_id: str | None = None
    default_speed: float | None = Field(None, ge=0.5, le=2.0)
    consent_note: str | None = None


class VoiceOut(ORM):
    id: int
    name: str
    description: str
    engine_id: str | None
    default_speed: float
    consent_note: str
    created_at: datetime
    references: list[VoiceReferenceOut]


# ---- 文本预处理 -----------------------------------------------------------
class Pronunciation(BaseModel):
    word: str
    pinyin: str


class Reading(BaseModel):
    """片段级读法替换：朗读时把 word 换成 reading，字幕仍显示 word。"""
    word: str = Field(min_length=1, max_length=50)
    reading: str = Field(min_length=1, max_length=100)


class SegmentDraft(BaseModel):
    text: str = Field(min_length=1)
    source_text: str = ""
    # 说话人：role_id 优先；只给 role_name 时按名字找文稿可用的角色，没有就新建（不带音色）
    role_id: int | None = None
    role_name: str | None = Field(None, max_length=50)
    style: Style = "explanation"
    emotion: str = "calm"
    emo_mode: EmoMode = "style"
    emo_weight: float | None = Field(None, ge=0, le=1)
    emo_vector: EmoVector | None = None
    emo_text: str = Field("", max_length=200)
    speed: float = Field(1.0, ge=0.5, le=2.0)
    pause_after_ms: int = Field(500, ge=0, le=5000)
    pronunciations: list[Pronunciation] = Field(default_factory=list)
    readings: list[Reading] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check_emotion(self) -> SegmentDraft:
        if err := emotion_error(self.emo_mode, self.emo_vector):
            raise ValueError(err)
        return self


def emotion_error(mode: str, vector: list[float] | None) -> str | None:
    """情绪向量方式必须给出至少一项大于 0 的向量。"""
    if mode == "vector" and not (vector and any(v > 0 for v in vector)):
        return "情绪向量方式需要 8 维向量，且至少一项大于 0"
    return None


class PreprocessIn(BaseModel):
    text: str = Field(min_length=1, max_length=50000)
    mode: Mode = "conservative"
    use_llm: bool = True
    subject: Subject = "general"
    kind: Kind = "lecture"  # drama：按「角色：台词」识别说话人
    group_id: int | None = None  # 文稿所在项目：叠加项目专用读音


class PreprocessOut(BaseModel):
    segments: list[SegmentDraft]
    used_llm: bool
    warnings: list[str]


class NormalizeIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    subject: Subject = "general"
    group_id: int | None = None  # 文稿所在项目：叠加项目专用读音


class NormalizeOut(BaseModel):
    text: str
    pronunciations: list[Pronunciation]
    warnings: list[str]


# ---- 文稿与片段 -----------------------------------------------------------
class SegmentAudioOut(ORM):
    id: int
    engine_id: str
    engine_version: str
    reference_id: int | None
    seed: int
    synth_text: str
    duration: float
    applied: dict[str, bool]
    warnings: list[str]
    emo_vector: list[float] | None = None
    qc: dict[str, Any] = Field(default_factory=dict)
    synth_seconds: float = 0.0
    created_at: datetime

    @field_validator("applied", "warnings", "qc", mode="before")
    @classmethod
    def _null_as_empty(cls, v: Any, info: Any) -> Any:
        # 早期版本的数据库里这些列是后来加的，旧记录是 NULL
        if v is None:
            return [] if info.field_name == "warnings" else {}
        return v


QCState = Literal["pass", "retried", "review", "confirmed", "unchecked"]


class RiskHint(BaseModel):
    kind: Literal["polyphone", "letters"]
    start: int
    end: int
    text: str
    note: str
    pinyin: str | None = None  # 多音字：最可能的读音
    locks: list[Pronunciation] = Field(default_factory=list)  # 多音字：一键锁定读音的候选（片段级标注）


class QCSummary(BaseModel):
    total: int = 0
    pending: int = 0  # 还没有音频
    passed: int = 0
    retried: int = 0
    review: int = 0
    confirmed: int = 0
    unchecked: int = 0


class SegmentOut(ORM):
    id: int
    idx: int
    text: str
    source_text: str
    role_id: int | None = None
    style: str
    emotion: str
    emo_mode: EmoMode = "style"
    emo_weight: float | None = None
    emo_vector: list[float] | None = None
    emo_text: str = ""
    speed: float
    pause_after_ms: int
    pronunciations: list[Pronunciation]
    readings: list[Reading] = Field(default_factory=list)
    warnings: list[str]
    status: str

    @field_validator("readings", mode="before")
    @classmethod
    def _readings_null(cls, v: Any) -> Any:
        return v or []  # 旧库补列后为 NULL
    current_audio_id: int | None
    current_audio: SegmentAudioOut | None = None
    qc_ack: bool = False
    # 质检结论：pass 通过 / retried 重试后通过 / review 待确认 / confirmed 已人工确认 / unchecked 未回检
    qc_state: QCState | None = None
    # 片段改过（文字、读音、语气、语速、音色、引擎）但还没重新生成：当前音频是旧设置的
    audio_stale: bool = False
    hints: list[RiskHint] = Field(default_factory=list)


class SegmentPatch(BaseModel):
    text: str | None = Field(None, min_length=1)
    role_id: int | None = None  # 显式传 null 改为旁白
    style: Style | None = None
    emotion: str | None = None
    emo_mode: EmoMode | None = None
    emo_weight: float | None = Field(None, ge=0, le=1)  # 显式传 null 恢复默认强度
    emo_vector: EmoVector | None = None
    emo_text: str | None = Field(None, max_length=200)
    speed: float | None = Field(None, ge=0.5, le=2.0)
    pause_after_ms: int | None = Field(None, ge=0, le=5000)
    pronunciations: list[Pronunciation] | None = None
    readings: list[Reading] | None = None  # 改了就按原文重新规范化
    qc_ack: bool | None = None
    renormalize: bool = False


class ProjectIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    original_text: str = ""
    kind: Kind = "lecture"
    mode: Mode = "conservative"
    voice_id: int | None = None
    engine_id: str | None = None
    group_id: int | None = None
    subject: Subject = "general"
    segments: list[SegmentDraft] = Field(default_factory=list)


class ProjectPatch(BaseModel):
    title: str | None = Field(None, min_length=1, max_length=200)
    original_text: str | None = None
    kind: Kind | None = None
    mode: Mode | None = None
    voice_id: int | None = None
    engine_id: str | None = None
    group_id: int | None = None  # 显式传 null 移出项目
    subject: Subject | None = None


class ProjectSummary(ORM):
    id: int
    title: str
    mode: str
    voice_id: int | None
    engine_id: str | None
    group_id: int | None = None
    position: int = 0
    kind: str = "lecture"
    subject: str = "general"
    created_at: datetime
    updated_at: datetime
    segment_count: int = 0
    done_count: int = 0
    exported_at: datetime | None = None


class ProjectListItem(ProjectSummary):
    """文稿列表的一行：多带几个进度数，用来按状态筛选。"""

    stale_count: int = 0  # 改过、待重新生成
    listen_count: int = 0  # 需要试听（与网页「只看需要试听的」一致）
    duration: float = 0.0  # 已生成片段的总时长（秒），不含停顿


# ---- 项目（文稿分组） --------------------------------------------------------
class GroupIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)


class GroupPatch(BaseModel):
    """改项目：只改传了的项；默认设置显式传 null 表示不设默认。"""

    name: str | None = Field(None, min_length=1, max_length=100)
    description: str | None = Field(None, max_length=2000)
    default_voice_id: int | None = None
    default_engine_id: str | None = None
    default_kind: Kind | None = None
    default_subject: Subject | None = None


class GroupOut(ORM):
    id: int
    name: str
    description: str = ""
    default_voice_id: int | None = None
    default_engine_id: str | None = None
    default_kind: Kind | None = None
    default_subject: Subject | None = None
    created_at: datetime
    project_count: int = 0
    # 汇总，项目卡片用：片段数、已生成数、已生成部分的总时长（秒）、最近一次修改文稿的时间
    segment_count: int = 0
    done_count: int = 0
    duration: float = 0.0
    updated_at: datetime | None = None


class GroupDetail(GroupOut):
    """项目工作台：项目信息 + 按顺序排的文稿 + 汇总的进度。"""

    projects: list[ProjectListItem] = Field(default_factory=list)
    stale_count: int = 0
    listen_count: int = 0
    busy_project_ids: list[int] = Field(default_factory=list)  # 有进行中生成任务的文稿


class GroupOrder(BaseModel):
    """项目里文稿的新顺序：须正好是这个项目的全部文稿。"""

    project_ids: list[int] = Field(min_length=1, max_length=1000)


class ProjectsMove(BaseModel):
    project_ids: list[int] = Field(min_length=1, max_length=1000)
    group_id: int | None = None  # null = 移出项目


class GroupSuggestion(BaseModel):
    """按标题前缀建议的分组：「金丝猴乐乐·试配·果果」等未分组文稿 → 项目「金丝猴乐乐」。"""

    name: str
    group_id: int | None = None  # 已有同名项目时直接归进去
    project_ids: list[int]
    titles: list[str]


class SourceCheck(BaseModel):
    """原文和片段对不对得上。"""

    pages: int = 0  # 原文里独占一行的【第 N 页】标记数
    coverage: float | None = None  # 原文正文被片段覆盖的比例（0–1）；没有片段时为空
    inline_markers: list[str] = Field(default_factory=list)  # 没有独占一行、不会被当作分页的标记


class SnapshotInfo(BaseModel):
    created_at: str
    source: str
    segment_count: int


class ProjectSection(BaseModel):
    """原文里独占一行的 【…】 结构标记（如【第 3 页】）切出的一节，与交付包 manifest 的 sections 一致。"""

    index: int  # 第几个标记，从 1 开始；没有片段的标记不列出，所以可能不连续
    label: str  # 标记里的文字，如「第 3 页」
    segment_ids: list[int]  # 落在这一节的片段，按顺序


class RoleOut(ORM):
    id: int
    name: str
    voice_id: int | None
    shared: bool = False  # 建在项目上、同项目各篇共用
    segment_count: int = 0  # 这篇文稿里由它说的段数


class RoleIn(BaseModel):
    name: str = Field(min_length=1, max_length=50)
    voice_id: int | None = None
    shared: bool = True  # 文稿在项目里时，建在项目上供各篇共用；不在项目里时忽略


class RolePatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=50)
    voice_id: int | None = None  # 显式传 null 清除音色


class DocRef(BaseModel):
    id: int
    title: str


class DocNeighbors(BaseModel):
    """文稿在所属项目里的位置：第几篇、共几篇、上一篇和下一篇（按项目里的顺序）。"""

    index: int
    total: int
    prev: DocRef | None = None
    next: DocRef | None = None


class ProjectOut(ProjectSummary):
    original_text: str
    group_name: str | None = None
    neighbors: DocNeighbors | None = None  # 不在项目里时为空
    roles: list[RoleOut] = Field(default_factory=list)
    snapshots: list[SnapshotInfo] = Field(default_factory=list)
    qc_summary: QCSummary = Field(default_factory=QCSummary)
    sections: list[ProjectSection] = Field(default_factory=list)
    source_check: SourceCheck = Field(default_factory=SourceCheck)
    segments: list[SegmentOut]


class SegmentsReplace(BaseModel):
    segments: list[SegmentDraft]


# ---- 生成任务 -------------------------------------------------------------
class GenerateIn(BaseModel):
    segment_ids: list[int] | None = None
    force: bool = False


class JobItemOut(ORM):
    id: int
    segment_id: int
    status: str
    error: str
    audio_id: int | None
    elapsed: float = 0.0


class JobOut(ORM):
    id: int
    project_id: int
    status: str
    force: bool
    total: int
    done: int
    failed: int
    error: str
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None
    eta_seconds: float | None = None
    items: list[JobItemOut]


ExportFormat = Literal["wav", "mp3", "zip", "package"]


# ---- 词典 -----------------------------------------------------------------
class DictEntryIn(BaseModel):
    word: str = Field(min_length=1, max_length=50)
    kind: EntryKind = "pinyin"
    pinyin: str = Field("", max_length=200)
    reading: str = Field("", max_length=200)
    category: str = "通用"
    note: str = ""
    enabled: bool = True
    priority: int = 0


class DictEntryPatch(BaseModel):
    word: str | None = Field(None, min_length=1, max_length=50)
    kind: EntryKind | None = None
    pinyin: str | None = Field(None, max_length=200)
    reading: str | None = Field(None, max_length=200)
    category: str | None = None
    note: str | None = None
    enabled: bool | None = None
    priority: int | None = None


class DictEntryOut(ORM):
    id: int
    word: str
    kind: str
    pinyin: str
    reading: str
    category: str
    note: str
    enabled: bool
    priority: int


class DictImportIn(BaseModel):
    entries: list[DictEntryIn]
    overwrite: bool = False


class DictImportOut(BaseModel):
    imported: int
    errors: list[str]


# ---- 项目一键生成 -----------------------------------------------------------
class GroupSkip(BaseModel):
    project_id: int
    title: str
    reason: str


class GroupGenerateOut(BaseModel):
    """项目一键生成：按项目里的顺序，给每篇还有没生成或待重新生成片段的文稿各建一个任务。"""

    jobs: list[JobOut] = Field(default_factory=list)
    skipped: list[GroupSkip] = Field(default_factory=list)  # 没法生成的文稿和原因（没分段、没选音色、正在生成）
    up_to_date: int = 0  # 已经都生成好、不用再生成的篇数


# ---- 项目专用读音 ---------------------------------------------------------------
class GroupDictEntryIn(BaseModel):
    word: str = Field(min_length=1, max_length=50)
    kind: EntryKind = "pinyin"
    pinyin: str = Field("", max_length=200)
    reading: str = Field("", max_length=200)
    note: str = Field("", max_length=500)
    enabled: bool = True


class GroupDictEntryPatch(BaseModel):
    word: str | None = Field(None, min_length=1, max_length=50)
    kind: EntryKind | None = None
    pinyin: str | None = Field(None, max_length=200)
    reading: str | None = Field(None, max_length=200)
    note: str | None = Field(None, max_length=500)
    enabled: bool | None = None


class GroupDictEntryOut(ORM):
    id: int
    word: str
    kind: str
    pinyin: str
    reading: str
    note: str
    enabled: bool
    global_entry: str | None = None  # 全局词典里同一个词的写法（被本条替换），没有为空
    segment_count: int = 0  # 本项目里原文含这个词的片段数


class GroupDictApplyOut(BaseModel):
    """把项目专用读音用到已有片段：按原文重新规范化含这些词的片段（保留读法替换、AI 和人工的提醒）。"""

    checked: int = 0  # 含项目词条的片段数
    updated: int = 0  # 朗读文本或读音标注因此变了的片段数（变了的会显示待重新生成）
    project_ids: list[int] = Field(default_factory=list)  # 有片段变了的文稿
