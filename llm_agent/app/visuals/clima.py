"""Dashboard de clima: condições, previsão, ambiente interno/externo (valores, tendência, gauges)."""
from __future__ import annotations

import matplotlib.dates as mdates
from matplotlib.patches import Wedge

from ..entities import weather_pt
from ..util import fmt_num
from .theme import Canvas, axis_unit, break_gaps

W, H = 1200, 1180
DAY_ABBR = ["seg", "ter", "qua", "qui", "sex", "sáb", "dom"]

CONDITION_COLORS = {
    "sunny": "#F6C400", "clear-night": "#6D4DB3", "partlycloudy": "#8FA3B3", "cloudy": "#B5BEC6",
    "rainy": "#3C8DD9", "pouring": "#1F5FA8", "lightning-rainy": "#5B3DAF", "lightning": "#7C5CC4",
    "fog": "#C9CED3", "snowy": "#9FD3F0", "snowy-rainy": "#7FB5DC", "windy": "#86B8B0", "hail": "#6FA3C8",
}

COND_SHORT = {
    "sunny": "Sol", "clear-night": "Noite", "partlycloudy": "P. nublado", "cloudy": "Nublado", "rainy": "Chuva",
    "pouring": "Chuvão", "lightning-rainy": "Tempestade", "lightning": "Raios", "fog": "Neblina", "snowy": "Neve",
}


def _gauge(cv: Canvas, cx, cy, radius, value, title, color):
    c = cv.c
    ax = cv.ax
    ax.add_patch(Wedge((cx, cy), radius, 180, 360, width=radius * 0.22, facecolor=c["chip"], edgecolor="none", zorder=3))
    if value is not None:
        pct = max(0.0, min(100.0, value))
        # o eixo Y está invertido: ângulos 180→360 desenham a metade de cima
        ax.add_patch(Wedge((cx, cy), radius, 180, 180 + 180 * pct / 100, width=radius * 0.22, facecolor=color, edgecolor="none", zorder=4))
    cv.text(cx, cy - radius * 0.28, "n/d" if value is None else f"{fmt_num(value, 0)}%", size=18, weight="bold", ha="center")
    cv.text(cx, cy + 20, title, size=10, color=c["muted"], ha="center")


def _spark(cv: Canvas, x, y, w, h, points, color, tz):
    ax = cv.chart_axes(x, y, w, h)
    ax.grid(False)
    if len(points) >= 2:
        xs, ys = break_gaps(points, 45 * 60)
        ax.plot(xs, ys, color=color, lw=1.6)
        low, high = min(p[1] for p in points), max(p[1] for p in points)
        pad = max((high - low) * 0.25, 0.3)
        ax.set_ylim(low - pad, high + pad)
        ax.fill_between([p[0] for p in points], [p[1] for p in points], low - pad, color=color, alpha=0.12)
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%H:%M", tz=tz))
        ax.xaxis.set_major_locator(mdates.AutoDateLocator(maxticks=4))
    else:
        ax.axis("off")
        cv.text(x + w / 2, y + h / 2, "sem histórico", size=9, color=cv.c["muted"], ha="center")


def _ambient(cv: Canvas, x, y, title, data, temp_series, humidity_color, temp_color, tz):
    c = cv.c
    cv.card(x, y, 540, 232)
    cv.text(x + 20, y + 26, title, size=13, weight="bold")
    if data["alert"]:
        cv.rect(x + 420, y + 12, 100, 28, c["bad"], radius=14)
        cv.text(x + 470, y + 27, "ALERTA", size=10, weight="bold", color="#FFFFFF", ha="center")
    temp = data["temp"]
    if temp is None:
        cv.text(x + 20, y + 76, "indisponível", size=16, weight="bold", color=c["neutral"])
    else:
        cv.value_unit(x + 20, y + 84, fmt_num(temp, 1), "°C", size=30, unit_size=13, color=temp_color)
    cv.text(x + 20, y + 108, "temperatura", size=9, color=c["muted"])
    _spark(cv, x + 56, y + 124, 270, 92, temp_series, temp_color, tz)
    _gauge(cv, x + 430, y + 150, 74, data["humidity"], "umidade", humidity_color)


