# llm_agent

Agente de IA da casa: recebe mensagens do `whatsapp_bridge` por MQTT, decide quais ferramentas usar
(Home Assistant, alertas, to-do, agenda, dashboards) com um LLM local (Ollama, `qwen2.5:3b`, CPU) e responde
em texto ou texto + imagem.

```
WhatsApp ⇄ whatsapp_bridge ⇄ Mosquitto ⇄ llm_agent ⇄ Ollama (host)
                                              └────⇄ Home Assistant (REST)
```

## Contrato MQTT

| Tópico | Sentido | Payload |
|---|---|---|
| `bot/entrada` | bridge → agente | `{request_id, text, from, jid, timestamp}` |
| `bot/saida` | agente → bridge | `{request_id, mode:"llm", reply, phone, image_base64?, image_mime?}` |
| `bot/erro` | agente → bridge | `{request_id, erro, phone}` — o bridge responde com o fallback de comandos fixos |
| `casa/alertas/usuario` | agente → bridge | `{phone, text, ...}` — alertas proativos por limiar |

Várias imagens na mesma resposta saem como mensagens extras em `bot/saida` (mesmo `request_id`, legenda = título).

## Rodar

```bash
cp .env.example .env        # preencha HA_TOKEN
cp config/devices.example.json config/devices.json   # opcional
pip install -r requirements.txt
python -m app
```

Testes: `pip install -r requirements-dev.txt && pytest`.

## Bridge

`LLM_TIMEOUT_MS` do whatsapp_bridge (padrão 60000) deve ser **maior** que `AGENT_DEADLINE` (50 s), para o bridge
não responder o fallback enquanto o agente ainda trabalha.


## Ferramentas

| Ferramenta | O que faz |
|---|---|
| `ler_sensor(nome)` | Valor atual de um sensor (temperatura/umidade interna ou externa, solar...) |
| `consultar_historico(sensor, horas)` | Média ponderada pelo tempo, mínimo, máximo e tendência |
| `listar_dispositivos()` | Dispositivos controláveis e seu estado |
| `controlar_dispositivo(nome, acao, duracao_min?)` | Liga/desliga, com allowlist, tempo máximo e confirmação |
| `criar_alerta(sensor, condicao, valor)` | Limiar persistente do usuário ("me avisa quando a umidade cair abaixo de 40%") |
| `listar_alertas()` / `remover_alerta(id)` | Gerenciam os alertas do usuário |
| `listar_todo()` / `adicionar_todo(item)` / `concluir_todo(item)` | Lista de tarefas do HA |
| `criar_lista_todo(nome)` | Só orienta: a API REST do HA não cria listas |
| `consultar_agenda(dia?)` | Eventos do calendário |
| `resumo_solar()` | Energia e potência dos dois inversores |
| `gerar_dashboard_inversores()` | Imagem: KPIs, curvas por string (PV1/PV2) e produção semanal |
| `gerar_dashboard_clima()` | Imagem: previsão, sensores interno/externo e variação de temperatura |
| `gerar_calendario_mensal(mes?, ano?)` | Imagem: calendário do mês com eventos |

Toda ferramenta devolve JSON com `ok: bool` e **nunca lança exceção**: erro vira `{ok:false, erro:"..."}` para o modelo
explicar ao usuário. Alertas disparados (`criar_alerta`) são avaliados por uma thread que consulta o HA a cada 30 s e
avisa só na transição (cruzamento do limiar), com intervalo mínimo de 30 min por alerta.

## Segurança

- **Allowlist de ações:** só as ferramentas registradas executam. Argumentos extras são ignorados.
- **Atuadores:** só existem os declarados em `config/devices.json`. O agente **não publica em tópicos MQTT arbitrários**.
- **Tempo máximo:** `max_on_seconds` por dispositivo, com desligamento automático persistido em `data/` e restaurado ao iniciar.
- **Confirmação:** `requires_confirmation: true` pergunta "Confirma ligar X por N min? Responda SIM". Só `SIM` executa;
  a resposta não passa pelo modelo e expira em `CONFIRM_TTL_S`.
- **Limites:** `RATE_LIMIT_PER_MIN` mensagens por número, `AGENT_MAX_TOOL_CALLS` por pedido, `AGENT_MAX_ROUNDS` rodadas
  com o modelo e `AGENT_DEADLINE` segundos no total.
- **Logs:** cada linha leva o `request_id`; números aparecem mascarados e o base64 das imagens nunca é registrado.
