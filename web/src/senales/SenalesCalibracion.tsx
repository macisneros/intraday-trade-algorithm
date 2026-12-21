import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Accordion,
  Alert,
  Button,
  Checkbox,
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
import {
  cambiarSenal,
  descargarCsvSenales,
  eliminarSenalesApi,
  obtenerDetalleSenal,
  obtenerSenales,
  vaciarSenalesApi,
} from '../api/cliente';
import { MARCOS_TEMPORALES, type DetalleSenal, type FilaRadar, type SenalHistorial, type SenalesResponse } from '../api/tipos';
import { useEventosWs } from '../api/useEventosWs';
import { BarraGuardarCache } from '../cache/TickerCache';
import { renderAyuda } from '../radar/AyudaMarkdown';
import { estiloVeredicto, ordenarFilas, type DireccionOrden } from '../radar/formato';
import { MenuTabla } from '../tablas/MenuTabla';
import { aplicarFiltrosYOrden } from '../tablas/motorFiltros';
import { useEstadoMenuTabla } from '../tablas/useEstadoMenuTabla';
import { PanelCalibracion } from './PanelCalibracion';
import {
  AYUDA_NOTA,
  AYUDA_OPERADA,
  AYUDAS_RESUMEN,
  COLUMNAS_SENALES,
  FILTROS_VACIOS,
  estiloEstado,
  filtrarSenales,
  kpisSenales,
  resumenPorSetup,
  type FiltrosSenales,
  type FilaResumenSetup,
} from './formato';

const REFRESCO_MS = 60_000;
const TAMANOS = ['10', '25', '50', '100'];
const CLAVE_TAM_SENALES = 'warren.pag.hist_senales';

function leerTamanoSenales(): string {
  try {
    const v = window.localStorage.getItem(CLAVE_TAM_SENALES);
    if (v && TAMANOS.includes(v)) return v;
  } catch {
    // Ignorado.
  }
  return '25';
}

function Kpi({ titulo, valor }: { titulo: string; valor: string }) {
  return (
    <Paper withBorder p="xs" radius="md">
      <Text size="xs" c="dimmed">
        {titulo}
      </Text>
      <Text fw={700} size="xl">
        {valor}
      </Text>
    </Paper>
  );
}

/** Nota editable: se guarda al salir del campo o con Enter (como «se guarda al instante» en Streamlit). */
function CeldaNota({ senal, onGuardar }: { senal: SenalHistorial; onGuardar: (nota: string) => Promise<void> }) {
  const [valor, setValor] = useState(senal.nota ?? '');
  const [guardando, setGuardando] = useState(false);
  useEffect(() => setValor(senal.nota ?? ''), [senal.nota]);
  const guardar = async () => {
    if (valor === (senal.nota ?? '')) return;
    setGuardando(true);
    try {
      await onGuardar(valor);
    } finally {
      setGuardando(false);
    }
  };
  return (
    <TextInput
      size="xs"
      variant="unstyled"
      value={valor}
      placeholder="—"
      aria-label={`Nota de ${senal.ticker} ${senal.fecha_ny} ${senal.hora_ny}`}
      onChange={(e) => setValor(e.currentTarget.value)}
      onBlur={() => void guardar()}
      onKeyDown={(e) => {
        if (e.key === 'Enter') (e.currentTarget as HTMLInputElement).blur();
      }}
      rightSection={guardando ? <Loader size={10} /> : null}
      miw={160}
    />
  );
}

function ListaMarkdown({ texto }: { texto: string }) {
  const lineas = texto.split('\n').filter((l) => l.trim());
  return (
    <ul style={{ margin: 0, paddingLeft: 18 }}>
      {lineas.map((l, i) => (
        <li key={i}>
          <Text size="sm">{renderAyuda(l.replace(/^- /, ''))}</Text>
        </li>
      ))}
    </ul>
  );
}

