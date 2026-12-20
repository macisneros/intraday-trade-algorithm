import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Alert,
  Button,
  Checkbox,
  Divider,
  Group,
  Loader,
  MultiSelect,
  Pagination,
  Paper,
  Select,
  SimpleGrid,
  Stack,
  Table,
  Text,
  TextInput,
  Title,
  Tooltip,
  UnstyledButton,
} from '@mantine/core';
import { consultaDiario, obtenerVistaPosiciones } from '../api/cliente';
import type { FilaPos, FiltrosDiario, MetricaPos, VistaPosiciones } from '../api/tipos';
import { useEventosWs } from '../api/useEventosWs';
import { renderAyuda } from '../radar/AyudaMarkdown';
import {
  AYUDAS_ABIERTAS,
  AYUDAS_CERRADAS,
  FILTROS_DIARIO_DEFECTO,
  PERIODOS_DIARIO,
  TIPOS_DIARIO,
  cssAObjeto,
  ordenarPor,
  sinEscapes,
} from './formato';

const CLAVE_PREFS = 'warren.posiciones';
const REFRESCO_MS = 60_000;
const COLOR_ALERTA = { error: 'red', success: 'teal', warning: 'orange' } as const;

function filtrosIniciales(): FiltrosDiario {
  try {
    const p = JSON.parse(window.localStorage.getItem(CLAVE_PREFS) ?? '{}') as Partial<FiltrosDiario>;
    return {
      ...FILTROS_DIARIO_DEFECTO,
      ...p,
      periodo: PERIODOS_DIARIO.includes(String(p.periodo)) ? String(p.periodo) : FILTROS_DIARIO_DEFECTO.periodo,
      tipo: TIPOS_DIARIO.includes(String(p.tipo)) ? String(p.tipo) : 'Todas',
      tickers: Array.isArray(p.tickers) ? p.tickers.map(String) : [],
      motivos: Array.isArray(p.motivos) ? p.motivos.map(String) : [],
    };
  } catch {
    return FILTROS_DIARIO_DEFECTO;
  }
}

function Metrica({ m }: { m: MetricaPos }) {
  return (
    <Paper withBorder p="xs" radius="md">
      <Text size="xs" c="dimmed">
        {m.titulo}
      </Text>
      <Text fw={700} size="xl">
        {m.valor}
      </Text>
      {m.delta ? (
        <Text size="xs" c={m.delta_mala ? 'red' : 'dimmed'}>
          {m.delta}
        </Text>
      ) : null}
    </Paper>
  );
}

