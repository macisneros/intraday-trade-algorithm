import { SegmentedControl, Tooltip } from '@mantine/core';
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { cambiarMarcoGlobal, ErrorApi, obtenerConfig, obtenerEstadoReplay } from '../api/cliente';
import { MARCOS_TEMPORALES } from '../api/tipos';
import { MarcoContext, useMarcoGlobal } from './useMarcoGlobal';

/**
 * ⏱️ Marco Temporal Global, como el selector de ⚙️ Configuración en Streamlit: uno solo para Radar, Volumen,
 * Gráfico, Calibración y los ajustes por marco. Se guarda en la configuración (`marco`) y al cambiarlo se
 * cargan los ajustes propios de ese marco.
 */

const CLAVE_LOCAL = 'warren.marco';

const esMarco = (m: unknown): m is string => typeof m === 'string' && (MARCOS_TEMPORALES as readonly string[]).includes(m);

function marcoLocal(): string {
  try {
    const m = window.localStorage.getItem(CLAVE_LOCAL);
    if (esMarco(m)) return m;
  } catch {
    // Sin almacenamiento local.
  }
  return '5m';
}

function recordar(m: string) {
  try {
    window.localStorage.setItem(CLAVE_LOCAL, m);
  } catch {
    // Ignorado.
  }
}

export function MarcoGlobalProvider({
  children,
  versionAjustes = 0,
  onCambiado,
}: {
  children: ReactNode;
  versionAjustes?: number;
  onCambiado?: () => void;
}) {
  const [marco, setMarco] = useState<string>(marcoLocal);
  const [autoRefreshCfg, setAutoRefreshCfg] = useState<boolean>(true);
  const [modoReplay, setModoReplay] = useState<boolean>(false);
  const [guardando, setGuardando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const pendiente = useRef(0);

  // El marco guardado manda (p. ej. tras aplicar un Chunckie o restablecer ajustes).
  useEffect(() => {
    let vivo = true;
    const leer = () =>
      obtenerConfig()
        .then((r) => {
          if (!vivo) return;
          const m = r.config?.marco ?? r.marco_activo;
          if (pendiente.current === 0 && esMarco(m)) {
            setMarco(m);
            recordar(m);
          }
          setAutoRefreshCfg(r.config?.auto_refresh !== false);
        })
        .catch(() => {
          // Sin API: se queda el último marco recordado.
        });
    const leerReplay = () =>
      obtenerEstadoReplay()
        .then((r) => {
          if (vivo) setModoReplay(Boolean(r.modo_replay));
        })
        .catch(() => {});
    void leer();
    void leerReplay();
    const onCfg = () => void leer();
    const onReplay = () => void leerReplay();
    window.addEventListener('warren:config-actualizada', onCfg);
    window.addEventListener('warren:replay-cambiado', onReplay);
    return () => {
      vivo = false;
      window.removeEventListener('warren:config-actualizada', onCfg);
      window.removeEventListener('warren:replay-cambiado', onReplay);
    };
  }, [versionAjustes]);

  const cambiar = useCallback(
    (m: string) => {
      if (!esMarco(m)) return;
      setMarco(m);
      recordar(m);
      setError(null);
      setGuardando(true);
      pendiente.current += 1;
      cambiarMarcoGlobal(m)
        .then((r) => {
          if (r.cambiado) onCambiado?.();
        })
        .catch((e) =>
          setError(
            e instanceof ErrorApi && (e.status === 404 || e.status === 405)
              ? 'La API en marcha es de una versión anterior: reinicia la app para poder guardar el marco.'
              : e instanceof Error
                ? e.message
                : 'No se pudo guardar el marco.',
          ),
        )
        .finally(() => {
          pendiente.current -= 1;
          setGuardando(false);
        });
    },
    [onCambiado],
  );

  const autoRefresh = autoRefreshCfg && !modoReplay;
  const valor = useMemo(
    () => ({ marco, autoRefresh, cambiar, guardando, error }),
    [marco, autoRefresh, cambiar, guardando, error],
  );
  return <MarcoContext.Provider value={valor}>{children}</MarcoContext.Provider>;
}

/** Selector de la cabecera. */
export function SelectorMarcoGlobal() {
  const { marco, cambiar, error } = useMarcoGlobal();
  return (
    <Tooltip
      label={error ?? 'Recomendados para Day Trading: 5m, 15m, 1h. Recomendados para Swing Trading: 4h, 1D, 1W.'}
      color={error ? 'red' : undefined}
      multiline
      w={260}
    >
      <SegmentedControl size="xs" value={marco} onChange={cambiar} data={[...MARCOS_TEMPORALES]} aria-label="Marco Temporal Global" />
    </Tooltip>
  );
}
