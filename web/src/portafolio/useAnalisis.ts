import { useEffect, useRef, useState } from 'react';
import { analizarPortafolio } from '../api/cliente';
import type { ParametrosOptimizar, PortafolioResponse } from '../api/tipos';

/** Espera a que dejes de escribir o de cambiar opciones antes de calcular. */
export const ESPERA_MS = 400;

interface Analisis<T> {
  r: T | null;
  /** Lo que se ve es de antes del último cambio. */
  viejo: boolean;
  cargando: boolean;
  error: string | null;
  reintentar: () => void;
}

/**
 * Un análisis del portafolio a la vista que se calcula solo al abrir su sección y cada vez que cambian los activos o lo
 * elegido (o `depende`, si el resultado sale de algo más). Los precios cambian cada minuto y no lo repiten: usa cierres diarios.
 */
export function useAnalisis<T>(
  ruta: Parameters<typeof analizarPortafolio>[0],
  datos: PortafolioResponse,
  params: Partial<ParametrosOptimizar>,
  extra: Record<string, unknown> = {},
  depende: unknown = null,
): Analisis<T> {
  const [res, setRes] = useState<{ clave: string; r: T | null; error: string | null } | null>(null);
  const activos = datos.filas.map((f) => [f.Ticker, f.Dirección ?? f.Veredicto]).sort();
  const clave = JSON.stringify([params, extra, depende, activos, datos.gestion_riesgo_activa, datos.replay_ts_iso ?? null, datos.dia_cierres ?? '']);
  // Un fallo no se repite solo: espera a «Reintentar» o a que cambie algo.
  const [intento, setIntento] = useState(0);
  const ultimo = useRef({ datos, params, extra });
  ultimo.current = { datos, params, extra };

  useEffect(() => {
    const ctrl = new AbortController();
    const id = window.setTimeout(() => {
      const u = ultimo.current;
      analizarPortafolio<T>(ruta, u.datos, u.params, u.extra, ctrl.signal)
        .then((r) => {
          if (!ctrl.signal.aborted) setRes({ clave, r, error: null });
        })
        .catch((e: unknown) => {
          if (!ctrl.signal.aborted) setRes({ clave, r: null, error: e instanceof Error ? e.message : 'No se pudo calcular.' });
        });
    }, ESPERA_MS);
    return () => {
      window.clearTimeout(id);
      ctrl.abort();
    };
  }, [ruta, clave, intento]);

  const reintentar = () => {
    setRes(null);
    setIntento((n) => n + 1);
  };
  const viejo = res !== null && res.clave !== clave;
  return { r: res?.r ?? null, viejo, cargando: res === null || viejo, error: viejo ? null : (res?.error ?? null), reintentar };
}