def _forecast(cv: Canvas, snap: dict, x, y, w):
    c = cv.c
    cv.card(x, y, w, 300)
    state = snap["weather_state"]
    cv.text(x + 20, y + 30, "Condição atual", size=10, color=c["muted"])
    cv.text(x + 20, y + 62, weather_pt(state).capitalize() if state else "indisponível", size=19, weight="bold")
    temp = snap["weather_temp"]
    cv.text(x + w - 20, y + 54, "n/d" if temp is None else f"{fmt_num(temp, 1)} {snap['weather_unit']}", size=22, weight="bold", ha="right")
    hum = snap["weather_humidity"]
    cv.text(x + w - 20, y + 82, "" if hum is None else f"umidade {fmt_num(hum, 0)}%", size=10, color=c["muted"], ha="right")

    daily = snap["daily"]
    if not daily:
        cv.placeholder(x, y + 100, w, 190, "previsão indisponível")
        return
    columns = len(daily)
    step = (w - 40) / columns
    cv.text(x + 20, y + 112, "Próximos dias", size=10, color=c["muted"])
    lows = [d.get("templow") for d in daily if d.get("templow") is not None]
    highs = [d.get("temperature") for d in daily if d.get("temperature") is not None]
    for index, item in enumerate(daily):
        cx = x + 20 + step * index + step / 2
        when = cv_parse(item.get("datetime"), snap["_clock"])
        label = DAY_ABBR[when.weekday()] if when else "—"
        cv.text(cx, y + 138, label, size=10, color=c["muted"], ha="center")
        cond = item.get("condition")
        cv.rect(cx - 22, y + 152, 44, 8, CONDITION_COLORS.get(cond, c["neutral"]), radius=4)
        cv.text(cx, y + 176, COND_SHORT.get(cond, str(cond or "—")), size=8, color=c["muted"], ha="center")
        high, low = item.get("temperature"), item.get("templow")
        cv.text(cx, y + 202, "n/d" if high is None else f"{fmt_num(high, 1)}°", size=12, weight="bold", ha="center")
        cv.text(cx, y + 222, "" if low is None else f"{fmt_num(low, 1)}°", size=10, color=c["muted"], ha="center")
        prob = item.get("precipitation_probability")
        rain = item.get("precipitation")
        if prob is not None or rain is not None:
            amount = (prob if prob is not None else min(100, (rain or 0) * 10)) / 100
            cv.rect(cx - 16, y + 262 - 26 * amount, 32, max(26 * amount, 2), "#3C8DD9", radius=3)
            cv.text(cx, y + 278, f"{fmt_num(prob, 0)}%" if prob is not None else f"{fmt_num(rain, 1)}mm", size=8, color=c["muted"], ha="center")
    cv.text(x + 20, y + 250, "chuva", size=8, color=c["muted"])


def cv_parse(value, clock):
    return clock.parse(value) if value else None


def _timeline(cv: Canvas, snap: dict, y: int, clock, hours: int):
    c = cv.c
    cv.card(40, y, 1120, 110)
    cv.text(60, y + 24, f"Condição do tempo — últimas {hours} h", size=11, weight="bold")
    segments = snap["weather_timeline"]
    if not segments:
        cv.placeholder(40, y + 30, 1120, 80, "sem histórico do clima")
        return
    start = clock.now().timestamp() - hours * 3600
    span = hours * 3600
    left, width = 60, 1080
    for begin, end, state in segments:
        a = max(begin.timestamp(), start)
        b = min(end.timestamp(), start + span)
        if b <= a:
            continue
        x0 = left + (a - start) / span * width
        w = (b - a) / span * width
        cv.rect(x0, y + 44, max(w - 1, 1), 28, CONDITION_COLORS.get(state, c["neutral"]), radius=3)
        if w > 74:
            cv.text(x0 + w / 2, y + 58, COND_SHORT.get(state, state), size=8, color="#FFFFFF", weight="bold", ha="center")
    for step in range(0, hours + 1, max(hours // 6, 1)):
        tick = start + step * 3600
        x0 = left + step / hours * width
        from datetime import datetime

        align = "left" if step == 0 else ("right" if step >= hours - 1 else "center")
        cv.text(x0, y + 90, f"{datetime.fromtimestamp(tick, clock.tz):%H:%M}", size=8, color=c["muted"], ha=align)


def render(snapshot: dict, clock, theme: str, hours: int) -> Canvas:
    snapshot = {**snapshot, "_clock": clock}
    cv = Canvas(W, H, theme)
    c = cv.c

    cv.text(40, 44, "Clima e Tempo", size=22, weight="bold")
    cv.text(40, 76, f"Ambiente interno, externo e previsão · {clock.now():%d/%m/%Y %H:%M}", size=11, color=c["muted"])

    _timeline(cv, snapshot, 100, clock, min(hours, 48))

    _forecast(cv, snapshot, 40, 232, 1120)

    _ambient(cv, 40, 552, "Ambiente interno", snapshot["internal"], snapshot["series"].get("internal_temp", []),
             c["pv2"], c["temp_in"], clock.tz)
    _ambient(cv, 620, 552, "Ambiente externo", snapshot["external"], snapshot["series"].get("external_temp", []),
             c["temp_out"], c["temp_out"], clock.tz)

    # variação térmica no período
    cv.card(40, 804, 1120, 330)
    cv.text(60, 830, f"Variação de temperatura — últimas {hours} h", size=12, weight="bold")
    ax = cv.chart_axes(100, 850, 1030, 250)
    internal = snapshot["series"].get("internal_temp", [])
    external = snapshot["series"].get("external_temp", [])
    if internal or external:
        for points, color, name in ((internal, c["temp_in"], "Interna"), (external, c["temp_out"], "Externa")):
            if points:
                xs, ys = break_gaps(points, 45 * 60)
                ax.plot(xs, ys, color=color, lw=2, label=name)
        axis_unit(ax, "°C", c["muted"])
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%H:%M", tz=clock.tz))
        ax.xaxis.set_major_locator(mdates.AutoDateLocator(maxticks=8))
        ax.legend(loc="upper left", ncol=2, frameon=False, fontsize=9, labelcolor=c["muted"])
    else:
        ax.axis("off")
        cv.placeholder(40, 804, 1120, 330, "sem histórico de temperatura")

    if snapshot["notes"]:
        cv.text(40, H - 18, "Avisos: " + "; ".join(snapshot["notes"])[:150], size=9, color=c["warn"])
    return cv
