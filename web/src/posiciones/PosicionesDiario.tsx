import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Alert,
  Button,
  Checkbox,
  Divider,
  Group,
  Loader,
  MultiSelect,
  NumberInput,
  Pagination,
  Paper,
  SegmentedControl,
  Select,
  SimpleGrid,
  Stack,
  Table,
  Text,
  TextInput,
  Title,
  Tooltip,
  ActionIcon,
  Modal,
} from '@mantine/core';
import {
  cerrarMasivoEodApi,
  cerrarPosicionApi,
  rellenarCapitalApi,
  deshacerBorradoApi,
  eliminarPosicionesAbiertasApi,
  unirPosicionesApi,
  ignorarAlertaPosicion,
  moverSlBreakevenApi,
  aplicarTrailingSlApi,
  obtenerPosicionesEnVivo,
  obtenerVistaPosiciones,
  terminarEntradaApi,
  registrarPosicion,
} from '../api/cliente';
import { avisarPosicionesCambiadas, EVENTO_POSICIONES_CAMBIADAS } from '../basico/recargaSenales';
import type {
  AlertaSalidaPos,
  AvisoParteEntrada,
  AvisoSalidaEscalonada,
  CaidaMercado,
  CapitalDiario,
  DetallePosAbierta,
  DetallePosCerrada,
  FilaPos,
  FiltrosDiario,
  MetricaPos,
  VistaPosiciones,
} from '../api/tipos';
import { useEventosWs } from '../api/useEventosWs';
import { useMarcoGlobal } from '../marco/useMarcoGlobal';
import { MARCOS_INTRADIA } from '../portafolio/marcos';
import { BarraGuardarCache, BotonCargarCache } from '../cache/TickerCache';
import { usePrecargarCache, useTickerCache } from '../cache/useTickerCache';
import { renderAyuda } from '../radar/AyudaMarkdown';
import { MenuTabla } from '../tablas/MenuTabla';
import { POR_SECTOR } from '../sectores/sectores';
import { COL_SECTOR, useSectorEnMenu } from '../sectores/useSectorEnMenu';
import { useEstadoMenuTabla } from '../tablas/useEstadoMenuTabla';
import { AnalisisDiario } from './AnalisisDiario';
import { CurvaGanancia } from './CurvaGanancia';
import { CampoComision } from './CampoComision';
import { comisionEnviada } from './comision';
import { MovimientosDiario } from './MovimientosDiario';
import { DiarioEdicion } from './DiarioEdicion';
import { GestionPosicionAbierta } from './GestionPosicionAbierta';
import { RegistrarPosicion } from './RegistrarPosicion';
import { TarjetaParteEntrada } from './TarjetaParteEntrada';
import {
  ALCANCES_DIARIO,
  AYUDAS_ABIERTAS,
  AYUDAS_CERRADAS,
  AYUDAS_SETUPS,
  FILTROS_DIARIO_DEFECTO,
  MARCOS_CONDICION,
  MOTIVOS_CIERRE_DEFECTO,
  PERIODOS_DIARIO,
  TIPOS_DIARIO,
  alcanceGuardado,
  cssAObjeto,
  nivelAviso,
  notaSalida,
  vistaDiario,
  sinEscapes,
} from './formato';
import { PortafoliosCerrados } from './PortafoliosCerrados';
import { usePagina } from '../util/usePagina';
import { usePersistente } from '../util/usePersistente';
import { CampoCantidad } from '../util/CampoCantidad';
import { campoPrecio, clasePar, nombreTamano, textoCantidadPar } from '../util/pares';
import { usePestanaActiva, useRecargaVisible } from '../util/pestanaActiva';
import { BotonIA } from '../ia/BotonIA';

const CLAVE_PREFS = 'warren.posiciones';
const CLAVE_TAM_CERRADAS = 'warren.pag.diario_cerradas';
const TAMANOS_CERRADAS = ['5', '10', '25', '50'];
const REFRESCO_MS = 60_000;
// Yahoo cambia el precio cada ~12 s (lo mismo que «Precio en vivo» de Gráfico).
const PRECIO_EN_VIVO_MS = 13_000;

function leerTamanoCerradas(): string {
  try {
    const v = window.localStorage.getItem(CLAVE_TAM_CERRADAS);
    if (v && TAMANOS_CERRADAS.includes(v)) return v;
  } catch {
    // Ignorado.
  }
  return '10';
}
const COLOR_ALERTA = { error: 'red', success: 'teal', warning: 'orange', } as const;
/** Dónde sale el aviso de lo que se acaba de hacer: donde lo hiciste, para verlo sin subir. */
type Sitio = 'arriba' | 'gestion';
const COLOR_FEEDBACK = { success: 'teal', info: 'blue', warning: 'orange', error: 'red', } as const;

const esTexto = (v: unknown): v is string => typeof v === 'string';

