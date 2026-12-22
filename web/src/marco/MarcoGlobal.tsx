import { Group, SegmentedControl, Text, Tooltip } from '@mantine/core';
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { cambiarMarcoGlobal, ErrorApi, obtenerConfig, obtenerEstadoReplay } from '../api/cliente';
import { MARCOS_TEMPORALES } from '../api/tipos';
import { estaEsperandoVelas, useEsperandoVelas } from '../velas/cargaVelas';
import { estaBloqueadaUi, useBloqueoUi } from '../util/bloqueoUi';
import { cambioMarcoAplicado, cancelarCambioMarco, estaCargandoMarco, iniciarCambioMarco, useCargaMarco } from './cargaMarco';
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
  // Último marco que el servidor tiene guardado: si falla guardar uno nuevo, se vuelve a este para que las
  // pestañas y el servidor (que calcula el plan al registrar posiciones) usen el mismo marco.
  const confirmado = useRef<string>(marco);

  // El marco guardado manda (p. ej. tras aplicar un Chunckie o restablecer ajustes).
  useEffect(() => {
    let vivo = true;
    const leer = () =>
      obtenerConfig()
        .then((r) => {
          if (!vivo) return;
          const m = r.config?.marco ?? r.marco_activo;
          if (pendiente.current === 0 && esMarco(m)) {
            confirmado.current = m;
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

  const marcoRef = useRef(marco);
  marcoRef.current = marco;
  const cambiar = useCallback(
    (m: string) => {
      if (!esMarco(m)) return;
      // Mientras se descargan velas (p. ej. tras cambiar el horario extendido) no se cambia de marco.
      if (estaEsperandoVelas()) return;
      // Mientras carga el marco anterior no se elige otro (el selector está bloqueado).
      if (estaCargandoMarco()) return;
      // Ni mientras una tarea larga bloquea la interfaz (p. ej. el escáner Pre-Market).
      if (estaBloqueadaUi()) return;
      // Capa con spinner sobre las pestañas (y selector bloqueado) hasta que lleguen los datos del marco.
      if (m !== marcoRef.current) iniciarCambioMarco();
      setMarco(m);
      recordar(m);
      setError(null);
      setGuardando(true);
      pendiente.current += 1;
      cambiarMarcoGlobal(m)
        .then((r) => {
          confirmado.current = m;
          if (r.cambiado) onCambiado?.();
          cambioMarcoAplicado();
        })
        .catch((e) => {
          cancelarCambioMarco();
          // Volver al marco guardado (si no hay otro cambio en curso que lo vaya a fijar).
          if (pendiente.current === 1) {
            setMarco(confirmado.current);
            recordar(confirmado.current);
          }
          setError(
            e instanceof ErrorApi && (e.status === 404 || e.status === 405)
              ? 'La API en marcha es de una versión anterior: reinicia la app para poder guardar el marco.'
              : `No se pudo cambiar el marco: ${e instanceof Error ? e.message : 'error desconocido'}.`,
          );
        })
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
  const cargandoVelas = useEsperandoVelas();
  const cargandoMarco = useCargaMarco();
  const bloqueo = useBloqueoUi();
  const selector = (
    <Tooltip
      label={
        error ??
        (cargandoMarco ? `⏱️ Cargando las velas del marco ${marco}…` : null) ??
        (bloqueo ? `${bloqueo} Podrás cambiar de marco en cuanto termine.` : null) ??
        (cargandoVelas
          ? '⏳ Descargando velas por el cambio de horario extendido (u otro ajuste de descarga). Podrás cambiar de marco en cuanto terminen.'
          : null) ??
        'Recomendados para Day Trading: 5m, 15m, 1h. Recomendados para Swing Trading: 4h, 1D, 1W.'}
      color={error ? 'red' : undefined}
      multiline
      w={260}
    >
      <SegmentedControl size="xs" value={marco} onChange={cambiar} disabled={cargandoVelas || cargandoMarco || Boolean(bloqueo)} data={[...MARCOS_TEMPORALES]} aria-label="Marco Temporal Global" />
    </Tooltip>
  );
  if (!error) return selector;
  return (
    <Group gap={6} wrap="nowrap">
      {selector}
      <Text size="xs" c="red" maw={260} lineClamp={2} title={error}>
        ⚠️ {error}
      </Text>
    </Group>
  );
}
