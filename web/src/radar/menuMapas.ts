import type { FilaRadar } from '../api/tipos';
import type { ColumnaMenu, EstadoMenuTabla } from '../tablas/motorFiltros';

export type Color = 'verde' | 'gris' | 'rojo';
const COLORES: readonly Color[] = ['verde', 'gris', 'rojo'];

/** Un activo en los dos mapas, con lo que se puede filtrar y ordenar de él. */
export interface FilaMapa {
  tk: string;
  est: FilaRadar;
  ind: FilaRadar;
  valores: Record<string, unknown>;
}

export function colorDe(val: unknown): Color {
  const partes = String(val ?? '').toUpperCase().split(/[,/|]/).map((p) => p.trim());
  if (partes.some((p) => p === 'LONG' || p === 'ALCISTA')) return 'verde';
  return partes.some((p) => p === 'SHORT' || p === 'BAJISTA') ? 'rojo' : 'gris';
}

const nombreCombinacion = (colores: readonly Color[]) => {
  const texto = colores.join(' + ');
  return colores.length === 1 ? `Solo ${texto}` : texto[0].toUpperCase() + texto.slice(1);
};
const COMBINACIONES = (
  [['verde'], ['verde', 'gris'], ['gris'], ['gris', 'rojo'], ['rojo'], ['verde', 'rojo'], ['verde', 'gris', 'rojo']] as Color[][]
).map(nombreCombinacion);
const ESTADOS_EST: Record<Color, string> = { verde: 'LONG', gris: 'NEUTRAL', rojo: 'SHORT' };
const ESTADOS_IND: Record<Color, string> = { verde: 'ALCISTA', gris: 'NEUTRAL', rojo: 'BAJISTA' };

/** Las columnas del menú (sus nombres también en `menu_desde_filtros_hm` de `nucleo/esquema_heatmaps_macro.py`). */
export const columnasMapas = (colsEst: readonly string[], colsInd: readonly string[]): ColumnaMenu[] => [
  { id: 'Ticker', etiqueta: 'Ticker' },
  { id: 'Favorito', etiqueta: 'Favorito', opciones: ['Sí', 'No'] },
  { id: 'Veredicto', etiqueta: 'Veredicto' },
  { id: 'Confluencia', etiqueta: 'Confluencia' },
  { id: 'Verde', etiqueta: 'Métricas en verde' },
  { id: 'Gris', etiqueta: 'Métricas en gris' },
  { id: 'Rojo', etiqueta: 'Métricas en rojo' },
  { id: 'Combinacion', etiqueta: 'Combinación de colores', opciones: COMBINACIONES },
  ...colsEst.map((c) => ({ id: c, etiqueta: c, opciones: Object.values(ESTADOS_EST) })),
  ...colsInd.map((c) => ({ id: c, etiqueta: c, opciones: Object.values(ESTADOS_IND) })),
];

/** Los activos que están en los dos mapas. `resumen` trae el veredicto y la confluencia. */
export function filasMapas(
  { colsEst, filasEst, colsInd, filasInd }: { colsEst: string[]; filasEst: FilaRadar[]; colsInd: string[]; filasInd: FilaRadar[] },
  resumen: readonly FilaRadar[],
  favoritos: readonly string[],
): FilaMapa[] {
  const clave = (f: FilaRadar) => String(f.Ticker ?? '').toUpperCase();
  const deInd = new Map(filasInd.map((f) => [clave(f), f]));
  const deResumen = new Map(resumen.map((f) => [clave(f), f]));
  const favs = new Set(favoritos.map((t) => t.toUpperCase()));
  return filasEst.flatMap((est) => {
    const tk = clave(est);
    const ind = deInd.get(tk);
    if (!ind) return [];
    const colores = { ...Object.fromEntries(colsEst.map((c) => [c, colorDe(est[c])])), ...Object.fromEntries(colsInd.map((c) => [c, colorDe(ind[c])])) };
    const cuenta = (c: Color) => Object.values(colores).filter((x) => x === c).length;
    const r = deResumen.get(tk);
    const valores = {
      Ticker: tk,
      Favorito: favs.has(tk),
      Veredicto: r?.Veredicto,
      Confluencia: r?.Confluencia,
      Verde: cuenta('verde'),
      Gris: cuenta('gris'),
      Rojo: cuenta('rojo'),
      Combinacion: nombreCombinacion(COLORES.filter((c) => cuenta(c) > 0)),
      ...Object.fromEntries(colsEst.map((c) => [c, ESTADOS_EST[colores[c]]])),
      ...Object.fromEntries(colsInd.map((c) => [c, ESTADOS_IND[colores[c]]])),
    };
    return [{ tk, est, ind, valores }];
  });
}

/** Los activos elegidos uno a uno, si hay un filtro así. */
export const tickersElegidos = (menu: EstadoMenuTabla): string[] | null => {
  const r = menu.flt.find((x) => x.col === 'Ticker' && x.op === 'es' && Array.isArray(x.val));
  return r ? (r.val as string[]).map((t) => t.toUpperCase()) : null;
};
export const soloFavoritos = (menu: EstadoMenuTabla) =>
  menu.flt.some((r) => r.col === 'Favorito' && r.op === 'es' && String(r.val).toLowerCase() === 'sí');

/** Los activos elegidos salen en el orden en que se eligieron, y los favoritos en el suyo; el orden del menú va después. */
export function enSuOrden(filas: FilaMapa[], menu: EstadoMenuTabla, favoritos: readonly string[]): FilaMapa[] {
  const orden = tickersElegidos(menu) ?? (soloFavoritos(menu) ? favoritos.map((t) => t.toUpperCase()) : null);
  if (!orden) return filas;
  const puesto = new Map(orden.map((t, i) => [t, i]));
  const de = (f: FilaMapa) => puesto.get(f.tk) ?? orden.length;
  return [...filas].sort((a, b) => de(a) - de(b));
}
