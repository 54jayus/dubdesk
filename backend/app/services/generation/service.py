"""单段合成：选参考片段 → 缓存 → 调引擎 → 降级处理 → 后处理 → 保存版本。"""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from dataclasses import dataclass, replace
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.engines.base import EngineCapabilities, Pronunciation, SynthesisRequest
from app.engines.registry import get_manager
from app.models import Job, JobItem, Project, Role, Segment, SegmentAudio, Voice, VoiceReference
from app.services.audio import processing
from app.services.qc import retry as retry_mod
from app.services.qc.check import run_checks, score
from app.services.roles import missing_voices, voice_for


class GenerationError(RuntimeError):
    pass


def storage_path(settings: Settings, rel: str) -> Path:
    return settings.storage_dir / rel


def _style_reference(voice: Voice, style: str) -> VoiceReference | None:
    same_style = [r for r in voice.references if r.style == style]
    if not same_style:
        return None
    return next((r for r in same_style if r.is_default), same_style[0])


def pick_references(
    voice: Voice | None, style: str, caps: EngineCapabilities
) -> tuple[VoiceReference | None, VoiceReference | None]:
    """返回 (音色参考, 情绪参考)。

    - 可分离音色与情绪的引擎：音色用默认片段，情绪用风格匹配的片段；
    - 只能靠参考音频控制语气的引擎：直接用风格匹配的片段；
    - 其余：用默认片段。
    """
    if voice is None or not voice.references:
        return None, None
    refs = voice.references
    default = next((r for r in refs if r.is_default), refs[0])
    if caps.separate_emotion_reference:
        emo = _style_reference(voice, style)
        return default, emo if emo and emo.id != default.id else None
    if caps.emotion_control == "reference":
        return _style_reference(voice, style) or default, None
    return default, None


EMO_MODE_LABELS = {"style": "按风格参考录音", "vector": "情绪向量", "text": "文字描述"}


def _references(
    voice: Voice | None, segment: Segment, caps: EngineCapabilities
) -> tuple[VoiceReference | None, VoiceReference | None]:
    """按片段的情绪方式选参考录音：只有 style 方式才用风格匹配的情绪参考，其余方式情绪由向量或文字决定。"""
    ref, emo_ref = pick_references(voice, segment.style, caps)
    return ref, emo_ref if segment.emo_mode == "style" else None


def compute_cache_key(
    engine_id: str, engine_version: str, ref: VoiceReference | None, seg: Segment, apply_speed: bool,
    emo_ref: VoiceReference | None = None,
) -> str:
    payload = {
        "engine": [engine_id, engine_version],
        "ref": ref.id if ref else None,
        "emo_ref": emo_ref.id if emo_ref else None,
        "ref_text": ref.transcript if ref else None,
        "text": seg.text,
        "style": seg.style,
        "emotion": seg.emotion,
        "speed": round(seg.speed, 3),
        "post_speed": apply_speed,
        "pron": seg.pronunciations,
    }
    # 只在偏离默认时加入，旧数据的缓存键保持不变（否则升级后所有已生成的音频都会显示「待重新生成」）
    mode = seg.emo_mode or "style"
    if mode != "style" or seg.emo_weight is not None:
        payload["emo"] = {
            "mode": mode,
            "weight": None if seg.emo_weight is None else round(seg.emo_weight, 3),
            "vector": [round(v, 3) for v in seg.emo_vector or []] if mode == "vector" else None,
            "text": (seg.emo_text or "") if mode == "text" else None,
        }
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def expected_cache_key(session: Session, settings: Settings, segment: Segment) -> str | None:
    """按片段和文稿的当前设置，重新生成时会用的缓存键；引擎未启用时返回 None。

    和当前音频的 cache_key 不同，说明片段改过（文字、读音、语气、语速、音色、引擎），音频已过时。
    """
    project: Project = segment.project
    try:
        engine = get_manager().get(project.engine_id or settings.default_engine)
    except KeyError:
        return None
    caps = engine.capabilities()
    voice = voice_for(session, project, segment)
    ref, emo_ref = _references(voice, segment, caps)
    apply_speed = (not caps.speed_control) and abs(segment.speed - 1.0) >= 0.01
    return compute_cache_key(engine.id, engine.version, ref, segment, apply_speed, emo_ref)


def audio_stale(session: Session, settings: Settings, segment: Segment, audio: SegmentAudio | None) -> bool:
    if audio is None:
        return False
    key = expected_cache_key(session, settings, segment)
    return key is not None and key != audio.cache_key


# 这些质检结论会重试（先换种子，再换写法，见 qc/retry.py）；重试后仍是这两种就交给人工（见 api/projects._qc_state）
RETRY_STATUSES = ("fail", "minor")


@dataclass
class SynthesisOutcome:
    audio: SegmentAudio
    cached: bool


