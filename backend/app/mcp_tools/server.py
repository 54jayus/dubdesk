"""MCP 服务：Streamable HTTP（无状态、JSON 响应），挂在与网页同一个服务的 /mcp 上。

设计参考 Easy Exam 的 MCP 接入：
- 与网页共用同一个进程和数据库，AI 改的数据网页上立刻可见；
- 工具按「业务动作」划分，复用网页接口的同一套函数与校验；
- 参数校验和业务错误都返回能看懂的中文说明，交给 AI 自行修正；
- 删除文稿、删除音色、会删除已生成音频的操作要求 AI 先征得用户同意、带确认参数重试；整体替换分段前保留快照，网页上可撤销。

安全：独立的 MCP 令牌（Authorization: Bearer），可在网页「设置 → AI 接入」重新生成；
拒绝带 Origin 的浏览器请求，防止网页借用户浏览器访问本服务。
"""

from __future__ import annotations

import base64
import binascii
import functools
import json
import logging
import re
import secrets
import shutil
import tempfile
import threading
import time
import zipfile
from collections import deque
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import HTTPException
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp_types import ToolAnnotations
from pydantic import BaseModel, Field
from sqlalchemy import select
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Route

from app.api import group_resources as group_resources_api
from app.api import groups as groups_api
from app.api import projects as projects_api
from app.api import voices as voices_api
from app.core.config import APP_VERSION, get_settings
from app.core.db import session_scope
from app.engines.base import DEFAULT_EMO_WEIGHT, EMOTION_KEYS
from app.mcp_tools.guide import GUIDE, INSTRUCTIONS
from app.models import Job, Project, ProjectGroup, PronunciationEntry, Role, Segment, Voice
from app.schemas import (
    GroupDictEntryIn,
    GroupPatch,
    ProjectIn,
    ProjectPatch,
    Pronunciation,
    Reading,
    RoleIn,
    RolePatch,
    SegmentDraft,
    SegmentPatch,
    VoiceIn,
    VoicePatch,
)
from app.services import app_settings
from app.services import export as export_service
from app.services import roles as roles_service
from app.services.dictionary import check_entry, load_dictionary
from app.services.qc.risk import risk_hints
from app.services.text import fidelity
from app.services.text.pipeline import clean, finalize, find_headings, preprocess, strip_markers
from app.services.text.pronunciation import normalize_pinyin, reading_error, validate_pinyin
from app.services.text.segmenter import STYLE_EMOTION
from app.services.text.speakers import removable_parts

log = logging.getLogger(__name__)

MCP_PATH = "/mcp"
Style = Literal["explanation", "question", "emphasis", "example", "reasoning", "summary"]
Mode = Literal["conservative", "natural"]
EmotionKey = Literal["happy", "angry", "sad", "afraid", "disgusted", "melancholic", "surprised", "calm"]
EMOTION_DESC = ("情绪向量，只写用到的几项，0–1，如 {\"angry\": 0.7, \"surprised\": 0.2}。"
                "happy 高兴 / angry 生气 / sad 悲伤 / afraid 害怕 / disgusted 厌恶 / melancholic 低落 / surprised 惊讶 / calm 平静")
EMOTION_TEXT_DESC = "用一句话描述情绪（如「压着火气、咬牙说」），由模型理解成情绪；与 emotion 二选一"
EMOTION_WEIGHT_DESC = (f"情绪强度 0–1。不填用默认：按风格参考录音 {DEFAULT_EMO_WEIGHT['style']}，"
                       f"向量和文字描述 {DEFAULT_EMO_WEIGHT['vector']}；太大容易失真、音色变样")
READINGS_DESC = ("这一段的读法替换 {word, reading}：朗读时把 word 换成 reading，字幕和导出的 text 仍是 word。"
                 "用于模型不认识、锁拼音也读不对的生僻词，换成常用的同音字（谵妄 → 沾旺）；只影响这一段，"
                 "全文反复出现的词用 dictionary_add(kind=reading)")
CONFIRM_UNHINTED_DESC = ("锁定系统没有提示的位置时必须为 true 才采用（会标为需要试听）；"
                         "只在有可靠依据（词典、教材、试听确认读错）时使用。轻声锁定（「的、地、得」以外）即使为 true 也不采用")
SPEED_DESC = "语速倍率，默认 1.0，越大越快；一般用 0.85–1.15，用户要求明显放慢或加快时可到 0.5–2.0"
Subject = Literal["general", "math", "electrical"]
Kind = Literal["lecture", "drama"]
KIND_DESC = "lecture 讲课（单人）/ drama 情景剧（按「角色：台词」分角色，每个角色一个音色）"


# ---- 调用记录（网页「AI 接入」里显示最近的调用） -------------------------------
class CallLog:
    def __init__(self, size: int = 50) -> None:
        self._items: deque[dict[str, Any]] = deque(maxlen=size)
        self._lock = threading.Lock()

    def add(self, tool: str, ok: bool, message: str) -> None:
        with self._lock:
            self._items.appendleft(
                {"time": datetime.now(UTC).isoformat(), "tool": tool, "ok": ok, "message": message[:300]}
            )

    def items(self) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._items)


call_log = CallLog()


def _logged(fn: Callable[..., Any]) -> Callable[..., Any]:
    """记录调用；网页接口函数抛出的 HTTPException 转成工具错误（中文说明原样给 AI）。"""

    @functools.wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        try:
            result = fn(*args, **kwargs)
        except HTTPException as e:
            call_log.add(fn.__name__, False, str(e.detail))
            raise ToolError(str(e.detail)) from e
        except ToolError as e:
            call_log.add(fn.__name__, False, str(e))
            raise
        except Exception as e:
            call_log.add(fn.__name__, False, f"{type(e).__name__}: {e}")
            raise
        call_log.add(fn.__name__, True, "")
        return result

    return wrapper


# ---- 数据整理：只给 AI 需要的字段，减少上下文占用 ------------------------------
def _emotion_dict(vector: list[float] | None) -> dict[str, float]:
    return {k: round(v, 3) for k, v in zip(EMOTION_KEYS, vector or [], strict=False) if v > 0}


def _emotion_brief(seg: Segment) -> dict[str, Any] | None:
    """情绪设置偏离默认（按风格参考录音、默认强度）时才返回，减少上下文。"""
    if seg.emo_mode == "style" and seg.emo_weight is None:
        return None
    out: dict[str, Any] = {"mode": seg.emo_mode}
    if seg.emo_weight is not None:
        out["weight"] = seg.emo_weight
    if seg.emo_mode == "vector":
        out["vector"] = _emotion_dict(seg.emo_vector)
    if seg.emo_mode == "text":
        out["text"] = seg.emo_text or "（空：按朗读文本推断）"
    return out


def _emotion_fields(
    emotion: dict[str, float] | None, emotion_text: str | None, emotion_weight: float | None,
) -> dict[str, Any]:
    """工具参数 → 片段字段。给了 emotion 用向量方式，给了 emotion_text 用文字描述方式，都没给保持按风格。"""
    if emotion is not None and emotion_text is not None:
        raise ToolError("emotion（情绪向量）和 emotion_text（文字描述）只能给一个")
    out: dict[str, Any] = {}
    if emotion is not None:
        vec = [float(emotion.get(k, 0.0)) for k in EMOTION_KEYS]
        if not any(v > 0 for v in vec):
            raise ToolError("emotion 至少要有一项大于 0；不想控制情绪就不要传")
        out.update(emo_mode="vector", emo_vector=vec)
    elif emotion_text is not None:
        out.update(emo_mode="text", emo_text=emotion_text.strip())
    if emotion_weight is not None:
        out["emo_weight"] = emotion_weight
    return out


def _segment_brief(session: Any, seg: Segment) -> dict[str, Any]:
    out = projects_api._segment_out(session, seg)
    item: dict[str, Any] = {
        "id": seg.id, "idx": seg.idx, "source_text": seg.source_text, "text": seg.text,
        "style": seg.style, "speed": seg.speed, "pause_after_ms": seg.pause_after_ms,
        "status": seg.status,
    }
    if seg.role_id and (role := session.get(Role, seg.role_id)):
        item["role"] = role.name
    if emo := _emotion_brief(seg):
        item["emotion"] = emo
    if seg.pronunciations:
        item["pronunciations"] = seg.pronunciations
    if seg.readings:
        item["readings"] = seg.readings
    if seg.warnings:
        item["warnings"] = seg.warnings
    if out.qc_state:
        item["qc_state"] = out.qc_state
    if out.audio_stale:
        item["audio_stale"] = True  # 改过但还没重新生成
    if out.current_audio and out.current_audio.qc.get("asr"):
        asr = out.current_audio.qc["asr"]
        item["asr"] = {"heard": asr.get("text"), "status": asr.get("status"), "diffs": asr.get("diffs")}
        if advice := out.current_audio.qc.get("advice"):
            item["advice"] = advice
    if out.hints:
        item["hints"] = [{"kind": h.kind, "text": h.text, "note": h.note, **({"locks": [lk.model_dump() for lk in h.locks]} if h.locks else {})}
                         for h in out.hints]
    return item


