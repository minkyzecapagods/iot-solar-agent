"""Dashboard dos inversores (Solarman / Sungrow): cartões, curvas PV1/PV2 e barras de produção."""
from __future__ import annotations

import matplotlib.dates as mdates

from ..util import fmt_num
from .theme import Canvas, axis_unit, break_gaps

W, H = 1200, 1200
WEEKDAY_ABBR = ["seg", "ter", "qua", "qui", "sex", "sáb", "dom"]


def _kpi(cv: Canvas, x, y, w, title, value, unit, color):
    cv.card(x, y, w, 92)
    cv.text(x + 18, y + 24, title, size=10, color=cv.c["muted"])
    if unit:
        cv.value_unit(x + 18, y + 68, value, unit, size=24, color=color)
    else:
        cv.text(x + 18, y + 64, value, size=16, weight="bold", color=color)


def _status_line(cv: Canvas, x, y, label, value, state):
    colors = {"ok": cv.c["ok"], "bad": cv.c["bad"], "warn": cv.c["warn"], "off": cv.c["neutral"]}
    cv.dot(x + 6, y, 5, colors[state])
    cv.text(x + 20, y, label, size=10, color=cv.c["muted"])
    cv.text(x + 250, y, value, size=10, weight="bold", ha="right")


def _inverter_row(cv: Canvas, snap: dict, key: str, y: int):
    info = snap["inverters"][key]
    c = cv.c
    brand = c["solarman"] if key == "solarman" else c["sungrow"]

    cv.text(40, y + 14, f"{info['label']}", size=15, weight="bold")
    cv.text(40 + 11 * len(info["label"]) + 20, y + 15, f"{info['role']}", size=10, color=c["muted"])

    top = y + 36
    # cartões PV1 / PV2
    for index, (pv, color) in enumerate((("pv1_w", c["pv1"]), ("pv2_w", c["pv2"]))):
        cy = top + index * 112
        cv.card(40, cy, 250, 100)
        cv.text(58, cy + 26, f"Potência PV{index + 1}", size=10, color=c["muted"])
        value = info[pv]
        if value is None:
            cv.text(58, cy + 64, "indisponível", size=14, weight="bold", color=c["neutral"])
        else:
            cv.value_unit(58, cy + 70, fmt_num(value, 0), "W", size=22, color=color)
        cv.rect(40, cy + 14, 5, 72, color, radius=2)

    # gráfico PV1/PV2
    cv.card(306, top, 520, 212)
    ax = cv.chart_axes(346, top + 22, 462, 150)
    plotted = False
    peak = 0.0
    for pv, color, name in (("pv1", c["pv1"], "PV1"), ("pv2", c["pv2"], "PV2")):
        points = snap["series"].get((key, pv)) or []
        if points:
            xs, ys = break_gaps(points, 45 * 60)
            ax.plot(xs, ys, color=color, lw=1.8, label=name)
            peak = max(peak, max(p[1] for p in points))
            plotted = True
    if plotted:
        ax.set_ylim(0, max(peak, 100) * 1.15)
        axis_unit(ax, "W", c["muted"])
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%H:%M", tz=snap["_tz"]))
        ax.xaxis.set_major_locator(mdates.AutoDateLocator(maxticks=6))
        legend = ax.legend(loc="upper left", ncol=2, frameon=False, fontsize=8, labelcolor=c["muted"])
        legend.set_zorder(10)
    else:
        ax.axis("off")
        cv.placeholder(306, top, 520, 212, "sem dados de potência no período")
    cv.text(326, top + 200, "curva de potência por string (média a cada 15 min)", size=8, color=c["muted"])

    # cartões de status
    cv.card(842, top, 318, 212)
    cv.text(860, top + 24, "Status", size=11, weight="bold")
    rows = []
    conn = info["connected"]
    rows.append(("Conexão", "sem dados" if conn is None else ("conectado" if conn else "desconectado"),
                 "off" if conn is None else ("ok" if conn else "bad")))
    if key == "solarman":
        fault, alarm = info.get("fault"), info.get("alarm")
        rows.append(("Falha do dispositivo", fault or "sem dados", "off" if fault is None else ("ok" if fault.lower() in ("0", "none", "no fault", "ok", "normal") else "warn")))
        rows.append(("Alarme do dispositivo", alarm or "sem dados", "off" if alarm is None else ("ok" if alarm.lower() in ("0", "none", "no alarm", "ok", "normal") else "warn")))
    else:
        temp = info.get("temp_c")
        modbus = info.get("modbus")
        rows.append(("Temperatura interna", "sem dados" if temp is None else f"{fmt_num(temp, 1)} °C", "off" if temp is None else "ok"))
        rows.append(("Status Modbus", modbus or "sem dados", "off" if modbus is None else "ok"))
    rows.append(("Produção hoje", "sem dados" if info["yield_kwh"] is None else f"{fmt_num(info['yield_kwh'], 2)} kWh",
                 "off" if info["yield_kwh"] is None else "ok"))
    for index, (label, value, state) in enumerate(rows):
        _status_line(cv, 860, top + 62 + index * 34, label, value, state)
    return brand


