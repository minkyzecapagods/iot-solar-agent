import { TOPICS } from '../topics.js';
import { ageText, formatClock, formatDateBr, todayIso } from '../utils/format.js';

const CALENDAR_LABELS = {
  birthdays: 'Aniversários',
  holidays_in_brazil: 'Feriados',
};

function calendarLabel(value) {
  if (!value) return '';
  const id = String(value).replace(/^calendar\./, '');
  return CALENDAR_LABELS[id] ?? id;
}

function fromCache(json) {
  return json.eventos.map((e) => ({
    calendario: e.calendario,
    titulo: e.titulo || '(sem título)',
    inicio: e.inicio,
    fim: e.fim,
  }));
}

function fromHa(events) {
  return events.map((e) => ({
    calendario: e.calendar,
    titulo: e.summary || '(sem título)',
    inicio: e.start,
    fim: e.end,
  }));
}

function sortKey(event) {
  const clock = formatClock(event.inicio);
  return clock === null ? '00:00' : clock; // dia inteiro vem primeiro
}

function eventLine(event) {
  const start = formatClock(event.inicio);
  const end = formatClock(event.fim);
  const when = start === null ? 'Dia inteiro' : end ? `${start}–${end}` : start;
  const cal = calendarLabel(event.calendario);
  return `• ${when} — ${event.titulo}${cal ? ` _(${cal})_` : ''}`;
}

async function loadEventsFromHa(ctx, today) {
  const { events, failed } = await ctx.ha.getCalendarEvents(
    ctx.config.ha.calendars,
    `${today} 00:00:00`,
    `${today} 23:59:59`
  );
  return { events: fromHa(events), failed };
}

export const hoje = {
  name: 'hoje',
  aliases: ['agenda', 'eventos', 'lembretes', 'compromissos'],
  usage: '/hoje [atualizar]',
  description: 'eventos de hoje e o último lembrete recebido',
  argPattern: /^(atualizar|ao vivo|agora|api)$/,
  async run(ctx) {
    const forceLive = ['atualizar', 'ao vivo', 'agora', 'api'].includes(ctx.args);
    const today = todayIso(ctx.config.timezone);

    const entry = ctx.cache.get(TOPICS.events);
    const cached = entry?.json;
    const cacheUsable = Boolean(cached && cached.data === today && Array.isArray(cached.eventos));

    let events;
    let source;
    let failedCalendars = [];

    if (cacheUsable && !forceLive) {
      events = fromCache(cached);
      source = `cache MQTT, ${ageText(entry.receivedAt)}`;
    } else {
      try {
        const live = await loadEventsFromHa(ctx, today);
        events = live.events;
        failedCalendars = live.failed;
        source = 'Home Assistant (ao vivo)';
      } catch (err) {
        if (cacheUsable) {
          events = fromCache(cached);
          source = `cache MQTT, ${ageText(entry.receivedAt)} — HA indisponível: ${err.message}`;
        } else {
          const stale = cached?.data ? ` (o cache MQTT é do dia ${formatDateBr(cached.data)})` : '';
          throw new Error(`${err.message}${stale}`);
        }
      }
    }

    events.sort((a, b) => sortKey(a).localeCompare(sortKey(b)));

    const lines = [`📅 *Hoje — ${formatDateBr(today)}*`];
    if (events.length === 0) {
      lines.push('Nenhum evento para hoje.');
    } else {
      lines.push(`${events.length} evento${events.length > 1 ? 's' : ''}:`);
      lines.push(...events.map(eventLine));
    }
    lines.push(`_Fonte: ${source}_`);
    if (failedCalendars.length > 0) {
      lines.push(`⚠️ Falhou em ${failedCalendars.length} calendário(s): ${failedCalendars.map((f) => calendarLabel(f.entity)).join(', ')}`);
    }

    // Último lembrete (o "SKIP" nunca entra no cache)
    const reminderEntry = ctx.cache.get(TOPICS.reminders);
    lines.push('');
    if (reminderEntry?.json) {
      const r = reminderEntry.json;
      const start = formatClock(r.inicio) ?? r.inicio ?? '';
      const cal = calendarLabel(r.calendario);
      lines.push(
        `🔔 *Último lembrete:* ${r.titulo || 'Evento'}${cal ? ` _(${cal})_` : ''}${start ? ` — início ${start}` : ''} · avisado ${ageText(reminderEntry.receivedAt)}`
      );
    } else {
      lines.push('🔔 Nenhum lembrete recebido desde que o bot iniciou.');
    }

    return lines.join('\n');
  },
};