def _project_brief(session: Any, p: Project, include_text: bool = True) -> dict[str, Any]:
    out = projects_api._project_out(session, p)
    data: dict[str, Any] = {
        "id": p.id, "title": p.title, "group_id": p.group_id, "kind": p.kind, "mode": p.mode, "subject": p.subject,
        "voice_id": p.voice_id, "segment_count": len(p.segments), "qc_summary": out.qc_summary.model_dump(),
        "web_path": f"/projects/{p.id}",
    }
    if out.roles:
        data["roles"] = [{"id": r.id, "name": r.name, "voice_id": r.voice_id, "shared": r.shared,
                          "segment_count": r.segment_count} for r in out.roles]
    if include_text:
        data["original_text"] = p.original_text
    data["segments"] = [_segment_brief(session, s) for s in p.segments]
    return data


# ---- 工具参数 ---------------------------------------------------------------
class SegmentInput(BaseModel):
    text: str = Field(min_length=1, max_length=500, description="这一段的原文（数字、公式、单位保持原写法）")
    role: str | None = Field(None, max_length=50, description=(
        "情景剧：说这段的角色名（不要把「张三：」写进 text）；旁白不填。没有的角色会自动新建，之后让用户选音色"))
    style: Style = Field("explanation", description="语气风格")
    speed: float = Field(1.0, ge=0.5, le=2.0, description=SPEED_DESC)
    pause_after_ms: int = Field(500, ge=0, le=3000, description="这一段之后的停顿（毫秒）")
    emotion: dict[EmotionKey, Annotated[float, Field(ge=0, le=1)]] | None = Field(None, description=EMOTION_DESC)
    emotion_text: str | None = Field(None, max_length=200, description=EMOTION_TEXT_DESC)
    emotion_weight: float | None = Field(None, ge=0, le=1, description=EMOTION_WEIGHT_DESC)
    notes: list[str] = Field(default_factory=list, max_length=5, description="提醒人工校对的事项")
    pronunciations: list[Pronunciation] = Field(
        default_factory=list, max_length=10,
        description="只给拿不准的多音字词：{word, pinyin}，pinyin 带声调数字，如 chong2 gen1",
    )
    readings: list[Reading] = Field(default_factory=list, max_length=10, description=READINGS_DESC)


def _pronunciation_error(p: Pronunciation, source: str) -> str | None:
    if p.word not in source:
        return f"读音标注的词「{p.word}」不在这一段的朗读文本里：{source[:40]}"
    err = validate_pinyin(p.word, p.pinyin)
    return f"「{p.word}」{err}" if err else None


def _check_pronunciations(prons: list[Pronunciation], source: str) -> list[dict[str, str]]:
    out = []
    for p in prons:
        if err := _pronunciation_error(p, source):
            raise ToolError(err)
        out.append({"word": p.word, "pinyin": normalize_pinyin(p.pinyin)})
    return out


UNHINTED_LOCK_PREFIX = projects_api.UNHINTED_LOCK_PREFIX
# 允许锁轻声的字：结构助词，模型偶尔读成 dí、dì
NEUTRAL_OK = set("的地得")


def _neutral_problem(lk: dict[str, str]) -> str | None:
    syllables = lk["pinyin"].split()
    if len(syllables) != len(lk["word"]):
        return None
    bad = [c for c, syl in zip(lk["word"], syllables, strict=True) if syl.endswith("5") and c not in NEUTRAL_OK]
    if bad:
        return (f"「{lk['word']}」= {lk['pinyin']} 锁了轻声（{'、'.join(bad)}）：模型按上下文自然会读轻，"
                "锁定反而读怪（试用中「为了」锁成 wei4 le5 读成「胃蕾」），未采用")
    return None


def _screen_locks(
    synth: str, dict_prons: list[dict[str, str]], locks: list[dict[str, str]], confirm_unhinted: bool,
) -> tuple[list[dict[str, str]], list[str], list[dict[str, str]]]:
    """AI 给的读音锁定过一遍服务端规则，返回 (采用的, 未采用的原因, 采用了但系统没有提示的)。

    系统有提示的位置、与词典一致的锁定照常采用；没有提示的锁定默认不采用（试用中「都有」「转回」「更好」
    这类锁定都让声调变怪），确有依据时带 confirm_unhinted=true 才采用并标为需要试听；
    轻声（「的、地、得」以外）没有提示时一律不采用。"""
    loose = _unhinted(synth, dict_prons, locks)
    from_dict = {(p["word"], p["pinyin"]) for p in dict_prons}
    accepted, skipped, confirmed = [], [], []
    for lk in locks:
        if lk not in loose or (lk["word"], lk["pinyin"]) in from_dict:
            accepted.append(lk)
        elif err := _neutral_problem(lk):
            skipped.append(err)
        elif confirm_unhinted:
            accepted.append(lk)
            confirmed.append(lk)
        else:
            skipped.append(f"「{lk['word']}」= {lk['pinyin']} 不是系统提示的位置，未采用：没有提示的词模型一般能读对，"
                           "锁定反而容易让声调变怪；确有依据（词典、教材）就带 confirm_unhinted=true 重新提交")
    return accepted, skipped, confirmed


def _unhinted_warning(lk: dict[str, str]) -> str:
    return (f"{UNHINTED_LOCK_PREFIX}AI 锁定了系统没有提示的读音「{lk['word']}」= {lk['pinyin']}，"
            "锁定可能让声调变怪，请重点听；不需要就清除锁定")


def _check_readings(readings: list[Reading], source: str) -> list[dict[str, str]]:
    out = []
    for r in readings:
        if err := reading_error(r.word, r.reading, source):
            raise ToolError(err)
        out.append({"word": r.word.strip(), "reading": r.reading.strip()})
    return out


def _unhinted(synth: str, prons: list[dict[str, str]], locks: list[dict[str, str]]) -> list[dict[str, str]]:
    """AI 锁定的词里，系统没有给出多音字提示的那些。试用中这类锁定反而让模型读怪了（「左边的」锁成轻声）。"""
    spots = [h["start"] for h in risk_hints(synth, prons) if h["kind"] == "polyphone"]
    out = []
    for lk in locks:
        hits = [m.start() for m in re.finditer(re.escape(lk["word"]), synth)]
        if not any(a <= i < a + len(lk["word"]) for a in hits for i in spots):
            out.append(lk)
    return out


def _drafts(
    session: Any, project: Project, segments: list[SegmentInput], confirm_unhinted: bool = False,
) -> tuple[list[SegmentDraft], list[tuple[int, str]], list[tuple[int, dict[str, str]]]]:
    """返回 (片段, 未采用的读音标注, 采用了但系统没有提示的锁定)。读音标注有误不拒绝整批写入：只跳过那一条，交回给 AI 单独修正，
    避免为一条标注重发全部分段（试用中整篇重发一次要两三分钟）。没有提示的锁定按 _screen_locks 的规则处理。"""
    dictionary = load_dictionary(session, project.group_id)
    drafts = []
    skipped: list[tuple[int, str]] = []
    unhinted: list[tuple[int, dict[str, str]]] = []
    for i, seg in enumerate(segments):
        source = seg.text.strip()
        readings = _check_readings(seg.readings, source)
        synth, prons, warns = finalize(source, dictionary, project.subject, readings)
        mine = []
        for p in seg.pronunciations:
            if err := _pronunciation_error(p, synth):
                skipped.append((i, err))
            else:
                mine.append({"word": p.word, "pinyin": normalize_pinyin(p.pinyin)})
        mine, rejected, loose = _screen_locks(synth, prons, mine, confirm_unhinted)
        skipped += [(i, err) for err in rejected]
        words = {p["word"] for p in mine}
        merged = [*mine, *[p for p in prons if p["word"] not in words]]
        unhinted += [(i, lk) for lk in loose]
        warns = [*warns, *[_unhinted_warning(lk) for lk in loose]]
        drafts.append(SegmentDraft(
            text=synth, source_text=source, role_name=seg.role, style=seg.style, emotion=STYLE_EMOTION[seg.style],
            **_emotion_fields(seg.emotion, seg.emotion_text, seg.emotion_weight),
            speed=seg.speed, pause_after_ms=seg.pause_after_ms,
            pronunciations=[Pronunciation(**p) for p in merged], readings=[Reading(**r) for r in readings],
            warnings=[f"AI 提示：{n}" for n in seg.notes] + warns,
        ))
    return drafts, skipped, unhinted


# ---- 工具 -----------------------------------------------------------------
def _reference_brief(r: Any) -> dict[str, Any]:
    return {"id": r.id, "style": r.style, "transcript": r.transcript, "duration": round(r.duration, 1),
            "sample_rate": r.sample_rate, "is_default": r.is_default, "warnings": list(r.warnings or [])}


def _voice_brief(v: Voice, refs: bool = True) -> dict[str, Any]:
    out: dict[str, Any] = {"id": v.id, "name": v.name, "description": v.description,
                           "default_speed": v.default_speed, "reference_count": len(v.references),
                           "reference_styles": sorted({r.style for r in v.references})}
    if refs:
        out["references"] = [_reference_brief(r) for r in v.references]
    if not v.references:
        out["note"] = "还没有参考录音，不能用于生成：用 add_voice_reference 添加"
    return out


