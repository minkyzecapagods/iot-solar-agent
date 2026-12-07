"""Home Assistant, Ollama e publisher falsos para testes (sem rede externa)."""
from __future__ import annotations

import json
import math
import threading
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse
from zoneinfo import ZoneInfo

from app.config import load_config

TZ = ZoneInfo("America/Fortaleza")
TOKEN = "token-de-teste"


def S(entity_id, state, **attrs):
    return {"entity_id": entity_id, "state": str(state), "attributes": attrs,
            "last_updated": "2026-12-06T12:00:00+00:00", "last_changed": "2026-12-06T12:00:00+00:00"}


def default_states():
    return [
        S("sensor.temperatura_ambiente_virtual", "27.9", unit_of_measurement="°C", friendly_name="Temperatura Ambiente Virtual"),
        S("sensor.umidade_ambiente_virtual", "64", unit_of_measurement="%", friendly_name="Umidade Ambiente Virtual"),
        S("sensor.open_meteo_temperature", "30.4", unit_of_measurement="°C", friendly_name="Open-Meteo Temperature"),
        S("sensor.open_meteo_humidity", "71", unit_of_measurement="%", friendly_name="Open-Meteo Humidity"),
        S("weather.home", "sunny", temperature=30.4, humidity=71, temperature_unit="°C", friendly_name="Home"),
        S("binary_sensor.internal_area_temperature_alert", "off"),
        S("binary_sensor.external_area_temperature_alert", "on"),
        S("sensor.external_area_inverter_pv_power", "3200", unit_of_measurement="W"),
        S("sensor.external_area_inverter_pv1_power", "1700", unit_of_measurement="W"),
        S("sensor.external_area_inverter_pv2_power", "1500", unit_of_measurement="W"),
        S("sensor.external_area_inverter_today_production", "21.4", unit_of_measurement="kWh"),
        S("binary_sensor.external_area_inverter_connection", "on"),
        S("sensor.external_area_inverter_device_fault", "No fault"),
        S("sensor.external_area_inverter_device_alarm", "No alarm"),
        S("sensor.external_area_older_inverter_local_total_active_power", "unavailable", unit_of_measurement="W"),
        S("sensor.older_inverter_mppt1_power", "unavailable", unit_of_measurement="W"),
        S("sensor.older_inverter_mppt2_power", "unavailable", unit_of_measurement="W"),
        S("sensor.external_area_older_inverter_local_daily_yield", "18.75", unit_of_measurement="kWh"),
        S("binary_sensor.external_area_older_inverter_local_connectivity", "off"),
        S("sensor.external_area_older_inverter_local_internal_temperature", "unavailable"),
        S("sensor.older_inverter_local_modbus_status", "unknown"),
        S("switch.ventilador_sala", "off", friendly_name="Ventilador da sala"),
        S("light.quarto", "unavailable", friendly_name="Luz do quarto"),
        S("todo.shopping_list", "2", friendly_name="Shopping List"),
        S("todo.tarefas", "1", friendly_name="Tarefas"),
    ]


def _series_value(entity_id: str, when: datetime) -> str:
    local = when.astimezone(TZ)
    hour = local.hour + local.minute / 60
    if "pv1" in entity_id or "mppt1" in entity_id or "pv2" in entity_id or "mppt2" in entity_id:
        if "mppt" in entity_id and local.date() == datetime(2026, 12, 6).date():
            return "unavailable"
        peak = 3000 if "1" in entity_id[-12:] else 2600
        value = max(0.0, math.sin((hour - 6) / 11 * math.pi)) * peak if 6 <= hour <= 17 else 0.0
        return f"{value:.0f}"
    if "yield" in entity_id or "today_production" in entity_id:
        base = 30 if "today" in entity_id else 26
        day_scale = 0.6 + 0.1 * (local.toordinal() % 4)
        return f"{max(0.0, min(1.0, (hour - 6) / 11)) * base * day_scale:.2f}"
    if entity_id.endswith("temperatura_ambiente_virtual"):
        return f"{27 + 2.5 * math.sin((hour - 9) / 24 * 2 * math.pi):.2f}"
    if entity_id.endswith("open_meteo_temperature"):
        return f"{28 + 4 * math.sin((hour - 9) / 24 * 2 * math.pi):.2f}"
    if "humidity" in entity_id or "umidade" in entity_id:
        return f"{70 - 8 * math.sin((hour - 9) / 24 * 2 * math.pi):.0f}"
    if entity_id.startswith("weather."):
        return "clear-night" if (hour < 6 or hour >= 18) else ("sunny" if hour >= 11 else "partlycloudy")
    return "No fault"  # entidade de texto


