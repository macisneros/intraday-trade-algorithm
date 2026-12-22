import { useSyncExternalStore } from 'react';
import { estadoPeticiones } from '../replay/cargaReplay';

/**
 * Estado global de «cargando el marco» tras cambiar el ⏱️ Marco Temporal Global.
 *
 * - `iniciarCambioMarco` al elegir un marco (antes de guardarlo).
 * - `cambioMarcoAplicado` cuando la API ya lo guardó: desde ahí se espera a que terminen las lecturas que
 *   lanzan las pestañas (las mismas que cuenta el ⏪ Replay) y, tras un breve margen sin peticiones, se da
 *   por cargado. `cancelarCambioMarco` si no se pudo guardar.
 */
const MARGEN_SIN_PETICIONES_MS = 150;
const MAX_ESPERA_MS = 30_000;

let cargando = false;
let inicioAplicado = 0;
let temporizador: number | null = null;
const oyentes = new Set<() => void>();

function avisar() {
  for (const o of oyentes) o();
}

function terminar() {
  if (temporizador !== null) {
    window.clearInterval(temporizador);
    temporizador = null;
  }
  if (cargando) {
    cargando = false;
    avisar();
  }
}

export function iniciarCambioMarco(): void {
  if (temporizador !== null) {
    window.clearInterval(temporizador);
    temporizador = null;
  }
  if (!cargando) {
    cargando = true;
    avisar();
  }
}

export function cambioMarcoAplicado(): void {
  if (!cargando) return;
  inicioAplicado = Date.now();
  if (temporizador !== null) window.clearInterval(temporizador);
  temporizador = window.setInterval(() => {
    const ahora = Date.now();
    const { enCurso, ultimoCambio } = estadoPeticiones();
    const sinPeticiones =
      enCurso === 0 && ahora - Math.max(ultimoCambio, inicioAplicado) >= MARGEN_SIN_PETICIONES_MS;
    if (sinPeticiones || ahora - inicioAplicado >= MAX_ESPERA_MS) terminar();
  }, 100);
}

export function cancelarCambioMarco(): void {
  terminar();
}

/** true mientras se carga el marco recién elegido (fuera de React). */
export function estaCargandoMarco(): boolean {
  return cargando;
}

function suscribir(o: () => void) {
  oyentes.add(o);
  return () => {
    oyentes.delete(o);
  };
}

/** true mientras se carga el marco recién elegido. */
export function useCargaMarco(): boolean {
  return useSyncExternalStore(suscribir, () => cargando);
}
