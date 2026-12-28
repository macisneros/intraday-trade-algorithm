import { useAjusteGuardado } from '../util/useAjusteGuardado';
import type { EstadoMenuTabla } from './motorFiltros';

const VACIO: EstadoMenuTabla = { ord: [], flt: [] };

const TABLAS_CONFIG_VALIDAS = new Set([
  'tab1_ejecucion',
  'premarket_scan',
  'tab2_vol_diag',
  'hist_senales',
  'pos_abiertas',
  'pos_cerradas',
  'portafolio',
  'mapas_calor',
]);

function normalizar(raw: unknown): EstadoMenuTabla | null {
  if (!raw || typeof raw !== 'object') return null;
  const obj = raw as Partial<EstadoMenuTabla>;
  if (!Array.isArray(obj.ord) && !Array.isArray(obj.flt)) return null;
  return {
    ord: Array.isArray(obj.ord) ? obj.ord : [],
    flt: Array.isArray(obj.flt) ? obj.flt : [],
  };
}

/** Filtros y ordenamiento de un `MenuTabla`, guardados en `tc_<tablaKey>` si la tabla está en `TABLAS_CONFIG_VALIDAS`. */
export function useEstadoMenuTabla(tablaKey: string): [EstadoMenuTabla, (nuevo: EstadoMenuTabla) => void] {
  return useAjusteGuardado(`warren.tc.${tablaKey}`, TABLAS_CONFIG_VALIDAS.has(tablaKey) ? `tc_${tablaKey}` : null, VACIO, normalizar);
}
