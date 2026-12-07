"""consultar_historico: média, mínimo, máximo e tendência."""
from __future__ import annotations

from datetime import timedelta

from ..entities import resolve_entity
from ..history_utils import numeric_series, summarize
from ..util import iso
from .base import ToolContext, fail, ok, tool

MAX_HOURS = 168


@tool(
    "consultar_historico",
    "Estatísticas de um sensor num período passado: média, mínimo, máximo e tendência (subindo/caindo/estável).",
    {
        "sensor": {"type": "string", "description": "ex.: temperatura interna, umidade externa"},
        "horas": {"type": "integer", "description": "janela em horas (1 a 168)"},
    },
    ("sensor",),
    group="historico",
)
def consultar_historico(ctx: ToolContext, args: dict) -> dict:
    hours = max(1, min(int(args.get("horas", 24)), MAX_HOURS))
    entity_id, candidates = resolve_entity(args["sensor"], ctx.cfg.entities, ctx.ha.get_states)
    if entity_id is None:
        return fail(f"'{args['sensor']}' é ambíguo" if candidates else f"não encontrei o sensor '{args['sensor']}'", candidatos=candidates)

    end = ctx.clock.now()
    start = end - timedelta(hours=hours)
    history = ctx.ha.get_history([entity_id], start, end)
    series = numeric_series(history.get(entity_id, []), start, end)
    stats = summarize(series, start, end)
    if stats is None:
        return fail(f"sem leituras numéricas de '{args['sensor']}' nas últimas {hours} h (sensor indisponível ou não numérico)")

    state = ctx.ha.get_state(entity_id)
    unit = ((state or {}).get("attributes") or {}).get("unit_of_measurement", "")
    return ok(sensor=args["sensor"], horas=hours, unidade=unit, inicio=iso(start), fim=iso(end), **stats)
