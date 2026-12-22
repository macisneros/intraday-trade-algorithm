/**
 * Aviso a «🎯 ¿Qué hago ahora?» de que un cambio (p. ej. el estilo de trading) cambia sus señales: recarga
 * con su spinner grande, sin enseñar las tarjetas anteriores mientras llegan las nuevas.
 */
export const EVENTO_RECARGA_SENALES = 'warren:recarga-senales';

export function avisarRecargaSenales(): void {
  window.dispatchEvent(new CustomEvent(EVENTO_RECARGA_SENALES));
}
