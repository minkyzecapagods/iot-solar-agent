"""Ponto de entrada: python -m app"""
from __future__ import annotations

import logging
import signal

from dotenv import load_dotenv

from .agent import Agent
from .alerts import AlertEvaluator, AlertStore
from .config import load_config
from .devices import DeviceRegistry
from .ha_client import HaClient
from .mqtt_io import MqttIO
from .ollama_client import OllamaClient
from .util import Clock, setup_logging


def main() -> None:
    load_dotenv()
    cfg = load_config()
    setup_logging(cfg.log_level)
    log = logging.getLogger("main")

    clock = Clock(cfg.timezone)
    ha = HaClient(cfg.ha)
    if not ha.configured:
        log.warning("HA_URL/HA_TOKEN ausentes: as ferramentas que dependem do Home Assistant vão falhar.")

    # MqttIO é o "publisher" compartilhado; o agente é ligado depois (referência tardia)
    holder: dict = {}
    io = MqttIO(cfg.mqtt, on_inbound=lambda inbound: holder["agent"].handle(inbound), workers=cfg.agent.workers)

    devices = DeviceRegistry(cfg.devices_file, cfg.timers_file, ha, io, clock)
    alerts = AlertStore(cfg.alerts_file, cfg.max_alerts_per_phone)
    holder["agent"] = Agent(cfg, ha, OllamaClient(cfg.ollama), devices, alerts, io, clock)

    evaluator = AlertEvaluator(alerts, ha, io, cfg.mqtt.topic_alerts, cfg.alert_poll_s, cfg.alert_cooldown_min)
    evaluator.start()
    try:
        devices.restore_timers()
    except Exception as exc:  # noqa: BLE001 — HA fora no boot não impede o agente de subir
        log.warning("não consegui restaurar timers de dispositivos: %s", exc)

    def shutdown(signum, frame):  # noqa: ARG001
        log.info("encerrando (sinal %s)...", signum)
        evaluator.stop()
        devices.shutdown()
        io.stop()

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)

    log.info(
        "llm_agent pronto | modelo=%s | num_ctx=%s | dispositivos=%d | alertas=%d | deadline=%gs",
        cfg.ollama.model, cfg.ollama.num_ctx, len(devices.devices), len(alerts.list()), cfg.agent.deadline_s,
    )
    io.run_forever()


if __name__ == "__main__":
    main()
