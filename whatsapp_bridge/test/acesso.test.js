import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'fs';
import os from 'os';
import path from 'path';
import { createAccessStore } from '../src/access/accessStore.js';
import { matchCommand, runCommand } from '../src/commands/index.js';
import { makeBase } from './helpers.js';

const tmpFile = () => path.join(fs.mkdtempSync(path.join(os.tmpdir(), 'access-')), 'data', 'disabled_numbers.json');

test('store: disable/enable são idempotentes e só gravam quando algo muda', async () => {
  const file = tmpFile();
  const store = createAccessStore({ file });

  assert.equal(store.isDisabled('5584999999999'), false);
  assert.deepEqual(await store.enable('5584999999999'), { changed: false, persisted: true }); // já ativo
  assert.equal(fs.existsSync(file), false, 'enable sem mudança não grava nada');

  assert.deepEqual(await store.disable('+55 (84) 99999-9999'), { changed: true, persisted: true });
  assert.equal(store.isDisabled('5584999999999'), true);
  const since = store.since('5584999999999');
  const mtime = fs.statSync(file).mtimeMs;

  await new Promise((r) => setTimeout(r, 15));
  assert.deepEqual(await store.disable('5584999999999'), { changed: false, persisted: true }); // repetido
  assert.equal(store.since('5584999999999'), since, 'a data original é preservada');
  assert.equal(fs.statSync(file).mtimeMs, mtime, 'repetir /desativar não regrava o arquivo');

  assert.deepEqual(await store.enable('5584999999999'), { changed: true, persisted: true });
  assert.deepEqual(await store.enable('5584999999999'), { changed: false, persisted: true });
  assert.equal(store.isDisabled('5584999999999'), false);
  assert.deepEqual(JSON.parse(fs.readFileSync(file, 'utf8')), { disabled: {} });
});

test('store: estado sobrevive a reinício; números são independentes', async () => {
  const file = tmpFile();
  const a = createAccessStore({ file });
  await a.disable('5584111111111');
  await a.disable('5584222222222');
  await a.enable('5584222222222');
  await a.flush();

  const b = createAccessStore({ file }); // "reiniciou"
  assert.equal(b.isDisabled('5584111111111'), true);
  assert.equal(b.isDisabled('5584222222222'), false);
  assert.deepEqual(b.list(), ['5584111111111']);
  assert.equal(fs.existsSync(`${file}.tmp`), false, 'sem arquivo temporário sobrando');
});

test('store: comandos simultâneos do mesmo número mudam o estado uma única vez', async () => {
  const store = createAccessStore({ file: tmpFile() });
  const results = await Promise.all([store.disable('55841'), store.disable('55841'), store.disable('55841')]);
  assert.equal(results.filter((r) => r.changed).length, 1);
  const off = await Promise.all([store.enable('55841'), store.enable('55841')]);
  assert.equal(off.filter((r) => r.changed).length, 1);
  assert.equal(store.isDisabled('55841'), false);
});

test('store: arquivo corrompido é preservado e o bot sobe com lista vazia', () => {
  const file = tmpFile();
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(file, '{ isso não é json');
  const original = console.error;
  console.error = () => {};
  try {
    const store = createAccessStore({ file });
    assert.deepEqual(store.list(), []);
  } finally {
    console.error = original;
  }
  assert.ok(fs.readdirSync(path.dirname(file)).some((f) => f.includes('.corrupt-')));
});

test('store: falha ao gravar mantém o estado em memória e avisa persisted=false', async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'access-'));
  const blocker = path.join(dir, 'arquivo');
  fs.writeFileSync(blocker, 'x'); // um arquivo no lugar da pasta impede o mkdir
  const original = console.error;
  console.error = () => {};
  try {
    const store = createAccessStore({ file: path.join(blocker, 'sub', 'd.json') });
    const result = await store.disable('55841');
    assert.deepEqual(result, { changed: true, persisted: false });
    assert.equal(store.isDisabled('55841'), true);
  } finally {
    console.error = original;
  }
});

test('matchCommand reconhece /ativar e /desativar sem sequestrar frases livres', () => {
  assert.equal(matchCommand('/desativar').command.name, 'desativar');
  assert.equal(matchCommand('/Ativar!').command.name, 'ativar');
  assert.equal(matchCommand('desativar').command.name, 'desativar');
  assert.equal(matchCommand('ativar').command.name, 'ativar');
  assert.equal(matchCommand('/ativar@bot').command.name, 'ativar');

  assert.equal(matchCommand('ativar o ventilador da sala'), null);
  assert.equal(matchCommand('desativar alarme'), null);
  assert.equal(matchCommand('/ativar tudo agora')?.args, 'tudo agora'); // slash aceita args, o comando os ignora
});

test('comandos /desativar e /ativar: idempotentes, mensagens distintas e ações auditáveis', async () => {
  const base = { ...makeBase(), access: createAccessStore({ file: tmpFile() }) };
  const run = (text) => runCommand(matchCommand(text), base);

  const first = await run('/desativar');
  assert.match(first.text, /Bot desativado para o seu número/);
  assert.deepEqual(first.actions, ['local:desativar', 'access:disable:changed']);
  assert.equal(base.access.isDisabled(base.phone), true);

  const again = await run('/desativar');
  assert.match(again.text, /já estava desativado/);
  assert.ok(again.actions.includes('access:disable:unchanged'));
  assert.equal(again.status, 'ok');
  assert.equal(base.access.isDisabled(base.phone), true);

  const on = await run('/ativar');
  assert.match(on.text, /Bot reativado/);
  assert.ok(on.actions.includes('access:enable:changed'));

  const onAgain = await run('/ativar');
  assert.match(onAgain.text, /já estava ativo/);
  assert.ok(onAgain.actions.includes('access:enable:unchanged'));
  assert.equal(base.access.isDisabled(base.phone), false);

  const help = await run('/ajuda');
  assert.match(help.text, /\/desativar/);
  assert.match(help.text, /\/ativar/);
});
