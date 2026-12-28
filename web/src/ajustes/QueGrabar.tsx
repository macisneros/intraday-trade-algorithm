import { Group, MultiSelect, Select, Stack, Text } from '@mantine/core';
import { BotonCargarCache } from '../cache/TickerCache';
import { SelectorSectores } from '../sectores/SelectorSectores';
import { POR_SECTOR } from '../sectores/sectores';

export interface Grabar {
  alcance: string;
  tickers: string[];
  sectores: string[];
  direccion: string;
}

interface Props {
  /** «en vivo» o «del pasado»: cada grabación tiene lo suyo. */
  cual: string;
  valor: Grabar;
  onCambio: (parcial: Partial<Grabar>) => void;
  tickersRadar: string[];
  favoritos: string[];
}

const ALCANCES = ['Todos los activos', 'Favoritos', POR_SECTOR, 'Activos específicos'];
const DIRECCIONES = [
  { value: 'Ambos', label: 'Compras y ventas' },
  { value: 'Compras', label: 'Solo compras' },
  { value: 'Ventas', label: 'Solo ventas' },
];

/** Qué activos y qué dirección se graban. */
export function QueGrabar({ cual, valor, onCambio, tickersRadar, favoritos }: Props) {
  const { alcance, tickers, sectores, direccion } = valor;
  const opciones = Array.from(new Set([...tickersRadar, ...tickers]));
  return (
    <Stack gap={6}>
      <Group gap="xs" wrap="nowrap" grow>
        <Select
          label="Activos"
          aria-label={`Activos a grabar ${cual}`}
          data={ALCANCES}
          value={alcance}
          onChange={(v) => v && onCambio({ alcance: v })}
          allowDeselect={false}
          size="xs"
        />
        <Select
          label="Dirección"
          aria-label={`Dirección a grabar ${cual}`}
          data={DIRECCIONES}
          value={direccion}
          onChange={(v) => v && onCambio({ direccion: v })}
          allowDeselect={false}
          size="xs"
        />
      </Group>

      {alcance === 'Favoritos' && (
        <Text size="xs" c={favoritos.length ? 'dimmed' : 'yellow'}>
          {favoritos.length
            ? `⭐ ${favoritos.length} favorito(s): ${favoritos.slice(0, 6).join(', ')}${favoritos.length > 6 ? ` (+${favoritos.length - 6})` : ''}`
            : '⚠️ No tienes ⭐ Favoritos en el Radar: no se grabará ninguna señal.'}
        </Text>
      )}

      {alcance === POR_SECTOR && (
        <SelectorSectores
          tickers={tickersRadar}
          sectores={sectores}
          onCambio={(v) => onCambio({ sectores: v })}
          ariaLabel={`Sectores a grabar ${cual}`}
          detalle
        />
      )}

      {alcance === 'Activos específicos' && (
        <>
          <Group gap={6} align="flex-end" wrap="nowrap">
            <MultiSelect
              aria-label={`Activos específicos ${cual}`}
              data={opciones}
              value={tickers}
              onChange={(v) => onCambio({ tickers: v })}
              searchable
              size="xs"
              placeholder="Elige activos o pulsa 📋…"
              style={{ flex: 1 }}
            />
            <BotonCargarCache
              opciones={opciones}
              onCargar={(tks) => onCambio({ tickers: tks })}
              ariaLabel={`Cargar activos a grabar ${cual} desde caché`}
            />
          </Group>
          {tickers.length === 0 && (
            <Text size="xs" c="yellow">
              ⚠️ Elige al menos un activo.
            </Text>
          )}
        </>
      )}
    </Stack>
  );
}
