import { TOPICS } from '../topics.js';
import { isAlertTopic, isSkipPayload, parseJson } from '../outbound/formatter.js';

/**
 * Guarda o último payload de cada tópico MQTT assinado (os retidos chegam
 * logo ao assinar) e um histórico curto de alertas em casa/alertas/#.
 */
export class MqttCache {
  constructor({ alertHistorySize = 30 } = {}) {
    this.entries = new Map();
    this.alertLog = [];
    this.alertHistorySize = alertHistorySize;
  }

  /** Devolve false se o payload foi ignorado (ex.: "SKIP" de lembretes) */
  set(topic, payload, { retain = false } = {}) {
    const raw = Buffer.isBuffer(payload) ? payload.toString() : String(payload ?? '');
    const json = parseJson(raw);

    // "SKIP" não pode sobrescrever o último lembrete real
    if (topic === TOPICS.reminders && isSkipPayload(json, raw)) return false;

    const entry = { topic, raw, json, receivedAt: new Date(), retained: Boolean(retain) };
    this.entries.set(topic, entry);

    if (isAlertTopic(topic)) {
      this.alertLog.unshift(entry);
      if (this.alertLog.length > this.alertHistorySize) this.alertLog.length = this.alertHistorySize;
    }
    return true;
  }

  get(topic) {
    return this.entries.get(topic);
  }

  /** Alertas mais recentes primeiro */
  alerts(limit = 5) {
    return this.alertLog.slice(0, limit);
  }
}
