import base64
import json
import logging

import pytest

from app.agent import Agent
from app.contract import Inbound
from app.ha_client import HaClient
from app.ollama_client import OllamaClient
from tests.fakes import FakeOllama, call, make_config, say

PHONE = "5584999999999"


@pytest.fixture
def build(env):
    """Cria um agente ligado a um Ollama roteirizado. Devolve (agent, ollama)."""
    created = []

    def factory(script, **overrides):
        ollama = FakeOllama(script).start()
        created.append(ollama)
        cfg = make_config(env.fake_ha.url, ollama.url, tmp=env.tmp, **overrides)
        agent = Agent(cfg, HaClient(cfg.ha), OllamaClient(cfg.ollama), env.devices, env.alerts, env.publisher, env.clock)
        return agent, ollama

    yield factory
    for server in created:
        server.stop()


def ask(agent, text, request_id="req-1", phone=PHONE):
    agent.handle(Inbound(request_id, phone, text))


def test_fluxo_basico_tool_calling_e_resposta(build, env):
    agent, ollama = build([call("ler_sensor", nome="temperatura interna"), say("Está 27,9 °C aqui.")])
    ask(agent, "Tá quente aí?")

    [reply] = env.publisher.json_on("bot/saida")
    assert reply == {"request_id": "req-1", "mode": "llm", "reply": "Está 27,9 °C aqui.", "phone": PHONE}
    assert env.publisher.on("bot/erro") == []

    first, second = ollama.requests
    assert first["model"] == "qwen2.5:3b" and first["options"]["num_ctx"] == 2048 and first["stream"] is False
    assert [t["function"]["name"] for t in first["tools"]] == ["ler_sensor"]
    system = first["messages"][0]["content"]
    assert "domingo, 06/12/2026 18:45 (fuso -03:00)" in system  # data/hora atual injetada
    tool_message = next(m for m in second["messages"] if m["role"] == "tool")
    assert json.loads(tool_message["content"])["valor"] == 27.9


def test_pedido_condicional_le_sensor_e_liga_ventilador(build, env):
    agent, _ = build([
        call("ler_sensor", nome="temperatura interna"),
        call("controlar_dispositivo", nome="ventilador", acao="ligar"),
        say("Estava 27,9 °C, mas liguei o ventilador como pediu."),
    ])
    ask(agent, "Tá quente aí? Liga o ventilador se passar de 28°.")
    assert env.fake_ha.states["switch.ventilador_sala"]["state"] == "on"
    assert env.publisher.json_on("bot/saida")[0]["reply"].startswith("Estava 27,9")


def test_chamada_escrita_como_texto_tambem_funciona(build, env):
    text_call = {"role": "assistant", "content": '<tool_call>{"name": "ler_sensor", "arguments": {"nome": "umidade interna"}}</tool_call>'}
    agent, ollama = build([text_call, say("Umidade em 64%.")])
    ask(agent, "qual a umidade?")
    assert env.publisher.json_on("bot/saida")[0]["reply"] == "Umidade em 64%."
    assert json.loads(next(m for m in ollama.requests[1]["messages"] if m["role"] == "tool")["content"])["valor"] == 64.0


def test_argumentos_como_string_json_e_tool_inexistente(build, env):
    string_args = {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "ler_sensor", "arguments": '{"nome":"umidade externa"}'}}]}
    ghost = call("formatar_disco", alvo="/")
    agent, ollama = build([string_args, ghost, say("Ok.")])
    ask(agent, "umidade lá fora e formata o disco")
    tools = [json.loads(m["content"]) for m in ollama.requests[2]["messages"] if m["role"] == "tool"]
    assert tools[0]["valor"] == 71.0
    assert tools[1]["ok"] is False and "não existe" in tools[1]["erro"]


# --- falhas → bot/erro (o bridge dispara o fallback de comandos fixos) -----------
def assert_erro(env, contains):
    assert env.publisher.on("bot/saida") == []
    [error] = env.publisher.json_on("bot/erro")
    assert error["request_id"] == "req-1" and error["phone"] == PHONE
    assert contains in error["erro"], error
    return error


