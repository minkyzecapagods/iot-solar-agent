// Tópicos MQTT fixos do ecossistema (os de entrada/saída do bot vêm do .env).
export const TOPICS = Object.freeze({
  solarClose: 'casa/solar/fechamento_dia',
  reminders: 'casa/agenda/lembretes',
  events: 'casa/agenda/eventos',
  alertsPrefix: 'casa/alertas/',
  alertsWildcard: 'casa/alertas/#',
  externalTelemetry: 'casa/ambiente/externo/telemetria',
  externalStatus: 'casa/ambiente/externo/status',
  internalStatus: 'casa/ambiente/interno/status',
});
