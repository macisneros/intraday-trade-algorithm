import { useCallback, useEffect, useRef, useState } from 'react';
import { guardarAjustes, obtenerConfig } from '../api/cliente';
import type { EstadoMenuTabla } from './motorFiltros';

const VACIO: EstadoMenuTabla = { ord: [], flt: [] };

const TABLAS_CONFIG_VALIDAS = new Set([
  'tab1_ejecucion',
  'premarket_scan',
  'tab2_vol_diag',
  'hist_senales',
  'pos_abiertas',
  'portafolio',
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

function leerLocal(clave: string): EstadoMenuTabla {
  try {
    const raw = window.localStorage.getItem(clave);
    if (!raw) return VACIO;
    return normalizar(JSON.parse(raw)) ?? VACIO;
  } catch {
    return VACIO;
  }
}

function guardarLocal(clave: string, valor: EstadoMenuTabla) {
  try {
    window.localStorage.setItem(clave, JSON.stringify(valor));
  } catch {
    // Sin almacenamiento local.
  }
}

/**
 * Mantiene los filtros y el ordenamiento de un `MenuTabla` sincronizados entre
 * `localStorage` y `user_config.csv` (`tc_<tablaKey>`), para que los Chunckies y
 * Streamlit compartan exactamente el mismo estado.
 */
export function useEstadoMenuTabla(tablaKey: string): [EstadoMenuTabla, (nuevo: EstadoMenuTabla) => void] {
  const claveLocal = `warren.tc.${tablaKey}`;
  const claveCfg = TABLAS_CONFIG_VALIDAS.has(tablaKey) ? `tc_${tablaKey}` : null;
  const [estado, setEstado] = useState<EstadoMenuTabla>(() => leerLocal(claveLocal));
  const editadoLocalRef = useRef(false);
  const timerRef = useRef<number | null>(null);

  const cargarDesdeServidor = useCallback(
    async (forzar: boolean, signal?: AbortSignal) => {
      if (!claveCfg) return;
      try {
        const r = await obtenerConfig(signal);
        if (signal?.aborted) return;
        const remoto = normalizar(r?.config?.[claveCfg]);
        if (!remoto) return;
        if (!forzar && editadoLocalRef.current) return;
        setEstado((prev) => {
          if (JSON.stringify(prev) === JSON.stringify(remoto)) return prev;
          guardarLocal(claveLocal, remoto);
          return remoto;
        });
      } catch {
        // En pruebas o si el backend no responde, conserva el estado local.
      }
    },
    [claveCfg, claveLocal],
  );

  useEffect(() => {
    if (!claveCfg) return;
    const ctrl = new AbortController();
    // Diferir un tick para que el fetch principal de cada pestaña salga primero.
    const inicioTimer = window.setTimeout(() => {
      void cargarDesdeServidor(false, ctrl.signal);
    }, 0);
    const alActualizarConfig = () => {
      editadoLocalRef.current = false;
      void cargarDesdeServidor(true);
    };
    window.addEventListener('warren:config-actualizada', alActualizarConfig);
    return () => {
      window.clearTimeout(inicioTimer);
      ctrl.abort();
      window.removeEventListener('warren:config-actualizada', alActualizarConfig);
      if (timerRef.current !== null) {
        window.clearTimeout(timerRef.current);
        timerRef.current = null;
        if (pendienteRef.current) {
          const ultimo = pendienteRef.current;
          pendienteRef.current = null;
          void guardarAjustes({ compartidos: { [claveCfg]: ultimo } }).catch(() => {});
        }
      }
    };
  }, [claveCfg, cargarDesdeServidor]);

  const pendienteRef = useRef<EstadoMenuTabla | null>(null);

  const actualizar = useCallback(
    (nuevo: EstadoMenuTabla) => {
      editadoLocalRef.current = true;
      setEstado(nuevo);
      guardarLocal(claveLocal, nuevo);
      if (!claveCfg) return;
      pendienteRef.current = nuevo;
      if (timerRef.current !== null) window.clearTimeout(timerRef.current);
      timerRef.current = window.setTimeout(() => {
        timerRef.current = null;
        pendienteRef.current = null;
        void guardarAjustes({ compartidos: { [claveCfg]: nuevo } }).catch(() => {});
      }, 450);
    },
    [claveLocal, claveCfg],
  );

  return [estado, actualizar];
}
