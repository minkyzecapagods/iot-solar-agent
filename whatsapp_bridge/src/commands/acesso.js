/**
 * /desativar e /ativar — o próprio remetente liga e desliga o bot para o seu número.
 * Ambos são idempotentes: repetir o comando não muda nada e só informa o estado atual.
 *
 * Observação: quando o número está desativado, o index.js nem chega a executar
 * outros comandos; só o /ativar passa pelo bloqueio.
 */

function persistNote(result) {
  return result.persisted
    ? ''
    : '\n⚠️ Não consegui gravar essa escolha em disco: ela vale até o bot reiniciar.';
}

export const desativar = {
  name: 'desativar',
  aliases: ['desligar bot', 'pausar'],
  usage: '/desativar',
  description: 'o bot passa a ignorar suas mensagens até você mandar /ativar',
  async run(ctx) {
    const result = await ctx.access.disable(ctx.phone);
    ctx.actions.push(`access:disable:${result.changed ? 'changed' : 'unchanged'}`);
    if (!result.changed) {
      return '⏸️ O bot já estava desativado para o seu número. Envie /ativar para reativar.';
    }
    return `⏸️ Bot desativado para o seu número. Vou ignorar suas mensagens até você enviar /ativar.${persistNote(result)}`;
  },
};

export const ativar = {
  name: 'ativar',
  aliases: ['ligar bot', 'retomar'],
  usage: '/ativar',
  description: 'reativa o bot para o seu número',
  async run(ctx) {
    const result = await ctx.access.enable(ctx.phone);
    ctx.actions.push(`access:enable:${result.changed ? 'changed' : 'unchanged'}`);
    if (!result.changed) {
      return '▶️ O bot já estava ativo para o seu número. Envie /ajuda para ver os comandos.';
    }
    return `▶️ Bot reativado para o seu número. Envie /ajuda para ver os comandos.${persistNote(result)}`;
  },
};
