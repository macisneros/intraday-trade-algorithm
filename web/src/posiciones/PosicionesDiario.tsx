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
  Select,
  SimpleGrid,
  Stack,
  Table,
  Text,
  TextInput,
  Title,
  Tooltip,
} from '@mantine/core';
import {
  cerrarMasivoEodApi,
  cerrarPosicionApi,
  rellenarCapitalApi,
  consultaDiario,
  eliminarPosicionesAbiertasApi,
  ignorarAlertaPosicion,
  moverSlBreakevenApi,
  aplicarTrailingSlApi,
  obtenerVistaPosiciones,
  terminarEntradaApi,
  registrarPosicion,
} from '../api/cliente';
import { avisarPosicionesCambiadas, EVENTO_POSICIONES_CAMBIADAS } from '../basico/recargaSenales';
import type {
  AlertaSalidaPos,
  AvisoParteEntrada,
  AvisoSalidaEscalonada,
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
import { BarraGuardarCache, BotonCargarCache } from '../cache/TickerCache';
import { usePrecargarCache, useTickerCache } from '../cache/useTickerCache';
import { renderAyuda } from '../radar/AyudaMarkdown';
import { MenuTabla } from '../tablas/MenuTabla';
import { POR_SECTOR } from '../sectores/sectores';
import { COL_SECTOR, useSectorEnMenu } from '../sectores/useSectorEnMenu';
import { aplicarFiltrosYOrden } from '../tablas/motorFiltros';
import { useEstadoMenuTabla } from '../tablas/useEstadoMenuTabla';
import { AnalisisDiario } from './AnalisisDiario';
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
import { usePagina } from '../util/usePagina';

const CLAVE_PREFS = 'warren.posiciones';
const CLAVE_TAM_CERRADAS = 'warren.pag.diario_cerradas';
const TAMANOS_CERRADAS = ['5', '10', '25', '50'];
const REFRESCO_MS = 60_000;

function leerTamanoCerradas(): string {
  try {
    const v = window.localStorage.getItem(CLAVE_TAM_CERRADAS);
    if (v && TAMANOS_CERRADAS.includes(v)) return v;
  } catch {
    // Ignorado.
  }
  return '10';
}
const COLOR_ALERTA = { error: 'red', success: 'teal', warning: 'orange' } as const;
const COLOR_FEEDBACK = { success: 'teal', info: 'blue', warning: 'orange', error: 'red' } as const;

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
  const accTxt = Number(acciones.toFixed(4)).toString();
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
          <NumberInput
            size="xs"
            label="Acciones que cierras"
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
            value={precioCampo}
            onChange={setPrecio}
          />
          <Button
            size="xs"
            loading={ocupado}
            disabled={precio <= 0}
            onClick={() => onCerrar(alerta, precio)}
          >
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

/** Ya se filtran arriba del Diario (periodo, ticker, tipo, sector y motivo), que además cambia tarjetas, curva y CSV. */
const FILTROS_DE_ARRIBA = ['Salida NY', 'Ticker', 'Tipo', COL_SECTOR, 'Motivo'];

const columnasMenu = (filas: { fila: Record<string, unknown> }[] | undefined) =>
  Object.keys(filas?.[0]?.fila ?? {}).map((c) => ({ id: c, etiqueta: c }));

/** Tabla con celdas ya formateadas por la API y sus colores, con selección múltiple opcional (el orden va por su menú). */
function TablaPos({
  filas,
  ayudas = {},
  etiqueta,
  seleccionadas,
  onCambiarSeleccion,
}: {
  filas: { fila: Record<string, unknown>; estilos: Record<string, string>; id?: string }[];
  ayudas?: Record<string, string>;
  etiqueta: string;
  seleccionadas?: string[];
  onCambiarSeleccion?: (ids: string[]) => void;
}) {
  const columnas = filas.length ? Object.keys(filas[0].fila) : [];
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
                  onChange={(e) => onCambiarSeleccion?.(e.currentTarget.checked ? idsVista : [])}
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
              <Table.Tr key={idFila ?? i}>
                {seleccionable ? (
                  <Table.Td>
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

/** Curva del Diario: capital de la cuenta o ganancia neta acumulada (verde si se ganó operando, roja si no). */
export function CurvaGanancia({ puntos, parcial = false }: { puntos: VistaPosiciones['diario']['curva']; parcial?: boolean }) {
  if (puntos.length < 2) return null;
  const W = 900;
  const H = 220;
  const pad = { l: 64, r: 12, t: 12, b: 28 };
  // 💰 Si cada cierre guarda su capital, la curva va en capital y parte del que tenías; si no, desde $0.
  const enCapital = puntos.every((p) => p.capital != null);
  const ys = puntos.map((p) => (enCapital ? (p.capital as number) : p.acumulado));
  const base = enCapital ? ys[0] : 0;
  const yMin = Math.min(base, ...ys);
  const yMax = Math.max(base, ...ys);
  const rango = yMax - yMin || 1;
  const x = (i: number) => pad.l + (i * (W - pad.l - pad.r)) / (puntos.length - 1);
  const y = (v: number) => pad.t + ((yMax - v) * (H - pad.t - pad.b)) / rango;
  // El color lo da lo ganado operando (lo que metas o saques de la cuenta no cuenta).
  const positivo = puntos[puntos.length - 1].acumulado >= 0;
  const color = positivo ? '#00c853' : '#ff1744';
  const linea = ys.map((v, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(' ');
  const area = `${linea} L${x(puntos.length - 1).toFixed(1)},${y(base).toFixed(1)} L${x(0).toFixed(1)},${y(base).toFixed(1)} Z`;
  const fmt = (v: number) => `${v < 0 ? '-' : ''}$${Math.abs(v).toLocaleString('en-US', { maximumFractionDigits: 0 })}`;
  const usd2 = (v: number) =>
    `${v < 0 ? '-' : ''}$${Math.abs(v).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  const radioHover = Math.max(4, Math.min(18, (x(1) - x(0)) / 2));
  return (
    <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label={enCapital ? 'Capital de la cuenta' : 'Ganancia neta acumulada'}>
      <line x1={pad.l} x2={W - pad.r} y1={y(base)} y2={y(base)} stroke="rgba(160,170,185,0.5)" strokeDasharray="3 4" />
      <text x={pad.l - 6} y={y(yMax) + 4} textAnchor="end" fontSize="11" fill="#9aa0a6">
        {fmt(yMax)}
      </text>
      <text x={pad.l - 6} y={y(yMin) + 4} textAnchor="end" fontSize="11" fill="#9aa0a6">
        {fmt(yMin)}
      </text>
      <path d={area} fill={positivo ? 'rgba(0,200,83,0.14)' : 'rgba(255,23,68,0.14)'} />
      <path d={linea} fill="none" stroke={color} strokeWidth={2.4} />
      {puntos.map((p, i) => (
        <Tooltip
          key={i}
          multiline
          withArrow
          events={{ hover: true, focus: true, touch: true }}
          label={
            <>
              <Text size="sm" fw={700}>
                {enCapital ? `${parcial && i > 0 ? 'Capital solo con estas operaciones' : 'Capital'}: ${usd2(ys[i])}` : `Acumulado: ${p.acumulado < 0 ? '' : '+'}${usd2(p.acumulado)}`}
              </Text>
              {enCapital && i > 0 ? (
                <Text size="xs">{`Ganado hasta aquí: ${p.acumulado < 0 ? '' : '+'}${usd2(p.acumulado)}${p.acumulado_pct ? ` (${p.acumulado_pct} de la cuenta)` : ''}`}</Text>
              ) : null}
              {p.detalle.split(' · ').map((l) => (
                <Text key={l} size="xs">
                  {l}
                </Text>
              ))}
            </>
          }
        >
          <g style={{ cursor: 'pointer' }} data-testid="punto-curva">
            {/* Zona amplia e invisible: no hace falta acertar justo en el punto. */}
            <circle cx={x(i)} cy={y(ys[i])} r={radioHover} fill="transparent" />
            <circle cx={x(i)} cy={y(ys[i])} r={4} fill={color} />
          </g>
        </Tooltip>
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
  const { autoRefresh } = useMarcoGlobal();
  const [filtros, setFiltros] = useState<FiltrosDiario>(filtrosIniciales);
  const [datos, setDatos] = useState<VistaPosiciones | null>(null);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<{ nivel: 'success' | 'info' | 'warning' | 'error'; mensaje: string } | null>(null);
  const [ocupadoAccion, setOcupadoAccion] = useState(false);

  // Selección para borrar abiertas en lote
  const [idsAbSel, setIdsAbSel] = useState<string[]>([]);
  const [confirmarBorrarAb, setConfirmarBorrarAb] = useState(false);
  const [menuAbiertas, setMenuAbiertas] = useEstadoMenuTabla('pos_abiertas');
  const [menuCerradas, setMenuCerradas] = useEstadoMenuTabla('pos_cerradas');

  // Estado Flat EOD
  const [motivoEod, setMotivoEod] = useState('Cierre EOD');
  const [notaEod, setNotaEod] = useState('');
  const [confirmarEod, setConfirmarEod] = useState(false);

  const [pagCerr, setPagCerr] = usePagina('diario_cerradas');
  const [tamCerr, setTamCerr] = useState(leerTamanoCerradas);
  const [syncCondToken, setSyncCondToken] = useState(0);
  const abortRef = useRef<AbortController | null>(null);
  // Petición en curso: una recarga automática no la corta (en Replay, un instante nuevo tarda unos segundos).
  const enCursoRef = useRef(false);
  const pendienteSyncCondRef = useRef(false);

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
      if (silencioso && enCursoRef.current) return;
      abortRef.current?.abort();
      const ctrl = new AbortController();
      abortRef.current = ctrl;
      enCursoRef.current = true;
      if (!silencioso) setCargando(true);
      try {
        const r = await obtenerVistaPosiciones(filtros, ctrl.signal);
        if (!ctrl.signal.aborted) {
          setDatos(r);
          setError(null);
          if (pendienteSyncCondRef.current) {
            pendienteSyncCondRef.current = false;
            setSyncCondToken((t) => t + 1);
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
    [filtros],
  );

  useEffect(() => {
    void cargar();
    return () => {
      abortRef.current?.abort();
    };
  }, [cargar]);
  useEffect(() => {
    if (!autoRefresh) return;
    const id = window.setInterval(() => void cargar(true), REFRESCO_MS);
    return () => window.clearInterval(id);
  }, [cargar, autoRefresh]);
  useEventosWs({
    onCuadroActualizado: () => {
      if (autoRefresh) void cargar(true);
    },
  });
  // Posición registrada o cambiada desde otra pestaña: al día sin esperar al auto-refresco.
  useEffect(() => {
    const onPosiciones = () => void cargar(true);
    window.addEventListener(EVENTO_POSICIONES_CAMBIADAS, onPosiciones);
    return () => window.removeEventListener(EVENTO_POSICIONES_CAMBIADAS, onPosiciones);
  }, [cargar]);
  useEffect(() => {
    if (!versionAjustes) return;
    pendienteSyncCondRef.current = true;
    void cargar(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [versionAjustes]);

  const alExito = (mensaje: string, nivel: 'success' | 'info' | 'warning' = 'success') => {
    setFeedback({ nivel, mensaje });
    window.dispatchEvent(new CustomEvent('warren:config-actualizada'));
    avisarPosicionesCambiadas();
    void cargar(true);
  };

  const alError = (mensaje: string) => {
    setFeedback({ nivel: 'error', mensaje });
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
  const entreParte = async (a: AvisoParteEntrada, acciones: number, precio: number): Promise<string | null> => {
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
        ficticia: a.ficticia,
        entrada_ts: a.ficticia && datos?.replay_ts_iso ? datos.replay_ts_iso : null,
        permitir_fuera_mercado: true,
      });
      alExito(r.mensaje, 'success');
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

  const descartarParte = async (a: AvisoParteEntrada) => {
    setOcupadoAccion(true);
    try {
      const r = await terminarEntradaApi(a.id);
      alExito(r.mensaje, 'info');
    } catch (e) {
      alError(e instanceof Error ? e.message : 'No se pudo terminar la entrada.');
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
        hasta_ts: a.ultima_vela_ts || null,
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
      alExito(r.mensaje, 'info');
    } catch (e) {
      alError(e instanceof Error ? e.message : 'No se pudieron borrar las posiciones.');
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
  const valorCerrada = useCallback(
    (f: FilaPos, col: string) => (col === COL_SECTOR ? sectorCerradas.de(f.fila.Ticker) : f.fila[col]),
    [sectorCerradas],
  );
  const colsCerradas = useMemo(() => columnasMenu(d?.filas), [d]);
  const totalPag = Math.max(1, Math.ceil(cerradasVista.length / porPag));
  const pagSegura = Math.min(pagCerr, totalPag);
  const filasPag: FilaPos[] = cerradasVista.slice((pagSegura - 1) * porPag, pagSegura * porPag);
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
    () => (datos?.abiertas.length ? Object.keys(datos.abiertas[0].fila).map((k) => ({ id: k, etiqueta: k })) : []),
    [datos],
  );
  const sectorAbiertas = useSectorEnMenu(datos?.abiertas, (f) => f.fila.Ticker);
  const valorAbierta = useCallback(
    (f: FilaPos, col: string) => (col === COL_SECTOR ? sectorAbiertas.de(f.fila.Ticker) : f.fila[col]),
    [sectorAbiertas],
  );
  const abiertasVista = useMemo(
    () => aplicarFiltrosYOrden(datos?.abiertas ?? [], sectorAbiertas.reglas(menuAbiertas), valorAbierta),
    [datos, menuAbiertas, sectorAbiertas, valorAbierta],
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
  const eod = datos?.eod;

  return (
    <Stack gap="sm">
      <Group justify="space-between" align="center">
        <Title order={4}>💼 Posiciones Activas y Diario de Operaciones</Title>
        {cargando ? <Loader size="xs" /> : null}
      </Group>

      {feedback ? (
        <Alert
          color={COLOR_FEEDBACK[feedback.nivel]}
          variant="light"
          withCloseButton
          onClose={() => setFeedback(null)}
        >
          {feedback.mensaje}
        </Alert>
      ) : null}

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
              <Title order={5}>🏁 Salida escalonada: siguiente paso</Title>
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

          <SimpleGrid cols={{ base: 2, md: 4 }}>
            {datos.kpis.map((m) => (
              <Metrica key={m.titulo} m={m} />
            ))}
          </SimpleGrid>

          <Title order={5}>📌 Posiciones Abiertas</Title>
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

              {/* Borrar posiciones abiertas seleccionadas con confirmación */}
              <Group justify="space-between" align="center" wrap="wrap" gap="sm">
                {idsAbVisibles.length > 0 ? (
                  <Checkbox
                    size="xs"
                    label={`Confirmo borrar permanentemente ${idsAbVisibles.length} posición(es) abierta(s) seleccionada(s) (sin registrar en el diario)`}
                    checked={confirmarBorrarAb}
                    onChange={(e) => setConfirmarBorrarAb(e.currentTarget.checked)}
                  />
                ) : (
                  <Text size="xs" c="dimmed">
                    Marca una o varias filas en la tabla superior para borrarlas permanentemente (sin registrar en el diario).
                  </Text>
                )}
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
                        ? 'En Modo Replay, este cierre masivo solo cierra tus posiciones 🧪 Ficticias al precio y hora de la vela del Replay, sin tocar posiciones reales.'
                        : <>Cierra todas las posiciones abiertas con cotización vigente usando su <b>precio actual de mercado</b> y las registra automáticamente en el Diario.</>}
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

              <Divider my={2} />

              {/* Gestión rápida de posición abierta */}
              <GestionPosicionAbierta
                detalles={detallesAbiertas}
                paramsRiesgo={datos.params_riesgo}
                motivosValidos={motivosValidos}
                plantillaCondiciones={datos.condiciones_cierre_default}
                modoReplay={datos.modo_replay}
                replayTsIso={datos.replay_ts_iso}
                syncCondToken={syncCondToken}
                ocupadoParte={ocupadoAccion}
                limiteDiario={motivoLimite}
                onEntreParte={entreParte}
                onDescartarParte={(av) => void descartarParte(av)}
                onExito={(msg) => alExito(msg, 'success')}
                onError={alError}
              />
            </Stack>
          ) : (
            <Alert variant="light">
              No tienes posiciones abiertas en este momento. Puedes registrar una abajo desde una señal del radar o de forma manual.
            </Alert>
          )}

          <Divider my="xs" />

          {/* Registrar nueva posición (real o ficticia) */}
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
            defaultAbierto={datos.abiertas.length === 0 && (d?.total ?? 0) === 0}
            onExito={(msg) => alExito(msg, 'success')}
            onError={alError}
          />

          <Divider my="xs" />
          <Title order={5}>📒 Diario de Operaciones Cerradas y Ganancia Neta</Title>
          {d && d.total === 0 ? (
            <Text size="sm" c="dimmed">
              Aún no tienes operaciones cerradas. Cuando cierres posiciones abiertas, aquí se calcularán tu Ganancia Neta (ganancias menos pérdidas), Win
              Rate, R neto, Profit Factor y rendimiento por Setup.
            </Text>
          ) : d ? (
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
              ) : (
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
                  <CurvaGanancia puntos={d.curva} parcial={d.capital?.parcial} />
                  <MenuTabla
                    tablaKey="pos_cerradas"
                    columnas={sectorCerradas.columnas(colsCerradas)}
                    filas={d.filas}
                    obtenerValor={valorCerrada}
                    estado={menuCerradas}
                    sinFiltro={FILTROS_DE_ARRIBA}
                    onChange={(m) => {
                      setMenuCerradas(m);
                      setPagCerr(1);
                    }}
                    tickersCacheFallback={datos.tickers_cache}
                  />
                  {filasPag.length ? (
                    <TablaPos filas={filasPag} ayudas={AYUDAS_CERRADAS} etiqueta="Operaciones cerradas" />
                  ) : (
                    <Alert variant="light">Ninguna operación cerrada cumple los filtros de columna actuales.</Alert>
                  )}
                  <BarraGuardarCache
                    tickersVisibles={filasPag.map((f) => String(f.fila.Ticker ?? '').toUpperCase()).filter(Boolean)}
                    tickersCompletos={d.filas.map((f) => String(f.fila.Ticker ?? '').toUpperCase()).filter(Boolean)}
                    origen="Diario de operaciones"
                    tickersCacheFallback={datos.tickers_cache}
                  />
                  <Group justify="space-between">
                    <Button size="xs" variant="light" component="a" href={`/api/posiciones/diario.csv?${consultaDiario(filtros)}`} download="diario_posiciones_cerradas.csv">
                      ⬇️ Exportar diario CSV
                    </Button>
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
                  {d.setups.length ? (
                    <>
                      <Text fw={700} size="sm">
                        Resumen por Setup
                      </Text>
                      <TablaPos filas={d.setups} ayudas={AYUDAS_SETUPS} etiqueta="Resumen por Setup del diario" />
                    </>
                  ) : null}

                  <DiarioEdicion
                    detalles={detallesCerradas}
                    motivosValidos={motivosValidos}
                    onExito={(msg) => alExito(msg, 'success')}
                    onError={alError}
                  />
                </>
              )}
            </>
          ) : null}
        </>
      ) : null}
    </Stack>
  );
}
