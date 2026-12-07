import { isUnavailable, normalize } from '../utils/format.js';

const MAX_LINES = 30;

const DOMAIN_ALIASES = {
  luz: 'light',
  luzes: 'light',
  lampada: 'light',
  lampadas: 'light',
  interruptor: 'switch',
  interruptores: 'switch',
  tomada: 'switch',
  tomadas: 'switch',
  sensor: 'sensor',
  sensores: 'sensor',
  clima: 'climate',
  ventilador: 'fan',
  ventiladores: 'fan',
  camera: 'camera',
  cameras: 'camera',
  automacao: 'automation',
  automacoes: 'automation',
  calendario: 'calendar',
  calendarios: 'calendar',
  persiana: 'cover',
  persianas: 'cover',
};

const OFFLINE_WORDS = new Set(['offline', 'indisponiveis', 'indisponivel', 'unavailable']);

// Lista (entity_id, nome da área) montada no próprio HA via template
const AREA_TEMPLATE =
  '{% set ns = namespace(r=[]) %}' +
  '{% for s in states %}{% set a = area_name(s.entity_id) %}' +
  '{% if a %}{% set ns.r = ns.r + [[s.entity_id, a]] %}{% endif %}{% endfor %}' +
  '{{ ns.r | tojson }}';

const domainOf = (entityId) => entityId.split('.')[0];
const nameOf = (state) => state.attributes?.friendly_name || state.entity_id;

function stateText(state) {
  const unit = state.attributes?.unit_of_measurement;
  return unit && !isUnavailable(state.state) ? `${state.state} ${unit}` : String(state.state);
}

function capped(lines, total) {
  if (total <= MAX_LINES) return lines;
  return [...lines.slice(0, MAX_LINES), `… e mais ${total - MAX_LINES}`];
}

function summary(states) {
  const counts = new Map();
  let offline = 0;
  for (const s of states) {
    counts.set(domainOf(s.entity_id), (counts.get(domainOf(s.entity_id)) ?? 0) + 1);
    if (isUnavailable(s.state)) offline += 1;
  }
  const ordered = [...counts.entries()].sort((a, b) => b[1] - a[1]);
  const top = ordered.slice(0, 12);
  const others = ordered.slice(12).reduce((acc, [, n]) => acc + n, 0);

  const lines = [
    '🏠 *Dispositivos do Home Assistant*',
    `Total: ${states.length} entidades${offline ? ` — ⚠️ ${offline} indisponíveis` : ''}`,
    '',
    ...top.map(([domain, n]) => `• ${domain}: ${n}`),
  ];
  if (others > 0) lines.push(`• outros domínios: ${others}`);
  lines.push('', 'Filtros: /dispositivos offline · areas · luzes · sensores · <domínio>');
  return lines.join('\n');
}

function offlineList(states) {
  const items = states
    .filter((s) => isUnavailable(s.state))
    .sort((a, b) => a.entity_id.localeCompare(b.entity_id));
  if (items.length === 0) return '✅ Nenhuma entidade indisponível no momento.';
  const lines = items.map((s) => `• ${nameOf(s)} (${s.entity_id}) — ${s.state}`);
  return [`⚠️ *Entidades indisponíveis (${items.length})*`, ...capped(lines, items.length)].join('\n');
}

function domainList(states, domain) {
  const items = states
    .filter((s) => domainOf(s.entity_id) === domain)
    .sort((a, b) => nameOf(a).localeCompare(nameOf(b)));

  if (items.length === 0) {
    const known = [...new Set(states.map((s) => domainOf(s.entity_id)))].sort().join(', ');
    return `Nenhuma entidade do domínio "${domain}". Domínios existentes: ${known}.`;
  }
  const lines = items.map((s) => `• ${nameOf(s)} — ${stateText(s)}`);
  return [`📋 *${domain}* (${items.length})`, ...capped(lines, items.length)].join('\n');
}

async function areaList(ctx, states) {
  let pairs;
  try {
    pairs = JSON.parse(await ctx.ha.renderTemplate(AREA_TEMPLATE));
    if (!Array.isArray(pairs)) throw new Error('formato inesperado');
  } catch (err) {
    return `Não consegui obter as áreas do Home Assistant (${err.message}).`;
  }

  const byId = new Map(states.map((s) => [s.entity_id, s]));
  const areas = new Map();
  let withArea = 0;
  for (const [entityId, area] of pairs) {
    const state = byId.get(entityId);
    if (!state) continue;
    withArea += 1;
    const info = areas.get(area) ?? { total: 0, offline: 0 };
    info.total += 1;
    if (isUnavailable(state.state)) info.offline += 1;
    areas.set(area, info);
  }

  if (areas.size === 0) return 'Nenhuma entidade associada a áreas no Home Assistant.';

  const lines = [...areas.entries()]
    .sort((a, b) => a[0].localeCompare(b[0]))
    .map(([area, info]) => `• ${area} — ${info.total} entidades${info.offline ? ` (⚠️ ${info.offline} indisponíveis)` : ''}`);

  const noArea = states.length - withArea;
  const out = ['🗺️ *Dispositivos por área*', ...capped(lines, lines.length)];
  if (noArea > 0) out.push(`• Sem área — ${noArea} entidades`);
  return out.join('\n');
}

export const dispositivos = {
  name: 'dispositivos',
  aliases: ['devices', 'entidades'],
  usage: '/dispositivos [offline|areas|luzes|sensores|<domínio>]',
  description: 'resumo dos dispositivos do Home Assistant',
  argPattern: /^[a-z_]{2,20}$/,
  async run(ctx) {
    const arg = normalize(ctx.args);
    const states = await ctx.ha.getStates();

    if (arg === '' || arg === 'resumo') return summary(states);
    if (OFFLINE_WORDS.has(arg)) return offlineList(states);
    if (arg === 'areas' || arg === 'area') return areaList(ctx, states);

    return domainList(states, DOMAIN_ALIASES[arg] ?? arg.replace(/\s+/g, '_'));
  },
};
