"""Cliente do Ollama (/api/chat) com function calling e tolerância a modelos pequenos."""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field

import requests

from .config import OllamaConfig

log = logging.getLogger("ollama")


class OllamaError(Exception):
    pass


@dataclass
class ToolCall:
    name: str
    arguments: dict = field(default_factory=dict)


@dataclass
class ChatReply:
    content: str
    tool_calls: list[ToolCall]
    raw_message: dict


_TAG_RE = re.compile(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", re.S)


def _as_args(value) -> dict:
    if isinstance(value, dict):
        return value
    if isinstance(value, str) and value.strip():
        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, dict) else {}
        except ValueError:
            return {}
    return {}


def _calls_from_text(content: str) -> list[ToolCall]:
    """Modelos pequenos às vezes escrevem a chamada como texto: <tool_call>{...}</tool_call> ou só o JSON."""
    candidates = _TAG_RE.findall(content)
    stripped = content.strip()
    if not candidates and stripped.startswith("{") and stripped.endswith("}"):
        candidates = [stripped]
    calls = []
    for text in candidates:
        try:
            data = json.loads(text)
        except ValueError:
            continue
        if isinstance(data, dict) and isinstance(data.get("name"), str):
            calls.append(ToolCall(data["name"], _as_args(data.get("arguments", data.get("parameters")))))
    return calls


class OllamaClient:
    def __init__(self, cfg: OllamaConfig):
        self.cfg = cfg
        self.session = requests.Session()

    def chat(self, messages: list[dict], tools: list[dict] | None, timeout: float | None = None) -> ChatReply:
        payload = {
            "model": self.cfg.model,
            "messages": messages,
            "stream": False,
            "keep_alive": self.cfg.keep_alive,
            "options": {"num_ctx": self.cfg.num_ctx, "temperature": self.cfg.temperature},
        }
        if tools:
            payload["tools"] = tools

        wait = min(self.cfg.timeout, timeout) if timeout else self.cfg.timeout
        try:
            response = self.session.post(self.cfg.url, json=payload, timeout=wait)
        except requests.Timeout as exc:
            raise OllamaError(f"Ollama não respondeu em {wait:.0f}s") from exc
        except requests.RequestException as exc:
            raise OllamaError(f"Ollama indisponível ({type(exc).__name__})") from exc

        if response.status_code != 200:
            detail = ""
            try:
                detail = str(response.json().get("error", ""))[:120]
            except ValueError:
                pass
            raise OllamaError(f"Ollama respondeu HTTP {response.status_code} {detail}".strip())

        try:
            message = response.json().get("message") or {}
        except ValueError as exc:
            raise OllamaError("resposta inválida do Ollama") from exc

        content = str(message.get("content") or "")
        calls = [
            ToolCall(str(item["function"]["name"]), _as_args(item["function"].get("arguments")))
            for item in message.get("tool_calls") or []
            if isinstance(item, dict) and isinstance(item.get("function"), dict) and item["function"].get("name")
        ]
        if not calls and tools:
            calls = _calls_from_text(content)
            if calls:
                content = ""  # era a chamada escrita como texto, não uma resposta ao usuário
        return ChatReply(content=content.strip(), tool_calls=calls, raw_message=message)
