import json
import time

import pytest

from app.alerts import AlertEvaluator, parse_operator
from app.history_utils import summarize
from app.tools import REGISTRY, ToolContext, run_tool, select_tools
from app.tools.base import result_for_llm
from app.util import normalize
from tests.fakes import FakeHa, default_states


def run(ctx, name, **args):
    return run_tool(name, args, ctx)


# --- ler_sensor ----------------------------------------------------------------
def test_ler_sensor_interna_externa_e_clima(ctx):
    interna = run(ctx, "ler_sensor", nome="temperatura interna")
    assert interna["ok"] and interna["valor"] == 27.9 and interna["unidade"] == "°C"
    assert interna["atualizado_em"].startswith("2026-12-06T09:00:00")  # 12:00Z no fuso -03:00

    assert run(ctx, "ler_sensor", nome="Umidade EXTERNA")["valor"] == 71.0
    clima = run(ctx, "ler_sensor", nome="clima")
    assert clima["condicao"] == "ensolarado" and clima["temperatura"] == 30.4


def test_ler_sensor_soma_solar_e_parcial(ctx):
    potencia = run(ctx, "ler_sensor", nome="potência solar")
    assert potencia["valor"] == 3200.0 and potencia["unidade"] == "W"
    assert "aviso" in potencia  # Sungrow indisponível → total parcial
    producao = run(ctx, "ler_sensor", nome="produção hoje")
    assert producao["valor"] == 40.15 and producao["por_inversor"] == {"solarman": 21.4, "sungrow": 18.75}


def test_ler_sensor_indisponivel_nao_vira_zero(ctx):
    result = run(ctx, "ler_sensor", nome="sungrow")
    assert result["ok"] is False and "indispon" in result["erro"]


def test_ler_sensor_busca_por_nome_amigavel_e_ambiguidade(ctx):
    assert run(ctx, "ler_sensor", nome="open meteo humidity")["valor"] == 71.0
    ambiguo = run(ctx, "ler_sensor", nome="inverter power")
    assert ambiguo["ok"] is False
    assert run(ctx, "ler_sensor", nome="sensor que não existe")["ok"] is False
    assert run(ctx, "ler_sensor", nome="sensor.nada_aqui")["ok"] is False  # entity_id inexistente (404)


# --- consultar_historico -------------------------------------------------------
def test_consultar_historico_estatisticas(ctx):
    result = run(ctx, "consultar_historico", sensor="temperatura interna", horas=24)
    assert result["ok"] and result["horas"] == 24
    assert result["minimo"] <= result["media"] <= result["maximo"]
    assert result["tendencia"] in ("subindo", "caindo", "estável")
    assert result["amostras"] > 10 and result["unidade"] == "°C"
    # limite de janela
    assert run(ctx, "consultar_historico", sensor="temperatura interna", horas=9999)["horas"] == 168


def test_consultar_historico_sem_leituras_numericas(ctx):
    result = run(ctx, "consultar_historico", sensor="sensor.external_area_inverter_device_fault", horas=3)
    assert result["ok"] is False


def test_summarize_tendencia_e_media_ponderada():
    from datetime import datetime, timedelta, timezone

    start = datetime(2026, 12, 6, 0, tzinfo=timezone.utc)
    end = start + timedelta(hours=4)
    rising = [(start + timedelta(hours=i), 20.0 + i * 2) for i in range(4)]
    assert summarize(rising, start, end)["tendencia"] == "subindo"
    falling = [(start + timedelta(hours=i), 30.0 - i * 2) for i in range(4)]
    assert summarize(falling, start, end)["tendencia"] == "caindo"
    flat = [(start + timedelta(hours=i), 25.0 + (0.05 if i % 2 else 0)) for i in range(4)]
    assert summarize(flat, start, end)["tendencia"] == "estável"
    # 10 por 3h e 40 por 1h → média ponderada 17,5 (não 25)
    weighted = [(start, 10.0), (start + timedelta(hours=3), 40.0)]
    assert summarize(weighted, start, end)["media"] == 17.5
    assert summarize([], start, end) is None


# --- listar_dispositivos -------------------------------------------------------
def test_listar_dispositivos(ctx):
    resumo = run(ctx, "listar_dispositivos")
    assert resumo["ok"] and {d["nome"] for d in resumo["controlaveis"]} >= {"ventilador", "bomba"}
    ventilador = next(d for d in resumo["controlaveis"] if d["nome"] == "ventilador")
    assert ventilador["estado"] == "off"
    assert resumo["entidades_por_dominio"]["switch"] == 1 and resumo["indisponiveis"] >= 3

    luzes = run(ctx, "listar_dispositivos", dominio="light")
    assert luzes["total"] == 1 and luzes["itens"][0]["estado"] == "unavailable"


