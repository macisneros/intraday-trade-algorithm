import { Divider, Stack, Switch, Text } from '@mantine/core';
import { usePrecargarCache } from '../cache/useTickerCache';
import { useHayCapaBloqueo } from '../util/useHayCapaBloqueo';
import { GrabacionPasado } from './GrabacionPasado';
import { QueGrabar, type Grabar } from './QueGrabar';

interface Props {
  grabarSenales: boolean;
  vivo: Grabar;
  tickersRadar: string[];
  favoritos: string[];
  replayActivo?: boolean;
  onCambio: (parcial: Record<string, unknown>) => void;
  /** Terminó o se canceló una grabación del pasado. */
  onGrabado: () => void;
}

const CLAVES: Record<keyof Grabar, string> = {
  alcance: 'grabar_vivo_alcance',
  tickers: 'grabar_vivo_tickers',
  sectores: 'grabar_vivo_sectores',
  direccion: 'grabar_direccion',
};

/** 📹 Grabar señales: las que van saliendo y las de velas pasadas, cada una con sus activos y su dirección. */
export function SeccionGrabacion({ grabarSenales, vivo, tickersRadar, favoritos, replayActivo = false, onCambio, onGrabado }: Props) {
  const hayCapaBloqueo = useHayCapaBloqueo();

  usePrecargarCache('grabacion_vivo_tickers', {
    opciones: Array.from(new Set([...tickersRadar, ...vivo.tickers])),
    disabled: vivo.alcance !== 'Activos específicos',
    onAplicar: (tks) => onCambio({ grabar_vivo_tickers: tks }),
  });

  return (
    <Stack gap="xs">
      <Switch
        label="🔴 Grabar señales en vivo"
        checked={grabarSenales}
        // Tampoco mientras una capa de carga bloquea la interfaz.
        disabled={replayActivo || hayCapaBloqueo}
        onChange={(e) => onCambio({ grabar_senales: e.currentTarget.checked })}
      />
      {replayActivo && (
        <Text size="xs" c="dimmed">
          ⏪ En pausa mientras el Modo Replay está activo.
        </Text>
      )}
      <QueGrabar
        cual="en vivo"
        valor={vivo}
        onCambio={(p) => onCambio(Object.fromEntries(Object.entries(p).map(([k, v]) => [CLAVES[k as keyof Grabar], v])))}
        tickersRadar={tickersRadar}
        favoritos={favoritos}
      />
      <Divider label="📼 Del pasado" labelPosition="left" mt="xs" />
      <GrabacionPasado tickersRadar={tickersRadar} favoritos={favoritos} onGrabado={onGrabado} />
    </Stack>
  );
}
