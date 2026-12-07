import test from 'node:test';
import assert from 'node:assert/strict';
import { COMMANDS, matchCommand, runCommand } from '../src/commands/index.js';
import { resetHumidityLookup } from '../src/commands/ambiente.js';
import { TOPICS } from '../src/topics.js';
import { defaultStates, makeBase, startFakeHa } from './helpers.js';

const run = (text, base) => {
  const match = matchCommand(text);
  assert.ok(match, `"${text}" deveria ser comando fixo`);
  return runCommand(match, base);
};

test('matchCommand: comandos com /, palavras soltas e frases livres', () => {
  assert.equal(matchCommand('/temperatura').command.name, 'temperatura');
  assert.equal(matchCommand('/Temperatura Externa').args, 'externa');
  assert.equal(matchCommand('Temperatura').command.name, 'temperatura');
  assert.equal(matchCommand('comandos').command.name, 'ajuda');
  assert.equal(matchCommand('/comandos').command.name, 'ajuda');
  assert.equal(matchCommand('Produção!').command.name, 'producao');
  assert.equal(matchCommand('dispositivos offline').args, 'offline');
  assert.equal(matchCommand('hoje').command.name, 'hoje');

  // Linguagem natural e comandos desconhecidos NÃO são sequestrados: vão para a LLM
  assert.equal(matchCommand('Tá quente aí? Liga o ventilador se passar de 28°.'), null);
  assert.equal(matchCommand('temperatura das últimas 3 horas'), null);
  assert.equal(matchCommand('/ligar ventilador'), null);
  assert.equal(matchCommand(''), null);
});

test('/ajuda lista todos os comandos', async () => {
  const base = makeBase();
  const result = await run('/ajuda', base);
  assert.equal(result.status, 'ok');
  for (const c of COMMANDS) assert.ok(result.text.includes(c.usage), `faltou ${c.usage}`);
});

test('/temperatura: interno via HA + externo via cache MQTT', async () => {
  resetHumidityLookup();
  const ha = await startFakeHa();
  try {
    const base = makeBase({ haUrl: ha.url });
    base.cache.set(TOPICS.externalTelemetry, JSON.stringify({ temperatura: 29.84, umidade: 72 }), { retain: true });

    const result = await run('/temperatura', base);
    assert.equal(result.status, 'ok');
    assert.match(result.text, /Temperatura: 27,4 °C/);
    assert.match(result.text, /Umidade: 61 %/); // descoberta automática do sensor de umidade
    assert.match(result.text, /Temperatura: 29,8 °C/);
    assert.match(result.text, /Umidade: 72 %/);
    assert.match(result.text, /Fonte: MQTT/);
    assert.ok(result.actions.some((a) => a.startsWith('ha_api:GET /api/states/sensor.temperatura_ambiente_virtual')));
    assert.ok(result.actions.includes(`mqtt_cache:${TOPICS.externalTelemetry}`));
  } finally {
    await ha.close();
  }
});

test('/temperatura externa usa weather.home quando não há cache; unavailable não vira 0', async () => {
  const states = defaultStates();
  states.find((s) => s.entity_id === 'sensor.temperatura_ambiente_virtual').state = 'unavailable';
  const ha = await startFakeHa({ states });
  try {
    const base = makeBase({ haUrl: ha.url });
    const ext = await run('/temperatura externa', base);
    assert.match(ext.text, /31,2 °C/);
    assert.match(ext.text, /Home Assistant \(weather\.home\)/);

    const both = await run('temperatura', base);
    assert.match(both.text, /Temperatura: indisponível \(estado: unavailable\)/);
  } finally {
    await ha.close();
  }
});

test('/producao soma Solarman + Sungrow e sinaliza inversor indisponível', async () => {
  const ha = await startFakeHa();
  try {
    const base = makeBase({ haUrl: ha.url });
    const ok = await run('/producao', base);
    assert.match(ok.text, /Total: \*12,33 kWh\*/); // 5,1 + 7,234 = 12,334
    assert.match(ok.text, /Solarman: 5,10 kWh/);
    assert.match(ok.text, /Sungrow: 7,23 kWh/);
  } finally {
    await ha.close();
  }

  const states = defaultStates();
  states.find((s) => s.entity_id === 'sensor.external_area_inverter_today_production').state = 'unknown';
  const ha2 = await startFakeHa({ states });
  try {
    const partial = await run('/producao', makeBase({ haUrl: ha2.url }));
    assert.match(partial.text, /Total: \*5,10 kWh\*/);
    assert.match(partial.text, /Sungrow: indisponível \(estado: unknown\)/);
    assert.match(partial.text, /Total parcial/);
  } finally {
    await ha2.close();
  }
});

