import { useEffect, useMemo, useState } from 'react';
import {
  ActionIcon,
  Badge,
  Button,
  Collapse,
  Group,
  MultiSelect,
  NumberInput,
  Paper,
  Select,
  Stack,
  Text,
  TextInput,
} from '@mantine/core';
import { BotonCargarCache } from '../cache/TickerCache';
import { usePrecargarCache } from '../cache/useTickerCache';
import {
  OPS_CATEGORICOS,
  OPS_NUMERICOS,
  OPS_TEXTO,
  detectarTipoColumna,
  formatearReglaFiltro,
  valoresUnicosColumna,
  type ColumnaMenu,
  type EstadoMenuTabla,
  type ReglaFiltro,
} from './motorFiltros';

interface Props<T> {
  tablaKey: string;
  columnas: readonly ColumnaMenu[];
  filas: readonly T[];
  obtenerValor: (fila: T, col: string) => unknown;
  estado: EstadoMenuTabla;
  onChange: (nuevo: EstadoMenuTabla) => void;
  /** Con «Tickers precargados (caché)», agrega automáticamente regla Ticker contiene <caché>. */
  autofiltroCache?: boolean;
  tickersCacheFallback?: readonly string[];
  /** Columnas que solo se ordenan, porque la pantalla ya tiene su propio filtro para ellas. */
  sinFiltro?: readonly string[];
}

