import { useSyncExternalStore } from 'react';
import { estadoPeticiones } from '../replay/cargaReplay';

/**
 * Bloqueo general de la interfaz mientras dura una tarea larga (p. ej. el 🌅 Escáner Pre-Market):
 * capa con spinner sobre las pestañas y selectores de la cabecera (modo, marco) desactivados.
 * Admite varias tareas a la vez: se ve el texto de la última y se quita al terminar todas.
 */
let tareas: { id: number; texto: string }[] = [];
let siguienteId = 1;
const oyentes = new Set<() => void>();

function avisar() {
  for (const o of oyentes) o();
}

/** Empieza a bloquear con `texto`; devuelve la función que lo termina (llamarla en `finally`). */
export function iniciarBloqueoUi(texto: string): () => void {
  const id = siguienteId++;
  tareas = [...tareas, { id, texto }];
  avisar();
  let terminado = false;
  return () => {
    if (terminado) return;
    terminado = true;
    tareas = tareas.filter((t) => t.id !== id);
    avisar();
  };
}

/**
 * Llama a `fin` cuando terminan las lecturas a la API que pintan una pestaña (tras un breve margen sin
 * peticiones), o a los `maxMs` como mucho. Sin `pestana`, la que se esté viendo: lo que recargan las demás o lo
 * de fondo no retiene la pantalla.
 */
export function terminarAlCalmarse(fin: () => void, pestana?: string, maxMs = 30_000): void {
  const inicio = Date.now();
  const id = window.setInterval(() => {
    const ahora = Date.now();
    const { enCurso, ultimoCambio } = estadoPeticiones(pestana);
    if ((enCurso === 0 && ahora - Math.max(ultimoCambio, inicio) >= 150) || ahora - inicio >= maxMs) {
      window.clearInterval(id);
      fin();
    }
  }, 100);
}

/** true mientras hay alguna tarea bloqueando (fuera de React). */
export function estaBloqueadaUi(): boolean {
  return tareas.length > 0;
}

function suscribir(o: () => void) {
  oyentes.add(o);
  return () => {
    oyentes.delete(o);
  };
}

/** Texto de la tarea que bloquea la interfaz, o null si no hay ninguna. */
export function useBloqueoUi(): string | null {
  return useSyncExternalStore(suscribir, () => (tareas.length ? tareas[tareas.length - 1].texto : null));
}
