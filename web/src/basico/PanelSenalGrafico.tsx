import { useEffect, useMemo, useState } from 'react';
import { Alert, Badge, Button, Group, Paper, SimpleGrid, Stack, Text, Tooltip } from '@mantine/core';
import { obtenerRadar } from '../api/cliente';
import type { FilaRadar, PosicionGrafico } from '../api/tipos';
import { CerrarModal } from './MisOperaciones';
import { direccionDe, esDesacelerando } from './semaforo';
import {
  horaVela,
  marcosConSenalRecordada,
  motivoSinSenal,
  olvidarSenalRecordada,
  type Direccion,
  type Seguimiento,
} from './seguimientoSenal';
import { cambioUsd, clasePar, textoCantidadPar, textoPrecio } from '../util/pares';

/**
 * Gráfico del modo básico: qué ha pasado con la señal del activo (perdida, recuperada o girada, con el
 * motivo, la hora y el movimiento desde entonces) y tus operaciones abiertas en él con botón para cerrarlas.
 */

const usd = (n: number) => `$${Math.abs(n).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
/** Un precio de ese activo (o, con `como`, una distancia). */
const px = (n: number, ticker: string, como?: number) => (clasePar(ticker) ? textoPrecio(Math.abs(n), ticker, como) : usd(n));
const conSigno = (n: number) => `${n >= 0 ? '+' : '-'}${usd(n)}`;
const pct = (n: number) => `${n >= 0 ? '+' : ''}${n.toFixed(2).replace('.', ',')}%`;
const verbo = (d: 'COMPRA' | 'VENTA') => (d === 'COMPRA' ? 'Comprar' : 'Vender');

function hace(ts: string | undefined): string {
  const t = ts ? Date.parse(ts) : NaN;
  if (!Number.isFinite(t)) return '';
  const min = Math.max(0, Math.round((Date.now() - t) / 60000));
  if (min < 60) return `hace ${min} min`;
  if (min < 60 * 24) return `hace ${Math.floor(min / 60)} h ${min % 60} min`;
  return `hace ${Math.floor(min / 60 / 24)} días`;
}

/**
 * Otro marco donde el activo tiene señal AHORA: prueba los marcos recordados (del más reciente al más antiguo)
 * contra su Radar y se queda con el primero que la sigue teniendo. Los que ya no la tienen se olvidan, para
 * no mandarte a un marco donde tampoco hay señal.
 */
function useSenalEnOtroMarco(ticker: string, marco: string, activo: boolean): { marco: string; direccion: Direccion } | null {
  const [otro, setOtro] = useState<{ marco: string; direccion: Direccion } | null>(null);
  useEffect(() => {
    setOtro(null);
    if (!activo) return;
    const candidatos = marcosConSenalRecordada(ticker, marco);
    if (!candidatos.length) return;
    const ctrl = new AbortController();
    void (async () => {
      for (const c of candidatos) {
        try {
          const r = await obtenerRadar(c.marco, ctrl.signal, { sinHeatmaps: true, enSegundoPlano: true });
          const f = (r.basico_filas ?? []).find((x) => String(x.Ticker ?? '') === ticker) ?? null;
          const dir = f ? direccionDe(f) : null;
          if (ctrl.signal.aborted) return;
          if (dir) {
            setOtro({ marco: c.marco, direccion: dir });
            return;
          }
          olvidarSenalRecordada(c.marco, ticker);
        } catch {
          if (ctrl.signal.aborted) return;
        }
      }
    })();
    return () => ctrl.abort();
  }, [ticker, marco, activo]);
  return otro;
}

function AvisosSenal({
  ticker,
  marco,
  fila,
  seg,
  precio,
  swing,
  replay,
  onCambiarMarco,
}: {
  ticker: string;
  marco: string;
  fila: FilaRadar | null;
  seg: Seguimiento | null;
  replay: boolean;
  precio: number | null;
  swing: boolean;
  onCambiarMarco: (m: string) => void;
}) {
  const dir = fila ? direccionDe(fila) : null;
  const otro = useSenalEnOtroMarco(ticker, marco, !dir && !replay);
  const lineaOtro = otro ? (
    <Group gap="xs" wrap="wrap">
      <Text size="sm">
        En <b>{otro.marco}</b> sí tiene señal ahora: <b>{verbo(otro.direccion)}</b>.
      </Text>
      <Button size="compact-xs" variant="light" onClick={() => onCambiarMarco(otro.marco)}>
        Volver a {otro.marco}
      </Button>
    </Group>
  ) : null;

  if (dir) {
    if (seg?.giro) {
      return (
        <Alert color="orange" variant="light" title={`🔄 ${ticker}: la señal se ha dado la vuelta`}>
          Antes era <b>{verbo(seg.giro.desde)}</b> y desde la vela de {horaVela(seg.giro.vela, swing)} es <b>{verbo(dir)}</b>.
        </Alert>
      );
    }
    if (seg?.volvio) {
      return (
        <Alert color="teal" variant="light" title={`✅ ${ticker} vuelve a tener señal: ${verbo(dir)}`}>
          La recuperó en la vela de {horaVela(seg.volvio, swing)}. Vuelven a verse el Stop y el objetivo en el gráfico.
        </Alert>
      );
    }
    return null;
  }

  const motivo = motivoSinSenal(fila, seg);

  // Replay: señales del pasado, sin historial de pérdidas ni otros marcos.
  if (replay) {
    return (
      <Alert color="violet" variant="light" title={`${ticker} no tiene señal en ${marco} en este momento del Replay`}>
        <Text size="sm">{motivo.texto}</Text>
      </Alert>
    );
  }

  // Nunca tuvo señal en este marco mientras lo mirabas: no la «perdió», estás viendo otro marco.
  if (!seg) {
    return (
      <Alert color="blue" variant="light" title={`${ticker} no tiene señal en ${marco}`}>
        <Stack gap={4}>
          {lineaOtro}
          <Text size="sm">
            <b>En {marco}:</b> {motivo.texto}
          </Text>
          <Text size="xs" c="dimmed">
            Cada marco temporal tiene sus propias señales: que no la haya aquí no significa que la haya perdido.
          </Text>
        </Stack>
      </Alert>
    );
  }

  const mov = seg && precio != null ? precio - seg.precio : null;
  const aFavor = mov != null && seg ? (seg.direccion === 'COMPRA' ? mov >= 0 : mov <= 0) : null;
  return (
    <Alert color="yellow" variant="light" title={`${ticker} ya no tiene señal${seg ? ` de ${verbo(seg.direccion)}` : ''}`}>
      <Stack gap={4}>
        <Text size="sm">
          <b>Por qué:</b> {motivo.texto}
        </Text>
        {seg?.perdida && seg.perdida.vela > seg.vela ? (
          <Text size="sm">
            <b>Cuándo:</b> tenía señal hasta la vela de {horaVela(seg.vela, swing)} y la perdió en la de {horaVela(seg.perdida.vela, swing)}.
          </Text>
        ) : null}
        {mov != null && seg ? (
          <Text size="sm">
            <b>Desde entonces:</b> el precio se ha movido{' '}
            <Text span fw={600} c={aFavor ? 'teal' : 'red'}>
              {clasePar(ticker) ? `${mov >= 0 ? '+' : '-'}${px(mov, ticker, seg.precio)}` : conSigno(mov)} ({pct((mov / seg.precio) * 100)})
            </Text>
            , {aFavor ? 'a favor' : 'en contra'} de lo que decía la señal ({px(seg.precio, ticker)} → {px(precio ?? seg.precio, ticker)}).
          </Text>
        ) : null}
        {lineaOtro}
        <Text size="xs" c="dimmed">
          Lo sigues viendo aquí para vigilarlo; si vuelve a tener señal te lo diremos. Elige otro activo cuando quieras.
        </Text>
      </Stack>
    </Alert>
  );
}

function consejo(
  p: PosicionGrafico,
  fila: FilaRadar | null,
  ganando: boolean,
): { texto: string; color: string } | null {
  const larga = p.direccion === 'LONG';
  const dir = fila ? direccionDe(fila) : null;
  if (dir && (dir === 'COMPRA') !== larga) return { texto: '🔄 La señal se ha dado la vuelta contra tu operación.', color: 'red' };
  if (dir && fila && esDesacelerando(fila)) {
    return ganando
      ? { texto: 'La tendencia pierde fuerza y vas ganando: piensa si prefieres asegurar la ganancia.', color: 'orange' }
      : { texto: 'La tendencia pierde fuerza: tu plan sigue siendo el Stop; no lo muevas en contra.', color: 'orange' };
  }
  if (dir) return { texto: 'La señal sigue a tu favor.', color: 'teal' };
  const motivo = motivoSinSenal(fila, null);
  if (!ganando) return { texto: 'La señal se ha ido y vas perdiendo: tu plan sigue siendo el Stop; no lo muevas en contra.', color: 'orange' };
  if (motivo.tipo === 'extendido')
    return { texto: 'El precio ha corrido mucho a tu favor: buen momento para pensar en recoger parte de la ganancia.', color: 'teal' };
  return { texto: 'La señal perdió fuerza y vas ganando: piensa si prefieres asegurar la ganancia.', color: 'orange' };
}

function TuOperacion({
  ticker,
  p,
  precio,
  fila,
  filaVista,
  marcoVista,
  gestion,
  onCerrar,
}: {
  ticker: string;
  p: PosicionGrafico;
  precio: number | null;
  /** Fila del Radar en el marco de la operación (undefined = cargando). */
  fila: FilaRadar | null | undefined;
  /** Fila del Radar en el marco que se está viendo. */
  filaVista: FilaRadar | null;
  marcoVista: string;
  gestion: boolean;
  onCerrar: () => void;
}) {
  const marcoOp = p.marco || marcoVista;
  const otroMarco = marcoOp !== marcoVista;
  const dirOp = fila ? direccionDe(fila) : null;
  const dirVista = filaVista ? direccionDe(filaVista) : null;
  const entrada = p.entrada ?? 0;
  const qty = p.cantidad ?? 0;
  const signo = p.direccion === 'LONG' ? 1 : -1;
  const mov = precio != null && entrada > 0 ? (precio - entrada) * signo : null;
  const pnl = mov != null && precio != null ? mov * qty * cambioUsd(ticker, precio, p.cambio_usd) : null;
  // Con el Stop inicial: si lo has movido, la R sigue siendo la de lo que arriesgaste al entrar.
  const riesgo = p.riesgo_unitario ?? null;
  const r = mov != null && riesgo && riesgo > 1e-9 ? mov / riesgo : null;
  const c = fila === undefined ? null : consejo(p, fila, (pnl ?? 0) > 0);
  const distancia = (nivel: number | null) =>
    nivel != null && precio != null ? `${px(nivel, ticker)} → a ${px(nivel - precio, ticker, precio)} (${pct(((nivel - precio) / precio) * 100)})` : '—';
  return (
    <Paper withBorder p="sm" radius="md">
      <Stack gap={6}>
        <Group justify="space-between" wrap="nowrap">
          <Text size="sm">
            <b>Tu operación:</b> {p.direccion === 'LONG' ? 'compraste' : 'vendiste'} {clasePar(ticker) ? textoCantidadPar(qty, ticker) : `${qty} ${qty === 1 ? 'acción' : 'acciones'}`} de {ticker} a{' '}
            {px(entrada, ticker)} {hace(p.entrada_ts)}
            {otroMarco ? ` · abierta en ${marcoOp}` : ''}
            {p.ficticia ? ' · 🧪 de prueba' : ''}
          </Text>
          {p.id ? (
            <Button size="xs" variant="light" color="red" onClick={onCerrar}>
              {gestion ? 'Cerrar todo o parte' : 'Cerrar posición'}
            </Button>
          ) : null}
        </Group>
        <SimpleGrid cols={{ base: 1, sm: 3 }} spacing="xs">
          <Tooltip label="Resultado si cerraras ahora al último precio: en dólares, en % y en R (múltiplos de lo que arriesgaste hasta el Stop)." multiline w={260} withArrow>
            <Text size="sm" style={{ cursor: 'help' }}>
              Ahora {precio != null ? px(precio, ticker) : '—'} ·{' '}
              <Text span fw={700} c={pnl == null ? undefined : pnl >= 0 ? 'teal' : 'red'}>
                {pnl != null ? conSigno(pnl) : '—'}
                {mov != null && entrada > 0 ? ` (${pct((mov / entrada) * 100)})` : ''}
                {r != null ? ` · ${r >= 0 ? '+' : ''}${r.toFixed(1).replace('.', ',')}R` : ''}
              </Text>
            </Text>
          </Tooltip>
          <Tooltip label="Precio donde sales con la pérdida prevista, y cuánto le falta al precio actual para llegar." multiline w={260} withArrow>
            <Text size="sm" style={{ cursor: 'help' }}>
              Stop: {distancia(p.sl)}
            </Text>
          </Tooltip>
          <Tooltip label="Precio donde recoges la ganancia prevista, y cuánto le falta al precio actual para llegar." multiline w={260} withArrow>
            <Text size="sm" style={{ cursor: 'help' }}>
              Objetivo: {distancia(p.tp)}
            </Text>
          </Tooltip>
        </SimpleGrid>
        {p.sl == null ? (
          <Text size="xs" c="orange">
            ⚠️ Sin Stop: no sabes cuánto puedes perder. Puedes ponerle uno en modo avanzado (Posiciones y Diario).
          </Text>
        ) : null}
        {c ? (
          <Text size="xs" c={c.color}>
            {otroMarco ? `En ${marcoOp}: ` : ''}
            {c.texto} <Text span c="dimmed">(Orientación, no es una recomendación de inversión.)</Text>
          </Text>
        ) : null}
        {otroMarco && fila !== undefined && dirVista !== dirOp ? (
          <Text size="xs" c="dimmed">
            En {marcoVista}, el marco que estás viendo, {dirVista ? `la señal es ${verbo(dirVista)}` : 'no hay señal'}: tenlo en
            cuenta como contexto; tu operación se guía por {marcoOp}.
          </Text>
        ) : null}
      </Stack>
    </Paper>
  );
}

export function PanelSenalGrafico({
  ticker,
  marco,
  fila,
  seg,
  precio,
  swing,
  replay = false,
  posiciones,
  gestion = true,
  onCambiarMarco,
}: {
  ticker: string;
  marco: string;
  fila: FilaRadar | null;
  seg: Seguimiento | null;
  precio: number | null;
  swing: boolean;
  /** Modo Replay: no se usa ni se guarda el seguimiento de la señal. */
  replay?: boolean;
  posiciones: PosicionGrafico[];
  /** Gestión de riesgo activada; sin ella la posición solo se cierra entera. */
  gestion?: boolean;
  onCambiarMarco: (m: string) => void;
}) {
  const [cerrando, setCerrando] = useState<PosicionGrafico | null>(null);
  // Filas del Radar en los marcos de tus operaciones (si no son el que estás viendo).
  const otrosMarcos = useMemo(
    () => Array.from(new Set(posiciones.map((p) => p.marco || marco).filter((m) => m !== marco))).sort(),
    [posiciones, marco],
  );
  const claveOtros = otrosMarcos.join(',');
  const [filasPorMarco, setFilasPorMarco] = useState<Record<string, FilaRadar | null>>({});
  useEffect(() => {
    if (!claveOtros) return;
    const ctrl = new AbortController();
    for (const m of claveOtros.split(',')) {
      obtenerRadar(m, ctrl.signal, { sinHeatmaps: true, enSegundoPlano: true })
        .then((r) => {
          const f = (r.basico_filas ?? []).find((x) => String(x.Ticker ?? '') === ticker) ?? null;
          setFilasPorMarco((prev) => ({ ...prev, [`${m}|${ticker}`]: f }));
        })
        .catch(() => {});
    }
    return () => ctrl.abort();
  }, [claveOtros, ticker, fila]);
  const filaDe = (m: string): FilaRadar | null | undefined =>
    m === marco ? fila : filasPorMarco[`${m}|${ticker}`];
  return (
    <Stack gap="xs">
      <AvisosSenal
        ticker={ticker}
        marco={marco}
        fila={fila}
        seg={seg}
        precio={precio}
        swing={swing}
        replay={replay}
        onCambiarMarco={onCambiarMarco}
      />
      {posiciones.length ? (
        <Group gap={6}>
          <Badge variant="light" color="blue">
            {posiciones.length === 1 ? 'Tienes 1 operación abierta' : `Tienes ${posiciones.length} operaciones abiertas`} en {ticker}
          </Badge>
        </Group>
      ) : null}
      {posiciones.map((p, i) => (
        <TuOperacion
          key={p.id || i}
          ticker={ticker}
          p={p}
          precio={precio}
          fila={filaDe(p.marco || marco)}
          filaVista={fila}
          marcoVista={marco}
          gestion={gestion}
          onCerrar={() => setCerrando(p)}
        />
      ))}
      {cerrando?.id ? (
        <CerrarModal
          pos={{
            id: cerrando.id,
            ticker,
            direccion: cerrando.direccion,
            cantidad: cerrando.cantidad ?? 0,
            precio_entrada: cerrando.entrada ?? 0,
            precio_actual: precio,
          }}
          soloTodo={!gestion}
          onCerrar={() => setCerrando(null)}
          onHecho={() => setCerrando(null)}
        />
      ) : null}
    </Stack>
  );
}
