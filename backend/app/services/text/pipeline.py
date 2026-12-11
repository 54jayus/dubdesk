"""文本流水线：断句（规则或 LLM）→ 忠实度校验 → 逐段规范化 → 词典标注。"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

from app.core.config import Settings
from app.services.text import fidelity
from app.services.text.llm import LLMClient, LLMError
from app.services.text.masking import mask, unmask
from app.services.text.normalizer import normalize
from app.services.text.pronunciation import PronunciationDict
from app.services.text.segmenter import rule_segments
from app.services.text.speakers import parse_script

log = logging.getLogger(__name__)

MODES = ("conservative", "natural")


@dataclass
class ProcessedSegment:
    text: str  # 送入 TTS 的文本（已规范化）
    source_text: str  # 规范化前的文本（便于对照原文）
    style: str
    emotion: str
    speed: float
    pause_after_ms: int
    pronunciations: list[dict[str, str]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    role_name: str | None = None  # 情景剧：说话人（None = 旁白）
    emo_mode: str = "style"
    emo_text: str = ""  # 情景剧：名字后括号里的舞台提示，作为情绪描述


@dataclass
class PreprocessResult:
    segments: list[ProcessedSegment]
    used_llm: bool
    warnings: list[str] = field(default_factory=list)


def clean(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("　", " ")
    text = re.sub(r"[​-‏﻿]", "", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    # 中文之间误用的英文句点：「过渡.由于」→「过渡。由于」
    text = re.sub(r"(?<=[一-鿿])\.(?=[一-鿿])", "。", text)
    return text.strip()


_MARKER_LINE_RE = re.compile(r"^\s*(【[^】\n]*】|《[^》\n]*》)\s*$", re.M)


def strip_markers(text: str) -> tuple[str, list[str]]:
    """去掉独占一行的结构标记（【第 1 页】、【知识导入】、《标题》），它们不该被读出来。"""
    removed = [m.group(1) for m in _MARKER_LINE_RE.finditer(text)]
    return _MARKER_LINE_RE.sub("", text), removed


# ---- 讲稿里单独成行的标题 ----
# 课件讲稿常见写法：【第 4 页】下一行是页面名称（封面、知识导入、结束页）或章节标题（一、认识可控硅），再下面才是口播。
# 页面名称不是要讲的话，直接去掉；章节标题可读可不读（老师有时当过渡句读出来），由预处理决定，校验时允许省略。
HEADING_MAX_CHARS = 16
_SENTENCE_PUNCT_RE = re.compile(r"[。！？!?；;，,：:“”\"]")
_SECTION_NUMBER_RE = re.compile(r"^(?:[一二三四五六七八九十]{1,3}[、.．]|第[一二三四五六七八九十百\d]+[章节讲课部分篇])")


def _heading_kind(line: str, after_marker: bool) -> str | None:
    """单独成行的短标题：page（紧跟页码标记的页面名称）、title（带「一、」「第二节」编号的章节标题）。"""
    if len(line) > HEADING_MAX_CHARS or _SENTENCE_PUNCT_RE.search(line) or not re.search(r"[一-鿿A-Za-z]", line):
        return None
    if _SECTION_NUMBER_RE.match(line):
        return "title"
    return "page" if after_marker else None


def find_headings(text: str) -> list[tuple[str, str]]:
    """按出现顺序返回 [(标题行, page|title)]。"""
    out: list[tuple[str, str]] = []
    after_marker = False
    for raw in text.replace("\r\n", "\n").split("\n"):
        line = raw.replace("　", " ").strip()
        if not line:
            continue
        if _MARKER_LINE_RE.fullmatch(line):
            after_marker = True
            continue
        kind = _heading_kind(line, after_marker)
        if kind:
            out.append((line, kind))
        after_marker = False
    return out


def strip_page_names(text: str) -> tuple[str, list[str]]:
    """去掉紧跟页码标记的页面名称行（封面、知识导入、学习目标、结束页……），它们不该被读出来。"""
    kept: list[str] = []
    removed: list[str] = []
    after_marker = False
    for raw in text.replace("\r\n", "\n").split("\n"):
        line = raw.replace("　", " ").strip()
        if line and _MARKER_LINE_RE.fullmatch(line):
            after_marker = True
        elif line:
            if _heading_kind(line, after_marker) == "page":
                removed.append(line)
                after_marker = False
                continue
            after_marker = False
        kept.append(raw)
    return "\n".join(kept), removed


def chunk_paragraphs(text: str, limit: int) -> list[str]:
    """按段落把长文本分块，块边界不跨段落。"""
    chunks: list[str] = []
    buf = ""
    for para in text.split("\n"):
        if buf and len(buf) + len(para) + 1 > limit:
            chunks.append(buf)
            buf = ""
        buf = f"{buf}\n{para}" if buf else para
    if buf:
        chunks.append(buf)
    return chunks


def finalize(
    text: str, dictionary: PronunciationDict, subject: str = "general",
    readings: list[dict[str, str]] | None = None,
) -> tuple[str, list[dict[str, str]], list[str]]:
    """对单段执行规范化（含读法替换）和多音字标注，返回 (合成文本, 读音标注, 提示)。

    readings：这一段自己的读法替换，与词典里的同词条冲突时以它为准。"""
    merged = {**dictionary.readings, **{r["word"]: r["reading"] for r in readings or []}}
    norm = normalize(text, subject=subject, readings=merged)
    return norm.text, dictionary.annotate(norm.text), list(norm.warnings)


def preprocess(
    text: str,
    mode: str,
    use_llm: bool,
    settings: Settings,
    dictionary: PronunciationDict,
    llm: LLMClient | None = None,
    subject: str = "general",
    kind: str = "lecture",
) -> PreprocessResult:
    if mode not in MODES:
        raise ValueError(f"未知模式：{mode}")
    if kind == "drama":
        return _preprocess_script(text, dictionary, subject, use_llm)
    text, page_names = strip_page_names(text)
    titles = [h for h, kind in find_headings(text) if kind == "title"]
    text, markers = strip_markers(text)
    text = clean(text)
    global_warnings: list[str] = []
    if markers:
        shown = "、".join(markers[:5]) + ("等" if len(markers) > 5 else "")
        global_warnings.append(f"已忽略 {len(markers)} 行结构标记（{shown}），不会朗读")
    if page_names:
        shown = "、".join(page_names[:5]) + ("等" if len(page_names) > 5 else "")
        global_warnings.append(f"已忽略 {len(page_names)} 个页面名称（{shown}），不会朗读")
    drafts: list[tuple[str, str, str, float, int, list[str]]] = []
    used_llm = False

    llm = llm or LLMClient(settings)
    if use_llm and not llm.configured:
        global_warnings.append("未配置云端 LLM，已使用规则断句")
        use_llm = False

    def rule_drafts(t: str):
        return [(d.text, d.style, d.emotion, d.speed, d.pause_after_ms, []) for d in rule_segments(t)]

    if use_llm:
        chunks = chunk_paragraphs(text, settings.llm_chunk_chars)
        for i, chunk in enumerate(chunks, 1):
            try:
                drafts.extend(_llm_chunk(chunk, mode, settings, llm, titles))
                used_llm = True
            except LLMError as e:
                log.warning("LLM 预处理第 %d 块失败，回退规则断句：%s", i, e)
                global_warnings.append(f"第 {i}/{len(chunks)} 块云端预处理未通过校验，已改用规则断句：{e}")
                drafts.extend(rule_drafts(chunk))
    else:
        drafts = rule_drafts(text)

    segments: list[ProcessedSegment] = []
    for src, style, emotion, speed, pause, notes in drafts:
        synth, prons, warns = finalize(src, dictionary, subject)
        segments.append(
            ProcessedSegment(
                text=synth, source_text=src, style=style, emotion=emotion, speed=speed,
                pause_after_ms=pause, pronunciations=prons, warnings=notes + warns,
            )
        )
    return PreprocessResult(segments=segments, used_llm=used_llm, warnings=global_warnings)


def _preprocess_script(text: str, dictionary: PronunciationDict, subject: str, use_llm: bool) -> PreprocessResult:
    """情景剧：逐行识别说话人，台词按规则断句；名字后的舞台提示作为这一段的情绪描述。"""
    text, markers = strip_markers(text)
    script = parse_script(clean(text))
    warnings: list[str] = []
    if use_llm:
        warnings.append("情景剧剧本按「角色：台词」逐行处理，暂不使用云端 LLM 断句")
    if markers:
        warnings.append(f"已忽略 {len(markers)} 行结构标记，不会朗读")
    if script.speakers:
        warnings.append(f"识别到 {len(script.speakers)} 个角色：{'、'.join(script.speakers[:10])}"
                        + ("等" if len(script.speakers) > 10 else "") + "，在角色表里给每个角色选音色")
    else:
        warnings.append("没有识别到「角色：台词」格式的说话人，全部按旁白处理")
    segments: list[ProcessedSegment] = []
    for line in script.lines:
        for d in rule_segments(line.text):
            synth, prons, warns = finalize(d.text, dictionary, subject)
            segments.append(ProcessedSegment(
                text=synth, source_text=d.text, style=d.style, emotion=d.emotion, speed=d.speed,
                pause_after_ms=d.pause_after_ms, pronunciations=prons, warnings=warns, role_name=line.role,
                emo_mode="text" if line.direction else "style", emo_text=line.direction or "",
            ))
    return PreprocessResult(segments=segments, used_llm=False, warnings=warnings)


def _llm_chunk(chunk: str, mode: str, settings: Settings, llm: LLMClient, optional: list[str] = ()):  # noqa: B006
    masked, mapping = mask(chunk) if settings.llm_mask_sensitive else (chunk, {})
    last_problems: list[str] = []
    for _attempt in range(3):
        segs = llm.segment(masked, mode)
        problems = fidelity.check(masked, [s.text for s in segs], mode, optional=optional)
        if not problems:
            return [
                (unmask(s.text, mapping), s.style, s.emotion, s.speed, s.pause_after_ms, s.notes)
                for s in segs
            ]
        last_problems = problems
    raise LLMError("；".join(last_problems))
