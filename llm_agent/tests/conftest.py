import json
import sys
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.alerts import AlertStore  # noqa: E402
from app.devices import DeviceRegistry  # noqa: E402
from app.ha_client import HaClient  # noqa: E402
from app.tools import ToolContext  # noqa: E402
from app.util import Clock  # noqa: E402
from tests.fakes import FakeHa, FakePublisher, make_config  # noqa: E402

DEVICES = {
    "devices": [
        {"name": "ventilador", "aliases": ["ventilador da sala"], "kind": "ha_service", "entity_id": "switch.ventilador_sala",
         "max_on_seconds": 600},
        {"name": "bomba", "aliases": ["bomba dagua"], "kind": "mqtt", "mqtt": {"topic": "casa/atuadores/bomba/set", "on": "ON", "off": "OFF"},
         "max_on_seconds": 600, "requires_confirmation": True},
        {"name": "lampada", "kind": "mqtt", "mqtt": {"topic": "casa/atuadores/lampada/set"}, "actions": ["ligar", "desligar"]},
        {"name": "ligar-so", "kind": "mqtt", "mqtt": {"topic": "casa/atuadores/so/set"}, "actions": ["ligar"]},
    ]
}


class FixedClock(Clock):
    """2026-12-06 18:45 (domingo) em Fortaleza."""

    def now(self):
        return datetime(2026, 12, 6, 18, 45, tzinfo=self.tz)


@pytest.fixture
def ha():
    server = FakeHa().start()
    yield server
    server.stop()


@pytest.fixture
def env(tmp_path, ha):
    (tmp_path / "devices.json").write_text(json.dumps(DEVICES), encoding="utf-8")
    cfg = make_config(ha.url, tmp=tmp_path)
    publisher = FakePublisher()
    clock = FixedClock(cfg.timezone)
    client = HaClient(cfg.ha)
    devices = DeviceRegistry(cfg.devices_file, cfg.timers_file, client, publisher, clock)
    alerts = AlertStore(cfg.alerts_file, cfg.max_alerts_per_phone)
    yield type("Env", (), dict(cfg=cfg, ha=client, fake_ha=ha, publisher=publisher, clock=clock, devices=devices, alerts=alerts, tmp=tmp_path))
    devices.shutdown()


@pytest.fixture
def ctx(env):
    return ToolContext(cfg=env.cfg, ha=env.ha, clock=env.clock, phone="5584999999999", request_id="t1", devices=env.devices, alerts=env.alerts)
