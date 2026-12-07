export class HaError extends Error {
  constructor(message, { status = null, code = 'error' } = {}) {
    super(message);
    this.name = 'HaError';
    this.status = status;
    this.code = code;
  }
}

/**
 * Cliente mínimo da REST API do Home Assistant (Long-Lived Access Token).
 * Use `scoped(actions)` para obter uma visão que registra cada chamada
 * (ex.: "ha_api:GET /api/states") no array informado — usado pela auditoria.
 */
export class HaClient {
  constructor({ url, token, timeoutMs = 8000 }) {
    this.url = url;
    this.token = token;
    this.timeoutMs = timeoutMs;
    this._actions = null;
  }

  get configured() {
    return Boolean(this.url && this.token);
  }

  scoped(actions) {
    const view = Object.create(this);
    view._actions = actions;
    return view;
  }

  async _request(method, path, body) {
    if (!this.configured) {
      throw new HaError('Home Assistant não configurado (defina HA_URL e HA_TOKEN no .env)', {
        code: 'not_configured',
      });
    }

    this._actions?.push(`ha_api:${method} ${path}`);

    let response;
    try {
      response = await fetch(`${this.url}${path}`, {
        method,
        headers: {
          Authorization: `Bearer ${this.token}`,
          'Content-Type': 'application/json',
        },
        body: body === undefined ? undefined : JSON.stringify(body),
        signal: AbortSignal.timeout(this.timeoutMs),
      });
    } catch (err) {
      if (err?.name === 'TimeoutError' || err?.name === 'AbortError') {
        throw new HaError(`Home Assistant não respondeu em ${Math.round(this.timeoutMs / 1000)}s`, {
          code: 'timeout',
        });
      }
      throw new HaError(
        `não consegui conectar ao Home Assistant (${err?.cause?.code || err?.message || 'erro de rede'})`,
        { code: 'network' }
      );
    }

    if (response.status === 401 || response.status === 403) {
      throw new HaError('token do Home Assistant inválido ou sem permissão (confira HA_TOKEN)', {
        status: response.status,
        code: 'auth',
      });
    }
    if (response.status === 404) {
      throw new HaError(`recurso não encontrado no Home Assistant (${path})`, {
        status: 404,
        code: 'not_found',
      });
    }
    if (!response.ok) {
      throw new HaError(`Home Assistant respondeu HTTP ${response.status}`, {
        status: response.status,
        code: 'http',
      });
    }

    const text = await response.text();
    if ((response.headers.get('content-type') || '').includes('application/json')) {
      try {
        return JSON.parse(text);
      } catch {
        throw new HaError('resposta JSON inválida do Home Assistant', { code: 'parse' });
      }
    }
    return text;
  }

  /** Mede a latência de GET /api/ */
  async ping() {
    const start = Date.now();
    await this._request('GET', '/api/');
    return Date.now() - start;
  }

  /** Todos os estados (GET /api/states) */
  async getStates() {
    const data = await this._request('GET', '/api/states');
    return Array.isArray(data) ? data : [];
  }

  /** Estado de uma entidade; null se ela não existir */
  async getState(entityId) {
    try {
      return await this._request('GET', `/api/states/${encodeURIComponent(entityId)}`);
    } catch (err) {
      if (err instanceof HaError && err.code === 'not_found') return null;
      throw err;
    }
  }

  /**
   * Eventos de calendário (POST /api/services/calendar/get_events?return_response).
   * Consulta um calendário por vez: se um deles falhar, os outros continuam.
   * `start` e `end` no formato "YYYY-MM-DD HH:MM:SS" (horário local do HA).
   */
  async getCalendarEvents(entityIds, start, end) {
    const settled = await Promise.allSettled(
      entityIds.map(async (entityId) => {
        const data = await this._request('POST', '/api/services/calendar/get_events?return_response', {
          entity_id: entityId,
          start_date_time: start,
          end_date_time: end,
        });
        const events = data?.service_response?.[entityId]?.events ?? [];
        return events.map((event) => ({ ...event, calendar: entityId }));
      })
    );

    const events = [];
    const failed = [];
    settled.forEach((result, index) => {
      if (result.status === 'fulfilled') {
        events.push(...result.value);
      } else {
        failed.push({ entity: entityIds[index], error: result.reason?.message || String(result.reason) });
      }
    });

    if (entityIds.length > 0 && failed.length === entityIds.length) {
      throw new HaError(failed[0].error);
    }
    return { events, failed };
  }

  /** Renderiza um template Jinja2 (POST /api/template) e devolve o texto */
  async renderTemplate(template) {
    const out = await this._request('POST', '/api/template', { template });
    return typeof out === 'string' ? out : JSON.stringify(out);
  }
}