/** Tabla con celdas ya formateadas por la API y sus colores; se ordena con clic en la cabecera. */
function TablaPos({
  filas,
  ayudas = {},
  etiqueta,
  ordenable = true,
}: {
  filas: { fila: Record<string, unknown>; estilos: Record<string, string>; id?: string }[];
  ayudas?: Record<string, string>;
  etiqueta: string;
  ordenable?: boolean;
}) {
  const [orden, setOrden] = useState<{ col: string | null; dir: 'asc' | 'desc' }>({ col: null, dir: 'desc' });
  const columnas = filas.length ? Object.keys(filas[0].fila) : [];
  const vista = useMemo(() => ordenarPor(filas, orden.col, orden.dir), [filas, orden]);
  return (
    <Table.ScrollContainer minWidth={900} type="native">
      <Table striped highlightOnHover withTableBorder withColumnBorders fz="xs" className="tabla-radar" aria-label={etiqueta}>
        <Table.Thead>
          <Table.Tr>
            {columnas.map((c) => {
              const titulo = ordenable ? (
                <UnstyledButton
                  className="th-orden"
                  onClick={() =>
                    setOrden((o) => (o.col !== c ? { col: c, dir: 'desc' } : o.dir === 'desc' ? { col: c, dir: 'asc' } : { col: null, dir: 'desc' }))
                  }
                >
                  {c}
                  {orden.col === c ? (orden.dir === 'desc' ? ' ↓' : ' ↑') : ''}
                </UnstyledButton>
              ) : (
                <span>{c}</span>
              );
              return (
                <Table.Th key={c}>
                  {ayudas[c] ? (
                    <Tooltip label={renderAyuda(ayudas[c])} multiline w={320} withArrow openDelay={250}>
                      {titulo}
                    </Tooltip>
                  ) : (
                    titulo
                  )}
                </Table.Th>
              );
            })}
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {vista.map((f, i) => (
            <Table.Tr key={f.id ?? i}>
              {columnas.map((c) => (
                <Table.Td key={c} style={cssAObjeto(f.estilos[c])}>
                  {String(f.fila[c] ?? '')}
                </Table.Td>
              ))}
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
    </Table.ScrollContainer>
  );
}

/** Curva de ganancia neta acumulada (verde si termina en positivo, roja si no), como la de Streamlit. */
function CurvaGanancia({ puntos }: { puntos: VistaPosiciones['diario']['curva'] }) {
  if (puntos.length < 2) return null;
  const W = 900;
  const H = 220;
  const pad = { l: 64, r: 12, t: 12, b: 28 };
  const ys = puntos.map((p) => p.acumulado);
  const yMin = Math.min(0, ...ys);
  const yMax = Math.max(0, ...ys);
  const rango = yMax - yMin || 1;
  const x = (i: number) => pad.l + (i * (W - pad.l - pad.r)) / (puntos.length - 1);
  const y = (v: number) => pad.t + ((yMax - v) * (H - pad.t - pad.b)) / rango;
  const positivo = ys[ys.length - 1] >= 0;
  const color = positivo ? '#00c853' : '#ff1744';
  const linea = puntos.map((p, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(p.acumulado).toFixed(1)}`).join(' ');
  const area = `${linea} L${x(puntos.length - 1).toFixed(1)},${y(0).toFixed(1)} L${x(0).toFixed(1)},${y(0).toFixed(1)} Z`;
  const fmt = (v: number) => `${v < 0 ? '-' : ''}$${Math.abs(v).toLocaleString('en-US', { maximumFractionDigits: 0 })}`;
  return (
    <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label="Ganancia neta acumulada">
      <line x1={pad.l} x2={W - pad.r} y1={y(0)} y2={y(0)} stroke="rgba(160,170,185,0.5)" strokeDasharray="3 4" />
      <text x={pad.l - 6} y={y(yMax) + 4} textAnchor="end" fontSize="11" fill="#9aa0a6">
        {fmt(yMax)}
      </text>
      <text x={pad.l - 6} y={y(yMin) + 4} textAnchor="end" fontSize="11" fill="#9aa0a6">
        {fmt(yMin)}
      </text>
      <path d={area} fill={positivo ? 'rgba(0,200,83,0.14)' : 'rgba(255,23,68,0.14)'} />
      <path d={linea} fill="none" stroke={color} strokeWidth={2.4} />
      {puntos.map((p, i) => (
        <circle key={i} cx={x(i)} cy={y(p.acumulado)} r={3.5} fill={color}>
          <title>{`${p.detalle}\nAcumulado: ${p.acumulado >= 0 ? '+' : '-'}$${Math.abs(p.acumulado).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`}</title>
        </circle>
      ))}
      {puntos.length <= 12
        ? puntos.map((p, i) => (
            <text key={i} x={x(i)} y={H - 8} textAnchor={i === 0 ? 'start' : i === puntos.length - 1 ? 'end' : 'middle'} fontSize="10" fill="#9aa0a6">
              {p.etiqueta}
            </text>
          ))
        : null}
    </svg>
  );
}

export function PosicionesDiario({ versionAjustes = 0 }: { versionAjustes?: number }) {
  const [filtros, setFiltros] = useState<FiltrosDiario>(filtrosIniciales);
  const [datos, setDatos] = useState<VistaPosiciones | null>(null);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [pagCerr, setPagCerr] = useState(1);
  const [tamCerr, setTamCerr] = useState('10');
  const abortRef = useRef<AbortController | null>(null);

  const cambiar = (parcial: Partial<FiltrosDiario>) => {
    setPagCerr(1);
    setFiltros((prev) => {
      const nuevo = { ...prev, ...parcial };
      try {
        window.localStorage.setItem(CLAVE_PREFS, JSON.stringify(nuevo));
      } catch {
        // Ignorado.
      }
      return nuevo;
    });
  };

  const cargar = useCallback(
    async (silencioso = false) => {
      abortRef.current?.abort();
      const ctrl = new AbortController();
      abortRef.current = ctrl;
      if (!silencioso) setCargando(true);
      try {
        const r = await obtenerVistaPosiciones(filtros, ctrl.signal);
        if (!ctrl.signal.aborted) {
          setDatos(r);
          setError(null);
        }
      } catch (e) {
        if ((e as Error).name !== 'AbortError') setError(e instanceof Error ? e.message : 'No se pudo cargar.');
      } finally {
        if (!ctrl.signal.aborted) setCargando(false);
      }
    },
    [filtros],
  );

  useEffect(() => {
    void cargar();
    const id = window.setInterval(() => void cargar(true), REFRESCO_MS);
    return () => {
      window.clearInterval(id);
      abortRef.current?.abort();
    };
  }, [cargar]);
  useEventosWs({ onCuadroActualizado: () => void cargar(true) });
  useEffect(() => {
    if (!versionAjustes) return;
    void cargar(true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [versionAjustes]);

  const d = datos?.diario;
  const porPag = Number(tamCerr);
  const totalPag = d ? Math.max(1, Math.ceil(d.filas.length / porPag)) : 1;
  const pagSegura = Math.min(pagCerr, totalPag);
  const filasPag: FilaPos[] = d ? d.filas.slice((pagSegura - 1) * porPag, pagSegura * porPag) : [];
  const opcionesTickers = useMemo(() => [...new Set([...(d?.opciones_tickers ?? []), ...filtros.tickers])].sort(), [d, filtros.tickers]);

  return (
    <Stack gap="sm">
      <Group justify="space-between" align="center">
        <Title order={4}>💼 Posiciones Activas y Diario de Operaciones</Title>
        {cargando ? <Loader size="xs" /> : null}
      </Group>
      <Alert color="gray" variant="light">
        Aquí ves tus posiciones y tu diario. Por ahora, <b>registrar, cerrar, editar SL/TP o condiciones, el cierre masivo (Flat EOD) y borrar</b> se
        siguen haciendo en Streamlit. Lo que cambies allí aparece aquí en el siguiente refresco.
      </Alert>
      {error ? (
        <Alert color="red" variant="light" title="No se pudo cargar">
          {error}
        </Alert>
      ) : null}

      {datos ? (
        <>
          {datos.titulo_alertas ? (
            <Stack gap={6}>
              <Title order={5}>{datos.titulo_alertas}</Title>
              {datos.alertas.map((a) => (
                <Alert key={a.id} color={COLOR_ALERTA[a.nivel]} variant="light">
                  {renderAyuda(sinEscapes(a.texto))}
                </Alert>
              ))}
            </Stack>
          ) : null}

          <SimpleGrid cols={{ base: 2, md: 4 }}>
            {datos.kpis.map((m) => (
              <Metrica key={m.titulo} m={m} />
            ))}
          </SimpleGrid>

          <Title order={5}>📌 Posiciones Abiertas</Title>
          {datos.abiertas.length ? (
            <TablaPos filas={datos.abiertas} ayudas={AYUDAS_ABIERTAS} etiqueta="Posiciones abiertas" />
          ) : (
            <Alert variant="light">
              No tienes posiciones abiertas en este momento. Puedes registrar una desde una señal del radar o de forma manual (en Streamlit por ahora).
            </Alert>
          )}
          {datos.aviso_eod ? (
            <Alert color="orange" variant="light">
              {renderAyuda(datos.aviso_eod)}
            </Alert>
          ) : null}

          <Divider my="xs" />
          <Title order={5}>📒 Diario de Operaciones Cerradas y Ganancia Neta</Title>
          {d && d.total === 0 ? (
            <Text size="sm" c="dimmed">
              Aún no tienes operaciones cerradas. Cuando cierres posiciones abiertas, aquí se calcularán tu Ganancia Neta (ganancias menos pérdidas), Win
              Rate, R neto, Profit Factor y rendimiento por Setup.
            </Text>
          ) : d ? (
            <>
              <Group align="flex-end" gap="sm" wrap="wrap">
                <Select
                  label="Periodo a analizar (fecha cierre NY):"
                  data={PERIODOS_DIARIO}
                  value={filtros.periodo}
                  onChange={(v) => v && cambiar({ periodo: v })}
                  allowDeselect={false}
                  w={260}
                />
                {filtros.periodo === 'Rango personalizado' ? (
                  <>
                    <TextInput type="date" label="Desde (NY)" value={filtros.desde || d.fecha_min} max={d.fecha_max} onChange={(e) => cambiar({ desde: e.currentTarget.value })} />
                    <TextInput type="date" label="Hasta (NY)" value={filtros.hasta || d.fecha_max} onChange={(e) => cambiar({ hasta: e.currentTarget.value })} />
                  </>
                ) : null}
                <Select
                  label="Tipo de operación:"
                  data={TIPOS_DIARIO}
                  value={filtros.tipo}
                  onChange={(v) => v && cambiar({ tipo: v })}
                  allowDeselect={false}
                  w={170}
                />
              </Group>
              <Group align="flex-end" gap="sm" wrap="wrap">
                <Checkbox
                  label="⭐ Filtrar por Favoritos"
                  checked={filtros.usarFavoritos}
                  onChange={(e) => cambiar({ usarFavoritos: e.currentTarget.checked })}
                  mb={8}
                />
                {filtros.usarFavoritos ? (
                  <MultiSelect label="Favoritos cargados:" data={d.favoritos} value={d.favoritos} disabled placeholder="Sin favoritos cargados..." w={300} />
                ) : (
                  <MultiSelect
                    label="Filtrar por Ticker (vacío = todos):"
                    data={opcionesTickers}
                    value={filtros.tickers}
                    onChange={(v) => cambiar({ tickers: v })}
                    searchable
                    clearable
                    w={300}
                  />
                )}
                <MultiSelect
                  label="Filtrar por Motivo de cierre (vacío = todos):"
                  data={d.opciones_motivos}
                  value={filtros.motivos}
                  onChange={(v) => cambiar({ motivos: v })}
                  clearable
                  w={300}
                />
              </Group>
              {d.rango_invertido ? (
                <Alert color="yellow" variant="light">
                  ⚠️ La fecha <b>Desde</b> es posterior a <b>Hasta</b>; se invirtió el rango automáticamente.
                </Alert>
              ) : null}
              <Text size="xs" c="dimmed">
                📅 Periodo: <b>{d.rango_txt}</b> ({d.n_filtradas} de {d.total} operaciones) · Ganancia Neta = <b>{d.ganancia_bruta}</b> − <b>{d.perdida_bruta}</b> ={' '}
                <b>{d.ganancia_neta}</b>
              </Text>
              {!d.n_filtradas ? (
                <Alert variant="light">
                  No hay operaciones cerradas que coincidan con el filtro (<b>{d.rango_txt}</b>). Ajusta fechas, ticker o motivo.
                </Alert>
              ) : (
                <>
                  <SimpleGrid cols={{ base: 2, md: 3 }}>
                    {d.metricas.map((m) => (
                      <Metrica key={m.titulo} m={m} />
                    ))}
                  </SimpleGrid>
                  <CurvaGanancia puntos={d.curva} />
                  <TablaPos filas={filasPag} ayudas={AYUDAS_CERRADAS} etiqueta="Operaciones cerradas" />
                  <Group justify="space-between">
                    <Button size="xs" variant="light" component="a" href={`/api/posiciones/diario.csv?${consultaDiario(filtros)}`} download="diario_posiciones_cerradas.csv">
                      ⬇️ Exportar diario CSV
                    </Button>
                    <Group gap="xs">
                      <Text size="xs" c="dimmed">
                        {d.filas.length} operaciones
                      </Text>
                      {totalPag > 1 ? <Pagination size="sm" total={totalPag} value={pagSegura} onChange={setPagCerr} /> : null}
                      <Select
                        size="xs"
                        w={80}
                        data={['5', '10']}
                        value={tamCerr}
                        onChange={(v) => {
                          setTamCerr(v ?? '10');
                          setPagCerr(1);
                        }}
                        aria-label="Operaciones por página"
                        allowDeselect={false}
                      />
                    </Group>
                  </Group>
                  {d.setups.length ? (
                    <>
                      <Text fw={700} size="sm">
                        Resumen por Setup
                      </Text>
                      <TablaPos filas={d.setups} etiqueta="Resumen por Setup del diario" ordenable={false} />
                    </>
                  ) : null}
                </>
              )}
            </>
          ) : null}
        </>
      ) : null}
    </Stack>
  );
}
