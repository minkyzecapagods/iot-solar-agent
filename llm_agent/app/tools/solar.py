"""resumo_solar e os geradores de imagem (dashboards e calendário mensal)."""
from __future__ import annotations

import logging
from datetime import date, timedelta

from ..calendar_data import fetch_events
from ..entities import weather_pt
from ..snapshots import climate_snapshot, solar_snapshot
from ..util import MONTHS_PT, fmt_num
from ..visuals import calendario, clima, solar as solar_view
from ..visuals.theme import encode
from .base import ToolContext, fail, ok, tool

log = logging.getLogger("tools.visual")


def _attach(ctx: ToolContext, canvas, caption: str) -> int:
    data, mime = encode(canvas, ctx.cfg.image_max_kb)
    ctx.images.append({"data": data, "mime": mime, "caption": caption})
    kb = len(data) // 1024
    ctx.actions.append(f"imagem:{caption}:{kb}KB")
    log.info("[%s] imagem gerada: %s (%d KB, %s)", ctx.request_id, caption, kb, mime)
    return kb


def _inverter_summary(info: dict) -> dict:
    state = "sem dados"
    if info["connected"] is False:
        state = "offline"
    elif info["power_w"] is not None:
        state = "gerando" if info["power_w"] > 0 else "parado"
    return {
        "estado": state,
        "potencia_w": info["power_w"],
        "producao_hoje_kwh": info["yield_kwh"],
    }


@tool(
    "resumo_solar",
    "Geração solar agora (W) e produção de hoje (kWh) somando Solarman e Sungrow, com o detalhe por inversor.",
    {},
    (),
    group="solar",
)
def resumo_solar(ctx: ToolContext, args: dict) -> dict:
    snapshot = solar_snapshot(ctx, with_history=False)
    if snapshot["total_power_w"] is None and snapshot["total_yield_kwh"] is None:
        return fail("os dois inversores estão indisponíveis no momento")
    result = ok(
        geracao_atual_w=round(snapshot["total_power_w"], 1) if snapshot["total_power_w"] is not None else None,
        producao_hoje_kwh=round(snapshot["total_yield_kwh"], 2) if snapshot["total_yield_kwh"] is not None else None,
        solarman=_inverter_summary(snapshot["inverters"]["solarman"]),
        sungrow=_inverter_summary(snapshot["inverters"]["sungrow"]),
    )
    if snapshot["notes"]:
        result["avisos"] = snapshot["notes"]
    return result


def _hours(args: dict, default: int = 24) -> int:
    return max(1, min(int(args.get("periodo_horas", default)), 168))


@tool(
    "gerar_dashboard_inversores",
    "Gera e anexa uma IMAGEM (dashboard) com geração atual, produção do dia, curvas PV1/PV2 dos inversores e barras semanais.",
    {"periodo_horas": {"type": "integer", "description": "janela das curvas em horas (padrão 24)"}},
    (),
    group="dashboard",
)
def gerar_dashboard_inversores(ctx: ToolContext, args: dict) -> dict:
    hours = _hours(args)
    snapshot = solar_snapshot(ctx, hours=hours)
    canvas = solar_view.render(snapshot, ctx.clock, ctx.cfg.dashboard_theme)
    kb = _attach(ctx, canvas, "Dashboard dos inversores")
    return ok(
        imagem="anexada",
        tamanho_kb=kb,
        geracao_atual_w=round(snapshot["total_power_w"], 1) if snapshot["total_power_w"] is not None else None,
        producao_hoje_kwh=round(snapshot["total_yield_kwh"], 2) if snapshot["total_yield_kwh"] is not None else None,
        avisos=snapshot["notes"] or None,
    )


@tool(
    "gerar_dashboard_clima",
    "Gera e anexa uma IMAGEM (dashboard) com temperatura/umidade interna e externa, condição do tempo, previsão e gráfico de variação.",
    {"periodo_horas": {"type": "integer", "description": "janela do gráfico em horas (padrão 24)"}},
    (),
    group="dashboard",
)
def gerar_dashboard_clima(ctx: ToolContext, args: dict) -> dict:
    hours = _hours(args)
    snapshot = climate_snapshot(ctx, hours=hours)
    canvas = clima.render(snapshot, ctx.clock, ctx.cfg.dashboard_theme, hours)
    kb = _attach(ctx, canvas, "Dashboard de clima")
    return ok(
        imagem="anexada",
        tamanho_kb=kb,
        temperatura_interna_c=snapshot["internal"]["temp"],
        umidade_interna=snapshot["internal"]["humidity"],
        temperatura_externa_c=snapshot["external"]["temp"],
        umidade_externa=snapshot["external"]["humidity"],
        condicao=weather_pt(snapshot["weather_state"]) if snapshot["weather_state"] else None,
        avisos=snapshot["notes"] or None,
    )


@tool(
    "gerar_calendario_mensal",
    "Gera e anexa uma IMAGEM do calendário do mês (todos os calendários), destacando hoje e os eventos.",
    {
        "mes": {"type": "integer", "description": "1 a 12 (padrão: mês atual)"},
        "ano": {"type": "integer", "description": "ex.: 2026 (padrão: ano atual)"},
    },
    (),
    group="agenda",
)
def gerar_calendario_mensal(ctx: ToolContext, args: dict) -> dict:
    today = ctx.clock.today()
    month = int(args.get("mes", today.month))
    year = int(args.get("ano", today.year))
    if not 1 <= month <= 12:
        return fail("mês deve ser de 1 a 12")
    if not 1970 <= year <= 2100:
        return fail("ano fora do intervalo aceito")

    first = date(year, month, 1)
    following = date(year + (month == 12), month % 12 + 1, 1)
    start = ctx.clock.day_bounds(first)[0]
    end = ctx.clock.day_bounds(following)[0]
    events, failures = fetch_events(ctx.ha, ctx.clock, start, end)

    canvas = calendario.render(events, year, month, today, ctx.cfg.calendar_theme, ctx.clock.tz, failures)
    kb = _attach(ctx, canvas, f"Calendário de {MONTHS_PT[month - 1]} de {year}")
    return ok(imagem="anexada", tamanho_kb=kb, mes=f"{MONTHS_PT[month - 1]} de {year}", total_eventos=len(events),
              calendarios_com_falha=[f["calendario"] for f in failures] or None)
