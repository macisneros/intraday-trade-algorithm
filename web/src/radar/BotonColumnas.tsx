import { useState } from 'react';
import { Button, Checkbox, Group, Popover, SimpleGrid, Stack, Text, Tooltip } from '@mantine/core';
import type { ColumnaRadar } from '../api/tipos';
import { renderAyuda } from './AyudaMarkdown';
import { alternar } from './vistaRadar';

interface Props {
  /** Todas las que hay con los ajustes de ahora; las que no llevan grupo están siempre a la vista. */
  columnas: readonly ColumnaRadar[];
  ocultas: readonly string[];
  onChange: (ocultas: string[]) => void;
}

/** El título sin lo que cambia con los ajustes («Prob. Éxito (+2R · ATR…)» → «Prob. Éxito»). */
const nombreDe = (c: ColumnaRadar) => (c.id === 'Prob_1R' ? c.etiqueta.split(' (')[0] : c.etiqueta);

/** 👁️ Qué columnas se ven en Favoritos y en el Cuadro: un grupo entero o una a una. */
export function BotonColumnas({ columnas, ocultas, onChange }: Props) {
  const [abierto, setAbierto] = useState(false);
  const grupos = new Map<string, ColumnaRadar[]>();
  for (const c of columnas) if (c.grupo) grupos.set(c.grupo, [...(grupos.get(c.grupo) ?? []), c]);
  const nOcultas = columnas.filter((c) => ocultas.includes(c.id)).length;

  return (
    <Popover opened={abierto} onChange={setAbierto} position="bottom-start" withArrow shadow="md" withinPortal>
      <Popover.Target>
        <Button
          size="compact-xs"
          variant={abierto ? 'light' : 'default'}
          onClick={() => setAbierto((v) => !v)}
          aria-label="Columnas de las tablas del Radar"
        >
          👁️ Columnas{nOcultas ? ` (${nOcultas} ${nOcultas === 1 ? 'oculta' : 'ocultas'})` : ''} {abierto ? '▴' : '▾'}
        </Button>
      </Popover.Target>
      <Popover.Dropdown maw="calc(100vw - 32px)">
        <Stack gap="sm">
          <SimpleGrid cols={{ base: 1, xs: 2, md: 3 }} spacing="lg" verticalSpacing="sm">
            {[...grupos].map(([grupo, cols]) => {
              const ids = cols.map((c) => c.id);
              const vistas = ids.filter((id) => !ocultas.includes(id)).length;
              return (
                <Stack key={grupo} gap={6}>
                  <Checkbox
                    size="xs"
                    fw={600}
                    label={grupo}
                    checked={vistas === ids.length}
                    indeterminate={vistas > 0 && vistas < ids.length}
                    onChange={() => onChange(alternar(ocultas, ids, vistas === ids.length))}
                  />
                  {cols.map((c) => (
                    <Tooltip key={c.id} label={renderAyuda(c.ayuda)} disabled={!c.ayuda} multiline w={300} withArrow openDelay={400} position="right">
                      <div>
                        <Checkbox
                          size="xs"
                          ml="lg"
                          label={nombreDe(c)}
                          checked={!ocultas.includes(c.id)}
                          onChange={(e) => onChange(alternar(ocultas, [c.id], !e.currentTarget.checked))}
                        />
                      </div>
                    </Tooltip>
                  ))}
                </Stack>
              );
            })}
          </SimpleGrid>
          <Group justify="space-between" gap="md">
            <Text size="xs" c="dimmed">
              Solo cambia lo que ves en Favoritos y en el Cuadro.
            </Text>
            {nOcultas > 0 && (
              <Button size="compact-xs" variant="subtle" color="gray" onClick={() => onChange([])}>
                Mostrar todas
              </Button>
            )}
          </Group>
        </Stack>
      </Popover.Dropdown>
    </Popover>
  );
}
