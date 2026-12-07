"""Calendário mensal: grade DOM–SÁB, dia atual destacado, faixas de eventos de dia inteiro/multi-dia
e marcadores coloridos por calendário."""
from __future__ import annotations

import calendar as pycal
from datetime import date, timedelta

from ..util import MONTHS_PT
from .theme import CALENDAR_COLORS, Canvas

W = 1200
HEADER_H = 150
CELL_H = 150
COL_W = 160
LEFT = 40
DAY_NAMES = ["DOM", "SEG", "TER", "QUA", "QUI", "SEX", "SÁB"]
LANE_H = 20
LINE_H = 17
MAX_LANES = 3


def month_weeks(year: int, month: int) -> list[list[date]]:
    return pycal.Calendar(firstweekday=6).monthdatescalendar(year, month)


def _truncate(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _lanes(segments: list[dict]) -> list[list[dict]]:
    """Distribui faixas em linhas (lanes) sem sobreposição dentro da semana."""
    lanes: list[list[dict]] = []
    for segment in sorted(segments, key=lambda s: (s["a"], -(s["b"] - s["a"]), s["title"])):
        for lane in lanes:
            if all(segment["a"] > other["b"] or segment["b"] < other["a"] for other in lane):
                lane.append(segment)
                break
        else:
            lanes.append([segment])
    return lanes


def render(events: list, year: int, month: int, today: date, theme: str, tz, failures: list | None = None) -> Canvas:
    weeks = month_weeks(year, month)
    legend_rows = 1
    height = HEADER_H + CELL_H * len(weeks) + 30 + 34 * legend_rows + 20
    cv = Canvas(W, height, theme)
    c = cv.c

    # cor por calendário (ordem de aparição estável)
    colors: dict[str, str] = {}
    names: dict[str, str] = {}
    for event in events:
        if event.calendar_id not in colors:
            colors[event.calendar_id] = CALENDAR_COLORS[len(colors) % len(CALENDAR_COLORS)]
            names[event.calendar_id] = event.calendar_name

    cv.text(LEFT, 52, f"{MONTHS_PT[month - 1].capitalize()} de {year}", size=26, weight="bold")
    cv.text(LEFT, 90, f"{len(events)} evento(s) em {len(colors)} calendário(s)", size=11, color=c["muted"])

    for index, name in enumerate(DAY_NAMES):
        cv.text(LEFT + COL_W * index + COL_W / 2, HEADER_H - 14, name, size=10, weight="bold",
                color=c["accent"] if index in (0, 6) else c["muted"], ha="center")

    for row, week in enumerate(weeks):
        top = HEADER_H + CELL_H * row
        first_day, last_day = week[0], week[-1]
        for col, day in enumerate(week):
            x = LEFT + COL_W * col
            in_month = day.month == month
            cv.card(x + 2, top + 2, COL_W - 4, CELL_H - 4, fill=c["card"] if in_month else c["bg"], radius=8, lw=0.8)
            if day == today:
                cv.dot(x + 22, top + 20, 13, c["accent"])
                cv.text(x + 22, top + 20, str(day.day), size=11, weight="bold", color="#FFFFFF", ha="center")
            else:
                cv.text(x + 22, top + 20, str(day.day), size=11, weight="bold" if in_month else "normal",
                        color=c["text"] if in_month else c["muted"], ha="center", alpha=1.0 if in_month else 0.5)

        # faixas (dia inteiro / multi-dia) que tocam esta semana
        segments, timed_by_day = [], {d: [] for d in week}
        for event in events:
            first = event.start.astimezone(tz).date()
            if event.all_day:
                last = (event.end.astimezone(tz) - timedelta(days=1)).date()
            else:
                last = first
            if last < first_day or first > last_day:
                continue
            if event.all_day or last > first:
                segments.append({
                    "a": max((first - first_day).days, 0), "b": min((last - first_day).days, 6),
                    "title": event.summary, "color": colors[event.calendar_id],
                    "starts_here": first >= first_day, "ends_here": last <= last_day,
                })
            else:
                timed_by_day[first].append(event)

        lanes = _lanes(segments)
        hidden_per_day = {d: 0 for d in week}
        for lane_index, lane in enumerate(lanes):
            for segment in lane:
                if lane_index >= MAX_LANES:
                    for col in range(segment["a"], segment["b"] + 1):
                        hidden_per_day[week[col]] += 1
                    continue
                x0 = LEFT + COL_W * segment["a"] + 6
                width = COL_W * (segment["b"] - segment["a"] + 1) - 12
                y0 = top + 38 + lane_index * LANE_H
                cv.rect(x0, y0, width, LANE_H - 3, segment["color"], radius=5, z=4)
                cv.text(x0 + 6, y0 + (LANE_H - 3) / 2, cv.fit(segment["title"], width - 12, 8, "bold"), size=8, color="#FFFFFF", weight="bold", z=6)

        used_lanes = min(len(lanes), MAX_LANES)
        for col, day in enumerate(week):
            x = LEFT + COL_W * col
            y_start = top + 40 + used_lanes * LANE_H
            room = max(int((top + CELL_H - 8 - y_start) / LINE_H), 0)
            items = sorted(timed_by_day[day], key=lambda e: e.start)
            extra = hidden_per_day[day]
            shown = items if len(items) <= room else items[: max(room - 1, 0)]
            for line, event in enumerate(shown):
                y = y_start + line * LINE_H + LINE_H / 2
                cv.dot(x + 14, y, 3.5, colors[event.calendar_id])
                label = f"{event.start.astimezone(tz):%H:%M} {event.summary}"
                cv.text(x + 22, y, cv.fit(label, COL_W - 32, 8), size=8, color=c["text"])
            overflow = len(items) - len(shown) + extra
            if overflow > 0:
                y = y_start + len(shown) * LINE_H + LINE_H / 2
                cv.text(x + 14, y, f"+{overflow} mais", size=8, color=c["muted"])

    legend_y = HEADER_H + CELL_H * len(weeks) + 24
    x = LEFT
    for calendar_id, color in colors.items():
        label = cv.fit(names[calendar_id], 220, 9)
        cv.dot(x + 6, legend_y, 5, color)
        cv.text(x + 18, legend_y, label, size=9, color=c["muted"])
        x += 40 + cv.measure(label, 9)
    if not colors:
        cv.text(LEFT, legend_y, "Nenhum evento neste mês.", size=10, color=c["muted"])
    if failures:
        cv.text(LEFT, legend_y + 26, f"Calendários com falha: {', '.join(f['calendario'] for f in failures)[:120]}", size=9, color=c["warn"])
    return cv
