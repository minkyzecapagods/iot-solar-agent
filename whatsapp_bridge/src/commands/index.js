import { normalize, truncate } from '../utils/format.js';
import { ativar, desativar } from './acesso.js';
import { alertas } from './alertas.js';
import { hoje } from './agenda.js';
import { temperatura } from './ambiente.js';
import { dispositivos } from './dispositivos.js';
import { producao, solar } from './solar.js';
import { ajuda, status } from './sistema.js';

/** Ordem aqui = ordem exibida em /ajuda */
export const COMMANDS = [temperatura, hoje, alertas, producao, solar, dispositivos, status, desativar, ativar, ajuda].map(
  (command) => ({
    ...command,
    words: [command.name, ...(command.aliases ?? [])].map(normalize),
  })
);

function findByName(name) {
  return COMMANDS.find((command) => command.words.includes(name)) ?? null;
}

/**
 * Descobre se a mensagem é um comando fixo.
 *  - "/nome args": qualquer comando conhecido (slash desconhecido → null, vai para o agente LLM).
 *  - Palavra solta ("temperatura", "comandos"): só se a mensagem INTEIRA for o comando
 *    (ou comando + argumento válido), para nunca sequestrar frases em linguagem natural.
 */
export function matchCommand(text) {
  const normalized = normalize(text).replace(/[!?.,;:\s]+$/, '');
  if (!normalized) return null;

  if (normalized.startsWith('/')) {
    const [head, ...rest] = normalized.slice(1).split(/\s+/);
    const command = findByName(head.split('@')[0]);
    return command ? { command, args: rest.join(' ') } : null;
  }

  for (const command of COMMANDS) {
    for (const word of command.words) {
      if (normalized === word) return { command, args: '' };
      if (command.argPattern && normalized.startsWith(`${word} `)) {
        const args = normalized.slice(word.length + 1).trim();
        if (command.argPattern.test(args)) return { command, args };
      }
    }
  }
  return null;
}

/** Contexto por pedido: registra em `actions` cada leitura de cache e chamada à API do HA */
function buildContext(base, actions) {
  return {
    ...base,
    actions,
    ha: base.ha.scoped(actions),
    cache: {
      get: (topic) => {
        actions.push(`mqtt_cache:${topic}`);
        return base.cache.get(topic);
      },
      alerts: (limit) => {
        actions.push('mqtt_cache:casa/alertas/#');
        return base.cache.alerts(limit);
      },
    },
  };
}

/**
 * Executa um comando e devolve sempre um resultado (nunca lança):
 * { text, actions, understood, status: 'ok' | 'error', error? }
 */
export async function runCommand({ command, args }, base) {
  const actions = [`local:${command.name}`];
  const understood = args ? `${command.name} ${args}` : command.name;
  const ctx = buildContext({ ...base, args, commands: COMMANDS }, actions);

  try {
    const text = await command.run(ctx);
    return { text: truncate(String(text)), actions, understood, status: 'ok' };
  } catch (err) {
    const message = err?.message || String(err);
    return {
      text: `❌ Não consegui executar /${command.name}: ${message}`,
      actions,
      understood,
      status: 'error',
      error: message,
    };
  }
}
