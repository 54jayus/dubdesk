"""导出交付包：整篇音频 + 时间轴清单（manifest.json）+ 字幕 + 分段音频。

格式见 docs/export-format.md，JSON Schema 见 shared/export.schema.json。其他项目按这个格式读取，
不依赖 DubDesk 的数据库或接口。格式有不兼容的改动时提高 version。
"""

from __future__ import annotations

import json
import re
import zipfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.core.config import APP_VERSION
from app.models import Project, Segment, SegmentAudio
from app.services.audio import processing
from app.services.qc.risk import risk_hints
from app.services.text.sections import assign_sections

FORMAT = "dubdesk.export"
VERSION = 1
SUBTITLE_MAX_CHARS = 28  # 一条字幕最多字数：超过就在句内标点处拆开，按字数分配时间


@dataclass
class Part:
    segment: Segment
    path: Path  # 当前版本的音频文件
    qc_state: str | None = None  # 片段的质检结论：pass / retried / review / confirmed / unchecked
    speaker: str | None = None  # 情景剧的角色名，旁白为 None
    speaker_voice: dict[str, Any] | None = None  # 角色的音色 {id, name}
    qc_detail: dict[str, Any] | None = None  # 质检详情，见 qc_detail()


def qc_detail(seg: Segment, audio: SegmentAudio) -> dict[str, Any]:
    """清单里每段的质检详情，下游可据此自动拦截可疑的句子。diffs 的 start/end 是 spoken_text 里的字符位置。"""
    qc = audio.qc or {}
    asr = qc.get("asr")
    return {
        "asr": {"heard": asr.get("text", ""), "status": asr.get("status"), "error_rate": asr.get("error_rate"),
                "diffs": asr.get("diffs") or []} if asr else None,
        "audio_ok": qc.get("audio_ok", True),
        "attempts": qc.get("attempts", 1),
        "advice": list(qc.get("advice") or []),
        "warnings": list(dict.fromkeys([*(audio.warnings or []), *(seg.warnings or [])])),
        "hints": [{"kind": h["kind"], "text": h["text"], "note": h["note"]}
                  for h in risk_hints(seg.text, seg.pronunciations)],
        "pronunciations": list(seg.pronunciations or []),
        "readings": list(seg.readings or []),
    }


def build_manifest(project: Project, parts: list[Part], voice_name: str | None, out_wav: Path | None) -> dict[str, Any]:
    """拼接整篇音频（out_wav 为 None 时只计算时间）并生成清单。"""
    joined = processing.concat_timed([(p.path, p.segment.pause_after_ms) for p in parts], out_wav)
    sections, owners = assign_sections(project.original_text or "", [p.segment.source_text for p in parts])
    segments = []
    for n, (part, (start, end), sec) in enumerate(zip(parts, joined.spans, owners, strict=True), 1):
        seg = part.segment
        segments.append({
            "index": n,
            "id": seg.id,
            "start": round(start, 3),
            "end": round(end, 3),
            "pause_after": round(seg.pause_after_ms / 1000, 3) if n < len(parts) else 0.0,
            "text": seg.source_text,
            "spoken_text": seg.text,
            "speaker": part.speaker,
            "style": seg.style,
            "section": sec,
            "file": f"segments/{n:03d}.wav",
            "qc": part.qc_state,
            "qc_detail": part.qc_detail,
        })
    out_sections = []
    for s in sections:
        own = [x for x in segments if x["section"] == s.index]
        if own:
            out_sections.append({"index": s.index, "label": s.label, "start": own[0]["start"], "end": 0.0,
                                 "segments": [x["index"] for x in own]})
    # 各节首尾相接：一节结束在下一节第一段开始的时刻（含中间停顿），最后一节结束在音频末尾
    # 原文没有结构标记时 out_sections 为空，按格式约定导出空列表
    for i, cur in enumerate(out_sections):
        nxt = out_sections[i + 1] if i + 1 < len(out_sections) else None
        cur["end"] = nxt["start"] if nxt else round(joined.duration, 3)
    if out_sections:
        out_sections[0]["start"] = 0.0
    roles: dict[str, dict[str, Any]] = {}
    for part in parts:
        if part.speaker and part.speaker not in roles:
            roles[part.speaker] = {"name": part.speaker, "voice": part.speaker_voice,
                                   "segments": [x["index"] for x in segments if x["speaker"] == part.speaker]}
    return {
        "format": FORMAT,
        "version": VERSION,
        "generator": f"DubDesk {APP_VERSION}",
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "project": {"id": project.id, "title": project.title, "kind": project.kind or "lecture",
                    "subject": project.subject, "mode": project.mode,
                    "voice": {"id": project.voice_id, "name": voice_name} if project.voice_id else None},
        "roles": list(roles.values()),
        "audio": {"file": "audio.wav", "sample_rate": joined.sample_rate, "channels": 1,
                  "duration": round(joined.duration, 3)},
        "subtitles": {"srt": "subtitles.srt"},
        "sections": out_sections,
        "segments": segments,
    }


_SPLIT_RE = re.compile(r"(?<=[，、；：,;:。！？!?])")


def _cue_lines(text: str) -> list[str]:
    """一段字幕文字按句内标点拆成不超过 SUBTITLE_MAX_CHARS 的几条；去掉句末标点。"""
    pieces, cur = [], ""
    for chunk in (c for c in _SPLIT_RE.split(text.strip()) if c):
        if cur and len(cur) + len(chunk) > SUBTITLE_MAX_CHARS:
            pieces.append(cur)
            cur = ""
        cur += chunk
    if cur:
        pieces.append(cur)
    return [re.sub(r"[，、；：,;:。]+$", "", p).strip() for p in pieces if p.strip()]


def _srt_time(t: float) -> str:
    ms = int(round(t * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def build_srt(manifest: dict[str, Any]) -> str:
    """每段一条或几条字幕，显示原文写法（IBQ、20μA），时间按字数在这一段内分配。"""
    cues = []
    for seg in manifest["segments"]:
        lines = _cue_lines(seg["text"])
        total = sum(len(x) for x in lines) or 1
        t = seg["start"]
        for line in lines:
            end = t + (seg["end"] - seg["start"]) * len(line) / total
            cues.append((t, end, line))
            t = end
    return "\n".join(f"{i}\n{_srt_time(a)} --> {_srt_time(b)}\n{text}\n" for i, (a, b, text) in enumerate(cues, 1))


def write_package(project: Project, parts: list[Part], voice_name: str | None, workdir: Path, name: str) -> Path:
    wav = workdir / "audio.wav"
    manifest = build_manifest(project, parts, voice_name, wav)
    zpath = workdir / f"{name}.zip"
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        zf.writestr("subtitles.srt", build_srt(manifest))
        zf.write(wav, "audio.wav")
        for part, seg in zip(parts, manifest["segments"], strict=True):
            zf.write(part.path, seg["file"])
    return zpath