function DetalleConfiguracion({ filas }: { filas: SenalHistorial[] }) {
  const [id, setId] = useState<string | null>(null);
  const [detalle, setDetalle] = useState<DetalleSenal | null>(null);
  const [error, setError] = useState<string | null>(null);
  const elegido = id && filas.some((f) => f.id === id) ? id : (filas[0]?.id ?? null);
  useEffect(() => {
    if (!elegido) return;
    const ctrl = new AbortController();
    obtenerDetalleSenal(elegido, ctrl.signal)
      .then((d) => {
        setDetalle(d);
        setError(null);
      })
      .catch((e: Error) => {
        if (e.name !== 'AbortError') setError(e.message);
      });
    return () => ctrl.abort();
  }, [elegido]);
  const opciones = useMemo(() => {
    const vistos = new Set<string>();
    const out: { value: string; label: string }[] = [];
    for (const r of filas) {
      const val = String(r.id ?? '').trim();
      if (!val || vistos.has(val)) continue;
      vistos.add(val);
      out.push({ value: val, label: `${r.fecha_ny} ${r.hora_ny} · ${r.ticker} (${r.marco}) · ${r.veredicto} [${val}]` });
    }
    return out;
  }, [filas]);
  return (
    <Stack gap="sm">
      <Select label="Selecciona una señal:" data={opciones} value={elegido} onChange={setId} searchable allowDeselect={false} />
      {error ? <Alert color="red">{error}</Alert> : null}
      {detalle && detalle.id === elegido ? (
        !detalle.con_snapshot ? (
          <Text size="sm" c="dimmed">
            Esta señal se grabó antes de activar el registro de configuración avanzada y contexto macro.
          </Text>
        ) : (
          <SimpleGrid cols={{ base: 1, md: 2 }}>
            <Stack gap={4}>
              <Text fw={700}>🌐 Contexto Macro y Eventos</Text>
              {detalle.macro_activo ? <ListaMarkdown texto={detalle.texto_macro} /> : <Text size="sm" c="dimmed">Desactivado (multiplicador fijo 1.00)</Text>}
              {detalle.eventos.length ? (
                <>
                  <Text size="xs" c="dimmed">
                    Eventos activos en ese momento:
                  </Text>
                  <Table withTableBorder fz="xs">
                    <Table.Thead>
                      <Table.Tr>
                        {Object.keys(detalle.eventos[0]).map((k) => (
                          <Table.Th key={k}>{k}</Table.Th>
                        ))}
                      </Table.Tr>
                    </Table.Thead>
                    <Table.Tbody>
                      {detalle.eventos.map((ev, i) => (
                        <Table.Tr key={i}>
                          {Object.keys(detalle.eventos[0]).map((k) => (
                            <Table.Td key={k}>{String(ev[k] ?? '')}</Table.Td>
                          ))}
                        </Table.Tr>
                      ))}
                    </Table.Tbody>
                  </Table>
                </>
              ) : null}
            </Stack>
            <Stack gap={4}>
              <Text fw={700}>🔧 Ajustes Avanzados</Text>
              <ListaMarkdown texto={detalle.texto_ajustes} />
            </Stack>
          </SimpleGrid>
        )
      ) : null}
    </Stack>
  );
}

