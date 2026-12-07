import { randomUUID } from 'crypto';
import mqtt from 'mqtt';
import { config } from './src/config.js';
import { TOPICS } from './src/topics.js';
import { createAuditLog } from './src/audit/auditLog.js';
import { createAccessStore } from './src/access/accessStore.js';
import { MqttCache } from './src/mqtt/cache.js';
import { HaClient } from './src/ha/client.js';
import { createWhatsAppClient } from './src/whatsapp/client.js';
import {
  decodeImage,
  formatOutboundMessage,
  isAlertTopic,
  parseAgentReply,
  parseJson,
  redactForLog,
} from './src/outbound/formatter.js';
import { COMMANDS, matchCommand, runCommand } from './src/commands/index.js';
import { createLlmGuard } from './src/fallback/llmGuard.js';
import { buildFallbackMessage } from './src/fallback/messages.js';
import { clip } from './src/utils/format.js';

// ---------------------------------------------------------------------------
// Serviços
// ---------------------------------------------------------------------------
const { topicIn: TOPIC_IN, topicOut: TOPIC_OUT, topicError: TOPIC_ERROR } = config.mqtt;

const audit = createAuditLog({ dir: config.audit.dir });
const access = createAccessStore({ file: config.access.file });
const cache = new MqttCache();
const ha = new HaClient(config.ha);

let mqttConnected = false;

const llmGuard = createLlmGuard({
  enabled: config.llm.fallbackEnabled,
  timeoutMs: config.llm.timeoutMs,
  onFailure: handleLlmFailure,
});

const wa = createWhatsAppClient({
  authDir: config.whatsapp.authDir,
  pairingNumber: config.whatsapp.pairingNumber,
  allowedNumbers: config.whatsapp.allowedNumbers,
  debug: config.whatsapp.debug,
  onMessage: handleWhatsAppMessage,
  onUnauthorized: handleUnauthorized,
});

const runtime = {
  startedAt: Date.now(),
  isWhatsAppReady: () => wa.isReady(),
  queueSize: () => wa.queueSize(),
  isMqttConnected: () => mqttConnected,
  mqttUrl: config.mqtt.url.replace(/\/\/[^@/]*@/, '//***@'),
  llmStatus: () => llmGuard.status(),
};

// ---------------------------------------------------------------------------
// Envio ao WhatsApp (nunca lança)
// ---------------------------------------------------------------------------
async function deliver(phone, text, meta = {}) {
  try {
    return await wa.send(phone, text, meta);
  } catch (err) {
    console.error('Erro ao enviar mensagem ao WhatsApp:', err);
    return { status: 'failed', error: err.message };
  }
}

// ---------------------------------------------------------------------------
// WhatsApp -> (comando fixo | MQTT/LLM)
// ---------------------------------------------------------------------------
function handleUnauthorized({ phone, text }) {
  return audit.logInteraction({
    event: 'interaction',
    request_id: randomUUID(),
    from: phone,
    raw_text: clip(text, 200),
    engine: 'fallback',
    understood: 'desconhecido',
    actions_executed: [],
    status: 'unauthorized',
    response_summary: 'ignorado: número não autorizado',
    sent_at: null,
  });
}

async function handleWhatsAppMessage({ phone, remoteJid, text }) {
  const requestId = randomUUID();
  const base = {
    request_id: requestId,
    timestamp: new Date().toISOString(),
    from: phone,
    raw_text: text,
  };

  const match = matchCommand(text);

  // Número desativado: só o /ativar passa; todo o resto é ignorado em silêncio
  if (access.isDisabled(phone)) {
    if (match?.command.name === 'ativar') {
      await answerWithFixedCommand(match, base);
    } else {
      await audit.logInteraction({
        event: 'interaction',
        request_id: requestId,
        timestamp: base.timestamp,
        from: phone,
        raw_text: null, // quem desativou o bot não tem o conteúdo das mensagens gravado
        engine: 'fallback',
        understood: 'desconhecido',
        actions_executed: [],
        status: 'ignored_disabled',
        response_summary: 'ignorado: bot desativado para este número (/ativar reativa)',
        sent_at: null,
      });
    }
    return;
  }

  if (match) {
    await answerWithFixedCommand(match, base);
  } else {
    await forwardToAgent(base, remoteJid);
  }
}

