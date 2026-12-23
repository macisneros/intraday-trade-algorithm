import { MultiSelect, Stack, Text } from '@mantine/core';
import { filtrarPorSector, opcionesSector, SIN_SECTOR, sectorDe, useSectores } from './sectores';

interface Props {
  /** Activos entre los que se elige: solo salen los sectores que tienen alguno. */
  tickers: string[];
  sectores: string[];
  onCambio: (sectores: string[]) => void;
  disabled?: boolean;
  ariaLabel?: string;
  /** Avisos y grabaciones: dice qué activos entran, incluidos los que aún no tienen sector conocido. */
  detalle?: boolean;
  w?: number;
}

/** 🏷️ Elegir uno o varios sectores, con cuántos activos tiene cada uno. */
export function SelectorSectores({ tickers, sectores, onCambio, disabled = false, ariaLabel, detalle = false, w }: Props) {
  const mapa = useSectores(true);
  const unicos = Array.from(new Set(tickers.map((t) => t.toUpperCase())));
  const dentro = mapa ? filtrarPorSector(unicos, sectores, mapa, detalle) : [];
  const sinSector = mapa ? dentro.filter((t) => sectorDe(mapa, t) === SIN_SECTOR) : [];
  return (
    <Stack gap={4} style={w ? undefined : { flex: 1, minWidth: 220 }} w={w}>
      <MultiSelect
        label="Sectores:"
        aria-label={ariaLabel}
        size="xs"
        data={mapa ? opcionesSector(unicos, sectores, mapa, detalle) : sectores}
        value={sectores}
        onChange={onCambio}
        searchable
        disabled={disabled}
        placeholder={sectores.length ? undefined : mapa ? 'Elige sectores…' : 'Cargando sectores…'}
      />
      {!detalle ? null : sectores.length === 0 ? (
        <Text size="xs" c="yellow">
          ⚠️ Elige al menos un sector.
        </Text>
      ) : mapa ? (
        <Text size="xs" c="dimmed">
          {dentro.length} activo(s): {dentro.join(', ')}
          {sinSector.length ? `. Aún sin sector conocido, incluidos para no perder nada: ${sinSector.join(', ')}` : ''}
        </Text>
      ) : null}
    </Stack>
  );
}
