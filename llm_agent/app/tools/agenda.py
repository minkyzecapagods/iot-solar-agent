"""consultar_agenda — eventos dos calendários do HA (paridade com /hoje do bot)."""
from __future__ import annotations

from datetime import date, timedelta

from ..calendar_data import fetch_events
from ..util import WEEKDAYS_PT
from .base import ToolContext, fail, ok, tool

MAX_EVENTS = 25


def format_event(event, tz) -> dict:
    start = event.start.astimezone(tz)
    day = f"{start:%d/%m}"
    if event.all_day:
        last = (event.end - timedelta(days=1)).astimezone(tz)
        when = f"{day} dia inteiro" + (f" até {last:%d/%m}" if last.date() > start.date() else "")
    else:
        when = f"{day} {start:%H:%M}–{event.end.astimezone(tz):%H:%M}"
    return {"quando": when, "titulo": event.summary, "calendario": event.calendar_name}


@tool(
    "consultar_agenda",
    "Eventos da agenda a partir de uma data. dias=1 é só o dia; use inicio (AAAA-MM-DD) para amanhã ou outra data.",
    {
        "inicio": {"type": "string", "description": "opcional: AAAA-MM-DD (padrão: hoje)"},
        "dias": {"type": "integer", "description": "quantos dias olhar (1 a 31, padrão 1)"},
    },
    (),
    group="agenda",
)
def consultar_agenda(ctx: ToolContext, args: dict) -> dict:
    clock = ctx.clock
    try:
        first = date.fromisoformat(args["inicio"]) if args.get("inicio") else clock.today()
    except ValueError:
        return fail("data inválida; use AAAA-MM-DD")
    days = max(1, min(int(args.get("dias", 1)), 31))

    start = clock.day_bounds(first)[0]
    end = clock.day_bounds(first + timedelta(days=days - 1))[1]
    events, failures = fetch_events(ctx.ha, clock, start, end)

    shown = [format_event(e, clock.tz) for e in events[:MAX_EVENTS]]
    result = ok(
        de=first.isoformat(),
        dias=days,
        dia_semana=WEEKDAYS_PT[first.weekday()],
        total=len(events),
        eventos=shown,
    )
    if len(events) > MAX_EVENTS:
        result["aviso"] = f"mostrando {MAX_EVENTS} de {len(events)}"
    if failures:
        result["calendarios_com_falha"] = [f["calendario"] for f in failures]
    return result
