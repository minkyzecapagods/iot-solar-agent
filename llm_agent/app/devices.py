"""Allowlist de dispositivos controláveis e acionamento com tempo máximo.

O agente NUNCA publica em tópicos arbitrários: os únicos tópicos MQTT permitidos são os
declarados em config/devices.json, e as únicas ações são as listadas para cada dispositivo.
"""
from __future__ import annotations

import json
import logging
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from .util import normalize

log = logging.getLogger("devices")

ACTION_SYNONYMS = {
    "ligar": "ligar", "liga": "ligar", "acender": "ligar", "acende": "ligar", "ativar": "ligar", "on": "ligar",
    "desligar": "desligar", "desliga": "desligar", "apagar": "desligar", "apaga": "desligar",
    "desativar": "desligar", "off": "desligar",
}


@dataclass(frozen=True)
class Device:
    name: str
    aliases: tuple
    kind: str  # "ha_service" | "mqtt"
    entity_id: str | None = None
    mqtt_topic: str | None = None
    payload_on: str = "ON"
    payload_off: str = "OFF"
    retain: bool = False
    actions: tuple = ("ligar", "desligar")
    max_on_seconds: int | None = None
    requires_confirmation: bool = False
    state_entity: str | None = None  # entidade do HA que mostra o estado (para mqtt)

    def names(self) -> list[str]:
        return [normalize(self.name), *[normalize(a) for a in self.aliases]]


def canonical_action(action: str) -> str | None:
    return ACTION_SYNONYMS.get(normalize(action))