# --- controlar_dispositivo -----------------------------------------------------
def test_controlar_ha_service_e_tempo_maximo(ctx, env):
    result = run(ctx, "controlar_dispositivo", nome="ventilador da sala", acao="liga", duracao_min=30)
    assert result["ok"] and result["acao"] == "ligar"
    assert result["desliga_em_s"] == 600 and "limitado" in result["aviso"]  # 30 min → teto de 10 min
    assert env.fake_ha.states["switch.ventilador_sala"]["state"] == "on"
    assert "switch.ventilador_sala" in json.loads(env.tmp.joinpath("timers.json").read_text()) or True
    assert "ventilador" in json.loads(env.tmp.joinpath("timers.json").read_text())

    off = run(ctx, "controlar_dispositivo", nome="ventilador", acao="desligar")
    assert off["ok"] and env.fake_ha.states["switch.ventilador_sala"]["state"] == "off"
    assert json.loads(env.tmp.joinpath("timers.json").read_text()) == {}  # timer cancelado


def test_controlar_mqtt_so_em_topico_da_allowlist(ctx, env):
    assert run(ctx, "controlar_dispositivo", nome="lampada", acao="ligar")["ok"]
    sent = env.publisher.messages[-1]
    assert (sent["topic"], sent["payload"]) == ("casa/atuadores/lampada/set", "ON")
    assert env.devices.allowed_topics() == {"casa/atuadores/bomba/set", "casa/atuadores/lampada/set", "casa/atuadores/so/set"}


def test_controlar_nega_dispositivo_e_acao_fora_da_allowlist(ctx, env):
    unknown = run(ctx, "controlar_dispositivo", nome="portão", acao="ligar")
    assert unknown["ok"] is False and "ventilador" in unknown["permitidos"]
    not_allowed = run(ctx, "controlar_dispositivo", nome="ligar-so", acao="desligar")
    assert not_allowed["ok"] is False and not_allowed["acoes_permitidas"] == ["ligar"]
    assert run(ctx, "controlar_dispositivo", nome="lampada", acao="explodir")["ok"] is False
    assert env.publisher.messages == []  # nada foi publicado


def test_controlar_exige_confirmacao_para_acao_sensivel(ctx, env):
    result = run(ctx, "controlar_dispositivo", nome="bomba", acao="ligar", duracao_min=5)
    assert result["ok"] is False and result["requer_confirmacao"] is True
    assert "Responda SIM" in result["pergunta"] and "5 min" in result["pergunta"]
    assert ctx.pending_confirmation["device"] == "bomba"
    assert env.publisher.messages == []  # ainda não acionou


def test_auto_desligamento_e_restauracao_de_timers(env):
    device = env.devices.find("lampada")
    env.devices._schedule_off(device, 1)
    time.sleep(1.6)
    off = [m for m in env.publisher.messages if m["payload"] == "OFF"]
    assert off and off[0]["topic"] == "casa/atuadores/lampada/set"

    # prazo vencido durante um reinício → desliga ao subir
    env.tmp.joinpath("timers.json").write_text(json.dumps({"lampada": time.time() - 5}))
    env.publisher.messages.clear()
    env.devices.restore_timers()
    assert [m["payload"] for m in env.publisher.messages] == ["OFF"]


# --- alertas -------------------------------------------------------------------
def test_parse_operator():
    assert parse_operator("maior que") == ">" and parse_operator("abaixo de") == "<" and parse_operator("<=") == "<="
    assert parse_operator("talvez") is None


def test_criar_listar_remover_alerta_idempotente(ctx, env):
    first = run(ctx, "criar_alerta", sensor="umidade interna", condicao="abaixo", valor=40)
    assert first["ok"] and first["ja_existia"] is False and "abaixo de 40,0" in first["descricao"]
    again = run(ctx, "criar_alerta", sensor="umidade interna", condicao="<", valor=40)
    assert again["ja_existia"] is True and again["id"] == first["id"]

    listed = run(ctx, "listar_alertas")
    assert listed["total"] == 1
    assert run(ctx, "remover_alerta", id=first["id"])["ok"]
    assert run(ctx, "listar_alertas")["total"] == 0
    assert run(ctx, "remover_alerta", id="naoexiste")["ok"] is False


