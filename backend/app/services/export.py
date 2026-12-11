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
    times: list[list[int]] | None = None  # ASR 对齐的每个字的时间 [[起始字符, 结束字符, 起 ms, 止 ms]]，相对 spoken_text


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
        "speaker": qc.get("speaker"),
        "acoustic": qc.get("acoustic"),
    }


def word_times(audio: SegmentAudio) -> list[list[int]] | None:
    return ((audio.qc or {}).get("asr") or {}).get("times") or None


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
        if part.times:
            # 每个字（数字、字母串）在整篇里的起止秒数，来自 ASR 回检的时间戳，可做逐字字幕
            segments[-1]["words"] = [
                {"text": seg.text[a:b], "start": round(start + t0 / 1000, 3), "end": round(min(start + t1 / 1000, end), 3)}
                for a, b, t0, t1 in part.times]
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


def _chunks(text: str) -> list[str]:
    return [c for c in _SPLIT_RE.split(text.strip()) if c]


def _cue_groups(text: str) -> list[tuple[str, int]]:
    """一段字幕文字按句内标点拆成不超过 SUBTITLE_MAX_CHARS 的几条：[(文字, 用了几个标点小句)]，去掉句末标点。"""
    groups: list[tuple[str, int]] = []
    cur, n = "", 0
    for chunk in _chunks(text):
        if cur and len(cur) + len(chunk) > SUBTITLE_MAX_CHARS:
            groups.append((cur, n))
            cur, n = "", 0
        cur += chunk
        n += 1
    if cur:
        groups.append((cur, n))
    return [(re.sub(r"[，、；：,;:。]+$", "", g).strip(), n) for g, n in groups if g.strip()]


def _cue_lines(text: str) -> list[str]:
    return [g for g, _n in _cue_groups(text)]


def _cue_boundaries(seg: dict[str, Any], groups: list[tuple[str, int]]) -> list[float] | None:
    """有逐字时间时，按实际读到的位置切字幕：返回各条（最后一条除外）结束的时刻。
    原文与朗读文本的标点小句一一对应时才用（数字、公式改了写法，但标点不变）；对不上返回 None。"""
    words = seg.get("words")
    spoken = seg.get("spoken_text") or ""
    if not words or len(groups) < 2 or len(_chunks(spoken)) != len(_chunks(seg["text"])):
        return None
    ends, pos = [], 0
    for chunk in _chunks(spoken):
        pos += len(chunk)
        ends.append(pos)  # 每个小句在朗读文本里结束的字符位置
    spans = _word_spans(seg)
    bounds, used = [], 0
    for _text, n in groups[:-1]:
        used += n
        # 下一条从下一小句的第一个字开始（中间的停顿算前一条）
        nxt = next((w for w, (a, _b) in zip(words, spans, strict=True) if a >= ends[used - 1]), None)
        if nxt is None:
            return None
        bounds.append(nxt["start"])
    edges = [seg["start"], *bounds, seg["end"]]
    if any(b <= a for a, b in zip(edges, edges[1:], strict=False)):
        return None  # 时间不单调（识别出了问题）：退回按字数分配
    return bounds


def _word_spans(seg: dict[str, Any]) -> list[tuple[int, int]]:
    """words 每项在 spoken_text 里的字符区间（按顺序逐个查找）。"""
    spans, pos = [], 0
    spoken = seg.get("spoken_text") or ""
    for w in seg["words"]:
        a = spoken.find(w["text"], pos)
        a = pos if a < 0 else a
        spans.append((a, a + len(w["text"])))
        pos = a + len(w["text"])
    return spans


