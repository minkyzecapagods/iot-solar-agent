"""Coleta de dados (estados + histórico) para as tools e para os dashboards."""
from __future__ import annotations

import logging
from datetime import timedelta

from .history_utils import daily_max, hourly_means, numeric_series
from .util import is_unavailable, to_float

log = logging.getLogger("snapshots")

INVERTERS = (
    ("solarman", "Solarman", "Inversor novo"),
    ("sungrow", "Sungrow", "Inversor antigo"),
)


def _value(states: dict, entity_id: str) -> float | None:
    state = states.get(entity_id)
    return to_float(state.get("state")) if state else None


def _text(states: dict, entity_id: str) -> str | None:
    state = states.get(entity_id)
    if not state or is_unavailable(state.get("state")):
        return None
    return str(state["state"])


def _connected(states: dict, entity_id: str) -> bool | None:
    state = _text(states, entity_id)
    if state is None:
        return None
    return state.lower() in ("on", "connected", "true")


def solar_snapshot(ctx, hours: int = 24, with_history: bool = True) -> dict:
    cfg, ha, clock = ctx.cfg, ctx.ha, ctx.clock
    entity = cfg.entity
    states = {s["entity_id"]: s for s in ha.get_states()}

    snapshot: dict = {"inverters": {}, "notes": []}
    total_power = 0.0
    total_yield = 0.0
    any_power = any_yield = False

    for key, label, role in INVERTERS:
        power = _value(states, entity(f"{key}_power"))
        daily = _value(states, entity(f"{key}_yield"))
        info = {
            "label": label,
            "role": role,
            "power_w": power,
            "pv1_w": _value(states, entity(f"{key}_pv1")),
            "pv2_w": _value(states, entity(f"{key}_pv2")),
            "yield_kwh": daily,
            "connected": _connected(states, entity(f"{key}_connection")),
        }
        if key == "solarman":
            info["fault"] = _text(states, entity("solarman_fault"))
            info["alarm"] = _text(states, entity("solarman_alarm"))
        else:
            info["temp_c"] = _value(states, entity("sungrow_temp"))
            info["modbus"] = _text(states, entity("sungrow_modbus"))
        snapshot["inverters"][key] = info
        if power is not None:
            total_power += power
            any_power = True
        if daily is not None:
            total_yield += daily
            any_yield = True

    snapshot["total_power_w"] = total_power if any_power else None
    snapshot["total_yield_kwh"] = total_yield if any_yield else None
    for key, label, _ in INVERTERS:
        if snapshot["inverters"][key]["power_w"] is None:
            snapshot["notes"].append(f"{label}: potência indisponível")
        if snapshot["inverters"][key]["yield_kwh"] is None:
            snapshot["notes"].append(f"{label}: produção do dia indisponível")

    snapshot["series"] = {}
    snapshot["weekly"] = []
    if not with_history:
        return snapshot

    now = clock.now()
    start = now - timedelta(hours=hours)
    pv_entities = {
        (key, pv): entity(f"{key}_{pv}") for key, _, _ in INVERTERS for pv in ("pv1", "pv2")
    }
    try:
        history = ha.get_history(list(pv_entities.values()), start, now)
        for (key, pv), entity_id in pv_entities.items():
            series = numeric_series(history.get(entity_id, []), start, now)
            step = 15 if hours <= 48 else 60
            snapshot["series"][(key, pv)] = hourly_means(series, start, now, step)
    except Exception as exc:  # noqa: BLE001
        log.warning("histórico de potência indisponível: %s", exc)
        snapshot["notes"].append("histórico de potência indisponível")

    week_start = clock.day_bounds(clock.today() - timedelta(days=6))[0]
    yield_entities = {key: entity(f"{key}_yield") for key, _, _ in INVERTERS}
    try:
        history = ha.get_history(list(yield_entities.values()), week_start, now)
        per_inverter = {
            key: daily_max(numeric_series(history.get(entity_id, []), week_start, now), clock.tz)
            for key, entity_id in yield_entities.items()
        }
        for offset in range(6, -1, -1):
            day = clock.today() - timedelta(days=offset)
            snapshot["weekly"].append(
                {"day": day, **{key: per_inverter[key].get(day) for key in yield_entities}}
            )
    except Exception as exc:  # noqa: BLE001
        log.warning("histórico semanal indisponível: %s", exc)
        snapshot["notes"].append("histórico semanal indisponível")
    return snapshot


def climate_snapshot(ctx, hours: int = 24) -> dict:
    cfg, ha, clock = ctx.cfg, ctx.ha, ctx.clock
    entity = cfg.entity
    states = {s["entity_id"]: s for s in ha.get_states()}

    weather = states.get(entity("weather")) or {}
    attrs = weather.get("attributes") or {}
    snap: dict = {
        "notes": [],
        "weather_state": None if is_unavailable(weather.get("state")) else weather.get("state"),
        "weather_temp": to_float(attrs.get("temperature")),
        "weather_humidity": to_float(attrs.get("humidity")),
        "weather_unit": attrs.get("temperature_unit") or "°C",
        "internal": {
            "temp": _value(states, entity("internal_temp")),
            "humidity": _value(states, entity("internal_humidity")),
            "alert": (_text(states, entity("internal_temp_alert")) or "").lower() == "on",
        },
        "external": {
            "temp": _value(states, entity("external_temp")),
            "humidity": _value(states, entity("external_humidity")),
            "alert": (_text(states, entity("external_temp_alert")) or "").lower() == "on",
        },
        "series": {},
        "weather_timeline": [],
        "daily": [],
        "hourly": [],
    }

    now = clock.now()
    start = now - timedelta(hours=hours)
    tracked = {
        "internal_temp": entity("internal_temp"),
        "external_temp": entity("external_temp"),
        "internal_humidity": entity("internal_humidity"),
        "external_humidity": entity("external_humidity"),
    }
    try:
        history = ha.get_history(list(tracked.values()) + [entity("weather")], start, now)
        step = 15 if hours <= 48 else 60
        for name, entity_id in tracked.items():
            snap["series"][name] = hourly_means(numeric_series(history.get(entity_id, []), start, now), start, now, step)
        rows = sorted(history.get(entity("weather"), []), key=lambda r: r["t"])
        for index, row in enumerate(rows):
            until = rows[index + 1]["t"] if index + 1 < len(rows) else now
            if is_unavailable(row["state"]):
                continue
            snap["weather_timeline"].append((max(row["t"], start), min(until, now), str(row["state"])))
    except Exception as exc:  # noqa: BLE001
        log.warning("histórico de clima indisponível: %s", exc)
        snap["notes"].append("histórico de clima indisponível")

    for kind, key, size in (("daily", "daily", 5), ("hourly", "hourly", 5)):
        try:
            forecast = ha.weather_forecast(entity("weather"), kind)
            snap[key] = forecast[:size]
        except Exception as exc:  # noqa: BLE001
            log.info("previsão %s indisponível: %s", kind, exc)
            snap["notes"].append(f"previsão {kind} indisponível")
    return snap
