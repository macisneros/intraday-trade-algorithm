import { Group, Select } from '@mantine/core';
import type { Instante, VelasPublicadas } from './instantes';

interface Props {
  etiqueta: string;
  datos: VelasPublicadas;
  valor: Instante;
  onCambio: (nuevo: Instante) => void;
  /** Se puede dejar sin fecha, y esto es lo que significa. */
  sinFecha?: string;
}

/** Fecha y, en los marcos intradía, hora NY entre las velas publicadas. */
export function SelectorInstante({ etiqueta, datos, valor, onCambio, sinFecha }: Props) {
  const horas = datos.es_intradia ? (datos.horas_por_fecha[valor.fecha] ?? []) : [];
  return (
    <Group gap="xs" wrap="nowrap" align="flex-end">
      <Select
        size="xs"
        label={etiqueta}
        data={datos.fechas_disponibles}
        value={valor.fecha || null}
        onChange={(v) => onCambio({ fecha: v ?? '', hora: v ? valor.hora : '' })}
        allowDeselect={false}
        clearable={Boolean(sinFecha)}
        placeholder={sinFecha}
        style={{ flex: 1, minWidth: 130 }}
      />
      {horas.length > 0 && (
        <Select
          size="xs"
          label="Hora NY"
          aria-label={`${etiqueta}: hora NY`}
          data={horas}
          value={valor.hora || null}
          onChange={(v) => v && onCambio({ ...valor, hora: v })}
          allowDeselect={false}
          w={92}
        />
      )}
    </Group>
  );
}
