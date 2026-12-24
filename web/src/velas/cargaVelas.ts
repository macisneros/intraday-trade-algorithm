import { useSyncExternalStore } from 'react';
import { obtenerEstadoGlobal } from '../api/cliente';

/**
 * Estado global de «descargando velas» tras cambiar un ajuste que obliga a recargarlas (horario extendido,
 * historial, solo velas cerradas o activos). Vive fuera de los componentes para que la espera siga (y se
 * vea) aunque se cierre la barra de ajustes o se pase al modo básico.
 *
 * Termina cuando llega el aviso del WebSocket (`terminarEsperaVelas`) o cuando el sondeo detecta una
 * descarga nueva; si tarda demasiado, se deja de esperar y se avisa (`useVelasSinRespuesta`) hasta que lleguen.
 */
const SONDEO_MS = 1500;
const MAX_ESPERA_MS = 60_000;

let esperando = false;
let sinRespuesta = false;
let descAntes: number | null = null;
let inicio = 0;
let temporizador: number | null = null;
const oyentes = new Set<() => void>();
const alTerminar = new Set<() => void>();

function avisar() {
  for (const o of oyentes) o();
}

function parar(): void {
  if (temporizador !== null) {
    window.clearInterval(temporizador);
    temporizador = null;
  }
  if (esperando) {
    esperando = false;
    avisar();
  }
}

/** Quita el aviso de que no llegaron velas. */
export function descartarSinRespuesta(): void {
  if (!sinRespuesta) return;
  sinRespuesta = false;
  avisar();
}

/** Velas nuevas publicadas: deja de esperar y avisa (las pantallas se recargan). */
export function terminarEsperaVelas(): void {
  if (!esperando && !sinRespuesta) return;
  parar();
  descartarSinRespuesta();
  window.dispatchEvent(new CustomEvent('warren:config-actualizada'));
  for (const cb of Array.from(alTerminar)) {
    try {
      cb();
    } catch {
      // Un oyente con error no impide avisar a los demás.
    }
  }
}

/** Empieza a esperar velas nuevas. `descargadoEn`: marca de la descarga vigente antes del cambio. */
export function iniciarEsperaVelas(descargadoEn: number | null): void {
  descAntes = descargadoEn;
  inicio = Date.now();
  descartarSinRespuesta();
  if (temporizador !== null) window.clearInterval(temporizador);
  if (!esperando) {
    esperando = true;
    avisar();
  }
  temporizador = window.setInterval(() => {
    if (Date.now() - inicio > MAX_ESPERA_MS) {
      sinRespuesta = true;
      parar();
      return;
    }
    obtenerEstadoGlobal()
      .then((eg) => {
        if (!esperando) return;
        if (descAntes !== null && eg.descargado_en != null && eg.descargado_en !== descAntes) terminarEsperaVelas();
      })
      .catch(() => {});
  }, SONDEO_MS);
}

/** Llama a `cb` cada vez que terminan de cargar las velas. Devuelve la función para dejar de escuchar. */
export function alTerminarEsperaVelas(cb: () => void): () => void {
  alTerminar.add(cb);
  return () => alTerminar.delete(cb);
}

function suscribir(cb: () => void) {
  oyentes.add(cb);
  return () => oyentes.delete(cb);
}

/** true mientras se esperan velas nuevas (fuera de React). */
export function estaEsperandoVelas(): boolean {
  return esperando;
}

/** true mientras se esperan velas nuevas. */
export function useEsperandoVelas(): boolean {
  return useSyncExternalStore(suscribir, () => esperando);
}

/** true si se dejó de esperar sin que llegaran velas nuevas. */
export function useVelasSinRespuesta(): boolean {
  return useSyncExternalStore(suscribir, () => sinRespuesta);
}
