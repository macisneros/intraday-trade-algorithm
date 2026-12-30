import { Button, Group, Select, SimpleGrid, Stack, Text, TextInput } from '@mantine/core';
import { useState } from 'react';
import { MARCOS_ESTILO } from '../ajustes/estilos';
import { claveDiaNy } from '../notificaciones/formato';
import { CONCLUSION, NOMBRE_TIPO, SIN_FILTROS, Z_LISTAS, hayFiltros, type FiltrosIA } from './formato';

const OTRO_DIA = 'otro';
const esDia = (fecha: string) => /^\d{4}-/.test(fecha);

const TIPOS = Object.entries(NOMBRE_TIPO).map(([value, label]) => ({ value, label }));
const CONCLUSIONES = Object.entries(CONCLUSION).map(([value, { texto }]) => ({ value, label: texto }));
const FECHAS = [
  { value: 'hoy', label: 'Hoy' },
  { value: 'ayer', label: 'Ayer' },
  { value: '7d', label: 'Últimos 7 días' },
  { value: '30d', label: 'Últimos 30 días' },
  { value: OTRO_DIA, label: 'Otro día…' },
];
const DIRECCIONES = [
  { value: 'LONG', label: 'Compra' },
  { value: 'SHORT', label: 'Venta' },
];

/** Una lista corta, con «Todos» como primera opción. */
function Lista({ label, todos = 'Todos', data, value, onChange }: { label: string; todos?: string; data: { value: string; label: string }[]; value: string; onChange: (v: string) => void }) {
  return (
    <Select
      label={label}
      size="xs"
      data={[{ value: '', label: todos }, ...data]}
      value={value}
      allowDeselect={false}
      comboboxProps={{ zIndex: Z_LISTAS }}
      // Es una lista: sin el cursor de escribir.
      styles={{ input: { caretColor: 'transparent', cursor: 'pointer' } }}
      onChange={(v) => onChange(v ?? '')}
    />
  );
}

/** El día escrito: a medio teclear el año («0002») todavía no filtra. */
function CampoDia({ dia, onDia }: { dia: string; onDia: (dia: string) => void }) {
  const [texto, setTexto] = useState(dia);
  return (
    <TextInput
      type="date"
      label="Día (NY)"
      size="xs"
      value={texto}
      max={claveDiaNy(new Date())}
      onChange={(e) => {
        const v = e.currentTarget.value;
        setTexto(v);
        if (/^20\d\d-/.test(v)) onDia(v);
      }}
    />
  );
}

interface Props {
  filtros: FiltrosIA;
  onChange: (f: FiltrosIA) => void;
  activos: string[];
  /** Cuántos análisis cumplen los filtros; `null` mientras se cuentan. */
  total: number | null;
}

export function FiltrosHistorial({ filtros, onChange, activos, total }: Props) {
  const poner = (parcial: Partial<FiltrosIA>) => onChange({ ...filtros, ...parcial });
  return (
    <Stack gap={6}>
      <SimpleGrid cols={2} spacing="xs" verticalSpacing={6}>
        <Lista label="Tipo" data={TIPOS} value={filtros.tipo} onChange={(v) => poner({ tipo: v as FiltrosIA['tipo'] })} />
        <Select
          label="Activo"
          size="xs"
          placeholder="Todos"
          searchable
          clearable
          clearButtonProps={{ 'aria-label': 'Ver todos los activos' }}
          comboboxProps={{ zIndex: Z_LISTAS }}
          nothingFoundMessage="Sin análisis de ese activo"
          // El elegido sale siempre, aunque se haya borrado su último análisis.
          data={[...new Set([...activos, ...(filtros.ticker ? [filtros.ticker] : [])])]}
          value={filtros.ticker || null}
          onChange={(v) => poner({ ticker: v ?? '' })}
        />
        <Lista label="Conclusión" todos="Todas" data={CONCLUSIONES} value={filtros.conclusion} onChange={(v) => poner({ conclusion: v as FiltrosIA['conclusion'] })} />
        <Lista label="Compra / Venta" todos="Las dos" data={DIRECCIONES} value={filtros.direccion} onChange={(v) => poner({ direccion: v as FiltrosIA['direccion'] })} />
        <Lista label="Marco" data={MARCOS_ESTILO.map((m) => ({ value: m, label: m }))} value={filtros.marco} onChange={(marco) => poner({ marco })} />
        <Lista
          label="Fecha"
          todos="Cualquiera"
          data={FECHAS}
          value={esDia(filtros.fecha) ? OTRO_DIA : filtros.fecha}
          onChange={(v) => poner({ fecha: v === OTRO_DIA ? claveDiaNy(new Date()) : v })}
        />
        {esDia(filtros.fecha) ? <CampoDia dia={filtros.fecha} onDia={(fecha) => poner({ fecha })} /> : null}
      </SimpleGrid>
      {hayFiltros(filtros) ? (
        <Group justify="space-between" gap="xs">
          <Text size="xs" c="dimmed">
            {total === null ? 'Buscando…' : `${total} ${total === 1 ? 'análisis cumple' : 'análisis cumplen'} los filtros`}
          </Text>
          <Button size="compact-xs" variant="subtle" color="gray" onClick={() => onChange(SIN_FILTROS)}>
            Quitar filtros
          </Button>
        </Group>
      ) : null}
    </Stack>
  );
}
