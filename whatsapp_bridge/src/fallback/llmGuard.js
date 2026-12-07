/**
 * Guarda de falha da LLM.
 *
 * Quando uma mensagem é encaminhada ao agente (TOPIC_IN), `track()` abre um prazo.
 * Se o agente responder em TOPIC_OUT, `resolve()` fecha o prazo. Se o prazo estourar,
 * ou o agente publicar em TOPIC_ERROR, `onFailure(item, motivo)` é chamado — é lá que
 * o bot avisa que a IA está indisponível e anexa a lista de comandos fixos.
 */
export function createLlmGuard({ enabled = true, timeoutMs = 20000, onFailure }) {
  const active = enabled && timeoutMs > 0;
  const pending = new Map(); // requestId -> item
  const stats = { lastResponseAt: null, lastFailureAt: null };

  function find({ requestId, phone } = {}) {
    if (requestId && pending.has(requestId)) return pending.get(requestId);
    if (phone) {
      for (const item of pending.values()) {
        if (item.phone === phone) return item; // FIFO por telefone
      }
    }
    return null;
  }

  function drop(item) {
    clearTimeout(item.timer);
    pending.delete(item.requestId);
  }

  function reportFailure(item, reason) {
    stats.lastFailureAt = Date.now();
    return Promise.resolve(onFailure(item, reason)).catch((err) =>
      console.error('[LLM-GUARD] erro ao executar o fallback:', err)
    );
  }

  return {
    /** Começa a contar o prazo de resposta de uma mensagem encaminhada à LLM */
    track({ requestId, phone, rawText }) {
      if (!active) return;
      const item = { requestId, phone, rawText, createdAt: Date.now(), timer: null };
      item.timer = setTimeout(() => {
        if (!pending.has(requestId)) return;
        pending.delete(requestId);
        reportFailure(item, `sem resposta em ${Math.round(timeoutMs / 1000)}s`);
      }, timeoutMs);
      pending.set(requestId, item);
    },

    /** A LLM respondeu: fecha o pedido correspondente (por request_id ou, na falta, o mais antigo do telefone) */
    resolve({ requestId, phone } = {}) {
      stats.lastResponseAt = Date.now();
      const item = find({ requestId, phone });
      if (item) drop(item);
      return item;
    },

    /** Consulta o pedido pendente (por request_id) sem fechá-lo — usado para descobrir o telefone */
    lookup({ requestId } = {}) {
      return requestId && pending.has(requestId) ? pending.get(requestId) : null;
    },

    /** A LLM sinalizou erro (TOPIC_ERROR): dispara o fallback imediatamente */
    failPending({ requestId, phone } = {}, reason = 'erro reportado pelo agente') {
      const item = find({ requestId, phone });
      if (!item) return null;
      drop(item);
      reportFailure(item, reason);
      return item;
    },

    /** Falha detectada pelo próprio bot (ex.: broker MQTT fora do ar) */
    reportFailure,

    /** Desiste de acompanhar um pedido (ex.: a publicação no MQTT falhou) */
    cancel(requestId) {
      const item = pending.get(requestId);
      if (item) drop(item);
    },

    pendingCount: () => pending.size,

    status() {
      if (!active) return 'desativado';
      if (stats.lastFailureAt && (!stats.lastResponseAt || stats.lastFailureAt >= stats.lastResponseAt)) {
        return 'fallback';
      }
      return stats.lastResponseAt ? 'online' : 'desconhecido';
    },
  };
}
