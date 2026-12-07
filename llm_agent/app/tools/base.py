"""Infra das tools: registro (allowlist), contexto por pedido e execução segura."""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any, Callable

log = logging.getLogger("tools")

MAX_RESULT_CHARS = 1800  # mantém o resultado pequeno para caber em num_ctx=2048


@dataclass
class ToolContext:
    """Tudo que uma tool pode usar em UM pedido. Imagens geradas ficam em `images`, nunca no contexto do LLM."""

    cfg: Any
    ha: Any
    clock: Any
    phone: str
    request_id: str
    devices: Any
    alerts: Any
    images: list = field(default_factory=list)  # [{"data": bytes, "mime": str, "caption": str}]
    actions: list = field(default_factory=list)  # trilha de execução (log)
    pending_confirmation: Any = None  # preenchido por controlar_dispositivo quando exige confirmação


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    properties: dict
    required: tuple
    fn: Callable[[ToolContext, dict], dict]
    group: str

    def schema(self) -> dict:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": {"type": "object", "properties": self.properties, "required": list(self.required)},
            },
        }


REGISTRY: dict[str, Tool] = {}


def tool(name: str, description: str, properties: dict, required: tuple = (), group: str = "geral"):
    """Decorador de registro. Só o que passa por aqui pode ser chamado pelo LLM (allowlist)."""

    def decorator(fn):
        REGISTRY[name] = Tool(name, description, properties, required, fn, group)
        return fn

    return decorator


def ok(**payload) -> dict:
    return {"ok": True, **payload}


def fail(message: str, **extra) -> dict:
    return {"ok": False, "erro": message, **extra}


def _coerce(spec: dict, value):
    kind = spec.get("type")
    if kind == "integer":
        return int(float(str(value).replace(",", ".")))
    if kind == "number":
        return float(str(value).replace(",", "."))
    if kind == "boolean":
        return value if isinstance(value, bool) else str(value).strip().lower() in {"true", "1", "sim", "yes"}
    return str(value)


def run_tool(name: str, arguments: dict, ctx: ToolContext) -> dict:
    """Executa uma tool declarada. Nunca lança: erro vira {"ok": False, "erro": ...}."""
    spec = REGISTRY.get(name)
    if spec is None:
        ctx.actions.append(f"tool_negada:{name}")
        return fail(f"ferramenta '{name}' não existe", disponiveis=sorted(REGISTRY))

    clean: dict = {}
    try:
        for key, value in (arguments or {}).items():
            if key in spec.properties and value is not None and value != "":
                clean[key] = _coerce(spec.properties[key], value)
    except (TypeError, ValueError) as exc:
        return fail(f"argumento inválido para {name}: {exc}")

    missing = [key for key in spec.required if key not in clean]
    if missing:
        return fail(f"faltou informar: {', '.join(missing)}")

    ctx.actions.append(f"tool:{name}")
    try:
        result = spec.fn(ctx, clean)
    except Exception as exc:  # noqa: BLE001 — uma tool nunca derruba o agente
        log.warning("[%s] tool %s falhou: %s", ctx.request_id, name, exc)
        message = str(exc) or type(exc).__name__
        return fail(message[:200])
    return result if isinstance(result, dict) else ok(resultado=result)


def result_for_llm(result: dict) -> str:
    """JSON compacto e limitado ao orçamento de contexto."""
    text = json.dumps(result, ensure_ascii=False, default=str, separators=(",", ":"))
    if len(text) <= MAX_RESULT_CHARS:
        return text
    return text[: MAX_RESULT_CHARS - 40] + '…(resultado truncado)"}'


# Roteamento por intenção: com num_ctx pequeno não dá para mandar todos os schemas em toda chamada.
GROUP_KEYWORDS: dict[str, tuple[str, ...]] = {
    "sensor": ("temperatura", "umidade", "sensor", "quente", "frio", "calor", "clima", "graus", "tempo agora", "esta quente", "esta frio"),
    "solar": ("solar", "energia", "potencia", "geracao", "gera", "producao", "inversor", "kwh", "watt", "solarman", "sungrow"),
    "historico": ("historico", "ultimas", "ultima", "media", "maxim", "minim", "tendencia", "variou", "variacao", "como foi", "subiu", "caiu", "ontem", "semana"),
    "controle": ("liga", "desliga", "ligar", "desligar", "ventilador", "lampada", "luz", "bomba", "acende", "apaga", "aciona"),
    "alerta": ("avisa", "avise", "alerta", "notifica", "limiar", "me avisa"),
    "todo": ("lista de", "compras", "tarefa", "todo", "mercado", "comprar", "anota", "adiciona", "concluir", "marca como"),
    "agenda": ("agenda", "evento", "compromisso", "reuniao", "calendario", "amanha", "hoje tenho", "tenho hoje"),
    "dashboard": ("dashboard", "grafico", "painel", "imagem", "foto", "desenho"),
    "dispositivos": ("dispositivo", "entidade", "offline", "disponiveis", "o que tem"),
}

GROUP_TOOLS: dict[str, tuple[str, ...]] = {
    "sensor": ("ler_sensor",),
    "solar": ("resumo_solar", "ler_sensor"),
    "historico": ("consultar_historico",),
    "controle": ("controlar_dispositivo", "ler_sensor"),
    "alerta": ("criar_alerta", "listar_alertas", "remover_alerta", "ler_sensor"),
    "todo": ("listar_todo", "adicionar_todo", "concluir_todo", "criar_lista_todo"),
    "agenda": ("consultar_agenda", "gerar_calendario_mensal"),
    "dashboard": ("gerar_dashboard_inversores", "gerar_dashboard_clima", "gerar_calendario_mensal"),
    "dispositivos": ("listar_dispositivos",),
}

DEFAULT_TOOLS = ("ler_sensor", "consultar_agenda", "listar_dispositivos")


def select_tools(normalized_text: str) -> list[Tool]:
    chosen: list[str] = []
    for group, words in GROUP_KEYWORDS.items():
        if any(word in normalized_text for word in words):
            for name in GROUP_TOOLS[group]:
                if name not in chosen:
                    chosen.append(name)
    if not chosen:
        chosen = list(DEFAULT_TOOLS)
    return [REGISTRY[name] for name in chosen if name in REGISTRY]
