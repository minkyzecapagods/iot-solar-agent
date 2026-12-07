import { TOPICS } from '../topics.js';
import { clip, formatNumber, isTruthy, toNumber, truncate } from '../utils/format.js';

export function parseJson(raw) {
  try {
    const value = JSON.parse(raw);
    return value !== null && typeof value === 'object' ? value : null;
  } catch {
    return null;
  }
}

export function isAlertTopic(topic) {
  return String(topic).startsWith(TOPICS.alertsPrefix);
}

export function alertSubtopic(topic) {
  return String(topic).slice(TOPICS.alertsPrefix.length) || 'geral';
}

/** O automation do HA publica "SKIP" em casa/agenda/lembretes quando não há evento na janela */
export function isSkipPayload(parsed, raw) {
  if (parsed) return String(parsed.status || parsed.text || '').trim().toUpperCase() === 'SKIP';
  return String(raw ?? '').trim().toUpperCase() === 'SKIP';
}

function tempLine(label, value, alert) {
  const n = toNumber(value);
  const text = n === null ? 'indisponível' : `${formatNumber(n, 1)} °C`;
  return `${label}: ${text}${isTruthy(alert) ? ' ⚠️ acima do limite' : ''}`;
}

/** Texto completo de um alerta (para enviar ao WhatsApp) */
export function formatAlertText(topic, parsed, raw) {
  const sub = alertSubtopic(topic);

  if (parsed && sub === 'temperatura') {
    return [
      '🌡️ *Alerta de temperatura*',
      tempLine('Interna', parsed.internal_temp_c, parsed.internal_alert),
      tempLine('Externa', parsed.external_temp_c, parsed.external_alert),
    ].join('\n');
  }

  if (parsed) {
    const free = parsed.text || parsed.mensagem || parsed.message;
    if (free) return `🚨 *Alerta: ${sub}*\n${String(free).trim()}`;
    const lines = Object.entries(parsed).map(([key, value]) => {
      const shown = value !== null && typeof value === 'object' ? JSON.stringify(value) : String(value);
      return `• ${key}: ${shown}`;
    });
    return truncate(`🚨 *Alerta: ${sub}*\n${lines.join('\n')}`, 1500);
  }

  return truncate(`🚨 *Alerta: ${sub}*\n${String(raw).trim()}`, 1500);
}

/** Resumo de uma linha de um alerta (para o comando /alertas) */
export function summarizeAlert(topic, parsed, raw) {
  const sub = alertSubtopic(topic);
  if (parsed && sub === 'temperatura') {
    const fmt = (v, a) => {
      const n = toNumber(v);
      return `${n === null ? 'n/d' : `${formatNumber(n, 1)} °C`}${isTruthy(a) ? ' ⚠️' : ''}`;
    };
    return `${sub} — interna ${fmt(parsed.internal_temp_c, parsed.internal_alert)} · externa ${fmt(
      parsed.external_temp_c,
      parsed.external_alert
    )}`;
  }
  if (parsed) {
    const free = parsed.text || parsed.mensagem || parsed.message;
    return `${sub} — ${clip(free ?? JSON.stringify(parsed), 110)}`;
  }
  return `${sub} — ${clip(raw, 110)}`;
}

/**
 * Converte uma mensagem MQTT em { phone, text, requestId }.
 * Mantém o comportamento original para bot/saida, lembretes e fechamento solar,
 * e acrescenta o tratamento genérico de casa/alertas/#.
 */
export function formatOutboundMessage(topic, rawString, { allowedNumbers = [] } = {}) {
  const defaultPhone = allowedNumbers[0] || '';
  const parsed = parseJson(rawString);

  if (parsed) {
    const phone = (parsed.phone || parsed.to || defaultPhone || '').toString().replace(/\D/g, '');
    const requestId = parsed.request_id ? String(parsed.request_id) : null;

    if (topic === TOPICS.reminders) {
      if (isSkipPayload(parsed, rawString)) {
        return { phone, text: '', requestId };
      }

      const titulo = parsed.titulo || 'Evento';
      const inicio = parsed.inicio || '';
      const cal = parsed.calendario ? ` (${parsed.calendario})` : '';
      return {
        phone,
        text: parsed.text || `⏰ Lembrete: *${titulo}*${cal}${inicio ? `\nInício: ${inicio}` : ''}`,
        requestId,
      };
    }

    if (topic === TOPICS.solarClose) {
      return {
        phone,
        text: parsed.text || `☀️ Fechamento solar do dia:\n${JSON.stringify(parsed, null, 2)}`,
        requestId,
      };
    }

    if (isAlertTopic(topic)) {
      return { phone, text: formatAlertText(topic, parsed, rawString), requestId };
    }

    const text = parsed.text || parsed.reply || parsed.mensagem || parsed.message || parsed.resposta || '';
    return { phone, text: String(text).trim(), requestId };
  }

  if (topic === TOPICS.reminders && isSkipPayload(null, rawString)) {
    return { phone: defaultPhone, text: '', requestId: null };
  }

  if (isAlertTopic(topic)) {
    return { phone: defaultPhone, text: formatAlertText(topic, null, rawString), requestId: null };
  }

  return { phone: defaultPhone, text: rawString.trim(), requestId: null };
}

// ---------------------------------------------------------------------------
// Contrato de saída do agente LLM (bot/saida): reply + image_base64 opcional
// ---------------------------------------------------------------------------
const MAX_IMAGE_BYTES = 8 * 1024 * 1024;

/** O agente informou o telefone explicitamente? (senão usamos o do pedido pendente) */
export function parseAgentReply(rawString) {
  const parsed = parseJson(rawString);
  if (!parsed) return { phoneExplicit: false, imageBase64: null, imageMime: null, mode: null };
  return {
    phoneExplicit: Boolean(parsed.phone || parsed.to),
    imageBase64: typeof parsed.image_base64 === 'string' && parsed.image_base64 ? parsed.image_base64 : null,
    imageMime: parsed.image_mime ? String(parsed.image_mime) : null,
    mode: parsed.mode ? String(parsed.mode) : null,
  };
}

/**
 * Decodifica a imagem em Base64 e confere pelo cabeçalho do arquivo (PNG/JPEG).
 * Devolve null se estiver ausente ou inválida — quem chama cai para texto apenas.
 */
export function decodeImage(base64) {
  if (typeof base64 !== 'string' || base64.length < 16) return null;
  const clean = base64.replace(/^data:[^;]+;base64,/, '').replace(/\s+/g, '');
  if (!/^[A-Za-z0-9+/]+={0,2}$/.test(clean)) return null;
  const buffer = Buffer.from(clean, 'base64');
  if (buffer.length < 8 || buffer.length > MAX_IMAGE_BYTES) return null;
  if (buffer[0] === 0x89 && buffer[1] === 0x50 && buffer[2] === 0x4e && buffer[3] === 0x47) {
    return { buffer, mimetype: 'image/png' };
  }
  if (buffer[0] === 0xff && buffer[1] === 0xd8 && buffer[2] === 0xff) {
    return { buffer, mimetype: 'image/jpeg' };
  }
  return null;
}

/** Versão do payload segura para log: nunca imprime image_base64 (só o tamanho). */
export function redactForLog(rawString, max = 200) {
  const parsed = parseJson(rawString);
  let shown = String(rawString);
  if (parsed && typeof parsed.image_base64 === 'string') {
    const kb = Math.round((parsed.image_base64.length * 3) / 4 / 1024);
    shown = JSON.stringify({ ...parsed, image_base64: `<imagem ${kb} KB omitida>` });
  }
  return shown.length > max ? `${shown.slice(0, max)}…` : shown;
}