class FakeHa:
    def __init__(self, states=None, calendars=None, fail_calendars=(), todo_items=None, forecast=True):
        self.states = {s["entity_id"]: s for s in (states or default_states())}
        self.calendars = calendars if calendars is not None else default_calendars()
        self.fail_calendars = set(fail_calendars)
        self.todo_items = todo_items or {
            "todo.shopping_list": [
                {"summary": "Leite", "uid": "u1", "status": "needs_action"},
                {"summary": "Pão integral", "uid": "u2", "status": "needs_action"},
            ],
            "todo.tarefas": [{"summary": "Pagar conta", "uid": "u3", "status": "needs_action", "due": "2026-12-10"}],
        }
        self.forecast = forecast
        self.calls: list[tuple[str, str, object]] = []
        self.todo_rejects_extras = {"todo.shopping_list"}
        self._server = None

    def start(self):
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):  # silencioso
                pass

            def _send(self, code, payload=None):
                body = json.dumps(payload).encode() if payload is not None else b""
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _route(self, method):
                if self.headers.get("Authorization") != f"Bearer {TOKEN}":
                    return self._send(401)
                parsed = urlparse(self.path)
                path, query = parsed.path, parse_qs(parsed.query)
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length)) if length else {}
                outer.calls.append((method, path, body or query))

                if path == "/api/":
                    return self._send(200, {"message": "API running."})
                if path == "/api/states" and method == "GET":
                    return self._send(200, list(outer.states.values()))
                if path.startswith("/api/states/"):
                    state = outer.states.get(unquote(path[len("/api/states/"):]))
                    return self._send(200, state) if state else self._send(404)
                if path.startswith("/api/history/period/"):
                    return self._history(unquote(path[len("/api/history/period/"):]), query)
                if path == "/api/calendars":
                    return self._send(200, [{"entity_id": k, "name": v["name"]} for k, v in outer.calendars.items()])
                if path.startswith("/api/calendars/"):
                    entity = unquote(path[len("/api/calendars/"):])
                    if entity in outer.fail_calendars or entity not in outer.calendars:
                        return self._send(500)
                    lo = datetime.fromisoformat(query["start"][0])
                    hi = datetime.fromisoformat(query["end"][0])

                    def point(p):
                        text = p.get("dateTime") or p["date"]
                        value = datetime.fromisoformat(text)
                        return value if value.tzinfo else value.replace(tzinfo=TZ)

                    inside = [e for e in outer.calendars[entity]["events"] if point(e["start"]) < hi and point(e["end"]) > lo]
                    return self._send(200, inside)
                if path.startswith("/api/services/"):
                    return self._service(path[len("/api/services/"):], body, "return_response" in query)
                return self._send(404)

            def _history(self, start_text, query):
                start = datetime.fromisoformat(start_text.replace("Z", "+00:00"))
                end = datetime.fromisoformat(query["end_time"][0])
                out = []
                for entity in query["filter_entity_id"][0].split(","):
                    rows, previous, cursor = [], None, start
                    while cursor <= end:
                        value = _series_value(entity, cursor)
                        if value != previous:
                            rows.append({"entity_id": entity, "state": value, "last_changed": cursor.astimezone(timezone.utc).isoformat()})
                            previous = value
                        cursor += timedelta(minutes=10)
                    out.append(rows)
                self._send(200, out)

            def _service(self, name, body, wants_response):
                domain, service = name.split("/")
                if domain == "weather" and service == "get_forecasts":
                    if not outer.forecast:
                        return self._send(400)
                    today = datetime(2026, 12, 6)
                    if body.get("type") == "daily":
                        items = [
                            {"datetime": (today + timedelta(days=i)).strftime("%Y-%m-%dT00:00:00-03:00"),
                             "condition": ["sunny", "rainy", "partlycloudy", "cloudy", "sunny"][i],
                             "temperature": 30 + i * 0.4, "templow": 25 - i * 0.2,
                             "precipitation_probability": [5, 70, 30, 20, 0][i]}
                            for i in range(5)
                        ]
                    else:
                        items = [{"datetime": f"2026-12-06T{18 + i}:00:00-03:00", "condition": "clear-night", "temperature": 27.5 - i * 0.2} for i in range(5)]
                    return self._send(200, {"changed_states": [], "service_response": {body["entity_id"]: {"forecast": items}}})
                if domain == "todo" and service == "get_items":
                    entity = body["entity_id"]
                    wanted = body.get("status") or ["needs_action"]
                    items = [i for i in outer.todo_items.get(entity, []) if i["status"] in wanted]
                    return self._send(200, {"changed_states": [], "service_response": {entity: {"items": items}}})
                if domain == "todo" and service == "add_item":
                    entity = body["entity_id"]
                    if entity in outer.todo_rejects_extras and (body.get("due_date") or body.get("due_datetime") or body.get("description")):
                        return self._send(400)
                    outer.todo_items.setdefault(entity, []).append({"summary": body["item"], "uid": "new", "status": "needs_action"})
                    return self._send(200, [])
                if domain == "todo" and service == "update_item":
                    for item in outer.todo_items.get(body["entity_id"], []):
                        if body["item"] in (item["uid"], item["summary"]):
                            item["status"] = body.get("status", item["status"])
                    return self._send(200, [])
                if service in ("turn_on", "turn_off"):
                    entity = body["entity_id"]
                    if entity in outer.states:
                        outer.states[entity]["state"] = "on" if service == "turn_on" else "off"
                    return self._send(200, [])
                return self._send(404)

            def do_GET(self):
                self._route("GET")

            def do_POST(self):
                self._route("POST")

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        return self

    @property
    def url(self):
        return f"http://127.0.0.1:{self._server.server_address[1]}"

    def stop(self):
        self._server.shutdown()
        self._server.server_close()

    def paths(self):
        return [f"{m} {p}" for m, p, _ in self.calls]