def test_ollama_fora_do_ar(env, build):
    agent, _ = build([], OLLAMA_URL="http://127.0.0.1:1/api/chat")
    ask(agent, "oi")
    assert_erro(env, "Ollama indisponível")


def test_ollama_erro_http(build, env):
    agent, _ = build([])  # roteiro vazio → o servidor falso responde 500
    ask(agent, "oi")
    assert_erro(env, "HTTP 500")


def test_ollama_timeout(build, env):
    agent, _ = build(["SLOW"], OLLAMA_TIMEOUT="1")
    ask(agent, "oi")
    assert_erro(env, "não respondeu")


def test_resposta_vazia(build, env):
    agent, _ = build([say("   ")])
    ask(agent, "oi")
    assert_erro(env, "resposta vazia")


def test_prazo_total_esgotado(build, env):
    agent, ollama = build([say("nunca chega")], AGENT_DEADLINE="1")
    ask(agent, "oi")
    assert_erro(env, "tempo esgotado")
    assert ollama.requests == []


def test_erro_inesperado_vira_erro_e_nao_derruba(build, env, monkeypatch):
    agent, _ = build([say("x")])
    monkeypatch.setattr(agent, "process", lambda inbound: (_ for _ in ()).throw(RuntimeError("boom")))
    ask(agent, "oi")
    assert_erro(env, "erro interno: RuntimeError")


# --- limites ---------------------------------------------------------------------
def test_limite_de_mensagens_por_minuto(build, env):
    agent, ollama = build([say("a"), say("b")], RATE_LIMIT_PER_MIN="2")
    for index in range(3):
        ask(agent, f"oi {index}", request_id=f"req-{index}")
    replies = env.publisher.json_on("bot/saida")
    assert [r["mode"] for r in replies] == ["llm", "llm", "agente"]
    assert "Muitas mensagens" in replies[2]["reply"] and len(ollama.requests) == 2
    # outro número tem a própria cota
    ask(agent, "oi", request_id="req-x", phone="5584888888888")
    assert env.publisher.json_on("bot/saida")[-1]["mode"] in ("llm", "agente")


def test_loop_de_ferramentas_e_limitado_e_ultima_rodada_sem_tools(build, env):
    script = [call("ler_sensor", nome="temperatura")] * 3 + [say("Resumo final.")]
    agent, ollama = build(script, AGENT_MAX_ROUNDS="4")
    ask(agent, "temperatura")
    assert len(ollama.requests) == 4
    assert "tools" in ollama.requests[2] and "tools" not in ollama.requests[3]  # última rodada força resposta
    assert env.publisher.json_on("bot/saida")[0]["reply"] == "Resumo final."


def test_limite_de_chamadas_de_ferramenta_por_pedido(build, env):
    many = {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "ler_sensor", "arguments": {"nome": "temperatura"}}}] * 4}
    agent, ollama = build([many, say("ok")], AGENT_MAX_TOOL_CALLS="2")
    ask(agent, "temperatura")
    results = [json.loads(m["content"]) for m in ollama.requests[1]["messages"] if m["role"] == "tool"]
    assert [r["ok"] for r in results] == [True, True, False, False]
    assert "limite" in results[2]["erro"]


# --- confirmação de ação sensível ----------------------------------------------
def test_confirmacao_sim_executa_sem_chamar_o_llm(build, env):
    agent, ollama = build([call("controlar_dispositivo", nome="bomba", acao="ligar", duracao_min=5)])
    ask(agent, "liga a bomba por 5 minutos", request_id="req-1")
    [question] = env.publisher.json_on("bot/saida")
    assert question["mode"] == "agente" and "Confirma ligar bomba por 5 min? Responda SIM" in question["reply"]
    assert env.publisher.on("casa/atuadores/bomba/set") == []

    ask(agent, "sim", request_id="req-2")
    assert [m["payload"] for m in env.publisher.on("casa/atuadores/bomba/set")] == ["ON"]
    done = env.publisher.json_on("bot/saida")[-1]
    assert "Pronto: ligar bomba" in done["reply"] and "5 min" in done["reply"]
    assert len(ollama.requests) == 1  # o "sim" não passou pelo modelo
    env.devices.shutdown()