export function SenalesCalibracion({ versionAjustes = 0 }: { versionAjustes?: number } = {}) {
  const [datos, setDatos] = useState<SenalesResponse | null>(null);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [aviso, setAviso] = useState<string | null>(null);
  const [filtros, setFiltros] = useState<FiltrosSenales>(FILTROS_VACIOS);
  const [orden, setOrden] = useState<{ col: string | null; dir: DireccionOrden }>({ col: null, dir: 'desc' });
  const [menuTabla, setMenuTabla] = useEstadoMenuTabla('hist_senales');
  const [pagina, setPagina] = useState(1);
  const [tamano, setTamano] = useState(leerTamanoSenales);
  const [descargando, setDescargando] = useState(false);
  const [idsBorrar, setIdsBorrar] = useState<string[]>([]);
  const [confirmarVaciar, setConfirmarVaciar] = useState(false);
  const [ocupadoBorrado, setOcupadoBorrado] = useState(false);
  const [mensajeOk, setMensajeOk] = useState<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  // Petición en curso: una recarga automática no la corta (en Replay, un instante nuevo tarda unos segundos).
  const enCursoRef = useRef(false);

  const cargar = useCallback(async (silencioso = false) => {
    if (silencioso && enCursoRef.current) return;
    abortRef.current?.abort();
    const ctrl = new AbortController();
    abortRef.current = ctrl;
    enCursoRef.current = true;
    if (!silencioso) setCargando(true);
    try {
      const r = await obtenerSenales(ctrl.signal);
      if (!ctrl.signal.aborted) {
        setDatos(r);
        setError(null);
      }
    } catch (e) {
      if ((e as Error).name !== 'AbortError') setError(e instanceof Error ? e.message : 'No se pudo cargar.');
    } finally {
      if (abortRef.current === ctrl) enCursoRef.current = false;
      if (!ctrl.signal.aborted) setCargando(false);
    }
  }, []);

  useEffect(() => {
    void cargar();
    const id = window.setInterval(() => void cargar(true), REFRESCO_MS);
    return () => {
      window.clearInterval(id);
      abortRef.current?.abort();
    };
  }, [cargar, versionAjustes]);
  useEventosWs({ onCuadroActualizado: () => void cargar(true) });

  const cambiarFiltro = (parcial: Partial<FiltrosSenales>) => {
    setFiltros((f) => ({ ...f, ...parcial }));
    setPagina(1);
  };
  const filas = useMemo(() => datos?.filas ?? [], [datos]);
  const colsMenu = useMemo(
    () => [
      ...COLUMNAS_SENALES.map((c) => ({ id: c.id, etiqueta: c.etiqueta })),
      { id: 'operada', etiqueta: 'Operada' },
      { id: 'nota', etiqueta: 'Nota' },
    ],
    [],
  );
  const obtenerValorSenal = useCallback(
    (s: SenalHistorial, col: string) => (s as unknown as Record<string, unknown>)[col],
    [],
  );
  const filtradasBase = useMemo(() => filtrarSenales(filas, filtros), [filas, filtros]);
  const vista = useMemo(() => {
    const conMenu = aplicarFiltrosYOrden(filtradasBase, menuTabla, obtenerValorSenal);
    return orden.col ? (ordenarFilas(conMenu as unknown as FilaRadar[], orden.col, orden.dir) as unknown as SenalHistorial[]) : conMenu;
  }, [filtradasBase, menuTabla, obtenerValorSenal, orden]);
  const kpis = useMemo(() => kpisSenales(vista), [vista]);
  const resumen = useMemo(() => resumenPorSetup(vista), [vista]);
  const porPagina = Number(tamano);
  const totalPaginas = Math.max(1, Math.ceil(vista.length / porPagina));
  const paginaSegura = Math.min(pagina, totalPaginas);
  const pag = vista.slice((paginaSegura - 1) * porPagina, paginaSegura * porPagina);

  const alternarOrden = (col: string) => {
    setOrden((o) => (o.col !== col ? { col, dir: 'desc' } : o.dir === 'desc' ? { col, dir: 'asc' } : { col: null, dir: 'desc' }));
    setPagina(1);
  };

  // Guarda Operada/Nota y actualiza la fila en pantalla sin esperar a recargar todo.
  const guardar = async (senal: SenalHistorial, cambio: { operada?: boolean; nota?: string }) => {
    try {
      await cambiarSenal(senal.id, cambio);
      setDatos((d) => (d ? { ...d, filas: d.filas.map((f) => (f.id === senal.id ? { ...f, ...cambio } : f)) } : d));
      setAviso(null);
    } catch (e) {
      setAviso(`No se pudo guardar: ${e instanceof Error ? e.message : 'error desconocido'}`);
    }
  };

  const descargar = async () => {
    setDescargando(true);
    try {
      const blob = await descargarCsvSenales((vista.length ? vista : filas).map((s) => s.id));
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = 'historial_senales.csv';
      a.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      setAviso(`No se pudo descargar: ${e instanceof Error ? e.message : 'error desconocido'}`);
    } finally {
      setDescargando(false);
    }
  };

  const eliminarSeleccionadas = async () => {
    if (!idsBorrar.length) return;
    setOcupadoBorrado(true);
    setAviso(null);
    setMensajeOk(null);
    try {
      const r = await eliminarSenalesApi(idsBorrar);
      setIdsBorrar([]);
      setMensajeOk(`🗑️ Se eliminaron ${r.eliminadas} señal(es).`);
      await cargar(true);
    } catch (e) {
      setAviso(e instanceof Error ? e.message : 'No se pudieron eliminar las señales.');
    } finally {
      setOcupadoBorrado(false);
    }
  };

  const vaciarTodo = async () => {
    if (!confirmarVaciar) return;
    setOcupadoBorrado(true);
    setAviso(null);
    setMensajeOk(null);
    try {
      const r = await vaciarSenalesApi(true);
      setIdsBorrar([]);
      setConfirmarVaciar(false);
      setMensajeOk(r.mensaje);
      await cargar(true);
    } catch (e) {
      setAviso(e instanceof Error ? e.message : 'No se pudo vaciar el historial.');
    } finally {
      setOcupadoBorrado(false);
    }
  };

  const veredictos = useMemo(() => [...new Set(filas.map((s) => s.veredicto).filter(Boolean))].sort(), [filas]);
  const estados = useMemo(() => [...new Set(filas.map((s) => s.estado).filter(Boolean))].sort(), [filas]);

  return (
    <Stack gap="sm">
      {datos ? (
        datos.grabacion_en_vivo ? (
          <Alert color="green" variant="light">
            🔴 <b>Grabación en vivo activa:</b> las señales nuevas de COMPRA/VENTA se guardan automáticamente (1 vez por día, marco y dirección, sin
            datos de gestión de capital).
          </Alert>
        ) : (
          <Alert color="blue" variant="light">
            ⏸️ <b>Grabación apagada:</b> activa <b>🔴 Grabar señales en vivo</b> en <i>⚙️ Ajustes → 📹 Registro de Señales</i> o lanza una{' '}
            <b>📼 Grabación retrospectiva</b> en <i>⚙️ Ajustes → ⏪ Modo Replay y Retrospectiva</i>.
          </Alert>
        )
      ) : null}
      {error ? (
        <Alert color="red" variant="light" title="No se pudo cargar">
          {error}
        </Alert>
      ) : null}
      {datos && !datos.disponible ? <Alert color="blue">{datos.motivo}</Alert> : null}
      {aviso ? (
        <Alert color="red" variant="light" withCloseButton onClose={() => setAviso(null)}>
          {aviso}
        </Alert>
      ) : null}
      {mensajeOk ? (
        <Alert color="teal" variant="light" withCloseButton onClose={() => setMensajeOk(null)}>
          {mensajeOk}
        </Alert>
      ) : null}
      {cargando && !datos ? <Loader size="sm" /> : null}

      {datos?.disponible && !filas.length ? (
        <Text size="sm" c="dimmed">
          Todavía no hay señales grabadas en el historial.
        </Text>
      ) : null}

      {datos?.disponible && filas.length ? (
        <>
          <SimpleGrid cols={{ base: 2, md: 4 }}>
            <Kpi titulo="Señales registradas" valor={kpis.registradas} />
            <Kpi titulo="A favor" valor={kpis.aFavor} />
            <Kpi titulo="Var % promedio" valor={kpis.varProm} />
            <Kpi titulo="Máx. a favor prom." valor={kpis.mfeProm} />
          </SimpleGrid>

          <Group align="flex-end" gap="sm" wrap="wrap">
            <TextInput label="Buscar" placeholder="Ticker o nota…" value={filtros.busqueda} onChange={(e) => cambiarFiltro({ busqueda: e.currentTarget.value })} w={170} />
            <MultiSelect label="Marco" placeholder="Todos" data={[...MARCOS_TEMPORALES]} value={filtros.marcos} onChange={(v) => cambiarFiltro({ marcos: v })} w={200} clearable />
            <Select label="Veredicto" placeholder="Todos" data={veredictos} value={filtros.veredicto} onChange={(v) => cambiarFiltro({ veredicto: v })} clearable w={130} />
            <Select label="Estado" placeholder="Todos" data={estados} value={filtros.estado} onChange={(v) => cambiarFiltro({ estado: v })} clearable w={130} />
            <Select label="Origen" placeholder="Todos" data={['En vivo', 'Retrospectiva']} value={filtros.origen} onChange={(v) => cambiarFiltro({ origen: v })} clearable w={150} />
            <Checkbox label="Solo operadas" checked={filtros.soloOperadas} onChange={(e) => cambiarFiltro({ soloOperadas: e.currentTarget.checked })} mb={8} />
            {cargando ? <Loader size="xs" mb={10} /> : null}
          </Group>

          <MenuTabla
            tablaKey="hist_senales"
            columnas={colsMenu}
            filas={filtradasBase}
            obtenerValor={obtenerValorSenal}
            estado={menuTabla}
            onChange={(m) => {
              setMenuTabla(m);
              setPagina(1);
            }}
          />

          {!vista.length ? (
            <Alert variant="light">Ninguna señal cumple los filtros de columna actuales.</Alert>
          ) : (
            <Table.ScrollContainer minWidth={1400} type="native">
              <Table striped highlightOnHover withTableBorder withColumnBorders stickyHeader fz="xs" className="tabla-radar" aria-label="Señales registradas">
                <Table.Thead>
                  <Table.Tr>
                    {COLUMNAS_SENALES.map((c) => (
                      <Table.Th key={c.id} className={c.id === 'fecha_ny' ? 'col-fija' : undefined}>
                        <Tooltip label={renderAyuda(c.ayuda)} multiline w={320} withArrow openDelay={250}>
                          <UnstyledButton onClick={() => alternarOrden(c.id)} className="th-orden">
                            {c.etiqueta}
                            {orden.col === c.id ? (orden.dir === 'desc' ? ' ↓' : ' ↑') : ''}
                          </UnstyledButton>
                        </Tooltip>
                      </Table.Th>
                    ))}
                    <Table.Th>
                      <Tooltip label={AYUDA_OPERADA} multiline w={280} withArrow>
                        <span>Operada</span>
                      </Tooltip>
                    </Table.Th>
                    <Table.Th>
                      <Tooltip label={AYUDA_NOTA} multiline w={280} withArrow>
                        <span>Nota</span>
                      </Tooltip>
                    </Table.Th>
                    <Table.Th w={64}>Eliminar</Table.Th>
                  </Table.Tr>
                </Table.Thead>
                <Table.Tbody>
                  {pag.map((s) => (
                    <Table.Tr key={s.id}>
                      {COLUMNAS_SENALES.map((c) => (
                        <Table.Td
                          key={c.id}
                          className={c.id === 'fecha_ny' ? 'col-fija' : undefined}
                          style={c.id === 'veredicto' ? estiloVeredicto(s.veredicto) : c.id === 'estado' ? estiloEstado(s.estado) : undefined}
                        >
                          {c.texto(s)}
                        </Table.Td>
                      ))}
                      <Table.Td>
                        <Checkbox
                          size="xs"
                          checked={Boolean(s.operada)}
                          aria-label={`Operada ${s.ticker} ${s.fecha_ny} ${s.hora_ny}`}
                          onChange={(e) => void guardar(s, { operada: e.currentTarget.checked })}
                        />
                      </Table.Td>
                      <Table.Td>
                        <CeldaNota senal={s} onGuardar={(nota) => guardar(s, { nota })} />
                      </Table.Td>
                      <Table.Td>
                        <Checkbox
                          size="xs"
                          checked={idsBorrar.includes(s.id)}
                          aria-label={`Marcar para eliminar ${s.ticker} ${s.fecha_ny} ${s.hora_ny}`}
                          onChange={(e) => {
                            const on = e.currentTarget.checked;
                            setIdsBorrar((prev) => (on ? [...new Set([...prev, s.id])] : prev.filter((x) => x !== s.id)));
                          }}
                        />
                      </Table.Td>
                    </Table.Tr>
                  ))}
                </Table.Tbody>
              </Table>
            </Table.ScrollContainer>
          )}

          <Group justify="space-between" wrap="wrap" gap="xs">
            <Group gap="xs" wrap="wrap">
              <Button
                size="xs"
                color="red"
                variant="light"
                loading={ocupadoBorrado}
                disabled={idsBorrar.length === 0}
                onClick={() => void eliminarSeleccionadas()}
              >
                🗑️ Eliminar seleccionadas{idsBorrar.length > 0 ? ` (${idsBorrar.length})` : ''}
              </Button>
              <Button size="xs" variant="light" onClick={() => void descargar()} loading={descargando}>
                ⬇️ Descargar CSV
              </Button>
              <Checkbox
                size="xs"
                label="Confirmar borrado total"
                checked={confirmarVaciar}
                onChange={(e) => setConfirmarVaciar(e.currentTarget.checked)}
              />
              <Button
                size="xs"
                color="red"
                variant="subtle"
                loading={ocupadoBorrado}
                disabled={!confirmarVaciar}
                onClick={() => void vaciarTodo()}
              >
                🗑️ Vaciar historial
              </Button>
            </Group>
            <Group gap="xs">
              <Text size="xs" c="dimmed">
                {vista.length} señales
              </Text>
              {totalPaginas > 1 ? <Pagination size="sm" total={totalPaginas} value={paginaSegura} onChange={setPagina} /> : null}
              <Select
                size="xs"
                w={90}
                data={TAMANOS}
                value={tamano}
                onChange={(v) => {
                  const nuevo = v ?? '25';
                  setTamano(nuevo);
                  setPagina(1);
                  try {
                    window.localStorage.setItem(CLAVE_TAM_SENALES, nuevo);
                  } catch {
                    // Ignorado.
                  }
                }}
                aria-label="Señales por página"
                allowDeselect={false}
              />
            </Group>
          </Group>

          <BarraGuardarCache
            tickersVisibles={pag.map((s) => s.ticker)}
            tickersCompletos={vista.map((s) => s.ticker)}
            origen="Historial de señales"
          />

          <Title order={5}>Resumen por Setup</Title>
          {resumen.length ? (
            <Table withTableBorder withColumnBorders striped fz="xs" aria-label="Resumen por Setup">
              <Table.Thead>
                <Table.Tr>
                  {(Object.keys(AYUDAS_RESUMEN) as (keyof FilaResumenSetup)[]).map((k) => (
                    <Table.Th key={k}>
                      <Tooltip label={AYUDAS_RESUMEN[k]} multiline w={280} withArrow>
                        <span>{k}</span>
                      </Tooltip>
                    </Table.Th>
                  ))}
                </Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                {resumen.map((r) => (
                  <Table.Tr key={r.Setup}>
                    {(Object.keys(AYUDAS_RESUMEN) as (keyof FilaResumenSetup)[]).map((k) => (
                      <Table.Td key={k}>{String(r[k])}</Table.Td>
                    ))}
                  </Table.Tr>
                ))}
              </Table.Tbody>
            </Table>
          ) : (
            <Text size="xs" c="dimmed">
              Sin señales para resumir con los filtros actuales.
            </Text>
          )}

          <Accordion variant="contained">
            <Accordion.Item value="detalle">
              <Accordion.Control>🔎 Detalle de configuración grabada por señal</Accordion.Control>
              <Accordion.Panel>
                <DetalleConfiguracion filas={vista.length ? vista : filas} />
              </Accordion.Panel>
            </Accordion.Item>
          </Accordion>
        </>
      ) : null}

      <PanelCalibracion />
    </Stack>
  );
}
