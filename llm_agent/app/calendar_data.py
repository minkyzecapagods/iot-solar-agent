"""Eventos de calendário de todos os calendários do HA, normalizados."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta

log = logging.getLogger("calendar")


@dataclass
class Event:
    calendar_id: str
    calendar_name: str
    summary: str
    all_day: bool
    start: datetime  # all-day: 00:00 do primeiro dia
    end: datetime  # all-day: 00:00 do dia seguinte ao último (exclusivo)


def _parse_point(point: dict, clock) -> tuple[datetime | None, bool]:
    if not isinstance(point, dict):
        return None, False
    if point.get("dateTime"):
        return clock.parse(point["dateTime"]), False
    if point.get("date"):
        try:
            day = date.fromisoformat(point["date"])
        except ValueError:
            return None, True
        return clock.day_bounds(day)[0], True
    return None, False


def fetch_events(ha, clock, start: datetime, end: datetime) -> tuple[list[Event], list[dict]]:
    """→ (eventos ordenados, falhas por calendário). Um calendário com erro não derruba os outros."""
    calendars = ha.list_calendars()
    events: list[Event] = []
    failures: list[dict] = []
    for calendar in calendars:
        entity_id = calendar.get("entity_id")
        name = calendar.get("name") or entity_id
        try:
            raw = ha.calendar_events(entity_id, start, end)
        except Exception as exc:  # noqa: BLE001
            failures.append({"calendario": name, "erro": str(exc)[:80]})
            continue
        for item in raw:
            begin, all_day = _parse_point(item.get("start"), clock)
            finish, _ = _parse_point(item.get("end"), clock)
            if begin is None:
                continue
            if finish is None or finish <= begin:
                finish = begin + (timedelta(days=1) if all_day else timedelta(hours=1))
            events.append(Event(entity_id, name, str(item.get("summary") or "(sem título)"), all_day, begin, finish))
    events.sort(key=lambda e: (e.start, not e.all_day, e.summary))
    return events, failures
