import { summarizeAlert } from '../outbound/formatter.js';
import { formatDateTimeShort } from '../utils/format.js';

export const alertas = {
  name: 'alertas',
  aliases: ['alerta'],
  usage: '/alertas [n]',
  description: 'últimos alertas recebidos (casa/alertas/#)',
  argPattern: /^\d{1,2}$/,
  async run(ctx) {
    let limit = 5;
    if (ctx.args) {
      limit = Number.parseInt(ctx.args, 10);
      if (!Number.isFinite(limit) || limit < 1 || limit > 20) return 'Uso: /alertas [1-20]';
    }

    const items = ctx.cache.alerts(limit);
    if (items.length === 0) {
      return '🚨 Nenhum alerta recebido desde que o bot iniciou (o histórico fica em memória).';
    }

    const lines = items.map(
      (entry) =>
        `• ${formatDateTimeShort(entry.receivedAt, ctx.config.timezone)} — ${summarizeAlert(entry.topic, entry.json, entry.raw)}`
    );
    return [`🚨 *Últimos ${items.length} alerta${items.length > 1 ? 's' : ''}*`, ...lines].join('\n');
  },
};
