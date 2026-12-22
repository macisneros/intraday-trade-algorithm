import { type ReactNode, useEffect, useMemo, useState } from 'react';
import {
  Accordion,
  Alert,
  Button,
  Checkbox,
  Chip,
  Group,
  Loader,
  MultiSelect,
  NumberInput,
  Paper,
  SegmentedControl,
  Select,
  SimpleGrid,
  Stack,
  Table,
  Text,
  Title,
  Tooltip,
} from '@mantine/core';
import { analizarLaboratorioFiltros } from '../api/cliente';
import {
  type EstadisticasLaboratorio,
  type FiltrosLaboratorio,
  type LaboratorioResponse,
  type TramoLaboratorio,
} from '../api/tipos';
import { useMarcoGlobal } from '../marco/useMarcoGlobal';
import { renderAyuda } from '../radar/AyudaMarkdown';

type Fuente = 'combinado' | 'historial' | 'velas';

const ORDEN_FACTORES = ['regimen', 'vwap', 'hora', 'rvol', 'spy'] as const;

const TRAMOS_POR_FACTOR: Record<string, string[]> = {
  regimen: ['tendencia_favor', 'tendencia_contra', 'transicion', 'lateral'],
  vwap: ['a_favor', 'neutral', 'en_contra'],
  hora: ['apertura', 'media', 'cierre', 'fuera'],
  rvol: ['bajo', 'normal', 'alto'],
  spy: ['a_favor', 'neutral', 'en_contra'],
};

const FILTROS_VACIOS: FiltrosLaboratorio = {
  direccion: 'AMBAS',
  conf_min: 0,
  prob_min: 0,
  activos: [],
  tramos: { regimen: [], vwap: [], hora: [], rvol: [], spy: [] },
};

const AYUDA = {
  metrica: 'Qué se mide en esta fila. Cada señal **gana el objetivo (+kR)** o **pierde 1R** (lo que toque primero).',
  todas: 'Resultado de **tomar todas las señales** de la muestra, sin filtros.',
  filtradas: 'Resultado de **tomar solo las señales que cumplen los filtros** elegidos arriba.',
  diferencia: '**Con filtros − Todas.** Verde = los filtros mejoran ese dato; rojo = lo empeoran.',
  tramo: 'Valor del factor para cada señal (relativo a su dirección: «a favor» significa a favor de la operación).',
  incluir: 'Marca o desmarca para **incluir o excluir** ese tramo en los filtros. Si no marcas ninguno, se toman todos.',
  n: 'Número de señales de ese tramo que cumplen **los demás filtros** (este factor no se filtra aquí, para ver qué aporta cada tramo).',
  pct: '% de esas señales que **alcanzaron el objetivo** antes que el stop.',
  exp: '**Expectativa:** R ganados de media por operación en ese tramo. Positiva = gana dinero a la larga.',
  total: 'Suma de R de todas las señales del tramo (+objetivo por cada acierto, −1 por cada fallo).',
};

const METRICAS: { clave: keyof EstadisticasLaboratorio | 'acierto'; nombre: string; ayuda: string; mejorSiMayor: boolean }[] = [
  { clave: 'n', nombre: 'Operaciones', ayuda: 'Cuántas señales habrías tomado.', mejorSiMayor: true },
  {
    clave: 'acierto',
    nombre: '% de acierto',
    ayuda: '% de señales que llegaron al objetivo antes que al stop. Entre paréntesis, el **rango probable (IC 95%)**: con pocas operaciones es muy ancho.',
    mejorSiMayor: true,
  },
  {
    clave: 'exp_r',
    nombre: 'Expectativa por operación',
    ayuda: '**Lo más importante:** R ganados de media en cada operación (% acierto × objetivo − % fallo × 1R). Positiva = la estrategia gana a la larga.',
    mejorSiMayor: true,
  },
  { clave: 'total_r', nombre: 'Total ganado', ayuda: 'Suma de R de todas las operaciones de la muestra.', mejorSiMayor: true },
  {
    clave: 'peor_racha',
    nombre: 'Peor racha de pérdidas',
    ayuda: 'Máximo de **pérdidas seguidas** (en orden cronológico). Te dice cuánta paciencia necesitas.',
    mejorSiMayor: false,
  },
  {
    clave: 'max_caida_r',
    nombre: 'Máxima caída',
    ayuda: 'Mayor bajada desde un máximo de ganancias acumuladas hasta el mínimo siguiente, en R.',
    mejorSiMayor: false,
  },
  {
    clave: 'factor_beneficio',
    nombre: 'Factor de beneficio',
    ayuda: 'R ganados ÷ R perdidos. **Más de 1** = gana más de lo que pierde; 1.5 o más es sólido.',
    mejorSiMayor: true,
  },
];