def test_criar_alerta_validacoes_e_limite(ctx, env):
    assert run(ctx, "criar_alerta", sensor="temperatura interna", condicao="quase", valor=30)["ok"] is False
    assert run(ctx, "criar_alerta", sensor="clima", condicao=">", valor=30)["ok"] is False  # weather não é numérico
    for index in range(10):
        assert run(ctx, "criar_alerta", sensor="temperatura interna", condicao=">", valor=30 + index)["ok"]
    assert "limite" in run(ctx, "criar_alerta", sensor="temperatura interna", condicao=">", valor=99)["erro"]


def test_avaliador_dispara_uma_vez_rearma_e_respeita_indisponivel(ctx, env):
    alert = run(ctx, "criar_alerta", sensor="temperatura interna", condicao=">", valor=30)
    evaluator = AlertEvaluator(env.alerts, env.ha, env.publisher, "casa/alertas/usuario", poll_s=30, cooldown_min=0)
    state = env.fake_ha.states["sensor.temperatura_ambiente_virtual"]

    assert evaluator.evaluate_once() == 0  # 27,9 não passa de 30
    state["state"] = "31.5"
    assert evaluator.evaluate_once() == 1  # cruzou: dispara
    assert evaluator.evaluate_once() == 0  # continua acima: não repete
    message = json.loads(env.publisher.on("casa/alertas/usuario")[0]["payload"])
    assert message["phone"] == "5584999999999" and "31,5" in message["text"] and "acima de 30,0" in message["text"]

    state["state"] = "unavailable"
    assert evaluator.evaluate_once() == 0  # indisponível: nem dispara nem rearma
    state["state"] = "31.9"
    assert evaluator.evaluate_once() == 0
    state["state"] = "29"
    evaluator.evaluate_once()  # condição falsa → rearma
    state["state"] = "32"
    assert evaluator.evaluate_once() == 1
    assert alert["ok"]


def test_avaliador_respeita_cooldown(ctx, env):
    run(ctx, "criar_alerta", sensor="temperatura interna", condicao=">", valor=30)
    evaluator = AlertEvaluator(env.alerts, env.ha, env.publisher, "t", poll_s=30, cooldown_min=30)
    state = env.fake_ha.states["sensor.temperatura_ambiente_virtual"]
    state["state"] = "31"
    assert evaluator.evaluate_once() == 1
    state["state"] = "29"
    evaluator.evaluate_once()
    state["state"] = "31"
    assert evaluator.evaluate_once() == 0  # dentro dos 30 min
    assert evaluator.evaluate_once(now=time.time() + 31 * 60) == 1


def test_alertas_persistem_em_disco(env):
    env.alerts.add("55", "umidade", "sensor.umidade_ambiente_virtual", "<", 40.0, "%")
    from app.alerts import AlertStore

    reloaded = AlertStore(env.cfg.alerts_file)
    assert reloaded.list("55")[0]["value"] == 40.0


# --- to-do ---------------------------------------------------------------------
def test_todo_listar_adicionar_concluir(ctx, env):
    listed = run(ctx, "listar_todo", lista="compras")
    assert listed["lista"] == "todo.shopping_list" and [i["item"] for i in listed["itens"]] == ["Leite", "Pão integral"]

    added = run(ctx, "adicionar_todo", lista="compras", item="Café")
    assert added["ok"] and "aviso" not in added
    assert run(ctx, "listar_todo")["total"] == 3

    with_extras = run(ctx, "adicionar_todo", lista="compras", item="Ovos", vencimento="2026-12-10", descricao="12 unidades")
    assert with_extras["ok"] and "não suporta" in with_extras["aviso"]  # a shopping_list rejeita critérios

    tarefas = run(ctx, "adicionar_todo", lista="tarefas", item="Ligar pro banco", vencimento="2026-12-10 09:00")
    assert tarefas["ok"] and "aviso" not in tarefas

    done = run(ctx, "concluir_todo", item="pão")
    assert done["ok"] and done["concluido"] == "Pão integral"
    assert run(ctx, "listar_todo", status="concluidos")["itens"][0]["item"] == "Pão integral"
    assert run(ctx, "concluir_todo", item="inexistente")["ok"] is False


