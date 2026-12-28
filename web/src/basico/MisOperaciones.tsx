import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { CargaGrande } from './CargaGrande';
import {
  Alert,
  Badge,
  Button,
  Card,
  Group,
  Modal,
  NumberInput,
  SegmentedControl,
  SimpleGrid,
  Stack,
  Table,
  Text,
  Title,
  Tooltip,
} from '@mantine/core';
import { aplicarTrailingSlApi, cerrarPosicionApi, moverSlBreakevenApi, obtenerVistaPosiciones } from '../api/cliente';
import { avisarPosicionesCambiadas, EVENTO_POSICIONES_CAMBIADAS } from './recargaSenales';
import type { AvisoSalidaEscalonada, DetallePosAbierta, FiltrosDiario, VistaPosiciones } from '../api/tipos';
import { useEventosWs } from '../api/useEventosWs';
import { nivelAviso, notaSalida } from '../posiciones/formato';
import { CurvaGanancia } from '../posiciones/CurvaGanancia';
import { CampoCantidad } from '../util/CampoCantidad';
import { cabenPar, cambioUsd, campoPrecio, clasePar, cuantasTexto, nombreTamano, pasoPrecio, textoCantidadPar, textoPrecio } from '../util/pares';
import { useRecargaVisible } from '../util/pestanaActiva';

/**
 * 💼 Mis operaciones (modo básico): lo abierto con un botón «Cerrar» y el resultado de lo cerrado en
 * lenguaje sencillo. Usa los mismos datos que 6️⃣ Posiciones y Diario.
 */

const REFRESCO_MS = 60_000;

const PERIODOS: { value: string; label: string }[] = [
  { value: 'Hoy', label: 'Hoy' },
  { value: 'Últimos 7 días', label: '7 días' },
  { value: 'Últimos 30 días', label: '30 días' },
  { value: 'Todo el historial', label: 'Todo' },
];

// El modo básico no tiene operaciones de prueba (ficticias): solo se muestran las reales. Las ficticias
// registradas en el modo avanzado se ven allí (6️⃣ Posiciones y Diario).
function filtros(periodo: string): FiltrosDiario {
  return { periodo, desde: '', hasta: '', alcance: 'Todos los activos', tickers: [], sectores: [], motivos: [], portafolio: '', tipo: 'Solo reales' };
}