function fmtR(v: number | null | undefined, dec = 2): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return '—';
  return `${v >= 0 ? '+' : ''}${v.toFixed(dec)} R`;
}

function colorSigno(v: number | null | undefined): string | undefined {
  if (v === null || v === undefined || !Number.isFinite(v) || Math.abs(v) < 1e-9) return undefined;
  return v > 0 ? 'teal' : 'red';
}

function valorMetrica(est: EstadisticasLaboratorio, clave: (typeof METRICAS)[number]['clave']): number | null {
  if (clave === 'acierto') return est.pct_acierto;
  const v = est[clave];
  return typeof v === 'number' ? v : null;
}

function textoMetrica(est: EstadisticasLaboratorio, clave: (typeof METRICAS)[number]['clave']): string {
  if (est.n === 0 && clave !== 'n') return '—';
  switch (clave) {
    case 'n':
      return String(est.n);
    case 'acierto':
      return est.pct_acierto === null
        ? '—'
        : `${est.pct_acierto.toFixed(1)}% (${(est.ic_inf ?? 0).toFixed(0)}–${(est.ic_sup ?? 0).toFixed(0)}%)`;
    case 'exp_r':
      return fmtR(est.exp_r);
    case 'total_r':
      return fmtR(est.total_r, 1);
    case 'peor_racha':
      return `${est.peor_racha} seguidas`;
    case 'max_caida_r':
      return `${est.max_caida_r.toFixed(1)} R`;
    case 'factor_beneficio':
      return est.factor_beneficio === null ? 'sin pérdidas' : est.factor_beneficio.toFixed(2);
    default:
      return '—';
  }
}

function ThAyuda({ ayuda, children }: { ayuda: string; children: ReactNode }) {
  return (
    <Table.Th>
      <Tooltip label={renderAyuda(ayuda)} multiline w={320} withArrow openDelay={250}>
        <Text span inherit style={{ cursor: 'help', borderBottom: '1px dotted currentColor' }}>
          {children}
        </Text>
      </Tooltip>
    </Table.Th>
  );
}

function TablaDesglose({
  filas,
  incluidoManual,
  onCambiar,
}: {
  filas: TramoLaboratorio[];
  incluidoManual: (tramo: string) => boolean;
  onCambiar: (tramo: string) => void;
}) {
  if (!filas.length) {
    return (
      <Text size="xs" c="dimmed">
        Sin señales con los demás filtros.
      </Text>
    );
  }
  return (
    <Table withTableBorder withColumnBorders striped fz="xs">
      <Table.Thead>
        <Table.Tr>
          <ThAyuda ayuda={AYUDA.incluir}>Incluir</ThAyuda>
          <ThAyuda ayuda={AYUDA.tramo}>Tramo</ThAyuda>
          <ThAyuda ayuda={AYUDA.n}>N</ThAyuda>
          <ThAyuda ayuda={AYUDA.pct}>% acierto</ThAyuda>
          <ThAyuda ayuda={AYUDA.exp}>Expectativa</ThAyuda>
          <ThAyuda ayuda={AYUDA.total}>Total</ThAyuda>
        </Table.Tr>
      </Table.Thead>
      <Table.Tbody>
        {filas.map((f) => (
          <Table.Tr key={f.tramo} style={{ opacity: f.incluido ? 1 : 0.5 }}>
            <Table.Td>
              {f.tramo === 'sin_dato' ? (
                <Text size="xs" c="dimmed">
                  —
                </Text>
              ) : (
                <Checkbox
                  size="xs"
                  checked={incluidoManual(f.tramo)}
                  onChange={() => onCambiar(f.tramo)}
                  aria-label={`Incluir ${f.nombre}`}
                />
              )}
            </Table.Td>
            <Table.Td>{f.nombre}</Table.Td>
            <Table.Td>{f.n}</Table.Td>
            <Table.Td>{f.pct_acierto === null ? '—' : `${f.pct_acierto.toFixed(1)}%`}</Table.Td>
            <Table.Td>
              <Text size="xs" fw={700} c={colorSigno(f.exp_r)}>
                {fmtR(f.exp_r)}
              </Text>
            </Table.Td>
            <Table.Td>{fmtR(f.total_r, 1)}</Table.Td>
          </Table.Tr>
        ))}
      </Table.Tbody>
    </Table>
  );
}

