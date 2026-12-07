"""Resolução de nomes falados ("temperatura externa") para entidades do Home Assistant."""
from __future__ import annotations

from .util import normalize


def alias_table(entities: dict) -> dict[str, str]:
    e = entities
    table = {
        "temperatura": e["internal_temp"],
        "temperatura interna": e["internal_temp"],
        "temperatura ambiente": e["internal_temp"],
        "temperatura dentro": e["internal_temp"],
        "temperatura de dentro": e["internal_temp"],
        "temperatura do ambiente": e["internal_temp"],
        "temp interna": e["internal_temp"],
        "umidade": e["internal_humidity"],
        "umidade interna": e["internal_humidity"],
        "umidade ambiente": e["internal_humidity"],
        "umidade dentro": e["internal_humidity"],
        "temperatura externa": e["external_temp"],
        "temperatura local": e["external_temp"],
        "temperatura fora": e["external_temp"],
        "temperatura de fora": e["external_temp"],
        "temperatura exterior": e["external_temp"],
        "umidade externa": e["external_humidity"],
        "umidade local": e["external_humidity"],
        "umidade fora": e["external_humidity"],
        "umidade de fora": e["external_humidity"],
        "clima": e["weather"],
        "tempo": e["weather"],
        "previsao": e["weather"],
        "solarman": e["solarman_power"],
        "potencia solarman": e["solarman_power"],
        "inversor novo": e["solarman_power"],
        "sungrow": e["sungrow_power"],
        "potencia sungrow": e["sungrow_power"],
        "inversor velho": e["sungrow_power"],
        "inversor antigo": e["sungrow_power"],
        "pv1 solarman": e["solarman_pv1"],
        "pv2 solarman": e["solarman_pv2"],
        "pv1 sungrow": e["sungrow_pv1"],
        "pv2 sungrow": e["sungrow_pv2"],
        "producao solarman": e["solarman_yield"],
        "producao sungrow": e["sungrow_yield"],
    }
    return {normalize(key): value for key, value in table.items()}


# Nomes que somam os dois inversores
COMPOSITE = {
    "potencia solar": ("solarman_power", "sungrow_power", "W"),
    "geracao solar": ("solarman_power", "sungrow_power", "W"),
    "geracao atual": ("solarman_power", "sungrow_power", "W"),
    "potencia total": ("solarman_power", "sungrow_power", "W"),
    "energia solar": ("solarman_yield", "sungrow_yield", "kWh"),
    "producao hoje": ("solarman_yield", "sungrow_yield", "kWh"),
    "producao solar": ("solarman_yield", "sungrow_yield", "kWh"),
    "producao do dia": ("solarman_yield", "sungrow_yield", "kWh"),
}


def resolve_entity(name: str, entities: dict, states_loader) -> tuple[str | None, list[str]]:
    """→ (entity_id | None, candidatos). `states_loader()` só é chamado se precisar buscar por nome."""
    key = normalize(name)
    if not key:
        return None, []

    table = alias_table(entities)
    if key in table:
        return table[key], []

    if "." in key and " " not in key:  # já é um entity_id
        return key, []

    # busca aproximada pelos nomes amigáveis: todas as palavras da consulta precisam aparecer
    words = [w for w in key.replace("_", " ").split() if len(w) > 2]
    if not words:
        return None, []
    scored: list[tuple[int, str]] = []
    for state in states_loader():
        entity_id = state.get("entity_id", "")
        friendly = normalize((state.get("attributes") or {}).get("friendly_name", ""))
        haystack = f"{normalize(entity_id.replace('_', ' '))} {friendly}"
        if all(word in haystack for word in words):
            scored.append((len(haystack), entity_id))
    scored.sort()
    candidates = [entity_id for _, entity_id in scored[:5]]
    if len(candidates) == 1:
        return candidates[0], []
    # vários: se um é exatamente o nome amigável, usa; senão devolve candidatos
    return None, candidates


WEATHER_PT = {
    "clear-night": "noite limpa", "cloudy": "nublado", "exceptional": "excepcional", "fog": "neblina",
    "hail": "granizo", "lightning": "raios", "lightning-rainy": "tempestade", "partlycloudy": "parcialmente nublado",
    "pouring": "chuva forte", "rainy": "chuva", "snowy": "neve", "snowy-rainy": "chuva com neve",
    "sunny": "ensolarado", "windy": "ventania", "windy-variant": "ventania nublada",
}


def weather_pt(state: str | None) -> str:
    return WEATHER_PT.get(str(state), str(state))
