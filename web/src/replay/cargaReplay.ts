import { useSyncExternalStore } from 'react';

/**
 * Estado global de «cargando la siguiente vela» del ⏪ Modo Replay.
 *
 * - `iniciarPasoReplay` se llama al pulsar ⏮️/⏭️/salto (antes de guardar el nuevo instante).
 * - `pasoReplayAplicado` se llama cuando la API ya guardó el instante: a partir de ahí se espera a que
 *   terminen las lecturas que pintan la pestaña a la vista (contadas por `peticionInicio` en el
 *   cliente) y, tras un breve margen sin peticiones, se da por cargada la vela.
 */
const MARGEN_SIN_PETICIONES_MS = 120;
const MAX_ESPERA_MS = 30_000;

let cargando = false;
let aplicado = false;
/** Lecturas en curso, cada una con las pestañas que la esperan (null = todas). */
const lecturas = new Set<{ pestanas: readonly string[] | null }>();
/** Último inicio o fin de una lectura por pestaña ('*' = las que esperan todas). */
const ultimos = new Map<string, number>();
let pestanaVisible = '';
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

/**
 * Pestañas que no enseñan su información hasta tener esa lectura: solo ellas la esperan con una capa de carga.
 * [] = ninguna (lo de fondo o lo que tiene su propio indicador); null = todas (lecturas cortas de configuración).
 */
export function pestanasQueEsperan(url: string): readonly string[] | null {
  const [ruta, consulta = ''] = url.split('?');
  if (ruta.startsWith('/api/radar/')) return consulta.includes('sin_heatmaps=true') ? ['hoy', 'grafico'] : ['radar'];
  if (/^\/api\/grafico\/[^/]+\/[^/]+\/(fantasma|barrido)$/.test(ruta)) return [];
  if (ruta.startsWith('/api/grafico/')) return ['grafico'];
  if (ruta.startsWith('/api/volumen/')) return ['volumen'];
  if (ruta === '/api/portafolio') return ['portafolio'];
  if (ruta === '/api/senales' || ruta === '/api/senales/calibracion') return ['senales'];
  if (ruta === '/api/posiciones/vista') return ['posiciones'];
  if (/^\/api\/(ia|barrido|portafolio|senales|posiciones|notificaciones|salud|presets|ajustes|sectores)(\/|$)/.test(ruta)) return [];
  return null;
}

/** Empieza una lectura a la API; devuelve la función que la termina. */
export function peticionInicio(url: string): () => void {
  const lectura = { pestanas: pestanasQueEsperan(url) };
  const marcar = () => {
    for (const p of lectura.pestanas ?? ['*']) ultimos.set(p, Date.now());
  };
  lecturas.add(lectura);
  marcar();
  return () => {
    if (lecturas.delete(lectura)) marcar();
  };
}

/** Pestaña que se está viendo: las capas de carga duran lo que tarde ella, no las que están detrás. */
export function fijarPestanaVisible(p: string): void {
  if (p === pestanaVisible) return;
  pestanaVisible = p;
  avisar();
}

/** Avisa cuando cambia la pestaña a la vista; devuelve la función para dejar de escuchar. */
export function alCambiarPestanaVisible(cb: () => void): () => void {
  oyentes.add(cb);
  return () => oyentes.delete(cb);
}

export function leerPestanaVisible(): string {
  return pestanaVisible;
}

/** Lecturas en curso que espera la pestaña (la que se ve, si no se dice otra) y momento del último inicio o fin. */
export function estadoPeticiones(pestana = pestanaVisible): { enCurso: number; ultimoCambio: number } {
  let enCurso = 0;
  for (const l of lecturas) if (l.pestanas === null || (pestana ? l.pestanas.includes(pestana) : l.pestanas.length > 0)) enCurso += 1;
  const cambios = pestana ? [ultimos.get(pestana) ?? 0, ultimos.get('*') ?? 0] : [0, ...ultimos.values()];
  return { enCurso, ultimoCambio: Math.max(...cambios) };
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
  if (temporizador !== null) window.clearInterval(temporizador);
  temporizador = window.setInterval(() => {
    const ahora = Date.now();
    const { enCurso, ultimoCambio } = estadoPeticiones();
    const sinPeticiones = enCurso === 0 && ahora - Math.max(ultimoCambio, inicioAplicado) >= MARGEN_SIN_PETICIONES_MS;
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