def _weekly(cv: Canvas, snap: dict, y: int):
    c = cv.c
    cv.text(40, y + 14, "Produção semanal", size=15, weight="bold")
    cv.card(40, y + 36, 1120, 300)
    weekly = snap["weekly"]
    ax = cv.chart_axes(90, y + 62, 1040, 224)
    if not weekly or all(row["solarman"] is None and row["sungrow"] is None for row in weekly):
        ax.axis("off")
        cv.placeholder(40, y + 36, 1120, 300, "sem histórico de produção")
        return
    labels = [f"{WEEKDAY_ABBR[row['day'].weekday()]} {row['day']:%d/%m}" for row in weekly]
    solarman = [row["solarman"] or 0 for row in weekly]
    sungrow = [row["sungrow"] or 0 for row in weekly]
    ax.bar(labels, solarman, color=c["solarman"], width=0.55, label="Solarman")
    ax.bar(labels, sungrow, bottom=solarman, color=c["sungrow"], width=0.55, label="Sungrow")
    for index, (a, b) in enumerate(zip(solarman, sungrow)):
        if a + b > 0:
            ax.text(index, a + b, f"{fmt_num(a + b, 1)}", ha="center", va="bottom", fontsize=9, color=c["text"])
    axis_unit(ax, "kWh", c["muted"])
    ax.tick_params(axis="x", labelsize=9)
    ax.grid(axis="x", visible=False)
    ax.set_ylim(top=max(max(a + b for a, b in zip(solarman, sungrow)) * 1.18, 1))
    ax.legend(loc="upper left", ncol=2, frameon=False, fontsize=9, labelcolor=c["muted"])


def render(snapshot: dict, clock, theme: str) -> Canvas:
    snapshot = {**snapshot, "_tz": clock.tz}
    cv = Canvas(W, H, theme)
    c = cv.c

    cv.text(40, 44, "Monitoramento Fotovoltaico", size=22, weight="bold")
    cv.text(40, 76, f"Solarman e Sungrow · {clock.now():%d/%m/%Y %H:%M}", size=11, color=c["muted"])

    total_power = snapshot["total_power_w"]
    total_yield = snapshot["total_yield_kwh"]
    _kpi(cv, 40, 104, 360, "Geração atual total",
         "indisponível" if total_power is None else fmt_num(total_power, 0), "" if total_power is None else "W",
         c["accent"] if total_power is not None else c["neutral"])
    _kpi(cv, 420, 104, 360, "Produção hoje",
         "indisponível" if total_yield is None else fmt_num(total_yield, 2), "" if total_yield is None else "kWh",
         c["ok"] if total_yield is not None else c["neutral"])

    for index, (key, _, _) in enumerate((("solarman", 0, 0), ("sungrow", 0, 0))):
        info = snapshot["inverters"][key]
        cx = 800 + index * 190
        cv.card(cx, 104, 180, 92)
        cv.text(cx + 16, 128, info["label"], size=11, weight="bold")
        conn = info["connected"]
        power = info["power_w"]
        state, color = (("sem dados", c["neutral"]) if conn is None and power is None
                        else ("offline", c["bad"]) if conn is False
                        else ("gerando", c["ok"]) if (power or 0) > 0 else ("parado", c["warn"]))
        cv.dot(cx + 22, 166, 6, color)
        cv.text(cx + 36, 166, state, size=11, color=color, weight="bold")

    _inverter_row(cv, snapshot, "solarman", 226)
    _inverter_row(cv, snapshot, "sungrow", 226 + 292)
    _weekly(cv, snapshot, 226 + 292 * 2 + 4)

    if snapshot["notes"]:
        cv.text(40, H - 18, "Avisos: " + "; ".join(snapshot["notes"])[:150], size=9, color=c["warn"])
    return cv