/** Comando fixo: resolvido localmente (cache MQTT / API do HA), sem LLM */
async function answerWithFixedCommand(match, base) {
  const result = await runCommand(match, {
    phone: base.from,
    rawText: base.raw_text,
    requestId: base.request_id,
    config,
    ha,
    cache,
    runtime,
    access,
  });

  const delivery = await deliver(base.from, result.text, {
    topic: `comando:${match.command.name}`,
    onFlushed: (flushed) =>
      audit.logInteraction({
        event: 'delivery',
        request_id: base.request_id,
        from: base.from,
        status: flushed.status === 'sent' ? 'ok' : 'error',
        sent_at: flushed.sentAt ?? null,
      }),
  });

  const failed = result.status === 'error' || delivery.status === 'failed';
  await audit.logInteraction({
    event: 'interaction',
    ...base,
    engine: 'fallback',
    understood: result.understood,
    actions_executed: [...result.actions, `whatsapp_reply:${delivery.status}`],
    status: failed ? 'error' : 'ok',
    response_summary: clip(result.text),
    sent_at: delivery.sentAt ?? null,
    ...(result.error || delivery.error ? { error: result.error || delivery.error } : {}),
  });
}

/** Mensagem que não é comando fixo: segue para o agente LLM (TOPIC_IN) */
async function forwardToAgent(base, remoteJid) {
  const item = { requestId: base.request_id, phone: base.from, rawText: base.raw_text };

  if (!mqttConnected) {
    await llmGuard.reportFailure(item, 'broker MQTT indisponível');
    return;
  }

  const payload = {
    request_id: base.request_id,
    timestamp: base.timestamp,
    from: base.from,
    jid: remoteJid,
    text: base.raw_text,
  };

  llmGuard.track(item); // o agente pode responder antes do publish() retornar
  try {
    await new Promise((resolve, reject) => {
      mqttClient.publish(TOPIC_IN, JSON.stringify(payload), (err) => (err ? reject(err) : resolve()));
    });
  } catch (err) {
    llmGuard.cancel(base.request_id);
    console.error('Erro ao publicar no MQTT:', err);
    await llmGuard.reportFailure(item, `falha ao publicar no MQTT: ${err.message}`);
    return;
  }

  console.log(`[WhatsApp -> MQTT] (${TOPIC_IN}) de ${base.from}: "${base.raw_text}"`);

  await audit.logInteraction({
    event: 'interaction',
    ...base,
    engine: 'llm',
    understood: 'desconhecido',
    actions_executed: [`mqtt_publish:${TOPIC_IN}`],
    status: 'ok',
    response_summary: `encaminhado ao agente LLM (resposta esperada em ${TOPIC_OUT})`,
    sent_at: null,
  });
}

/** A LLM falhou (timeout, erro reportado ou MQTT fora): avisa e anexa os comandos fixos */
async function handleLlmFailure(item, reason) {
  const text = buildFallbackMessage(COMMANDS, reason);
  const delivery = await deliver(item.phone, text, {
    topic: 'llm_fallback',
    onFlushed: (flushed) =>
      audit.logInteraction({
        event: 'delivery',
        request_id: item.requestId,
        from: item.phone,
        status: flushed.status === 'sent' ? 'ok' : 'error',
        sent_at: flushed.sentAt ?? null,
      }),
  });

  console.warn(`[LLM-FALLBACK] ${item.phone}: ${reason}`);

  await audit.logInteraction({
    event: 'response',
    request_id: item.requestId,
    from: item.phone,
    raw_text: item.rawText,
    engine: 'fallback',
    understood: 'desconhecido',
    actions_executed: [`llm_failure:${reason}`, `whatsapp_reply:${delivery.status}`],
    status: 'llm_fallback',
    response_summary: clip(text),
    sent_at: delivery.sentAt ?? null,
  });
}

