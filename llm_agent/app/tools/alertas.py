"""criar_alerta, listar_alertas, remover_alerta."""
from __future__ import annotations

from ..alerts import OP_WORDS, parse_operator
from ..entities import resolve_entity
from ..util import fmt_num, is_unavailable, to_float
from .base import ToolContext, fail, ok, tool


@tool(
    "criar_alerta",
    "Cria um aviso permanente: notifica quando um sensor cruzar um limite (ex.: temperatura > 30, umidade < 40).",
    {
        "sensor": {"type": "string", "description": "ex.: temperatura interna, umidade interna"},
        "condicao": {"type": "string", "description": "um de: >, <, >=, <=, == (ou 'acima', 'abaixo')"},
        "valor": {"type": "number", "description": "limite numérico"},
    },
    ("sensor", "condicao", "valor"),
    group="alerta",
)
def criar_alerta(ctx: ToolContext, args: dict) -> dict:
    op = parse_operator(args["condicao"])
    if op is None:
        return fail(f"condição '{args['condicao']}' inválida; use >, <, >=, <= ou ==")

    entity_id, candidates = resolve_entity(args["sensor"], ctx.cfg.entities, ctx.ha.get_states)
    if entity_id is None:
        return fail(f"'{args['sensor']}' é ambíguo" if candidates else f"não encontrei o sensor '{args['sensor']}'", candidatos=candidates)

    state = ctx.ha.get_state(entity_id)
    if state is None:
        return fail(f"a entidade {entity_id} não existe no Home Assistant")
    if not is_unavailable(state.get("state")) and to_float(state["state"]) is None:
        return fail(f"'{args['sensor']}' não é um sensor numérico")

    unit = (state.get("attributes") or {}).get("unit_of_measurement", "")
    try:
        alert = ctx.alerts.add(ctx.phone, args["sensor"], entity_id, op, float(args["valor"]), unit)
    except ValueError as exc:
        return fail(str(exc))

    ctx.actions.append(f"alerta_criado:{alert['id']}")
    return ok(
        id=alert["id"],
        descricao=f"{args['sensor']} {OP_WORDS[op]} {fmt_num(float(args['valor']), 1)} {unit}".strip(),
        ja_existia=bool(alert.get("duplicado")),
        atual=state.get("state"),
    )


@tool("listar_alertas", "Lista os alertas de limiar ativos desta pessoa.", {}, (), group="alerta")
def listar_alertas(ctx: ToolContext, args: dict) -> dict:
    items = [
        {"id": a["id"], "sensor": a["label"], "condicao": f"{OP_WORDS[a['op']]} {fmt_num(a['value'], 1)} {a['unit']}".strip()}
        for a in ctx.alerts.list(ctx.phone)
    ]
    return ok(total=len(items), alertas=items)


@tool(
    "remover_alerta",
    "Remove um alerta de limiar pelo id (veja listar_alertas).",
    {"id": {"type": "string", "description": "id do alerta"}},
    ("id",),
    group="alerta",
)
def remover_alerta(ctx: ToolContext, args: dict) -> dict:
    removed = ctx.alerts.remove(ctx.phone, args["id"])
    if not removed:
        return fail(f"não achei o alerta '{args['id']}'")
    ctx.actions.append(f"alerta_removido:{removed['id']}")
    return ok(removido=removed["id"], sensor=removed["label"])
