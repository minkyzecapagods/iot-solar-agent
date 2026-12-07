import base64
import io
import json
from datetime import date, datetime

from PIL import Image

from app.calendar_data import Event
from app.config import load_config
from app.contract import build_error, build_reply, dumps, parse_inbound
from app.ollama_client import OllamaClient, _calls_from_text
from app.util import Clock, fmt_num, normalize, redact, to_float
from app.visuals import calendario
from app.visuals.theme import Canvas, break_gaps, encode


# --- contrato -------------------------------------------------------------------
def test_parse_inbound_formatos():
    plain = parse_inbound(b"  qual a temperatura?  ")
    assert plain.text == "qual a temperatura?" and plain.request_id.startswith("req-") and plain.phone == ""

    data = parse_inbound(json.dumps({"request_id": "req-001", "text": "oi", "from": "+55 84 99999-9999", "jid": "x"}).encode())
    assert (data.request_id, data.text, data.phone) == ("req-001", "oi", "5584999999999")

    assert parse_inbound(b"") is None
    assert parse_inbound(b'{"request_id": "x"}') is None  # JSON sem texto
    assert parse_inbound(b'{"text": "   "}') is None
    assert parse_inbound("{isto não é json").text == "{isto não é json"  # texto puro que começa com {


def test_build_reply_e_erro():
    plain = build_reply("r1", "5584", "Oi")
    assert plain == {"request_id": "r1", "mode": "llm", "reply": "Oi", "phone": "5584"}
    with_image = build_reply("r1", "", "Oi", image={"data": b"\x89PNG....", "mime": "image/png"})
    assert base64.b64decode(with_image["image_base64"]) == b"\x89PNG...." and with_image["image_mime"] == "image/png"
    assert "phone" not in with_image
    assert build_error("r1", "5584", "Ollama indisponível") == {"request_id": "r1", "erro": "Ollama indisponível", "phone": "5584"}
    assert "ç" in dumps({"reply": "ação"})  # sem escapar acentos


def test_redact_remove_base64_dos_logs():
    blob = base64.b64encode(bytes(range(256)) * 20).decode()
    shown = redact(f"payload {blob} fim")
    assert blob[:50] not in shown and "KB-omitido" in shown and shown.endswith("fim")
    assert redact("texto curto normal") == "texto curto normal"


# --- util -----------------------------------------------------------------------
def test_util_texto_e_numeros():
    assert normalize("  Temperatura   EXTERNA ") == "temperatura externa" and normalize("Produção") == "producao"
    assert to_float("27,5") == 27.5 and to_float("unavailable") is None and to_float("unknown") is None
    assert to_float("nan") is None and to_float("abc") is None and to_float(None) is None
    assert fmt_num(1234.567, 2) == "1.234,57" and fmt_num(None) == "n/d"


def test_clock_descreve_agora_com_fuso():
    class Fixed(Clock):
        def now(self):
            return datetime(2026, 12, 6, 18, 45, tzinfo=self.tz)

    clock = Fixed("America/Fortaleza")
    assert clock.describe_now() == "domingo, 06/12/2026 18:45 (fuso -03:00)"
    assert clock.parse("2026-12-06T21:00:00+00:00").hour == 18
    assert clock.parse("2026-12-06").hour == 0 and clock.parse("lixo") is None
    start, end = clock.day_bounds(date(2026, 12, 6))
    assert (end - start).total_seconds() == 86400


# --- config ----------------------------------------------------------------------
def test_config_defaults_do_plano_e_overrides():
    cfg = load_config({})
    assert cfg.ollama.model == "qwen2.5:3b" and cfg.ollama.num_ctx == 2048 and cfg.ollama.timeout == 20.0
    assert cfg.ha.timeout == 8.0 and cfg.mqtt.topic_in == "bot/entrada" and cfg.mqtt.topic_out == "bot/saida"
    assert cfg.entity("solarman_pv1") == "sensor.external_area_inverter_pv1_power"
    assert cfg.entity("sungrow_pv1") == "sensor.older_inverter_mppt1_power"
    assert cfg.agent.deadline_s == 50.0 and cfg.dashboard_theme == "light" and cfg.calendar_theme == "dark"

    custom = load_config({"HA_URL": "http://ha:8123/", "OLLAMA_TIMEOUT": "7,5", "HA_ENTITY_INTERNAL_TEMP": "sensor.x", "AGENT_WORKERS": "0", "OLLAMA_NUM_CTX": "abc"})
    assert custom.ha.url == "http://ha:8123" and custom.ollama.timeout == 7.5
    assert custom.entity("internal_temp") == "sensor.x" and custom.agent.workers == 1 and custom.ollama.num_ctx == 2048


