import fs from 'fs';
import makeWASocket, {
  DisconnectReason,
  useMultiFileAuthState,
  fetchLatestBaileysVersion,
  Browsers,
  jidNormalizedUser,
  generateMessageIDV2,
} from '@whiskeysockets/baileys';
import qrcode from 'qrcode-terminal';
import pino from 'pino';

const MAX_QUEUE = 50;
const IMAGE_CAPTION_LIMIT = 1000;

function extractPhone(jid = '') {
  return String(jid || '').split('@')[0].split(':')[0].replace(/\D/g, '');
}

function extractText(msg) {
  return (
    msg.message?.conversation ||
    msg.message?.extendedTextMessage?.text ||
    msg.message?.imageMessage?.caption ||
    ''
  ).trim();
}

/**
 * Ponte com o WhatsApp (Baileys): conexão, reconexão, fila de saída e controle de eco.
 *
 *  onMessage({ phone, remoteJid, text })      → mensagem de número autorizado
 *  onUnauthorized({ phone, text })            → mensagem de número fora de ALLOWED_NUMBERS
 *
 *  send(phone, text, meta?) → { status: 'sent' | 'queued' | 'failed', sentAt?, id? }
 *    Se o WhatsApp não estiver conectado a mensagem entra na fila (outboundQueue) e é enviada
 *    ao conectar; nesse caso meta.onFlushed({ status: 'sent' | 'failed' }) avisa o resultado.
 */
