"""Contrato MQTT: bot/entrada → agente → bot/saida (e bot/erro)."""
from __future__ import annotations

import json
import uuid
from dataclasses import dataclass


@dataclass
class Inbound:
    request_id: str
    phone: str
    text: str


def parse_inbound(payload: bytes | str) -> Inbound | None:
    """Aceita texto puro ou JSON {request_id, text, from}. Devolve None se não há texto."""
    raw = payload.decode("utf-8", "replace") if isinstance(payload, (bytes, bytearray)) else str(payload)
    raw = raw.strip()
    if not raw:
        return None

    request_id = phone = ""
    text = raw
    if raw.startswith("{"):
        try:
            data = json.loads(raw)
        except ValueError:
            data = None
        if isinstance(data, dict):
            text = str(data.get("text") or data.get("mensagem") or data.get("message") or "").strip()
            request_id = str(data.get("request_id") or "").strip()
            phone = "".join(ch for ch in str(data.get("from") or data.get("phone") or data.get("to") or "") if ch.isdigit())
    if not text:
        return None
    return Inbound(request_id or f"req-{uuid.uuid4().hex[:8]}", phone, text)


def build_reply(request_id: str, phone: str, text: str, *, image: dict | None = None, mode: str = "llm") -> dict:
    payload = {"request_id": request_id, "mode": mode, "reply": text}
    if phone:
        payload["phone"] = phone
    if image:
        from .visuals.theme import to_base64

        payload["image_base64"] = to_base64(image["data"])
        payload["image_mime"] = image["mime"]
    return payload


def build_error(request_id: str, phone: str, reason: str) -> dict:
    """Publicado em bot/erro: o whatsapp_bridge responde com o aviso de IA indisponível + comandos fixos."""
    payload = {"request_id": request_id, "erro": reason}
    if phone:
        payload["phone"] = phone
    return payload


def dumps(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
