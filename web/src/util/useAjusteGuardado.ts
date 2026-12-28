import { useCallback, useEffect, useRef, useState } from 'react';
import { guardarAjustes, obtenerConfig } from '../api/cliente';

/** Lo guardado con su forma correcta, o null si no vale. Debe ser siempre la misma función. */
type Normalizar<T> = (raw: unknown) => T | null;

function leerLocal<T>(clave: string, vacio: T, normalizar: Normalizar<T>): T {
  try {
    const raw = window.localStorage.getItem(clave);
    if (!raw) return vacio;
    return normalizar(JSON.parse(raw)) ?? vacio;
  } catch {
    return vacio;
  }
}

function guardarLocal(clave: string, valor: unknown) {
  try {
    window.localStorage.setItem(clave, JSON.stringify(valor));
  } catch {
    // Sin almacenamiento local.
  }
}

/**
 * Un ajuste que se cambia desde su propia pantalla: se aplica al momento y se guarda solo en `localStorage` y, si tiene
 * `claveCfg`, en `user_config.csv`, para que los Chunckies lleven exactamente lo mismo.
 */
export function useAjusteGuardado<T>(claveLocal: string, claveCfg: string | null, vacio: T, normalizar: Normalizar<T>): [T, (nuevo: T) => void] {
  const [estado, setEstado] = useState<T>(() => leerLocal(claveLocal, vacio, normalizar));
  const editadoLocalRef = useRef(false);
  const timerRef = useRef<number | null>(null);
  const pendienteRef = useRef<T | null>(null);
  // Cambios locales hechos (para descartar una lectura del servidor pedida antes) y guardados en curso.
  const edicionSeqRef = useRef(0);
  const guardandoRef = useRef(0);

  const guardarEnServidor = useCallback(
    (valor: T) => {
      if (!claveCfg) return;
      guardandoRef.current += 1;
      void guardarAjustes({ compartidos: { [claveCfg]: valor } })
        .catch(() => {})
        .finally(() => {
          guardandoRef.current -= 1;
        });
    },
    [claveCfg],
  );

  const cargarDesdeServidor = useCallback(
    async (forzar: boolean, signal?: AbortSignal) => {
      if (!claveCfg) return;
      const seq = edicionSeqRef.current;
      try {
        const r = await obtenerConfig(signal);
        if (signal?.aborted) return;
        // Se cambió el filtro mientras se leía, o aún no se ha guardado: manda lo local.
        if (seq !== edicionSeqRef.current || pendienteRef.current || guardandoRef.current > 0) return;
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
    [claveCfg, claveLocal, normalizar],
  );

  useEffect(() => {
    if (!claveCfg) return;
    const ctrl = new AbortController();
    // Diferir un tick para que el fetch principal de cada pestaña salga primero.
    const inicioTimer = window.setTimeout(() => {
      void cargarDesdeServidor(false, ctrl.signal);
    }, 0);
    const alActualizarConfig = () => {
      // Con un cambio de filtro aún por guardar (o guardándose), no se recarga: el servidor todavía tiene el
      // anterior y la tabla volvería a él mientras se guarda el nuevo.
      if (pendienteRef.current || guardandoRef.current > 0) return;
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
          guardarEnServidor(ultimo);
        }
      }
    };
  }, [claveCfg, cargarDesdeServidor, guardarEnServidor]);

  const actualizar = useCallback(
    (nuevo: T) => {
      editadoLocalRef.current = true;
      edicionSeqRef.current += 1;
      setEstado(nuevo);
      guardarLocal(claveLocal, nuevo);
      if (!claveCfg) return;
      pendienteRef.current = nuevo;
      if (timerRef.current !== null) window.clearTimeout(timerRef.current);
      timerRef.current = window.setTimeout(() => {
        timerRef.current = null;
        pendienteRef.current = null;
        guardarEnServidor(nuevo);
      }, 450);
    },
    [claveLocal, claveCfg, guardarEnServidor],
  );

  return [estado, actualizar];
}