test('/solar mostra potência, estado e horários (com data quando não é de hoje)', async () => {
  const states = defaultStates();
  const today = makeBase().today;
  states.find((s) => s.entity_id === 'input_datetime.solarman_ligou').state = `${today} 06:45:00`;
  const ha = await startFakeHa({ states });
  try {
    const result = await run('/solar', makeBase({ haUrl: ha.url }));
    assert.match(result.text, /\*Solarman\* — 🟢 gerando/);
    assert.match(result.text, /2,10 kW/);
    assert.match(result.text, /\*Sungrow\* — ❔ sem dados/);
    assert.match(result.text, /Ligou: 06:45 · Desligou: 17:30 \(05\/12\)/);
    assert.match(result.text, /Ligou: 06:50/); // input_datetime só com hora
  } finally {
    await ha.close();
  }
});

test('/dispositivos: resumo, offline, domínio e áreas', async () => {
  const ha = await startFakeHa({ areaJson: JSON.stringify([['light.sala', 'Sala'], ['light.quarto', 'Quarto'], ['switch.bomba', 'Sala']]) });
  try {
    const base = makeBase({ haUrl: ha.url });

    const resumo = await run('/dispositivos', base);
    assert.match(resumo.text, /Total: 13 entidades — ⚠️ 2 indisponíveis/);
    assert.match(resumo.text, /• sensor: 6/);

    const off = await run('dispositivos offline', base);
    assert.match(off.text, /Luz do quarto/);
    assert.doesNotMatch(off.text, /Luz da sala/);

    const luzes = await run('/dispositivos luzes', base);
    assert.match(luzes.text, /Luz da sala — on/);

    const areas = await run('/dispositivos areas', base);
    assert.match(areas.text, /Sala — 2 entidades/);
    assert.match(areas.text, /Quarto — 1 entidades \(⚠️ 1 indisponíveis\)/);
    assert.match(areas.text, /Sem área — 10 entidades/);

    const desconhecido = await run('/dispositivos xyz', base);
    assert.match(desconhecido.text, /Nenhuma entidade do domínio "xyz"/);
  } finally {
    await ha.close();
  }
});

test('/hoje usa o cache MQTT do dia e mostra o último lembrete (SKIP não sobrescreve)', async () => {
  const base = makeBase();
  base.cache.set(
    TOPICS.events,
    JSON.stringify({
      timestamp: 'x',
      data: base.today,
      total_eventos: 3,
      eventos: [
        { calendario: 'calendar.a', titulo: 'Reunião', inicio: `${base.today}T14:00:00-03:00`, fim: `${base.today}T15:30:00-03:00` },
        { calendario: 'calendar.holidays_in_brazil', titulo: 'Feriado X', inicio: base.today, fim: base.today },
        { calendario: 'calendar.a', titulo: 'Aula', inicio: `${base.today} 08:00:00`, fim: `${base.today} 10:00:00` },
      ],
    }),
    { retain: true }
  );
  base.cache.set(TOPICS.reminders, JSON.stringify({ titulo: 'Reunião', inicio: `${base.today}T14:00:00-03:00`, calendario: 'calendar.a' }));
  const skipped = base.cache.set(TOPICS.reminders, JSON.stringify({ status: 'SKIP' }));
  assert.equal(skipped, false);
  assert.equal(base.cache.set(TOPICS.reminders, 'SKIP'), false);

  const result = await run('/hoje', base);
  assert.match(result.text, /3 eventos/);
  assert.ok(result.text.indexOf('Feriado X') < result.text.indexOf('Aula'), 'dia inteiro primeiro');
  assert.ok(result.text.indexOf('Aula') < result.text.indexOf('Reunião'), 'ordenado por horário');
  assert.match(result.text, /14:00–15:30 — Reunião/);
  assert.match(result.text, /Dia inteiro — Feriado X _\(Feriados\)_/);
  assert.match(result.text, /Último lembrete:\* Reunião/);
  assert.match(result.text, /Fonte: cache MQTT/);
});

