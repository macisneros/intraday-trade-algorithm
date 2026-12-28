import { useCallback, useEffect, useRef, useState } from 'react';
import { ActionIcon, Group, Text, Tooltip } from '@mantine/core';
import { guardarAjustes, obtenerConfig } from '../api/cliente';

type Canal = 'movil' | 'navegador';

/** El archivo guarda cada canal para las señales y para las alertas de precio: van siempre iguales (`nucleo/canales_avisos.py`). */
const CLAVES: Record<Canal, [string, string]> = {
  movil: ['ntfy_movil_senales', 'ntfy_movil_alertas'],
  navegador: ['browser_notif_senales', 'browser_notif_alertas'],
};
const CANALES: { canal: Canal; icono: string; nombre: string; donde: string }[] = [
  { canal: 'movil', icono: '📱', nombre: 'Avisos en el móvil', donde: 'a la app ntfy de tu móvil' },
  { canal: 'navegador', icono: '🌐', nombre: 'Avisos en el navegador', donde: 'aquí, con una tarjeta y un sonido mientras la app esté abierta' },
];

interface Estado {
  movil: boolean;
  navegador: boolean;
  conTema: boolean;
  /** Hay notificaciones o alertas de precio activadas en ⚙️ Ajustes. */
  hayAvisos: boolean;
}

/** 📱 🌐 Botones de la cabecera: por dónde llegan los avisos, tanto las notificaciones como las alertas de precio. */
export function BotonesCanales({ versionAjustes = 0 }: { versionAjustes?: number }) {
  const [estado, setEstado] = useState<Estado | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [guardando, setGuardando] = useState<Canal | null>(null);
  // Una lectura pedida antes del último clic traería lo de antes.
  const lectura = useRef(0);

  const leer = useCallback(async () => {
    const id = ++lectura.current;
    try {
      const r = await obtenerConfig();
      if (id !== lectura.current || !r.config) return;
      const c = r.config;
      const encendido = (canal: Canal, vacio: boolean) => CLAVES[canal].some((k) => (c[k] ?? vacio) === true);
      setEstado({
        movil: encendido('movil', true),
        navegador: encendido('navegador', false),
        conTema: r.ntfy_tema_configurado === true,
        hayAvisos: c.ntfy_activo !== false || c.ntfy_alertas_precio !== false,
      });
    } catch {
      // Sin API: se queda lo último que se leyó.
    }
  }, []);

  useEffect(() => {
    void leer();
    const onCfg = () => void leer();
    window.addEventListener('warren:config-actualizada', onCfg);
    return () => window.removeEventListener('warren:config-actualizada', onCfg);
  }, [leer, versionAjustes]);

  if (!estado) return null;

  const alternar = async (canal: Canal) => {
    if (guardando) return;
    const valor = !estado[canal];
    lectura.current += 1;
    setGuardando(canal);
    setError(null);
    setEstado({ ...estado, [canal]: valor });
    try {
      await guardarAjustes({ compartidos: Object.fromEntries(CLAVES[canal].map((k) => [k, valor])) }, { sinCapaVeredictos: true });
      window.dispatchEvent(new CustomEvent('warren:config-actualizada'));
    } catch (e) {
      setEstado((x) => (x ? { ...x, [canal]: !valor } : x));
      setError(`No se pudo guardar: ${e instanceof Error ? e.message : 'error desconocido'}`);
    } finally {
      setGuardando(null);
    }
  };

  return (
    <Group gap={6} wrap="nowrap">
      {CANALES.map(({ canal, icono, nombre, donde }) => {
        const sinTema = canal === 'movil' && !estado.conTema;
        const encendido = estado[canal] && !sinTema;
        const enVano = encendido && !estado.hayAvisos;
        const ayuda = sinTema
          ? `${nombre}: primero escribe tu topic de ntfy en ⚙️ Ajustes → 🔔 Notificaciones, en modo avanzado.`
          : enVano
            ? `${nombre}: encendido, pero no llegará nada: las notificaciones y las alertas de precio están apagadas en ⚙️ Ajustes.`
            : encendido
              ? `${nombre}: encendido. Las notificaciones y las alertas de precio llegan ${donde}. Púlsalo para apagarlo.`
              : `${nombre}: apagado. Púlsalo para que las notificaciones y las alertas de precio lleguen ${donde}.`;
        return (
          <Tooltip key={canal} label={ayuda} multiline w={260} withArrow>
            <ActionIcon
              size={30}
              variant={encendido ? 'light' : 'default'}
              color={enVano ? 'yellow' : 'teal'}
              aria-label={nombre}
              aria-pressed={encendido}
              aria-disabled={sinTema || undefined}
              data-disabled={sinTema || undefined}
              onClick={() => (sinTema ? undefined : void alternar(canal))}
              style={encendido ? { borderColor: `var(--mantine-color-${enVano ? 'yellow' : 'teal'}-6)` } : undefined}
            >
              <span style={encendido ? undefined : { filter: 'grayscale(1)', opacity: 0.45 }}>{icono}</span>
            </ActionIcon>
          </Tooltip>
        );
      })}
      {error ? (
        <Text size="xs" c="red" maw={260} lineClamp={2} title={error}>
          ⚠️ {error}
        </Text>
      ) : null}
    </Group>
  );
}
