"""云端 LLM 文本预处理（OpenAI 兼容的 Chat Completions 接口）。"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass

import httpx
from pydantic import BaseModel, Field, ValidationError, field_validator

from app.core.config import Settings
from app.services.text.segmenter import STYLE_EMOTION, STYLES

log = logging.getLogger(__name__)

SYSTEM_PROMPT = """你是配音文稿的预处理助手。你的输出会直接交给语音合成模型朗读。

任务：把用户给出的文稿切分成适合朗读的片段，并为每段标注语气和停顿。

硬性规则：
1. 不得增删或改动任何实质内容；公式、数字、字母变量、单位、符号必须原样保留（不要把 2x 改成"二x"，数字读法由后续程序处理）。
2. 不得遗漏原文任何有效内容，也不得添加原文没有的结论。
3. 形如【手机号1】的占位符必须原样保留。
4. 每段 8–80 个字，按语义完整切分，优先在句号、问号、分号处切分。
{mode_rule}

style 只能取：explanation（讲解）、question（提问）、emphasis（强调）、example（举例）、reasoning（推导）、summary（总结）。
speed 取 0.85–1.15，强调和总结可略慢。
pause_after_ms 为该段之后的停顿毫秒数：逗号级 250–350，句号级 500–700，问句 700，段落结束 900，重点之前可 800。
notes 用于提醒人工校对的事项（例如读音不确定的多音字、可能有歧义的公式），没有则为空数组。

只输出 JSON，格式：
{{"segments": [{{"text": "...", "style": "explanation", "speed": 1.0, "pause_after_ms": 600, "notes": []}}]}}"""

MODE_RULES = {
    "conservative": "5. 保守模式：除调整标点外，正文必须逐字保留，不得改写任何词语。",
    "natural": "5. 自然口语模式：可以把书面语调整为自然的口语（如补充\"我们来看\"等衔接语），但公式、数字、术语与结论不得改变。",
}


class LLMSegment(BaseModel):
    text: str = Field(min_length=1)
    style: str = "explanation"
    speed: float = 1.0
    pause_after_ms: int = 500
    notes: list[str] = Field(default_factory=list)

    @field_validator("style")
    @classmethod
    def _style(cls, v: str) -> str:
        return v if v in STYLES else "explanation"

    @field_validator("speed")
    @classmethod
    def _speed(cls, v: float) -> float:
        return min(max(v, 0.8), 1.2)

    @field_validator("pause_after_ms")
    @classmethod
    def _pause(cls, v: int) -> int:
        return min(max(v, 0), 3000)


class LLMOutput(BaseModel):
    segments: list[LLMSegment] = Field(min_length=1)


class LLMError(RuntimeError):
    pass


@dataclass
class LLMSegmentResult:
    text: str
    style: str
    emotion: str
    speed: float
    pause_after_ms: int
    notes: list[str]


def _extract_json(content: str) -> dict:
    content = content.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", content, re.S)
    if fence:
        content = fence.group(1)
    start, end = content.find("{"), content.rfind("}")
    if start < 0 or end < 0:
        raise LLMError("LLM 未返回 JSON")
    return json.loads(content[start:end + 1])


class LLMClient:
    def __init__(self, settings: Settings, transport: httpx.BaseTransport | None = None) -> None:
        self.settings = settings
        self._transport = transport

    @property
    def configured(self) -> bool:
        s = self.settings
        return s.llm_enabled and bool(s.llm_api_key) and bool(s.llm_model)

    def segment(self, text: str, mode: str) -> list[LLMSegmentResult]:
        s = self.settings
        payload = {
            "model": s.llm_model,
            "temperature": 0.2,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT.format(mode_rule=MODE_RULES[mode])},
                {"role": "user", "content": text},
            ],
        }
        url = s.llm_base_url.rstrip("/") + "/chat/completions"
        headers = {"Authorization": f"Bearer {s.llm_api_key}"}
        try:
            with httpx.Client(timeout=s.llm_timeout, transport=self._transport) as client:
                resp = client.post(url, json=payload, headers=headers)
                resp.raise_for_status()
                content = resp.json()["choices"][0]["message"]["content"]
        except (httpx.HTTPError, KeyError, IndexError, ValueError) as e:
            raise LLMError(f"调用 LLM 失败：{e}") from e
        try:
            parsed = LLMOutput.model_validate(_extract_json(content))
        except (ValidationError, json.JSONDecodeError) as e:
            raise LLMError(f"LLM 输出格式不符合要求：{e}") from e
        return [
            LLMSegmentResult(
                text=seg.text.strip(),
                style=seg.style,
                emotion=STYLE_EMOTION[seg.style],
                speed=seg.speed,
                pause_after_ms=seg.pause_after_ms,
                notes=seg.notes,
            )
            for seg in parsed.segments
        ]
