import { useEffect, useState } from 'react';
import { obtenerSectores } from '../api/cliente';

export const POR_SECTOR = 'Por sector';
export const SIN_SECTOR = 'Sin sector';
/** Sector de cada activo, por ticker. */
export type MapaSectores = Record<string, string>;

const REINTENTO_MS = 3000;
const MAX_REINTENTOS = 10;

let guardado: MapaSectores | null = null;
let ejemplos: Record<string, string[]> = {};

/** Ejemplos de activos de cada sector que existe, en su orden (vacío hasta la primera respuesta). */
export const ejemplosPorSector = () => ejemplos;

/** Sectores de los activos del Radar (null hasta la primera respuesta). Solo se piden con `activo`; si el servidor
 * aún está descargando alguno, se vuelve a mirar en unos segundos. Con `tickers` (los activos de una tabla, que pueden
 * no estar ya en el Radar), se piden además esos, y nada si ya se conocen todos. */
export function useSectores(activo: boolean, tickers?: readonly string[]): MapaSectores | null {
  const [mapa, setMapa] = useState<MapaSectores | null>(guardado);
  const clave = tickers?.join(',') ?? null;

  useEffect(() => {
    if (!activo) return;
    const ctrl = new AbortController();
    let espera: number | undefined;
    let intentos = 0;
    const leer = async () => {
      window.clearTimeout(espera);
      const faltan = clave ? clave.split(',').filter((t) => (guardado?.[t] ?? SIN_SECTOR) === SIN_SECTOR) : [];
      if (clave && guardado && !faltan.length) {
        setMapa(guardado);
        return;
      }
      let repetir = true;
      try {
        const r = await obtenerSectores(ctrl.signal, faltan);
        guardado = { ...guardado, ...r.sectores };
        ejemplos = r.ejemplos ?? ejemplos;
        setMapa(guardado);
        repetir = Boolean(r.descargando);
      } catch {
        // Se reintenta abajo.
      }
      if (!repetir || ctrl.signal.aborted || intentos >= MAX_REINTENTOS) return;
      intentos += 1;
      espera = window.setTimeout(() => void leer(), REINTENTO_MS);
    };
    // Un cambio de ajustes puede traer activos nuevos.
    const onCfg = () => {
      intentos = 0;
      void leer();
    };
    void leer();
    window.addEventListener('warren:config-actualizada', onCfg);
    return () => {
      ctrl.abort();
      window.clearTimeout(espera);
      window.removeEventListener('warren:config-actualizada', onCfg);
    };
  }, [activo, clave]);

  return mapa;
}

export const sectorDe = (mapa: MapaSectores, ticker: string) => mapa[ticker.toUpperCase()] || SIN_SECTOR;

/** Activos que entran al elegir esos sectores. En los avisos y las grabaciones entran también los que aún no tienen
 * sector conocido, como hace el servidor; donde solo se mira, «Sin sector» es una opción más. */
export function filtrarPorSector(tickers: string[], sectores: string[], mapa: MapaSectores, conDesconocidos = false): string[] {
  if (!sectores.length) return [];
  return tickers.filter((t) => {
    const s = sectorDe(mapa, t);
    return sectores.includes(s) || (conDesconocidos && s === SIN_SECTOR);
  });
}

/** Opciones del selector: los sectores que hay en la lista, del que más activos tiene al que menos. */
export function opcionesSector(tickers: string[], elegidos: string[], mapa: MapaSectores, conDesconocidos = false) {
  const cuenta = new Map<string, number>(elegidos.map((s) => [s, 0]));
  for (const t of tickers) {
    const s = sectorDe(mapa, t);
    if (conDesconocidos && s === SIN_SECTOR) continue;
    cuenta.set(s, (cuenta.get(s) ?? 0) + 1);
  }
  return [...cuenta].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0])).map(([s, n]) => ({ value: s, label: `${s} (${n})` }));
}