@dataclass
class SynthesisPlan:
    """一个片段这次要合成：各次尝试共用的设置。合成和质检分步进行，生成队列可以让 GPU 合成下一段的同时回检这一段。"""
    segment_id: int
    engine_id: str
    key: str
    apply_speed: bool
    ref_id: int | None
    request: SynthesisRequest  # 第 0 次尝试的请求；重试时换 seed 和 text
    base_seed: int
    max_retries: int


def prepare_segment(
    session: Session, settings: Settings, segment: Segment, force: bool = False,
) -> SynthesisOutcome | SynthesisPlan:
    """检查能否合成，有可用的缓存就直接用（返回 SynthesisOutcome），否则返回合成计划。"""
    project: Project = segment.project
    engine_id = project.engine_id or settings.default_engine
    manager = get_manager()
    try:
        engine = manager.get(engine_id)
    except KeyError as e:
        raise GenerationError(str(e)) from e
    caps = engine.capabilities()

    voice = voice_for(session, project, segment)
    ref, emo_ref = _references(voice, segment, caps)
    if segment.emo_mode not in caps.emo_modes:
        raise GenerationError(
            f"当前引擎 {engine.name} 不支持「{EMO_MODE_LABELS.get(segment.emo_mode, segment.emo_mode)}」情绪方式，"
            "请把这一段的情绪改回「按风格参考录音」")
    if caps.requires_reference and ref is None:
        who = f"角色「{session.get(Role, segment.role_id).name}」" if segment.role_id and session.get(Role, segment.role_id) else "文稿"
        raise GenerationError(f"该引擎需要参考音频，请先为{who}选择音色并上传参考片段")
    if caps.requires_reference_text and ref is not None and not ref.transcript.strip():
        raise GenerationError("该引擎需要参考音频的逐字稿")

    apply_speed = (not caps.speed_control) and abs(segment.speed - 1.0) >= 0.01
    key = compute_cache_key(engine.id, engine.version, ref, segment, apply_speed, emo_ref)

    if not force:
        # 当前音频已经是这套设置生成的：保留它（可能是人工选的版本、已确认听过），不换成别的缓存版本
        current = session.get(SegmentAudio, segment.current_audio_id) if segment.current_audio_id else None
        if current is not None and current.cache_key == key and storage_path(settings, current.processed_path).exists():
            segment.status = "done"
            return SynthesisOutcome(current, True)
        cached = [
            a for a in session.scalars(
                select(SegmentAudio).where(SegmentAudio.segment_id == segment.id, SegmentAudio.cache_key == key)
            ).all()
            if storage_path(settings, a.processed_path).exists() and (a.qc or {}).get("status") != "pending"
        ]
        if cached:
            best = min(reversed(cached), key=lambda a: score(a.qc))
            if segment.current_audio_id != best.id:
                segment.qc_ack = False
            segment.current_audio_id = best.id
            segment.status = "done"
            return SynthesisOutcome(best, True)

    seed = session.scalar(
        select(func.count()).select_from(SegmentAudio).where(SegmentAudio.segment_id == segment.id)
    ) or 0
    req = SynthesisRequest(
        text=segment.text,
        reference_audio=storage_path(settings, ref.audio_path) if ref else None,
        reference_text=ref.transcript if ref else None,
        emotion_reference_audio=storage_path(settings, emo_ref.audio_path) if emo_ref else None,
        speed=segment.speed if caps.speed_control else 1.0,
        style=segment.style,
        emotion=segment.emotion,
        pronunciations=[Pronunciation(p["word"], p["pinyin"]) for p in segment.pronunciations or []],
        seed=seed,
        emo_mode=segment.emo_mode,
        emo_weight=segment.emo_weight,
        emo_vector=list(segment.emo_vector) if segment.emo_vector else None,
        emo_text=segment.emo_text or "",
    )
    return SynthesisPlan(
        segment_id=segment.id, engine_id=engine_id, key=key, apply_speed=apply_speed, ref_id=ref.id if ref else None,
        request=req, base_seed=seed, max_retries=settings.qc_max_retries if settings.qc_auto_retry else 0,
    )


