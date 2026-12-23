import { useMemo } from 'react';
import type { ColumnaMenu, EstadoMenuTabla } from '../tablas/motorFiltros';
import { sectorDe, useSectores } from './sectores';

export const COL_SECTOR = 'Sector';

/** 🏷️ Añade «Sector» a los filtros y al orden de una tabla que no tiene esa columna, a partir del ticker de cada fila. */
export function useSectorEnMenu<T>(filas: readonly T[] | undefined, tickerDe: (fila: T) => unknown) {
  // `tickerDe` se escribe en línea en cada tabla: solo importa la lista de activos que sale de él.
  const clave = [...new Set((filas ?? []).map((f) => String(tickerDe(f) ?? '').toUpperCase()).filter(Boolean))].sort().join(',');
  const tickers = useMemo(() => (clave ? clave.split(',') : []), [clave]);
  const mapa = useSectores(tickers.length > 0, tickers);

  return useMemo(
    () => ({
      /** Las columnas del menú con «Sector» detrás de la primera (el ticker, casi siempre). */
      columnas: (cols: readonly ColumnaMenu[]): ColumnaMenu[] => {
        if (!cols.length) return [];
        const i = cols.findIndex((c) => c.id.toLowerCase() === 'ticker') + 1 || 1;
        return [...cols.slice(0, i), { id: COL_SECTOR, etiqueta: COL_SECTOR }, ...cols.slice(i)];
      },
      /** Sector del activo; vacío mientras aún no se han leído. */
      de: (ticker: unknown) => (mapa ? sectorDe(mapa, String(ticker ?? '')) : ''),
      /** Reglas que ya se pueden aplicar: sin las de sector hasta tenerlos, para no dejar la tabla vacía. */
      reglas: (menu: EstadoMenuTabla): EstadoMenuTabla =>
        mapa ? menu : { ord: menu.ord.filter((r) => r.col !== COL_SECTOR), flt: menu.flt.filter((r) => r.col !== COL_SECTOR) },
    }),
    [mapa],
  );
}
