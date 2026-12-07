import 'dotenv/config';
import path from 'path';
import { fileURLToPath } from 'url';

const ROOT_DIR = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');

const toList = (value, fallback = []) => {
  const items = String(value ?? '')
    .split(',')
    .map((item) => item.trim())
    .filter(Boolean);
  return items.length ? items : fallback;
};

const toInt = (value, fallback) => {
  const n = Number.parseInt(value, 10);
  return Number.isFinite(n) ? n : fallback;
};

const toBool = (value, fallback) => {
  if (value === undefined || String(value).trim() === '') return fallback;
  return ['1', 'true', 'yes', 'sim', 'on'].includes(String(value).trim().toLowerCase());
};

/** Monta a configuração a partir de um objeto de variáveis de ambiente (facilita testes). */
export function buildConfig(env = process.env) {
  return {
    timezone: env.BOT_TIMEZONE || 'America/Fortaleza',

    mqtt: {
      url: env.MQTT_URL || 'mqtt://localhost:1883',
      username: env.MQTT_USERNAME || undefined,
      password: env.MQTT_PASSWORD || undefined,
      topicIn: env.MQTT_TOPIC_IN || 'bot/entrada',
      topicOut: env.MQTT_TOPIC_OUT || 'bot/saida',
      // O agente LLM pode publicar aqui quando falhar, para disparar o fallback na hora
      topicError: env.MQTT_TOPIC_ERROR || 'bot/erro',
    },

    whatsapp: {
      authDir: env.AUTH_DIR || './auth_info_baileys',
      pairingNumber: (env.PAIRING_NUMBER || '').replace(/\D/g, ''),
      debug: env.DEBUG_WA === '1',
      allowedNumbers: toList(env.ALLOWED_NUMBERS).map((n) => n.replace(/\D/g, '')).filter(Boolean),
    },

    ha: {
      url: (env.HA_URL || '').trim().replace(/\/+$/, '').replace(/\/api$/, ''),
      token: (env.HA_TOKEN || '').trim(),
      timeoutMs: toInt(env.HA_TIMEOUT_MS, 8000),
      calendars: toList(env.HA_CALENDARS),
      entities: {
        internalTemp: env.HA_ENTITY_INTERNAL_TEMP || 'sensor.temperatura_ambiente_virtual',
        // Vazio = tenta descobrir sozinho um sensor de umidade interna no HA
        internalHumidity: env.HA_ENTITY_INTERNAL_HUMIDITY || '',
        externalWeather: env.HA_ENTITY_WEATHER || 'weather.home',
        solarmanYield:
          env.HA_ENTITY_SOLARMAN_YIELD || 'sensor.external_area_older_inverter_local_daily_yield',
        solarmanPower:
          env.HA_ENTITY_SOLARMAN_POWER || 'sensor.external_area_older_inverter_local_total_active_power',
        sungrowYield: env.HA_ENTITY_SUNGROW_YIELD || 'sensor.external_area_inverter_today_production',
        sungrowPower: env.HA_ENTITY_SUNGROW_POWER || 'sensor.external_area_inverter_pv_power',
        // input_datetime de ligar/desligar dos inversores; vazio = descoberta automática
        solarmanOn: env.HA_ENTITY_SOLARMAN_ON || '',
        solarmanOff: env.HA_ENTITY_SOLARMAN_OFF || '',
        sungrowOn: env.HA_ENTITY_SUNGROW_ON || '',
        sungrowOff: env.HA_ENTITY_SUNGROW_OFF || '',
      },
    },

    audit: {
      dir: env.AUDIT_DIR ? path.resolve(env.AUDIT_DIR) : path.join(ROOT_DIR, 'logs'),
    },

    access: {
      // Números que mandaram /desativar (persistido entre reinícios)
      file: env.ACCESS_FILE ? path.resolve(env.ACCESS_FILE) : path.join(ROOT_DIR, 'data', 'disabled_numbers.json'),
      // false (padrão): quem desativou continua recebendo os alertas automáticos (temperatura, lembretes...).
      // true: o bot fica totalmente mudo para esse número, inclusive nos alertas.
      muteNotifications: toBool(env.DISABLED_MUTES_NOTIFICATIONS, false),
    },

    llm: {
      // Se a LLM não responder em timeoutMs, o bot envia aviso + lista de comandos fixos
      fallbackEnabled: toBool(env.LLM_FALLBACK_ENABLED, true),
      timeoutMs: toInt(env.LLM_TIMEOUT_MS, 60000),
    },
  };
}

export const config = buildConfig(process.env);