def _register_tools(srv: MCPServer) -> None:
    ro = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)
    rw = ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=False)
    destructive = ToolAnnotations(read_only_hint=False, destructive_hint=True, open_world_hint=False)

    @srv.tool(title="查看操作指南", annotations=ro)
    @_logged
    def get_guide(
        topic: Annotated[Literal["overview", "preprocess", "drama", "pronunciation", "review"], Field(
            description="overview 概览 / preprocess 分段预处理规则 / drama 情景剧多角色 / pronunciation 读音 / review 质检与试听")] = "preprocess",
    ) -> str:
        """DubDesk 操作指南。第一次分段预处理前必须先读 preprocess。"""
        return GUIDE[topic]

    @srv.tool(title="列出文稿", annotations=ro)
    @_logged
    def list_projects(
        group_id: Annotated[int | None, Field(description="只列这个项目里的文稿（项目编号用 list_groups 查看）")] = None,
        ungrouped: Annotated[bool, Field(description="只列没归到任何项目的文稿")] = False,
    ) -> list[dict[str, Any]]:
        """列出文稿（最近修改的在前）：编号、标题、所属项目、片段数、已生成数。文稿多时先用 list_groups 找到项目再按项目列。"""
        with session_scope() as s:
            names = {g.id: g.name for g in s.scalars(select(ProjectGroup)).all()}
            return [
                {"id": x.id, "title": x.title, "group": names.get(x.group_id) if x.group_id else None,
                 "group_id": x.group_id, "subject": x.subject, "mode": x.mode,
                 "segment_count": x.segment_count, "done_count": x.done_count,
                 "updated_at": x.updated_at.isoformat()}
                for x in projects_api.list_projects(group_id=group_id, ungrouped=ungrouped, session=s)
            ]

    @srv.tool(title="列出项目", annotations=ro)
    @_logged
    def list_groups() -> list[dict[str, Any]]:
        """列出项目（文稿分组，如同一部剧的各集）：编号、名称、文稿篇数。"""
        with session_scope() as s:
            return [{"id": g.id, "name": g.name, "project_count": g.project_count} for g in groups_api.list_groups(s)]

    @srv.tool(title="查看项目", annotations=ro)
    @_logged
    def get_group(group_id: Annotated[int, Field(description="项目编号，list_groups 查看")]) -> dict[str, Any]:
        """项目概览：简介、默认设置、按项目里的顺序排的文稿和各篇进度、汇总进度、下一步该做哪篇、
        项目共用的角色、项目专用读音。处理一个项目前先看这个。"""
        with session_scope() as s:
            d = groups_api.get_group_detail(group_id, s)
            voices = {v.id: v.name for v in s.scalars(select(Voice))}
            docs = []
            nxt = None
            for p in d.projects:
                total, done = p.segment_count or 0, p.done_count or 0
                state = ("未分段" if not total else "待生成" if done < total or p.stale_count else
                         "待试听" if p.listen_count else "已导出" if p.exported_at else "可导出")
                docs.append({"id": p.id, "title": p.title, "kind": p.kind, "state": state, "segments": total,
                             "done": done, "stale": p.stale_count, "needs_listening": p.listen_count,
                             "duration": round(p.duration or 0, 1), "voice": voices.get(p.voice_id or 0)})
                if nxt is None and state in ("未分段", "待生成", "待试听"):
                    nxt = {"project_id": p.id, "title": p.title, "state": state}
            return {
                "id": d.id, "name": d.name, "description": d.description,
                "defaults": {"voice": voices.get(d.default_voice_id or 0), "voice_id": d.default_voice_id,
                             "engine_id": d.default_engine_id, "kind": d.default_kind, "subject": d.default_subject},
                "summary": {"documents": d.project_count, "segments": d.segment_count, "done": d.done_count,
                            "stale": d.stale_count, "needs_listening": d.listen_count,
                            "duration": round(d.duration or 0, 1), "generating": d.busy_project_ids},
                "next": nxt,
                "documents": docs,
                "roles": [{"id": r.id, "name": r.name, "voice": voices.get(r.voice_id or 0), "voice_id": r.voice_id,
                           "segments": r.segment_count} for r in group_resources_api.list_group_roles(group_id, s)],
                "pronunciations": [{"word": e.word, "kind": e.kind, "pinyin": e.pinyin, "reading": e.reading,
                                    "enabled": e.enabled, "segments": e.segment_count}
                                   for e in group_resources_api.list_group_dictionary(group_id, s)],
            }

    @srv.tool(title="修改项目", annotations=rw)
    @_logged
    def update_group(
        group_id: int,
        name: Annotated[str | None, Field(min_length=1, max_length=100, description="新项目名")] = None,
        description: Annotated[str | None, Field(max_length=2000, description="项目简介；传空串清除")] = None,
        default_voice_id: Annotated[int | None, Field(description="默认音色编号（list_voices）；0 表示不设默认")] = None,
        default_kind: Annotated[Kind | None, Field(description="默认文稿类型")] = None,
        default_subject: Annotated[Subject | None, Field(description="默认内容领域")] = None,
    ) -> dict[str, Any]:
        """改项目名、简介和默认设置。默认设置只影响之后在项目里新建的文稿，已建的不变。"""
        body: dict[str, Any] = {k: v for k, v in {"name": name, "description": description, "default_kind": default_kind,
                                                  "default_subject": default_subject}.items() if v is not None}
        if default_voice_id is not None:
            body["default_voice_id"] = default_voice_id or None
        if not body:
            raise ToolError("没有要修改的内容")
        with session_scope() as s:
            g = groups_api.update_group(group_id, GroupPatch(**body), s)
            return {"id": g.id, "name": g.name, "description": g.description, "default_voice_id": g.default_voice_id,
                    "default_kind": g.default_kind, "default_subject": g.default_subject}

    @srv.tool(title="新建项目", annotations=rw)
    @_logged
    def create_group(name: Annotated[str, Field(min_length=1, max_length=100)]) -> dict[str, Any]:
        """新建项目（文稿分组）。已有同名项目会报错，先用 list_groups 查看。"""
        with session_scope() as s:
            g = groups_api.create_group_named(s, name)
            return {"id": g.id, "name": g.name}

    @srv.tool(title="移动文稿到项目", annotations=rw)
    @_logged
    def move_projects(
        project_ids: Annotated[list[int], Field(min_length=1, max_length=1000)],
        group_id: Annotated[int | None, Field(description="目标项目编号；不填则移出项目（变为未分组）")] = None,
    ) -> dict[str, Any]:
        """把文稿归到项目里（只是整理，不改文稿内容，也不改它的修改时间）。"""
        with session_scope() as s:
            n = groups_api.move_projects(s, project_ids, group_id)
            g = s.get(ProjectGroup, group_id) if group_id else None
            return {"moved": n, "group": g.name if g else None}

    @srv.tool(title="查看文稿", annotations=ro)
    @_logged
    def get_project(
        project_id: int,
        include_text: Annotated[bool, Field(description="是否返回原文 original_text")] = True,
    ) -> dict[str, Any]:
        """文稿详情：原文、设置和全部片段（原文、朗读文本、风格、读音标注、质检结论与提示）。"""
        with session_scope() as s:
            return _project_brief(s, projects_api._get_project(s, project_id), include_text)

    @srv.tool(title="删除文稿", annotations=destructive)
    @_logged
    def delete_projects(
        project_ids: Annotated[list[int], Field(min_length=1, max_length=100)],
        confirm: Annotated[bool, Field(description="删除不可恢复。把要删的文稿列给用户、征得同意后才设为 true")] = False,
    ) -> dict[str, Any]:
        """永久删除文稿及其片段、生成的音频，网页上不能撤销。有一篇不存在或正在生成时，整批都不删。"""
        with session_scope() as s:
            targets = [projects_api._get_project(s, i) for i in dict.fromkeys(project_ids)]
            for p in targets:
                projects_api._ensure_idle(s, p)
            rows = [{"id": p.id, "title": p.title, "segment_count": len(p.segments),
                     "generated_count": sum(1 for seg in p.segments if seg.current_audio_id)} for p in targets]
            if not confirm:
                raise ToolError(
                    "未删除。将永久删除以下文稿及其音频，不能恢复：\n"
                    + "\n".join(f"#{r['id']}《{r['title']}》{r['segment_count']} 段，已生成 {r['generated_count']} 段"
                                for r in rows)
                    + "\n请先征得用户同意，再带 confirm=true 重试。")
            for r in rows:
                projects_api.delete_project(r["id"], s)
            return {"deleted": rows}

    @srv.tool(title="新建文稿", annotations=rw)
    @_logged
    def create_project(
        title: Annotated[str, Field(min_length=1, max_length=200)],
        text: Annotated[str, Field(min_length=1, max_length=50000, description="文稿全文")],
        subject: Annotated[Subject, Field(description="内容领域，决定 ∥、Ω 等符号的读法")] = "general",
        mode: Annotated[Mode, Field(description="conservative 逐字保留 / natural 允许口语化")] = "conservative",
        voice_id: Annotated[int | None, Field(description="音色编号，可用 list_voices 查看；不填则用项目的默认音色，也可稍后在网页上选")] = None,
        group_id: Annotated[int | None, Field(description="归到哪个项目（list_groups 查看，没有可先 create_group）")] = None,
        kind: Annotated[Kind, Field(description=KIND_DESC)] = "lecture",
    ) -> dict[str, Any]:
        """新建文稿，先按规则自动分段（可立即生成）。之后建议按 get_guide(preprocess) 的规则重新分段并用 set_segments 写回。"""
        with session_scope() as s:
            result = preprocess(text, mode, False, get_settings(), load_dictionary(s, group_id), subject=subject, kind=kind)
            drafts = [SegmentDraft(**seg.__dict__) for seg in result.segments]
            # 没给音色时不传：在项目里新建会用项目的默认音色
            body = ProjectIn(title=title, original_text=text, mode=mode, subject=subject, group_id=group_id, kind=kind,
                             segments=drafts, **({"voice_id": voice_id} if voice_id is not None else {}))
            out = projects_api.create_project(body, s)
            res: dict[str, Any] = {"id": out.id, "title": out.title, "kind": out.kind, "segment_count": len(out.segments),
                                   "web_path": f"/projects/{out.id}", "warnings": result.warnings}
            if out.roles:
                res["roles"] = [{"id": r.id, "name": r.name, "voice_id": r.voice_id} for r in out.roles]
            return res

    @srv.tool(title="写回分段", annotations=destructive)
    @_logged
    def set_segments(
        project_id: int,
        segments: Annotated[list[SegmentInput], Field(min_length=1, max_length=2000)],
        mode: Annotated[Mode | None, Field(description="不填则用文稿当前的模式")] = None,
        discard_audio: Annotated[bool, Field(
            description="文稿已有生成的音频时，替换分段会删除这些音频。征得用户同意后才设为 true")] = False,
        confirm_unhinted: Annotated[bool, Field(description=CONFIRM_UNHINTED_DESC)] = False,
    ) -> dict[str, Any]:
        """用你的分段整体替换文稿的片段。服务端校验没有漏改内容，再统一转换数字公式读法、应用词典。
        替换前的分段会保存为快照，用户可在网页上撤销。"""
        with session_scope() as s:
            p = projects_api._get_project(s, project_id)
            mode_ = mode or p.mode
            source, _markers = strip_markers(p.original_text)
            source = clean(source)
            headings = [h for h, _kind in find_headings(p.original_text)]  # 单独成行的页面名称、章节标题可以省略
            if p.kind == "drama":
                headings += removable_parts(source)  # 「张三：」这类说话人标记、（舞台说明）不用念
            texts = [seg.text for seg in segments]
            if source:
                problems = fidelity.check(source, texts, mode_, optional=headings)
                if problems:
                    detail = (fidelity.describe_differences(source, "".join(texts), optional=headings)
                              if mode_ == "conservative" else [])
                    raise ToolError("未通过内容校验，未写入：" + "；".join(problems)
                                    + ("\n差异位置：\n" + "\n".join(detail) if detail else ""))
            generated = sum(1 for seg in p.segments if seg.current_audio_id)
            if generated and not discard_audio:
                raise ToolError(
                    f"该文稿已有 {generated} 段生成了音频，替换分段会删除这些音频（相同文本再次生成时不会重复推理的缓存也会清除）。"
                    "请先征得用户同意，再带 discard_audio=true 重试；替换前的分段会保留快照，用户可在网页上撤销。"
                )
            drafts, skipped, unhinted = _drafts(s, p, segments, confirm_unhinted)
            if mode and mode != p.mode:
                p.mode = mode
            if not p.original_text:
                p.original_text = "\n".join(texts)
            created: list[Role] = []
            projects_api.replace_project_segments(s, p, drafts, "ai", created)
            warnings = [w for d in drafts for w in d.warnings
                        if not w.startswith(("AI 提示", UNHINTED_LOCK_PREFIX))]
            ordered = sorted(p.segments, key=lambda x: x.idx)
            ids = [seg.id for seg in ordered]
            out: dict[str, Any] = {
                "ok": True, "segment_count": len(drafts),
                "pronunciations": sum(len(d.pronunciations) for d in drafts),
                "warnings": warnings[:20], "web_path": f"/projects/{p.id}",
                "undo": "用户可在网页文稿页点「撤销」恢复替换前的分段",
                # 写回后的结果直接返回，不必再 get_project 核对（试用中 AI 写回后反复查看占了好几步）
                "segments": [{"id": seg.id, "text": seg.text,
                              **({"pronunciations": seg.pronunciations} if seg.pronunciations else {}),
                              **({"readings": seg.readings} if seg.readings else {}),
                              **({"hints": [h.text for h in hs]} if (hs := projects_api._segment_out(s, seg).hints) else {})}
                             for seg in ordered],
            }
            nexts = []
            if created:
                out["new_roles"] = [{"id": r.id, "name": r.name} for r in created]
            if missing := roles_service.missing_voices(s, p, ordered):
                nexts.append(f"{'、'.join(missing)}还没有音色：请问用户每个角色用哪个音色（list_voices），再用 set_role 设置")
            if skipped:
                out["skipped_pronunciations"] = [{"segment_id": ids[i], "index": i, "problem": err} for i, err in skipped]
                nexts.append("这几条读音标注未采用（格式有误，或不是系统提示的位置、锁了轻声）；"
                             "大多数不需要补，确有需要再用 update_segment 单独修正，不要重发全部分段")
            if unhinted:
                out["unhinted_locks"] = [{"segment_id": ids[i], "index": i, **lk} for i, lk in unhinted]
                nexts.append("unhinted_locks 是按 confirm_unhinted 采用的、系统没有提示的锁定，已标为需要试听")
            out["next"] = "；".join(nexts) if nexts else "已写入，结果见 segments，无需再 get_project 核对"
            return out

    @srv.tool(title="修改片段", annotations=rw)
    @_logged
    def update_segment(
        segment_id: int,
        text: Annotated[str | None, Field(min_length=1, max_length=500, description="新的原文；会重新规范化")] = None,
        style: Style | None = None,
        speed: Annotated[float | None, Field(ge=0.5, le=2.0, description=SPEED_DESC)] = None,
        pause_after_ms: Annotated[int | None, Field(ge=0, le=3000)] = None,
        pronunciations: Annotated[list[Pronunciation] | None, Field(
            max_length=10, description="替换这一段的读音标注；[] 清空")] = None,
        readings: Annotated[list[Reading] | None, Field(
            max_length=10, description=READINGS_DESC + "；替换这一段全部读法替换，[] 清空")] = None,
        confirm_unhinted: Annotated[bool, Field(description=CONFIRM_UNHINTED_DESC)] = False,
        emotion: Annotated[dict[EmotionKey, Annotated[float, Field(ge=0, le=1)]] | None, Field(
            description=EMOTION_DESC + "；传了就改用向量方式")] = None,
        emotion_text: Annotated[str | None, Field(max_length=200, description=EMOTION_TEXT_DESC + "；传了就改用文字描述方式")] = None,
        emotion_weight: Annotated[float | None, Field(ge=0, le=1, description=EMOTION_WEIGHT_DESC)] = None,
        reset_emotion: Annotated[bool, Field(description="恢复默认：按风格参考录音、默认强度")] = False,
        role: Annotated[str | None, Field(max_length=50, description="情景剧：改成哪个角色说；\"\" 改成旁白；没有的角色会新建")] = None,
    ) -> dict[str, Any]:
        """修改单个片段。改原文或读法替换后自动重新规范化；已生成的音频保留为历史版本，需要重新 generate。"""
        with session_scope() as s:
            seg = projects_api._get_segment(s, segment_id)
            data: dict[str, Any] = {}
            source = text.strip() if text is not None else seg.source_text
            if text is not None:
                data.update(text=text.strip(), renormalize=True)
            if readings is not None:
                data["readings"] = _check_readings(readings, source)
            confirmed: list[dict[str, str]] = []
            skipped: list[str] = []
            if style is not None:
                data.update(style=style, emotion=STYLE_EMOTION[style])
            if speed is not None:
                data["speed"] = speed
            if pause_after_ms is not None:
                data["pause_after_ms"] = pause_after_ms
            if pronunciations is not None:
                p_ = projects_api._get_project(s, seg.project_id)
                synth, dict_prons, _w = finalize(source, load_dictionary(s, p_.group_id), p_.subject,
                                                 data.get("readings", seg.readings))
                locks = _check_pronunciations(pronunciations, synth)
                data["pronunciations"], skipped, confirmed = _screen_locks(synth, dict_prons, locks, confirm_unhinted)
            if reset_emotion:
                if emotion is not None or emotion_text is not None or emotion_weight is not None:
                    raise ToolError("reset_emotion 不能和 emotion / emotion_text / emotion_weight 一起用")
                data.update(emo_mode="style", emo_weight=None)
            data.update(_emotion_fields(emotion, emotion_text, emotion_weight))
            if role is not None:
                p = projects_api._get_project(s, seg.project_id)
                data["role_id"] = roles_service.resolve_role(s, p, role, None)
            if not data:
                raise ToolError("没有要修改的内容")
            projects_api.update_segment(segment_id, SegmentPatch(**data), s)
            s.refresh(seg)
            if confirmed:
                seg.warnings = [*seg.warnings, *[_unhinted_warning(lk) for lk in confirmed]]
                s.commit()
                s.refresh(seg)
            out = _segment_brief(s, seg)
            if skipped:
                out["skipped_pronunciations"] = skipped
            return out

    @srv.tool(title="预览读法", annotations=ro)
    @_logged
    def preview_reading(
        text: Annotated[str, Field(min_length=1, max_length=50000, description="可以一次传入全文")],
        subject: Subject = "general",
        readings: Annotated[list[Reading] | None, Field(
            max_length=20, description="试用的读法替换（不保存），看换成同音字后的朗读文本")] = None,
        group_id: Annotated[int | None, Field(description="文稿所在项目：同时应用项目专用读音（list_group_dictionary 查看）")] = None,
    ) -> dict[str, Any]:
        """查看文字实际会怎么读：规范化后的朗读文本、会应用的读音标注、需要留意的提示（多音字、字母串）。
        建议分段前对全文调用一次：hints 只出现在模型可能读错的位置，context 是提示所在的上下文。"""
        with session_scope() as s:
            synth, prons, warns = finalize(text, load_dictionary(s, group_id), subject,
                                           [r.model_dump() for r in readings or []])
        hints = [{"kind": h["kind"], "text": h["text"], "context": synth[max(0, h["start"] - 10):h["end"] + 10].replace("\n", " "),
                  "note": h["note"], **({"locks": h["locks"]} if h.get("locks") else {})}
                 for h in risk_hints(synth, prons)]
        return {"text": synth, "pronunciations": prons, "warnings": warns, "hints": hints}

    @srv.tool(title="列出音色", annotations=ro)
    @_logged
    def list_voices() -> list[dict[str, Any]]:
        """列出可用音色：编号、名称、参考录音的风格。"""
        with session_scope() as s:
            voices = s.scalars(select(Voice).order_by(Voice.id)).all()
            return [_voice_brief(v, refs=False) for v in voices]

    @srv.tool(title="新建音色", annotations=rw)
    @_logged
    def create_voice(
        name: Annotated[str, Field(min_length=1, max_length=100)],
        consent_note: Annotated[str, Field(min_length=2, max_length=500, description=(
            "声音主人的授权说明：谁、何时、同意用于什么。必须由用户提供，不要自己编写；用户没说就先问"))],
        description: Annotated[str, Field(max_length=500)] = "",
        default_speed: Annotated[float, Field(ge=0.5, le=2.0)] = 1.0,
    ) -> dict[str, Any]:
        """新建一个克隆音色（还没有参考录音）。接着用 add_voice_reference 上传参考录音，至少一段才能用于生成。"""
        with session_scope() as s:
            if s.scalars(select(Voice).where(Voice.name == name.strip())).first():
                raise ToolError(f"已有同名音色「{name.strip()}」，用 list_voices 查看编号；确实要新建请换个名字")
            v = voices_api.create_voice(
                VoiceIn(name=name.strip(), description=description, default_speed=default_speed,
                        consent_note=consent_note.strip()), s)
            return _voice_brief(v)

    @srv.tool(title="修改音色", annotations=rw)
    @_logged
    def update_voice(
        voice_id: int,
        name: Annotated[str | None, Field(min_length=1, max_length=100)] = None,
        description: Annotated[str | None, Field(max_length=500, description="\"\" 清空")] = None,
        consent_note: Annotated[str | None, Field(min_length=2, max_length=500, description=(
            "授权说明，整段替换。内容须由用户提供或确认，不要自己编写授权事实"))] = None,
        default_speed: Annotated[float | None, Field(ge=0.5, le=2.0)] = None,
    ) -> dict[str, Any]:
        """修改音色的名称、描述、授权说明或默认语速；只改传了的项，参考录音不变。"""
        data: dict[str, Any] = {k: v for k, v in {
            "name": name.strip() if name is not None else None,
            "description": description,
            "consent_note": consent_note.strip() if consent_note is not None else None,
            "default_speed": default_speed,
        }.items() if v is not None}
        if not data:
            raise ToolError("没有要修改的内容")
        with session_scope() as s:
            if "name" in data and s.scalars(
                    select(Voice).where(Voice.name == data["name"], Voice.id != voice_id)).first():
                raise ToolError(f"已有同名音色「{data['name']}」")
            v = voices_api.update_voice(voice_id, VoicePatch(**data), s)
            return {**_voice_brief(v), "consent_note": v.consent_note}

    @srv.tool(title="删除音色", annotations=destructive)
    @_logged
    def delete_voices(
        voice_ids: Annotated[list[int], Field(min_length=1, max_length=100)],
        confirm: Annotated[bool, Field(description="删除不可恢复。把要删的音色和使用情况告诉用户、征得同意后才设为 true")] = False,
    ) -> dict[str, Any]:
        """永久删除音色及其参考录音。用着它的文稿和角色会变成没有音色，已生成的音频保留。
        有一个不存在、或正在用它生成时，整批都不删。"""
        with session_scope() as s:
            targets = [voices_api._get_voice(s, i) for i in dict.fromkeys(voice_ids)]
            ids = {v.id for v in targets}
            for job in s.scalars(select(Job).where(Job.status.in_(("queued", "running")))).all():
                p = s.get(Project, job.project_id)
                for item in job.items:
                    seg = s.get(Segment, item.segment_id)
                    if (voice := roles_service.voice_for(s, p, seg)) and voice.id in ids:
                        raise ToolError(f"音色「{voice.name}」正在生成任务 #{job.id} 里使用，等任务完成后再删")
            rows = []
            for v in targets:
                projects = s.scalars(select(Project).where(Project.voice_id == v.id).order_by(Project.id)).all()
                roles = s.scalars(select(Role).where(Role.voice_id == v.id).order_by(Role.id)).all()
                rows.append({"id": v.id, "name": v.name, "reference_count": len(v.references),
                             "used_by_projects": [{"id": p.id, "title": p.title} for p in projects],
                             "used_by_roles": [{"id": r.id, "name": r.name} for r in roles]})
            if not confirm:
                lines = []
                for r in rows:
                    used = [f"文稿 #{p['id']}《{p['title']}》" for p in r["used_by_projects"]]
                    used += [f"角色「{x['name']}」(#{x['id']})" for x in r["used_by_roles"]]
                    lines.append(f"#{r['id']}「{r['name']}」{r['reference_count']} 段参考录音；"
                                 + ("正在被使用：" + "、".join(used[:10]) + (f" 等 {len(used)} 处" if len(used) > 10 else "")
                                    if used else "没有文稿或角色在用"))
                raise ToolError("未删除。将永久删除以下音色和参考录音，不能恢复：\n" + "\n".join(lines)
                                + "\n请先征得用户同意，再带 confirm=true 重试。")
            for r in rows:
                voices_api.delete_voice(r["id"], s)
            return {"deleted": rows}

    @srv.tool(title="添加参考录音", annotations=rw)
    @_logged
    def add_voice_reference(
        voice_id: int,
        transcript: Annotated[str, Field(max_length=1000, description="录音的逐字稿；不填会影响部分模型的克隆效果")] = "",
        style: Annotated[Style, Field(description="这段录音的说话风格，生成时按片段风格挑参考录音")] = "explanation",
        is_default: Annotated[bool, Field(description="设为默认参考录音（音色的第一段自动成为默认）")] = False,
        server_path: Annotated[str | None, Field(description=(
            "DubDesk 服务器上的音频文件绝对路径。你和 DubDesk 在同一台电脑上时用这个"))] = None,
        audio_base64: Annotated[str | None, Field(description=(
            "音频文件内容的 base64，须同时给 filename。只适合几十 KB 的小文件（内容要经过你的上下文）；"
            "大文件在另一台机器上时改用 get_reference_upload_url"))] = None,
        filename: Annotated[str | None, Field(description="配合 audio_base64，用来判断格式，如 ref.mp3")] = None,
    ) -> dict[str, Any]:
        """给音色添加一段参考录音（wav/mp3/flac/m4a/ogg，3–30 秒，建议 8–15 秒干净人声）。

        音频二选一：server_path（服务器上的文件）或 audio_base64 + filename。
        文件在你这边且较大时，先用 get_reference_upload_url 拿上传地址，再用 curl 上传。
        返回时长、采样率和质量提醒（削波、静音过多、太长等），有提醒时转告用户。"""
        if (server_path is None) == (audio_base64 is None):
            raise ToolError("server_path 和 audio_base64 要给且只给一个；大文件在另一台机器上时用 get_reference_upload_url")
        limit = get_settings().max_upload_mb * 1024 * 1024
        with session_scope() as s:
            voice = voices_api._get_voice(s, voice_id)
            if server_path is not None:
                src = Path(server_path).expanduser()
                if not src.is_absolute():
                    raise ToolError("server_path 须是绝对路径")
                voices_api.check_ext(src.name)
                if not src.is_file():
                    raise ToolError(f"服务器上找不到文件 {src}（DubDesk 和你不在同一台电脑时改用 get_reference_upload_url）")
                if src.stat().st_size > limit:
                    raise ToolError(f"文件超过 {get_settings().max_upload_mb} MB")
                ref = voices_api.save_reference(s, voice, src, transcript, style, is_default)
            else:
                ext = voices_api.check_ext(filename or "")
                try:
                    data = base64.b64decode(re.sub(r"^data:[^,]*,", "", audio_base64.strip()), validate=True)
                except (binascii.Error, ValueError) as e:
                    raise ToolError(f"audio_base64 不是有效的 base64：{e}") from e
                if len(data) > limit:
                    raise ToolError(f"文件超过 {get_settings().max_upload_mb} MB")
                with tempfile.TemporaryDirectory(dir=voices_api._tmp_dir()) as td:
                    src = Path(td) / f"upload{ext}"
                    src.write_bytes(data)
                    ref = voices_api.save_reference(s, voice, src, transcript, style, is_default)
            return {"voice": _voice_brief(voice), "added": _reference_brief(ref)}

    @srv.tool(title="获取参考录音上传地址", annotations=rw)
    @_logged
    def get_reference_upload_url(
        voice_id: int,
        ctx: Context,
        transcript: Annotated[str, Field(max_length=1000, description="录音的逐字稿")] = "",
        style: Style = "explanation",
        is_default: bool = False,
    ) -> dict[str, Any]:
        """音频文件在你这边（不在 DubDesk 服务器上）时用：返回一次性上传地址，用 curl 以 multipart 字段 file 上传。

        地址带随机密钥，不需要令牌，1 小时内有效、只能用一次；上传成功后响应里就是 add_voice_reference 的结果。"""
        with session_scope() as s:
            voices_api._get_voice(s, voice_id)
        key = uploads.create(voice_id, transcript, style, is_default)
        host = (ctx.headers or {}).get("host")
        url = f"http://{host}{UPLOADS_PATH}/{key}" if host else f"{UPLOADS_PATH}/{key}"
        return {"upload_url": url, "expires_in_minutes": UPLOADS_TTL_MINUTES,
                "example": f'curl -F "file=@参考录音.wav" {url}',
                "max_mb": get_settings().max_upload_mb}

    @srv.tool(title="设置文稿", annotations=rw)
    @_logged
    def update_project(
        project_id: int,
        title: Annotated[str | None, Field(min_length=1, max_length=200)] = None,
        voice_id: int | None = None,
        subject: Subject | None = None,
        mode: Mode | None = None,
        kind: Annotated[Kind | None, Field(description=KIND_DESC)] = None,
    ) -> dict[str, Any]:
        """修改文稿标题、音色（情景剧里是旁白的音色）、内容领域、模式或类型。"""
        data = {k: v for k, v in {"title": title, "voice_id": voice_id, "subject": subject, "mode": mode,
                                  "kind": kind}.items() if v is not None}
        if not data:
            raise ToolError("没有要修改的内容")
        with session_scope() as s:
            out = projects_api.update_project(project_id, ProjectPatch(**data), s)
            return {"id": out.id, "title": out.title, "kind": out.kind, "voice_id": out.voice_id,
                    "subject": out.subject, "mode": out.mode}

    @srv.tool(title="列出角色", annotations=ro)
    @_logged
    def list_roles(project_id: int) -> list[dict[str, Any]]:
        """情景剧文稿能用的角色：名字、音色、是否项目共用（同项目各篇共用）、本篇里说了几段。"""
        with session_scope() as s:
            voices = {v.id: v.name for v in s.scalars(select(Voice)).all()}
            return [{"id": r.id, "name": r.name, "voice_id": r.voice_id, "voice": voices.get(r.voice_id or 0),
                     "shared": r.shared, "segment_count": r.segment_count}
                    for r in projects_api.list_roles(project_id, s)]

    @srv.tool(title="设置角色", annotations=rw)
    @_logged
    def set_role(
        project_id: int,
        name: Annotated[str, Field(min_length=1, max_length=50, description="角色名；没有就新建")],
        voice_id: Annotated[int | None, Field(description="角色的音色（list_voices 查看）；不填则不改")] = None,
        new_name: Annotated[str | None, Field(min_length=1, max_length=50, description="改名")] = None,
    ) -> dict[str, Any]:
        """新建角色或修改角色的音色、名字。文稿在项目里时，新角色建在项目上，同项目各篇共用。
        换了音色的角色，已生成的音频会显示待重新生成。音色要由用户决定，不要自己随便指定。"""
        with session_scope() as s:
            p = projects_api._get_project(s, project_id)
            role = roles_service.find_role(s, p, name)
            if role is None:
                if new_name:
                    raise ToolError(f"没有角色「{name}」，不能改名；新建角色直接用 name")
                out = projects_api.create_role(project_id, RoleIn(name=name, voice_id=voice_id), s)
                created = True
            else:
                patch: dict[str, Any] = {}
                if voice_id is not None:
                    patch["voice_id"] = voice_id
                if new_name:
                    patch["name"] = new_name
                if not patch:
                    raise ToolError("没有要修改的内容")
                out = projects_api.update_role(project_id, role.id, RolePatch(**patch), s)
                created = False
            return {"id": out.id, "name": out.name, "voice_id": out.voice_id, "shared": out.shared, "created": created}

    @srv.tool(title="生成语音", annotations=rw)
    @_logged
    def generate(
        project_id: int,
        segment_ids: Annotated[list[int] | None, Field(description="只生成这些片段；不填则生成全部")] = None,
        force: Annotated[bool, Field(description="忽略缓存重新合成")] = False,
    ) -> dict[str, Any]:
        """提交生成任务（GPU 串行执行，自动质检）。返回任务编号，用 get_job 查看进度。文稿须先设置音色。"""
        with session_scope() as s:
            p = projects_api._get_project(s, project_id)
            targets = [seg for seg in p.segments if segment_ids is None or seg.id in segment_ids]
            if missing := roles_service.missing_voices(s, p, targets):
                raise ToolError(
                    f"{'、'.join(missing)}还没有音色：先用 list_voices 查看，旁白用 update_project 设置 voice_id，"
                    "角色用 set_role 设置 voice_id")
            job = projects_api._submit(s, p, segment_ids, force)
            return {"job_id": job.id, "total": job.total, "status": job.status}

    @srv.tool(title="生成整个项目", annotations=rw)
    @_logged
    def generate_group(group_id: Annotated[int, Field(description="项目编号，list_groups 查看")]) -> dict[str, Any]:
        """按项目里的顺序，给每篇还有没生成或改过待重新生成片段的文稿各提交一个生成任务（只生成这些片段）。
        没分段、缺音色、正在生成的文稿会跳过并说明原因。用 get_job 查看各任务进度。"""
        with session_scope() as s:
            out = groups_api.generate_group(group_id, s)
            titles = {p.id: p.title for p in s.scalars(select(Project).where(Project.group_id == group_id))}
            return {
                "jobs": [{"job_id": j.id, "project_id": j.project_id, "title": titles.get(j.project_id), "total": j.total}
                         for j in out.jobs],
                "skipped": [x.model_dump() for x in out.skipped],
                "up_to_date": out.up_to_date,
            }

    @srv.tool(title="查看任务", annotations=ro)
    @_logged
    def get_job(job_id: int) -> dict[str, Any]:
        """生成任务的进度：状态、完成数、失败数、预计剩余秒数。"""
        with session_scope() as s:
            job = s.get(Job, job_id)
            if job is None:
                raise ToolError("任务不存在")
            failed = [{"segment_id": i.segment_id, "error": i.error} for i in job.items if i.status == "failed"]
            return {"job_id": job.id, "project_id": job.project_id, "status": job.status, "total": job.total,
                    "done": job.done, "failed": job.failed, "eta_seconds": job.eta_seconds, "error": job.error,
                    "failed_items": failed[:20]}

    @srv.tool(title="查词典", annotations=ro)
    @_logged
    def dictionary_search(query: Annotated[str, Field(max_length=50, description="词语；空则列出全部")] = "") -> list[dict[str, Any]]:
        """查发音词典（对所有文稿生效的读音标注与读法替换）。"""
        with session_scope() as s:
            stmt = select(PronunciationEntry).order_by(PronunciationEntry.word)
            if query:
                stmt = stmt.where(PronunciationEntry.word.contains(query))
            return [
                {"word": e.word, "kind": e.kind, "pinyin": e.pinyin, "reading": e.reading, "category": e.category,
                 "note": e.note, "enabled": e.enabled}
                for e in s.scalars(stmt.limit(200)).all()
            ]

    @srv.tool(title="导出交付包", annotations=rw)
    @_logged
    def export_package(
        project_id: int,
        ctx: Context,
        allow_stale: Annotated[bool, Field(description="有片段改过还没重新生成时仍然导出（会用旧音频）。须先征得用户同意")] = False,
    ) -> dict[str, Any]:
        """把文稿导出为交付包（整篇音频 + 按页时间轴 manifest.json + SRT 字幕 + 分段音频），格式见 docs/export-format.md。

        全部片段生成后才能导出。返回一次性下载地址（地址本身带随机密钥，24 小时内直接 GET 即可，不需要令牌；也可以发给用户用浏览器打开）、
        服务端文件路径，以及时长、分页时间、质检概况。每篇文稿保留最近 3 个交付包。
        """
        with session_scope() as s:
            p = projects_api._get_project(s, project_id)
            parts = projects_api._export_parts(s, p)
            stale = [x.segment.idx + 1 for x in parts if projects_api._segment_out(s, x.segment).audio_stale]
            if stale and not allow_stale:
                raise ToolError(
                    f"第 {', '.join(map(str, stale[:20]))} 段改过还没重新生成，导出的会是旧音频。"
                    "先用 generate 生成这些片段；用户同意用旧音频时再传 allow_stale=true")
            listen = [x.segment.idx + 1 for x in parts if _needs_listening(projects_api._segment_out(s, x.segment))]
            voice = s.get(Voice, p.voice_id) if p.voice_id else None
            name = f"p{p.id}_{datetime.now().strftime('%Y%m%d-%H%M%S')}_{secrets.token_hex(16)}.zip"
            work = Path(tempfile.mkdtemp(dir=_exports_dir().parent / "tmp"))
            try:
                zpath = export_service.write_package(p, parts, voice.name if voice else None, work, "package")
                dst = _exports_dir() / name
                shutil.move(str(zpath), dst)
                manifest = export_service.build_manifest(p, parts, voice.name if voice else None, None)
            finally:
                shutil.rmtree(work, ignore_errors=True)
            _prune_exports(p.id)
            projects_api.mark_exported(s, p)
        host = (ctx.headers or {}).get("host")
        qc: dict[str, int] = {}
        for seg in manifest["segments"]:
            qc[seg["qc"]] = qc.get(seg["qc"], 0) + 1
        out: dict[str, Any] = {
            "download_url": f"http://{host}{EXPORTS_PATH}/{name}" if host else f"{EXPORTS_PATH}/{name}",
            "download_note": f"直接 GET 即可（如 curl -o 文件名.zip 地址），{EXPORTS_TTL_HOURS} 小时内有效；也可以把地址发给用户在浏览器里打开",
            "server_path": str(dst),
            "size_mb": round(dst.stat().st_size / 1e6, 1),
            "duration": manifest["audio"]["duration"],
            "segments": len(manifest["segments"]),
            "sections": [{"label": x["label"], "start": x["start"], "end": x["end"]} for x in manifest["sections"]],
            "qc": qc,
        }
        if stale:
            out["stale_segments"] = stale
        if listen:
            out["needs_listening"] = listen
            out["note"] = f"还有 {len(listen)} 段没人工试听（第 {', '.join(map(str, listen[:20]))} 段），交给用户前请提醒"
        return out

    @srv.tool(title="导出项目交付包", annotations=rw)
    @_logged
    def export_group_package(
        group_id: Annotated[int, Field(description="项目编号，list_groups 查看")],
        ctx: Context,
        gap_ms: Annotated[int, Field(ge=0, le=10000, description="整片音频里篇与篇之间的空白（毫秒）")] = 1000,
        allow_stale: Annotated[bool, Field(description="有片段改过还没重新生成时仍然导出（会用旧音频）。须先征得用户同意")] = False,
    ) -> dict[str, Any]:
        """把整个项目导出为项目交付包：按项目里的顺序每篇一个交付包目录，外加整片音频 full.wav、整片字幕 full.srt
        和索引 project.json，格式见 docs/export-format.md。须每篇都已全部生成。
        返回一次性下载地址（24 小时内直接 GET 即可，不需要令牌）、服务端文件路径和各篇时长。每个项目保留最近 3 个。"""
        with session_scope() as s:
            g, docs = groups_api.group_export_docs(s, group_id)
            stale = [d.project.title for d in docs
                     if any(projects_api._segment_out(s, x.segment).audio_stale for x in d.parts)]
            if stale and not allow_stale:
                raise ToolError(
                    f"{'、'.join(f'「{t}」' for t in stale[:10])}有片段改过还没重新生成，导出的会是旧音频。"
                    "先用 generate_group 生成；用户同意用旧音频时再传 allow_stale=true")
            listen = [d.project.title for d in docs
                      if any(_needs_listening(projects_api._segment_out(s, x.segment)) for x in d.parts)]
            name = f"g{g.id}_{datetime.now().strftime('%Y%m%d-%H%M%S')}_{secrets.token_hex(16)}.zip"
            work = Path(tempfile.mkdtemp(dir=_exports_dir().parent / "tmp"))
            try:
                zpath = export_service.write_group_package(g, docs, work, "package", gap_ms)
                dst = _exports_dir() / name
                shutil.move(str(zpath), dst)
                with zipfile.ZipFile(dst) as zf:
                    index = json.loads(zf.read("project.json"))
            finally:
                shutil.rmtree(work, ignore_errors=True)
            _prune_exports(g.id, "g")
            for d in docs:
                projects_api.mark_exported(s, d.project)
        host = (ctx.headers or {}).get("host")
        out: dict[str, Any] = {
            "download_url": f"http://{host}{EXPORTS_PATH}/{name}" if host else f"{EXPORTS_PATH}/{name}",
            "download_note": f"直接 GET 即可（如 curl -o 文件名.zip 地址），{EXPORTS_TTL_HOURS} 小时内有效；也可以把地址发给用户在浏览器里打开",
            "server_path": str(dst),
            "size_mb": round(dst.stat().st_size / 1e6, 1),
            "duration": index["full"]["duration"],
            "documents": [{"title": d["title"], "dir": d["dir"], "start": d["start"], "end": d["end"]}
                          for d in index["documents"]],
        }
        if stale:
            out["stale_documents"] = stale
        if listen:
            out["needs_listening"] = listen
            out["note"] = f"{'、'.join(f'「{t}」' for t in listen[:10])}还有片段没人工试听，交给用户前请提醒"
        return out

    @srv.tool(title="加入词典", annotations=rw)
    @_logged
    def dictionary_add(
        word: Annotated[str, Field(min_length=1, max_length=50)],
        note: Annotated[str, Field(min_length=2, max_length=200, description="读法出处或理由（必填）")],
        kind: Annotated[Literal["pinyin", "reading"], Field(
            description="pinyin 多音字拼音标注 / reading 整词读法替换")] = "pinyin",
        pinyin: Annotated[str, Field(max_length=200, description="kind=pinyin 时必填，如 chong2 gen1")] = "",
        reading: Annotated[str, Field(max_length=200, description="kind=reading 时必填")] = "",
        category: Annotated[str, Field(max_length=50)] = "AI 添加",
    ) -> dict[str, Any]:
        """加入发音词典，对所有文稿生效（已有片段需重新预处理或修改后才会应用）。
        只收反复出现、模型又容易读错的词；常用词不要加。"""
        error, pinyin_, reading_ = check_entry(word.strip(), kind, pinyin, reading)
        if error:
            raise ToolError(error)
        with session_scope() as s:
            if s.scalars(select(PronunciationEntry).where(PronunciationEntry.word == word.strip())).first():
                raise ToolError(f"词典里已有「{word}」，可让用户在网页「发音词典」中修改")
            s.add(PronunciationEntry(word=word.strip(), kind=kind, pinyin=pinyin_, reading=reading_,
                                     category=category, note=note))
            s.commit()
        return {"ok": True, "word": word.strip(), "kind": kind, "pinyin": pinyin_, "reading": reading_}

    @srv.tool(title="加入项目读音", annotations=rw)
    @_logged
    def add_group_pronunciation(
        group_id: Annotated[int, Field(description="项目编号，list_groups 查看")],
        word: Annotated[str, Field(min_length=1, max_length=50)],
        note: Annotated[str, Field(min_length=2, max_length=200, description="读法出处或理由（必填）")],
        kind: Annotated[Literal["pinyin", "reading"], Field(
            description="pinyin 多音字拼音标注 / reading 整词读法替换（如 ECMO 读作 E C M O）")] = "pinyin",
        pinyin: Annotated[str, Field(max_length=200, description="kind=pinyin 时必填，如 chong2 gen1")] = "",
        reading: Annotated[str, Field(max_length=200, description="kind=reading 时必填")] = "",
    ) -> dict[str, Any]:
        """加入项目专用读音：只在这个项目的文稿里生效，同一个词优先于全局词典。适合只在这个题材里出现、
        或在这个题材里读法不同的词（医学、专业缩写）。已有片段要用 apply_group_pronunciations 才会重新标注。"""
        with session_scope() as s:
            e = group_resources_api.create_group_entry(
                group_id, GroupDictEntryIn(word=word, kind=kind, pinyin=pinyin, reading=reading, note=note), s)
            return {"id": e.id, "word": e.word, "kind": e.kind, "pinyin": e.pinyin, "reading": e.reading,
                    "overrides_global": e.global_entry, "segments_with_word": e.segment_count}

    @srv.tool(title="用项目读音重新标注", annotations=destructive)
    @_logged
    def apply_group_pronunciations(group_id: int) -> dict[str, Any]:
        """按项目专用读音重新标注本项目已有的片段（只动原文含这些词的）：朗读文本和这些词的读音标注按词条重算，
        片段的读法替换和提醒保留。变了的片段已生成的音频会变成待重新生成，须先征得用户同意。"""
        with session_scope() as s:
            out = group_resources_api.apply_group_dictionary(s, group_id)
            return out.model_dump()


