import { MARCOS_TEMPORALES, type BarridoResponse, type PuntoBarrido } from '../api/tipos';

/** Clave del navegador con los marcos marcados para barrer además del de la cabecera. */
export const CLAVE_MARCOS_BARRIDO = 'warren.barrido_marcos';

/** Los otros marcos marcados, del más pequeño al más grande (el de la cabecera va siempre primero, aparte). */
export function colaMarcos(actual: string, marcados: readonly string[]): string[] {
  return MARCOS_TEMPORALES.filter((m) => m !== actual && marcados.includes(m));
}

/** La dirección de un veredicto, o null si no la tiene (ESPERAR…). */
export function direccion(veredicto: string): 'COMPRA' | 'VENTA' | null {
  const v = veredicto.toUpperCase();
  if (v.startsWith('COMPRA')) return 'COMPRA';
  if (v.startsWith('VENTA')) return 'VENTA';
  return null;
}

export interface ZonaAcuerdo {
  direccion: 'COMPRA' | 'VENTA';
  desde: number;
  hasta: number;
}

type Tramo = [number, number];

function cruzar(a: Tramo[], b: Tramo[]): Tramo[] {
  const salida: Tramo[] = [];
  for (const [a0, a1] of a) {
    for (const [b0, b1] of b) {
      const desde = Math.max(a0, b0);
      const hasta = Math.min(a1, b1);
      if (desde <= hasta) salida.push([desde, hasta]);
    }
  }
  return salida.sort((x, y) => x[0] - y[0]);
}

/** Precios en los que todos los marcos dan la misma dirección, según sus tramos (cada uno con su rango). */
export function zonasDeAcuerdo(barridos: readonly BarridoResponse[]): ZonaAcuerdo[] {
  const validos = barridos.filter((b) => b.disponible && b.tramos.length > 0);
  if (validos.length < 2) return [];
  const zonas: ZonaAcuerdo[] = [];
  for (const dir of ['COMPRA', 'VENTA'] as const) {
    let comun: Tramo[] | null = null;
    for (const b of validos) {
      const suyos: Tramo[] = b.tramos.filter((t) => direccion(t.veredicto) === dir).map((t) => [t.desde, t.hasta]);
      comun = comun === null ? suyos : cruzar(comun, suyos);
      if (!comun.length) break;
    }
    for (const [desde, hasta] of comun ?? []) zonas.push({ direccion: dir, desde, hasta });
  }
  return zonas.sort((a, b) => a.desde - b.desde);
}

/** Dónde cae un precio en una franja (0 a 1, al centro de su barra), o null si queda fuera de su rango. */
export function posicionEnFranja(puntos: readonly PuntoBarrido[], precio: number | null): number | null {
  if (precio === null || puntos.length === 0) return null;
  const n = puntos.length;
  const primero = puntos[0].precio;
  const ultimo = puntos[n - 1].precio;
  if (n === 1) return precio === primero ? 0.5 : null;
  const medio = (ultimo - primero) / (n - 1) / 2;
  if (precio < primero - medio || precio > ultimo + medio) return null;
  // La barra más cercana, como el globo: así la marca cae justo en la barra que dice ese veredicto.
  let cercano = 0;
  for (let i = 1; i < n; i++) if (Math.abs(puntos[i].precio - precio) < Math.abs(puntos[cercano].precio - precio)) cercano = i;
  return (cercano + 0.5) / n;
}

const CLAVE_ABRIR = 'warren.barrido_abrir';

/** «↗ Ir a…»: al cambiar de marco, el barrido de ese activo se abre solo en el marco nuevo. */
export function pedirBarridoAlCambiar(ticker: string): void {
  try {
    window.sessionStorage.setItem(CLAVE_ABRIR, ticker);
  } catch {
    // Sin almacenamiento: habrá que abrirlo a mano.
  }
}

/** Si se pidió con «↗ Ir a…» para este activo (sin consumirlo: eso lo hace `olvidarBarridoPedido`). */
export function hayBarridoPedido(ticker: string): boolean {
  try {
    return window.sessionStorage.getItem(CLAVE_ABRIR) === ticker;
  } catch {
    return false;
  }
}

export function olvidarBarridoPedido(): void {
  try {
    window.sessionStorage.removeItem(CLAVE_ABRIR);
  } catch {
    // Ignorado.
  }
}
