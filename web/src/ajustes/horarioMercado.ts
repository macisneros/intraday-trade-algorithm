/**
 * ¿Está ahora el mercado en el horario en que el motor avisa? Misma regla que `es_mercado_abierto_ny`
 * (sync_scheduler.py): lunes a viernes, 09:30–16:05 NY, o 04:00–20:05 NY con el horario extendido.
 * Se calcula aquí para que el aviso salga al instante, sin esperar al servidor.
 */
export function mercadoEnHorario(extendido: boolean, ahora: Date = new Date()): boolean {
  const partes = new Intl.DateTimeFormat('en-US', {
    timeZone: 'America/New_York',
    weekday: 'short',
    hour: '2-digit',
    minute: '2-digit',
    hourCycle: 'h23',
  }).formatToParts(ahora);
  const valor = (t: string) => partes.find((p) => p.type === t)?.value ?? '';
  if (valor('weekday') === 'Sat' || valor('weekday') === 'Sun') return false;
  const min = Number(valor('hour')) * 60 + Number(valor('minute'));
  return extendido ? min >= 4 * 60 && min < 20 * 60 + 5 : min >= 9 * 60 + 30 && min < 16 * 60 + 5;
}
