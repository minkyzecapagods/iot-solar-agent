"""Entrada/saída MQTT (paho). Cada mensagem de bot/entrada roda numa thread de trabalho."""
from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor

import paho.mqtt.client as mqtt

from .contract import parse_inbound
from .util import redact

log = logging.getLogger("mqtt")


class MqttIO:
    def __init__(self, cfg, on_inbound, workers: int = 1):
        self.cfg = cfg
        self.on_inbound = on_inbound
        self.pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="agent")
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=cfg.client_id)
        if cfg.username:
            self.client.username_pw_set(cfg.username, cfg.password)
        self.client.reconnect_delay_set(min_delay=1, max_delay=30)
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        self.client.on_message = self._on_message

    # --- publicação (usada por agente, alertas e dispositivos) ---------------
    def publish(self, topic: str, payload: str, qos: int = 1, retain: bool = False) -> None:
        info = self.client.publish(topic, payload, qos=qos, retain=retain)
        log.info("publicado em %s (%d bytes, rc=%s)", topic, len(payload), info.rc)

    # --- callbacks -----------------------------------------------------------
    def _on_connect(self, client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            log.error("conexão MQTT recusada: %s", reason_code)
            return
        log.info("conectado ao broker %s:%s", self.cfg.broker, self.cfg.port)
        client.subscribe(self.cfg.topic_in, qos=1)
        log.info("assinado em %s", self.cfg.topic_in)

    def _on_disconnect(self, client, userdata, flags, reason_code, properties):
        log.warning("desconectado do broker (%s); reconectando...", reason_code)

    def _on_message(self, client, userdata, message):
        inbound = parse_inbound(message.payload)
        if inbound is None:
            log.info("mensagem vazia/inválida ignorada em %s: %s", message.topic, redact(message.payload[:80]))
            return
        self.pool.submit(self._safe, inbound)

    def _safe(self, inbound) -> None:
        try:
            self.on_inbound(inbound)
        except Exception:  # noqa: BLE001
            log.exception("[%s] erro não tratado", inbound.request_id)

    # --- ciclo de vida -------------------------------------------------------
    def run_forever(self) -> None:
        self.client.connect_async(self.cfg.broker, self.cfg.port, keepalive=30)
        self.client.loop_forever(retry_first_connection=True)

    def stop(self) -> None:
        self.client.disconnect()
        self.pool.shutdown(wait=False, cancel_futures=True)