def default_calendars():
    def ev(summary, start, end):
        key = "date" if "T" not in start else "dateTime"
        return {"summary": summary, "start": {key: start}, "end": {key: end}}

    return {
        "calendar.pessoal": {"name": "Pessoal", "events": [
            ev("Reunião de orientação", "2026-12-06T14:00:00-03:00", "2026-12-06T15:30:00-03:00"),
            ev("Dentista", "2026-12-06T09:00:00-03:00", "2026-12-06T10:00:00-03:00"),
            ev("Entrega do projeto", "2026-12-09T08:00:00-03:00", "2026-12-09T09:00:00-03:00"),
            ev("Aniversário da Ana", "2026-12-12", "2026-12-13"),
            ev("Viagem a Natal", "2026-12-18", "2026-12-22"),
            ev("Almoço família", "2026-12-25T12:00:00-03:00", "2026-12-25T14:00:00-03:00"),
            ev("Prova 1", "2026-12-15T10:00:00-03:00", "2026-12-15T12:00:00-03:00"),
            ev("Prova 2", "2026-12-15T14:00:00-03:00", "2026-12-15T16:00:00-03:00"),
            ev("Revisão", "2026-12-15T16:30:00-03:00", "2026-12-15T17:00:00-03:00"),
            ev("Estudo", "2026-12-15T19:00:00-03:00", "2026-12-15T20:00:00-03:00"),
        ]},
        "calendar.holidays_in_brazil": {"name": "Feriados no Brasil", "events": [
            ev("Natal", "2026-12-25", "2026-12-26"),
            ev("Imaculada Conceição", "2026-12-08", "2026-12-09"),
        ]},
        "calendar.birthdays": {"name": "Aniversários", "events": [ev("Aniversário do Pedro", "2026-12-06", "2026-12-07")]},
    }


class FakeOllama:
    """Servidor /api/chat roteirizado: cada item de `script` é um dict de mensagem ou callable(request)->mensagem."""

    def __init__(self, script):
        self.script = list(script)
        self.requests: list[dict] = []
        self._server = None

    def start(self):
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                request = json.loads(self.rfile.read(length))
                outer.requests.append(request)
                if not outer.script:
                    self.send_response(500)
                    self.end_headers()
                    return
                item = outer.script.pop(0)
                if item == "SLOW":
                    import time
                    time.sleep(3)
                    item = {"role": "assistant", "content": "tarde demais"}
                message = item(request) if callable(item) else item
                body = json.dumps({"message": message, "done": True}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        return self

    @property
    def url(self):
        return f"http://127.0.0.1:{self._server.server_address[1]}/api/chat"

    def stop(self):
        self._server.shutdown()
        self._server.server_close()


def call(name, **arguments):
    return {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": name, "arguments": arguments}}]}


def say(text):
    return {"role": "assistant", "content": text}


class FakePublisher:
    def __init__(self):
        self.messages: list[dict] = []

    def publish(self, topic, payload, qos=1, retain=False):
        self.messages.append({"topic": topic, "payload": payload, "qos": qos, "retain": retain})

    def on(self, topic):
        return [m for m in self.messages if m["topic"] == topic]

    def json_on(self, topic):
        return [json.loads(m["payload"]) for m in self.on(topic)]


def make_config(ha_url="", ollama_url="http://127.0.0.1:1/api/chat", tmp=None, **env):
    values = {
        "HA_URL": ha_url, "HA_TOKEN": TOKEN, "HA_TIMEOUT": "3", "OLLAMA_URL": ollama_url, "OLLAMA_TIMEOUT": "5",
        "AGENT_DEADLINE": "20", "RATE_LIMIT_PER_MIN": "6",
    }
    if tmp is not None:
        values.update({
            "DEVICES_FILE": str(tmp / "devices.json"), "ALERTS_FILE": str(tmp / "alerts.json"),
            "TIMERS_FILE": str(tmp / "timers.json"),
        })
    values.update(env)
    return load_config(values)
