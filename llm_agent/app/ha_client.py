"""Cliente da REST API do Home Assistant (Long-Lived Access Token)."""
from __future__ import annotations

import logging
from datetime import datetime
from urllib.parse import quote

import requests

from .config import HaConfig

log = logging.getLogger("ha")


class HaError(Exception):
    def __init__(self, message: str, code: str = "error", status: int | None = None):
        super().__init__(message)
        self.code = code
        self.status = status


class HaClient:
    def __init__(self, cfg: HaConfig):
        self.cfg = cfg
        self.session = requests.Session()
        self.session.headers.update({"Authorization": f"Bearer {cfg.token}", "Content-Type": "application/json"})

    @property
    def configured(self) -> bool:
        return bool(self.cfg.url and self.cfg.token)

    def _request(self, method: str, path: str, *, params=None, body=None):
        if not self.configured:
            raise HaError("Home Assistant não configurado (HA_URL/HA_TOKEN)", "not_configured")
        try:
            response = self.session.request(
                method, f"{self.cfg.url}{path}", params=params, json=body, timeout=self.cfg.timeout
            )
        except requests.Timeout as exc:
            raise HaError(f"Home Assistant não respondeu em {self.cfg.timeout:g}s", "timeout") from exc
        except requests.RequestException as exc:
            raise HaError(f"não consegui conectar ao Home Assistant ({type(exc).__name__})", "network") from exc

        if response.status_code in (401, 403):
            raise HaError("token do Home Assistant inválido ou sem permissão", "auth", response.status_code)
        if response.status_code == 404:
            raise HaError(f"recurso não encontrado no Home Assistant ({path})", "not_found", 404)
        if response.status_code >= 400:
            raise HaError(f"Home Assistant respondeu HTTP {response.status_code}", "http", response.status_code)
        if "application/json" in response.headers.get("content-type", ""):
            try:
                return response.json()
            except ValueError as exc:
                raise HaError("resposta JSON inválida do Home Assistant", "parse") from exc
        return response.text

    # --- estados -------------------------------------------------------------
    def ping(self) -> bool:
        self._request("GET", "/api/")
        return True

    def get_states(self) -> list[dict]:
        data = self._request("GET", "/api/states")
        return data if isinstance(data, list) else []

    def get_state(self, entity_id: str) -> dict | None:
        try:
            return self._request("GET", f"/api/states/{quote(entity_id, safe='._')}")
        except HaError as exc:
            if exc.code == "not_found":
                return None
            raise

    # --- histórico -----------------------------------------------------------
    def get_history(self, entity_ids: list[str], start: datetime, end: datetime) -> dict[str, list[dict]]:
        """{entity_id: [{state, t(datetime)}]} — só estados, sem atributos."""
        path = f"/api/history/period/{quote(start.isoformat(timespec='seconds'), safe='')}"
        data = self._request(
            "GET",
            path,
            params={
                "filter_entity_id": ",".join(entity_ids),
                "end_time": end.isoformat(timespec="seconds"),
                "minimal_response": "1",
                "no_attributes": "1",
                "significant_changes_only": "0",
            },
        )
        result: dict[str, list[dict]] = {entity: [] for entity in entity_ids}
        for series in data if isinstance(data, list) else []:
            if not series:
                continue
            entity = series[0].get("entity_id") or (entity_ids[0] if len(entity_ids) == 1 else None)
            if entity not in result:
                continue
            for row in series:
                stamp = row.get("last_changed") or row.get("last_updated")
                try:
                    when = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
                except ValueError:
                    continue
                result[entity].append({"state": row.get("state"), "t": when})
        return result

    # --- serviços ------------------------------------------------------------
    def call_service(self, domain: str, service: str, data: dict, *, return_response: bool = False):
        suffix = "?return_response" if return_response else ""
        out = self._request("POST", f"/api/services/{domain}/{service}{suffix}", body=data)
        if return_response:
            return (out or {}).get("service_response", {}) if isinstance(out, dict) else {}
        return out

    # --- calendários ---------------------------------------------------------
    def list_calendars(self) -> list[dict]:
        data = self._request("GET", "/api/calendars")
        return data if isinstance(data, list) else []

    def calendar_events(self, entity_id: str, start: datetime, end: datetime) -> list[dict]:
        data = self._request(
            "GET",
            f"/api/calendars/{quote(entity_id, safe='._')}",
            params={"start": start.isoformat(timespec="seconds"), "end": end.isoformat(timespec="seconds")},
        )
        return data if isinstance(data, list) else []

    # --- clima ---------------------------------------------------------------
    def weather_forecast(self, entity_id: str, kind: str) -> list[dict]:
        response = self.call_service(
            "weather", "get_forecasts", {"entity_id": entity_id, "type": kind}, return_response=True
        )
        return (response.get(entity_id) or {}).get("forecast", []) or []
