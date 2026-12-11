from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base


def utcnow() -> datetime:
    return datetime.now(UTC)


class Voice(Base):
    __tablename__ = "voices"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    description: Mapped[str] = mapped_column(Text, default="")
    engine_id: Mapped[str | None] = mapped_column(String(50), nullable=True)
    default_speed: Mapped[float] = mapped_column(Float, default=1.0)
    consent_note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    references: Mapped[list[VoiceReference]] = relationship(
        back_populates="voice", cascade="all, delete-orphan", order_by="VoiceReference.id"
    )


class VoiceReference(Base):
    __tablename__ = "voice_references"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    voice_id: Mapped[int] = mapped_column(ForeignKey("voices.id", ondelete="CASCADE"))
    audio_path: Mapped[str] = mapped_column(String(500))
    transcript: Mapped[str] = mapped_column(Text, default="")
    style: Mapped[str] = mapped_column(String(30), default="explanation")
    duration: Mapped[float] = mapped_column(Float, default=0.0)
    sample_rate: Mapped[int] = mapped_column(Integer, default=0)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)
    warnings: Mapped[list[Any]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    voice: Mapped[Voice] = relationship(back_populates="references")


class ProjectGroup(Base):
    """项目：把相关的文稿归在一起（如同一部剧的各集）。网页上叫「项目」，代码里 Project 指文稿。"""

    __tablename__ = "project_groups"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    description: Mapped[str] = mapped_column(Text, default="")
    # 项目默认设置：在项目里新建文稿时，没指定的项用这里的（各篇仍可单独改）
    default_voice_id: Mapped[int | None] = mapped_column(
        ForeignKey("voices.id", ondelete="SET NULL"), nullable=True
    )
    default_engine_id: Mapped[str | None] = mapped_column(String(50), nullable=True)
    default_kind: Mapped[str | None] = mapped_column(String(10), nullable=True)
    default_subject: Mapped[str | None] = mapped_column(String(20), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Role(Base):
    """情景剧的角色：名字 + 音色。

    文稿在项目里时，角色建在项目上（group_id），同一部剧的各集共用；没归项目的文稿用自己的角色（project_id）。
    两者只填一个。片段指定了角色就用角色的音色，没指定（旁白）用文稿的音色。
    """

    __tablename__ = "roles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    group_id: Mapped[int | None] = mapped_column(
        ForeignKey("project_groups.id", ondelete="CASCADE"), nullable=True, index=True
    )
    project_id: Mapped[int | None] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True
    )
    name: Mapped[str] = mapped_column(String(50))
    voice_id: Mapped[int | None] = mapped_column(ForeignKey("voices.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    original_text: Mapped[str] = mapped_column(Text, default="")
    mode: Mapped[str] = mapped_column(String(20), default="conservative")
    voice_id: Mapped[int | None] = mapped_column(
        ForeignKey("voices.id", ondelete="SET NULL"), nullable=True
    )
    engine_id: Mapped[str | None] = mapped_column(String(50), nullable=True)
    # 所属项目；删除项目时文稿保留，变为未分组
    group_id: Mapped[int | None] = mapped_column(
        ForeignKey("project_groups.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # 在项目里的顺序（小的在前，相同时按创建先后）；移进项目时排到最后
    position: Mapped[int] = mapped_column(Integer, default=0)
    # 文稿类型：lecture 讲课（单人）/ drama 情景剧（按「角色：台词」分角色，每个角色一个音色）
    kind: Mapped[str] = mapped_column(String(10), default="lecture")
    # 学科决定 ∥、Ω 等符号的读法：general / math / electrical
    subject: Mapped[str] = mapped_column(String(20), default="general")
    # 整体替换分段前的快照（最近几次），用于撤销 AI 或重新预处理的改动
    segment_snapshots: Mapped[list[Any]] = mapped_column(JSON, default=list)
    # 最近一次导出（网页导出或 AI 导出交付包），文稿列表据此显示「已导出」
    exported_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )

    segments: Mapped[list[Segment]] = relationship(
        back_populates="project", cascade="all, delete-orphan", order_by="Segment.idx"
    )


class Segment(Base):
    __tablename__ = "segments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    idx: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    source_text: Mapped[str] = mapped_column(Text, default="")
    # 说话的角色；空 = 旁白，用文稿音色
    role_id: Mapped[int | None] = mapped_column(ForeignKey("roles.id", ondelete="SET NULL"), nullable=True)
    style: Mapped[str] = mapped_column(String(30), default="explanation")
    emotion: Mapped[str] = mapped_column(String(30), default="calm")
    # 情绪控制：style 按风格挑参考录音（默认）/ vector 8 维情绪向量 / text 文字描述情绪
    emo_mode: Mapped[str] = mapped_column(String(10), default="style")
    emo_weight: Mapped[float | None] = mapped_column(Float, nullable=True)  # 情绪强度 0–1；空 = 按方式取默认值
    emo_vector: Mapped[list[float] | None] = mapped_column(JSON, nullable=True)  # 顺序见 schemas.EMOTION_KEYS
    emo_text: Mapped[str] = mapped_column(Text, default="")
    speed: Mapped[float] = mapped_column(Float, default=1.0)
    pause_after_ms: Mapped[int] = mapped_column(Integer, default=500)
    pronunciations: Mapped[list[Any]] = mapped_column(JSON, default=list)
    # 这一段的读法替换 [{word, reading}]：只改朗读文本 text（如生僻词「谵妄」读作同音的「沾旺」），
    # 字幕和清单仍用 source_text。旧库补列后为 NULL，按空列表处理
    readings: Mapped[list[Any] | None] = mapped_column(JSON, nullable=True, default=list)
    warnings: Mapped[list[Any]] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    current_audio_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # 人工已确认当前版本没问题（换版本或重新生成后清除）
    qc_ack: Mapped[bool] = mapped_column(Boolean, default=False)

    project: Mapped[Project] = relationship(back_populates="segments")
    audios: Mapped[list[SegmentAudio]] = relationship(
        back_populates="segment", cascade="all, delete-orphan", order_by="SegmentAudio.id"
    )


class SegmentAudio(Base):
    __tablename__ = "segment_audios"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    segment_id: Mapped[int] = mapped_column(ForeignKey("segments.id", ondelete="CASCADE"))
    cache_key: Mapped[str] = mapped_column(String(64), index=True)
    engine_id: Mapped[str] = mapped_column(String(50))
    engine_version: Mapped[str] = mapped_column(String(50), default="")
    reference_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    seed: Mapped[int] = mapped_column(Integer, default=0)
    synth_text: Mapped[str] = mapped_column(Text, default="")
    raw_path: Mapped[str] = mapped_column(String(500))
    processed_path: Mapped[str] = mapped_column(String(500))
    duration: Mapped[float] = mapped_column(Float, default=0.0)
    applied: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    warnings: Mapped[list[Any]] = mapped_column(JSON, default=list)
    # 实际送给模型的情绪向量（向量或文字描述方式；文字描述时是模型理解出的向量，已乘强度）
    emo_vector: Mapped[list[float] | None] = mapped_column(JSON, nullable=True)
    # 自动质检结果，见 services/qc/check.py
    qc: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    synth_seconds: Mapped[float] = mapped_column(Float, default=0.0)  # 引擎合成耗时（不含加载模型）
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    segment: Mapped[Segment] = relationship(back_populates="audios")


class Job(Base):
    __tablename__ = "jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    status: Mapped[str] = mapped_column(String(20), default="queued")
    force: Mapped[bool] = mapped_column(Boolean, default=False)
    total: Mapped[int] = mapped_column(Integer, default=0)
    done: Mapped[int] = mapped_column(Integer, default=0)
    failed: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    items: Mapped[list[JobItem]] = relationship(
        back_populates="job", cascade="all, delete-orphan", order_by="JobItem.id"
    )

    @property
    def eta_seconds(self) -> float | None:
        """按已完成片段的平均用时估算剩余时间；缓存命中（几乎不耗时）的片段不计入平均。"""
        if self.status not in ("queued", "running"):
            return None
        timed = [i.elapsed for i in self.items if i.status == "done" and i.elapsed >= 0.5]
        remaining = sum(1 for i in self.items if i.status in ("queued", "running"))
        if not timed or not remaining:
            return None
        return round(sum(timed) / len(timed) * remaining, 1)


class JobItem(Base):
    __tablename__ = "job_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"))
    segment_id: Mapped[int] = mapped_column(ForeignKey("segments.id", ondelete="CASCADE"))
    status: Mapped[str] = mapped_column(String(20), default="queued")
    error: Mapped[str] = mapped_column(Text, default="")
    audio_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    elapsed: Mapped[float] = mapped_column(Float, default=0.0)  # 本片段用时（含质检与重试）

    job: Mapped[Job] = relationship(back_populates="items")


class PronunciationEntry(Base):
    __tablename__ = "pronunciation_entries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    word: Mapped[str] = mapped_column(String(50), unique=True)
    # pinyin：多音字拼音标注；reading：整词读法替换（如 HOLD → hold）
    kind: Mapped[str] = mapped_column(String(10), default="pinyin")
    pinyin: Mapped[str] = mapped_column(String(200), default="")
    reading: Mapped[str] = mapped_column(String(200), default="")
    category: Mapped[str] = mapped_column(String(50), default="通用")
    note: Mapped[str] = mapped_column(Text, default="")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    priority: Mapped[int] = mapped_column(Integer, default=0)


class GroupPronunciation(Base):
    """项目专用读音：只在这个项目的文稿里生效，同一个词优先于全局词典（如医学科普里的 ECMO、PICC）。"""

    __tablename__ = "group_pronunciations"
    __table_args__ = (UniqueConstraint("group_id", "word"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    group_id: Mapped[int] = mapped_column(ForeignKey("project_groups.id", ondelete="CASCADE"), index=True)
    word: Mapped[str] = mapped_column(String(50))
    # 同全局词典：pinyin 多音字拼音标注；reading 整词读法替换（如 ECMO → E C M O）
    kind: Mapped[str] = mapped_column(String(10), default="pinyin")
    pinyin: Mapped[str] = mapped_column(String(200), default="")
    reading: Mapped[str] = mapped_column(String(200), default="")
    note: Mapped[str] = mapped_column(Text, default="")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AppSetting(Base):
    """可在网页上修改的设置（键值对），优先于 .env 中的同名配置。"""

    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[Any] = mapped_column(JSON, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
