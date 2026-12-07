  # whatsapp_bridge

Ponte entre o **WhatsApp** (Node.js + [Baileys](https://github.com/WhiskeySockets/Baileys)) e o **MQTT**. Autoriza
números, resolve **comandos fixos** sem IA, encaminha o restante ao [`llm_agent`](../llm_agent/), entrega
notificações automáticas do Home Assistant e registra tudo em um log de auditoria.

O bridge **não interpreta linguagem natural**. Se a IA falhar, o usuário continua com os comandos fixos.

## Fluxo

```
WhatsApp ──► número autorizado? ──não──► ignora (audit: unauthorized)
                  │ sim
                  ▼
        /ativar | /desativar ──► tratado aqui (idempotente)
                  │
          comando fixo (/temperatura, /solar...)? ──sim──► responde com cache MQTT ou API do HA
                  │ não
                  ▼
           publica em bot/entrada ──► llm_agent
                  │
   bot/saida ◄────┴──── bot/erro ou timeout ──► aviso "IA indisponível" + lista de comandos
```

Além disso, o bridge assina `casa/alertas/#`, `casa/solar/fechamento_dia`, `casa/agenda/lembretes` e os tópicos de
ambiente, e encaminha cada notificação ao WhatsApp.

## Comandos fixos (sem IA)

| Comando | Apelidos | O que faz |
|---|---|---|
| `/temperatura [interna\|externa]` | `temp`, `umidade`, `clima` | Temperatura e umidade (sensor interno via HA, externo via MQTT retido) |
| `/hoje [atualizar]` | `agenda`, `eventos`, `lembretes` | Eventos de hoje (cache MQTT ou consulta direta) e o último lembrete |
| `/solar` | `inversores` | Energia, potência instantânea e horários de ligar/desligar dos inversores |
| `/producao` | `energia` | Energia solar produzida hoje (soma dos dois inversores) |
| `/dispositivos [offline\|areas\|luzes\|sensores\|<domínio>]` | `devices` | Resumo dos dispositivos do HA, sem despejar centenas de entidades |
| `/alertas [n]` | `alerta` | Últimos alertas recebidos em `casa/alertas/#` |
| `/status` | `saude` | Saúde da ponte, MQTT, Home Assistant e IA |
| `/ajuda` | `comandos`, `menu` | Lista dos comandos |
| `/desativar` / `/ativar` | `pausar` / `retomar` | O bot ignora (ou volta a atender) o seu número. Idempotente e persistido |

Sensor `unavailable` ou `unknown` é informado como indisponível, nunca como `0`.

## Requisitos

- Node.js 20 ou superior
- Broker MQTT (Mosquitto) e Home Assistant com um token de acesso de longa duração
- Um número de WhatsApp. **Use um chip secundário:** o Baileys não é oficial e há risco de bloqueio.

## Configuração

```bash
cp .env.example .env
npm ci
npm start
```

No primeiro uso o terminal mostra um QR code (ou um código de pareamento, se `PAIRING_NUMBER` estiver definido).
A sessão fica em `auth_info_baileys/`.

Principais variáveis (todas documentadas em [`.env.example`](.env.example)):

| Variável | Para quê |
|---|---|
| `ALLOWED_NUMBERS` | Números autorizados (DDI+DDD+número, separados por vírgula). Os demais são ignorados. |
| `PAIRING_NUMBER` | Conta que será pareada |
| `MQTT_URL`, `MQTT_USERNAME`, `MQTT_PASSWORD` | Broker. Em Docker use `mqtt://mosquitto:1883` |
| `HA_URL`, `HA_TOKEN` | API REST do Home Assistant. Em Docker use `http://host.docker.internal:8123` |