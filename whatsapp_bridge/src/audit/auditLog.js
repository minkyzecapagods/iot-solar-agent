import fs from 'fs';
import path from 'path';

/**
 * Log de auditoria em JSON Lines (uma linha JSON por registro):
 *  - logs/audit.jsonl          → interações iniciadas por uma pessoa (quem pediu, o que entendeu, o que executou)
 *  - logs/notifications.jsonl  → pushes automáticos (alertas, lembretes...), que não têm "quem pediu"
 *
 * As gravações são serializadas numa fila, então linhas nunca se misturam.
 */
export function createAuditLog({ dir }) {
  fs.mkdirSync(dir, { recursive: true });

  const files = {
    interactions: path.join(dir, 'audit.jsonl'),
    notifications: path.join(dir, 'notifications.jsonl'),
  };

  let chain = Promise.resolve();

  function append(file, record) {
    const line = `${JSON.stringify(record)}\n`;
    chain = chain
      .then(() => fs.promises.appendFile(file, line, 'utf8'))
      .catch((err) => console.error('[AUDIT] erro ao gravar log:', err.message));
    return chain;
  }

  return {
    files,

    logInteraction(record) {
      return append(files.interactions, {
        timestamp: new Date().toISOString(),
        canal: 'whatsapp',
        ...record,
      });
    },

    logNotification({ topic, phone, delivery_status }) {
      return append(files.notifications, {
        timestamp: new Date().toISOString(),
        topic,
        phone,
        delivery_status,
      });
    },

    /** Aguarda as gravações pendentes (use antes de encerrar o processo) */
    flush() {
      return chain;
    },
  };
}
