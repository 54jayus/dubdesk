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
        # 本机模型服务（Ollama 等）不需要密钥
        local = any(h in s.llm_base_url for h in ("://localhost", "://127.0.0.1", "://[::1]"))
        return s.llm_enabled and bool(s.llm_model) and bool(s.llm_base_url) and (bool(s.llm_api_key) or local)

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
        headers = _headers(s.llm_api_key)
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


# ---- 服务商预设与连接测试（网页「设置 → 云端 LLM」） ------------------------------
# 均为 OpenAI 兼容的 Chat Completions 接口；地址以各服务商文档为准。
PROVIDERS: list[dict[str, str]] = [
    {"id": "deepseek", "name": "DeepSeek", "base_url": "https://api.deepseek.com/v1", "doc": "https://api-docs.deepseek.com/"},
    {"id": "qwen", "name": "通义千问（阿里云百炼）", "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
     "doc": "https://help.aliyun.com/zh/model-studio/compatibility-of-openai-with-dashscope"},
    {"id": "moonshot", "name": "Kimi（月之暗面）", "base_url": "https://api.moonshot.cn/v1", "doc": "https://platform.moonshot.cn/docs"},
    {"id": "zhipu", "name": "智谱 GLM", "base_url": "https://open.bigmodel.cn/api/paas/v4", "doc": "https://docs.bigmodel.cn/"},
    {"id": "doubao", "name": "豆包（火山方舟）", "base_url": "https://ark.cn-beijing.volces.com/api/v3",
     "doc": "https://www.volcengine.com/docs/82379"},
    {"id": "siliconflow", "name": "硅基流动", "base_url": "https://api.siliconflow.cn/v1", "doc": "https://docs.siliconflow.cn/"},
    {"id": "openai", "name": "OpenAI", "base_url": "https://api.openai.com/v1", "doc": "https://platform.openai.com/docs"},
    {"id": "openrouter", "name": "OpenRouter", "base_url": "https://openrouter.ai/api/v1", "doc": "https://openrouter.ai/docs"},
    {"id": "ollama", "name": "Ollama（本机模型）", "base_url": "http://localhost:11434/v1", "doc": "https://ollama.com/"},
    {"id": "custom", "name": "自定义（OpenAI 兼容）", "base_url": "", "doc": ""},
]


def _headers(api_key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {api_key}"} if api_key else {}


def _http_error(e: httpx.HTTPError) -> str:
    if isinstance(e, httpx.HTTPStatusError):
        code = e.response.status_code
        hint = {401: "密钥无效", 403: "没有权限", 404: "地址或模型不存在", 429: "请求过于频繁或额度不足"}.get(code, "")
        body = e.response.text[:200]
        return f"HTTP {code}{('（' + hint + '）') if hint else ''}：{body}"
    return f"{type(e).__name__}: {e}"


def list_models(base_url: str, api_key: str, timeout: float = 15.0,
                transport: httpx.BaseTransport | None = None) -> list[str]:
    try:
        with httpx.Client(timeout=timeout, transport=transport) as client:
            resp = client.get(base_url.rstrip("/") + "/models", headers=_headers(api_key))
            resp.raise_for_status()
            data = resp.json().get("data", [])
    except httpx.HTTPError as e:
        raise LLMError(_http_error(e)) from e
    except ValueError as e:
        raise LLMError(f"返回的不是 JSON：{e}") from e
    return sorted(str(m.get("id")) for m in data if isinstance(m, dict) and m.get("id"))


def ping(base_url: str, api_key: str, model: str, timeout: float = 30.0,
         transport: httpx.BaseTransport | None = None) -> str:
    """发一条极短的请求，确认地址、密钥、模型都可用。返回模型的回复。"""
    payload = {"model": model, "max_tokens": 8, "messages": [{"role": "user", "content": "只回复：OK"}]}
    try:
        with httpx.Client(timeout=timeout, transport=transport) as client:
            resp = client.post(base_url.rstrip("/") + "/chat/completions", json=payload, headers=_headers(api_key))
            resp.raise_for_status()
            return str(resp.json()["choices"][0]["message"]["content"]).strip()
    except httpx.HTTPError as e:
        raise LLMError(_http_error(e)) from e
    except (KeyError, IndexError, ValueError) as e:
        raise LLMError(f"返回格式不符合 OpenAI 接口：{e}") from e
