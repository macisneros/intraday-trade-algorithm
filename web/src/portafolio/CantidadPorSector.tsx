import { Group, Select } from '@mantine/core';
import type { Cantidad } from './cantidades';

/** Cuántos activos entran de cada sector que hay en el radar. Con 0 no entra ninguno. */
export function CantidadPorSector({ cantidades, cambiar }: { cantidades: Cantidad[]; cambiar: (sector: string, n: number) => void }) {
  return (
    <Group gap="sm" align="flex-end" wrap="wrap">
      {cantidades.map(({ sector, n, hay }) => (
        <Select
          key={sector}
          label={`${sector} (hay ${hay})`}
          size="xs"
          w={195}
          allowDeselect={false}
          value={String(n)}
          onChange={(v) => v && cambiar(sector, Number(v))}
          data={Array.from({ length: hay + 1 }, (_, i) => String(i))}
        />
      ))}
    </Group>
  );
}