export function MenuTabla<T>({
  tablaKey,
  columnas,
  filas,
  obtenerValor,
  estado,
  onChange,
  autofiltroCache = false,
  tickersCacheFallback,
  sinFiltro,
}: Props<T>) {
  const [abierto, setAbierto] = useState(false);
  const [colOrd, setColOrd] = useState<string>(columnas[0]?.id ?? '');
  const [dirOrd, setDirOrd] = useState<'desc' | 'asc'>('desc');
  const [colFlt, setColFlt] = useState<string>(columnas[0]?.id ?? '');
  const [opFlt, setOpFlt] = useState<string>('>=');
  const [valNum, setValNum] = useState<number | string>('');
  const [valCat, setValCat] = useState<string[]>([]);
  const [valTxt, setValTxt] = useState<string>('');

  const mapaEtiquetas = useMemo(() => {
    const m = new Map<string, string>();
    for (const c of columnas) m.set(c.id, c.etiqueta);
    return m;
  }, [columnas]);

  const colOrdSegura = mapaEtiquetas.has(colOrd) ? colOrd : (columnas[0]?.id ?? '');
  const colsFiltro = columnas.filter((c) => !sinFiltro?.includes(c.id));
  const colFltSegura = colsFiltro.some((c) => c.id === colFlt) ? colFlt : (colsFiltro[0]?.id ?? '');
  const tipoFlt = useMemo(
    () => (colFltSegura ? detectarTipoColumna(filas, obtenerValor, colFltSegura) : 'texto'),
    [filas, obtenerValor, colFltSegura],
  );
  const opsDisponibles: readonly string[] =
    tipoFlt === 'numerico' ? OPS_NUMERICOS : tipoFlt === 'categorico' ? OPS_CATEGORICOS : OPS_TEXTO;
  const opSegura = opsDisponibles.includes(opFlt) ? opFlt : opsDisponibles[0];

  const opcionesCat = useMemo(
    () => (tipoFlt === 'categorico' && colFltSegura ? valoresUnicosColumna(filas, obtenerValor, colFltSegura) : []),
    [tipoFlt, filas, obtenerValor, colFltSegura],
  );

  // Al cambiar de columna de filtro, reinicia los borradores.
  useEffect(() => {
    setValNum('');
    setValCat([]);
    setValTxt('');
  }, [colFltSegura]);

  // Autofiltro por caché en tablas habilitadas (Volúmenes y Pre-Market) cuando cache_precargada está ON.
  const colTicker = columnas.find((c) => c.id.toLowerCase() === 'ticker')?.id;
  usePrecargarCache(`tc_autofiltro_${tablaKey}`, {
    disabled: !autofiltroCache || !colTicker,
    onAplicar: (tks) => {
      if (!colTicker || !tks.length) return;
      const sinTickerIncl = estado.flt.filter(
        (r) => !(r.col === colTicker && (r.op === 'es' || r.op === 'contiene')),
      );
      // Ya puesto (al recargar): no es un cambio de filtro, y no debe volver a la página 1.
      const mismo = estado.flt.some((r) => r.col === colTicker && r.op === 'contiene' && String(r.val) === String(tks));
      if (mismo && sinTickerIncl.length === estado.flt.length - 1) return;
      onChange({
        ...estado,
        flt: [...sinTickerIncl, { col: colTicker, op: 'contiene', val: tks }],
      });
    },
  });

  if (columnas.length === 0) return null;

  const agregarOrden = () => {
    if (!colOrdSegura) return;
    const sinDup = estado.ord.filter((r) => r.col !== colOrdSegura);
    onChange({ ...estado, ord: [...sinDup, { col: colOrdSegura, asc: dirOrd === 'asc' }] });
  };

  const agregarFiltro = () => {
    if (!colFltSegura) return;
    let regla: ReglaFiltro | null = null;
    if (tipoFlt === 'numerico') {
      const n = typeof valNum === 'number' ? valNum : Number(valNum);
      if (valNum === '' || !Number.isFinite(n)) return;
      regla = { col: colFltSegura, op: opSegura, val: n };
    } else if (tipoFlt === 'categorico' && (opSegura === 'es' || opSegura === 'no es')) {
      if (valCat.length === 0) return;
      regla = { col: colFltSegura, op: opSegura, val: valCat };
    } else {
      const limpio = valTxt.trim();
      if (!limpio) return;
      regla = { col: colFltSegura, op: opSegura, val: limpio };
    }
    const yaExiste = estado.flt.some((r) => JSON.stringify(r) === JSON.stringify(regla));
    if (!yaExiste) onChange({ ...estado, flt: [...estado.flt, regla] });
    setValNum('');
    setValCat([]);
    setValTxt('');
  };

  const esColTicker = colFltSegura.toLowerCase() === 'ticker';
  const totalReglas = estado.flt.length + estado.ord.length;
  const opcionesCols = columnas.map((c) => ({ value: c.id, label: c.etiqueta }));

  return (
    <Stack gap={6}>
      <Group gap="xs" wrap="wrap" align="center">
        <Button
          size="compact-xs"
          variant={abierto || totalReglas > 0 ? 'light' : 'default'}
          onClick={() => setAbierto((v) => !v)}
          aria-expanded={abierto}
          aria-label={`Filtros y ordenamiento (${tablaKey})`}
        >
          🎛️ Filtros y orden{totalReglas > 0 ? ` (${totalReglas})` : ''} {abierto ? '▴' : '▾'}
        </Button>

        {estado.flt.map((r, i) => (
          <Badge
            key={`f-${i}-${r.col}-${r.op}`}
            size="sm"
            color="blue"
            variant="light"
            rightSection={
              <ActionIcon
                size="xs"
                variant="transparent"
                color="blue"
                aria-label={`Quitar filtro ${i + 1}`}
                onClick={() => onChange({ ...estado, flt: estado.flt.filter((_, j) => j !== i) })}
              >
                ✕
              </ActionIcon>
            }
          >
            🔎 {formatearReglaFiltro(r, mapaEtiquetas.get(r.col) ?? r.col)}
          </Badge>
        ))}

        {estado.ord.map((r, i) => (
          <Badge
            key={`o-${r.col}`}
            size="sm"
            color="teal"
            variant="light"
            style={{ cursor: 'pointer' }}
            onClick={() =>
              onChange({
                ...estado,
                ord: estado.ord.map((x, j) => (j === i ? { ...x, asc: !x.asc } : x)),
              })
            }
            rightSection={
              <ActionIcon
                size="xs"
                variant="transparent"
                color="teal"
                aria-label={`Quitar orden ${r.col}`}
                onClick={(e) => {
                  e.stopPropagation();
                  onChange({ ...estado, ord: estado.ord.filter((_, j) => j !== i) });
                }}
              >
                ✕
              </ActionIcon>
            }
          >
            {r.asc ? '↑' : '↓'} {mapaEtiquetas.get(r.col) ?? r.col}
          </Badge>
        ))}

        {totalReglas > 0 && (
          <Button
            size="compact-xs"
            variant="subtle"
            color="gray"
            onClick={() => onChange({ ord: [], flt: [] })}
          >
            Limpiar todo
          </Button>
        )}
      </Group>

      <Collapse in={abierto}>
        {abierto ? (
          <Paper withBorder p="xs" radius="md">
            <Stack gap="xs">
              <Group gap="xs" align="flex-end" wrap="wrap">
                <Text size="xs" fw={600} w={74}>
                  Filtrar:
                </Text>
                <Select
                  size="xs"
                  w={170}
                  aria-label={`Columna de filtro (${tablaKey})`}
                  data={colsFiltro.map((c) => ({ value: c.id, label: c.etiqueta }))}
                  value={colFltSegura}
                  onChange={(v) => v && setColFlt(v)}
                  searchable
                  allowDeselect={false}
                />
                <Select
                  size="xs"
                  w={115}
                  aria-label={`Operador de filtro (${tablaKey})`}
                  data={[...opsDisponibles]}
                  value={opSegura}
                  onChange={(v) => v && setOpFlt(v)}
                  allowDeselect={false}
                />
                {tipoFlt === 'numerico' ? (
                  <NumberInput
                    size="xs"
                    w={120}
                    aria-label={`Valor numérico filtro (${tablaKey})`}
                    placeholder="Valor…"
                    value={valNum}
                    onChange={setValNum}
                  />
                ) : tipoFlt === 'categorico' && (opSegura === 'es' || opSegura === 'no es') ? (
                  <Group gap={4} wrap="nowrap">
                    <MultiSelect
                      size="xs"
                      w={210}
                      aria-label={`Valores filtro (${tablaKey})`}
                      data={Array.from(new Set([...opcionesCat, ...valCat]))}
                      value={valCat}
                      onChange={setValCat}
                      searchable
                      placeholder="Elige valores…"
                    />
                    {esColTicker && (
                      <BotonCargarCache
                        opciones={opcionesCat}
                        tickersFallback={tickersCacheFallback}
                        onCargar={setValCat}
                        ariaLabel={`Cargar tickers de caché en filtro (${tablaKey})`}
                      />
                    )}
                  </Group>
                ) : (
                  <TextInput
                    size="xs"
                    w={180}
                    aria-label={`Texto filtro (${tablaKey})`}
                    placeholder="Texto…"
                    value={valTxt}
                    onChange={(e) => setValTxt(e.currentTarget.value)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter') agregarFiltro();
                    }}
                  />
                )}
                <Button
                  size="xs"
                  variant="light"
                  onClick={agregarFiltro}
                  aria-label={`Agregar filtro (${tablaKey})`}
                >
                  ➕ Filtrar
                </Button>
              </Group>

              <Group gap="xs" align="flex-end" wrap="wrap">
                <Text size="xs" fw={600} w={74}>
                  Ordenar:
                </Text>
                <Select
                  size="xs"
                  w={170}
                  aria-label={`Columna de orden (${tablaKey})`}
                  data={opcionesCols}
                  value={colOrdSegura}
                  onChange={(v) => v && setColOrd(v)}
                  searchable
                  allowDeselect={false}
                />
                <Select
                  size="xs"
                  w={125}
                  aria-label={`Dirección de orden (${tablaKey})`}
                  data={[
                    { value: 'desc', label: '↓ Mayor a menor' },
                    { value: 'asc', label: '↑ Menor a mayor' },
                  ]}
                  value={dirOrd}
                  onChange={(v) => v && setDirOrd(v as 'desc' | 'asc')}
                  allowDeselect={false}
                />
                <Button
                  size="xs"
                  variant="light"
                  onClick={agregarOrden}
                  aria-label={`Agregar orden (${tablaKey})`}
                >
                  ➕ Ordenar
                </Button>
              </Group>
            </Stack>
          </Paper>
        ) : null}
      </Collapse>
    </Stack>
  );
}
