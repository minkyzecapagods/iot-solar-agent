"""Estatísticas sobre séries do histórico do HA (média ponderada pelo tempo, mín, máx e tendência)."""
from __future__ import annotations

from datetime import datetime, timedelta

from .util import to_float


def numeric_series(rows: list[dict], start: datetime, end: datetime) -> list[tuple[datetime, float]]:
    """Descarta unavailable/unknown/não numérico e limita ao intervalo; mantém o estado vigente no início."""
    series: list[tuple[datetime, float]] = []
    for row in sorted(rows, key=lambda r: r["t"]):
        value = to_float(row.get("state"))
        if value is None:
            continue
        when = max(row["t"], start)
        if when > end:
            continue
        series.append((when, value))
    return series


def tw_mean(series: list[tuple[datetime, float]], t0: datetime, t1: datetime) -> float | None:
    """Média de uma função em degraus (cada valor vale até a próxima leitura) em [t0, t1]."""
    if not series or t1 <= t0:
        return None
    total = 0.0
    weight = 0.0
    for index, (when, value) in enumerate(series):
        until = series[index + 1][0] if index + 1 < len(series) else t1
        a, b = max(when, t0), min(until, t1)
        if b > a:
            span = (b - a).total_seconds()
            total += value * span
            weight += span
    return total / weight if weight else None


def summarize(series: list[tuple[datetime, float]], start: datetime, end: datetime) -> dict | None:
    if not series:
        return None
    values = [v for _, v in series]
    low, high = min(values), max(values)
    average = tw_mean(series, start, end)
    quarter = (end - start) / 4
    first = tw_mean(series, start, start + quarter)
    last = tw_mean(series, end - quarter, end)

    trend = "estável"
    if first is not None and last is not None:
        change = last - first
        magnitude = max(abs(high), abs(low))
        threshold = max(0.15 * (high - low), 0.01 * magnitude, 1e-9)
        if abs(change) >= threshold:
            trend = "subindo" if change > 0 else "caindo"

    return {
        "media": round(average if average is not None else sum(values) / len(values), 2),
        "minimo": round(low, 2),
        "maximo": round(high, 2),
        "tendencia": trend,
        "ultimo": round(values[-1], 2),
        "amostras": len(values),
    }


def daily_max(series: list[tuple[datetime, float]], tz) -> dict:
    """{date: maior valor do dia local} — serve para sensores de produção diária que zeram à meia-noite."""
    out: dict = {}
    for when, value in series:
        day = when.astimezone(tz).date()
        out[day] = max(out.get(day, value), value)
    return out


def hourly_means(series: list[tuple[datetime, float]], start: datetime, end: datetime, step_min: int = 15):
    """Reamostra em passos regulares (média ponderada) — deixa as curvas dos gráficos lisas e leves."""
    points = []
    cursor = start
    step = timedelta(minutes=step_min)
    while cursor < end:
        value = tw_mean(series, cursor, min(cursor + step, end))
        if value is not None:
            points.append((cursor + step / 2, value))
        cursor += step
    return points