export function createWhatsAppClient({
  authDir,
  pairingNumber,
  allowedNumbers = [],
  debug = false,
  onMessage,
  onUnauthorized,
}) {
  let sock = null;
  let waReady = false; // true só quando connection === 'open'
  let isStarting = false;
  let reconnectTimer = null;

  // Mensagens que chegaram enquanto o WhatsApp estava desconectado
  const outboundQueue = [];

  // IDs das mensagens enviadas pelo próprio bot (evita processar o eco no chat "Você")
  const sentByBot = new Set();

  function rememberSent(id) {
    if (!id) return;
    sentByBot.add(id);
    if (sentByBot.size > 200) {
      sentByBot.delete(sentByBot.values().next().value);
    }
  }

  /**
   * Descobre para qual JID enviar.
   * - Próprio número da conta pareada: usa o JID da sessão (cai no chat "Você").
   * - Outros: pergunta ao WhatsApp o JID real (resolve o 9º dígito de números brasileiros).
   */
  async function resolveJid(s, phone) {
    const selfJid = s.user?.id ? jidNormalizedUser(s.user.id) : null;
    const selfPhone = extractPhone(selfJid || '');

    if (selfJid && phone === selfPhone) {
      return selfJid;
    }

    const results = await s.onWhatsApp(`${phone}@s.whatsapp.net`);
    const hit = Array.isArray(results) ? results.find((r) => r.exists) : null;
    if (!hit) {
      throw new Error(`Número ${phone} não existe no WhatsApp (onWhatsApp retornou vazio)`);
    }
    return hit.jid;
  }

  async function send(phone, text, meta = {}) {
    const s = sock;
    if (!s || !waReady) {
      if (outboundQueue.length < MAX_QUEUE) {
        outboundQueue.push({ phone, text, meta });
        console.warn(
          `[MQTT -> WhatsApp] WhatsApp ainda não está conectado; mensagem enfileirada (${outboundQueue.length}).`
        );
        return { status: 'queued' };
      }
      console.warn('[MQTT -> WhatsApp] Fila cheia, mensagem descartada.');
      return { status: 'failed', error: 'fila de saída cheia' };
    }

    const jid = await resolveJid(s, phone);

    // Gera o ID antes de enviar e registra ANTES, para o eco nunca virar "entrada"
    const sendOne = (content) => {
      const messageId = generateMessageIDV2(s.user?.id);
      rememberSent(messageId);
      return s.sendMessage(jid, content, { messageId });
    };

    let sent;
    if (meta.image?.buffer) {
      // Legenda de imagem tem limite; textos longos vão numa mensagem separada, logo após a imagem
      const captionFits = text.length <= IMAGE_CAPTION_LIMIT;
      sent = await sendOne({
        image: meta.image.buffer,
        mimetype: meta.image.mimetype,
        caption: captionFits ? text : '',
      });
      if (text && !captionFits) await sendOne({ text });
    } else {
      sent = await sendOne({ text });
    }
    console.log(
      `[MQTT -> WhatsApp] (${meta.topic ?? '-'}) enviado para ${phone} via ${jid} | id=${sent?.key?.id}` +
        (meta.image?.buffer ? ` | imagem ${Math.round(meta.image.buffer.length / 1024)} KB` : '')
    );
    return { status: 'sent', id: sent?.key?.id, sentAt: new Date().toISOString() };
  }

  async function flushQueue() {
    while (outboundQueue.length > 0 && waReady) {
      const item = outboundQueue.shift();
      try {
        const result = await send(item.phone, item.text, item.meta);
        if (result.status !== 'queued') item.meta.onFlushed?.(result);
      } catch (err) {
        console.error('Erro ao enviar mensagem da fila:', err.message);
        item.meta.onFlushed?.({ status: 'failed', error: err.message });
      }
    }
  }

  function scheduleReconnect(delayMs = 5000) {
    if (reconnectTimer) return;
    reconnectTimer = setTimeout(() => {
      reconnectTimer = null;
      startBridge();
    }, delayMs);
  }

  async function startBridge() {
    if (isStarting) return;
    isStarting = true;

    try {
      const { state, saveCreds } = await useMultiFileAuthState(authDir);

      let version;
      try {
        const latest = await fetchLatestBaileysVersion();
        version = latest.version;
      } catch {
        version = undefined;
      }

      // Socket local: handlers de sockets antigos nunca mexem no estado do novo
      const s = makeWASocket({
        ...(version ? { version } : {}),
        auth: state,
        browser: Browsers.ubuntu('Chrome'),
        logger: pino({ level: 'silent' }),
        connectTimeoutMs: 60000,
        markOnlineOnConnect: false, // não "rouba" as notificações do celular
      });
      sock = s;
      waReady = false;

      // Garante um único pedido de código por socket
      let pairingRequested = false;

      s.ev.on('creds.update', saveCreds);

      s.ev.on('connection.update', async ({ connection, lastDisconnect, qr }) => {
        if (s !== sock) return; // evento de socket antigo

        // O evento "qr" indica que o socket está pronto para parear
        if (qr && !s.authState.creds.registered) {
          if (pairingNumber) {
            if (!pairingRequested) {
              pairingRequested = true;
              try {
                const code = await s.requestPairingCode(pairingNumber);
                console.log('Código de pareamento:', code);
                console.log(
                  'No celular: Aparelhos conectados > Conectar um aparelho > Conectar com número de telefone.'
                );
              } catch (err) {
                pairingRequested = false;
                console.error('Erro ao gerar código de pareamento:', err);
              }
            }
          } else {
            console.log('Escaneie o QR Code abaixo no WhatsApp:');
            qrcode.generate(qr, { small: true });
          }
        }

        if (connection === 'close') {
          waReady = false;
          const err = lastDisconnect?.error;
          const statusCode = err?.output?.statusCode ?? err?.statusCode;
          const shouldReconnect = statusCode !== DisconnectReason.loggedOut;

          console.log('Conexão WhatsApp fechada. Código:', statusCode, '| Reconectar:', shouldReconnect);

          if (shouldReconnect) {
            scheduleReconnect(5000);
          } else {
            console.log('Sessão encerrada (loggedOut). Limpando credenciais e gerando novo pareamento.');
            if (fs.existsSync(authDir)) {
              fs.rmSync(authDir, { recursive: true, force: true });
            }
            scheduleReconnect(3000);
          }
        } else if (connection === 'open') {
          waReady = true;
          console.log(
            `WhatsApp conectado com sucesso. user.id=${s.user?.id} user.lid=${s.user?.lid ?? '(n/d)'}`
          );
          flushQueue();
        }
      });

      s.ev.on('messages.upsert', async ({ type, messages }) => {
        if (s !== sock) return;

        const selfPhone = extractPhone(s.user?.id);
        const selfLid = extractPhone(s.user?.lid);

        for (const msg of messages) {
          try {
            if (debug) {
              console.log(
                `[DEBUG upsert] type=${type} fromMe=${msg.key.fromMe} remoteJid=${msg.key.remoteJid} alt=${msg.key.remoteJidAlt ?? '-'} id=${msg.key.id}`
              );
            }

            if (!msg.message) continue;

            const remoteJid = msg.key.remoteJid || '';
            if (remoteJid.endsWith('@g.us') || remoteJid === 'status@broadcast') {
              continue;
            }

            // Se o chat vier como LID, prefere o número (PN) quando disponível
            const pnJid = remoteJid.endsWith('@lid') ? msg.key.remoteJidAlt || remoteJid : remoteJid;
            let phone = extractPhone(pnJid);

            if (msg.key.fromMe) {
              // Só aceita o que você escreve no chat "Você" (mensagem para si mesma)
              const isSelfChat =
                phone === selfPhone ||
                extractPhone(remoteJid) === selfPhone ||
                (selfLid && extractPhone(remoteJid) === selfLid);
              if (!isSelfChat) continue;
              if (sentByBot.has(msg.key.id)) continue;

              // Ignora histórico antigo sincronizado
              const ts = Number(msg.messageTimestamp) || 0;
              if (Date.now() / 1000 - ts > 60) continue;

              phone = selfPhone;
            } else if (type !== 'notify') {
              continue;
            }

            const text = extractText(msg);
            if (!text) continue;

            if (allowedNumbers.length > 0 && !allowedNumbers.includes(phone)) {
              console.warn(`[BLOQUEADO] Número não autorizado: ${phone}`);
              Promise.resolve()
                .then(() => onUnauthorized?.({ phone, text }))
                .catch((err) => console.error('Erro ao registrar acesso não autorizado:', err));
              continue;
            }

            // Não bloqueia o loop de eventos do Baileys enquanto o comando consulta o HA
            Promise.resolve()
              .then(() => onMessage({ phone, remoteJid, text }))
              .catch((err) => console.error('Erro ao processar mensagem recebida:', err));
          } catch (err) {
            console.error('Erro ao processar mensagem recebida:', err);
          }
        }
      });
    } catch (err) {
      console.error('Erro ao inicializar socket WhatsApp:', err);
      scheduleReconnect(5000);
    } finally {
      isStarting = false;
    }
  }

  return {
    start: startBridge,
    send,
    isReady: () => waReady,
    queueSize: () => outboundQueue.length,
  };
}
