import { SegmentedControl, Tooltip } from '@mantine/core';
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { ErrorApi, guardarAjustes, obtenerConfig } from '../api/cliente';
import { ModoContext, useModoInterfaz, type ModoInterfaz } from './useModoInterfaz';

/**
 * Modo de la interfaz: «Básico» (3 pestañas y ajustes reducidos) o «Avanzado» (todo).
 * Solo cambia lo que se ve: el motor y los cálculos usan siempre la configuración completa.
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

  const cambiar = useCallback((m: ModoInterfaz) => {
    if (!esModo(m)) return;
    setModo(m);
    recordar(m);
    setError(null);
    pendiente.current += 1;
    guardarAjustes({ compartidos: { modo_interfaz: m } })
      .then(() => {
        // El modo nuevo trae sus propios ajustes: que todo (marco, radar, gráfico…) los vuelva a leer.
        window.dispatchEvent(new CustomEvent('warren:config-actualizada'));
        onCambiado?.();
      })
      .catch((e) =>
        setError(
          e instanceof ErrorApi && e.status === 422
            ? 'La API en marcha es de una versión anterior: reinicia la app para recordar el modo.'
            : e instanceof Error
              ? e.message
              : 'No se pudo guardar el modo.',
        ),
      )
      .finally(() => {
        pendiente.current -= 1;
      });
  }, [onCambiado]);

  const valor = useMemo(() => ({ modo, basico: modo === 'Básico', cambiar, error }), [modo, cambiar, error]);
  return <ModoContext.Provider value={valor}>{children}</ModoContext.Provider>;
}

/** Selector de la cabecera. */
export function SelectorModoInterfaz() {
  const { modo, cambiar, error } = useModoInterfaz();
  return (
    <Tooltip
      label={
        error ??
        'Básico: lo esencial para decidir (señales, gráfico y tus operaciones) con ajustes simples. ' +
          'Avanzado: todas las pestañas y ajustes. Cada modo guarda su propio estilo (los filtros técnicos ' +
          'que fija Prudente/Equilibrado/Agresivo): lo que cambies en uno no toca el otro. Tus activos, el ' +
          'marco temporal, tu dinero y los avisos son comunes a los dos.'
      }
      color={error ? 'red' : undefined}
      multiline
      w={280}
    >
      <SegmentedControl
        size="xs"
        value={modo}
        onChange={(v) => cambiar(v as ModoInterfaz)}
        data={[
          { value: 'Básico', label: '🌱 Básico' },
          { value: 'Avanzado', label: '🧠 Avanzado' },
        ]}
        aria-label="Modo de la interfaz"
      />
    </Tooltip>
  );
}
