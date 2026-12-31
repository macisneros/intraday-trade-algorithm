/**
 * 💼 Con qué cuenta trabaja esta pestaña del navegador. Cada cuenta recuerda lo suyo (pestaña, filtros, filas por página…): como
 * todas se abren en la misma dirección, al cambiar se guarda lo de una y se pone lo de la otra.
 */
export interface Cuenta {
  id: string;
  nombre: string;
  archivada: boolean;
  /** Posiciones reales abiertas; `null` si no se pudieron leer. */
  abiertas: number | null;
}

export interface CuentasResponse {
  /** La de la app que está en marcha. */
  actual: string;
  /** La elegida: distinta de `actual` mientras la app vuelve a arrancar. */
  activa: string;
  cuentas: Cuenta[];
  puede_cambiar: boolean;
  creada?: string;
}

const PRINCIPAL = 'principal';
const DE_QUIEN = 'cuentas.actual';
const GUARDADO = 'cuentas.guardado.';

let actual = '';

export const cuentaActual = () => actual;

function clavesDe(almacen: Storage): string[] {
  return Array.from({ length: almacen.length }, (_, i) => almacen.key(i) ?? '').filter((k) => k && !k.startsWith('cuentas.'));
}

/** Deja en el navegador lo que recordaba esa cuenta. Hay que llamarla antes de cargar la app, que lo lee al empezar. */
export function prepararAlmacen(id: string): void {
  actual = id;
  try {
    const local = window.localStorage;
    const previa = local.getItem(DE_QUIEN) ?? PRINCIPAL;
    if (previa !== id) {
      const claves = clavesDe(local);
      local.setItem(GUARDADO + previa, JSON.stringify(Object.fromEntries(claves.map((k) => [k, local.getItem(k)]))));
      claves.forEach((k) => local.removeItem(k));
      const suyo = JSON.parse(local.getItem(GUARDADO + id) ?? '{}') as Record<string, string>;
      Object.entries(suyo).forEach(([k, v]) => local.setItem(k, v));
    }
    local.setItem(DE_QUIEN, id);
    const sesion = window.sessionStorage;
    if ((sesion.getItem(DE_QUIEN) ?? PRINCIPAL) !== id) clavesDe(sesion).forEach((k) => sesion.removeItem(k));
    sesion.setItem(DE_QUIEN, id);
  } catch {
    // Sin almacenamiento, o lleno: la cuenta se abre igual, sin recordar filtros ni pestaña.
  }
}

/** Cada petición dice de qué cuenta es. Si la app ya está con otra (se cambió en otra pestaña), se recarga esta. */
export function vigilarCuenta(recargar: () => void = () => window.location.reload()): void {
  const original = window.fetch.bind(window);
  window.fetch = async (entrada, opciones) => {
    if (typeof entrada !== 'string' || !entrada.startsWith('/api/')) return original(entrada, opciones);
    const cabeceras = new Headers(opciones?.headers);
    cabeceras.set('X-Cuenta', actual);
    const r = await original(entrada, { ...opciones, headers: cabeceras });
    if (r.status === 409 && r.headers.get('X-Motivo') === 'cuenta') recargar();
    return r;
  };
  window.addEventListener('storage', (e) => {
    if (e.key === DE_QUIEN && e.newValue && e.newValue !== actual) recargar();
  });
}
