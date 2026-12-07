import { datePart, formatClock, formatDateBr, formatNumber, nowClock, todayIso, toNumber } from '../utils/format.js';

const SYSTEMS = [
  { key: 'solarman', label: 'Solarman', yieldKey: 'solarmanYield', powerKey: 'solarmanPower', onKey: 'solarmanOn', offKey: 'solarmanOff' },
  { key: 'sungrow', label: 'Sungrow', yieldKey: 'sungrowYield', powerKey: 'sungrowPower', onKey: 'sungrowOn', offKey: 'sungrowOff' },
];

/** Energia em kWh; trata unidade Wh/MWh e estados unavailable/unknown/none */
function readEnergy(state) {
  if (!state) return { kwh: null, reason: 'entidade não encontrada no HA' };
  const n = toNumber(state.state);
  if (n === null) return { kwh: null, reason: `estado: ${state.state}` };
  const unit = String(state.attributes?.unit_of_measurement || 'kWh').toLowerCase();
  const factor = unit === 'wh' ? 0.001 : unit === 'mwh' ? 1000 : 1;
  return { kwh: n * factor, reason: null };
}

/** Potência instantânea (W ou kW) */
function readPower(state) {
  if (!state) return { watts: null, text: 'n/d', reason: 'entidade não encontrada no HA' };
  const n = toNumber(state.state);
  if (n === null) return { watts: null, text: 'indisponível', reason: `estado: ${state.state}` };
  const unit = String(state.attributes?.unit_of_measurement || 'W').toLowerCase();
  const watts = unit === 'kw' ? n * 1000 : unit === 'mw' ? n * 1e6 : n;
  const text = watts >= 1000 ? `${formatNumber(watts / 1000, 2)} kW` : `${formatNumber(watts, 0)} W`;
  return { watts, text, reason: null };
}

function sumLines(systems, today, clock) {
  const available = systems.filter((s) => s.energy.kwh !== null);
  const lines = [`☀️ *Produção solar de hoje* (${formatDateBr(today)}, até ${clock})`];

  if (available.length === 0) {
    lines.push('Total indisponível: nenhum inversor retornou dados.');
  } else {
    const total = available.reduce((acc, s) => acc + s.energy.kwh, 0);
    lines.push(`Total: *${formatNumber(Math.round(total * 100) / 100, 2)} kWh*`);
  }

  for (const s of systems) {
    lines.push(
      s.energy.kwh === null
        ? `• ${s.label}: indisponível (${s.energy.reason})`
        : `• ${s.label}: ${formatNumber(s.energy.kwh, 2)} kWh`
    );
  }

  const missing = systems.filter((s) => s.energy.kwh === null);
  if (missing.length > 0 && available.length > 0) {
    lines.push(`⚠️ Total parcial: ${missing.map((s) => s.label).join(' e ')} sem dados (offline/indisponível).`);
  }
  return lines;
}

export const producao = {
  name: 'producao',
  aliases: ['energia', 'energia hoje', 'producao solar', 'producao hoje'],
  usage: '/producao',
  description: 'energia solar produzida hoje (Solarman + Sungrow)',
  async run(ctx) {
    const entities = ctx.config.ha.entities;
    const today = todayIso(ctx.config.timezone);

    const systems = await Promise.all(
      SYSTEMS.map(async (sys) => ({
        ...sys,
        energy: readEnergy(await ctx.ha.getState(entities[sys.yieldKey])),
      }))
    );

    return sumLines(systems, today, nowClock(ctx.config.timezone)).join('\n');
  },
};

function pickDatetime(states, byId, entities, system, kind) {
  const explicitId = entities[kind === 'on' ? system.onKey : system.offKey];
  if (explicitId) return byId.get(explicitId) ?? null;

  const isOff = (id) => /desl|fim|fech|end|off|stop|parou/.test(id);
  const isOn = (id) => /lig|inic|start|on|comec/.test(id) && !isOff(id);

  return (
    states.find(
      (s) =>
        s.entity_id.startsWith('input_datetime.') &&
        s.entity_id.includes(system.key) &&
        (kind === 'off' ? isOff(s.entity_id) : isOn(s.entity_id))
    ) ?? null
  );
}

function stampText(state, today) {
  if (!state) return '—';
  const clock = formatClock(state.state);
  if (!clock) return '—';
  const day = datePart(state.state);
  if (day && day !== today) return `${clock} (${day.slice(8, 10)}/${day.slice(5, 7)})`;
  return clock;
}

export const solar = {
  name: 'solar',
  aliases: ['inversores'],
  usage: '/solar',
  description: 'resumo dos inversores: energia, potência e horários',
  async run(ctx) {
    const entities = ctx.config.ha.entities;
    const today = todayIso(ctx.config.timezone);

    const states = await ctx.ha.getStates();
    const byId = new Map(states.map((s) => [s.entity_id, s]));

    const systems = SYSTEMS.map((sys) => ({
      ...sys,
      energy: readEnergy(byId.get(entities[sys.yieldKey])),
      power: readPower(byId.get(entities[sys.powerKey])),
      on: pickDatetime(states, byId, entities, sys, 'on'),
      off: pickDatetime(states, byId, entities, sys, 'off'),
    }));

    const lines = sumLines(systems, today, nowClock(ctx.config.timezone));
    lines.push('', '*Detalhe por inversor*');

    for (const s of systems) {
      const mode =
        s.power.watts === null ? '❔ sem dados' : s.power.watts > 0 ? '🟢 gerando' : '⚫ parado';
      lines.push(
        `*${s.label}* — ${mode}`,
        `  ⚡ Potência agora: ${s.power.text}`,
        `  🕒 Ligou: ${stampText(s.on, today)} · Desligou: ${stampText(s.off, today)}`
      );
    }

    return lines.join('\n');
  },
};
