import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Alert,
  Badge,
  Button,
  Card,
  Group,
  Loader,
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
import { cerrarPosicionApi, obtenerVistaPosiciones } from '../api/cliente';
import type { DetallePosAbierta, FiltrosDiario, VistaPosiciones } from '../api/tipos';
import { useEventosWs } from '../api/useEventosWs';
import { CurvaGanancia } from '../posiciones/PosicionesDiario';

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

// Por defecto solo las reales: las de prueba (ficticias) no deben sumar en tu ganancia.
const TIPOS: { value: string; label: string }[] = [
  { value: 'Solo reales', label: 'Reales' },
  { value: 'Solo ficticias', label: '🧪 De prueba' },
  { value: 'Todas', label: 'Todas' },
];

function filtros(periodo: string, tipo: string): FiltrosDiario {
  return { periodo, desde: '', hasta: '', tickers: [], motivos: [], tipo, usarFavoritos: false };
}

const usd = (n: number | null | undefined) =>
  n == null || !Number.isFinite(n)
    ? '—'
    : `${n < 0 ? '-' : ''}$${Math.abs(n).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

const acciones = (n: number) => `${n} ${n === 1 ? 'acción' : 'acciones'}`;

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
}

export function CerrarModal({ pos, onCerrar, onHecho }: { pos: PosParaCerrar; onCerrar: () => void; onHecho: () => void }) {
  const [precio, setPrecio] = useState<number>(pos.precio_actual ?? pos.precio_entrada);
  const [enviando, setEnviando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const signo = pos.direccion === 'LONG' ? 1 : -1;
  const resultado = (precio - pos.precio_entrada) * pos.cantidad * signo;
  const cerrar = async () => {
    setEnviando(true);
    setError(null);
    try {
      await cerrarPosicionApi(pos.id, { precio_salida: precio, motivo_cierre: 'Manual' });
      onHecho();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'No se pudo cerrar.');
    } finally {
      setEnviando(false);
    }
  };
  return (
    <Modal opened onClose={onCerrar} title={`Cerrar ${pos.ticker}`} size="sm">
      <Stack gap="sm">
        <Text size="sm">
          {pos.direccion === 'LONG' ? 'Compraste' : 'Vendiste'} {acciones(pos.cantidad)} a {usd(pos.precio_entrada)}.
        </Text>
        <NumberInput
          label="Precio al que saliste"
          description="Por defecto, el último precio conocido."
          value={precio}
          min={0.01}
          step={0.01}
          decimalScale={4}
          onChange={(v) => setPrecio(Number(v) || 0)}
        />
        <Text size="sm" fw={600} c={resultado >= 0 ? 'teal' : 'red'}>
          Resultado: {conSigno(resultado)}
        </Text>
        {error ? (
          <Alert color="red" variant="light">
            {error}
          </Alert>
        ) : null}
        <Group justify="flex-end">
          <Button variant="subtle" onClick={onCerrar}>
            Cancelar
          </Button>
          <Button color={resultado >= 0 ? 'teal' : 'red'} loading={enviando} disabled={precio <= 0} onClick={() => void cerrar()}>
            Cerrar operación
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}

export function MisOperaciones({ versionAjustes = 0 }: { versionAjustes?: number }) {
  const [periodo, setPeriodo] = useState('Todo el historial');
  const [tipo, setTipo] = useState('Solo reales');
  const [datos, setDatos] = useState<VistaPosiciones | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [cerrando, setCerrando] = useState<DetallePosAbierta | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  const cargar = useCallback(async () => {
    abortRef.current?.abort();
    const ctrl = new AbortController();
    abortRef.current = ctrl;
    try {
      const r = await obtenerVistaPosiciones(filtros(periodo, tipo), ctrl.signal);
      if (!ctrl.signal.aborted) {
        setDatos(r);
        setError(null);
      }
    } catch (e) {
      if (!ctrl.signal.aborted) setError(e instanceof Error ? e.message : 'No se pudieron cargar tus operaciones.');
    }
  }, [periodo, tipo]);

  useEffect(() => {
    void cargar();
    return () => abortRef.current?.abort();
  }, [cargar, versionAjustes]);

  useEffect(() => {
    const id = window.setInterval(() => void cargar(), REFRESCO_MS);
    return () => window.clearInterval(id);
  }, [cargar]);

  useEventosWs({ onCuadroActualizado: () => void cargar() });

  const abiertas = useMemo(
    () => (datos?.abiertas ?? []).map((a) => a.detalle).filter((x): x is DetallePosAbierta => Boolean(x)),
    [datos],
  );
  const cerradas = datos?.diario.filas ?? [];
  const neta = metrica(datos, 'Ganancia Neta');
  const winRate = metrica(datos, 'Win Rate');
  const nNeta = Number.parseFloat(String(neta?.valor ?? '0').replace(/[$,+]/g, ''));
  const ganadas = cerradas.filter((f) => Number(f.detalle?.pnl_usd_realizado ?? 0) > 0).length;
  const perdidas = cerradas.filter((f) => Number(f.detalle?.pnl_usd_realizado ?? 0) < 0).length;

  if (!datos && !error) return <Loader size="sm" my="md" />;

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
                    {p.ficticia ? (
                      <Badge color="violet" variant="light">
                        Ficticia
                      </Badge>
                    ) : null}
                  </Group>
                  <Text fw={700} c={(p.pnl_usd ?? 0) >= 0 ? 'teal' : 'red'}>
                    {conSigno(p.pnl_usd)}
                  </Text>
                </Group>
                <Text size="sm" c="dimmed">
                  {acciones(p.cantidad)} · entrada {usd(p.precio_entrada)} · ahora {usd(p.precio_actual)}
                </Text>
                <Text size="sm" c="dimmed">
                  Stop {p.sl != null ? usd(p.sl) : 'sin definir'} · Objetivo {p.tp != null ? usd(p.tp) : 'sin definir'}
                </Text>
                {p.sl == null ? (
                  <Text size="xs" c="orange">
                    ⚠️ Sin Stop: no sabes cuánto puedes perder. Ponlo en modo avanzado (6️⃣ Posiciones).
                  </Text>
                ) : null}
                <Group justify="flex-end" mt={6}>
                  <Button size="xs" variant="light" onClick={() => setCerrando(p)}>
                    Cerrar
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
          <Group gap="xs">
            <Tooltip
              label="Reales: solo las operaciones de verdad (las que cuentan en tu ganancia). De prueba: las ficticias que registras para practicar."
              multiline
              w={260}
              withArrow
            >
              <SegmentedControl size="xs" value={tipo} onChange={setTipo} data={TIPOS} aria-label="Tipo de operaciones" />
            </Tooltip>
            <SegmentedControl size="xs" value={periodo} onChange={setPeriodo} data={PERIODOS} aria-label="Periodo" />
          </Group>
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
            {tipo === 'Solo reales'
              ? 'No hay operaciones reales cerradas en este periodo.'
              : tipo === 'Solo ficticias'
                ? 'No hay operaciones de prueba cerradas en este periodo.'
                : 'No hay operaciones cerradas en este periodo.'}
          </Text>
        ) : (
          <Table striped highlightOnHover withTableBorder>
            <Table.Thead>
              <Table.Tr>
                <Th ayuda="Día y hora (Nueva York) en que cerraste la operación.">Fecha</Th>
                <Th ayuda="La acción que operaste. 🧪 = operación de prueba (ficticia).">Activo</Th>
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
                      {String(f.fila.Tipo ?? '').includes('Ficticia') ? (
                        <Tooltip label="Operación de prueba (ficticia)" withArrow>
                          <span style={{ cursor: 'help' }}> 🧪</span>
                        </Tooltip>
                      ) : null}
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
          Para corregir o borrar una operación, o exportar el diario, usa 6️⃣ Posiciones y Diario en modo avanzado.
        </Text>
      </Stack>

      {cerrando ? (
        <CerrarModal
          pos={cerrando}
          onCerrar={() => setCerrando(null)}
          onHecho={() => {
            setCerrando(null);
            void cargar();
          }}
        />
      ) : null}
    </Stack>
  );
}
