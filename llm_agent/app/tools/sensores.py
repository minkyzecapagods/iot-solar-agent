"""ler_sensor, listar_dispositivos."""
from __future__ import annotations

from ..entities import COMPOSITE, resolve_entity, weather_pt
from ..util import fmt_num, is_unavailable, iso, normalize, to_float
from .base import ToolContext, fail, ok, tool



def _updated(ctx: ToolContext, state: dict) -> str | None:
    when = ctx.clock.parse(state.get("last_updated") or state.get("last_changed"))
    return iso(when) if when else None


@tool(
    "ler_sensor",
    "Lê o valor ATUAL de um sensor: temperatura/umidade interna ou externa, potência solar, produção do dia, clima.",
    {"nome": {"type": "string", "description": "ex.: temperatura interna, umidade externa, potência solar, produção hoje, clima"}},
    ("nome",),
    group="sensor",
)
def ler_sensor(ctx: ToolContext, args: dict) -> dict:
    name = args["nome"]
    key = normalize(name)

    for phrase, (first, second, unit) in COMPOSITE.items():
        if phrase in key:
            parts = {}
            for part in (first, second):
                state = ctx.ha.get_state(ctx.cfg.entity(part))
                parts[part.split("_")[0]] = to_float(state.get("state")) if state else None
            known = [v for v in parts.values() if v is not None]
            if not known:
                return fail("os inversores estão indisponíveis no momento")
            result = ok(sensor=phrase, valor=round(sum(known), 2), unidade=unit, por_inversor=parts)
            if len(known) < len(parts):
                result["aviso"] = "total parcial: um inversor está indisponível"
            return result

    entity_id, candidates = resolve_entity(name, ctx.cfg.entities, ctx.ha.get_states)
    if entity_id is None:
        if candidates:
            return fail(f"'{name}' é ambíguo", candidatos=candidates)
        return fail(f"não encontrei um sensor chamado '{name}'")

    state = ctx.ha.get_state(entity_id)
    if state is None:
        return fail(f"a entidade {entity_id} não existe no Home Assistant")

    attrs = state.get("attributes") or {}
    if entity_id.startswith("weather."):
        if is_unavailable(state.get("state")):
            return fail("o clima está indisponível no momento")
        return ok(
            sensor=name,
            condicao=weather_pt(state["state"]),
            temperatura=attrs.get("temperature"),
            umidade=attrs.get("humidity"),
            unidade=attrs.get("temperature_unit", "°C"),
            atualizado_em=_updated(ctx, state),
        )

    if is_unavailable(state.get("state")):
        return fail(f"o sensor '{name}' está indisponível ({state.get('state')})", entity_id=entity_id)

    value = to_float(state["state"])
    result = ok(
        sensor=name,
        entity_id=entity_id,
        valor=round(value, 2) if value is not None else state["state"],
        unidade=attrs.get("unit_of_measurement", ""),
        atualizado_em=_updated(ctx, state),
    )
    return result


DOMAINS_OF_INTEREST = ("sensor", "switch", "light", "fan", "climate")


@tool(
    "listar_dispositivos",
    "Lista dispositivos controláveis e seus estados, ou as entidades de um domínio (sensor, switch, light, fan, climate).",
    {"dominio": {"type": "string", "description": "opcional: sensor, switch, light, fan ou climate"}},
    (),
    group="dispositivos",
)
def listar_dispositivos(ctx: ToolContext, args: dict) -> dict:
    states = ctx.ha.get_states()
    by_id = {s["entity_id"]: s for s in states}
    domain = normalize(args.get("dominio", ""))

    if domain:
        rows = [s for s in states if s["entity_id"].startswith(f"{domain}.")]
        rows.sort(key=lambda s: s["entity_id"])
        items = [
            {
                "id": s["entity_id"],
                "nome": (s.get("attributes") or {}).get("friendly_name", s["entity_id"]),
                "estado": s["state"],
            }
            for s in rows[:25]
        ]
        return ok(dominio=domain, total=len(rows), mostrando=len(items), itens=items)

    controllable = []
    for device in ctx.devices.describe():
        registered = next((d for d in ctx.devices.devices if d.name == device["nome"]), None)
        entity = (registered.entity_id or registered.state_entity) if registered else None
        state = by_id.get(entity) if entity else None
        controllable.append({**device, "estado": state["state"] if state else "desconhecido"})

    counts: dict[str, int] = {}
    unavailable = 0
    for state in states:
        domain_name = state["entity_id"].split(".")[0]
        if domain_name in DOMAINS_OF_INTEREST:
            counts[domain_name] = counts.get(domain_name, 0) + 1
            if is_unavailable(state["state"]):
                unavailable += 1
    return ok(controlaveis=controllable, entidades_por_dominio=counts, indisponiveis=unavailable)