def test_confirmacao_cancelada_por_outra_resposta(build, env):
    agent, _ = build([call("controlar_dispositivo", nome="bomba", acao="ligar"), say("Certo, deixei como está.")])
    ask(agent, "liga a bomba")
    ask(agent, "não, deixa", request_id="req-2")
    assert env.publisher.on("casa/atuadores/bomba/set") == []
    assert env.publisher.json_on("bot/saida")[-1]["reply"] == "Certo, deixei como está."
    ask(agent, "sim", request_id="req-3")  # a confirmação já foi descartada
    assert env.publisher.on("casa/atuadores/bomba/set") == []


def test_confirmacao_expira(build, env):
    agent, _ = build([call("controlar_dispositivo", nome="bomba", acao="ligar"), say("Não há nada pendente.")], CONFIRM_TTL_S="0")
    ask(agent, "liga a bomba")
    import time

    time.sleep(0.05)
    ask(agent, "sim", request_id="req-2")
    assert env.publisher.on("casa/atuadores/bomba/set") == []


# --- imagens ----------------------------------------------------------------------
def test_dashboard_vai_em_base64_e_nunca_para_o_contexto_do_llm_nem_logs(build, env, caplog):
    caplog.set_level(logging.INFO)
    agent, ollama = build([call("gerar_dashboard_clima"), say("Interna 27,9 °C e externa 30,4 °C.")])
    ask(agent, "me manda o dashboard do clima")

    [reply] = env.publisher.json_on("bot/saida")
    assert reply["reply"] == "Interna 27,9 °C e externa 30,4 °C." and reply["image_mime"] == "image/png"
    png = base64.b64decode(reply["image_base64"])
    assert png[:8] == b"\x89PNG\r\n\x1a\n" and 20_000 < len(png) < 700 * 1024

    tool_result = next(m["content"] for m in ollama.requests[1]["messages"] if m["role"] == "tool")
    assert len(tool_result) < 700 and reply["image_base64"][:60] not in tool_result
    assert reply["image_base64"][:60] not in caplog.text, "base64 vazou para o log"
    assert "imagem gerada: Dashboard de clima" in caplog.text


def test_duas_imagens_viram_duas_mensagens(build, env):
    agent, _ = build([call("gerar_dashboard_inversores"), call("gerar_dashboard_clima"), say("Aqui estão os dois.")])
    ask(agent, "dashboard solar e do clima")
    first, second = env.publisher.json_on("bot/saida")
    assert first["reply"] == "Aqui estão os dois." and "image_base64" in first
    assert second["reply"] == "Dashboard de clima" and second["request_id"] == "req-1" and "image_base64" in second


def test_calendario_mensal(build, env):
    agent, _ = build([call("gerar_calendario_mensal", mes=12, ano=2026), say("Dezembro tem 13 eventos.")])
    ask(agent, "me mostra o calendário do mês")
    reply = env.publisher.json_on("bot/saida")[0]
    assert base64.b64decode(reply["image_base64"])[:4] == b"\x89PNG"


def test_imagem_sem_texto_do_modelo_usa_legenda(build, env):
    agent, _ = build([call("gerar_dashboard_inversores"), say("")])
    ask(agent, "dashboard solar")
    assert env.publisher.json_on("bot/saida")[0]["reply"] == "Aqui está: Dashboard dos inversores."


# --- memória curta ----------------------------------------------------------------
def test_historico_curto_por_telefone(build, env):
    agent, ollama = build([say("Resposta 1"), say("Resposta 2"), say("Resposta 3")], HISTORY_TURNS="1")
    ask(agent, "primeira pergunta", request_id="r1")
    ask(agent, "e amanhã?", request_id="r2")
    contents = [m["content"] for m in ollama.requests[1]["messages"]]
    assert "primeira pergunta" in contents and "Resposta 1" in contents

    ask(agent, "outra", request_id="r3")  # só guarda 1 turno
    contents = [m["content"] for m in ollama.requests[2]["messages"]]
    assert "primeira pergunta" not in contents and "e amanhã?" in contents

    ask(agent, "oi", request_id="r4", phone="5584888888888")  # outro número não vê o histórico
    assert len(env.publisher.json_on("bot/saida")) == 3
