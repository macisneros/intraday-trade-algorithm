/**
 * Aviso a «🎯 ¿Qué hago ahora?» de que un cambio (p. ej. el estilo de trading) cambia sus señales: recarga
 * con su spinner grande, sin enseñar las tarjetas anteriores mientras llegan las nuevas.
 */
export const EVENTO_RECARGA_SENALES = 'warren:recarga-senales';

export function avisarRecargaSenales(): void {
  window.dispatchEvent(new CustomEvent(EVENTO_RECARGA_SENALES));
}

/** Aviso de que se abrió, cerró o cambió una posición: «¿Qué hago ahora?» recarga sus tarjetas al momento. */
export const EVENTO_POSICIONES_CAMBIADAS = 'warren:posiciones-cambiadas';

export function avisarPosicionesCambiadas(): void {
  window.dispatchEvent(new CustomEvent(EVENTO_POSICIONES_CAMBIADAS));
}
