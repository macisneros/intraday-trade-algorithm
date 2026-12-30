import { Button, Group, Select, SimpleGrid, Stack, Text, TextInput } from '@mantine/core';
import { useState } from 'react';
import { MARCOS_ESTILO } from '../ajustes/estilos';
import { claveDiaNy } from '../notificaciones/formato';
import { CONCLUSION, NOMBRE_TIPO, SIN_FILTROS, Z_LISTAS, hayFiltros, type FiltrosIA } from './formato';

const RANGO = 'rango';

const TIPOS = Object.entries(NOMBRE_TIPO).map(([value, label]) => ({ value, label }));
const CONCLUSIONES = Object.entries(CONCLUSION).map(([value, { texto }]) => ({ value, label: texto }));
const FECHAS = [
  { value: 'hoy', label: 'Hoy' },
  { value: 'ayer', label: 'Ayer' },
  { value: '7d', label: 'Últimos 7 días' },
  { value: '30d', label: 'Últimos 30 días' },
  { value: RANGO, label: 'Elegir fechas…' },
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

/** Un día y una hora. A medio teclear el año («0002») todavía no filtra; con la hora vacía cuenta `horaPorDefecto`. */
function CampoMomento({ nombre, valor, horaPorDefecto, onValor }: { nombre: string; valor: string; horaPorDefecto: string; onValor: (v: string) => void }) {
  const [dia, setDia] = useState(valor.slice(0, 10));
  const [hora, setHora] = useState(valor.slice(11));
  const poner = (d: string, h: string) => {
    setDia(d);
    setHora(h);
    if (/^20\d\d-/.test(d)) onValor(`${d}T${h || horaPorDefecto}`);
  };
  return (
    <>
      <TextInput type="date" label={nombre} size="xs" value={dia} max={claveDiaNy(new Date())} onChange={(e) => poner(e.currentTarget.value, hora)} />
      <TextInput type="time" label="Hora (NY)" aria-label={`${nombre}: hora (NY)`} size="xs" value={hora} onChange={(e) => poner(dia, e.currentTarget.value)} />
    </>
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
          value={filtros.fecha}
          onChange={(fecha) => {
            const hoy = claveDiaNy(new Date());
            poner(fecha === RANGO ? { fecha, desde: `${hoy}T00:00`, hasta: `${hoy}T23:59` } : { fecha, desde: '', hasta: '' });
          }}
        />
        {filtros.fecha === RANGO ? (
          <>
            <CampoMomento nombre="Desde" valor={filtros.desde} horaPorDefecto="00:00" onValor={(desde) => poner({ desde })} />
            <CampoMomento nombre="Hasta" valor={filtros.hasta} horaPorDefecto="23:59" onValor={(hasta) => poner({ hasta })} />
          </>
        ) : null}
      </SimpleGrid>
      {filtros.desde > filtros.hasta ? (
        <Text size="xs" c="orange">
          «Desde» va después de «Hasta»: así no sale ninguno.
        </Text>
      ) : null}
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
