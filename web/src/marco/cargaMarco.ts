import { useSyncExternalStore } from 'react';
import { alCambiarPestanaVisible, estadoPeticiones, leerPestanaVisible } from '../replay/cargaReplay';

/**
 * Estado global de «cargando el marco» tras cambiar el ⏱️ Marco Temporal Global.
 *
 * - `iniciarCambioMarco` al elegir un marco (antes de guardarlo).
 * - `cambioMarcoAplicado` cuando la API ya lo guardó: desde ahí se espera a que terminen las lecturas que
 *   pintan la pestaña a la vista (las mismas que cuenta el ⏪ Replay) y, tras un breve margen sin peticiones,
 *   se da por cargado. `cancelarCambioMarco` si no se pudo guardar.
 *
 * Las otras pestañas ya abiertas también se recargan, pero no retienen a la que se ve: si se pasa a una que
 * aún no terminó, la capa vuelve a salir hasta que tenga los datos del marco nuevo.
 */
const PESTANAS = ['radar', 'portafolio', 'volumen', 'grafico', 'senales', 'posiciones', 'hoy'];
const MARGEN_SIN_PETICIONES_MS = 150;
const MAX_ESPERA_MS = 30_000;

let cargando = false;
/** Pestañas que ya tienen los datos del marco nuevo. */
const listas = new Set<string>();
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
  listas.clear();
  cargando = true;
  avisar();
}

export function cambioMarcoAplicado(): void {
  if (!cargando) return;
  inicioAplicado = Date.now();
  if (temporizador !== null) window.clearInterval(temporizador);
  temporizador = window.setInterval(() => {
    const ahora = Date.now();
    const antes = listas.size;
    for (const p of PESTANAS) {
      const { enCurso, ultimoCambio } = estadoPeticiones(p);
      if (enCurso === 0 && ahora - Math.max(ultimoCambio, inicioAplicado) >= MARGEN_SIN_PETICIONES_MS) listas.add(p);
    }
    if (listas.size === PESTANAS.length || ahora - inicioAplicado >= MAX_ESPERA_MS) terminar();
    else if (listas.size !== antes) avisar();
  }, 100);
}

export function cancelarCambioMarco(): void {
  terminar();
}

/** true mientras la pestaña a la vista carga el marco recién elegido (fuera de React). */
export function estaCargandoMarco(): boolean {
  return cargando && !listas.has(leerPestanaVisible());
}

function suscribir(o: () => void) {
  oyentes.add(o);
  const dejar = alCambiarPestanaVisible(o);
  return () => {
    oyentes.delete(o);
    dejar();
  };
}

/** true mientras la pestaña a la vista carga el marco recién elegido. */
export function useCargaMarco(): boolean {
  return useSyncExternalStore(suscribir, estaCargandoMarco);
}
