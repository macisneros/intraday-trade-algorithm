import { useState, type ReactNode } from 'react';
import { Accordion, Alert, Paper, SegmentedControl, SimpleGrid, Stack, Table, Text, Tooltip } from '@mantine/core';
import type { CapitalDiario, EstadisticasDiario, ExcursionDiario, GrupoDiario, VentajaDiario } from '../api/tipos';
import { renderAyuda } from '../radar/AyudaMarkdown';

/**
 * 📊 Análisis del Diario (pestaña 6️⃣, modo avanzado): segunda fila de métricas y tablas por grupo,
 * señal frente a resultado y MFE/MAE. Todo sale de `diario.estadisticas` (nucleo/diario_metricas.py)
 * con los mismos filtros del Diario.
 */

type Vista = 'hora' | 'dia' | 'direccion' | 'marco' | 'activo' | 'cierre' | 'stop' | 'senal' | 'mfe';

const VISTAS: { value: Vista; label: string }[] = [
  { value: 'hora', label: 'Hora' },
  { value: 'dia', label: 'Día' },
  { value: 'direccion', label: 'Dirección' },
  { value: 'marco', label: 'Marco' },
  { value: 'activo', label: 'Activo' },
  { value: 'cierre', label: 'Cierre' },
  { value: 'stop', label: 'Stop' },
  { value: 'senal', label: 'Señal vs resultado' },
  { value: 'mfe', label: 'MFE / MAE' },
];

const TITULO_GRUPO: Record<string, string> = {
  hora: 'Tramo (hora de entrada NY)',
  dia: 'Día (de entrada)',
  direccion: 'Dirección',
  marco: 'Marco',
  activo: 'Activo',
  cierre: 'Motivo de cierre',
  stop: 'Con / sin Stop',
};

const AYUDA = {
  n: 'Operaciones cerradas en este grupo (con los filtros del Diario).',
  win: '% de operaciones del grupo que terminaron con ganancia (PnL > 0).',
  pnl: 'Suma del PnL realizado de las operaciones del grupo.',
  expUsd: '**Expectativa ($):** lo que ganas de media por operación en este grupo (PnL total ÷ operaciones).',
  expR: '**Expectativa (R):** resultado medio en múltiplos del riesgo inicial (1R = distancia entre entrada y Stop). Solo cuenta operaciones con Stop.',
  fiab: 'Fiabilidad según el número de operaciones: 🔴 muy baja < 15 · 🟠 baja 15–29 · 🟡 media 30–99 · 🟢 alta 100–299 · 🟢 muy alta ≥ 300.',
  ventaja:
    '**¿Ventaja o suerte?** Lo que ganas de media por operación y su margen de error (95 %). Si el margen es mayor que la media, el resultado todavía puede ser suerte. Con menos de 20 operaciones no se puede saber. Al mirar muchos grupos a la vez, alguno saldrá bien por casualidad.',
  probMedia: 'Prob. Éxito media que daba la app al registrar estas operaciones (probabilidad de llegar a +1R antes del Stop).',
  llego1r: '% de operaciones del tramo que terminaron en +1R o más (solo con Stop). Es lo que la Prob. Éxito intentaba predecir: compáralo con la Prob. media.',
  evMedio: 'EV medio (en R) que daba la app al registrar. Positivo = la app esperaba ganar a la larga.',
  ticker: 'Activo de la operación.',
  salida: 'Fecha y hora de cierre (NY).',
  mfe: '**MFE (Maximum Favorable Excursion):** lo máximo que llegó a ir a tu favor mientras estuvo abierta. En R si tenía Stop; si no, en % del precio de entrada.',
  mae: '**MAE (Maximum Adverse Excursion):** lo máximo que llegó a ir en tu contra mientras estuvo abierta. Un MAE cercano a 1R en ganadoras indica Stops justos.',
  resultado: 'Resultado final de la operación en R (o PnL $ si no tenía Stop).',
  dejado: 'Dinero que dejaste en la mesa: (MFE − movimiento con el que saliste) × acciones. Lo que habrías ganado de más saliendo en el mejor punto.',
};

