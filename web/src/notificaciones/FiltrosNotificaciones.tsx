import { Button, Chip, Group, MultiSelect, Radio, SimpleGrid, Stack, Text, TextInput, Tooltip } from '@mantine/core';
import {
  FECHAS_FILTRO,
  MARCOS_TEMPORALES,
  OTRO_DIA,
  TIPOS_NOTIFICACION,
  type FechaFiltro,
  type FiltrosNotificacionesState,
} from '../api/tipos';
import { claveDiaNy, hayFiltrosActivos, HORAS_BOLSA } from './formato';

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
        // Por encima del panel (`.notif-sidebar-derecho`, 410); si no, la lista queda detrás.
        comboboxProps={{ zIndex: 450 }}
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
        onChange={(valor) => onChange({ ...filtros, fecha: valor as FechaFiltro, ...(valor === OTRO_DIA ? { dia: filtros.dia || claveDiaNy(new Date()), hora_desde: filtros.hora_desde || HORAS_BOLSA.desde, hora_hasta: filtros.hora_hasta || HORAS_BOLSA.hasta } : {}) })}
        size="xs"
      >
        <Group mt={6} gap="md">
          {FECHAS_FILTRO.map((opcion) => (
            <Radio key={opcion} value={opcion} label={opcion} size="xs" />
          ))}
        </Group>
      </Radio.Group>
      {filtros.fecha === OTRO_DIA ? (
        <SimpleGrid cols={3} spacing={6} verticalSpacing="xs">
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
            // Vacía mientras se escribe; al salir, la de la bolsa.
            onBlur={() => filtros.hora_desde || onChange({ ...filtros, hora_desde: HORAS_BOLSA.desde })}
          />
          <TextInput
            type="time"
            size="xs"
            label="Hasta"
            value={filtros.hora_hasta ?? ''}
            onChange={(e) => onChange({ ...filtros, hora_hasta: e.currentTarget.value })}
            onBlur={() => filtros.hora_hasta || onChange({ ...filtros, hora_hasta: HORAS_BOLSA.hasta })}
          />
          <Text size="xs" c={horasAlReves ? 'red' : 'dimmed'} style={{ gridColumn: '1 / -1' }}>
            {horasAlReves ? '«Hasta» va antes que «Desde».' : 'Hora de Nueva York, en horario de bolsa. Para ver el día entero, pon de 12:00 a.m. a 11:59 p.m.'}
          </Text>
        </SimpleGrid>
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
