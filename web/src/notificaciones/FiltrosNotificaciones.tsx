import { Button, Chip, Group, MultiSelect, Radio, Stack, Text, TextInput, Tooltip } from '@mantine/core';
import {
  FECHAS_FILTRO,
  MARCOS_TEMPORALES,
  OTRO_DIA,
  TIPOS_NOTIFICACION,
  type FechaFiltro,
  type FiltrosNotificacionesState,
} from '../api/tipos';
import { claveDiaNy, hayFiltrosActivos } from './formato';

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
  const horasAlReves = Boolean(filtros.hora_desde && filtros.hora_hasta && filtros.hora_hasta < filtros.hora_desde);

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
        onChange={(valor) => onChange({ ...filtros, fecha: valor as FechaFiltro, ...(valor === OTRO_DIA ? { dia: filtros.dia || claveDiaNy(new Date()) } : {}) })}
        size="xs"
      >
        <Group mt={6} gap="md">
          {FECHAS_FILTRO.map((opcion) => (
            <Radio key={opcion} value={opcion} label={opcion} size="xs" />
          ))}
        </Group>
      </Radio.Group>
      {filtros.fecha === OTRO_DIA ? (
        <Group gap="xs" align="flex-end" wrap="wrap">
          <TextInput
            type="date"
            size="xs"
            label="Día (NY)"
            value={filtros.dia ?? ''}
            max={claveDiaNy(new Date())}
            onChange={(e) => {
              if (e.currentTarget.value) onChange({ ...filtros, dia: e.currentTarget.value });
            }}
          />
          <TextInput
            type="time"
            size="xs"
            label="Desde"
            value={filtros.hora_desde ?? ''}
            onChange={(e) => onChange({ ...filtros, hora_desde: e.currentTarget.value })}
          />
          <TextInput
            type="time"
            size="xs"
            label="Hasta"
            value={filtros.hora_hasta ?? ''}
            onChange={(e) => onChange({ ...filtros, hora_hasta: e.currentTarget.value })}
          />
          <Text size="xs" c={horasAlReves ? 'red' : 'dimmed'} w="100%">
            {horasAlReves ? '«Hasta» va antes que «Desde».' : 'Hora de Nueva York. Sin horas, el día entero.'}
          </Text>
        </Group>
      ) : null}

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