# --- ollama: parsing de chamadas em texto ------------------------------------------
def test_chamadas_em_texto_do_modelo():
    assert _calls_from_text('<tool_call>{"name":"ler_sensor","arguments":{"nome":"x"}}</tool_call>')[0].arguments == {"nome": "x"}
    assert _calls_from_text('{"name": "ler_sensor", "parameters": {"nome": "y"}}')[0].arguments == {"nome": "y"}
    assert _calls_from_text("Está 27 graus.") == [] and _calls_from_text("{não é json}") == []
    assert _calls_from_text('{"foo": 1}') == []


# --- visuais ---------------------------------------------------------------------
def test_encode_respeita_limite_de_tamanho_com_fallback_jpeg():
    def noisy():
        import numpy as np

        canvas = Canvas(1200, 900, "light")
        rng = np.random.default_rng(1)
        canvas.ax.imshow(rng.random((900, 1200, 3)), extent=(0, 1200, 900, 0), aspect="auto", zorder=0)
        return canvas

    data, mime = encode(noisy(), max_kb=700)
    assert len(data) <= 700 * 1024 and mime == "image/jpeg"
    Image.open(io.BytesIO(data)).verify()

    simple = Canvas(400, 200, "dark")
    simple.text(20, 20, "oi")
    data, mime = encode(simple, max_kb=700)
    assert mime == "image/png" and data[:4] == b"\x89PNG"


def test_break_gaps_insere_nan_nas_lacunas():
    from datetime import timedelta

    t0 = datetime(2026, 12, 6, 8)
    xs, ys = break_gaps([(t0, 1), (t0 + timedelta(minutes=15), 2), (t0 + timedelta(hours=5), 3)], 45 * 60)
    assert len(xs) == 4 and ys[2] != ys[2]  # NaN separa os trechos


def test_calendario_com_muitos_eventos_sem_quebrar():
    clock = Clock("America/Fortaleza")
    tz = clock.tz

    def event(day, summary, hour=None, span=1, cal="calendar.a"):
        start = datetime(2026, 12, day, hour or 0, tzinfo=tz)
        if hour is None:  # dia inteiro
            from datetime import timedelta

            return Event(cal, "Cal A", summary, True, start, start + timedelta(days=span))
        from datetime import timedelta

        return Event(cal, "Cal A", summary, False, start, start + timedelta(hours=1))

    events = [event(10, f"Faixa {i}", span=3) for i in range(6)]  # 6 faixas simultâneas (limite 3)
    events += [event(10, f"Evento {i}", hour=8 + i) for i in range(9)]  # estoura as linhas do dia
    events.append(event(31, "Fim do mês", span=5))  # atravessa para o mês seguinte
    canvas = calendario.render(events, 2026, 12, date(2026, 12, 10), "dark", tz)
    data, mime = encode(canvas)
    assert mime == "image/png" and len(data) > 5000

    empty = encode(calendario.render([], 2026, 2, date(2026, 12, 6), "dark", tz))
    assert empty[1] == "image/png"  # fevereiro de 2026 (4 semanas) sem eventos


def test_ollama_client_normaliza_resposta(monkeypatch):
    import requests

    class FakeResponse:
        status_code = 200

        @staticmethod
        def json():
            return {"message": {"content": "", "tool_calls": [{"function": {"name": "ler_sensor", "arguments": {"nome": "a"}}}, {"foo": 1}]}}

    client = OllamaClient(load_config({}).ollama)
    monkeypatch.setattr(client.session, "post", lambda *a, **k: FakeResponse())
    reply = client.chat([{"role": "user", "content": "x"}], [{"type": "function"}])
    assert [(c.name, c.arguments) for c in reply.tool_calls] == [("ler_sensor", {"nome": "a"})]

    monkeypatch.setattr(client.session, "post", lambda *a, **k: (_ for _ in ()).throw(requests.ConnectionError()))
    try:
        client.chat([], None)
    except Exception as exc:  # noqa: BLE001
        assert "indisponível" in str(exc)
    else:
        raise AssertionError("deveria ter falhado")
