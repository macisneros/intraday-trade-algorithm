/**
 * Activo elegido en el modo básico para «📈 Gráfico» (desde una tarjeta de «🎯 ¿Qué hago ahora?»).
 * Va aparte de las preferencias del gráfico avanzado para no tocarlas.
 */
const CLAVE = 'warren.basico.activoGrafico';
export const EVENTO_VER_GRAFICO = 'warren:ver-grafico';

export function leerActivoGrafico(): string {
  try {
    return window.localStorage.getItem(CLAVE) ?? '';
  } catch {
    return '';
  }
}

export function guardarActivoGrafico(ticker: string): void {
  try {
    window.localStorage.setItem(CLAVE, ticker);
  } catch {
    // Ignorado.
  }
}

/** Guarda el activo y pide a la app abrir la pestaña del gráfico. */
export function verEnGrafico(ticker: string): void {
  guardarActivoGrafico(ticker);
  window.dispatchEvent(new CustomEvent<string>(EVENTO_VER_GRAFICO, { detail: ticker }));
}