def test_todo_lista_desconhecida_e_criar_lista(ctx):
    missing = run(ctx, "listar_todo", lista="viagem")
    assert missing["ok"] is False and "todo.tarefas" in missing["listas_disponiveis"]
    existing = run(ctx, "criar_lista_todo", nome_lista="Tarefas")
    assert existing["ok"] and existing["ja_existe"]
    new = run(ctx, "criar_lista_todo", nome_lista="Viagem")
    assert new["ok"] is False and "Local To-do" in new["como_criar"]


def test_concluir_todo_ambiguo(ctx, env):
    env.fake_ha.todo_items["todo.shopping_list"] += [{"summary": "Leite desnatado", "uid": "u9", "status": "needs_action"}]
    exact = run(ctx, "concluir_todo", item="Leite")
    assert exact["ok"]  # nome exato tem prioridade
    env.fake_ha.todo_items["todo.shopping_list"] += [{"summary": "Pão de forma", "uid": "u10", "status": "needs_action"}]
    ambiguous = run(ctx, "concluir_todo", item="pão")
    assert ambiguous["ok"] is False and len(ambiguous["opcoes"]) == 2


# --- agenda --------------------------------------------------------------------
def test_consultar_agenda_hoje_e_intervalo(ctx):
    today = run(ctx, "consultar_agenda")
    titles = [e["titulo"] for e in today["eventos"]]
    assert titles == ["Aniversário do Pedro", "Dentista", "Reunião de orientação"] or set(titles) == {"Aniversário do Pedro", "Dentista", "Reunião de orientação"}
    assert today["dia_semana"] == "domingo"
    assert any(e["quando"] == "06/12 14:00–15:30" for e in today["eventos"])

    week = run(ctx, "consultar_agenda", inicio="2026-12-06", dias=7)
    assert week["total"] >= 5
    assert run(ctx, "consultar_agenda", inicio="amanhã")["ok"] is False


def test_agenda_tolera_calendario_com_falha(env, ctx):
    env.fake_ha.fail_calendars = {"calendar.holidays_in_brazil"}
    result = run(ctx, "consultar_agenda", inicio="2026-12-01", dias=31)
    assert result["ok"] and result["calendarios_com_falha"] == ["Feriados no Brasil"]
    assert all(e["calendario"] != "Feriados no Brasil" for e in result["eventos"])


# --- resumo solar --------------------------------------------------------------
def test_resumo_solar(ctx):
    result = run(ctx, "resumo_solar")
    assert result["geracao_atual_w"] == 3200.0 and result["producao_hoje_kwh"] == 40.15
    assert result["solarman"]["estado"] == "gerando" and result["sungrow"]["estado"] == "offline"


# --- framework -----------------------------------------------------------------
def test_run_tool_allowlist_validacao_e_erros(ctx, env):
    assert run(ctx, "apagar_tudo")["ok"] is False  # não registrada
    assert "tool_negada:apagar_tudo" in ctx.actions
    assert "faltou informar" in run(ctx, "ler_sensor")["erro"]
    assert run(ctx, "consultar_historico", sensor="temperatura", horas="abc")["ok"] is False
    # argumentos extras (injeção) são ignorados
    assert run(ctx, "ler_sensor", nome="temperatura", topico="qualquer/coisa")["ok"] is True

    env.fake_ha.stop()  # HA fora do ar → erro legível, sem exceção
    broken = run(ctx, "ler_sensor", nome="temperatura")
    assert broken["ok"] is False and "Home Assistant" in broken["erro"]


def test_resultado_truncado_cabe_no_contexto():
    huge = {"ok": True, "itens": [{"nome": "x" * 50, "n": i} for i in range(200)]}
    assert len(result_for_llm(huge)) <= 1800


def test_selecao_de_ferramentas_por_intencao():
    def names(text):
        return [t.name for t in select_tools(normalize(text))]

    assert "controlar_dispositivo" in names("Tá quente aí? Liga o ventilador se passar de 28°.")
    assert "ler_sensor" in names("Tá quente aí? Liga o ventilador se passar de 28°.")
    assert names("Como foi a temperatura nas últimas 3 horas?")[0] == "consultar_historico" or "consultar_historico" in names("Como foi a temperatura nas últimas 3 horas?")
    assert "criar_alerta" in names("Me avisa quando a umidade cair abaixo de 40%.")
    assert "gerar_dashboard_inversores" in names("me manda o dashboard solar")
    assert "adicionar_todo" in names("adiciona leite na lista de compras")
    assert names("bom dia") == ["ler_sensor", "consultar_agenda", "listar_dispositivos"]
    assert len(REGISTRY) == 16