# ---- 挂载 -----------------------------------------------------------------
class _TokenCache:
    def __init__(self) -> None:
        self.value: tuple[bool, str] | None = None

    def get(self) -> tuple[bool, str]:
        if self.value is None:
            with session_scope() as s:
                self.value = (app_settings.mcp_enabled(s), app_settings.mcp_token(s))
        return self.value

    def invalidate(self) -> None:
        self.value = None


token_cache = _TokenCache()


class _AuthGate:
    """令牌校验 + 拒绝浏览器跨站请求，通过后交给 MCP 的 ASGI 处理器。"""

    def __init__(self, inner: Any) -> None:
        self.inner = inner

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.inner(scope, receive, send)
            return
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
        enabled, token = token_cache.get()
        if not enabled:
            await _send_json(send, 503, {"error": "MCP 接入已在 DubDesk 设置中关闭"})
            return
        if headers.get("origin"):
            await _send_json(send, 403, {"error": "不接受浏览器网页发起的 MCP 请求"})
            return
        auth = headers.get("authorization", "")
        given = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
        if not given or not secrets.compare_digest(given.encode(), token.encode()):
            await _send_json(send, 401, {"error": "MCP 令牌无效：在 DubDesk 网页「设置 → AI 接入」查看"},
                             [(b"www-authenticate", b"Bearer")])
            return
        await self.inner(scope, receive, send)