test('/hoje consulta o HA quando o cache é de outro dia ou com "atualizar"; tolera calendário com falha', async () => {
  const base0 = makeBase();
  const ha = await startFakeHa({
    calendars: {
      'calendar.a': [{ start: `${base0.today}T09:00:00-03:00`, end: `${base0.today}T10:00:00-03:00`, summary: 'Consulta' }],
    },
    failCalendars: ['calendar.birthdays'],
  });
  try {
    const base = makeBase({ haUrl: ha.url });
    base.cache.set(TOPICS.events, JSON.stringify({ data: '2020-01-01', eventos: [] }), { retain: true });

    const result = await run('/hoje', base);
    assert.match(result.text, /09:00–10:00 — Consulta/);
    assert.match(result.text, /Home Assistant \(ao vivo\)/);
    assert.match(result.text, /Falhou em 1 calendário/);
    assert.match(result.text, /Nenhum lembrete recebido/);
    assert.ok(result.actions.some((a) => a.includes('calendar/get_events')));

    // "atualizar" ignora o cache do dia
    base.cache.set(TOPICS.events, JSON.stringify({ data: base.today, eventos: [] }));
    const live = await run('hoje atualizar', base);
    assert.match(live.text, /Consulta/);
  } finally {
    await ha.close();
  }
});

test('/hoje sem HA e com cache do dia usa o cache e avisa; sem nenhum dos dois devolve erro claro', async () => {
  const base = makeBase(); // HA não configurado
  base.cache.set(TOPICS.events, JSON.stringify({ data: base.today, eventos: [] }));
  const withCache = await run('/hoje atualizar', base);
  assert.equal(withCache.status, 'ok');
  assert.match(withCache.text, /Nenhum evento para hoje/);
  assert.match(withCache.text, /HA indisponível/);

  const empty = await run('/hoje', makeBase());
  assert.equal(empty.status, 'error');
  assert.match(empty.text, /Home Assistant não configurado/);
});

test('/alertas lista alertas de qualquer subtópico casa/alertas/#', async () => {
  const base = makeBase();
  const none = await run('/alertas', base);
  assert.match(none.text, /Nenhum alerta/);

  base.cache.set('casa/alertas/temperatura', JSON.stringify({ internal_alert: true, internal_temp_c: 31.2, external_alert: false, external_temp_c: 29 }));
  base.cache.set('casa/alertas/bomba_nova', JSON.stringify({ mensagem: 'Nível baixo' }));
  base.cache.set('casa/alertas/texto', 'algo em texto puro');

  const result = await run('/alertas 2', base);
  assert.match(result.text, /Últimos 2 alertas/);
  assert.match(result.text, /texto — algo em texto puro/);
  assert.match(result.text, /bomba_nova — Nível baixo/);
  assert.doesNotMatch(result.text, /interna 31,2/);

  const all = await run('/alertas 10', base);
  assert.match(all.text, /interna 31,2 °C ⚠️ · externa 29,0 °C/);
  assert.match((await run('/alertas 99', base)).text, /Uso: \/alertas/);
});

test('/status reporta WhatsApp, MQTT, HA e LLM; erro de token vira mensagem legível', async () => {
  const ha = await startFakeHa();
  try {
    const ok = await run('/status', makeBase({ haUrl: ha.url }));
    assert.match(ok.text, /WhatsApp: ✅ conectado/);
    assert.match(ok.text, /Home Assistant: ✅ API ok/);
    assert.match(ok.text, /IA \(LLM\): ❓/);

    const bad = await run('/status', makeBase({ haUrl: ha.url, token: 'errado' }));
    assert.match(bad.text, /token do Home Assistant inválido/);
    assert.doesNotMatch(bad.text, /errado/); // o token nunca aparece nas mensagens
  } finally {
    await ha.close();
  }
});

test('erro de conexão com o HA vira mensagem de erro (sem lançar exceção)', async () => {
  const base = makeBase({ haUrl: 'http://127.0.0.1:1' });
  const result = await run('/producao', base);
  assert.equal(result.status, 'error');
  assert.match(result.text, /Não consegui executar \/producao/);
});
