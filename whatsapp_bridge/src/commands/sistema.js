import { TOPICS } from '../topics.js';
import { ageText, formatDuration } from '../utils/format.js';
import { renderCommandList } from './render.js';

const LLM_LABELS = {
  online: '✅ online',
  fallback: '⚠️ em fallback (última chamada falhou)',
  desconhecido: '❓ sem dados ainda',
  desativado: '⏸️ fallback por timeout desativado',
};

export const ajuda = {
  name: 'ajuda',
  aliases: ['help', 'comandos', 'menu', 'start'],
  usage: '/ajuda',
  description: 'lista os comandos fixos',
  async run(ctx) {
    return renderCommandList(ctx.commands);
  },
};

export const status = {
  name: 'status',
  aliases: ['diagnostico', 'saude'],
  usage: '/status',
  description: 'saúde da ponte, MQTT, Home Assistant e IA',
  async run(ctx) {
    const rt = ctx.runtime;

    let haLine;
    try {
      const ms = await ctx.ha.ping();
      haLine = `✅ API ok (${ms} ms)`;
    } catch (err) {
      haLine = `❌ ${err.message}`;
    }

    const cacheLine = (label, topic) => {
      const entry = ctx.cache.get(topic);
      return `• ${label}: ${entry ? ageText(entry.receivedAt) : 'sem dados'}`;
    };

    return [
      '🩺 *Status do bot*',
      `WhatsApp: ${rt.isWhatsAppReady() ? '✅ conectado' : '❌ desconectado'} (fila: ${rt.queueSize()})`,
      `MQTT: ${rt.isMqttConnected() ? '✅ conectado' : '❌ desconectado'} (${rt.mqttUrl})`,
      `Home Assistant: ${haLine}`,
      `IA (LLM): ${LLM_LABELS[rt.llmStatus()] ?? rt.llmStatus()}`,
      '',
      '*Cache MQTT*',
      cacheLine('Clima externo', TOPICS.externalTelemetry),
      cacheLine('Agenda do dia', TOPICS.events),
      cacheLine('Último lembrete', TOPICS.reminders),
      '',
      `Uptime: ${formatDuration(Date.now() - rt.startedAt)}`,
    ].join('\n');
  },
};
