import { useAjusteGuardado } from '../util/useAjusteGuardado';

export type SeccionRadar = 'favoritos' | 'cuadro';

/** Qué se ve en las tablas del Radar (`radar_vista`, `nucleo/columnas_radar.py`). */
export interface VistaRadar {
  ocultas: string[];
  plegadas: SeccionRadar[];
}

const VACIA: VistaRadar = { ocultas: [], plegadas: [] };

function normalizar(raw: unknown): VistaRadar | null {
  if (!raw || typeof raw !== 'object') return null;
  const { ocultas, plegadas } = raw as Partial<VistaRadar>;
  return { ocultas: Array.isArray(ocultas) ? ocultas : [], plegadas: Array.isArray(plegadas) ? plegadas : [] };
}

export function useVistaRadar(): [VistaRadar, (nueva: VistaRadar) => void] {
  return useAjusteGuardado('warren.radar.vista', 'radar_vista', VACIA, normalizar);
}

/** Pone o quita `items` de `lista`. */
export function alternar<T>(lista: readonly T[], items: readonly T[], dentro: boolean): T[] {
  const resto = lista.filter((x) => !items.includes(x));
  return dentro ? [...resto, ...items] : resto;
}
