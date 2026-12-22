import { Group, SegmentedControl, Text, Tooltip } from '@mantine/core';
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { ErrorApi, guardarAjustes, obtenerConfig } from '../api/cliente';
import { estaEsperandoVelas, useEsperandoVelas } from '../velas/cargaVelas';
import { estaCargandoMarco, useCargaMarco } from '../marco/cargaMarco';
import { estaBloqueadaUi, iniciarBloqueoUi, terminarAlCalmarse, useBloqueoUi } from '../util/bloqueoUi';
import { useMarcoGlobal } from '../marco/useMarcoGlobal';
import { ModoContext, useModoInterfaz, type ModoInterfaz } from './useModoInterfaz';

/**
 * Modo de la interfaz: «Básico» (3 pestañas y ajustes reducidos) o «Avanzado» (todo).
 * Además de lo que se ve, cada modo tiene su propio «Estilo» (los filtros técnicos de cada marco, ver
 * nucleo/perfiles_modo.py); activos, marco, dinero y avisos son comunes a los dos.
 * Se guarda en la configuración (`modo_interfaz`) y se recuerda localmente para no parpadear al abrir.
 */

const CLAVE_LOCAL = 'warren.modo';

const esModo = (m: unknown): m is ModoInterfaz => m === 'Básico' || m === 'Avanzado';

function modoLocal(): ModoInterfaz {
  try {
    const m = window.localStorage.getItem(CLAVE_LOCAL);
    if (esModo(m)) return m;
  } catch {
    // Sin almacenamiento local.
  }
  return 'Avanzado';
}

function recordar(m: ModoInterfaz) {
  try {
    window.localStorage.setItem(CLAVE_LOCAL, m);
  } catch {
    // Ignorado.
  }
}

export function ModoInterfazProvider({
  children,
  versionAjustes = 0,
  onCambiado,
}: {
  children: ReactNode;
  versionAjustes?: number;
  /** Tras cambiar de modo: cada modo tiene su propio estilo (activos, marco, dinero y avisos son comunes). */
  onCambiado?: () => void;
}) {
  const [modo, setModo] = useState<ModoInterfaz>(modoLocal);
  const [error, setError] = useState<string | null>(null);
  const pendiente = useRef(0);

  // El modo guardado manda (p. ej. si se cambió en otra pestaña del navegador).
  useEffect(() => {
    let vivo = true;
    const leer = () =>
      obtenerConfig()
        .then((r) => {
          const m = r.config?.modo_interfaz;
          if (vivo && pendiente.current === 0 && esModo(m)) {
            setModo(m);
            recordar(m);
          }
        })
        .catch(() => {});
    void leer();
    const onCfg = () => void leer();
    window.addEventListener('warren:config-actualizada', onCfg);
    return () => {
      vivo = false;
      window.removeEventListener('warren:config-actualizada', onCfg);
    };
  }, [versionAjustes]);

  const modoRef = useRef(modo);
  modoRef.current = modo;
  const cambiar = useCallback((m: ModoInterfaz) => {
    if (!esModo(m)) return;
    // Mientras se descargan velas (p. ej. tras cambiar el horario extendido) no se cambia de modo.
    if (estaEsperandoVelas()) return;
    // Ni mientras cargan los datos del marco recién elegido.
    if (estaCargandoMarco()) return;
    if (estaBloqueadaUi()) return;
    const anterior = modoRef.current;
    setModo(m);
    recordar(m);
    setError(null);
    pendiente.current += 1;
    // Capa con spinner (pestañas y cabecera bloqueadas) hasta que las pantallas cargan el estilo del modo nuevo.
    const finBloqueo = iniciarBloqueoUi(`🔄 Cambiando a modo ${m === 'Básico' ? 'básico' : 'avanzado'}…`);
    guardarAjustes({ compartidos: { modo_interfaz: m } }, { sinCapaVeredictos: true })
      .then(() => {
        // El modo nuevo trae sus propios ajustes: que todo (marco, radar, gráfico…) los vuelva a leer.
        window.dispatchEvent(new CustomEvent('warren:config-actualizada'));
        onCambiado?.();
      })
      .catch((e) => {
        // Sin guardar, el servidor sigue en el modo anterior (con su estilo): la interfaz vuelve a él.
        setModo(anterior);
        recordar(anterior);
        setError(
          e instanceof ErrorApi && e.status === 422
            ? 'La API en marcha es de una versión anterior: reinicia la app para cambiar de modo.'
            : `No se pudo cambiar de modo: ${e instanceof Error ? e.message : 'error desconocido'}.`,
        );
      })
      .finally(() => {
        pendiente.current -= 1;
        terminarAlCalmarse(finBloqueo);
      });
  }, [onCambiado]);

  const valor = useMemo(() => ({ modo, basico: modo === 'Básico', cambiar, error }), [modo, cambiar, error]);
  return <ModoContext.Provider value={valor}>{children}</ModoContext.Provider>;
}

/** Selector de la cabecera. */
export function SelectorModoInterfaz() {
  const { modo, cambiar, error } = useModoInterfaz();
  const cargandoVelas = useEsperandoVelas();
  const cargandoMarco = useCargaMarco();
  const bloqueo = useBloqueoUi();
  const { marco } = useMarcoGlobal();
  const selector = (
    <Tooltip
      label={
        error ??
        (cargandoMarco ? `⏱️ Cargando las velas del marco ${marco}… Podrás cambiar de modo en cuanto terminen.` : null) ??
        (bloqueo ? `${bloqueo} Podrás cambiar de modo en cuanto termine.` : null) ??
        (cargandoVelas
          ? '⏳ Descargando velas por el cambio de horario extendido (u otro ajuste de descarga). Podrás cambiar de modo en cuanto terminen.'
          : null) ??
        'Básico: lo esencial para decidir (señales, gráfico y tus operaciones) con ajustes simples. ' +
          'Avanzado: todas las pestañas y ajustes. Cada modo guarda su propio estilo (los filtros técnicos ' +
          'que fija Prudente/Equilibrado/Agresivo): lo que cambies en uno no toca el otro, salvo en los marcos donde ' +
          'el básico use la configuración del avanzado. Tus activos, el ' +
          'marco temporal, tu dinero y los avisos son comunes a los dos.'
      }
      color={error ? 'red' : undefined}
      multiline
      w={280}
    >
      <SegmentedControl
        size="xs"
        value={modo}
        disabled={cargandoVelas || cargandoMarco || Boolean(bloqueo)}
        onChange={(v) => cambiar(v as ModoInterfaz)}
        data={[
          { value: 'Básico', label: '🌱 Básico' },
          { value: 'Avanzado', label: '🧠 Avanzado' },
        ]}
        aria-label="Modo de la interfaz"
      />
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