class DeviceRegistry:
    def __init__(self, devices_file: Path, timers_file: Path, ha, publisher, clock):
        self.ha = ha
        self.publisher = publisher
        self.clock = clock
        self.timers_file = Path(timers_file)
        self.devices: list[Device] = self._load(Path(devices_file))
        self._timers: dict[str, threading.Timer] = {}
        self._deadlines: dict[str, float] = {}
        self._lock = threading.RLock()

    # --- configuração --------------------------------------------------------
    @staticmethod
    def _load(path: Path) -> list[Device]:
        if not path.exists():
            log.warning("devices.json não encontrado em %s: nenhum dispositivo controlável.", path)
            return []
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            log.error("devices.json inválido (%s): nenhum dispositivo controlável.", exc)
            return []

        devices = []
        for item in data.get("devices", []):
            try:
                kind = item["kind"]
                if kind not in ("ha_service", "mqtt"):
                    raise ValueError(f"kind inválido: {kind}")
                mqtt = item.get("mqtt") or {}
                if kind == "ha_service" and not item.get("entity_id"):
                    raise ValueError("ha_service exige entity_id")
                if kind == "mqtt" and not mqtt.get("topic"):
                    raise ValueError("mqtt exige mqtt.topic")
                actions = tuple(a for a in (canonical_action(x) for x in item.get("actions", ["ligar", "desligar"])) if a)
                devices.append(
                    Device(
                        name=item["name"],
                        aliases=tuple(item.get("aliases", [])),
                        kind=kind,
                        entity_id=item.get("entity_id"),
                        mqtt_topic=mqtt.get("topic"),
                        payload_on=str(mqtt.get("on", "ON")),
                        payload_off=str(mqtt.get("off", "OFF")),
                        retain=bool(mqtt.get("retain", False)),
                        actions=actions or ("ligar", "desligar"),
                        max_on_seconds=int(item["max_on_seconds"]) if item.get("max_on_seconds") else None,
                        requires_confirmation=bool(item.get("requires_confirmation", False)),
                        state_entity=item.get("state_entity"),
                    )
                )
            except (KeyError, ValueError, TypeError) as exc:
                log.error("dispositivo ignorado em devices.json (%s): %s", exc, item)
        return devices

    def allowed_topics(self) -> set[str]:
        return {d.mqtt_topic for d in self.devices if d.mqtt_topic}

    def find(self, name: str) -> Device | None:
        key = normalize(name)
        if not key:
            return None
        for device in self.devices:
            if key in device.names():
                return device
        for device in self.devices:  # "ventilador da sala" contém "ventilador"
            if any(n and (n in key or key in n) for n in device.names()):
                return device
        return None

    def describe(self) -> list[dict]:
        out = []
        for device in self.devices:
            out.append(
                {
                    "nome": device.name,
                    "acoes": list(device.actions),
                    "tempo_max_s": device.max_on_seconds,
                    "confirmacao": device.requires_confirmation,
                }
            )
        return out

    # --- acionamento ---------------------------------------------------------
    def effective_duration(self, device: Device, requested_s: int | None) -> int | None:
        limits = [v for v in (requested_s, device.max_on_seconds) if v]
        return min(limits) if limits else None

    def actuate(self, device: Device, action: str, duration_s: int | None = None) -> dict:
        action = canonical_action(action) or ""
        if action not in device.actions:
            return {"ok": False, "erro": f"ação '{action}' não permitida para {device.name}", "acoes_permitidas": list(device.actions)}

        self._send(device, action)

        info = {"ok": True, "dispositivo": device.name, "acao": action}
        with self._lock:
            if action == "ligar":
                limit = self.effective_duration(device, duration_s)
                if limit:
                    self._schedule_off(device, limit)
                    info["desliga_em_s"] = limit
                    if duration_s and device.max_on_seconds and duration_s > device.max_on_seconds:
                        info["aviso"] = f"limitado ao tempo máximo de {device.max_on_seconds // 60} min"
            else:
                self._cancel_timer(device.name)
        return info

    def _send(self, device: Device, action: str) -> None:
        if device.kind == "ha_service":
            domain = device.entity_id.split(".")[0]
            if domain in ("light", "switch", "fan", "input_boolean", "climate", "humidifier"):
                service = "turn_on" if action == "ligar" else "turn_off"
                self.ha.call_service(domain, service, {"entity_id": device.entity_id})
                return
            raise ValueError(f"domínio '{domain}' não suportado para acionamento")
        topic = device.mqtt_topic
        if topic not in self.allowed_topics():  # defesa extra: só tópicos da allowlist
            raise PermissionError("tópico MQTT fora da allowlist")
        payload = device.payload_on if action == "ligar" else device.payload_off
        self.publisher.publish(topic, payload, qos=1, retain=device.retain)

    # --- timers de desligamento (persistidos: o limite de tempo vale após reinício) ------
    def _schedule_off(self, device: Device, seconds: int) -> None:
        self._cancel_timer(device.name)
        self._deadlines[device.name] = time.time() + seconds
        timer = threading.Timer(seconds, self._auto_off, args=(device.name,))
        timer.daemon = True
        self._timers[device.name] = timer
        timer.start()
        self._save_timers()

    def _cancel_timer(self, name: str) -> None:
        timer = self._timers.pop(name, None)
        if timer:
            timer.cancel()
        if self._deadlines.pop(name, None) is not None:
            self._save_timers()

    def _auto_off(self, name: str) -> None:
        device = next((d for d in self.devices if d.name == name), None)
        with self._lock:
            self._timers.pop(name, None)
            self._deadlines.pop(name, None)
            self._save_timers()
        if not device:
            return
        try:
            self._send(device, "desligar")
            log.info("auto-desligamento de %s (tempo máximo atingido)", name)
        except Exception as exc:  # noqa: BLE001
            log.error("falha no auto-desligamento de %s: %s — tentando de novo em 30s", name, exc)
            with self._lock:
                self._deadlines[name] = time.time() + 30
                timer = threading.Timer(30, self._auto_off, args=(name,))
                timer.daemon = True
                self._timers[name] = timer
                timer.start()
                self._save_timers()

    def _save_timers(self) -> None:
        try:
            self.timers_file.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.timers_file.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._deadlines), encoding="utf-8")
            tmp.replace(self.timers_file)
        except OSError as exc:
            log.error("não consegui gravar timers: %s", exc)

    def restore_timers(self) -> None:
        """Ao iniciar: desliga o que já passou do prazo e reagenda o restante."""
        if not self.timers_file.exists():
            return
        try:
            saved = json.loads(self.timers_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        for name, deadline in saved.items():
            device = next((d for d in self.devices if d.name == name), None)
            if not device:
                continue
            remaining = float(deadline) - time.time()
            with self._lock:
                if remaining <= 0:
                    self._deadlines[name] = time.time()
                    self._auto_off(name)
                else:
                    self._schedule_off(device, int(remaining) + 1)

    def shutdown(self) -> None:
        with self._lock:
            for timer in self._timers.values():
                timer.cancel()
            self._timers.clear()
