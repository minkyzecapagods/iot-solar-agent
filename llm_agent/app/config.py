"""Configuração do llm_agent, lida de variáveis de ambiente (.env)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping

ROOT_DIR = Path(__file__).resolve().parent.parent


def _int(env: Mapping[str, str], key: str, default: int) -> int:
    try:
        return int(str(env.get(key, "")).strip())
    except ValueError:
        return default


def _float(env: Mapping[str, str], key: str, default: float) -> float:
    try:
        return float(str(env.get(key, "")).strip().replace(",", "."))
    except ValueError:
        return default


def _str(env: Mapping[str, str], key: str, default: str) -> str:
    value = str(env.get(key, "")).strip()
    return value or default


def _path(env: Mapping[str, str], key: str, default: Path) -> Path:
    value = str(env.get(key, "")).strip()
    path = Path(value) if value else default
    return path if path.is_absolute() else (ROOT_DIR / path)


# IDs de entidades conforme os dashboards do Home Assistant do projeto.
# Solarman = inversor novo (external_area_inverter_*); Sungrow = inversor antigo (older_inverter_*).
DEFAULT_ENTITIES = {
    # clima / ambiente
    "internal_temp": "sensor.temperatura_ambiente_virtual",
    "internal_humidity": "sensor.umidade_ambiente_virtual",
    "external_temp": "sensor.open_meteo_temperature",
    "external_humidity": "sensor.open_meteo_humidity",
    "weather": "weather.home",
    "internal_temp_alert": "binary_sensor.internal_area_temperature_alert",
    "external_temp_alert": "binary_sensor.external_area_temperature_alert",
    # solarman (novo)
    "solarman_power": "sensor.external_area_inverter_pv_power",
    "solarman_pv1": "sensor.external_area_inverter_pv1_power",
    "solarman_pv2": "sensor.external_area_inverter_pv2_power",
    "solarman_yield": "sensor.external_area_inverter_today_production",
    "solarman_connection": "binary_sensor.external_area_inverter_connection",
    "solarman_fault": "sensor.external_area_inverter_device_fault",
    "solarman_alarm": "sensor.external_area_inverter_device_alarm",
    # sungrow (antigo)
    "sungrow_power": "sensor.external_area_older_inverter_local_total_active_power",
    "sungrow_pv1": "sensor.older_inverter_mppt1_power",
    "sungrow_pv2": "sensor.older_inverter_mppt2_power",
    "sungrow_yield": "sensor.external_area_older_inverter_local_daily_yield",
    "sungrow_connection": "binary_sensor.external_area_older_inverter_local_connectivity",
    "sungrow_temp": "sensor.external_area_older_inverter_local_internal_temperature",
    "sungrow_modbus": "sensor.older_inverter_local_modbus_status",
    # listas
    "todo_default": "todo.shopping_list",
}


@dataclass(frozen=True)
class MqttConfig:
    broker: str
    port: int
    username: str | None
    password: str | None
    topic_in: str
    topic_out: str
    topic_error: str
    topic_alerts: str
    client_id: str


@dataclass(frozen=True)
class OllamaConfig:
    url: str
    model: str
    timeout: float
    num_ctx: int
    keep_alive: str
    temperature: float


@dataclass(frozen=True)
class HaConfig:
    url: str
    token: str
    timeout: float


@dataclass(frozen=True)
class AgentConfig:
    deadline_s: float
    max_rounds: int
    max_tool_calls: int
    rate_limit_per_min: int
    history_turns: int
    history_ttl_s: int
    workers: int
    confirm_ttl_s: int


@dataclass(frozen=True)
class Config:
    timezone: str
    mqtt: MqttConfig
    ollama: OllamaConfig
    ha: HaConfig
    agent: AgentConfig
    entities: dict = field(default_factory=dict)
    devices_file: Path = ROOT_DIR / "config" / "devices.json"
    alerts_file: Path = ROOT_DIR / "data" / "alerts.json"
    timers_file: Path = ROOT_DIR / "data" / "device_timers.json"
    alert_poll_s: int = 30
    alert_cooldown_min: int = 30
    max_alerts_per_phone: int = 10
    image_max_kb: int = 700
    dashboard_theme: str = "light"
    calendar_theme: str = "dark"
    log_level: str = "INFO"

    def entity(self, key: str) -> str:
        return self.entities[key]


def load_config(env: Mapping[str, str] | None = None) -> Config:
    env = os.environ if env is None else env

    entities = dict(DEFAULT_ENTITIES)
    for key in DEFAULT_ENTITIES:
        override = str(env.get(f"HA_ENTITY_{key.upper()}", "")).strip()
        if override:
            entities[key] = override

    return Config(
        timezone=_str(env, "BOT_TIMEZONE", "America/Fortaleza"),
        mqtt=MqttConfig(
            broker=_str(env, "MQTT_BROKER", "mosquitto"),
            port=_int(env, "MQTT_PORT", 1883),
            username=_str(env, "MQTT_USERNAME", "") or None,
            password=_str(env, "MQTT_PASSWORD", "") or None,
            topic_in=_str(env, "MQTT_TOPIC_IN", "bot/entrada"),
            topic_out=_str(env, "MQTT_TOPIC_OUT", "bot/saida"),
            topic_error=_str(env, "MQTT_TOPIC_ERROR", "bot/erro"),
            topic_alerts=_str(env, "MQTT_TOPIC_ALERTS", "casa/alertas/usuario"),
            client_id=_str(env, "MQTT_CLIENT_ID", "llm_agent"),
        ),
        ollama=OllamaConfig(
            url=_str(env, "OLLAMA_URL", "http://host.docker.internal:11434/api/chat"),
            model=_str(env, "OLLAMA_MODEL", "qwen2.5:3b"),
            timeout=_float(env, "OLLAMA_TIMEOUT", 20.0),
            num_ctx=_int(env, "OLLAMA_NUM_CTX", 2048),
            keep_alive=_str(env, "OLLAMA_KEEP_ALIVE", "5m"),
            temperature=_float(env, "OLLAMA_TEMPERATURE", 0.2),
        ),
        ha=HaConfig(
            url=_str(env, "HA_URL", "http://host.docker.internal:8123").rstrip("/"),
            token=_str(env, "HA_TOKEN", ""),
            timeout=_float(env, "HA_TIMEOUT", 8.0),
        ),
        agent=AgentConfig(
            # Orçamento total por pedido. O LLM_TIMEOUT_MS do whatsapp_bridge deve ser MAIOR que isto.
            deadline_s=_float(env, "AGENT_DEADLINE", 50.0),
            max_rounds=_int(env, "AGENT_MAX_ROUNDS", 4),
            max_tool_calls=_int(env, "AGENT_MAX_TOOL_CALLS", 6),
            rate_limit_per_min=_int(env, "RATE_LIMIT_PER_MIN", 6),
            history_turns=_int(env, "HISTORY_TURNS", 2),
            history_ttl_s=_int(env, "HISTORY_TTL_S", 600),
            workers=max(1, _int(env, "AGENT_WORKERS", 1)),
            confirm_ttl_s=_int(env, "CONFIRM_TTL_S", 120),
        ),
        entities=entities,
        devices_file=_path(env, "DEVICES_FILE", ROOT_DIR / "config" / "devices.json"),
        alerts_file=_path(env, "ALERTS_FILE", ROOT_DIR / "data" / "alerts.json"),
        timers_file=_path(env, "TIMERS_FILE", ROOT_DIR / "data" / "device_timers.json"),
        alert_poll_s=max(5, _int(env, "ALERT_POLL_S", 30)),
        alert_cooldown_min=_int(env, "ALERT_COOLDOWN_MIN", 30),
        max_alerts_per_phone=_int(env, "MAX_ALERTS_PER_PHONE", 10),
        image_max_kb=_int(env, "IMAGE_MAX_KB", 700),
        dashboard_theme=_str(env, "DASHBOARD_THEME", "light"),
        calendar_theme=_str(env, "CALENDAR_THEME", "dark"),
        log_level=_str(env, "LOG_LEVEL", "INFO").upper(),
    )
