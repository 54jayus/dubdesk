"""情景剧剧本：识别「角色：台词」里的说话人和舞台提示。

    张三：你给我站住！
    李四（压低声音）：我再说一遍。
    （两人走进教室）
    旁白：第二天早上……

- 行首的「名字：」是说话人，不朗读；名字后括号里的舞台提示也不朗读，作为这一段的情绪描述；
- 整行都在括号里的是舞台提示，不朗读；
- 「旁白」「画外音」等算旁白（不指定角色，用文稿音色）；
- 没有说话人的行也算旁白。

只在文稿类型为情景剧时使用：讲稿里的「注意：」「例如：」不是说话人。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

NARRATOR_NAMES = {"旁白", "画外音", "解说", "叙述", "narrator"}
MAX_NAME = 12

_SPEAKER_RE = re.compile(
    r"^\s*(?P<name>[^\s：:（(【\[《，。！？、；“”\"']" + f"[^\\s：:（(，。！？、；“”\"']{{0,{MAX_NAME - 1}}})"
    + r"\s*(?:[（(](?P<dir>[^（）()\n]{1,40})[）)])?\s*[：:]\s*(?P<line>.*)$"
)
# 冒号前是这些词时不是说话人，而是提示语或叙述（「注意：」「他低声说：」），整行照常朗读
NOT_SPEAKERS = {"注意", "提示", "备注", "说明", "例如", "比如", "总结", "答案", "问题", "结论", "标题", "题目", "第一",
                "第二", "第三", "首先", "其次", "最后", "然后", "要点", "重点", "原因", "结果", "公式", "解", "答", "证明"}
_SPEECH_VERB_RE = re.compile(r"(说|道|问|喊|答|讲|叫|嚷|吼|笑|骂|叹|回答|表示|心想|想)$")
_DIRECTION_LINE_RE = re.compile(r"^\s*[（(][^（）()\n]+[）)]\s*$")


@dataclass
class ScriptLine:
    text: str  # 要朗读的台词
    role: str | None  # 说话人；None = 旁白
    direction: str | None = None  # 名字后括号里的舞台提示，如「压低声音」


@dataclass
class ParsedScript:
    lines: list[ScriptLine]
    # 不朗读、可以省略的原文片段（说话人标签、舞台提示行），按出现顺序；内容校验时省略它们不算漏字
    removed: list[str]
    speakers: list[str]  # 出现过的角色名（不含旁白），按首次出现顺序


def parse_script(text: str) -> ParsedScript:
    lines: list[ScriptLine] = []
    removed: list[str] = []
    speakers: list[str] = []
    for raw in text.replace("\r\n", "\n").split("\n"):
        if not raw.strip():
            continue
        if _DIRECTION_LINE_RE.match(raw):
            removed.append(raw.strip())
            continue
        m = _SPEAKER_RE.match(raw)
        if m and m.group("line").strip() and _is_speaker(m.group("name").strip()):
            name = m.group("name").strip()
            line = m.group("line").strip()
            removed.append(raw[: m.start("line")].strip())
            role = None if name.lower() in NARRATOR_NAMES else name
            if role and role not in speakers:
                speakers.append(role)
            lines.append(ScriptLine(line, role, (m.group("dir") or "").strip() or None))
        else:
            lines.append(ScriptLine(raw.strip(), None))
    return ParsedScript(lines, removed, speakers)


def _is_speaker(name: str) -> bool:
    if name in NOT_SPEAKERS:
        return False
    # 「他低声说：」是叙述。两个字的只看「说」结尾（「他说」），不误伤「小道」「阿笑」这类名字
    if len(name) > 2:
        return not _SPEECH_VERB_RE.search(name)
    return not name.endswith("说")


def removable_parts(text: str) -> list[str]:
    """内容校验用：剧本里可以不写进分段的部分（说话人标签、舞台提示）。"""
    return parse_script(text).removed
