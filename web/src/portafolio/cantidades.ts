import type { FilaRadar, ParametrosPortafolio, PortafolioResponse } from '../api/tipos';
import { COLOR_SECTOR } from './reparto';

export const INDICES = 'Índices';

/** 0 en todos los sectores que existen, también en los que hoy no hay en el radar: así no entra ninguno si aparecen después. */
export const SIN_NINGUNO: Record<string, number> = Object.fromEntries([...Object.keys(COLOR_SECTOR), 'Sin sector'].map((s) => [s, 0]));

export interface Cantidad {
  sector: string;
  /** Cuántos entran, sin pasar de los que hay. */
  n: number;
  /** Cuántos tienes en el radar. */
  hay: number;
}

/** Cuántos activos entran de cada sector del radar. Los que no se han tocado siguen el máximo común (y «Incluir índices»),
 * así que al pasar a «Sector por sector» no cambia nada. */
export function cantidadesDe(prefs: ParametrosPortafolio, radar: FilaRadar[]): Cantidad[] {
  return radar.map((f) => {
    const [sector, hay] = [String(f.Sector), Number(f.N) || 0];
    const comun = sector === INDICES && !prefs.incluir_indices ? 0 : prefs.max_por_sector;
    return { sector, hay, n: Math.min(prefs.cantidades[sector] ?? comun, hay) };
  });
}

/** «Tecnología 3 · Salud 1», sin los que van a 0; «0 en todos» si no queda ninguno. */
export const textoCantidades = (c: Record<string, number>) =>
  Object.entries(c)
    .filter(([, n]) => n > 0)
    .map(([s, n]) => `${s} ${n}`)
    .join(' · ') || '0 en todos';

export function leerCantidades(v: unknown): Record<string, number> {
  if (!v || typeof v !== 'object' || Array.isArray(v)) return {};
  return Object.fromEntries(Object.entries(v).filter(([, n]) => Number.isInteger(n) && (n as number) >= 0 && (n as number) < 10_000)) as Record<string, number>;
}

/** Todos los activos del radar, por sectores. */
export const radarDe = (datos: PortafolioResponse | null) =>
  (datos?.radar_por_sector ?? []).map((f) => ({ group: String(f.Sector), items: String(f.Activos ?? '').split(', ').filter(Boolean) }));