const usd = (n: number | null | undefined) =>
  n == null || !Number.isFinite(n)
    ? '—'
    : `${n < 0 ? '-' : ''}$${Math.abs(n).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

/** Un precio de ese activo. */
const px = (n: number | null | undefined, ticker: string) => (n != null && clasePar(ticker) ? textoPrecio(n, ticker) : usd(n));

const conSigno = (n: number | null | undefined) => (n == null || !Number.isFinite(n) ? '—' : `${n > 0 ? '+' : ''}${usd(n)}`);

function metrica(d: VistaPosiciones | null, titulo: string) {
  return d?.diario.metricas.find((m) => m.titulo === titulo) ?? null;
}

/** Encabezado de tabla con explicación al pasar el ratón. */
function Th({ children, ayuda }: { children: string; ayuda: string }) {
  return (
    <Table.Th>
      <Tooltip label={ayuda} multiline w={240} withArrow openDelay={250}>
        <span style={{ cursor: 'help', textDecoration: 'underline dotted' }}>{children}</span>
      </Tooltip>
    </Table.Th>
  );
}

function Cifra({ titulo, valor, detalle, color, ayuda }: { titulo: string; valor: string; detalle?: string | null; color?: string; ayuda: string }) {
  return (
    <Tooltip label={ayuda} multiline w={260} withArrow openDelay={250}>
      <Card withBorder radius="md" padding="sm" style={{ cursor: 'help' }}>
        <Text size="xs" c="dimmed">
          {titulo}
        </Text>
        <Text size="xl" fw={700} c={color}>
          {valor}
        </Text>
        {detalle ? (
          <Text size="xs" c="dimmed">
            {detalle}
          </Text>
        ) : null}
      </Card>
    </Tooltip>
  );
}

/** Lo mínimo para cerrar una operación (también lo usa el gráfico básico). */
export interface PosParaCerrar {
  id: string;
  ticker: string;
  direccion: string;
  cantidad: number;
  precio_entrada: number;
  precio_actual?: number | null;
  cambio_usd?: number | null;
}

const destinoStop = (a: AvisoSalidaEscalonada) => (a.nivel === '2R' ? '+1R' : 'breakeven');
const precioStop = (a: AvisoSalidaEscalonada) => (a.nivel === '2R' ? a.nuevo_sl : a.precio_entrada);

/** Sube el Stop al nivel del aviso de salida escalonada: breakeven al llegar a +1R, o +1R en la segunda venta. */
function subirStop(a: AvisoSalidaEscalonada) {
  return a.nivel === '2R' && typeof a.nuevo_sl === 'number'
    ? aplicarTrailingSlApi(a.id, {
        nuevo_sl: a.nuevo_sl,
        precio_actual_ref: a.precio_actual,
        ts_referencia: a.ultima_vela_ts || null,
      })
    : moverSlBreakevenApi(a.id, a.ultima_vela_ts || null);
}

/** Aviso de salida en la operación (+1R o segunda venta): cerrar la parte sugerida y subir el Stop, o solo subir el Stop. */
function AvisoSalida({ aviso, onCerrarParte }: { aviso: AvisoSalidaEscalonada; onCerrarParte: () => void }) {
  const [enviando, setEnviando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const soloStop = async () => {
    setEnviando(true);
    setError(null);
    try {
      await subirStop(aviso);
      avisarPosicionesCambiadas();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'No se pudo subir el Stop.');
    } finally {
      setEnviando(false);
    }
  };
  return (
    <Alert color="green" variant="light" p="xs" mt={6}>
      <Stack gap={6}>
        <Text size="sm">
          🛡️ Llegó a {nivelAviso(aviso)}. {aviso.texto}
        </Text>
        <Group gap="xs">
          {aviso.acciones_vender > 0 ? (
            <Tooltip
              label="Hazlo primero en tu broker. Aquí confirmas el precio y se registra todo junto: la parte cerrada y el nuevo Stop del resto."
              multiline
              w={260}
              withArrow
              openDelay={250}
            >
              <Button size="xs" color="teal" disabled={enviando} onClick={onCerrarParte}>
                💰 Cerrar {clasePar(aviso.ticker) ? textoCantidadPar(aviso.acciones_vender, aviso.ticker) : `${Number(aviso.acciones_vender.toFixed(4))} acc.`} y Stop a {destinoStop(aviso)}
              </Button>
            </Tooltip>
          ) : null}
          <Tooltip
            label="Mueve el Stop en tu broker y regístralo aquí con un clic, sin cerrar ninguna acción."
            multiline
            w={260}
            withArrow
            openDelay={250}
          >
            <Button size="xs" variant="light" color="teal" loading={enviando} onClick={() => void soloStop()}>
              🛡️ Solo Stop a {destinoStop(aviso)}
            </Button>
          </Tooltip>
        </Group>
        {error ? (
          <Text size="xs" c="red">
            {error}
          </Text>
        ) : null}
      </Stack>
    </Alert>
  );
}

const igual = (p: DetallePosAbierta) => (clasePar(p.ticker) ? pasoPrecio(p.precio_entrada, p.ticker) / 2 : 1e-4);
/** Stop en tu precio de entrada o mejor: si salta, ya no pierdes. */
const stopProtegido = (p: DetallePosAbierta) =>
  p.en_breakeven ||
  (p.sl != null && (p.direccion === 'LONG' ? p.sl >= p.precio_entrada - igual(p) : p.sl <= p.precio_entrada + igual(p)));

/** «🛡️ Stop a breakeven» en cualquier momento en que vayas ganando (sin esperar al aviso de +1R). */
function BotonBreakeven({ pos, onError }: { pos: DetallePosAbierta; onError: (mensaje: string | null) => void }) {
  const [enviando, setEnviando] = useState(false);
  const mover = async () => {
    setEnviando(true);
    onError(null);
    try {
      await moverSlBreakevenApi(pos.id, pos.ultima_vela_ts || null);
      avisarPosicionesCambiadas();
    } catch (e) {
      onError(e instanceof Error ? e.message : 'No se pudo mover el Stop.');
    } finally {
      setEnviando(false);
    }
  };
  return (
    <Tooltip
      label={
        pos.puede_be
          ? `Pone el Stop en tu precio de entrada (${px(pos.precio_entrada, pos.ticker)}): si salta, sales sin perder. Muévelo también en tu broker. Si te quedaban partes por entrar, la entrada se da por terminada.`
          : 'Disponible cuando vayas ganando: con el precio en tu contra, el Stop saltaría al momento.'
      }
      multiline
      w={270}
      withArrow
      openDelay={250}
    >
      {/* El span mantiene la ayuda visible con el botón desactivado. */}
      <span>
        <Button size="xs" variant="subtle" color="teal" disabled={!pos.puede_be} loading={enviando} onClick={() => void mover()}>
          🛡️ Stop a breakeven
        </Button>
      </span>
    </Tooltip>
  );
}

/**
 * Cierra la operación entera o solo una parte (las demás acciones siguen abiertas). Con `salida` viene
 * rellenada la parte sugerida y, además, sube el Stop del resto. Con `soloTodo` (gestión de riesgo apagada)
 * cierra la posición completa, sin elegir acciones.
 */
export function CerrarModal({
  pos,
  salida = null,
  soloTodo = false,
  onCerrar,
  onHecho,
}: {
  pos: PosParaCerrar;
  salida?: AvisoSalidaEscalonada | null;
  soloTodo?: boolean;
  onCerrar: () => void;
  onHecho: () => void;
}) {
  const [precio, setPrecio] = useState<number>(pos.precio_actual ?? pos.precio_entrada);
  const [cantidadElegida, setCantidad] = useState<number>(salida?.acciones_vender || pos.cantidad);
  const cantidad = soloTodo ? pos.cantidad : cantidadElegida;
  // El Stop ya se subió en este intento (si falla el cierre y reintentas, no se repite).
  const stopSubidoRef = useRef(false);
  const [enviando, setEnviando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const signo = pos.direccion === 'LONG' ? 1 : -1;
  const resultado = (precio - pos.precio_entrada) * cantidad * signo * cambioUsd(pos.ticker, precio, pos.cambio_usd);
  const quedan = pos.cantidad - cantidad;
  const nada = clasePar(pos.ticker) ? 1e-9 : 1e-6;
  const parcial = quedan > nada;
  const cantidadValida = cantidad > 0 && quedan >= -nada;
  // Fracción en acciones enteras si la posición es entera (0 = no alcanza: no se ofrece el botón).
  const fraccion = (n: number) =>
    clasePar(pos.ticker) ? cabenPar(pos.cantidad / n, pos.ticker) : Number.isInteger(pos.cantidad) ? Math.floor(pos.cantidad / n) : Number((pos.cantidad / n).toFixed(4));
  const mitad = fraccion(2);
  const tercio = fraccion(3);
  const cerrar = async () => {
    setEnviando(true);
    setError(null);
    try {
      // Primero el Stop: si algo falla después, al reintentar no se cierra dos veces la misma parte.
      if (salida && parcial && !stopSubidoRef.current) {
        await subirStop(salida);
        stopSubidoRef.current = true;
      }
      await cerrarPosicionApi(pos.id, {
        precio_salida: precio,
        motivo_cierre: 'Manual',
        cantidad_cerrar: parcial ? cantidad : null,
        tenia: pos.cantidad,
        nota: salida && parcial ? notaSalida(salida) : undefined,
      });
      avisarPosicionesCambiadas();
      // El cierre cambió tu capital: que Ajustes lo vuelva a leer.
      window.dispatchEvent(new CustomEvent('warren:config-actualizada'));
      onHecho();
    } catch (e) {
      if (stopSubidoRef.current) avisarPosicionesCambiadas();
      setError(e instanceof Error ? e.message : 'No se pudo cerrar.');
    } finally {
      setEnviando(false);
    }
  };
  return (
    <Modal opened onClose={onCerrar} title={`Cerrar ${pos.ticker}`} size="sm">
      <Stack gap="sm">
        <Text size="sm">
          {pos.direccion === 'LONG' ? 'Compraste' : 'Vendiste'} {cuantasTexto(pos.cantidad, pos.ticker)} a {px(pos.precio_entrada, pos.ticker)}.
        </Text>
        {soloTodo ? null : (
          <Stack gap="xs">
            <CampoCantidad
              ticker={pos.ticker}
              label={`${nombreTamano(pos.ticker)} que cierras`}
              description={`Tienes ${cuantasTexto(pos.cantidad, pos.ticker)}. Pon menos para cerrar solo una parte.`}
              value={cantidad}
              min={0}
              max={pos.cantidad}
              step={1}
              decimalScale={4}
              onChange={(v) => setCantidad(Number(v) || 0)}
            />
            <Group grow gap="xs">
              {mitad > 0 ? (
                <Button variant="default" onClick={() => setCantidad(mitad)}>
                  Mitad
                </Button>
              ) : null}
              {tercio > 0 ? (
                <Button variant="default" onClick={() => setCantidad(tercio)}>
                  Tercio
                </Button>
              ) : null}
              <Button variant="default" onClick={() => setCantidad(pos.cantidad)}>
                Todas
              </Button>
            </Group>
          </Stack>
        )}
        <NumberInput
          label="Precio al que saliste"
          description="Por defecto, el último precio conocido."
          value={precio}
          min={0.01}
          step={0.01}
          decimalScale={4}
          {...campoPrecio(pos.ticker, precio)}
          onChange={(v) => setPrecio(Number(v) || 0)}
        />
        <Text size="sm" fw={600} c={resultado >= 0 ? 'teal' : 'red'}>
          Resultado: {conSigno(resultado)}
        </Text>
        {parcial && cantidadValida ? (
          <Text size="xs" c="dimmed">
            Te quedan {cuantasTexto(quedan, pos.ticker)} abiertas{' '}
            {salida ? `y su Stop pasa a ${px(precioStop(salida), pos.ticker)} (${destinoStop(salida)}).` : 'con el mismo Stop y objetivo.'}
          </Text>
        ) : null}
        {error ? (
          <Alert color="red" variant="light">
            {error}
          </Alert>
        ) : null}
        <Group justify="flex-end">
          <Button variant="subtle" onClick={onCerrar}>
            Cancelar
          </Button>
          <Button color={resultado >= 0 ? 'teal' : 'red'} loading={enviando} disabled={precio <= 0 || !cantidadValida} onClick={() => void cerrar()}>
            {parcial && cantidadValida ? `Cerrar ${cuantasTexto(cantidad, pos.ticker)}` : 'Cerrar operación'}
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}

export function MisOperaciones({ versionAjustes = 0 }: { versionAjustes?: number }) {
  const [periodo, setPeriodo] = useState('Todo el historial');
  const [datos, setDatos] = useState<VistaPosiciones | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [cerrando, setCerrando] = useState<{ pos: DetallePosAbierta; salida: AvisoSalidaEscalonada | null } | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  const cargar = useCallback(async () => {
    abortRef.current?.abort();
    const ctrl = new AbortController();
    abortRef.current = ctrl;
    try {
      const r = await obtenerVistaPosiciones(filtros(periodo), ctrl.signal);
      if (!ctrl.signal.aborted) {
        setDatos(r);
        setError(null);
      }
    } catch (e) {
      if (!ctrl.signal.aborted) setError(e instanceof Error ? e.message : 'No se pudieron cargar tus operaciones.');
    }
  }, [periodo]);

  useEffect(() => {
    void cargar();
    return () => abortRef.current?.abort();
  }, [cargar, versionAjustes]);

  // Oculta, no recarga sola: al volver a ella, una vez.
  const siVisible = useRecargaVisible(() => void cargar());
  useEffect(() => {
    const id = window.setInterval(() => siVisible(() => void cargar()), REFRESCO_MS);
    return () => window.clearInterval(id);
  }, [cargar, siVisible]);

  useEventosWs({ onCuadroActualizado: () => siVisible(() => void cargar()) });

  // La pestaña sigue montada al cambiar de tab: se pone al día en cuanto abres, amplías o cierras una posición.
  useEffect(() => {
    const onPosiciones = () => siVisible(() => void cargar());
    window.addEventListener(EVENTO_POSICIONES_CAMBIADAS, onPosiciones);
    return () => window.removeEventListener(EVENTO_POSICIONES_CAMBIADAS, onPosiciones);
  }, [cargar, siVisible]);

  const abiertas = useMemo(
    () =>
      (datos?.abiertas ?? [])
        .map((a) => a.detalle)
        .filter((x): x is DetallePosAbierta => Boolean(x) && !x?.ficticia),
    [datos],
  );
  // Sin gestión de riesgo no hay salida por partes ni Stop a breakeven: solo «Cerrar posición».
  const gestion = datos?.gestion_riesgo_activa !== false;
  const avisosSalida = useMemo(
    () => new Map((gestion ? (datos?.avisos_salida ?? []) : []).map((a) => [a.id, a])),
    [datos, gestion],
  );
  const cerradas = datos?.diario.filas ?? [];
  const neta = metrica(datos, 'Ganancia Neta');
  const winRate = metrica(datos, 'Win Rate');
  const nNeta = Number.parseFloat(String(neta?.valor ?? '0').replace(/[$,+]/g, ''));
  const ganadas = cerradas.filter((f) => Number(f.detalle?.pnl_usd_realizado ?? 0) > 0).length;
  const perdidas = cerradas.filter((f) => Number(f.detalle?.pnl_usd_realizado ?? 0) < 0).length;

  if (!datos && !error)
    return (
      <Stack gap="md">
        <Title order={3}>💼 Mis operaciones</Title>
        <CargaGrande texto="Cargando tus operaciones…" />
      </Stack>
    );

  return (
    <Stack gap="md">
      <Title order={3}>💼 Mis operaciones</Title>
      {error ? (
        <Alert color="red" variant="light">
          {error}
        </Alert>
      ) : null}

      {(datos?.alertas ?? []).map((a) => (
        <Alert key={a.id} color={a.nivel === 'error' ? 'red' : a.nivel === 'success' ? 'teal' : 'yellow'} variant="light">
          {a.texto}
        </Alert>
      ))}

      <Stack gap="xs">
        <Title order={4}>Abiertas ahora ({abiertas.length})</Title>
        {abiertas.length === 0 ? (
          <Text size="sm" c="dimmed">
            No tienes operaciones abiertas. Regístralas desde «🎯 ¿Qué hago ahora?».
          </Text>
        ) : (
          <SimpleGrid cols={{ base: 1, md: 2 }} spacing="sm">
            {abiertas.map((p) => (
              <Card key={p.id} withBorder radius="md" padding="sm">
                <Group justify="space-between" align="center">
                  <Group gap="xs">
                    <Text fw={700}>{p.ticker}</Text>
                    <Badge color={p.direccion === 'LONG' ? 'teal' : 'red'} variant="light">
                      {p.direccion === 'LONG' ? 'Compra' : 'Venta'}
                    </Badge>
                  </Group>
                  <Text fw={700} c={(p.pnl_usd ?? 0) >= 0 ? 'teal' : 'red'}>
                    {conSigno(p.pnl_usd)}
                  </Text>
                </Group>
                <Text size="sm" c="dimmed">
                  {cuantasTexto(p.cantidad, p.ticker)} · entrada {px(p.precio_entrada, p.ticker)} · ahora {px(p.precio_actual, p.ticker)}
                </Text>
                <Text size="sm" c="dimmed">
                  Stop {p.sl != null ? px(p.sl, p.ticker) : 'sin definir'}
                  {stopProtegido(p) ? ' 🛡️ sin pérdida' : ''} · Objetivo {p.tp != null ? px(p.tp, p.ticker) : 'sin definir'}
                </Text>
                {p.sl == null ? (
                  <Text size="xs" c="orange">
                    ⚠️ Sin Stop: no sabes cuánto puedes perder. Ponlo en modo avanzado (Posiciones).
                  </Text>
                ) : null}
                {avisosSalida.has(p.id) ? (
                  <AvisoSalida
                    aviso={avisosSalida.get(p.id)!}
                    onCerrarParte={() => setCerrando({ pos: p, salida: avisosSalida.get(p.id) ?? null })}
                  />
                ) : null}
                <Group justify="flex-end" gap="xs" mt="auto" pt={6}>
                  {/* Con el aviso de salida, el Stop se sube desde sus botones. */}
                  {gestion && !avisosSalida.has(p.id) && !stopProtegido(p) ? <BotonBreakeven pos={p} onError={setError} /> : null}
                  <Button size="xs" variant="light" onClick={() => setCerrando({ pos: p, salida: null })}>
                    {gestion ? 'Cerrar todo o parte' : 'Cerrar posición'}
                  </Button>
                </Group>
              </Card>
            ))}
          </SimpleGrid>
        )}
      </Stack>

      <Stack gap="xs">
        <Group justify="space-between" align="center">
          <Title order={4}>Resultados</Title>
          <SegmentedControl size="xs" value={periodo} onChange={setPeriodo} data={PERIODOS} aria-label="Periodo" />
        </Group>
        <SimpleGrid cols={{ base: 1, sm: 3 }} spacing="sm">
          <Cifra
            titulo="Ganancia total"
            valor={neta?.valor ?? '$0.00'}
            color={nNeta > 0 ? 'teal' : nNeta < 0 ? 'red' : undefined}
            ayuda="Lo que has ganado menos lo que has perdido con las operaciones cerradas del periodo."
          />
          <Cifra
            titulo="Operaciones ganadoras"
            valor={cerradas.length ? (winRate?.valor ?? '—') : '—'}
            detalle={cerradas.length ? `${ganadas} de ${cerradas.length}` : null}
            ayuda="Porcentaje de operaciones cerradas que terminaron en ganancia."
          />
          <Cifra
            titulo="Operaciones cerradas"
            valor={String(cerradas.length)}
            detalle={cerradas.length ? `${ganadas} ganadas · ${perdidas} perdidas` : null}
            ayuda="Cuántas operaciones cerraste en el periodo elegido."
          />
        </SimpleGrid>
        {datos && datos.diario.curva.length >= 2 ? <CurvaGanancia puntos={datos.diario.curva} /> : null}
        {cerradas.length === 0 ? (
          <Text size="sm" c="dimmed">
            No hay operaciones cerradas en este periodo.
          </Text>
        ) : (
          <Table striped highlightOnHover withTableBorder>
            <Table.Thead>
              <Table.Tr>
                <Th ayuda="Día y hora (Nueva York) en que cerraste la operación.">Fecha</Th>
                <Th ayuda="La acción que operaste.">Activo</Th>
                <Th ayuda="Compra: ganas si sube. Venta: ganas si baja.">Tipo</Th>
                <Th ayuda="Precio al que entraste.">Entrada</Th>
                <Th ayuda="Precio al que saliste.">Salida</Th>
                <Th ayuda="Cuántas acciones operaste.">Acciones</Th>
                <Th ayuda="Lo que ganaste o perdiste, en dólares y en % sobre lo invertido.">Resultado</Th>
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {cerradas.map((f) => {
                const pnl = Number(f.detalle?.pnl_usd_realizado ?? 0);
                return (
                  <Table.Tr key={f.id}>
                    <Table.Td>{String(f.fila['Salida NY'] ?? '')}</Table.Td>
                    <Table.Td fw={600}>
                      {String(f.fila.Ticker ?? '')}
                    </Table.Td>
                    <Table.Td>{f.fila['Dir.'] === 'SHORT' ? 'Venta' : 'Compra'}</Table.Td>
                    <Table.Td>{String(f.fila.Entrada ?? '')}</Table.Td>
                    <Table.Td>{String(f.fila.Salida ?? '')}</Table.Td>
                    <Table.Td>{String(f.fila['Cant.'] ?? '')}</Table.Td>
                    <Table.Td c={pnl > 0 ? 'teal' : pnl < 0 ? 'red' : undefined} fw={600}>
                      {String(f.fila['PnL $'] ?? '')} ({String(f.fila['PnL %'] ?? '')})
                    </Table.Td>
                  </Table.Tr>
                );
              })}
            </Table.Tbody>
          </Table>
        )}
        <Text size="xs" c="dimmed">
          Para corregir o borrar una operación, usa Posiciones y Diario en modo avanzado.
        </Text>
      </Stack>

      {cerrando ? (
        <CerrarModal
          pos={cerrando.pos}
          salida={cerrando.salida}
          soloTodo={!gestion}
          onCerrar={() => setCerrando(null)}
          onHecho={() => setCerrando(null)}
        />
      ) : null}
    </Stack>
  );
}