def _srt_time(t: float) -> str:
    ms = int(round(t * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def build_srt(manifest: dict[str, Any]) -> str:
    """每段一条或几条字幕，显示原文写法（IBQ、20μA）。一段拆成几条时，有逐字时间（ASR 回检）就按实际读到的位置切，
    没有就按字数在这一段内分配。"""
    cues = []
    for seg in manifest["segments"]:
        groups = _cue_groups(seg["text"])
        lines = [g for g, _n in groups]
        bounds = _cue_boundaries(seg, groups)
        if bounds is None:
            total = sum(len(x) for x in lines) or 1
            bounds, t = [], seg["start"]
            for line in lines[:-1]:
                t += (seg["end"] - seg["start"]) * len(line) / total
                bounds.append(t)
        edges = [seg["start"], *bounds, seg["end"]]
        for i, line in enumerate(lines):
            cues.append((edges[i], edges[i + 1], line))
    return "\n".join(f"{i}\n{_srt_time(a)} --> {_srt_time(b)}\n{text}\n" for i, (a, b, text) in enumerate(cues, 1))


def _add_package(
    zf: zipfile.ZipFile, prefix: str, project: Project, parts: list[Part], voice_name: str | None, wav: Path,
) -> dict[str, Any]:
    """把一篇的交付包（manifest.json、subtitles.srt、audio.wav、segments/）写进 zip 的 prefix 目录，返回清单。"""
    manifest = build_manifest(project, parts, voice_name, wav)
    zf.writestr(f"{prefix}manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
    zf.writestr(f"{prefix}subtitles.srt", build_srt(manifest))
    zf.write(wav, f"{prefix}audio.wav")
    for part, seg in zip(parts, manifest["segments"], strict=True):
        zf.write(part.path, f"{prefix}{seg['file']}")
    return manifest


def write_package(project: Project, parts: list[Part], voice_name: str | None, workdir: Path, name: str) -> Path:
    zpath = workdir / f"{name}.zip"
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as zf:
        _add_package(zf, "", project, parts, voice_name, workdir / "audio.wav")
    return zpath


# ---- 项目交付包：项目里每篇一个交付包 + 整片音频和字幕 ------------------------------
PROJECT_FORMAT = "dubdesk.project-export"
PROJECT_VERSION = 1
_UNSAFE = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


def safe_name(title: str, fallback: str) -> str:
    """文件名里不能用的字符去掉；去掉后为空时用 fallback。"""
    return _UNSAFE.sub("", title).strip().rstrip(".") or fallback


def _shifted(manifest: dict[str, Any], offset: float) -> list[dict[str, Any]]:
    """把一篇的片段时间整体后移 offset 秒（拼进整片时用）。"""
    out = []
    for seg in manifest["segments"]:
        x = {**seg, "start": seg["start"] + offset, "end": seg["end"] + offset}
        if seg.get("words"):
            x["words"] = [{**w, "start": w["start"] + offset, "end": w["end"] + offset} for w in seg["words"]]
        out.append(x)
    return out


@dataclass
class GroupDoc:
    project: Project
    parts: list[Part]
    voice_name: str | None


def write_group_package(
    group: Any, docs: list[GroupDoc], workdir: Path, name: str, gap_ms: int = 1000,
) -> Path:
    """项目交付包：每篇一个目录（内容和单篇交付包完全一样），外加整片音频 full.wav、整片字幕 full.srt
    和索引 project.json。整片按项目里的顺序拼接，篇与篇之间空 gap_ms 毫秒。格式见 docs/export-format.md。"""
    width = max(2, len(str(len(docs))))
    zpath = workdir / f"{name}.zip"
    entries: list[dict[str, Any]] = []
    full_segments: list[dict[str, Any]] = []
    wavs: list[Path] = []
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as zf:
        for n, doc in enumerate(docs, 1):
            folder = f"{n:0{width}d}_{safe_name(doc.project.title, f'project{doc.project.id}')}/"
            wav = workdir / f"{n:0{width}d}.wav"
            manifest = _add_package(zf, folder, doc.project, doc.parts, doc.voice_name, wav)
            wavs.append(wav)
            entries.append({"index": n, "id": doc.project.id, "title": doc.project.title, "kind": doc.project.kind,
                            "dir": folder, "manifest": f"{folder}manifest.json",
                            "duration": manifest["audio"]["duration"], "manifest_data": manifest})
        full = processing.concat_timed([(w, gap_ms) for w in wavs], workdir / "full.wav")
        for entry, (start, end) in zip(entries, full.spans, strict=True):
            manifest = entry.pop("manifest_data")
            entry["start"], entry["end"] = round(start, 3), round(end, 3)
            full_segments.extend(_shifted(manifest, start))
        zf.write(workdir / "full.wav", "full.wav")
        zf.writestr("full.srt", build_srt({"segments": full_segments}))
        index = {
            "format": PROJECT_FORMAT,
            "version": PROJECT_VERSION,
            "generator": f"DubDesk {APP_VERSION}",
            "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "project": {"id": group.id, "name": group.name, "description": group.description or ""},
            "documents": entries,
            "full": {"audio": "full.wav", "subtitles": "full.srt", "sample_rate": full.sample_rate, "channels": 1,
                     "gap": round(gap_ms / 1000, 3), "duration": round(full.duration, 3)},
        }
        zf.writestr("project.json", json.dumps(index, ensure_ascii=False, indent=2))
    return zpath
