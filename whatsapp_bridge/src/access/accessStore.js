import fs from 'fs';
import path from 'path';

const digits = (value) => String(value ?? '').replace(/\D/g, '');

/**
 * Lista de números que desativaram o bot (/desativar), guardada em disco para
 * sobreviver a reinícios.
 *
 * disable() e enable() são idempotentes: devolvem { changed } e só alteram
 * (e regravam) o estado quando ele realmente muda. A mudança em memória é
 * síncrona, então dois comandos simultâneos do mesmo número nunca divergem;
 * a gravação em disco é serializada e atômica (arquivo temporário + rename).
 */
export function createAccessStore({ file }) {
  const disabled = new Map(); // phone -> ISO de quando foi desativado
  let chain = Promise.resolve();

  function load() {
    if (!fs.existsSync(file)) return;
    try {
      const data = JSON.parse(fs.readFileSync(file, 'utf8'));
      for (const [phone, since] of Object.entries(data.disabled ?? {})) {
        const key = digits(phone);
        if (key) disabled.set(key, String(since));
      }
    } catch (err) {
      // Preserva o arquivo ilegível para análise e segue com a lista vazia
      const backup = `${file}.corrupt-${Date.now()}`;
      try {
        fs.renameSync(file, backup);
      } catch {
        /* sem permissão para renomear: segue mesmo assim */
      }
      console.error(`[ACCESS] ${file} ilegível (${err.message}); salvo como ${backup}. Iniciando sem números desativados.`);
    }
  }

  function persist() {
    const snapshot = JSON.stringify({ disabled: Object.fromEntries(disabled) }, null, 2);
    const run = async () => {
      await fs.promises.mkdir(path.dirname(file), { recursive: true });
      const tmp = `${file}.tmp`;
      await fs.promises.writeFile(tmp, snapshot, 'utf8');
      await fs.promises.rename(tmp, file);
    };
    const result = chain.then(run);
    chain = result.catch(() => {}); // uma falha não trava as gravações seguintes
    return result;
  }

  load();

  return {
    file,

    isDisabled: (phone) => disabled.has(digits(phone)),

    since: (phone) => disabled.get(digits(phone)) ?? null,

    list: () => [...disabled.keys()],

    /** → { changed: boolean, persisted: boolean } */
    async disable(phone) {
      const key = digits(phone);
      if (disabled.has(key)) return { changed: false, persisted: true };
      disabled.set(key, new Date().toISOString());
      return { changed: true, persisted: await persist().then(() => true, (err) => (console.error('[ACCESS] erro ao gravar:', err.message), false)) };
    },

    /** → { changed: boolean, persisted: boolean } */
    async enable(phone) {
      const key = digits(phone);
      if (!disabled.has(key)) return { changed: false, persisted: true };
      disabled.delete(key);
      return { changed: true, persisted: await persist().then(() => true, (err) => (console.error('[ACCESS] erro ao gravar:', err.message), false)) };
    },

    /** Aguarda as gravações pendentes (use antes de encerrar o processo) */
    flush: () => chain,
  };
}