async def _send_json(send: Any, status: int, payload: dict[str, Any], extra: list | None = None) -> None:
    body = json.dumps(payload, ensure_ascii=False).encode()
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", b"application/json; charset=utf-8"), *(extra or [])]})
    await send({"type": "http.response.body", "body": body})


def build_mcp() -> tuple[MCPServer, Route]:
    """返回 MCP 服务和要加进 FastAPI 的路由。服务的 session_manager.run() 须在应用生命周期内运行。"""
    for name in ("mcp", "mcp.server", "mcp.server.streamable_http", "mcp.server.streamable_http_manager"):
        logging.getLogger(name).setLevel(logging.WARNING)
    srv = MCPServer(name="dubdesk", title="DubDesk AI 配音工作台", version=APP_VERSION, instructions=INSTRUCTIONS)
    _register_tools(srv)
    app = srv.streamable_http_app(
        streamable_http_path=MCP_PATH, stateless_http=True, json_response=True,
        # 局域网访问，Host 不固定；改为令牌 + 拒绝浏览器 Origin 防护
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )
    route = next(r for r in app.routes if getattr(r, "path", None) == MCP_PATH)
    return srv, Route(MCP_PATH, endpoint=_AuthGate(route.app), methods=["GET", "POST", "DELETE"])


# ---- 交付包下载（export_package 生成） ------------------------------------------
# 下载地址是一次性的能力链接：文件名带 128 位随机密钥，猜不到；24 小时后失效。
# 不用 MCP 令牌，因为 AI 模型一般看不到客户端配置里的令牌，在另一台机器上也就没法下载。
EXPORTS_PATH = "/mcp/exports"
EXPORTS_KEEP = 3
EXPORTS_TTL_HOURS = 24
_EXPORT_NAME_RE = re.compile(r"^([pg])(\d+)_\d{8}-\d{6}_[0-9a-f]{32}\.zip$")


