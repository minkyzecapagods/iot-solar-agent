import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'fs';
import os from 'os';
import path from 'path';
import { createAuditLog } from '../src/audit/auditLog.js';
import { createLlmGuard } from '../src/fallback/llmGuard.js';
import { buildFallbackMessage } from '../src/fallback/messages.js';
import { COMMANDS } from '../src/commands/index.js';
import { formatOutboundMessage } from '../src/outbound/formatter.js';

const opts = { allowedNumbers: ['5584999999999'] };
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

test('formatter preserva o comportamento original e trata SKIP e alertas', () => {
  // bot/saida
  assert.deepEqual(
    formatOutboundMessage('bot/saida', JSON.stringify({ phone: '+55 84 98108-9703', text: ' oi ' }), opts),
    { phone: '5584981089703', text: 'oi', requestId: null }
  );
  assert.equal(formatOutboundMessage('bot/saida', 'texto puro', opts).phone, '5584999999999');

  // lembrete
  const lembrete = formatOutboundMessage('casa/agenda/lembretes', JSON.stringify({ titulo: 'Aula', inicio: '10:00', calendario: 'X' }), opts);
  assert.equal(lembrete.text, '⏰ Lembrete: *Aula* (X)\nInício: 10:00');
  assert.equal(formatOutboundMessage('casa/agenda/lembretes', JSON.stringify({ status: 'SKIP' }), opts).text, '');
  assert.equal(formatOutboundMessage('casa/agenda/lembretes', 'SKIP', opts).text, '');

  // fechamento solar
  assert.match(formatOutboundMessage('casa/solar/fechamento_dia', JSON.stringify({ total_kwh: 12.3 }), opts).text, /Fechamento solar do dia/);

  // alertas: temperatura estruturada, subtópico novo em JSON e em texto puro
  const temp = formatOutboundMessage('casa/alertas/temperatura', JSON.stringify({ internal_alert: true, internal_temp_c: 31.2, external_alert: false, external_temp_c: 29 }), opts);
  assert.equal(temp.text, '🌡️ *Alerta de temperatura*\nInterna: 31,2 °C ⚠️ acima do limite\nExterna: 29,0 °C');
  assert.match(formatOutboundMessage('casa/alertas/novo_sensor', JSON.stringify({ nivel: 3, local: 'caixa' }), opts).text, /Alerta: novo_sensor\*\n• nivel: 3\n• local: caixa/);
  assert.match(formatOutboundMessage('casa/alertas/x/y', 'bateria fraca', opts).text, /Alerta: x\/y\*\nbateria fraca/);
});

test('auditoria grava JSON Lines nos dois arquivos separados', async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'audit-'));
  const audit = createAuditLog({ dir: path.join(dir, 'logs') });

  await Promise.all([
    audit.logInteraction({ event: 'interaction', request_id: 'a', from: '5584', raw_text: '/ajuda', engine: 'fallback', status: 'ok' }),
    audit.logNotification({ topic: 'casa/alertas/temperatura', phone: '5584', delivery_status: 'queued' }),
    audit.logNotification({ topic: 'casa/alertas/temperatura', phone: '5584', delivery_status: 'sent' }),
  ]);
  await audit.flush();

  const interactions = fs.readFileSync(audit.files.interactions, 'utf8').trim().split('\n').map(JSON.parse);
  const notifications = fs.readFileSync(audit.files.notifications, 'utf8').trim().split('\n').map(JSON.parse);

  assert.equal(interactions.length, 1);
  assert.equal(interactions[0].canal, 'whatsapp');
  assert.ok(interactions[0].timestamp);
  assert.deepEqual(
    notifications.map((n) => n.delivery_status),
    ['queued', 'sent']
  );
  assert.deepEqual(Object.keys(notifications[0]).sort(), ['delivery_status', 'phone', 'timestamp', 'topic']);
});

test('llmGuard: timeout dispara fallback; resposta cancela; erro reportado dispara na hora', async () => {
  const failures = [];
  const guard = createLlmGuard({ timeoutMs: 60, onFailure: (item, reason) => failures.push({ id: item.requestId, reason }) });
  assert.equal(guard.status(), 'desconhecido');

  guard.track({ requestId: 'r1', phone: '55', rawText: 'oi' });
  guard.track({ requestId: 'r2', phone: '55', rawText: 'oi 2' });
  guard.track({ requestId: 'r3', phone: '66', rawText: 'oi 3' });

  assert.equal(guard.resolve({ requestId: 'r1' }).requestId, 'r1'); // por request_id
  assert.equal(guard.status(), 'online');
  assert.equal(guard.failPending({ phone: '66' }, 'erro do modelo').requestId, 'r3'); // por telefone
  assert.equal(guard.status(), 'fallback');

  await sleep(120);
  assert.deepEqual(failures.map((f) => f.id).sort(), ['r2', 'r3']);
  assert.match(failures.find((f) => f.id === 'r2').reason, /sem resposta em/);
  assert.equal(guard.pendingCount(), 0);
});

test('llmGuard: desativado não cria prazos', async () => {
  const failures = [];
  const guard = createLlmGuard({ enabled: false, timeoutMs: 20, onFailure: () => failures.push(1) });
  guard.track({ requestId: 'x', phone: '1', rawText: 'a' });
  await sleep(60);
  assert.equal(failures.length, 0);
  assert.equal(guard.status(), 'desativado');
});

test('mensagem de fallback avisa a indisponibilidade e anexa os comandos fixos', () => {
  const text = buildFallbackMessage(COMMANDS, 'sem resposta em 20s');
  assert.match(text, /A IA está indisponível no momento \(sem resposta em 20s\)/);
  assert.match(text, /\/temperatura/);
  assert.match(text, /\/ajuda/);
});