/** 🧪 Laboratorio de filtros: compara tomar todas las señales con tomar solo las que cumplen unos filtros. */
export function LaboratorioFiltros({ version = 0 }: { version?: number }) {
  const { marco } = useMarcoGlobal();
  const [fuente, setFuente] = useState<Fuente>('combinado');
  const [objetivoR, setObjetivoR] = useState<number | undefined>(undefined);
  const [filtros, setFiltros] = useState<FiltrosLaboratorio>(FILTROS_VACIOS);
  const [datos, setDatos] = useState<LaboratorioResponse | null>(null);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const ctrl = new AbortController();
    // Pequeña espera para no recalcular con cada pulsación al escribir un número.
    const id = window.setTimeout(() => {
      setCargando(true);
      analizarLaboratorioFiltros({ marco, fuente, objetivo_r: objetivoR, filtros }, ctrl.signal)
        .then((r) => {
          setDatos(r);
          setError(null);
        })
        .catch((e: unknown) => {
          if ((e as Error).name !== 'AbortError') {
            setError(e instanceof Error ? e.message : 'No se pudo analizar.');
          }
        })
        .finally(() => {
          if (!ctrl.signal.aborted) setCargando(false);
        });
    }, 350);
    return () => {
      window.clearTimeout(id);
      ctrl.abort();
    };
  }, [marco, fuente, objetivoR, filtros, version]);

  const opcionesActivos = useMemo(
    () => (datos?.activos ?? []).map((a) => ({ value: a.ticker, label: `${a.ticker} (${a.n})` })),
    [datos?.activos],
  );

  const cambiarTramo = (factor: string, tramo: string) => {
    setFiltros((prev) => {
      const todos = TRAMOS_POR_FACTOR[factor] ?? [];
      const actuales = prev.tramos[factor] ?? [];
      // Lista vacía = todos incluidos: al quitar uno, quedan marcados explícitamente los demás.
      const base = actuales.length ? actuales : todos;
      let nuevos = base.includes(tramo) ? base.filter((t) => t !== tramo) : [...base, tramo];
      if (nuevos.length === todos.length) nuevos = [];
      return { ...prev, tramos: { ...prev.tramos, [factor]: nuevos } };
    });
  };

  const incluidoManual = (factor: string) => (tramo: string) => {
    const actuales = filtros.tramos[factor] ?? [];
    return !actuales.length || actuales.includes(tramo);
  };

  const hayFiltros =
    filtros.direccion !== 'AMBAS' ||
    filtros.conf_min > 0 ||
    filtros.prob_min > 0 ||
    filtros.activos.length > 0 ||
    Object.values(filtros.tramos).some((t) => t.length > 0);

  const difExp =
    datos && datos.filtradas.n > 0 && datos.todas.exp_r !== null && datos.filtradas.exp_r !== null
      ? datos.filtradas.exp_r - datos.todas.exp_r
      : null;
  const colorConclusion = !datos?.hay_filtros || difExp === null ? 'gray' : difExp > 0.02 ? 'teal' : difExp < -0.02 ? 'red' : 'gray';

  return (
    <Paper withBorder p="md" radius="md">
      <Stack gap="sm">
        <Group justify="space-between" align="flex-start">
          <div>
            <Title order={4}>🧪 Laboratorio de filtros</Title>
            <Text size="xs" c="dimmed">
              ¿Qué habría pasado si solo hubieras tomado las señales que cumplen estos filtros? Cada señal gana el
              objetivo ({datos?.etiqueta_r ?? '+1R'}) o pierde 1R, lo que toque primero. Solo calcula: no cambia tus
              ajustes.
            </Text>
          </div>
          {cargando ? <Loader size="sm" /> : null}
        </Group>

        <SimpleGrid cols={{ base: 1, sm: 2, md: 4 }} spacing="sm">
          <Select
            label="Muestra"
            size="xs"
            value={fuente}
            onChange={(v) => setFuente((v as Fuente) || 'combinado')}
            allowDeselect={false}
            data={[
              { value: 'combinado', label: 'Historial + velas descargadas' },
              { value: 'historial', label: 'Solo señales grabadas' },
              { value: 'velas', label: 'Solo velas descargadas' },
            ]}
          />
          <NumberInput
            label="Objetivo (+R)"
            size="xs"
            min={0.5}
            max={10}
            step={0.5}
            decimalScale={2}
            placeholder={datos ? `${datos.objetivo_r} (configurado)` : 'configurado'}
            value={objetivoR ?? ''}
            onChange={(v) => setObjetivoR(typeof v === 'number' && v >= 0.5 ? v : undefined)}
          />
          <NumberInput
            label="Confluencia mínima (|valor|)"
            size="xs"
            min={0}
            max={10}
            step={0.5}
            decimalScale={1}
            value={filtros.conf_min || ''}
            placeholder="sin mínimo"
            onChange={(v) => setFiltros((p) => ({ ...p, conf_min: typeof v === 'number' ? v : 0 }))}
          />
          <NumberInput
            label="Prob. Éxito mínima (%)"
            size="xs"
            min={0}
            max={99}
            step={5}
            value={filtros.prob_min || ''}
            placeholder="sin mínimo"
            onChange={(v) => setFiltros((p) => ({ ...p, prob_min: typeof v === 'number' ? v : 0 }))}
          />
        </SimpleGrid>

        <Group gap="sm" align="flex-end" wrap="wrap">
          <Stack gap={2}>
            <Text size="xs" fw={500}>
              Dirección
            </Text>
            <SegmentedControl
              size="xs"
              value={filtros.direccion}
              onChange={(v) => setFiltros((p) => ({ ...p, direccion: v as FiltrosLaboratorio['direccion'] }))}
              data={[
                { value: 'AMBAS', label: 'Ambas' },
                { value: 'COMPRA', label: 'Compras' },
                { value: 'VENTA', label: 'Ventas' },
              ]}
            />
          </Stack>
          <MultiSelect
            label="Activos (vacío = todos)"
            size="xs"
            data={opcionesActivos}
            value={filtros.activos}
            onChange={(v) => setFiltros((p) => ({ ...p, activos: v }))}
            searchable
            clearable
            style={{ minWidth: 240, flex: 1 }}
          />
          <Button size="xs" variant="default" disabled={!hayFiltros} onClick={() => setFiltros(FILTROS_VACIOS)}>
            🧹 Quitar filtros
          </Button>
        </Group>

        <Stack gap={6}>
          {ORDEN_FACTORES.map((factor) => (
            <Group key={factor} gap="xs" wrap="wrap">
              <Text size="xs" fw={600} w={190}>
                {datos?.nombres_factor?.[factor] ?? factor}
              </Text>
              <Chip.Group
                multiple
                value={filtros.tramos[factor] ?? []}
                onChange={(v) =>
                  setFiltros((p) => ({
                    ...p,
                    tramos: { ...p.tramos, [factor]: v.length === (TRAMOS_POR_FACTOR[factor] ?? []).length ? [] : v },
                  }))
                }
              >
                <Group gap={4}>
                  {(TRAMOS_POR_FACTOR[factor] ?? []).map((t) => (
                    <Chip key={t} value={t} size="xs" variant="light">
                      {datos?.nombres_tramo?.[factor]?.[t] ?? t}
                    </Chip>
                  ))}
                </Group>
              </Chip.Group>
            </Group>
          ))}
          <Text size="xs" c="dimmed">
            Sin marcar ningún tramo de un factor = se toman todos.
          </Text>
        </Stack>

        {error ? (
          <Alert color="red" variant="light">
            {error}
          </Alert>
        ) : null}

        {datos ? (
          <>
            <Alert color={colorConclusion} variant="light" p="xs">
              <Text size="sm">{datos.conclusion}</Text>
            </Alert>
            <Table withTableBorder withColumnBorders fz="sm" aria-label="Comparación del laboratorio de filtros">
              <Table.Thead>
                <Table.Tr>
                  <ThAyuda ayuda={AYUDA.metrica}>Dato</ThAyuda>
                  <ThAyuda ayuda={AYUDA.todas}>Todas las señales</ThAyuda>
                  <ThAyuda ayuda={AYUDA.filtradas}>Con filtros</ThAyuda>
                  <ThAyuda ayuda={AYUDA.diferencia}>Diferencia</ThAyuda>
                </Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                {METRICAS.map((m) => {
                  const a = valorMetrica(datos.todas, m.clave);
                  const b = valorMetrica(datos.filtradas, m.clave);
                  const dif = a !== null && b !== null && datos.filtradas.n > 0 ? b - a : null;
                  const mejora = dif === null || Math.abs(dif) < 1e-9 ? null : (dif > 0) === m.mejorSiMayor;
                  const textoDif =
                    dif === null
                      ? '—'
                      : m.clave === 'exp_r'
                        ? fmtR(dif)
                        : m.clave === 'total_r' || m.clave === 'max_caida_r'
                          ? fmtR(dif, 1)
                          : m.clave === 'acierto'
                            ? `${dif >= 0 ? '+' : ''}${dif.toFixed(1)} pts`
                            : `${dif >= 0 ? '+' : ''}${Number.isInteger(dif) ? dif : dif.toFixed(2)}`;
                  return (
                    <Table.Tr key={m.clave}>
                      <Table.Td>
                        <Tooltip label={renderAyuda(m.ayuda)} multiline w={300} withArrow openDelay={250}>
                          <Text size="sm" span style={{ cursor: 'help' }} fw={m.clave === 'exp_r' ? 700 : 400}>
                            {m.nombre}
                          </Text>
                        </Tooltip>
                      </Table.Td>
                      <Table.Td>{textoMetrica(datos.todas, m.clave)}</Table.Td>
                      <Table.Td fw={700}>{textoMetrica(datos.filtradas, m.clave)}</Table.Td>
                      <Table.Td>
                        <Text size="sm" c={m.clave === 'n' || mejora === null ? undefined : mejora ? 'teal' : 'red'}>
                          {textoDif}
                        </Text>
                      </Table.Td>
                    </Table.Tr>
                  );
                })}
              </Table.Tbody>
            </Table>
            <Text size="xs" c="dimmed">
              Muestra del marco {datos.marco}: {datos.n_historial} señal(es) grabada(s)
              {datos.fuente !== 'historial' ? ` + ${datos.n_velas} simulada(s) sobre las velas descargadas` : ''} ·
              objetivo {datos.etiqueta_r} con stop {datos.metodo_sl_corto} · para no perder hace falta acertar más del{' '}
              {datos.equilibrio_pct}% · la Prob. Éxito se estima con la curva de esta misma muestra.
              {datos.fuente !== 'historial' && !datos.velas_disponibles
                ? ' Aún no hay velas publicadas por el motor: solo se usa el historial.'
                : ''}
            </Text>

            <Accordion variant="contained">
              <Accordion.Item value="desglose">
                <Accordion.Control>📊 Qué aporta cada factor (desglose por tramo)</Accordion.Control>
                <Accordion.Panel>
                  <Stack gap="md">
                    <Text size="xs" c="dimmed">
                      Cada tabla aplica todos tus filtros menos el de ese factor, para ver qué tramos suman y cuáles
                      restan. Marca o desmarca «Incluir» para probarlo al momento.
                    </Text>
                    {ORDEN_FACTORES.map((factor) => (
                      <Stack key={factor} gap={4}>
                        <Text size="sm" fw={600}>
                          {datos.nombres_factor?.[factor] ?? factor}
                        </Text>
                        <TablaDesglose
                          filas={datos.desglose?.[factor] ?? []}
                          incluidoManual={incluidoManual(factor)}
                          onCambiar={(t) => cambiarTramo(factor, t)}
                        />
                      </Stack>
                    ))}
                  </Stack>
                </Accordion.Panel>
              </Accordion.Item>
            </Accordion>
          </>
        ) : null}
      </Stack>
    </Paper>
  );
}