def _exports_dir() -> Path:
    d = get_settings().storage_dir / "exports"
    d.mkdir(parents=True, exist_ok=True)
    (d.parent / "tmp").mkdir(parents=True, exist_ok=True)
    return d


def _prune_exports(owner_id: int, kind: str = "p") -> None:
    """每篇文稿（p）、每个项目（g）只保留最近几个交付包。"""
    files = sorted(_exports_dir().glob(f"{kind}{owner_id}_*.zip"))
    for f in files[:-EXPORTS_KEEP]:
        f.unlink(missing_ok=True)


def _needs_listening(seg: Any) -> bool:
    return projects_api.needs_listening(seg)


def _serve_export(request: Request) -> Response:
    name = request.path_params.get("name", "")
    m = _EXPORT_NAME_RE.match(name)
    path = _exports_dir() / name if m else None
    ok = path is not None and path.is_file() and time.time() - path.stat().st_mtime <= EXPORTS_TTL_HOURS * 3600
    if not ok or not token_cache.get()[0]:  # 关闭 AI 接入后链接也一起失效
        return JSONResponse({"error": "交付包不存在、已过期或已被清理，重新调用 export_package"}, status_code=404)
    with session_scope() as s:
        if m.group(1) == "g":  # 项目交付包
            g = s.get(ProjectGroup, int(m.group(2)))
            filename = f"{export_service.safe_name(g.name if g else '', 'DubDesk')}_项目交付包.zip"
        else:
            p = s.get(Project, int(m.group(2)))
            filename = f"{export_service.safe_name(p.title if p else '', 'DubDesk')}_交付包.zip"
    return FileResponse(path, media_type="application/zip", filename=filename)


