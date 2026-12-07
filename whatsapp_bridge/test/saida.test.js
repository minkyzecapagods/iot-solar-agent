// whatsapp_bridge/test/saida.test.js
import test from 'node:test';
import assert from 'node:assert/strict';
import { createLlmGuard } from '../src/fallback/llmGuard.js';
import { decodeImage, formatOutboundMessage, parseAgentReply, redactForLog } from '../src/outbound/formatter.js';

// PNG 1x1 válido
const PNG_B64 =
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==';
const JPEG_B64 = Buffer.from([0xff, 0xd8, 0xff, 0xe0, 0, 0x10, 0x4a, 0x46, 0x49, 0x46, 0, 1, 1, 0]).toString('base64');
const opts = { allowedNumbers: ['5584999999999', '5584888888888'] };

test('formatter aceita "reply" do agente LLM, com e sem telefone explícito', () => {
  const withPhone = JSON.stringify({ request_id: 'r1', mode: 'llm', reply: ' Está 27,9 °C. ', phone: '+55 84 88888-8888' });
  assert.deepEqual(formatOutboundMessage('bot/saida', withPhone, opts), {
    phone: '5584888888888',
    text: 'Está 27,9 °C.',
    requestId: 'r1',
  });
  assert.equal(parseAgentReply(withPhone).phoneExplicit, true);

  const withoutPhone = JSON.stringify({ request_id: 'r2', mode: 'llm', reply: 'oi' });
  const out = formatOutboundMessage('bot/saida', withoutPhone, opts);
  assert.equal(out.phone, '5584999999999'); // padrão: o primeiro autorizado
  assert.equal(parseAgentReply(withoutPhone).phoneExplicit, false);
  assert.equal(parseAgentReply(withoutPhone).mode, 'llm');
});

test('formatter: respostas antigas (text/mensagem) continuam funcionando', () => {
  assert.equal(formatOutboundMessage('bot/saida', JSON.stringify({ text: 'a' }), opts).text, 'a');
  assert.equal(formatOutboundMessage('bot/saida', JSON.stringify({ mensagem: 'b' }), opts).text, 'b');
  assert.equal(formatOutboundMessage('bot/saida', 'texto puro', opts).text, 'texto puro');
});

test('parseAgentReply extrai a imagem; texto puro e JSON sem imagem não quebram', () => {
  const reply = parseAgentReply(JSON.stringify({ reply: 'x', image_base64: PNG_B64, image_mime: 'image/png' }));
  assert.equal(reply.imageBase64, PNG_B64);
  assert.equal(reply.imageMime, 'image/png');
  assert.equal(parseAgentReply('só texto').imageBase64, null);
  assert.equal(parseAgentReply(JSON.stringify({ reply: 'x' })).imageBase64, null);
  assert.equal(parseAgentReply(JSON.stringify({ reply: 'x', image_base64: 123 })).imageBase64, null);
});

test('decodeImage valida o cabeçalho PNG/JPEG e rejeita lixo (fallback para texto)', () => {
  const png = decodeImage(PNG_B64);
  assert.equal(png.mimetype, 'image/png');
  assert.equal(png.buffer[0], 0x89);

  assert.equal(decodeImage(JPEG_B64).mimetype, 'image/jpeg');
  assert.equal(decodeImage(`data:image/png;base64,${PNG_B64}`).mimetype, 'image/png');
  assert.equal(decodeImage(`${PNG_B64.slice(0, 20)}\n${PNG_B64.slice(20)}`).mimetype, 'image/png'); // quebras de linha

  assert.equal(decodeImage(''), null);
  assert.equal(decodeImage(null), null);
  assert.equal(decodeImage('isto não é base64 !!!'), null);
  assert.equal(decodeImage(Buffer.from('<html>não sou imagem</html>').toString('base64')), null);
  assert.equal(decodeImage(Buffer.alloc(9 * 1024 * 1024, 0x89).toString('base64')), null); // grande demais
});

test('redactForLog nunca imprime o Base64 da imagem', () => {
  const big = Buffer.alloc(300 * 1024, 7).toString('base64');
  const raw = JSON.stringify({ request_id: 'r9', mode: 'llm', reply: 'oi', image_base64: big });
  const shown = redactForLog(raw);
  assert.ok(!shown.includes(big.slice(0, 40)), 'base64 vazou para o log');
  assert.match(shown, /r9/);
  assert.match(shown, /imagem 300 KB omitida/);
  assert.ok(shown.length <= 205);
  assert.equal(redactForLog('texto simples'), 'texto simples');
});

test('llmGuard.lookup devolve o pedido pendente sem fechá-lo', async () => {
  const failures = [];
  const guard = createLlmGuard({ timeoutMs: 5000, onFailure: (item) => failures.push(item) });
  guard.track({ requestId: 'req-1', phone: '5584888888888', rawText: 'oi' });

  assert.equal(guard.lookup({ requestId: 'req-1' }).phone, '5584888888888');
  assert.equal(guard.lookup({ requestId: 'req-1' }).phone, '5584888888888', 'segunda consulta ainda encontra');
  assert.equal(guard.lookup({ requestId: 'outro' }), null);
  assert.equal(guard.lookup({}), null);
  assert.equal(guard.pendingCount(), 1);

  guard.resolve({ requestId: 'req-1' });
  assert.equal(guard.lookup({ requestId: 'req-1' }), null);
  assert.equal(guard.pendingCount(), 0);
});