const usd = (n: number | null | undefined, signo = true) =>
  n == null || !Number.isFinite(n)
    ? '—'
    : `${signo && n > 0 ? '+' : n < 0 ? '-' : ''}$${Math.abs(n).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const r = (n: number | null | undefined) => (n == null || !Number.isFinite(n) ? '—' : `${n > 0 ? '+' : ''}${n.toFixed(2)}R`);
const pct = (n: number | null | undefined) => (n == null || !Number.isFinite(n) ? '—' : `${n.toFixed(1)}%`);
const color = (n: number | null | undefined) => (n == null || n === 0 ? undefined : n > 0 ? 'teal' : 'red');

const ESTADO_VENTAJA: Record<VentajaDiario['estado'], string> = {
  faltan: '⏳ faltan operaciones',
  suerte: '🎲 todavía puede ser suerte',
  ventaja: '✅ ventaja real',
  pierde: '🔻 pierdes, y no es mala suerte',
};
const estadoVentaja = (v: VentajaDiario) =>
  v.estado === 'faltan' ? `⏳ ${v.faltan === 1 ? 'falta 1 operación' : `faltan ${v.faltan} operaciones`} para saberlo` : ESTADO_VENTAJA[v.estado];
const mediaVentaja = (v: VentajaDiario) =>
  `${v.media > 0 ? '+' : ''}${v.media.toFixed(2)}${v.margen != null ? ` ± ${v.margen.toFixed(2)}` : ''}${v.unidad === 'R' ? 'R' : ' %'}`;
const colorVentaja = (v: VentajaDiario) => (v.estado === 'ventaja' ? 'teal' : v.estado === 'pierde' ? 'red' : undefined);

function minutos(m: number | null | undefined): string {
  if (m == null || !Number.isFinite(m)) return '—';
  if (m < 60) return `${Math.round(m)} min`;
  if (m < 60 * 24) return `${(m / 60).toFixed(1)} h`;
  return `${(m / 60 / 24).toFixed(1)} días`;
}

function ThAyuda({ ayuda, children }: { ayuda: string; children: ReactNode }) {
  return (
    <Table.Th>
      <Tooltip label={renderAyuda(ayuda)} multiline w={300} withArrow openDelay={250}>
        <span style={{ cursor: 'help', textDecoration: 'underline dotted' }}>{children}</span>
      </Tooltip>
    </Table.Th>
  );
}

function Tarjeta({ titulo, valor, detalle, ayuda, c }: { titulo: string; valor: string; detalle?: string | null; ayuda: string; c?: string }) {
  return (
    <Tooltip label={renderAyuda(ayuda)} multiline w={320} withArrow openDelay={250}>
      <Paper withBorder p="xs" radius="md" style={{ cursor: 'help' }}>
        <Text size="xs" c="dimmed">
          {titulo}
        </Text>
        <Text fw={700} size="xl" c={c}>
          {valor}
        </Text>
        {detalle ? (
          <Text size="xs" c="dimmed">
            {detalle}
          </Text>
        ) : null}
      </Paper>
    </Tooltip>
  );
}

/** «+$232.44 (+1.04%)»; sin porcentaje si no se puede calcular. */
function conPct(texto: string, x: number | null | undefined): string {
  if (x == null) return texto;
  const redondo = Number(x.toFixed(2));
  return `${texto} (${redondo > 0 ? '+' : ''}${redondo === 0 ? '0.00' : redondo.toFixed(2)}%)`;
}

function TablaGrupos({ filas, titulo, senal = false }: { filas: GrupoDiario[]; titulo: string; senal?: boolean }) {
  if (!filas.length) {
    return (
      <Text size="sm" c="dimmed">
        Sin operaciones para este análisis.
      </Text>
    );
  }
  return (
    <Table striped highlightOnHover withTableBorder fz="sm">
      <Table.Thead>
        <Table.Tr>
          <ThAyuda ayuda={senal ? 'Tramo de la Prob. Éxito (o del EV) que daba la app al registrar la operación.' : `Grupo: ${titulo}.`}>
            {titulo}
          </ThAyuda>
          <ThAyuda ayuda={AYUDA.n}>Ops</ThAyuda>
          {senal ? <ThAyuda ayuda={AYUDA.probMedia}>Prob. media</ThAyuda> : null}
          {senal ? <ThAyuda ayuda={AYUDA.llego1r}>Llegó a +1R</ThAyuda> : null}
          {senal ? <ThAyuda ayuda={AYUDA.evMedio}>EV medio</ThAyuda> : null}
          <ThAyuda ayuda={AYUDA.win}>% ganadoras</ThAyuda>
          <ThAyuda ayuda={AYUDA.pnl}>PnL total</ThAyuda>
          <ThAyuda ayuda={AYUDA.expUsd}>Expectativa $</ThAyuda>
          <ThAyuda ayuda={AYUDA.expR}>Expectativa R</ThAyuda>
          <ThAyuda ayuda={AYUDA.fiab}>Fiabilidad</ThAyuda>
          <ThAyuda ayuda={AYUDA.ventaja}>¿Ventaja o suerte?</ThAyuda>
        </Table.Tr>
      </Table.Thead>
      <Table.Tbody>
        {filas.map((f) => (
          <Table.Tr key={f.grupo}>
            <Table.Td fw={600}>{f.grupo}</Table.Td>
            <Table.Td>
              {f.n} ({f.ganadoras}G / {f.perdedoras}P)
            </Table.Td>
            {senal ? <Table.Td>{f.prob_media != null ? pct(f.prob_media) : '—'}</Table.Td> : null}
            {senal ? <Table.Td>{pct(f.pct_llego_1r)}</Table.Td> : null}
            {senal ? <Table.Td>{r(f.ev_medio)}</Table.Td> : null}
            <Table.Td>{pct(f.win_rate)}</Table.Td>
            <Table.Td c={color(f.pnl_total)}>{usd(f.pnl_total)}</Table.Td>
            <Table.Td c={color(f.expectativa_usd)}>{usd(f.expectativa_usd)}</Table.Td>
            <Table.Td c={color(f.expectativa_r)}>{f.n_con_r ? r(f.expectativa_r) : '—'}</Table.Td>
            <Table.Td>{f.fiabilidad}</Table.Td>
            <Table.Td c={f.ventaja ? colorVentaja(f.ventaja) : undefined}>
              {f.ventaja ? `${mediaVentaja(f.ventaja)} · ${estadoVentaja(f.ventaja)}` : '—'}
            </Table.Td>
          </Table.Tr>
        ))}
      </Table.Tbody>
    </Table>
  );
}

function TablaExcursion({ filas }: { filas: ExcursionDiario[] }) {
  return (
    <Table striped highlightOnHover withTableBorder fz="sm">
      <Table.Thead>
        <Table.Tr>
          <ThAyuda ayuda={AYUDA.salida}>Salida NY</ThAyuda>
          <ThAyuda ayuda={AYUDA.ticker}>Ticker</ThAyuda>
          <ThAyuda ayuda={AYUDA.mfe}>MFE</ThAyuda>
          <ThAyuda ayuda={AYUDA.mae}>MAE</ThAyuda>
          <ThAyuda ayuda={AYUDA.resultado}>Resultado</ThAyuda>
          <ThAyuda ayuda={AYUDA.dejado}>Dejado en la mesa</ThAyuda>
        </Table.Tr>
      </Table.Thead>
      <Table.Tbody>
        {filas.map((f) => (
          <Table.Tr key={f.id}>
            <Table.Td>{f.salida}</Table.Td>
            <Table.Td fw={600}>{f.ticker}</Table.Td>
            <Table.Td c="teal">{f.mfe_r != null ? r(f.mfe_r) : `+${f.mfe_pct.toFixed(2)}%`}</Table.Td>
            <Table.Td c="red">{f.mae_r != null ? r(-f.mae_r) : `-${f.mae_pct.toFixed(2)}%`}</Table.Td>
            <Table.Td c={color(f.resultado_r ?? f.pnl_usd)}>{f.resultado_r != null ? r(f.resultado_r) : usd(f.pnl_usd)}</Table.Td>
            <Table.Td>{usd(f.dejado_usd, false)}</Table.Td>
          </Table.Tr>
        ))}
      </Table.Tbody>
    </Table>
  );
}

export function AnalisisDiario({ est, capital }: { est: EstadisticasDiario | null | undefined; capital?: CapitalDiario | null }) {
  const [vista, setVista] = useState<Vista>('hora');
  if (!est) return null;
  const t = est.totales;
  const mm = est.mfe_mae;
  const ventaja = t.ventaja;
  const spy = capital?.spy;

  let contenido: ReactNode;
  if (vista === 'senal') {
    contenido = (
      <Stack gap="xs">
        <Text size="xs" c="dimmed">
          Compara la Prob. Éxito que daba la app al registrar con lo que pasó de verdad. Solo incluye operaciones registradas
          desde esta versión ({est.senal.n_con_dato} con dato · {est.senal.n_sin_dato} sin dato).
        </Text>
        <TablaGrupos filas={est.senal.por_prob} titulo="Prob. al registrar" senal />
        {est.senal.por_ev.length ? <TablaGrupos filas={est.senal.por_ev} titulo="EV al registrar" senal /> : null}
      </Stack>
    );
  } else if (vista === 'mfe') {
    contenido = (
      <Stack gap="xs">
        <Text size="xs" c="dimmed">
          Calculado con las velas de 5m que publica el motor (unos 60 días): {mm.n_con_velas} operaciones con velas ·{' '}
          {mm.n_sin_velas} sin velas (más antiguas o activos fuera del Radar).
        </Text>
        {mm.n_con_velas ? (
          <>
            <SimpleGrid cols={{ base: 2, md: 4 }}>
              <Tarjeta
                titulo="MFE medio"
                valor={mm.mfe_r_medio != null ? r(mm.mfe_r_medio) : pct(mm.mfe_pct_medio)}
                detalle={mm.mfe_r_medio != null ? `${pct(mm.mfe_pct_medio)} del precio` : 'sin Stop: en % del precio'}
                ayuda={AYUDA.mfe}
              />
              <Tarjeta
                titulo="MAE medio"
                valor={mm.mae_r_medio != null ? r(-mm.mae_r_medio) : pct(mm.mae_pct_medio)}
                detalle={mm.mae_r_medio != null ? `${pct(mm.mae_pct_medio)} del precio` : 'sin Stop: en % del precio'}
                ayuda={AYUDA.mae}
              />
              <Tarjeta titulo="Dejado en la mesa" valor={usd(mm.dejado_usd_total ?? 0, false)} detalle="suma de todas" ayuda={AYUDA.dejado} />
              <Tarjeta
                titulo="Ganadoras devueltas"
                valor={pct(mm.pct_devueltas)}
                detalle={`${mm.n_devueltas ?? 0} llegaron a +1R y acabaron en pérdida`}
                ayuda="Operaciones que llegaron a ir +1R a tu favor pero terminaron perdiendo. Un % alto sugiere mover el Stop a breakeven o tomar parciales antes."
              />
            </SimpleGrid>
            <TablaExcursion filas={mm.filas} />
          </>
        ) : null}
      </Stack>
    );
  } else {
    contenido = <TablaGrupos filas={est.grupos[vista]} titulo={TITULO_GRUPO[vista]} />;
  }

  return (
    <Stack gap="sm">
      <SimpleGrid cols={{ base: 2, md: ventaja || spy ? 4 : 3 }}>
        {capital ? (
          <Tarjeta
            titulo="Capital"
            valor={capital.pct ? `${capital.valor} (${capital.pct})` : capital.valor}
            detalle={capital.detalle}
            c={color(capital.crece)}
            ayuda="Tu capital de 💼 Gestión de Riesgo: cada cierre real le suma o le resta su resultado. El % es lo que creció tu cuenta operando en el periodo (sin contar lo que metas o saques). Si filtras por ticker, sector o motivo, es lo que la hicieron crecer solo esas operaciones."
          />
        ) : (
        <Tarjeta
          titulo="Expectativa por operación"
          valor={conPct(usd(t.expectativa_usd), t.expectativa_pct)}
          detalle={t.n_con_r ? `${r(t.expectativa_r)} (${t.n_con_r} con Stop)` : 'R: sin operaciones con Stop'}
          c={color(t.expectativa_usd)}
          ayuda="Lo que ganas de media cada vez que operas (PnL total ÷ operaciones). Positiva = tu forma de operar gana a la larga. Es la cifra más importante del diario. El % es sobre el dinero invertido en las operaciones."
        />
        )}
        <Tarjeta
          titulo="Ganancia media / Pérdida media"
          valor={`${conPct(usd(t.ganancia_media), t.ganancia_media_pct)} / ${conPct(usd(t.perdida_media), t.perdida_media_pct)}`}
          detalle={t.payoff != null ? `Payoff ${t.payoff.toFixed(2)} (gana ${t.payoff.toFixed(2)}× lo que pierde)` : 'Payoff: faltan ganadoras y perdedoras'}
          ayuda="Media de las operaciones ganadoras y de las perdedoras. **Payoff** = ganancia media ÷ |pérdida media|: con payoff 2 basta acertar más de 1 de cada 3 para ganar dinero. El % es sobre el dinero invertido en las ganadoras y en las perdedoras."
        />
        <Tarjeta
          titulo="Máximo drawdown"
          valor={
            t.drawdown.usd > 0
              ? conPct(`-$${t.drawdown.usd.toLocaleString('en-US', { minimumFractionDigits: 2 })}`, t.drawdown.pct != null ? -t.drawdown.pct : null)
              : '$0.00'
          }
          detalle={t.drawdown.usd > 0 ? t.drawdown.fecha : 'sin caídas'}
          c={t.drawdown.usd > 0 ? 'red' : undefined}
          ayuda="La mayor caída de tu curva de ganancia desde un máximo anterior, en $ y en % de (capital + ese máximo). Indica cuánto aguantaste perdiendo antes de recuperar."
        />
        <Tarjeta
          titulo="Rachas"
          valor={`${t.rachas.ganadoras} G / ${t.rachas.perdedoras} P`}
          detalle="mejor racha ganadora / peor perdedora"
          ayuda="Máximo de operaciones seguidas ganadoras y perdedoras (por orden de cierre). Una mala racha larga es normal estadísticamente: saberlo ayuda a no abandonar el plan."
        />
        <Tarjeta
          titulo="Duración media"
          valor={`${minutos(t.duracion_ganadoras_min)} / ${minutos(t.duracion_perdedoras_min)}`}
          detalle="ganadoras / perdedoras"
          ayuda="Tiempo medio entre entrada y salida. Si aguantas las perdedoras mucho más que las ganadoras, suele ser señal de cortar pronto las ganancias y dejar correr las pérdidas."
        />
        <Tarjeta
          titulo="Operaciones con Stop"
          valor={pct(t.pct_con_sl)}
          detalle={`${t.n_con_sl} de ${t.n}`}
          c={t.pct_con_sl != null && t.pct_con_sl < 100 ? 'orange' : undefined}
          ayuda="% de operaciones registradas con Stop Loss inicial. Sin Stop no se sabe cuánto arriesgabas ni se puede medir en R."
        />
        {ventaja ? (
          <Tarjeta
            titulo="¿Ventaja o suerte?"
            valor={mediaVentaja(ventaja)}
            detalle={`${estadoVentaja(ventaja)}${ventaja.unidad === '%' ? ' · en % de lo invertido' : ''}`}
            c={colorVentaja(ventaja)}
            ayuda="Lo que ganas de media por operación y su margen de error (95 %), con todas pesando igual. Si el margen es mayor que la media, el resultado todavía puede ser suerte. Va en R si todas tenían Stop; si no, en % de lo invertido. Que salga ventaja no asegura que siga."
          />
        ) : null}
        {spy ? (
          <Tarjeta
            titulo="Contra el SPY"
            valor={usd(spy.diferencia)}
            detalle={spy.detalle}
            c={color(spy.diferencia)}
            ayuda="Lo que tienes de más o de menos que si ese mismo dinero hubiera estado en el SPY desde el día antes de tu primera entrada hasta tu último cierre. Lo que metes o sacas cuenta igual en los dos. Cuenta todas tus operaciones reales cerradas, sean del marco que sean; las abiertas, no."
          />
        ) : null}
      </SimpleGrid>

      <Accordion variant="contained">
        {/* Siempre con el gris que Mantine solo pone al abrirla o al pasar el ratón. */}
        <Accordion.Item value="analisis" bg="var(--item-filled-color)">
          <Accordion.Control>📊 Análisis del diario (por hora, día, dirección, señal, MFE/MAE…)</Accordion.Control>
          <Accordion.Panel>
            <Stack gap="sm">
              {t.pocas_operaciones ? (
                <Alert color="yellow" variant="light">
                  Solo hay {t.n} {t.n === 1 ? 'operación' : 'operaciones'} en el periodo: con menos de {est.min_fiables} tómalo
                  como orientación, no como conclusión.
                </Alert>
              ) : null}
              <SegmentedControl size="xs" value={vista} onChange={(v) => setVista(v as Vista)} data={VISTAS} aria-label="Análisis" />
              {contenido}
            </Stack>
          </Accordion.Panel>
        </Accordion.Item>
      </Accordion>
    </Stack>
  );
}
