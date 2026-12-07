"""controlar_dispositivo — só dispositivos e ações da allowlist (config/devices.json)."""
from __future__ import annotations

from ..devices import canonical_action
from .base import ToolContext, fail, ok, tool


@tool(
    "controlar_dispositivo",
    "Liga ou desliga um dispositivo permitido (ventilador, lâmpada, bomba...). Use depois de checar o sensor, se o pedido tiver condição.",
    {
        "nome": {"type": "string", "description": "nome do dispositivo, ex.: ventilador"},
        "acao": {"type": "string", "description": "ligar ou desligar"},
        "duracao_min": {"type": "integer", "description": "opcional: desligar sozinho após N minutos"},
    },
    ("nome", "acao"),
    group="controle",
)
def controlar_dispositivo(ctx: ToolContext, args: dict) -> dict:
    registry = ctx.devices
    if not registry.devices:
        return fail("nenhum dispositivo controlável está configurado (config/devices.json)")

    device = registry.find(args["nome"])
    if device is None:
        return fail(f"dispositivo '{args['nome']}' não é permitido", permitidos=[d.name for d in registry.devices])

    action = canonical_action(args["acao"])
    if action is None or action not in device.actions:
        return fail(f"ação '{args['acao']}' não permitida para {device.name}", acoes_permitidas=list(device.actions))

    requested = int(args["duracao_min"]) * 60 if args.get("duracao_min") else None
    if requested is not None and requested <= 0:
        return fail("duracao_min deve ser maior que zero")
    duration = registry.effective_duration(device, requested) if action == "ligar" else None

    if device.requires_confirmation:
        when = f" por {duration // 60} min" if duration else ""
        question = f"Confirma {action} {device.name}{when}? Responda SIM para confirmar."
        ctx.pending_confirmation = {"device": device.name, "action": action, "duration_s": requested, "pergunta": question}
        ctx.actions.append(f"confirmacao_pedida:{device.name}:{action}")
        return {"ok": False, "requer_confirmacao": True, "pergunta": question}

    result = registry.actuate(device, action, requested)
    ctx.actions.append(f"acionar:{device.name}:{action}")
    return result if not result.get("ok") else ok(**{k: v for k, v in result.items() if k != "ok"})
