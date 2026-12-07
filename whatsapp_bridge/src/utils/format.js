const UNAVAILABLE_STATES = new Set(['unavailable', 'unknown', 'none', 'null', 'nan', '']);

/** minúsculas, sem acentos, sem espaços nas pontas */
export function normalize(text = '') {
  return String(text)
    .normalize('NFD')
    .replace(/[̀-ͯ]/g, '')
    .toLowerCase()
    .trim();
}

export function isUnavailable(value) {
  return value === null || value === undefined || UNAVAILABLE_STATES.has(String(value).trim().toLowerCase());
}

/** Converte para número; devolve null para unavailable/unknown/none (nunca "0" mascarado). */
export function toNumber(value) {
  if (isUnavailable(value)) return null;
  const n = Number(String(value).trim().replace(',', '.'));
  return Number.isFinite(n) ? n : null;
}

export function formatNumber(value, digits = 1) {
  return Number(value).toLocaleString('pt-BR', {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}

export function isTruthy(value) {
  return value === true || ['true', '1', 'on', 'sim', 'yes'].includes(String(value).trim().toLowerCase());
}

export function truncate(text, max = 3500) {
  const str = String(text);
  if (str.length <= max) return str;
  return `${str.slice(0, max - 24).trimEnd()}\n… (mensagem truncada)`;
}

/** Resumo de uma linha (para logs) */
export function clip(text, max = 160) {
  const str = String(text ?? '').replace(/\s+/g, ' ').trim();
  return str.length <= max ? str : `${str.slice(0, max - 1)}…`;
}

/** Data de hoje (YYYY-MM-DD) no fuso informado */
export function todayIso(timeZone) {
  return new Intl.DateTimeFormat('en-CA', {
    timeZone,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).format(new Date());
}

/** "HH:MM" atual no fuso informado */
export function nowClock(timeZone) {
  const parts = new Intl.DateTimeFormat('pt-BR', {
    timeZone,
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  }).formatToParts(new Date());
  const get = (type) => parts.find((p) => p.type === type)?.value ?? '00';
  return `${get('hour')}:${get('minute')}`;
}

/** "DD/MM HH:MM" de um Date no fuso informado */
export function formatDateTimeShort(date, timeZone) {
  const parts = new Intl.DateTimeFormat('pt-BR', {
    timeZone,
    day: '2-digit',
    month: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  }).formatToParts(date);
  const get = (type) => parts.find((p) => p.type === type)?.value ?? '00';
  return `${get('day')}/${get('month')} ${get('hour')}:${get('minute')}`;
}

/** Extrai "HH:MM" de "2026-12-06T14:00:00-03:00", "2026-12-06 14:00:00" ou "07:30:00". Data pura => null. */
export function formatClock(value) {
  if (!value) return null;
  const str = String(value);
  if (/^\d{4}-\d{2}-\d{2}$/.test(str.trim())) return null;
  const match = str.match(/(\d{2}):(\d{2})/);
  return match ? `${match[1]}:${match[2]}` : null;
}

export function datePart(value) {
  const match = String(value ?? '').match(/^(\d{4}-\d{2}-\d{2})/);
  return match ? match[1] : null;
}

export function formatDateBr(iso) {
  const [y, m, d] = String(iso).split('-');
  return `${d}/${m}/${y}`;
}

export function ageText(date) {
  const seconds = Math.max(0, Math.round((Date.now() - date.getTime()) / 1000));
  if (seconds < 60) return 'agora há pouco';
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `há ${minutes} min`;
  const hours = Math.floor(minutes / 60);
  if (hours < 48) return `há ${hours} h`;
  return `há ${Math.floor(hours / 24)} dias`;
}

export function formatDuration(ms) {
  const totalMinutes = Math.floor(ms / 60000);
  const days = Math.floor(totalMinutes / 1440);
  const hours = Math.floor((totalMinutes % 1440) / 60);
  const minutes = totalMinutes % 60;
  const parts = [];
  if (days) parts.push(`${days}d`);
  if (hours || days) parts.push(`${hours}h`);
  parts.push(`${minutes}min`);
  return parts.join(' ');
}
