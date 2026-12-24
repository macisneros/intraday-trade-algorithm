import type { FilaRadar } from '../api/tipos';

/** Un trozo del reparto: un activo o un sector. */
export interface Parte {
  nombre: string;
  /** En %. */
  peso: number;
  monto: number | null;
  color: string;
}

// Paleta comprobada para daltonismo sobre el fondo oscuro de la app, en este orden.
const COLORES = ['#338ced', '#e76624', '#00a888', '#d28e05', '#e24d8b', '#0aac23', '#9887ef', '#eb6263'];
// Los sectores son pocos: cada uno tiene siempre el mismo. Los que quedan juntos por orden alfabético (con pesos iguales)
// van con tonos distintos.
export const COLOR_SECTOR: Record<string, string> = {
  Tecnología: '#9887ef',
  Comunicaciones: '#e76624',
  'Consumo discrecional': '#d28e05',
  'Consumo básico': '#00a888',
  Salud: '#0aac23',
  Finanzas: '#338ced',
  Energía: '#eb6263',
  Industria: '#a9ba78',
  Materiales: '#59bbfb',
  Inmobiliario: '#b056b8',
  'Servicios públicos': '#bdda49',
  'Materias primas': '#e24d8b',
  Bonos: '#e490d0',
  Cripto: '#a6d3df',
  Índices: '#ffb6a2',
};
export const GRIS = '#8a8a8a';

const num = (v: unknown): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null);

/**
 * Partes con peso, de mayor a menor. Cada sector lleva su color. Hasta 8 activos, cada uno lleva el suyo, el mismo aunque
 * cambien los pesos (va por nombre, no por tamaño); si son más, el de su sector.
 */
export function partesDe(filas: FilaRadar[], por: 'activo' | 'sector'): Parte[] {
  const suma = new Map<string, Parte>();
  for (const f of filas) {
    const nombre = String((por === 'activo' ? f.Ticker : f.Sector) ?? '');
    const p = suma.get(nombre);
    const mas = (a: number | null | undefined, b: number | null) => (b === null ? (a ?? null) : (a ?? 0) + b);
    suma.set(nombre, {
      nombre,
      peso: (p?.peso ?? 0) + (num(f['Peso óptimo']) ?? 0),
      monto: mas(p?.monto, num(f['Monto $'])),
      color: GRIS,
    });
  }
  const partes = [...suma.values()].sort((a, b) => b.peso - a.peso || a.nombre.localeCompare(b.nombre));
  if (por === 'sector') return partes.map((p) => ({ ...p, color: COLOR_SECTOR[p.nombre] ?? GRIS }));
  const conPeso = partes.filter((p) => p.peso > 0);
  if (conPeso.length > COLORES.length) {
    const sector = new Map(filas.map((f) => [String(f.Ticker), String(f.Sector ?? '')]));
    return partes.map((p) => ({ ...p, color: COLOR_SECTOR[sector.get(p.nombre) ?? ''] ?? GRIS }));
  }
  const conColor = conPeso.map((p) => p.nombre).sort();
  return partes.map((p) => ({ ...p, color: COLORES[conColor.indexOf(p.nombre)] ?? GRIS }));
}

/** Un activo en el anillo de la dona. `grupo`: la ficha a la que pertenece, su sector o él mismo. */
export interface Trozo extends Parte {
  grupo: string;
}

/** Los trozos del anillo: siempre uno por activo. Por sector, los del mismo van seguidos y con su color. */
export function trozosDe(filas: FilaRadar[], por: 'activo' | 'sector'): Trozo[] {
  const activos = partesDe(filas, 'activo').filter((p) => p.peso > 0);
  if (por === 'activo') return activos.map((p) => ({ ...p, grupo: p.nombre }));
  const sector = new Map(filas.map((f) => [String(f.Ticker), String(f.Sector ?? '')]));
  return partesDe(filas, 'sector').flatMap((s) =>
    activos.filter((p) => sector.get(p.nombre) === s.nombre).map((p) => ({ ...p, color: s.color, grupo: s.nombre })),
  );
}

export interface Caja {
  x: number;
  y: number;
  w: number;
  h: number;
}

/** Mosaico: una caja por valor (de mayor a menor), con área proporcional y lo más cuadrada posible. */
export function mosaico(valores: number[], ancho: number, alto: number): Caja[] {
  const total = valores.reduce((s, v) => s + v, 0);
  if (!(total > 0)) return [];
  const areas = valores.map((v) => (v / total) * ancho * alto);
  const cajas: Caja[] = [];
  let [x, y, w, h] = [0, 0, ancho, alto];
  let i = 0;
  const peor = (fila: number[], lado: number) => {
    const s = fila.reduce((a, b) => a + b, 0);
    return Math.max((lado * lado * Math.max(...fila)) / (s * s), (s * s) / (lado * lado * Math.min(...fila)));
  };
  while (i < areas.length) {
    const lado = Math.min(w, h);
    let n = 1;
    while (i + n < areas.length && peor(areas.slice(i, i + n + 1), lado) <= peor(areas.slice(i, i + n), lado)) n += 1;
    const fila = areas.slice(i, i + n);
    const grosor = fila.reduce((a, b) => a + b, 0) / lado;
    let pos = 0;
    for (const a of fila) {
      const largo = a / grosor;
      cajas.push(w >= h ? { x, y: y + pos, w: grosor, h: largo } : { x: x + pos, y, w: largo, h: grosor });
      pos += largo;
    }
    if (w >= h) [x, w] = [x + grosor, w - grosor];
    else [y, h] = [y + grosor, h - grosor];
    i += n;
  }
  return cajas;
}
