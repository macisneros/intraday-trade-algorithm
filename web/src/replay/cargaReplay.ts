import { useSyncExternalStore } from 'react';

/**
 * Estado global de «cargando la siguiente vela» del ⏪ Modo Replay.
 *
 * - `iniciarPasoReplay` se llama al pulsar ⏮️/⏭️/salto (antes de guardar el nuevo instante).
 * - `pasoReplayAplicado` se llama cuando la API ya guardó el instante: a partir de ahí se espera a que
 *   terminen las lecturas que lanzan las pestañas (contadas por `peticionInicio`/`peticionFin` en el
 *   cliente) y, tras un breve margen sin peticiones, se da por cargada la vela.
 */
const MARGEN_SIN_PETICIONES_MS = 120;
const MAX_ESPERA_MS = 30_000;

let cargando = false;
let aplicado = false;
let enCurso = 0;
let ultimoCambio = 0;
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
  aplicado = false;
  if (cargando) {
    cargando = false;
    avisar();
  }
}

export function peticionInicio(): void {
  enCurso += 1;
  ultimoCambio = Date.now();
}

export function peticionFin(): void {
  enCurso = Math.max(0, enCurso - 1);
  ultimoCambio = Date.now();
}

/** Lecturas a la API en curso y momento del último inicio/fin (los usa también la carga de cambio de marco). */
export function estadoPeticiones(): { enCurso: number; ultimoCambio: number } {
  return { enCurso, ultimoCambio };
}

export function iniciarPasoReplay(): void {
  aplicado = false;
  if (!cargando) {
    cargando = true;
    avisar();
  }
}

export function pasoReplayAplicado(): void {
  if (!cargando) return;
  aplicado = true;
  inicioAplicado = Date.now();
  ultimoCambio = Date.now();
  if (temporizador !== null) window.clearInterval(temporizador);
  temporizador = window.setInterval(() => {
    const ahora = Date.now();
    const sinPeticiones = enCurso === 0 && ahora - ultimoCambio >= MARGEN_SIN_PETICIONES_MS;
    if ((aplicado && sinPeticiones) || ahora - inicioAplicado >= MAX_ESPERA_MS) terminar();
  }, 100);
}

export function cancelarPasoReplay(): void {
  terminar();
}

function suscribir(o: () => void) {
  oyentes.add(o);
  return () => {
    oyentes.delete(o);
  };
}

/** `true` mientras se carga la siguiente vela del Replay. */
export function useCargaReplay(): boolean {
  return useSyncExternalStore(suscribir, () => cargando);
}
