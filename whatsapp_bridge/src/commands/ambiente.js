import { TOPICS } from '../topics.js';
import { ageText, formatNumber, toNumber } from '../utils/format.js';

function pick(obj, keys) {
  for (const key of keys) {
    if (obj && obj[key] !== undefined && obj[key] !== null) return obj[key];
  }
  return undefined;
}

function statusNote(ctx, topic, label) {
  const entry = ctx.cache.get(topic);
  const value = String(entry?.json?.status ?? entry?.raw ?? '').trim().toLowerCase();
  return value === 'offline' ? `⚠️ ${label} reportando *offline* (MQTT)` : null;
}

/** Linha "🌡️ Temperatura: 27,4 °C" tratando entidade ausente e unavailable/unknown */
function readingLine({ icon, label, state, unit, entityId, digits }) {
  if (state === null || state === undefined) {
    return `${icon} ${label}: entidade não encontrada no HA (${entityId})`;
  }
  const n = toNumber(state);
  if (n === null) return `${icon} ${label}: indisponível (estado: ${state})`;
  return `${icon} ${label}: ${formatNumber(n, digits)} ${unit}`;
}

// Descoberta do sensor de umidade interna (só roda se HA_ENTITY_INTERNAL_HUMIDITY estiver vazio)
let humidityLookup = { id: null, checkedAt: 0 };
const LOOKUP_TTL_MS = 10 * 60 * 1000;

async function resolveInternalHumidityId(ctx) {
  const configured = ctx.config.ha.entities.internalHumidity;
  if (configured) return configured;

  if (Date.now() - humidityLookup.checkedAt < LOOKUP_TTL_MS) return humidityLookup.id;

  const states = await ctx.ha.getStates();
  const found = states.find(
    (s) =>
      s.entity_id.startsWith('sensor.') &&
      (s.attributes?.device_class === 'humidity' || /umidade|humidity/i.test(s.entity_id)) &&
      /virtual|ambiente|interno|indoor/i.test(s.entity_id)
  );
  humidityLookup = { id: found?.entity_id ?? null, checkedAt: Date.now() };
  return humidityLookup.id;
}

export function resetHumidityLookup() {
  humidityLookup = { id: null, checkedAt: 0 };
}

async function readInternal(ctx) {
  const entities = ctx.config.ha.entities;
  const lines = ['🏠 *Ambiente interno*'];

  try {
    const temp = await ctx.ha.getState(entities.internalTemp);
    lines.push(
      readingLine({
        icon: '🌡️',
        label: 'Temperatura',
        state: temp ? temp.state : null,
        unit: temp?.attributes?.unit_of_measurement || '°C',
        entityId: entities.internalTemp,
        digits: 1,
      })
    );

    const humidityId = await resolveInternalHumidityId(ctx);
    if (!humidityId) {
      lines.push('💧 Umidade: sensor interno não configurado (defina HA_ENTITY_INTERNAL_HUMIDITY no .env)');
    } else {
      const hum = await ctx.ha.getState(humidityId);
      lines.push(
        readingLine({
          icon: '💧',
          label: 'Umidade',
          state: hum ? hum.state : null,
          unit: hum?.attributes?.unit_of_measurement || '%',
          entityId: humidityId,
          digits: 0,
        })
      );
    }
  } catch (err) {
    lines.push(`❌ Não consegui consultar o Home Assistant: ${err.message}`);
  }

  const note = statusNote(ctx, TOPICS.internalStatus, 'Sensor interno');
  if (note) lines.push(note);
  return lines.join('\n');
}

async function readExternal(ctx) {
  const weatherEntity = ctx.config.ha.entities.externalWeather;
  const lines = ['🌤️ *Ambiente externo*'];

  let temp = null;
  let hum = null;
  let unit = '°C';
  let source = '';
  let failure = null;

  // 1) Último payload retido do MQTT
  const entry = ctx.cache.get(TOPICS.externalTelemetry);
  if (entry?.json) {
    temp = toNumber(pick(entry.json, ['temperatura', 'temperature', 'temp', 'temp_c']));
    hum = toNumber(pick(entry.json, ['umidade', 'humidity', 'hum']));
    if (temp !== null || hum !== null) source = `MQTT, ${ageText(entry.receivedAt)}`;
  }

  // 2) Respaldo: weather.home via API do HA
  if (temp === null && hum === null) {
    try {
      const weather = await ctx.ha.getState(weatherEntity);
      if (weather) {
        temp = toNumber(weather.attributes?.temperature);
        hum = toNumber(weather.attributes?.humidity);
        unit = weather.attributes?.temperature_unit || '°C';
        source = `Home Assistant (${weatherEntity})`;
      } else {
        failure = `entidade ${weatherEntity} não encontrada no HA`;
      }
    } catch (err) {
      failure = err.message;
    }
  }

  lines.push(temp === null ? '🌡️ Temperatura: indisponível' : `🌡️ Temperatura: ${formatNumber(temp, 1)} ${unit}`);
  lines.push(hum === null ? '💧 Umidade: indisponível' : `💧 Umidade: ${formatNumber(hum, 0)} %`);
  if (source) lines.push(`_Fonte: ${source}_`);
  if (failure) lines.push(`❌ ${failure}`);

  const note = statusNote(ctx, TOPICS.externalStatus, 'Sensor externo');
  if (note) lines.push(note);
  return lines.join('\n');
}

const SCOPES = {
  interna: 'interna',
  interno: 'interna',
  dentro: 'interna',
  externa: 'externa',
  externo: 'externa',
  fora: 'externa',
  ambas: 'ambas',
  todas: 'ambas',
  '': 'ambas',
};

export const temperatura = {
  name: 'temperatura',
  aliases: ['temp', 'umidade', 'clima', 'temperatura e umidade'],
  usage: '/temperatura [interna|externa]',
  description: 'temperatura e umidade (interna e externa)',
  argPattern: /^(interna|interno|dentro|externa|externo|fora|ambas|todas)$/,
  async run(ctx) {
    const scope = SCOPES[ctx.args];
    if (!scope) return 'Uso: /temperatura [interna|externa]';

    const sections = [];
    if (scope === 'interna' || scope === 'ambas') sections.push(await readInternal(ctx));
    if (scope === 'externa' || scope === 'ambas') sections.push(await readExternal(ctx));
    return sections.join('\n\n');
  },
};
