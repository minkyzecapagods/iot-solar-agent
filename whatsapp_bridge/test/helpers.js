import http from 'http';
import { buildConfig } from '../src/config.js';
import { HaClient } from '../src/ha/client.js';
import { MqttCache } from '../src/mqtt/cache.js';
import { todayIso } from '../src/utils/format.js';

export const TOKEN = 'token-de-teste';

export function defaultStates() {
  return [
    { entity_id: 'sensor.temperatura_ambiente_virtual', state: '27.43', attributes: { unit_of_measurement: '°C', friendly_name: 'Temperatura virtual' } },
    { entity_id: 'sensor.umidade_ambiente_virtual', state: '61', attributes: { unit_of_measurement: '%', device_class: 'humidity', friendly_name: 'Umidade virtual' } },
    { entity_id: 'weather.home', state: 'sunny', attributes: { temperature: 31.2, humidity: 70, temperature_unit: '°C' } },
    { entity_id: 'sensor.external_area_older_inverter_local_daily_yield', state: '5.1', attributes: { unit_of_measurement: 'kWh', friendly_name: 'Solarman hoje' } },
    { entity_id: 'sensor.external_area_inverter_today_production', state: '7.234', attributes: { unit_of_measurement: 'kWh', friendly_name: 'Sungrow hoje' } },
    { entity_id: 'sensor.external_area_older_inverter_local_total_active_power', state: '2100', attributes: { unit_of_measurement: 'W' } },
    { entity_id: 'sensor.external_area_inverter_pv_power', state: 'unavailable', attributes: { unit_of_measurement: 'W' } },
    { entity_id: 'input_datetime.solarman_ligou', state: '2026-12-06 06:45:00', attributes: {} },
    { entity_id: 'input_datetime.solarman_desligou', state: '2026-12-05 17:30:00', attributes: {} },
    { entity_id: 'input_datetime.sungrow_ligou', state: '06:50:00', attributes: {} },
    { entity_id: 'light.sala', state: 'on', attributes: { friendly_name: 'Luz da sala' } },
    { entity_id: 'light.quarto', state: 'unavailable', attributes: { friendly_name: 'Luz do quarto' } },
    { entity_id: 'switch.bomba', state: 'off', attributes: { friendly_name: 'Bomba' } },
  ];
}

/** Servidor HTTP que imita a REST API do Home Assistant */
export async function startFakeHa({ states = defaultStates(), calendars = {}, areaJson = '[]', failCalendars = [] } = {}) {
  const requests = [];
  const server = http.createServer((req, res) => {
    let body = '';
    req.on('data', (chunk) => (body += chunk));
    req.on('end', () => {
      requests.push(`${req.method} ${req.url}`);
      if (req.headers.authorization !== `Bearer ${TOKEN}`) {
        res.writeHead(401).end();
        return;
      }
      const json = (obj) => {
        res.writeHead(200, { 'Content-Type': 'application/json' }).end(JSON.stringify(obj));
      };

      if (req.method === 'GET' && req.url === '/api/') return json({ message: 'API running.' });
      if (req.method === 'GET' && req.url === '/api/states') return json(states);
      if (req.method === 'GET' && req.url.startsWith('/api/states/')) {
        const id = decodeURIComponent(req.url.slice('/api/states/'.length));
        const found = states.find((s) => s.entity_id === id);
        return found ? json(found) : res.writeHead(404).end();
      }
      if (req.method === 'POST' && req.url === '/api/template') {
        res.writeHead(200, { 'Content-Type': 'text/plain' }).end(areaJson);
        return;
      }
      if (req.method === 'POST' && req.url === '/api/services/calendar/get_events?return_response') {
        const { entity_id } = JSON.parse(body);
        if (failCalendars.includes(entity_id)) return res.writeHead(400).end();
        return json({ changed_states: [], service_response: { [entity_id]: { events: calendars[entity_id] ?? [] } } });
      }
      res.writeHead(404).end();
    });
  });
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
  const { port } = server.address();
  return {
    url: `http://127.0.0.1:${port}`,
    requests,
    close: () => new Promise((resolve) => server.close(resolve)),
  };
}

export function makeBase({ haUrl, token = TOKEN, env = {} } = {}) {
  const config = buildConfig({
    HA_URL: haUrl ?? '',
    HA_TOKEN: token,
    HA_TIMEOUT_MS: '2000',
    ALLOWED_NUMBERS: '5584999999999',
    HA_CALENDARS: 'calendar.a,calendar.birthdays',
    ...env,
  });
  const cache = new MqttCache();
  const ha = new HaClient(config.ha);
  const runtime = {
    startedAt: Date.now() - 3 * 60000,
    isWhatsAppReady: () => true,
    queueSize: () => 0,
    isMqttConnected: () => true,
    mqttUrl: 'mqtt://localhost:1883',
    llmStatus: () => 'desconhecido',
  };
  return { config, cache, ha, runtime, phone: '5584999999999', rawText: '', requestId: 'req-1', today: todayIso(config.timezone) };
}
