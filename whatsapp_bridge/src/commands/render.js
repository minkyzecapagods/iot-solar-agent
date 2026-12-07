/** Lista de comandos fixos formatada para WhatsApp (usada em /ajuda e no aviso de falha da LLM) */
export function renderCommandList(commands) {
  const lines = commands.map((c) => `${c.usage} — ${c.description}`);
  return [
    '🤖 *Comandos fixos* (funcionam mesmo sem a IA)',
    '',
    ...lines,
    '',
    'Também aceito a palavra solta, ex.: "temperatura", "hoje", "comandos".',
  ].join('\n');
}
