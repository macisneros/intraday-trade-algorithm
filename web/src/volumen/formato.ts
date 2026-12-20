import type { FilaRadar } from '../api/tipos';

/** Filtra por texto del Ticker y, si se elige, por Régimen exacto. */
export function filtrarVolumen(filas: FilaRadar[], busqueda: string, regimen: string | null): FilaRadar[] {
  const q = busqueda.trim().toUpperCase();
  return filas.filter(
    (f) => (!q || String(f.Ticker ?? '').toUpperCase().includes(q)) && (!regimen || String(f.Regimen ?? '') === regimen),
  );
}