// ---------------------------------------------------------------------------
// MQTT
// ---------------------------------------------------------------------------
const mqttClient = mqtt.connect(config.mqtt.url, {
  username: config.mqtt.username,
  password: config.mqtt.password,
  reconnectPeriod: 5000,
});

const SUBSCRIPTIONS = [
  // Saída para o WhatsApp
  TOPIC_OUT,
  TOPIC_ERROR,
  TOPICS.solarClose,
  TOPICS.reminders,
  TOPICS.alertsWildcard,
  // Somente cache (consultados pelos comandos fixos)
  TOPICS.externalTelemetry,
  TOPICS.externalStatus,
  TOPICS.internalStatus,
  TOPICS.events,
];

mqttClient.on('connect', () => {
  mqttConnected = true;
  console.log('Conectado ao broker MQTT:', runtime.mqttUrl);
  mqttClient.subscribe(SUBSCRIPTIONS, (err) => {
    if (err) {
      console.error('Erro ao assinar tópicos MQTT:', err);
    } else {
      console.log('Assinado nos tópicos:', SUBSCRIPTIONS.join(', '));
    }
  });
});

mqttClient.on('close', () => {
  mqttConnected = false;
});

mqttClient.on('offline', () => {
  mqttConnected = false;
});

mqttClient.on('error', (err) => {
  console.error('Erro no cliente MQTT:', err.message);
});

mqttClient.on('message', async (topic, payload, packet) => {
  try {
    const raw = payload.toString();
    if (!raw) return;

    if (topic === TOPIC_ERROR) {
      handleAgentError(raw);
      return;
    }

    // Tudo que não é saída direta do bot vai para o cache (retidos chegam ao assinar)
    if (topic !== TOPIC_OUT) cache.set(topic, payload, { retain: packet?.retain });

    const isPush =
      topic === TOPIC_OUT || topic === TOPICS.solarClose || topic === TOPICS.reminders || isAlertTopic(topic);
    if (!isPush) return;

    // Alertas retidos reentregues ao assinar só atualizam o cache; não viram mensagem
    if (isAlertTopic(topic) && packet?.retain) return;

    console.log(`[MQTT] mensagem em ${topic}: ${redactForLog(raw)}`);

    const { phone, text, requestId } = formatOutboundMessage(topic, raw, {
      allowedNumbers: config.whatsapp.allowedNumbers,
    });
    const agentReply = topic === TOPIC_OUT ? parseAgentReply(raw) : null;
    const hasImage = Boolean(agentReply?.imageBase64);
    if (!phone || (!text && !hasImage)) {
      console.warn(`[MQTT] ignorada em ${topic}: sem "phone" ou sem texto (phone="${phone}")`);
      return;
    }

    if (topic === TOPIC_OUT) {
      await handleAgentReply({ topic, phone, text, requestId, agentReply });
    } else {
      await sendNotification({ topic, phone, text });
    }
  } catch (err) {
    console.error('Erro ao encaminhar mensagem MQTT para WhatsApp:', err);
  }
});

/** Push automático (alertas, lembretes, fechamento solar): vai para notifications.jsonl */
async function sendNotification({ topic, phone, text }) {
  if (config.access.muteNotifications && access.isDisabled(phone)) {
    await audit.logNotification({ topic, phone, delivery_status: 'suppressed' });
    return;
  }

  const delivery = await deliver(phone, text, {
    topic,
    onFlushed: (flushed) =>
      audit.logNotification({ topic, phone, delivery_status: flushed.status === 'sent' ? 'sent' : 'failed' }),
  });
  await audit.logNotification({ topic, phone, delivery_status: delivery.status });
}