def exports_route() -> Route:
    return Route(EXPORTS_PATH + "/{name}", endpoint=_serve_export, methods=["GET"])


# ---- 参考录音上传（get_reference_upload_url 生成） ---------------------------------
# 和下载一样是一次性能力链接：AI 在另一台机器上、文件太大不适合 base64 时，用 curl 直接传文件。
UPLOADS_PATH = "/mcp/uploads"
UPLOADS_TTL_MINUTES = 60


class _PendingUploads:
    def __init__(self) -> None:
        self._items: dict[str, tuple[float, dict[str, Any]]] = {}
        self._lock = threading.Lock()

    def create(self, voice_id: int, transcript: str, style: str, is_default: bool) -> str:
        key = secrets.token_hex(16)
        now = time.time()
        with self._lock:
            self._items = {k: v for k, v in self._items.items() if v[0] > now}
            self._items[key] = (now + UPLOADS_TTL_MINUTES * 60, {
                "voice_id": voice_id, "transcript": transcript, "style": style, "is_default": is_default})
        return key

    def take(self, key: str) -> dict[str, Any] | None:
        with self._lock:
            item = self._items.pop(key, None)
        return item[1] if item and item[0] > time.time() else None


uploads = _PendingUploads()


async def _receive_upload(request: Request) -> Response:
    key = request.path_params.get("key", "")
    if not re.fullmatch(r"[0-9a-f]{32}", key) or not token_cache.get()[0]:
        return JSONResponse({"error": "上传地址无效或已过期，重新调用 get_reference_upload_url"}, status_code=404)
    limit = get_settings().max_upload_mb * 1024 * 1024
    if int(request.headers.get("content-length") or 0) > limit + 64 * 1024:
        return JSONResponse({"error": f"文件超过 {get_settings().max_upload_mb} MB"}, status_code=413)
    params = uploads.take(key)  # 先占用：同一地址只能用一次，失败也要重新申请
    if params is None:
        return JSONResponse({"error": "上传地址无效、已用过或已过期，重新调用 get_reference_upload_url"}, status_code=404)
    try:
        async with request.form(max_files=1, max_fields=5) as form:
            file = form.get("file")
            if file is None or isinstance(file, str):
                return JSONResponse({"error": '缺少文件：用 multipart 字段 file 上传，如 curl -F "file=@ref.wav" 地址'},
                                    status_code=400)
            ext = voices_api.check_ext(file.filename or "")
            with tempfile.TemporaryDirectory(dir=voices_api._tmp_dir()) as td:
                src = Path(td) / f"upload{ext}"
                size = 0
                with src.open("wb") as f:
                    while chunk := await file.read(1024 * 1024):
                        size += len(chunk)
                        if size > limit:
                            raise HTTPException(413, f"文件超过 {get_settings().max_upload_mb} MB")
                        f.write(chunk)
                with session_scope() as s:
                    voice = voices_api._get_voice(s, params["voice_id"])
                    ref = voices_api.save_reference(s, voice, src, params["transcript"], params["style"],
                                                    params["is_default"])
                    out = {"voice": _voice_brief(voice), "added": _reference_brief(ref)}
    except HTTPException as e:
        call_log.add("reference_upload", False, str(e.detail))
        return JSONResponse({"error": str(e.detail)}, status_code=e.status_code)
    call_log.add("reference_upload", True, "")
    return JSONResponse(out, status_code=201)


def uploads_route() -> Route:
    return Route(UPLOADS_PATH + "/{key}", endpoint=_receive_upload, methods=["POST"])


def snippet_for(client: str, url: str, token: str) -> dict[str, Any]:
    """各 AI 客户端的配置写法（网页上一键复制）。"""
    header = {"Authorization": f"Bearer {token}"}
    if client == "claude-code":
        return {"format": "shell", "text": f'claude mcp add --transport http dubdesk {url} --header "Authorization: Bearer {token}"'}
    if client == "codex":
        return {"format": "toml", "text": f'[mcp_servers.dubdesk]\nurl = "{url}"\nhttp_headers = {{ Authorization = "Bearer {token}" }}'}
    if client == "opencode":
        return {"format": "json", "text": json.dumps(
            {"mcp": {"dubdesk": {"type": "remote", "url": url, "enabled": True, "headers": header}}}, indent=2)}
    return {"format": "json", "text": json.dumps(
        {"mcpServers": {"dubdesk": {"type": "streamableHttp", "url": url, "headers": header}}}, indent=2)}

