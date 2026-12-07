# Sistema IoT Inteligente com Agente LLM

**Home Assistant + MQTT (Mosquitto) + WhatsApp + agente de IA local (Ollama)**

Projeto da Unidade III de IoT. Um sensor (virtual) publica temperatura e umidade por MQTT, o Home Assistant
guarda o histórico, mostra dashboards e dispara automações fixas, e o usuário conversa com a casa pelo WhatsApp:
tanto com **comandos fixos** (`/temperatura`, `/solar`, `/hoje`...) quanto em **linguagem natural**
("Tá quente aí? Liga o ventilador se passar de 28°"), interpretada por um agente LLM que usa ferramentas
(*function calling*) dentro de limites de segurança.

> **Ideia central:** o LLM nunca é o único caminho. Regras críticas ficam no Home Assistant, os comandos básicos
> ficam no bot (sem IA) e, se o modelo falhar, o usuário recebe um aviso e a lista de comandos fixos. É uma
> arquitetura **fallback-first**.

## Sumário

1. [O que o sistema faz](#1-o-que-o-sistema-faz)
2. [Arquitetura](#2-arquitetura)
3. [Estrutura do repositório](#3-estrutura-do-repositório)
4. [Como executar](#4-como-executar)
5. [Atendimento aos requisitos do projeto](#5-atendimento-aos-requisitos-do-projeto)
6. [Segurança e boas práticas](#6-segurança-e-boas-práticas)
7. [Desafios de criatividade](#7-desafios-de-criatividade)
8. [Decisões de projeto](#8-decisões-de-projeto)
9. [Testes](#9-testes)
10. [Uso responsável de IA](#11-uso-responsável-de-ia)

---

## 1. O que o sistema faz

| Capacidade | Como |
|---|---|
| Gera dados de temperatura e umidade | `virtual_sensors/virtual_sensor.py` (cenários `normal` e `calor`, com *Last Will* para detectar sensor offline) |
| Monitora e visualiza | Dashboards do Home Assistant (clima e inversores solares) com gráficos, indicadores e histórico |
| Alerta automático sem LLM | Automação do HA: temperatura ≥ 30 °C publica em `casa/alertas/temperatura` e o bot envia no WhatsApp |
| Comandos fixos no WhatsApp | `/temperatura`, `/hoje`, `/solar`, `/producao`, `/dispositivos`, `/alertas`, `/status`, `/ajuda`, `/ativar`, `/desativar` |
| Linguagem natural | Agente LLM com 16 ferramentas: ler sensores, consultar histórico, criar alertas, controlar dispositivos, to-do, agenda, solar |
| Controle de dispositivos | `controlar_dispositivo` com allowlist, tempo máximo de acionamento e confirmação ("Responda SIM") |
| Imagens no WhatsApp | O agente gera dashboards (inversores, clima) e um calendário mensal em PNG e envia como foto |
| Lembretes e resumo | Lembrete de compromissos 15 min antes, fechamento diário da produção solar |

Exemplos reais de mensagens tratadas:

- "Tá quente aí? Liga o ventilador se passar de 28°." → lê o sensor, compara e só então aciona.
- "Como foi a temperatura nas últimas 3 horas?" → média, mínimo, máximo e tendência.
- "Me avisa quando a umidade cair abaixo de 40%." → cria um alerta persistente que dispara por conta própria.
- "Me manda o dashboard do clima." → resposta em texto com a imagem do painel.

---

## 2. Arquitetura

```mermaid
flowchart LR
    S["Sensor virtual<br/>(Python)"] -- "MQTT<br/>casa/ambiente/interno/*" --> B[("Mosquitto")]
    HA["Home Assistant<br/>dashboards · histórico · automações"] <-- "MQTT" --> B
    WA(["WhatsApp"]) <--> BR["whatsapp_bridge<br/>(Node.js + Baileys)"]
    BR -- "bot/entrada" --> B
    B -- "bot/saida · bot/erro" --> BR
    B -- "bot/entrada" --> AG["llm_agent<br/>(Python)"]
    AG -- "bot/saida · bot/erro<br/>casa/alertas/usuario" --> B
    AG <-- "REST" --> HA
    AG <-- "/api/chat" --> OL["Ollama<br/>qwen2.5:3b (CPU)"]
    BR <-- "REST (comandos fixos)" --> HA
```

### Componentes

| Módulo | Tecnologia | Responsabilidade |
|---|---|---|
| [`mosquitto/`](mosquitto/) | Mosquitto 2 | Barramento de mensagens |
| [`homeassistant-config/`](homeassistant-config/) | Home Assistant | Entidades, histórico, dashboards e automações determinísticas |
| [`virtual_sensors/`](virtual_sensors/) | Python + paho-mqtt | Simula o sensor de temperatura e umidade |
| [`whatsapp_bridge/`](whatsapp_bridge/) | Node.js + Baileys | Ponte WhatsApp ⇄ MQTT, comandos fixos, auditoria e fallback |
| [`llm_agent/`](llm_agent/) | Python + Ollama | Interpretação de linguagem natural, ferramentas, alertas, imagens |

A ponte WhatsApp **não decide nada com IA**: ela autoriza o número, resolve comandos fixos localmente e encaminha o
restante ao agente. O agente é um serviço separado que pode ser ligado e desligado sem afetar o resto
(`profiles` do Docker Compose).

### Fluxo de uma mensagem em linguagem natural

```mermaid
sequenceDiagram
    participant U as Usuário (WhatsApp)
    participant P as whatsapp_bridge
    participant M as Mosquitto
    participant A as llm_agent
    participant O as Ollama
    participant H as Home Assistant
    U->>P: "Tá quente aí? Liga o ventilador se passar de 28°"
    P->>P: número autorizado? é comando fixo? (não)
    P->>M: bot/entrada {request_id, text, from}
    M->>A: bot/entrada
    A->>O: mensagem + ferramentas oferecidas
    O-->>A: chamar ler_sensor("temperatura interna")
    A->>H: GET /api/states/...
    H-->>A: 29,4 °C
    A->>O: resultado da ferramenta
    O-->>A: chamar controlar_dispositivo("ventilador","ligar")
    A->>H: switch.turn_on (limite de tempo + auto-off)
    A->>M: bot/saida {request_id, reply}
    M->>P: bot/saida
    P->>U: "Estava 29,4 °C. Liguei o ventilador."
```

Se qualquer etapa do agente falhar (Ollama fora, timeout, resposta vazia), ele publica em `bot/erro` e a ponte
responde na hora com o aviso e a lista de comandos fixos. Se o agente nem estiver rodando, a ponte desiste após
`LLM_TIMEOUT_MS` e faz o mesmo.

### Tópicos MQTT

| Tópico | Quem publica | Conteúdo |
|---|---|---|
| `casa/ambiente/interno/telemetria` | sensor virtual | `{temperatura, umidade, modo, timestamp}` |
| `casa/ambiente/interno/status` | sensor virtual (LWT, retido) | `online` / `offline` |
| `casa/ambiente/externo/telemetria`, `.../status` | automação do HA (retido) | clima externo (`weather.home`) |
| `casa/alertas/temperatura` | automação do HA | alerta fixo de temperatura ≥ 30 °C |
| `casa/alertas/usuario` | llm_agent | alertas criados pelo usuário em linguagem natural |
| `casa/solar/eventos`, `casa/solar/fechamento_dia` | automação do HA | liga/desliga dos inversores e resumo do dia |
| `casa/agenda/eventos` (retido), `casa/agenda/lembretes` | automação do HA | agenda do dia e lembretes 15 min antes |
| `bot/entrada` | whatsapp_bridge | `{request_id, text, from, jid, timestamp}` |
| `bot/saida` | llm_agent | `{request_id, mode, reply, phone, image_base64?, image_mime?}` |
| `bot/erro` | llm_agent | `{request_id, erro, phone}` → dispara o fallback |
| `casa/atuadores/<nome>/set` | llm_agent | somente os tópicos declarados em `llm_agent/config/devices.json` |

---

## 3. Estrutura do repositório

```
.
├── docker-compose.yml          # sobe Mosquitto, Home Assistant, llm_agent e whatsapp_bridge
├── homeassistant-config/       # automations.yaml e dashboards exportados do HA
├── mosquitto/                  # configuração, logs e db do mosquitto
├── virtual_sensors/            # sensor virtual (precisa de venv)
├── whatsapp_bridge/            # ponte WhatsApp ⇄ MQTT (Node.js)
└── llm_agent/                  # agente LLM (Python)
```

Cada pasta tem o próprio README com detalhes de configuração e funcionamento.

---

## 4. Como executar

### Pré-requisitos

- Docker e Docker Compose v2
- [Ollama](https://ollama.com) instalado no host, com o modelo: `ollama pull qwen2.5:3b`
- Python 3.10+ (só para o sensor virtual, fora do Docker)
- Um número de WhatsApp para a ponte.

### Passo a passo

**1. Ollama acessível pelos containers.** Por padrão ele escuta só em `127.0.0.1`. Libere a interface do Docker:

```bash
sudo systemctl edit ollama
# adicione:
# [Service]
# Environment="OLLAMA_HOST=0.0.0.0:11434"
sudo systemctl daemon-reload && sudo systemctl restart ollama
```

**2. Variáveis de ambiente** (os `.env` não são versionados):

```bash
cp whatsapp_bridge/.env.example whatsapp_bridge/.env
cp llm_agent/.env.example       llm_agent/.env
```

Preencha em ambos o `HA_TOKEN` (Home Assistant → Perfil → Segurança → *Tokens de acesso de longa duração*) e, no
bridge, `ALLOWED_NUMBERS` e `PAIRING_NUMBER` (DDI+DDD+número, sem `+`).

**3. Atuadores (opcional).** Sem este arquivo o agente não controla nada:

```bash
cp llm_agent/config/devices.example.json llm_agent/config/devices.json   # ajuste entidades e tópicos
```

**4. Subir a infraestrutura.**

```bash
docker compose up -d mosquitto homeassistant
```

Abra o Home Assistant (`http://localhost:8123`), crie o usuário, configure a integração MQTT apontando para o
broker e importe os dashboards e automações de [`homeassistant-config/`](homeassistant-config/).

**5. Subir o bot e o agente.**

```bash
docker compose --profile bridge up -d --build   # ponte WhatsApp
docker compose --profile llm    up -d --build   # agente LLM
docker compose logs -f whatsapp_bridge          # mostra o QR code / código de pareamento no 1º uso
```

Os dois `profiles` são independentes: com apenas o `bridge`, os comandos fixos continuam funcionando.

**6. Sensor virtual** (fora do Docker, com ambiente virtual):

```bash
cd virtual_sensors
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
python virtual_sensor.py --modo normal          # ou --modo calor para disparar o alerta de 30 °C
```

### Roteiro rápido de verificação

1. `python virtual_sensor.py --modo calor` → o dashboard de clima sobe e o alerta chega no WhatsApp.
2. No WhatsApp: `/temperatura` → resposta imediata, sem IA.
3. "Tá quente aí?" → resposta do agente com o valor real do sensor.
4. "Me manda o dashboard do clima" → imagem.
5. `docker compose stop llm_agent` e mande uma mensagem livre → aviso de IA indisponível + lista de comandos.

---

## 5. Atendimento aos requisitos do projeto

| Requisito | Onde está |
|---|---|
| Sensor publicando temperatura/umidade com cenário de simulação | `virtual_sensors/` (modos `normal` e `calor`, LWT para falha) |
| Dashboard no HA com gráficos, indicadores e controles | `homeassistant-config/dashboards/` (clima e inversores) |
| Automação fixa (sem LLM): ≥ 30 °C gera alerta no WhatsApp | `homeassistant-config/automations.yaml` → `casa/alertas/temperatura` → bridge |
| Bot WhatsApp integrado ao HA via MQTT | `whatsapp_bridge/` |
| Agente LLM com no mínimo 3 ferramentas | `llm_agent/` (16 ferramentas) |
| Camada de segurança | [Seção 6](#6-segurança-e-boas-práticas) |
| Desafio de criatividade (pelo menos 1) | [Seção 7](#7-desafios-de-criatividade) |
| Repositório com instruções e README | este arquivo e os READMEs de cada módulo |
| Configuração do HA exportada | `homeassistant-config/` |
| Uso responsável de IA | [Seção 11](#11-uso-responsável-de-ia) |

Ferramentas pedidas no enunciado e suas equivalentes: `ler_sensor`, `consultar_historico`, `controlar_dispositivo`,
`criar_alerta` e `listar_dispositivos` existem com os mesmos nomes. As demais (`listar_alertas`, `remover_alerta`,
`listar_todo`, `adicionar_todo`, `concluir_todo`, `criar_lista_todo`, `consultar_agenda`, `resumo_solar` e as três de
imagem) são extensões do projeto.

---

## 6. Segurança e boas práticas

| Medida exigida | Implementação |
|---|---|
| **Números autorizados** | `ALLOWED_NUMBERS` no bridge. Mensagens de outros números são ignoradas e registradas com status `unauthorized`. |
| **Allowlist de ações** | O agente só executa ferramentas registradas em código; argumentos inesperados são ignorados. Atuadores e tópicos MQTT só existem se declarados em `config/devices.json`: **o agente nunca publica em tópicos arbitrários**. |
| **Confirmação** | Dispositivos com `requires_confirmation: true` respondem "Confirma ligar bomba por 10 min? Responda SIM". Qualquer outra resposta cancela; a confirmação expira em 120 s. A confirmação é tratada pelo agente, sem passar pelo modelo. |
| **Limites** | `max_on_seconds` por dispositivo, com desligamento automático persistido (sobrevive a reinício). Limite de 6 mensagens/minuto por número, no máximo 6 chamadas de ferramenta por pedido e prazo total de 50 s. |
| **Log de auditoria** | `whatsapp_bridge/logs/audit.jsonl`: quem pediu, texto original, motor (`fallback`/`llm`), o que foi entendido, ações executadas e status. Notificações automáticas em `notifications.jsonl`. O agente registra cada ferramenta chamada com o mesmo `request_id`. |
| **Fallback** | Automações do HA independem do bot e do agente. Falha do LLM → `bot/erro` → aviso + comandos fixos. Comandos fixos funcionam sem agente. `/ativar` e `/desativar` controlam o bot por número. |

Outras decisões de segurança:

- **Segredos fora do repositório.** Tokens e senhas ficam em `.env` (ignorados pelo Git); só os `.env.example`, sem valores, são versionados.
  A sessão do WhatsApp (`auth_info_baileys/`), os logs de auditoria e o estado em runtime também são ignorados.
- **Imagens nunca vão para logs.** O base64 das imagens não aparece em logs do agente nem do bridge (só `request_id`, tamanho em KB e status). Uma imagem inválida degrada para texto.
- **Saídas das ferramentas truncadas e sempre em JSON** (`ok: bool`), com timeouts curtos para HA (8 s) e Ollama (20 s).
- **Sem alucinação de ações.** Se o modelo pedir uma ferramenta que não existe, recebe erro estruturado e nada é executado.

> **Atenção:** o `mosquitto.conf` do repositório usa `allow_anonymous true`, adequado a uma rede local de laboratório.

---

## 7. Desafios de criatividade

1. **Envio de imagem pelo WhatsApp.** O agente desenha com matplotlib/Pillow o dashboard dos inversores solares, o
   dashboard de clima e um calendário mensal, e os envia como foto (PNG; se passar de 700 KB, reduz a paleta ou cai
   para JPEG). O bridge decodifica o base64, valida o formato e envia; se a imagem for inválida, entrega só o texto.
2. **Integração extra.** Previsão do tempo (Open-Meteo via HA), agenda (Google Calendar via HA), lista de tarefas
   (To-do do HA) e produção de dois inversores solares (Solarman e Sungrow), com fechamento diário automático.

---

## 8. Decisões de projeto

- **Fallback-first.** O sistema precisa continuar útil sem o LLM. Por isso os comandos fixos vivem na ponte, as regras críticas no HA e o agente é um serviço opcional.
- **Modelo `qwen2.5:3b` em CPU.** A máquina tem cerca de 14 GiB de RAM e nenhuma GPU. Um 3B ocupa ~2 GB e responde em poucos segundos; modelos de 7-8B (como o Hermes sugerido) ficariam lentos demais. O enunciado aceita Qwen como alternativa com *tool calling*.
- **Contexto de 2048 tokens.** Para caber, o agente oferece só um subconjunto de ferramentas por mensagem (escolhido por palavras-chave da intenção), com descrições curtas, resultados truncados e histórico de 2 turnos.
- **Robustez com modelo pequeno.** Chamadas de ferramenta que o modelo escreve como texto (`<tool_call>{...}</tool_call>` ou JSON solto) são reconhecidas; na última rodada as ferramentas são retiradas para forçar uma resposta.
- **Baileys em vez de whatsapp-web.js.** Fala direto com o protocolo do WhatsApp, sem navegador headless: consome menos memória e reconecta melhor. Continua sendo uma biblioteca não oficial.
- **MQTT para eventos, REST para consultas.** Alertas e telemetria viajam por MQTT (push, mensagens retidas); leituras sob demanda e histórico usam a API REST do HA, sem automações "espelho".
- **Prazos encadeados.** Ollama 20 s por chamada < agente 50 s por pedido < bridge 60 s. Assim o bridge só aciona o fallback depois de o agente já ter desistido, e nunca há resposta duplicada.

---

## 9. Testes

```bash
# whatsapp_bridge (Node 20+)
cd whatsapp_bridge && npm ci && npm test        # 32 testes

# llm_agent (Python 3.12)
cd llm_agent && pip install -r requirements-dev.txt && pytest   # 60 testes
```

Os testes usam servidores falsos de Home Assistant e Ollama e cobrem: o laço de *tool calling*, chamadas escritas como
texto, falhas do Ollama (fora do ar, HTTP 500, timeout, resposta vazia), limites de taxa e de ferramentas, confirmação,
envio de imagens (sem vazar base64 nos logs) e todas as ferramentas. Também foi feito um teste ponta a ponta com a
ponte real, o agente real e um broker MQTT em memória (texto, imagem e fallback por `bot/erro`).

O que **não** é coberto por testes automatizados: o comportamento do modelo `qwen2.5:3b` real (a escolha de ferramentas
varia com o texto), a conexão real com o WhatsApp e a renderização dos dashboards do HA.

---

## 10. Uso responsável de IA

Partes deste projeto foram desenvolvidas com o apoio de um assistente de código (Claude, da Anthropic), utilizado como ferramenta de suporte na estruturação da arquitetura modular via MQTT, na implementação do `whatsapp_bridge` e do `llm_agent`, bem como na elaboração dos testes automatizados. Todo o código gerado foi revisado, adaptado às entidades e regras específicas do ambiente e validado manualmente pela autora para garantir conformidade funcional e segurança operacional.

---