/** Resposta do agente LLM em TOPIC_OUT: fecha o pedido pendente e audita como interação */
async function handleAgentReply({ topic, phone: formattedPhone, text, requestId, agentReply }) {
  // O contrato de bot/saida não exige "phone": sem ele, usa o telefone do pedido pendente (request_id)
  const known = requestId ? llmGuard.lookup({ requestId }) : null;
  const phone = agentReply.phoneExplicit ? formattedPhone : known?.phone || formattedPhone;
  const pending = llmGuard.resolve({ phone, requestId });

  // Imagem inválida/ausente → cai para texto apenas (nunca loga o conteúdo em Base64)
  let image = null;
  if (agentReply.imageBase64) {
    image = decodeImage(agentReply.imageBase64);
    if (!image) {
      console.warn(`[MQTT] image_base64 inválida em ${topic} (request_id=${requestId ?? '-'}); enviando só o texto.`);
    }
  }
  if (!text && !image) {
    console.warn(`[MQTT] resposta sem texto utilizável em ${topic} (request_id=${requestId ?? '-'}); ignorada.`);
    return;
  }

  const delivery = await deliver(phone, text, {
    topic,
    image,
    onFlushed: (flushed) => {
      if (pending) {
        audit.logInteraction({
          event: 'delivery',
          request_id: pending.requestId,
          from: phone,
          status: flushed.status === 'sent' ? 'ok' : 'error',
          sent_at: flushed.sentAt ?? null,
        });
      } else {
        audit.logNotification({ topic, phone, delivery_status: flushed.status === 'sent' ? 'sent' : 'failed' });
      }
    },
  });

  if (!pending) {
    // Mensagem enviada ao bot sem um pedido do WhatsApp por trás (ex.: teste manual no broker)
    await audit.logNotification({ topic, phone, delivery_status: delivery.status });
    return;
  }

  await audit.logInteraction({
    event: 'response',
    request_id: pending.requestId,
    from: phone,
    raw_text: pending.rawText,
    engine: 'llm',
    understood: 'interpretado pelo agente LLM',
    actions_executed: [
      `mqtt_subscribe:${topic}`,
      ...(agentReply.mode ? [`agent_mode:${agentReply.mode}`] : []),
      ...(image ? [`whatsapp_image:${Math.round(image.buffer.length / 1024)}KB`] : []),
      `whatsapp_reply:${delivery.status}`,
    ],
    status: delivery.status === 'failed' ? 'error' : 'ok',
    response_summary: clip(text || '[imagem]'),
    sent_at: delivery.sentAt ?? null,
    ...(delivery.error ? { error: delivery.error } : {}),
  });
}

/** O agente avisa que falhou: {"request_id": "...", "phone": "...", "erro": "..."} */
function handleAgentError(raw) {
  const data = parseJson(raw) ?? {};
  const phone = String(data.phone || data.to || config.whatsapp.allowedNumbers[0] || '').replace(/\D/g, '');
  const reason = data.erro || data.error || data.motivo || 'erro reportado pelo agente';

  const item = llmGuard.failPending({ requestId: data.request_id, phone }, String(reason));
  if (!item) {
    console.warn(`[LLM-GUARD] erro recebido em ${TOPIC_ERROR} sem pedido pendente correspondente.`);
  }
}

// ---------------------------------------------------------------------------
// Encerramento limpo e início
// ---------------------------------------------------------------------------
async function shutdown(signal) {
  console.log(`\nRecebido ${signal}, encerrando...`);
  try {
    await audit.flush();
    await access.flush();
    mqttClient.end(true);
  } finally {
    process.exit(0);
  }
}
process.on('SIGINT', () => shutdown('SIGINT'));
process.on('SIGTERM', () => shutdown('SIGTERM'));

console.log(
  ha.configured
    ? `Home Assistant: ${config.ha.url}`
    : 'Home Assistant NÃO configurado (HA_URL/HA_TOKEN ausentes): comandos que dependem da API vão avisar o erro.'
);
console.log(`Auditoria em: ${config.audit.dir}`);
console.log(`Números desativados (${access.list().length}) em: ${config.access.file}`);

wa.start();