def synthesize_attempt(
    session: Session, settings: Settings, plan: SynthesisPlan, attempt: int, text: str | None = None,
    variant: str | None = None,
) -> SegmentAudio:
    """第 attempt 次合成（0 为首次），保存为一个版本，质检结论先记为 pending，由 check_attempt 补上。"""
    segment = session.get(Segment, plan.segment_id)
    engine = get_manager().acquire(plan.engine_id)
    req = replace(plan.request, seed=plan.base_seed + attempt, text=text or plan.request.text)
    t0 = time.perf_counter()
    result = engine.synthesize(req)
    synth_seconds = round(time.perf_counter() - t0, 3)
    get_manager().touch(engine.id)

    rel_dir = Path("audio") / f"p{segment.project_id}" / f"s{segment.id}"
    name = uuid.uuid4().hex[:12]
    raw_rel = (rel_dir / f"{name}_raw.wav").as_posix()
    proc_rel = (rel_dir / f"{name}.wav").as_posix()
    processing.write_wav(storage_path(settings, raw_rel), result.audio, result.sample_rate)

    processed = processing.postprocess(
        result.audio, result.sample_rate, speed=segment.speed, apply_speed=plan.apply_speed,
        target_lufs=settings.target_lufs, peak_dbfs=settings.peak_dbfs,
    )
    processing.write_wav(storage_path(settings, proc_rel), processed, result.sample_rate)

    warnings: list[str] = []
    if segment.pronunciations and not result.applied.get("pinyin", False):
        words = "、".join(p["word"] for p in segment.pronunciations)
        warnings.append(f"当前引擎不支持读音控制，请试听确认：{words}")
    applied = dict(result.applied)
    if plan.apply_speed:
        applied["speed_post"] = True
    audio = SegmentAudio(
        segment_id=segment.id, cache_key=plan.key, engine_id=engine.id, engine_version=engine.version,
        reference_id=plan.ref_id, seed=req.seed, synth_text=result.synth_text or req.text,
        raw_path=raw_rel, processed_path=proc_rel, duration=len(processed) / result.sample_rate,
        applied=applied, warnings=warnings, qc={"status": "pending", **({"variant": variant} if variant else {})}, synth_seconds=synth_seconds,
        emo_vector=[round(v, 4) for v in result.emo_vector] if result.emo_vector else None,
    )
    session.add(audio)
    session.flush()
    return audio


def check_attempt(session: Session, settings: Settings, audio_id: int) -> dict:
    """对一个版本做质检（音频指标 + ASR 回检），按片段的朗读文本比对（换过写法也一样）。"""
    audio = session.get(SegmentAudio, audio_id)
    segment = session.get(Segment, audio.segment_id)
    path = storage_path(settings, audio.processed_path)
    data, sr = processing.read_mono(path)
    ref = session.get(VoiceReference, audio.reference_id) if audio.reference_id else None
    reference = (ref.id, storage_path(settings, ref.audio_path)) if ref else None
    qc, warnings = run_checks(segment.text, data, sr, path, reference)
    if variant := (audio.qc or {}).get("variant"):
        qc["variant"] = variant  # 分级重试换了写法（空格、连字符、停顿），实际文本见 synth_text
    audio.qc = qc
    audio.warnings = [*(audio.warnings or []), *warnings]
    return qc


def next_attempt(plan: SynthesisPlan, history: list[dict]) -> tuple[int, str, str | None] | None:
    """看此前各次的质检结果，决定要不要再试：返回 (第几次, 文本, 写法名称)，不用再试返回 None。"""
    done = len(history)
    if history[-1].get("status") not in RETRY_STATUSES or done > plan.max_retries:
        return None
    text, variant = retry_mod.next_attempt(plan.request.text, history, done)
    return done, text, variant


def finish_segment(session: Session, plan: SynthesisPlan, audio_ids: list[int]) -> SynthesisOutcome:
    """各次尝试都质检完：挑最好的版本作为当前版本（所有版本都留在历史里）。"""
    segment = session.get(Segment, plan.segment_id)
    tries = [session.get(SegmentAudio, i) for i in audio_ids]
    audio = min(tries, key=lambda a: score(a.qc))
    if len(tries) > 1:
        audio.qc = {**audio.qc, "retried": True, "attempts": len(tries)}
    if audio.qc.get("status") in RETRY_STATUSES:
        audio.qc = {**audio.qc, "advice": retry_mod.advice(segment.text, audio.qc)}
    segment.current_audio_id = audio.id
    segment.qc_ack = False
    segment.status = "done"
    return SynthesisOutcome(audio, False)


def synthesize_segment(session: Session, settings: Settings, segment: Segment, force: bool = False) -> SynthesisOutcome:
    """不分步地合成一段：合成、质检、按需重试，直到通过或用完次数。"""
    plan = prepare_segment(session, settings, segment, force)
    if isinstance(plan, SynthesisOutcome):
        return plan
    ids = [synthesize_attempt(session, settings, plan, 0).id]
    history = [check_attempt(session, settings, ids[0])]
    while (nxt := next_attempt(plan, history)) is not None:
        n, text, variant = nxt
        ids.append(synthesize_attempt(session, settings, plan, n, text, variant).id)
        history.append(check_attempt(session, settings, ids[-1]))
    return finish_segment(session, plan, ids)


def create_job(session: Session, project: Project, segment_ids: list[int] | None, force: bool) -> Job:
    segs = [s for s in project.segments if segment_ids is None or s.id in segment_ids]
    if not segs:
        raise GenerationError("没有可生成的片段")
    if any(s.role_id for s in segs) and (missing := missing_voices(session, project, segs)):
        raise GenerationError(f"{'、'.join(missing)}还没有音色，请先在角色面板里选择")
    job = Job(project_id=project.id, status="queued", force=force, total=len(segs))
    session.add(job)
    session.flush()
    for s in segs:
        session.add(JobItem(job_id=job.id, segment_id=s.id, status="queued"))
        s.status = "queued"
    session.commit()
    return job
