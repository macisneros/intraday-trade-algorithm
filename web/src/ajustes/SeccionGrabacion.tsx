import { Group, MultiSelect, Radio, Stack, Switch, Text } from '@mantine/core';
import { useHayCapaBloqueo } from '../util/useHayCapaBloqueo';
import { BotonCargarCache } from '../cache/TickerCache';
import { usePrecargarCache } from '../cache/useTickerCache';
import { SelectorSectores } from '../sectores/SelectorSectores';
import { POR_SECTOR } from '../sectores/sectores';

interface Props {
  grabarSenales: boolean;
  alcanceVivo: string;
  tickersVivo: string[];
  sectoresVivo: string[];
  direccion: string;
  tickersRadar: string[];
  favoritos: string[];
  replayActivo?: boolean;
  onCambio: (parcial: Record<string, unknown>) => void;
}

const ALCANCES = ['Todos los activos', 'Favoritos', POR_SECTOR, 'Activos específicos'] as const;
const DIRECCIONES = ['Ambos', 'Compras', 'Ventas'] as const;

export function SeccionGrabacion({
  grabarSenales,
  alcanceVivo,
  tickersVivo,
  sectoresVivo,
  direccion,
  tickersRadar,
  favoritos,
  replayActivo = false,
  onCambio,
}: Props) {
  const opciones = Array.from(new Set([...tickersRadar, ...tickersVivo]));
  const hayCapaBloqueo = useHayCapaBloqueo();

  usePrecargarCache('grabacion_vivo_tickers', {
    opciones,
    disabled: alcanceVivo !== 'Activos específicos',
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
          ⏪ Grabación en vivo pausada mientras Modo Replay está activo.
        </Text>
      )}
      <Radio.Group
        label="Dirección a grabar:"
        value={direccion}
        onChange={(v) => onCambio({ grabar_direccion: v })}
        size="xs"
        name="grabar_direccion"
      >
        <Stack gap={4} mt={4}>
          {DIRECCIONES.map((d) => (
            <Radio key={d} value={d} label={d} size="xs" />
          ))}
        </Stack>
      </Radio.Group>

      <Radio.Group
        label="Activos a grabar en vivo:"
        value={alcanceVivo}
        onChange={(v) => onCambio({ grabar_vivo_alcance: v })}
        size="xs"
        name="grabar_vivo_alcance"
      >
        <Stack gap={4} mt={4}>
          {ALCANCES.map((op) => (
            <Radio key={op} value={op} label={op} size="xs" />
          ))}
        </Stack>
      </Radio.Group>

      {alcanceVivo === 'Favoritos' && (
        <Text size="xs" c={favoritos.length === 0 && grabarSenales ? 'yellow' : 'dimmed'}>
          {favoritos.length > 0
            ? `⭐ ${favoritos.length} favorito(s) en Radar: ${favoritos.slice(0, 6).join(', ')}${favoritos.length > 6 ? ` (+${favoritos.length - 6})` : ''}`
            : grabarSenales
              ? '⚠️ No tienes ⭐ Favoritos en el Radar; no se grabará ninguna señal.'
              : '⭐ Sin favoritos seleccionados actualmente en el Radar.'}
        </Text>
      )}

      {alcanceVivo === POR_SECTOR && (
        <SelectorSectores
          tickers={tickersRadar}
          sectores={sectoresVivo}
          onCambio={(v) => onCambio({ grabar_vivo_sectores: v })}
          ariaLabel="Sectores a grabar en vivo"
          detalle
        />
      )}

      {alcanceVivo === 'Activos específicos' && (
        <>
          <Group gap={6} align="flex-end" wrap="nowrap">
            <MultiSelect
              label="Activos específicos (en vivo):"
              data={opciones}
              value={tickersVivo}
              onChange={(v) => onCambio({ grabar_vivo_tickers: v })}
              searchable
              size="xs"
              placeholder="Elige activos o pulsa 📋…"
              style={{ flex: 1 }}
            />
            <BotonCargarCache
              opciones={opciones}
              onCargar={(tks) => onCambio({ grabar_vivo_tickers: tks })}
              ariaLabel="Cargar activos de grabación desde caché"
            />
          </Group>
          {tickersVivo.length === 0 && grabarSenales && (
            <Text size="xs" c="yellow">
              ⚠️ Elige al menos un activo para grabar señales en vivo.
            </Text>
          )}
        </>
      )}

      <Text size="xs" c={grabarSenales && !replayActivo ? 'teal' : 'dimmed'}>
        {replayActivo
          ? '⏸️ Grabación en vivo pausada en Replay.'
          : grabarSenales
            ? `🟢 Grabación en vivo activa (${
                alcanceVivo === 'Favoritos'
                  ? `⭐ Favoritos (${favoritos.length})`
                  : alcanceVivo === 'Activos específicos'
                    ? `Específicos (${tickersVivo.length})`
                    : alcanceVivo === POR_SECTOR
                      ? sectoresVivo.join(', ') || 'ningún sector'
                      : 'Todos'
              }${direccion === 'Compras' ? ' · solo 🟢 Compras' : direccion === 'Ventas' ? ' · solo 🔴 Ventas' : ''}).`
            : '⏸️ Grabación en vivo apagada.'}
      </Text>

      <Text size="xs" c="dimmed">
        Para grabar señales históricas paso a paso o por rango, abre <b>⏪ Modo Replay y Retrospectiva</b> debajo.
      </Text>
    </Stack>
  );
}
