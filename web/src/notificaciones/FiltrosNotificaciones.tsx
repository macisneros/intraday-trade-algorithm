import { Button, Chip, Group, MultiSelect, Radio, Stack, Text, Tooltip } from '@mantine/core';
import {
  FECHAS_FILTRO,
  MARCOS_TEMPORALES,
  TIPOS_NOTIFICACION,
  type FechaFiltro,
  type FiltrosNotificacionesState,
} from '../api/tipos';
import { hayFiltrosActivos } from './formato';

export interface FiltrosNotificacionesProps {
  filtros: FiltrosNotificacionesState;
  activosDisponibles: string[];
  onChange: (nuevos: FiltrosNotificacionesState) => void;
  onQuitarFiltros: () => void;
  ocultarQuitarFiltros?: boolean;
}

export function FiltrosNotificaciones({
  filtros,
  activosDisponibles,
  onChange,
  onQuitarFiltros,
  ocultarQuitarFiltros = false,
}: FiltrosNotificacionesProps) {
  // Un activo elegido sigue en la lista aunque ya no le queden notificaciones.
  const opcionesActivos = Array.from(
    new Set([...activosDisponibles, ...filtros.activos]),
  ).sort();

  const filtrando = hayFiltrosActivos(filtros);

  return (
    <Stack gap="sm">
      <div>
        <Text size="xs" fw={600} mb={6} c="gray.3">
          Tipo:
        </Text>
        <Chip.Group
          multiple
          value={filtros.tipos}
          onChange={(tipos) => onChange({ ...filtros, tipos })}
        >
          <Group gap={6} wrap="wrap">
            {TIPOS_NOTIFICACION.map((tipo) => (
              <Chip key={tipo} value={tipo} size="xs" variant="light">
                {tipo}
              </Chip>
            ))}
          </Group>
        </Chip.Group>
      </div>

      <div>
        <Group gap={6} mb={6} align="center">
          <Text size="xs" fw={600} c="gray.3">
            Marco temporal:
          </Text>
          <Tooltip
            label="Los avisos sin marco (SL/TP de posiciones) solo se ven sin este filtro."
            multiline
            w={240}
            withArrow
          >
            <Text
              component="span"
              size="xs"
              c="dimmed"
              style={{ cursor: 'help' }}
              aria-label="Ayuda sobre filtro de marco temporal"
            >
              ⓘ
            </Text>
          </Tooltip>
        </Group>
        <Chip.Group
          multiple
          value={filtros.marcos}
          onChange={(marcos) => onChange({ ...filtros, marcos })}
        >
          <Group gap={6} wrap="wrap">
            {MARCOS_TEMPORALES.map((marco) => (
              <Chip key={marco} value={marco} size="xs" variant="light">
                {marco}
              </Chip>
            ))}
          </Group>
        </Chip.Group>
      </div>

      <MultiSelect
        label="Activo:"
        placeholder="Todos"
        data={opcionesActivos}
        value={filtros.activos}
        onChange={(activos) => onChange({ ...filtros, activos })}
        searchable
        clearable
        size="xs"
        nothingFoundMessage="Sin activos"
      />

      <Radio.Group
        label="Fecha:"
        value={filtros.fecha}
        onChange={(valor) => onChange({ ...filtros, fecha: valor as FechaFiltro })}
        size="xs"
      >
        <Group mt={6} gap="md">
          {FECHAS_FILTRO.map((opcion) => (
            <Radio key={opcion} value={opcion} label={opcion} size="xs" />
          ))}
        </Group>
      </Radio.Group>

      {filtrando && !ocultarQuitarFiltros && (
        <Button
          variant="default"
          size="xs"
          fullWidth
          onClick={onQuitarFiltros}
        >
          Quitar filtros
        </Button>
      )}
    </Stack>
  );
}
