import type { CapturaPortafolio, FilaRadar } from '../api/tipos';

/** En cuántas compras iguales se entra: de una vez o hasta en 12 (el mismo máximo que `MAX_PARTES` de
 * `nucleo/capturas_portafolio.py`, que es quien lo guarda). */
export const PARTES = Array.from({ length: 12 }, (_, i) => ({ value: String(i + 1), label: i ? `${i + 1} partes` : 'Una vez' }));
const esPartes = (v: unknown): v is number => PARTES.some((p) => Number(p.value) === v);

/** Las mismas para todos, o las de todos y las de los activos que llevan otras. */
export type Partes = number | { todos: number; de: Record<string, number> };
export const esPartesDe = (v: unknown): v is Record<string, number> => typeof v === 'object' && v !== null && !Array.isArray(v) && Object.values(v).every(esPartes);
export const cuantas = (p: Partes, ticker: string) => (typeof p === 'number' ? p : (p.de[ticker] ?? p.todos));

/** Con peso 0 un activo no está en el portafolio. */
export const conPeso = (f: FilaRadar) => Number(f['Peso óptimo'] ?? 0) >= 0.05;
export const tickersConPeso = (filas: FilaRadar[]) => filas.filter(conPeso).map((f) => String(f.Ticker));

/** Las que llevan todos esos activos, o null si no son las mismas. */
export function lasMismas(p: Partes, tickers: string[]): number | null {
  const distintas = new Set(tickers.map((t) => cuantas(p, t)));
  return distintas.size > 1 ? null : ([...distintas][0] ?? (typeof p === 'number' ? p : p.todos));
}

export const partesDeCaptura = (o: NonNullable<CapturaPortafolio['optimizacion']>): Partes => ({ todos: o.partes ?? 1, de: o.partes_activo ?? {} });
