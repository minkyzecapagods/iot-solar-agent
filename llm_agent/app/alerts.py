"""Alertas de limiar criados pelo usuário (criar_alerta): persistência + avaliador contínuo."""
from __future__ import annotations

import json
import logging
import operator
import threading
import time
import uuid
from pathlib import Path

from .util import fmt_num, to_float

log = logging.getLogger("alerts")

OPS = {">": operator.gt, "<": operator.lt, ">=": operator.ge, "<=": operator.le, "==": operator.eq}
OP_WORDS = {">": "acima de", "<": "abaixo de", ">=": "a partir de", "<=": "até", "==": "igual a"}
_OP_ALIASES = {
    ">": ">", "maior": ">", "maior que": ">", "acima": ">", "acima de": ">", "passar": ">", "passar de": ">", "superior": ">",
    "<": "<", "menor": "<", "menor que": "<", "abaixo": "<", "abaixo de": "<", "cair": "<", "cair abaixo de": "<", "inferior": "<",
    ">=": ">=", "maior ou igual": ">=", "pelo menos": ">=", "=>": ">=",
    "<=": "<=", "menor ou igual": "<=", "no maximo": "<=", "=<": "<=",
    "==": "==", "=": "==", "igual": "==", "igual a": "==",
}


def parse_operator(text: str) -> str | None:
    from .util import normalize  # evita ciclo na importação

    return _OP_ALIASES.get(normalize(text).replace("°", ""))


class AlertStore:
    def __init__(self, path: Path, max_per_phone: int = 10):
        self.path = Path(path)
        self.max_per_phone = max_per_phone
        self._lock = threading.RLock()
        self._alerts: list[dict] = self._load()

    def _load(self) -> list[dict]:
        if not self.path.exists():
            return []
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return [a for a in data.get("alerts", []) if a.get("entity_id") and a.get("op") in OPS]
        except (OSError, ValueError) as exc:
            log.error("alerts.json ilegível (%s): iniciando sem alertas.", exc)
            return []

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"alerts": self._alerts}, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)

    def add(self, phone: str, label: str, entity_id: str, op: str, value: float, unit: str = "") -> dict:
        with self._lock:
            mine = [a for a in self._alerts if a["phone"] == phone]
            for existing in mine:  # idempotente: mesmo alerta não duplica
                if existing["entity_id"] == entity_id and existing["op"] == op and existing["value"] == value:
                    return {**existing, "duplicado": True}
            if len(mine) >= self.max_per_phone:
                raise ValueError(f"limite de {self.max_per_phone} alertas por pessoa atingido; remova algum antes")
            alert = {
                "id": uuid.uuid4().hex[:6],
                "phone": phone,
                "label": label,
                "entity_id": entity_id,
                "op": op,
                "value": value,
                "unit": unit,
                "active": False,
                "last_fired": 0.0,
                "created": time.time(),
            }
            self._alerts.append(alert)
            self._save()
            return alert

    def list(self, phone: str | None = None) -> list[dict]:
        with self._lock:
            return [dict(a) for a in self._alerts if phone is None or a["phone"] == phone]

    def remove(self, phone: str, ident: str) -> dict | None:
        with self._lock:
            key = ident.strip().lower()
            for alert in self._alerts:
                if alert["phone"] == phone and (alert["id"] == key or alert["entity_id"].lower() == key or alert["label"].lower() == key):
                    self._alerts.remove(alert)
                    self._save()
                    return alert
            return None

    def update_state(self, ident: str, *, active: bool, fired: bool) -> None:
        with self._lock:
            for alert in self._alerts:
                if alert["id"] == ident:
                    alert["active"] = active
                    if fired:
                        alert["last_fired"] = time.time()
                    self._save()
                    return


class AlertEvaluator(threading.Thread):
    """Consulta o HA a cada `poll_s` e dispara quando a condição passa de falsa para verdadeira."""

    def __init__(self, store: AlertStore, ha, publisher, topic: str, poll_s: int, cooldown_min: int):
        super().__init__(daemon=True, name="alert-evaluator")
        self.store = store
        self.ha = ha
        self.publisher = publisher
        self.topic = topic
        self.poll_s = poll_s
        self.cooldown_s = cooldown_min * 60
        self._halt = threading.Event()

    def stop(self) -> None:
        self._halt.set()

    def run(self) -> None:
        while not self._halt.wait(self.poll_s):
            try:
                self.evaluate_once()
            except Exception as exc:  # noqa: BLE001
                log.warning("avaliação de alertas falhou: %s", exc)

    def evaluate_once(self, now: float | None = None) -> int:
        alerts = self.store.list()
        if not alerts:
            return 0
        now = now or time.time()
        states = {s["entity_id"]: s for s in self.ha.get_states()}
        fired = 0
        for alert in alerts:
            state = states.get(alert["entity_id"])
            value = to_float(state.get("state")) if state else None
            if value is None:  # sensor indisponível: não dispara nem rearma
                continue
            condition = OPS[alert["op"]](value, alert["value"])
            if not condition:
                if alert["active"]:
                    self.store.update_state(alert["id"], active=False, fired=False)
                continue
            if alert["active"] or now - alert["last_fired"] < self.cooldown_s:
                continue
            self._notify(alert, value)
            self.store.update_state(alert["id"], active=True, fired=True)
            fired += 1
        return fired

    def _notify(self, alert: dict, value: float) -> None:
        unit = f" {alert['unit']}" if alert.get("unit") else ""
        text = (
            f"{alert['label']} está em {fmt_num(value, 1)}{unit}, "
            f"{OP_WORDS[alert['op']]} {fmt_num(alert['value'], 1)}{unit} (seu alerta)."
        )
        payload = {
            "phone": alert["phone"],
            "text": text,
            "alert_id": alert["id"],
            "sensor": alert["entity_id"],
            "valor": value,
        }
        self.publisher.publish(self.topic, json.dumps(payload, ensure_ascii=False), qos=1, retain=False)
        log.info("alerta %s disparado (%s=%s)", alert["id"], alert["entity_id"], value)
