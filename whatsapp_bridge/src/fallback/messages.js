import { renderCommandList } from '../commands/render.js';

/** Aviso curto de IA indisponível + lista de comandos fixos */
export function buildFallbackMessage(commands, reason) {
  return [
    `⚠️ A IA está indisponível no momento (${reason}).`,
    'Não reconheci sua mensagem como um comando fixo, mas estes funcionam sem IA:',
    '',
    renderCommandList(commands),
  ].join('\n');
}