function filtrosIniciales(): FiltrosDiario {
  try {
    const p = JSON.parse(window.localStorage.getItem(CLAVE_PREFS) ?? '{}') as Partial<FiltrosDiario>;
    return {
      desde: String(p.desde ?? ''),
      hasta: String(p.hasta ?? ''),
      alcance: alcanceGuardado(p),
      periodo: PERIODOS_DIARIO.includes(String(p.periodo)) ? String(p.periodo) : FILTROS_DIARIO_DEFECTO.periodo,
      tipo: TIPOS_DIARIO.includes(String(p.tipo)) ? String(p.tipo) : 'Todas',
      tickers: Array.isArray(p.tickers) ? p.tickers.map(String) : [],
      motivos: Array.isArray(p.motivos) ? p.motivos.map(String) : [],
      sectores: Array.isArray(p.sectores) ? p.sectores.map(String) : [],
      portafolio: typeof p.portafolio === 'string' ? p.portafolio : '',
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
        {m.pct ? (
          <Tooltip
            label="% sobre el dinero que invertiste en todas estas operaciones (precio de entrada × acciones). No es lo que creció tu cuenta."
            multiline
            w={280}
            withArrow
          >
            <span> ({m.pct})</span>
          </Tooltip>
        ) : null}
      </Text>
      {m.delta ? (
        <Text size="xs" c={m.delta_mala ? 'red' : 'dimmed'}>
          {m.delta}
        </Text>
      ) : null}
    </Paper>
  );
}

/** Salida escalonada: la posición llegó a +1R; vender la parte indicada y subir el Stop a breakeven. */
function TarjetaSalidaEscalonada({
  aviso,
  ocupado,
  onVenderYBreakeven,
  onSoloBreakeven,
}: {
  aviso: AvisoSalidaEscalonada;
  ocupado: boolean;
  onVenderYBreakeven: (aviso: AvisoSalidaEscalonada, precio: number, acciones: number) => void;
  onSoloBreakeven: (aviso: AvisoSalidaEscalonada) => void;
}) {
  // Lo que se ve en el campo: si se borra queda vacío y cuenta como 0, no como el último número escrito.
  const [precioCampo, setPrecio] = useState<number | string>(aviso.precio_actual ?? aviso.precio_entrada);
  const precio = Number(precioCampo) || 0;
  useEffect(() => {
    if (typeof aviso.precio_actual === 'number' && aviso.precio_actual > 0) setPrecio(aviso.precio_actual);
  }, [aviso.id, aviso.precio_actual]);
  const [accionesCampo, setAcciones] = useState<number | string>(aviso.acciones_vender);
  const acciones = Number(accionesCampo) || 0;
  useEffect(() => setAcciones(aviso.acciones_vender), [aviso.id, aviso.nivel, aviso.acciones_vender]);
  const accTxt = clasePar(aviso.ticker) ? textoCantidadPar(acciones, aviso.ticker) : Number(acciones.toFixed(4)).toString();
  const cierraTodo = acciones >= aviso.cantidad - 1e-6;
  const rTxt = typeof aviso.r_actual === 'number' ? ` (va ${aviso.r_actual >= 0 ? '+' : ''}${aviso.r_actual.toFixed(2)}R)` : '';
  const es2r = aviso.nivel === '2R';
  const stopTxt = es2r ? 'Stop a +1R' : 'Stop a breakeven';
  return (
    <Stack gap={6}>
      <Alert color="blue" variant="light">
        🛡️ {aviso.ficticia ? '🧪 [Ficticia] ' : ''}
        <b>
          {aviso.ticker} ({aviso.direccion})
        </b>{' '}
        llegó a {nivelAviso(aviso)}
        {rTxt}. {aviso.texto}
      </Alert>
      <SimpleGrid cols={{ base: 1, sm: 4 }} spacing="xs" style={{ alignItems: 'end' }}>
        {aviso.acciones_vender > 0 ? (
          <CampoCantidad
            ticker={aviso.ticker}
            size="xs"
            label={clasePar(aviso.ticker) ? `${nombreTamano(aviso.ticker)} que cierras` : 'Acciones que cierras'}
            min={0}
            max={aviso.cantidad}
            decimalScale={4}
            value={accionesCampo}
            onChange={(v) => setAcciones(Number(v) > aviso.cantidad ? aviso.cantidad : v)}
          />
        ) : null}
        {aviso.acciones_vender > 0 ? (
          <NumberInput
            size="xs"
            label={`Precio ${aviso.ficticia ? 'simulado' : 'real'} de la venta parcial (${aviso.ticker})`}
            min={0.01}
            step={0.05}
            decimalScale={2}
            {...campoPrecio(aviso.ticker, precio)}
            value={precioCampo}
            onChange={setPrecio}
          />
        ) : null}
        {aviso.acciones_vender > 0 ? (
          <Tooltip
            label={
              es2r
                ? 'Registra la venta de esa parte en el Diario (cierre parcial) y sube el Stop del resto a +1R.'
                : 'Registra la venta de esa parte en el Diario (cierre parcial) y mueve el Stop del resto a tu precio de entrada.'
            }
            multiline
            w={280}
            withArrow
          >
            <Button
              size="xs"
              color="teal"
              loading={ocupado}
              disabled={!(acciones > 0 && precio > 0)}
              onClick={() => onVenderYBreakeven(aviso, precio, acciones)}
            >
              {cierraTodo ? `💰 Cerrar todo (${accTxt} acc.)` : `💰 Vender ${accTxt} acc. y ${stopTxt}`}
            </Button>
          </Tooltip>
        ) : null}
        <Button size="xs" variant="light" loading={ocupado} onClick={() => onSoloBreakeven(aviso)}>
          🛡️ Solo subir {stopTxt}
        </Button>
      </SimpleGrid>
    </Stack>
  );
}

/** Tarjeta interactiva para una alerta de salida (cerrar con precio/motivo sugerido o ignorar toque/vela). */
function TarjetaAlertaSalida({
  alerta,
  ocupado,
  onCerrar,
  onIgnorar,
}: {
  alerta: AlertaSalidaPos;
  ocupado: boolean;
  onCerrar: (alerta: AlertaSalidaPos, precio: number) => void;
  onIgnorar: (alerta: AlertaSalidaPos) => void;
}) {
  // Lo que se ve en el campo: si se borra queda vacío y cuenta como 0, no como el último número escrito.
  const [precioCampo, setPrecio] = useState<number | string>(alerta.precio_sugerido ?? 0.01);
  const precio = Number(precioCampo) || 0;

  useEffect(() => {
    if (typeof alerta.precio_sugerido === 'number' && alerta.precio_sugerido > 0) {
      setPrecio(alerta.precio_sugerido);
    }
  }, [alerta.id, alerta.precio_sugerido]);

  const tieneAcciones = Boolean(alerta.motivo_sugerido);

  return (
    <Stack gap={6}>
      <Alert color={COLOR_ALERTA[alerta.nivel]} variant="light">
        {renderAyuda(sinEscapes(alerta.texto))}
      </Alert>
      {tieneAcciones ? (
        <SimpleGrid cols={{ base: 1, sm: 3 }} spacing="xs" style={{ alignItems: 'end' }}>
          <NumberInput
            size="xs"
            label={`Precio ${alerta.ficticia ? 'simulado' : 'real'} de cierre (${alerta.ticker})`}
            min={0.01}
            step={0.05}
            decimalScale={2}
            {...campoPrecio(alerta.ticker, precio)}
            value={precioCampo}
            onChange={setPrecio}
          />
          <Button
            size="xs"
            loading={ocupado}
            disabled={precio <= 0}
            onClick={() => onCerrar(alerta, precio)}>
            ✅ Confirmar cierre por {alerta.motivo_sugerido}
          </Button>
          <Tooltip label={alerta.ayuda_ignorar} multiline w={300}>
            <Button size="xs" variant="default" disabled={ocupado} onClick={() => onIgnorar(alerta)}>
              {alerta.etiqueta_ignorar}
            </Button>
          </Tooltip>
        </SimpleGrid>
      ) : null}
    </Stack>
  );
}

const columnasMenu = (filas: { fila: Record<string, unknown> }[] | undefined) =>
  Object.keys(filas?.[0]?.fila ?? {}).map((c) => ({ id: c, etiqueta: c }));

/** Del Diario: el marco sirve para filtrar y ordenar, no para mirarlo fila por fila. */
const SOLO_EN_EL_MENU = ['Marco'];

/** Tabla con celdas ya formateadas por la API y sus colores, con selección múltiple opcional (el orden va por su menú). */
function TablaPos({
  filas,
  ayudas = {},
  etiqueta,
  ocultas = [],
  seleccionadas,
  onCambiarSeleccion,
  activa,
  onPulsarFila,
}: {
  filas: { fila: Record<string, unknown>; estilos: Record<string, string>; id?: string; }[];
  ayudas?: Record<string, string>;
  etiqueta: string;
  /** Columnas que no se enseñan (su menú sí las puede filtrar). */
  ocultas?: readonly string[];
  seleccionadas?: string[];
  onCambiarSeleccion?: (ids: string[]) => void;
  /** La fila abierta (resaltada) y qué hacer al pulsar una. */
  activa?: string | null;
  onPulsarFila?: (id: string) => void;
}) {
  const columnas = filas.length ? Object.keys(filas[0].fila).filter((c) => !ocultas.includes(c)) : [];
  const seleccionable = Boolean(seleccionadas && onCambiarSeleccion);
  const setSel = useMemo(() => new Set(seleccionadas ?? []), [seleccionadas]);
  const idsVista = useMemo(() => filas.map((f) => f.id).filter((id): id is string => Boolean(id)), [filas]);
  const todasSel = seleccionable && idsVista.length > 0 && idsVista.every((id) => setSel.has(id));
  const algunaSel = seleccionable && idsVista.some((id) => setSel.has(id)) && !todasSel;

  return (
    <Table.ScrollContainer minWidth={900} type="native">
      <Table striped highlightOnHover withTableBorder withColumnBorders fz="xs" className="tabla-radar" aria-label={etiqueta}>
        <Table.Thead>
          <Table.Tr>
            {seleccionable ? (
              <Table.Th w={32}>
                <Checkbox
                  size="xs"
                  aria-label={`Seleccionar todas en ${etiqueta}`}
                  checked={todasSel}
                  indeterminate={algunaSel}
                  // Solo las de esta página: las marcadas en otras se quedan como estaban.
                  onChange={(e) =>
                    onCambiarSeleccion?.(
                      e.currentTarget.checked ? [...new Set([...(seleccionadas ?? []), ...idsVista])] : (seleccionadas ?? []).filter((id) => !idsVista.includes(id)),
                    )
                  }
                />
              </Table.Th>
            ) : null}
            {columnas.map((c) => {
              const titulo = <span>{c}</span>;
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
          {filas.map((f, i) => {
            const idFila = f.id;
            return (
              <Table.Tr key={idFila ?? i}
                className={onPulsarFila && idFila ? `fila-pulsable${idFila === activa ? ' fila-activa' : ''}` : undefined}
                onClick={onPulsarFila && idFila ? () => onPulsarFila(idFila) : undefined}
                aria-selected={onPulsarFila && idFila ? idFila === activa : undefined}
              >
                {seleccionable ? (
                  // La casilla es para borrar: no abre ni cierra la fila.
                  <Table.Td onClick={(e) => e.stopPropagation()}>
                    {idFila ? (
                      <Checkbox
                        size="xs"
                        aria-label={`Seleccionar ${String(f.fila['Ticker'] ?? idFila)}`}
                        checked={setSel.has(idFila)}
                        onChange={(e) => {
                          if (!onCambiarSeleccion) return;
                          const next = new Set(seleccionadas ?? []);
                          if (e.currentTarget.checked) next.add(idFila);
                          else next.delete(idFila);
                          onCambiarSeleccion([...next]);
                        }}
                      />
                    ) : null}
                  </Table.Td>
                ) : null}
                {columnas.map((c) => (
                  <Table.Td key={c} style={cssAObjeto(f.estilos[c])}>
                    {String(f.fila[c] ?? '')}
                  </Table.Td>
                ))}
              </Table.Tr>
            );
          })}
        </Table.Tbody>
      </Table>
    </Table.ScrollContainer>
  );
}

/** 💰 Una sola vez: con la respuesta se deduce el capital de los cierres anteriores a que la app lo guardara. */
function PreguntaCapital({
  pendiente: { n, capital, ticker, pnl },
  onExito,
  onError,
}: {
  pendiente: NonNullable<CapitalDiario['pendiente']>;
  onExito: (mensaje: string) => void;
  onError: (mensaje: string) => void;
}) {
  const [ocupado, setOcupado] = useState(false);
  const usd = (v: number) => `$${Math.abs(v).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  const responder = async (incluye: boolean) => {
    setOcupado(true);
    try {
      onExito((await rellenarCapitalApi(incluye)).mensaje);
    } catch (e) {
      onError(e instanceof Error ? e.message : 'No se pudo guardar el capital.');
    } finally {
      setOcupado(false);
    }
  };
  return (
    <Alert color="blue" variant="light" py={6}>
      <Group justify="space-between" align="center" gap="xs">
        <Text size="sm">
          💰 Para ver cómo crece tu capital con {n === 1 ? 'tu cierre anterior' : `tus ${n} cierres anteriores`}: ¿los <b>{usd(capital)}</b>{' '}
          ya cuentan el resultado de <b>{ticker}</b> ({pnl < 0 ? '-' : '+'}
          {usd(pnl)})?
        </Text>
        <Group gap="xs">
          <Button size="compact-xs" loading={ocupado} onClick={() => void responder(true)}>
            Sí
          </Button>
          <Button size="compact-xs" variant="light" loading={ocupado} onClick={() => void responder(false)}>
            {pnl < 0 ? 'No, réstalo' : 'No, súmalo'}
          </Button>
        </Group>
      </Group>
    </Alert>
  );
}

/** 📉 Lo que perderían tus posiciones si cae el SPY (solo llega con el marco global en 4h, 1D o 1W). */
function TarjetaCaida({ c }: { c: CaidaMercado }) {
  const usd = (v: number) =>
    `${v > 0 ? '+' : v < 0 ? '-' : ''}$${Math.abs(v).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  return (
    <Tooltip
      multiline
      w={320}
      withArrow
      label={
        <>
          <Text size="xs">
            Estimación con la beta de cada activo: cuánto suele moverse cuando se mueve el SPY, según su último año. No cuenta
            tus Stops, que podrían cortar antes la pérdida.
          </Text>
          {c.filas.map((f) => (
            <Text key={f.ticker} size="xs">
              <b>{f.ticker}</b>: {usd(f.usd)} (beta {f.beta.toFixed(2)})
            </Text>
          ))}
          {c.sin_datos.length ? <Text size="xs">Sin historial suficiente, no cuentan: {c.sin_datos.join(', ')}</Text> : null}
        </>
      }
    >
      <Paper withBorder p="xs" radius="md" style={{ cursor: 'help' }}>
        <Text size="xs" c="dimmed">
          Si el SPY cae {c.caida} %
        </Text>
        <Text fw={700} size="xl" c={c.usd < 0 ? 'red' : c.usd > 0 ? 'teal' : undefined}>
          {usd(c.usd)}
        </Text>
        <Text size="xs" c="dimmed">
          {c.sin_datos.length ? `sin contar ${c.sin_datos.join(', ')}` : `aprox., en tus posiciones ${c.ficticias ? 'ficticias' : 'reales'}`}
        </Text>
      </Paper>
    </Tooltip>
  );
}

export function PosicionesDiario({ versionAjustes = 0 }: { versionAjustes?: number }) {
  const { autoRefresh, marco } = useMarcoGlobal();
  const [filtros, setFiltros] = useState<FiltrosDiario>(filtrosIniciales);
  const [datos, setDatos] = useState<VistaPosiciones | null>(null);
  const [cargando, setCargando] = useState(true);
  const [lecturas, setLecturas] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<{ nivel: 'success' | 'info' | 'warning' | 'error'; mensaje: string; en: Sitio; deshacer?: boolean; titulo?: string; datos?: string; } | null>(null);
  const [ocupadoAccion, setOcupadoAccion] = useState(false);

  // Selección para borrar abiertas en lote
  const [idsAbSel, setIdsAbSel] = useState<string[]>([]);
  // ⚙️ La posición abierta cuya gestión se ve, justo debajo de la tabla: se abre y se cierra pulsando su fila.
  const [posGestion, setPosGestion] = useState<string>('');
  // ➕ Pop-up de «Registrar Nueva Posición», que se abre con el «+» junto al título de las abiertas.
  const [nuevaAbierta, setNuevaAbierta] = useState(false);
  // 📒 Cerradas: la pulsada se edita debajo de la tabla; las marcadas con su casilla se borran o editan a la vez.
  const [cerradaElegida, setCerradaElegida] = useState<string | null>(null);
  const [cerradasMarcadas, setCerradasMarcadas] = useState<string[]>([]);
  const [confirmarBorrarAb, setConfirmarBorrarAb] = useState(false);
  const [confirmarUnir, setConfirmarUnir] = useState(false);
  const [menuAbiertas, setMenuAbiertas] = useEstadoMenuTabla('pos_abiertas');
  const [menuCerradas, setMenuCerradas] = useEstadoMenuTabla('pos_cerradas');

  // Estado Flat EOD
  const [motivoEod, setMotivoEod] = useState('Cierre EOD');
  const [notaEod, setNotaEod] = useState('');
  const [comisionEod, setComisionEod] = useState<number | string>(0);
  const [confirmarEod, setConfirmarEod] = useState(false);

  const [pagCerr, setPagCerr] = usePagina('diario_cerradas');
  const [tamCerr, setTamCerr] = useState(leerTamanoCerradas);
  // Qué tabla del Diario se ve: la de operaciones o la de portafolios cerrados. Se recuerda, y también el portafolio.
  const [tablaDiario, setTablaDiario] = usePersistente('warren.posiciones.tabla', 'operaciones', esTexto);
  // En la de portafolios siempre hay uno elegido (el primero, mientras no pulses otro) y todo lo de encima es solo suyo, entero:
  // los filtros son de la de operaciones, y la esperan como estaban.
  const [portafolioPulsado, setPortafolioPulsado] = usePersistente('warren.posiciones.portafolio', '', esTexto);
  const cerrados = datos?.diario?.portafolios_cerrados ?? [];
  const verPortafolios = tablaDiario === 'portafolios' && cerrados.length > 0;
  // 💵 Depósitos, retiros y ajustes de la cuenta: su propia vista, sin los filtros ni la tabla de operaciones.
  const verMovimientos = tablaDiario === 'movimientos';
  // Cualquiera, tenga operaciones o no: sin ellas, sus tarjetas salen a cero.
  const portafolioVisto = (cerrados.find((f) => f.id === portafolioPulsado) ?? cerrados[0])?.id ?? '';
  const nombreVisto = cerrados.find((f) => f.id === portafolioVisto)?.nombre ?? '';
  // Al abrir la página aún no se sabe cuáles hay: se pide ya el que mirabas, para que no salga antes lo de operaciones.
  const alAbrir = tablaDiario === 'portafolios' && portafolioPulsado ? portafolioPulsado : null;
  const portafolioPedido = datos ? (verPortafolios ? portafolioVisto : null) : alAbrir;
  const pedidos = useMemo(
    () =>
      portafolioPedido === null
        ? filtros
        : {
            ...FILTROS_DIARIO_DEFECTO,
            portafolio: portafolioPedido,
            memoria: true,
          },
    [portafolioPedido, filtros],
  );
  const [syncCondToken, setSyncCondToken] = useState(0);
  const abortRef = useRef<AbortController | null>(null);
  // Petición en curso: una recarga automática no la corta (en Replay, un instante nuevo tarda unos segundos).
  const enCursoRef = useRef(false);
  const pendienteSyncCondRef = useRef(false);
  // Plantilla de condiciones de la última lectura: solo si un Chunckie la cambió se lleva a los editores (guardar otro ajuste no
  // puede pisar las reglas de una posición).
  const plantillaRef = useRef<string | null>(null);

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
    async (silencioso = false, cortar = false) => {
      if (silencioso && enCursoRef.current && !cortar) return;
      abortRef.current?.abort();
      const ctrl = new AbortController();
      abortRef.current = ctrl;
      enCursoRef.current = true;
      if (!silencioso) setCargando(true);
      try {
        const r = await obtenerVistaPosiciones(pedidos, ctrl.signal, silencioso && !cortar);
        if (!ctrl.signal.aborted) {
          setDatos(r);
          setLecturas((n) => n + 1);
          setError(null);
          const plantilla = JSON.stringify(r.condiciones_cierre_default ?? null);
          const cambioPlantilla = plantillaRef.current !== null && plantillaRef.current !== plantilla;
          plantillaRef.current = plantilla;
          if (pendienteSyncCondRef.current) {
            pendienteSyncCondRef.current = false;
            if (cambioPlantilla) setSyncCondToken((t) => t + 1);
          }
          const idsVig = new Set(r.abiertas.map((a) => a.id));
          setIdsAbSel((prev) => prev.filter((id) => idsVig.has(id)));
        }
      } catch (e) {
        if ((e as Error).name !== 'AbortError') setError(e instanceof Error ? e.message : 'No se pudo cargar.');
      } finally {
        if (abortRef.current === ctrl) enCursoRef.current = false;
        if (!ctrl.signal.aborted) setCargando(false);
      }
    },
    [pedidos],
  );

  useEffect(() => {
    void cargar();
    return () => {
      abortRef.current?.abort();
    };
  }, [cargar]);

  // ⚡ Las abiertas reales, con el precio de ahora cada 13 s (como «Precio en vivo» de Gráfico), solo con la pestaña a la vista.
  const pestanaActiva = usePestanaActiva();
  const hayReales = Boolean(datos && !datos.modo_replay && datos.abiertas.some((a) => a.fila.Tipo === 'Real'));
  useEffect(() => {
    if (!pestanaActiva || !hayReales) return;
    let ctrl: AbortController | null = null;
    const pedir = async () => {
      if (document.hidden || enCursoRef.current) return;
      ctrl?.abort();
      const c = new AbortController();
      ctrl = c;
      try {
        const r = await obtenerPosicionesEnVivo(c.signal);
        if (c.signal.aborted) return;
        setDatos((d) =>
          d
            ? {
                ...d,
                abiertas: d.abiertas.map((a) => {
                  const v = r.filas[a.id];
                  if (!v) return a;
                  const estilos = Object.fromEntries(Object.entries(a.estilos ?? {}).filter(([k]) => !['PnL $', 'PnL %', 'R'].includes(k)));
                  return {
                    ...a,
                    fila: { ...a.fila, ...v.fila },
                    estilos: { ...estilos, ...v.estilos },
                  };
                }),
              }
            : d,
        );
      } catch {
        // Sin respuesta: se queda el último precio, y la recarga de cada minuto lo pone al día.
      }
    };
    const id = window.setInterval(() => void pedir(), PRECIO_EN_VIVO_MS);
    return () => {
      window.clearInterval(id);
      ctrl?.abort();
    };
  }, [pestanaActiva, hayReales]);
  // Oculta, no recarga sola: al volver a ella, una vez.
  const siVisible = useRecargaVisible(() => void cargar(true, true));
  useEffect(() => {
    if (!autoRefresh) return;
    const id = window.setInterval(() => siVisible(() => void cargar(true)), REFRESCO_MS);
    return () => window.clearInterval(id);
  }, [cargar, autoRefresh, siVisible]);
  useEventosWs({
    onCuadroActualizado: () => {
      if (autoRefresh) siVisible(() => void cargar(true));
    },
  });
  // Posición registrada o cambiada desde otra pestaña: al día sin esperar al auto-refresco. Se corta la recarga en curso, si
  // la hay: puede traer aún las de antes.
  useEffect(() => {
    const onPosiciones = () => siVisible(() => void cargar(true, true));
    window.addEventListener(EVENTO_POSICIONES_CAMBIADAS, onPosiciones);
    return () => window.removeEventListener(EVENTO_POSICIONES_CAMBIADAS, onPosiciones);
  }, [cargar, siVisible]);
  useEffect(() => {
    if (!versionAjustes) return;
    pendienteSyncCondRef.current = true;
    void cargar(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [versionAjustes]);

  /** Sin mensaje, solo recarga: quien lo llama ya enseña el suyo. */
  const alExito = (mensaje: string, nivel: 'success' | 'info' | 'warning' = 'success', en: Sitio = 'arriba', deshacer = false) => {
    setFeedback(mensaje ? { nivel, mensaje, en, deshacer } : null);
    window.dispatchEvent(new CustomEvent('warren:config-actualizada'));
    avisarPosicionesCambiadas();
    void cargar(true);
  };

  const alError = (mensaje: string, en: Sitio = 'arriba') => {
    setFeedback({ nivel: 'error', mensaje, en });
  };

  const cerrarDesdeAlerta = async (a: AlertaSalidaPos, precio: number) => {
    setOcupadoAccion(true);
    try {
      const r = await cerrarPosicionApi(a.id, {
        precio_salida: precio,
        motivo_cierre: a.motivo_sugerido,
        salida_ts: a.salida_ts_sugerido || a.ultima_vela_ts || null,
        nota: a.nota_cierre,
      });
      alExito(r.mensaje, 'success');
    } catch (e) {
      alError(e instanceof Error ? e.message : 'No se pudo cerrar la posición.');
    } finally {
      setOcupadoAccion(false);
    }
  };

  /** Paso de la salida: Stop a breakeven tras +1R, o a +1R tras la segunda venta. */
  const subirStopSalida = (a: AvisoSalidaEscalonada) =>
    a.nivel === '2R' && typeof a.nuevo_sl === 'number'
      ? aplicarTrailingSlApi(a.id, {
          nuevo_sl: a.nuevo_sl,
          precio_actual_ref: a.precio_actual,
          ts_referencia: a.ultima_vela_ts || null,
        })
      : moverSlBreakevenApi(a.id, a.ultima_vela_ts || null);

  const venderParteYBreakeven = async (a: AvisoSalidaEscalonada, precio: number, acciones: number) => {
    setOcupadoAccion(true);
    try {
      const cierre = await cerrarPosicionApi(a.id, {
        precio_salida: precio,
        motivo_cierre: 'Manual',
        salida_ts: a.ultima_vela_ts || null,
        nota: notaSalida(a),
        cantidad_cerrar: acciones,
        tenia: a.cantidad,
      });
      // Si cerraste todo, ya no queda Stop que subir.
      const r = acciones >= a.cantidad - 1e-6 ? cierre : await subirStopSalida(a);
      alExito(r.mensaje, 'success');
    } catch (e) {
      alError(e instanceof Error ? e.message : 'No se pudo aplicar la salida escalonada.');
    } finally {
      setOcupadoAccion(false);
    }
  };

  /** Suma la parte a la posición. Devuelve el motivo si falla, para mostrarlo en la propia tarjeta. */
  const entreParte = async (a: AvisoParteEntrada, acciones: number, precio: number, en: Sitio = 'arriba'): Promise<string | null> => {
    setOcupadoAccion(true);
    try {
      const r = await registrarPosicion({
        origen: 'basico',
        ticker: a.ticker,
        direccion: a.direccion === 'SHORT' ? 'SHORT' : 'LONG',
        precio_entrada: precio,
        cantidad: acciones,
        promediar_pos_id: a.id,
        parte_plan: a.parte,
        tenia: a.tenia,
        ficticia: a.ficticia,
        entrada_ts: a.ficticia && datos?.replay_ts_iso ? datos.replay_ts_iso : null,
        permitir_fuera_mercado: true,
      });
      alExito(r.mensaje, 'success', en);
      return null;
    } catch (e) {
      return e instanceof Error ? e.message : 'No se pudo sumar la parte a la posición.';
    } finally {
      setOcupadoAccion(false);
    }
  };

  const motivoLimite = datos?.limite_diario?.alcanzado
    ? (datos.limite_diario.motivos ?? []).join(' · ') || 'no abras más operaciones hoy'
    : null;

  const descartarParte = async (a: AvisoParteEntrada, en: Sitio = 'arriba') => {
    setOcupadoAccion(true);
    try {
      const r = await terminarEntradaApi(a.id);
      alExito(r.mensaje, 'info', en);
    } catch (e) {
      alError(e instanceof Error ? e.message : 'No se pudo terminar la entrada.', en);
    } finally {
      setOcupadoAccion(false);
    }
  };

  const soloBreakeven = async (a: AvisoSalidaEscalonada) => {
    setOcupadoAccion(true);
    try {
      const r = await subirStopSalida(a);
      alExito(r.mensaje, 'success');
    } catch (e) {
      alError(e instanceof Error ? e.message : 'No se pudo subir el Stop.');
    } finally {
      setOcupadoAccion(false);
    }
  };

  const ignorarDesdeAlerta = async (a: AlertaSalidaPos) => {
    setOcupadoAccion(true);
    try {
      const r = await ignorarAlertaPosicion(a.id, {
        nivel: a.nivel_ignorar,
        hasta_ts: a.hasta_ts_ignorar || a.ultima_vela_ts || null,
      });
      alExito(r.mensaje, 'info');
    } catch (e) {
      alError(e instanceof Error ? e.message : 'No se pudo ignorar la alerta.');
    } finally {
      setOcupadoAccion(false);
    }
  };

  const borrarAbiertasSeleccionadas = async () => {
    if (!idsAbVisibles.length || !confirmarBorrarAb) return;
    setOcupadoAccion(true);
    try {
      const r = await eliminarPosicionesAbiertasApi(idsAbVisibles, true);
      setIdsAbSel([]);
      setConfirmarBorrarAb(false);
      alExito(r.mensaje, 'info', 'arriba', r.deshacer);
    } catch (e) {
      alError(e instanceof Error ? e.message : 'No se pudieron borrar las posiciones.');
    } finally {
      setOcupadoAccion(false);
    }
  };

  const unirSeleccionadas = async () => {
    setOcupadoAccion(true);
    try {
      const r = await unirPosicionesApi(idsAbVisibles);
      setIdsAbSel([]);
      setConfirmarUnir(false);
      alExito(r.mensaje, 'success');
    } catch (e) {
      alError(e instanceof Error ? e.message : 'No se pudieron unir las posiciones.');
    } finally {
      setOcupadoAccion(false);
    }
  };

  const deshacerBorrado = async (en: Sitio) => {
    setOcupadoAccion(true);
    try {
      const r = await deshacerBorradoApi();
      alExito(r.mensaje, r.aviso ? 'warning' : 'success', en);
    } catch (e) {
      alError(e instanceof Error ? e.message : 'No se pudo recuperar la posición.', en);
    } finally {
      setOcupadoAccion(false);
    }
  };

  const ejecutarCierreEod = async () => {
    if (!confirmarEod) return;
    setOcupadoAccion(true);
    try {
      const r = await cerrarMasivoEodApi({
        motivo_cierre: motivoEod,
        nota: notaEod,
        confirmar: true,
        comision_cierre: comisionEnviada(comisionEod),
        solo_ficticias: datos?.modo_replay ? true : undefined,
      });
      setConfirmarEod(false);
      setNotaEod('');
      alExito(r.mensaje, 'success');
    } catch (e) {
      alError(e instanceof Error ? e.message : 'No se pudo ejecutar el cierre masivo.');
    } finally {
      setOcupadoAccion(false);
    }
  };

  const d = datos?.diario;
  const porPag = Number(tamCerr);
  const sectorCerradas = useSectorEnMenu(d?.filas, (f) => f.fila.Ticker);
  const cerradasVista = useMemo(
    () => vistaDiario(d?.filas ?? [], sectorCerradas.reglas(menuCerradas), sectorCerradas.de),
    [d, menuCerradas, sectorCerradas],
  );
  const detallesEnTabla = useMemo(() => cerradasVista.map((f) => f.detalle).filter((det): det is DetallePosCerrada => Boolean(det)), [cerradasVista]);
  const valorCerrada = useCallback(
    (f: FilaPos, col: string) => (col === COL_SECTOR ? sectorCerradas.de(f.fila.Ticker) : f.fila[col]),
    [sectorCerradas],
  );
  const colsCerradas = useMemo(() => columnasMenu(d?.filas), [d]);
  const totalPag = Math.max(1, Math.ceil(cerradasVista.length / porPag));
  const pagSegura = Math.min(pagCerr, totalPag);
  const filasPag: FilaPos[] = cerradasVista.slice((pagSegura - 1) * porPag, pagSegura * porPag);
  const opcionesPortafolio = d?.opciones_portafolios ?? [];
  // Un portafolio guardado en el filtro que ya no está entre las opciones (cerrado sin operaciones, borrado…) no se ve en el
  // selector, que enseña «Todas las operaciones», pero seguía filtrando y escondía todas: se olvida.
  const portafolioPerdido = Boolean(
    d && portafolioPedido === null && filtros.portafolio && !opcionesPortafolio.some((o) => o.value === filtros.portafolio),
  );
  useEffect(() => {
    if (portafolioPerdido) cambiar({ portafolio: '' });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [portafolioPerdido]);
  const opcionesTickers = useMemo(() => [...new Set([...(d?.opciones_tickers ?? []), ...filtros.tickers])].sort(), [d, filtros.tickers]);
  const cacheCtx = useTickerCache();
  const tickersCacheVivos =
    cacheCtx.enProveedor && cacheCtx.tickers.length > 0 ? cacheCtx.tickers : (datos?.tickers_cache ?? []);

  usePrecargarCache('tab6_diario_tickers', {
    opciones: opcionesTickers,
    disabled: filtros.alcance !== 'Activos específicos' || opcionesTickers.length === 0,
    // Si ya estaban puestos (al recargar), no es un cambio de filtro: sigues en tu página.
    onAplicar: (tks) => {
      if (tks.join() !== filtros.tickers.join()) cambiar({ tickers: tks });
    },
  });

  const detallesAbiertas: DetallePosAbierta[] = useMemo(
    () => (datos?.abiertas ?? []).map((a) => a.detalle).filter((det): det is DetallePosAbierta => Boolean(det)),
    [datos],
  );
  const colsMenuAbiertas = useMemo(
    () =>
      datos?.abiertas.length ? Object.keys(datos.abiertas[0].fila).map((k) => ({ id: k, etiqueta: k, })) : [],
    [datos],
  );
  const sectorAbiertas = useSectorEnMenu(datos?.abiertas, (f) => f.fila.Ticker);
  const valorAbierta = useCallback(
    (f: FilaPos, col: string) => (col === COL_SECTOR ? sectorAbiertas.de(f.fila.Ticker) : f.fila[col]),
    [sectorAbiertas],
  );
  const abiertasVista = useMemo(
    () => vistaDiario(datos?.abiertas ?? [], sectorAbiertas.reglas(menuAbiertas), sectorAbiertas.de),
    [datos, menuAbiertas, sectorAbiertas],
  );
  const idsAbVisibles = useMemo(() => {
    const vis = new Set(abiertasVista.map((a) => a.id));
    return idsAbSel.filter((id) => vis.has(id));
  }, [abiertasVista, idsAbSel]);
  const detallesCerradas: DetallePosCerrada[] = useMemo(
    () => (datos?.diario.filas ?? []).map((f) => f.detalle).filter((det): det is DetallePosCerrada => Boolean(det)),
    [datos],
  );
  const motivosValidos = datos?.motivos_cierre_validos?.length ? datos.motivos_cierre_validos : MOTIVOS_CIERRE_DEFECTO;
  const marcosCondicion = datos?.marcos_condicion?.length ? datos.marcos_condicion : MARCOS_CONDICION;
  // El cierre del día es de las operaciones intradía: en 4h, 1D y 1W no sale.
  const eodDelMarco = MARCOS_INTRADIA.includes(marco) ? datos?.eod : undefined;
  // 🧹 El cierre masivo sale al marcar todas las filas de la tabla (todas las abiertas, sin filtros que escondan alguna).
  const todasMarcadas = Boolean(datos?.abiertas.length) && (datos?.abiertas ?? []).every((a) => !a.id || idsAbSel.includes(a.id));
  const eod = todasMarcadas ? eodDelMarco : undefined;

  // 🔗 Unir las marcadas: solo si son del mismo activo y la misma dirección.
  const marcadasFilas = (datos?.abiertas ?? []).filter((a) => a.id && idsAbVisibles.includes(a.id));
  const mismoActivo = new Set(marcadasFilas.map((a) => `${a.fila['Ticker']}|${a.fila['Dir.']}`)).size === 1;
  const puedeUnir = marcadasFilas.length >= 2 && mismoActivo;
  const unirMarcadas =
    marcadasFilas.length >= 2 ? (
      <Group gap="xs" wrap="wrap">
        <Tooltip
          label={
            puedeUnir
              ? 'Las junta en una sola posición con su precio medio: se queda la que entró primero (con su Stop, su objetivo y sus condiciones) y las demás pasan a ser compras suyas. No se puede deshacer.'
              : 'Solo se pueden unir posiciones del mismo activo y la misma dirección.'
          }
          withArrow
          multiline
          w={300}
        >
          <Button size="xs" variant="light" disabled={!puedeUnir || ocupadoAccion} onClick={() => setConfirmarUnir((v) => !v)}>
            🔗 Unir en una ({marcadasFilas.length})
          </Button>
        </Tooltip>
        {confirmarUnir && puedeUnir ? (
          <>
            <Text size="xs">
              ¿Unir {marcadasFilas.length} posiciones de {String(marcadasFilas[0].fila['Ticker'])} en una, con su precio medio?
            </Text>
            <Button size="xs" loading={ocupadoAccion} onClick={() => void unirSeleccionadas()}>
              ✅ Sí, unir
            </Button>
          </>
        ) : null}
      </Group>
    ) : null;

  // 🗑️ Borrar las abiertas marcadas, con confirmación (debajo del cierre masivo cuando este se ve).
  const borrarSeleccionadas = (
    <Group justify="space-between" align="center" wrap="wrap" gap="sm">
      {idsAbVisibles.length > 0 ? (
        <Checkbox
          size="xs"
          label={`Confirmo borrar ${idsAbVisibles.length} posición(es) abierta(s) seleccionada(s) (sin registrar en el diario)`}
          checked={confirmarBorrarAb}
          onChange={(e) => setConfirmarBorrarAb(e.currentTarget.checked)}
        />
      ) : (
        <Text size="xs" c="dimmed">
          Marca una o varias filas en la tabla superior para borrarlas (sin registrar en el diario)
          {eodDelMarco ? '; márcalas todas para cerrarlas de una vez (Flat EOD)' : ''}.
        </Text>
      )}
      <Group gap="xs" wrap="wrap">
        {unirMarcadas}
        <Button
          size="xs"
          color="red"
          variant="light"
          loading={ocupadoAccion}
          disabled={!idsAbVisibles.length || !confirmarBorrarAb}
          onClick={() => void borrarAbiertasSeleccionadas()}
        >
          🗑️ Borrar posiciones seleccionadas ({idsAbVisibles.length})
        </Button>
      </Group>
    </Group>
  );

  /** Qué se ve en el Diario: debajo de las tarjetas y la curva de cada vista. */
  const selectorTabla = (
    <SegmentedControl
      size="xs"
      style={{ alignSelf: 'flex-start' }}
      aria-label="Qué tabla ver"
      value={verPortafolios || verMovimientos ? tablaDiario : 'operaciones'}
      onChange={(v) => {
        setTablaDiario(v);
        if (v === 'portafolios') setPortafolioPulsado(portafolioVisto);
      }}
      data={[
        { value: 'operaciones', label: 'Operaciones' },
        ...(cerrados.length ? [{ value: 'portafolios', label: 'Portafolios' }] : []),
        { value: 'movimientos', label: 'Depósitos y retiros' },
      ]}
    />
  );

  const aviso = feedback ? (
    <Alert
      color={COLOR_FEEDBACK[feedback.nivel]}
      variant="light"
      title={feedback.titulo}
      withCloseButton
      closeButtonLabel="Cerrar aviso"
      onClose={() => setFeedback(null)}
    >
      {feedback.mensaje}
      {feedback.datos ? <Text size="sm">{feedback.datos}</Text> : null}
      {feedback.deshacer ? (
        <Button size="compact-xs" variant="default" ml="xs" loading={ocupadoAccion} onClick={() => void deshacerBorrado(feedback.en)}>
          ↩️ Deshacer
        </Button>
      ) : null}
    </Alert>
  ) : null;
  const avisoGestion = feedback?.en === 'gestion' ? aviso : null;
  const portafoliosCerrados =
    datos && d ? (
      <PortafoliosCerrados
        filas={d.portafolios_cerrados ?? []}
        elegido={verPortafolios ? portafolioVisto : ''}
        gestionActiva={Boolean(datos.gestion_riesgo_activa)}
        sinTitulo={verPortafolios}
        onElegir={setPortafolioPulsado}
      />
    ) : null;

  return (
    <Stack gap="sm">
      <Group justify="space-between" align="center">
        <Title order={4}>💼 Posiciones Activas y Diario de Operaciones</Title>
        {cargando ? <Loader size="xs" /> : null}
      </Group>

      {avisoGestion ? null : aviso}

      {error ? (
        <Alert color="red" variant="light" title="No se pudo cargar">
          {error}
        </Alert>
      ) : null}

      {datos ? (
        <>
          {datos.modo_replay ? (
            datos.replay_operaciones_ficticias ? (
              <Alert color="violet" variant="light" py={8}>
                ⏪ <b>Modo Replay + 🧪 Backtesting activo</b>
                {datos.replay_ts_iso ? ` (${datos.replay_ts_iso.replace('T', ' ').slice(0, 16)} NY)` : ''} — Tus posiciones
                reales permanecen protegidas con los últimos precios descargados. Las posiciones marcadas como <b>🧪 Ficticia</b>{' '}
                se abren, evalúan paso a paso y cierran usando las velas del Replay.
              </Alert>
            ) : (
              <Alert color="blue" variant="light" py={8}>
                ⏪ <b>Modo Replay activo</b> — Tus posiciones reales se muestran con los últimos precios descargados (sin
                mezclarse con las velas históricas del Replay). El auto-refresco y las notificaciones <code>ntfy</code>{' '}
                permanecen en pausa hasta volver a <b>⏹️ Vivo</b>.
              </Alert>
            )
          ) : null}

          {datos.titulo_alertas ? (
            <Stack gap="sm">
              <Title order={5}>{datos.titulo_alertas}</Title>
              {datos.alertas.map((a) => (
                <TarjetaAlertaSalida
                  key={a.id}
                  alerta={a}
                  ocupado={ocupadoAccion}
                  onCerrar={(al, px) => void cerrarDesdeAlerta(al, px)}
                  onIgnorar={(al) => void ignorarDesdeAlerta(al)}
                />
              ))}
              <Divider my={2} />
            </Stack>
          ) : null}

          {/* Entradas y salidas por partes: solo con 💼 Gestión de Riesgo activada, como en el Radar. */}
          {datos.gestion_riesgo_activa && datos.avisos_parte?.length ? (
            <Stack gap="sm">
              <Title order={5}>🪜 Entrada escalonada: toca la siguiente parte</Title>
              {datos.avisos_parte.map((a) => (
                <TarjetaParteEntrada
                  key={`${a.id}-${a.parte}`}
                  aviso={a}
                  ocupado={ocupadoAccion}
                  limiteDiario={motivoLimite}
                  onEntre={entreParte}
                  onDescartar={(av) => void descartarParte(av)}
                />
              ))}
              <Divider my={2} />
            </Stack>
          ) : null}

          {datos.gestion_riesgo_activa && datos.avisos_salida?.length ? (
            <Stack gap="sm">
              <Title order={5}>🏁 Salida: siguiente paso</Title>
              {datos.avisos_salida.map((a) => (
                <TarjetaSalidaEscalonada
                  key={a.id}
                  aviso={a}
                  ocupado={ocupadoAccion}
                  onVenderYBreakeven={(av, px, acc) => void venderParteYBreakeven(av, px, acc)}
                  onSoloBreakeven={(av) => void soloBreakeven(av)}
                />
              ))}
              <Divider my={2} />
            </Stack>
          ) : null}

          <SimpleGrid cols={{ base: 2, md: datos.caida_mercado ? 5 : 4 }}>
            {datos.kpis.map((m) => (
              <Metrica key={m.titulo} m={m} />
            ))}
            {datos.caida_mercado ? <TarjetaCaida c={datos.caida_mercado} /> : null}
          </SimpleGrid>
          {datos.caida_mercado?.parecidas.map((g) => (
            <Text key={g.tickers.join()} size="xs" c="yellow">
              🔗 {g.tickers.join(', ')} se mueven muy parecido: juntas son el {g.peso.toFixed(0)} % de lo que tienes abierto, casi
              una sola apuesta.
            </Text>
          ))}

          <Group justify="space-between" align="center" gap="xs">
            <Group gap={6} align="center">
            <Title order={5}>📌 Posiciones Abiertas</Title>
              <Tooltip label="Registrar nueva posición (real o ficticia)" withArrow>
                <ActionIcon variant="light" size="sm" aria-label="Registrar nueva posición" onClick={() => setNuevaAbierta(true)}>
                  +
                </ActionIcon>
              </Tooltip>
            </Group>
            {/* Mientras el aviso del borrado está a la vista, el botón va en él. */}
            {datos.borrado_deshacer && !feedback?.deshacer ? (
              <Button size="compact-xs" variant="subtle" color="gray" loading={ocupadoAccion} onClick={() => void deshacerBorrado('arriba')}>
                ↩️ Deshacer borrado: {datos.borrado_deshacer}
              </Button>
            ) : null}
          </Group>
          {datos.abiertas.length ? (
            <Stack gap="sm">
              <MenuTabla
                tablaKey="pos_abiertas"
                columnas={sectorAbiertas.columnas(colsMenuAbiertas)}
                filas={datos.abiertas}
                obtenerValor={valorAbierta}
                estado={menuAbiertas}
                onChange={setMenuAbiertas}
                tickersCacheFallback={datos.tickers_cache}
              />
              {abiertasVista.length ? (
                <TablaPos
                  filas={abiertasVista}
                  ayudas={AYUDAS_ABIERTAS}
                  etiqueta="Posiciones abiertas"
                  seleccionadas={idsAbSel}
                  onCambiarSeleccion={(ids) => {
                    setIdsAbSel(ids);
                    if (!ids.length) setConfirmarBorrarAb(false);
                  }}
                  activa={posGestion || null}
                  onPulsarFila={(id) => {
                    setPosGestion((antes) => (antes === id ? '' : id));
                    if (avisoGestion) setFeedback(null);
                  }}
                />
              ) : (
                <Alert variant="light">Ninguna posición abierta cumple los filtros de columna actuales.</Alert>
              )}
              <BarraGuardarCache
                tickersVisibles={abiertasVista.map((a) => String(a.fila.Ticker ?? '').toUpperCase()).filter(Boolean)}
                tickersCompletos={detallesAbiertas.map((p) => p.ticker)}
                origen="Posiciones abiertas"
                tickersCacheFallback={datos.tickers_cache}
              />

              {/* ⚙️ Gestión de la posición pulsada en la tabla; sin ninguna, solo el aviso de lo último que se hizo. */}
              {posGestion && detallesAbiertas.some((p) => p.id === posGestion) ? (
                <Paper withBorder p="sm" radius="md">
                  <GestionPosicionAbierta
                    detalles={detallesAbiertas}
                    elegida={posGestion}
                    onCambiarElegida={setPosGestion}
                    paramsRiesgo={datos.params_riesgo}
                    diasBolsa={datos.horario_mercado}
                    motivosValidos={motivosValidos}
                    plantillaCondiciones={datos.condiciones_cierre_default}
                    modoReplay={datos.modo_replay}
                    replayTsIso={datos.replay_ts_iso}
                    syncCondToken={syncCondToken}
                    ocupadoParte={ocupadoAccion}
                    limiteDiario={motivoLimite}
                    portafolios={datos.portafolios}
                    aviso={avisoGestion}
                    onElegir={() => avisoGestion && setFeedback(null)}
                    onEntreParte={(av, acciones, precio) => entreParte(av, acciones, precio, 'gestion')}
                    onDescartarParte={(av) => void descartarParte(av, 'gestion')}
                    onExito={(msg, deshacer) => alExito(msg, deshacer ? 'info' : 'success', 'gestion', deshacer)}
                    onError={(msg) => alError(msg, 'gestion')}
                  />
                </Paper>
                ) : (
                (avisoGestion ?? (
                  <Text size="xs" c="dimmed">
                    ⚙️ Pulsa una posición de la tabla para cerrarla, ajustar sus niveles o moverle el Stop; vuelve a pulsarla para ocultarlo.
                  </Text>
                ))
                )}

              {/* Sin el cierre masivo a la vista, el borrado va aquí; con él, debajo. */}
              {eod ? null : borrarSeleccionadas}

              {/* Aviso entre 15:45 y 16:00 NY */}
              {datos.aviso_eod ? (
                <Alert color="orange" variant="light">
                  {renderAyuda(datos.aviso_eod)}
                </Alert>
              ) : null}

              {/* Cierre masivo / Flat EOD */}
              {eod ? (
                <Paper withBorder p="sm" radius="md">
                  <Stack gap="xs">
                    <Text fw={700} size="sm">
                      {eod.solo_ficticias_replay
                        ? `🧹 Cierre masivo de ficticias / Replay (${eod.n_cerrables}/${eod.n_total} ficticias abiertas · PnL est. ${eod.pnl_estimado_txt})`
                        : `🧹 Cierre masivo / Flat EOD (${eod.n_cerrables}/${eod.n_total} abiertas · PnL est. ${eod.pnl_estimado_txt})`}
                    </Text>
                    <Text size="xs" c="dimmed">
                      {eod.solo_ficticias_replay
                        ? ( 'En Modo Replay, este cierre masivo solo cierra tus posiciones 🧪 Ficticias al precio y hora de la vela del Replay, sin tocar posiciones reales.'
                      )
                        : (
                        <>
                          Cierra todas las posiciones abiertas con cotización vigente usando su <b>precio actual de mercado</b> y las registra automáticamente en el Diario.
                          {eod.n_portafolio ? ` No toca las ${eod.n_portafolio} de tus 💾 portafolios guardados.` : ''}
                        </>
                      )}
                    </Text>
                    {eod.sin_precio.length > 0 ? (
                      <Alert color="orange" variant="light" py={6}>
                        ⚠️ Sin cotización actual para <b>{eod.sin_precio.join(', ')}</b>: esas posiciones se omitirán del cierre masivo.
                      </Alert>
                    ) : null}
                    <SimpleGrid cols={{ base: 1, sm: 2 }} spacing="xs">
                      <Select
                        size="xs"
                        label="Motivo de cierre masivo"
                        data={motivosValidos}
                        value={motivoEod}
                        onChange={(v) => v && setMotivoEod(v)}
                        allowDeselect={false}
                      />
                      <TextInput
                        size="xs"
                        label="Nota adicional (opcional)"
                        placeholder="Ej: Flat EOD antes de las 16:00 NY"
                        value={notaEod}
                        onChange={(e) => setNotaEod(e.currentTarget.value)}
                      />
                      <CampoComision
                        valor={comisionEod}
                        onChange={setComisionEod}
                        ayuda="Lo que te cobra el bróker por cada venta: se resta de cada posición que se cierra, además de su comisión de entrada."
                      />
                    </SimpleGrid>
                    {eod.n_cerrables > 0 ? (
                      <Checkbox
                        size="xs"
                        label={`Confirmo cerrar ${eod.n_cerrables} posición(es) abierta(s)${
                          eod.solo_ficticias_replay
                            ? ' ficticia(s) al precio del Replay'
                            : eod.n_ficticias > 0
                              ? ` (incluye ${eod.n_ficticias} 🧪 ficticia(s))`
                              : ' a precio de mercado actual'
                        } (PnL est. ${eod.pnl_estimado_txt})`}
                        checked={confirmarEod}
                        onChange={(e) => setConfirmarEod(e.currentTarget.checked)}
                      />
                    ) : null}
                    <Button
                      size="xs"
                      loading={ocupadoAccion}
                      disabled={eod.n_cerrables === 0 || !confirmarEod}
                      onClick={() => void ejecutarCierreEod()}
                    >
                      {eod.solo_ficticias_replay
                        ? `🧹 Cerrar ficticias abiertas (${eod.n_cerrables})`
                        : `🧹 Cerrar todas las abiertas (${eod.n_cerrables})`}
                    </Button>
                  </Stack>
                </Paper>
              ) : null}
              {eod ? borrarSeleccionadas : null}
            </Stack>
          ) : (
            <>
              {/* Al cerrar la última, la gestión desaparece y su aviso se queda en su sitio. */}
              {avisoGestion}
              <Alert variant="light">
                No tienes posiciones abiertas en este momento. Puedes registrar una con el «+» junto al título, desde una señal del radar o de forma manual.
              </Alert>
            </>
          )}

          <Divider my="xs" />

          {/* Registrar nueva posición (real o ficticia) */}
          <Modal
            opened={nuevaAbierta}
            onClose={() => setNuevaAbierta(false)}
            title={<Text fw={700}>➕ Registrar Nueva Posición</Text>}
            size="min(1400px, 92vw)"
          >
          <RegistrarPosicion
            abiertas={detallesAbiertas}
            tickersRadar={datos.tickers_radar ?? []}
            tickersCache={tickersCacheVivos}
            paramsRiesgo={datos.params_riesgo}
            condDefault={datos.condiciones_cierre_default}
            horarioMercado={datos.horario_mercado}
            limiteDiario={datos.limite_diario}
            marcosCondicion={marcosCondicion}
            modoReplay={datos.modo_replay}
            replayOperacionesFicticias={datos.replay_operaciones_ficticias}
            replayTsIso={datos.replay_ts_iso}
            syncCondToken={syncCondToken}
            marcoGlobal={datos.marco}
            version={lecturas}
            portafolios={datos.portafolios}
              enPopUp
            onExito={(msg) => alExito(msg, 'success')}
            onRegistrada={({ titulo, mensaje, datos: resumen }) => {
              // ✅ Registrada: se cierra el pop-up y el aviso sale arriba, en la sección.
              setNuevaAbierta(false);
              alExito(mensaje, 'success');
              setFeedback({ nivel: 'success', mensaje, en: 'arriba', titulo, datos: resumen || undefined });
            }}
            onError={alError}
          />
          </Modal>
          <Group gap="sm">
            <Title order={5}>📒 Diario de Operaciones Cerradas y Ganancia Neta</Title>
            {d?.n_filtradas && !datos.modo_replay ? <BotonIA peticion={{ tipo: 'diario' }} texto="🤖 Revisar con IA" /> : null}
          </Group>
          {d ? (
            <>
              {/* En «Portafolios», las del elegido aunque no tuviera operaciones (a cero); en «Operaciones», si hay operaciones.
                  En «Depósitos y retiros», nada de operaciones: sus tarjetas y su curva van con su tabla. */}
              {!verMovimientos && (verPortafolios || d.n_filtradas) ? (
                <>
                  {d.capital?.pendiente ? (
                    <PreguntaCapital pendiente={d.capital.pendiente} onExito={(msg) => alExito(msg, 'success')} onError={alError} />
                  ) : null}
                  <SimpleGrid cols={{ base: 2, md: 3 }}>
                    {d.metricas.map((m) => (
                      <Metrica key={m.titulo} m={m} />
                    ))}
                  </SimpleGrid>
                  <AnalisisDiario est={d.estadisticas} capital={d.capital} />
                  {d.curva.length > 1 ? (
                    <CurvaGanancia
                      puntos={d.curva}
                      parcial={d.capital?.parcial}
                      conSpy
                      delPortafolio={Boolean(pedidos.portafolio && pedidos.portafolio !== 'ninguno')}
                    />
                  ) : (
                    <Text size="sm" c="dimmed">
                      «{nombreVisto}» no tuvo operaciones: no hay curva que dibujar.
                    </Text>
                  )}
                </>
              ) : null}
              {verMovimientos ? null : selectorTabla}
              {/* 💵 Lo que metiste, sacaste o corregiste: es de la cuenta, no de un portafolio. */}
              {verMovimientos ? <MovimientosDiario enVista desactivado={Boolean(datos?.modo_replay)} selector={selectorTabla} /> : null}
              {/* Debajo de la curva, junto a las tablas; también mandan en las tarjetas y la curva de encima. */}
              {verPortafolios || verMovimientos ? null : d.total === 0 ? (
            <Text size="sm" c="dimmed">
              Aún no tienes operaciones cerradas. Cuando cierres posiciones abiertas, aquí se calcularán tu Ganancia Neta (ganancias menos pérdidas), Win
              Rate, R neto, Profit Factor y rendimiento por Setup.
            </Text>
          ) : (
            <>
              {/* Los filtros se recuerdan entre visitas: avisar si esconden operaciones para que no parezca que faltan. */}
              {d.n_filtradas < d.total ? (
                <Alert color="yellow" variant="light" py={6}>
                  <Group justify="space-between" align="center" gap="xs">
                    <Text size="sm">
                      🔎 Tus filtros ocultan <b>{d.total - d.n_filtradas}</b> de {d.total} operaciones cerradas.
                    </Text>
                    <Button size="compact-xs" variant="light" color="yellow" onClick={() => cambiar(FILTROS_DIARIO_DEFECTO)}>
                      Mostrar todas
                    </Button>
                  </Group>
                </Alert>
              ) : null}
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
                <Select
                  label="Activos:"
                  data={[...ALCANCES_DIARIO]}
                  value={filtros.alcance}
                  onChange={(v) => v && cambiar({ alcance: v })}
                  allowDeselect={false}
                  w={260}
                />
                {filtros.alcance === 'Solo favoritos' ? (
                  <MultiSelect
                    label="⭐ Tus favoritos:"
                    data={d.favoritos}
                    value={d.favoritos}
                    disabled
                    placeholder={d.favoritos.length ? undefined : 'No tienes favoritos: se ven todos'}
                    w={300}
                  />
                ) : null}
                {filtros.alcance === POR_SECTOR ? (
                  <MultiSelect
                    label="Sectores (vacío = todos):"
                    data={[...new Set([...(d.opciones_sectores ?? []), ...filtros.sectores])]}
                    value={filtros.sectores}
                    onChange={(v) => cambiar({ sectores: v })}
                    clearable
                    w={300}
                  />
                ) : null}
                {filtros.alcance === 'Activos específicos' ? (
                  <Group gap={6} align="flex-end" wrap="nowrap">
                    <MultiSelect
                      label="Tickers (vacío = todos):"
                      data={opcionesTickers}
                      value={filtros.tickers}
                      onChange={(v) => cambiar({ tickers: v })}
                      searchable
                      clearable
                      w={300}
                    />
                    <BotonCargarCache
                      opciones={opcionesTickers}
                      tickersFallback={datos.tickers_cache}
                      onCargar={(tks) => cambiar({ tickers: tks })}
                      ariaLabel="Cargar tickers del diario desde caché"
                    />
                  </Group>
                ) : null}
                <MultiSelect
                  label="Motivo de cierre (vacío = todos):"
                  data={d.opciones_motivos}
                  value={filtros.motivos}
                  onChange={(v) => cambiar({ motivos: v })}
                  clearable
                  w={300}
                />
                {/* Solo si sirve para separar algo: con todas las operaciones de la misma clase no hay qué elegir. */}
                {opcionesPortafolio.length > 1 ? (
                  <Select
                    label="Portafolio:"
                    data={[{ value: '', label: 'Todas las operaciones' }, ...opcionesPortafolio]}
                    value={opcionesPortafolio.some((o) => o.value === filtros.portafolio) ? filtros.portafolio : ''}
                    onChange={(v) => cambiar({ portafolio: v ?? '' })}
                    allowDeselect={false}
                    w={260}
                  />
                ) : null}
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
                  No hay operaciones cerradas que coincidan con el filtro (<b>{d.rango_txt}</b>). Ajusta fechas, activos o motivo.
                </Alert>
              ) : null}
                </>
              )}
              {verPortafolios ? portafoliosCerrados : null}
              {d.n_filtradas ? (
                <>
                  {/* Se esconde sin quitarla: no se pierde la página ni lo que estés editando. */}
                  <Stack gap="sm" display={verPortafolios || verMovimientos ? 'none' : undefined}>
                  <MenuTabla
                    tablaKey="pos_cerradas"
                    columnas={sectorCerradas.columnas(colsCerradas)}
                    filas={d.filas}
                    obtenerValor={valorCerrada}
                    estado={menuCerradas}
                    onChange={(m) => {
                      setMenuCerradas(m);
                      setPagCerr(1);
                    }}
                    tickersCacheFallback={datos.tickers_cache}
                  />
                  {filasPag.length ? (
                    <TablaPos filas={filasPag} ayudas={AYUDAS_CERRADAS}
                        ocultas={SOLO_EN_EL_MENU} etiqueta="Operaciones cerradas"
                        seleccionadas={cerradasMarcadas}
                        onCambiarSeleccion={setCerradasMarcadas}
                        activa={cerradaElegida}
                        onPulsarFila={(id) => setCerradaElegida((antes) => (antes === id ? null : id))} />
                  ) : (
                    <Alert variant="light">Ninguna operación cerrada cumple los filtros de columna actuales.</Alert>
                  )}
                    {/* Caché y paginación en la misma línea. */}
                    <Group justify="space-between" align="center" gap="sm" wrap="wrap">
                      <div style={{ flex: '1 1 320px', minWidth: 0 }}>
                  <BarraGuardarCache
                    tickersVisibles={filasPag.map((f) => String(f.fila.Ticker ?? '').toUpperCase()).filter(Boolean)}
                    tickersCompletos={d.filas.map((f) => String(f.fila.Ticker ?? '').toUpperCase()).filter(Boolean)}
                    origen="Diario de operaciones"
                    tickersCacheFallback={datos.tickers_cache}
                  />
                      </div>
                    <Group gap="xs">
                      <Text size="xs" c="dimmed">
                        {cerradasVista.length < d.filas.length ? `${cerradasVista.length} de ` : ''}
                        {d.filas.length} operaciones
                      </Text>
                      {totalPag > 1 ? <Pagination size="sm" total={totalPag} value={pagSegura} onChange={setPagCerr} /> : null}
                      <Select
                        size="xs"
                        w={80}
                        data={TAMANOS_CERRADAS}
                        value={tamCerr}
                        onChange={(v) => {
                          const nuevo = v ?? '10';
                          setTamCerr(nuevo);
                          setPagCerr(1);
                          try {
                            window.localStorage.setItem(CLAVE_TAM_CERRADAS, nuevo);
                          } catch {
                            // Ignorado.
                          }
                        }}
                        aria-label="Operaciones por página"
                        allowDeselect={false}
                      />
                    </Group>
                  </Group>
                    {!cerradaElegida && !cerradasMarcadas.length ? (
                      <Text size="xs" c="dimmed">
                        ✏️ Pulsa una operación de la tabla para corregirla o borrarla; vuelve a pulsarla para ocultarlo. Marca una o varias con su
                        casilla para cambiarles el motivo o la nota, o borrarlas, a la vez.
                      </Text>
                    ) : null}
                    <DiarioEdicion
                      detalles={detallesCerradas}
                      enTabla={detallesEnTabla}
                      capitalCuenta={datos.params_riesgo?.capital}
                      motivosValidos={motivosValidos}
                      elegida={cerradaElegida}
                      onCambiarElegida={setCerradaElegida}
                      marcadas={cerradasMarcadas}
                      onCambiarMarcadas={setCerradasMarcadas}
                      onExito={(msg) => alExito(msg, 'success')}
                    />
                  {d.setups.length ? (
                    <>
                      <Text fw={700} size="sm">
                        Resumen por Setup
                      </Text>
                      <TablaPos filas={d.setups} ayudas={AYUDAS_SETUPS} etiqueta="Resumen por Setup del diario" />
                    </>
                  ) : null}
                  </Stack>
                </>
              ) : null}
            </>
          ) : null}
        </>
      ) : null}
    </Stack>
  );
}
