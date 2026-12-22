import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Accordion,
  Alert,
  Button,
  Group,
  Loader,
  MultiSelect,
  Paper,
  SegmentedControl,
  Select,
  SimpleGrid,
  Stack,
  Switch,
  Text,
  Title,
  Tooltip,
} from '@mantine/core';
import { guardarAjustes, obtenerConfig, obtenerPortafolio, validarTickers } from '../api/cliente';
import { MARCOS_TEMPORALES, type ColumnaRadar, type ParametrosPortafolio, type PortafolioResponse } from '../api/tipos';
import { useEventosWs } from '../api/useEventosWs';
import { useMarcoGlobal } from '../marco/useMarcoGlobal';
import { renderAyuda } from '../radar/AyudaMarkdown';
import { TablaRadar } from '../radar/TablaRadar';
import { MenuTabla } from '../tablas/MenuTabla';
import { aplicarFiltrosYOrden } from '../tablas/motorFiltros';
import { useEstadoMenuTabla } from '../tablas/useEstadoMenuTabla';
import { avisosPortafolio, fmtDinero } from './formato';

const CLAVE_PREFS = 'warren.portafolio';
const REFRESCO_MS = 60_000;
const DIRECCIONES = ['Solo compras', 'Solo ventas', 'Compras y ventas'];

const AYUDA_DIRECCION =
  'Qué veredictos entran en el portafolio:\n\n' +
  '- **Solo compras** · activos en COMPRA (posiciones largas).\n' +
  '- **Solo ventas** · activos en VENTA (posiciones cortas).\n' +
  '- **Compras y ventas** · ambos. Una compra y una venta del mismo sector se compensan en parte.\n\n' +
  'Los estados DESACELERANDO, ESPERAR y NEUTRAL nunca entran.';
const AYUDA_MARCO =
  'Con qué marco se toman los veredictos. «Marco global» usa el del menú lateral, el mismo del Cuadro de la ' +
  'pestaña 1. Otro marco se evalúa aparte, con tu misma configuración. Para un portafolio que dure más de unas ' +
  'horas, 1D o 1W tienen más sentido: en 5m los veredictos cambian en minutos.';
const AYUDA_MAX = 'Cuántos activos puede aportar cada sector. Si hay más con veredicto, entran los de mayor Confluencia.';
const AYUDA_INDICES =
  'SPY, QQQ, DIA, IWM y similares no son un sector: siguen al mercado entero (QQQ, sobre todo a la ' +
  'tecnología). Desactivados, no entran en el portafolio.';

const FORMATOS: Record<string, string | null> = {
  Confluencia: '%+.2f',
  Precio: '$%.2f',
  'Inversión $': '$%.2f',
  SL: '$%.2f',
  TP: '$%.2f',
  'Riesgo $': '$%.2f',
  'Peso del riesgo': '%.0f %',
};

const DEFECTO: ParametrosPortafolio = { direccion: 'Solo compras', marco: 'global', max_por_sector: 1, incluir_indices: false };

function prefsIniciales(): ParametrosPortafolio {
  try {
    const p = JSON.parse(window.localStorage.getItem(CLAVE_PREFS) ?? '{}') as Partial<ParametrosPortafolio>;
    return {
      direccion: DIRECCIONES.includes(String(p.direccion)) ? String(p.direccion) : DEFECTO.direccion,
      marco: p.marco === 'global' || (MARCOS_TEMPORALES as readonly string[]).includes(String(p.marco)) ? String(p.marco) : 'global',
      max_por_sector: [1, 2, 3, 4, 5].includes(Number(p.max_por_sector)) ? Number(p.max_por_sector) : 1,
      incluir_indices: Boolean(p.incluir_indices),
    };
  } catch {
    return DEFECTO;
  }
}

function columnas(ids: string[], ayuda: Record<string, string> = {}): ColumnaRadar[] {
  return ids.map((id) => ({ id, etiqueta: id, ayuda: ayuda[id] ?? '', formato: FORMATOS[id] ?? null }));
}

function Kpi({ titulo, valor, delta, ayuda }: { titulo: string; valor: string; delta?: string | null; ayuda?: string }) {
  const cuerpo = (
    <Paper withBorder p="xs" radius="md">
      <Text size="xs" c="dimmed">
        {titulo}
      </Text>
      <Text fw={700} size="xl">
        {valor}
      </Text>
      {delta ? (
        <Text size="xs" c="dimmed">
          {delta}
        </Text>
      ) : null}
    </Paper>
  );
  return ayuda ? (
    <Tooltip label={ayuda} multiline w={320} withArrow openDelay={300}>
      {cuerpo}
    </Tooltip>
  ) : (
    cuerpo
  );
}

interface Props {
  versionAjustes?: number;
  /** Se llama al añadir activos al radar (cambia la configuración guardada). */
  onRadarCambiado?: () => void;
}

export function Portafolio({ versionAjustes = 0, onRadarCambiado }: Props) {
  const { autoRefresh } = useMarcoGlobal();
  const [prefs, setPrefs] = useState<ParametrosPortafolio>(prefsIniciales);
  const [datos, setDatos] = useState<PortafolioResponse | null>(null);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [sugeridosSel, setSugeridosSel] = useState<string[]>([]);
  const [anadiendo, setAnadiendo] = useState(false);
  const [msgRadar, setMsgRadar] = useState<{ color: string; texto: string } | null>(null);
  const [menuPortafolio, setMenuPortafolio] = useEstadoMenuTabla('portafolio');
  const abortRef = useRef<AbortController | null>(null);
  // Petición en curso: una recarga automática no la corta (en Replay, un instante nuevo tarda unos segundos).
  const enCursoRef = useRef(false);

  const cargar = useCallback(
    async (silencioso = false) => {
      if (silencioso && enCursoRef.current) return;
      abortRef.current?.abort();
      const ctrl = new AbortController();
      abortRef.current = ctrl;
      enCursoRef.current = true;
      if (!silencioso) setCargando(true);
      try {
        const r = await obtenerPortafolio(prefs, ctrl.signal);
        setDatos(r);
        setError(null);
      } catch (e) {
        if ((e as Error).name !== 'AbortError') setError(e instanceof Error ? e.message : 'No se pudo cargar.');
      } finally {
        if (abortRef.current === ctrl) enCursoRef.current = false;
        if (!ctrl.signal.aborted) setCargando(false);
      }
    },
    [prefs],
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

  useEffect(() => {
    if (!versionAjustes) return;
    void cargar(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [versionAjustes]);

  useEventosWs({
    onCuadroActualizado: () => {
      if (autoRefresh) void cargar(true);
    },
  });

  const cambiar = (parcial: Partial<ParametrosPortafolio>) => {
    setPrefs((prev) => {
      const nuevo = { ...prev, ...parcial };
      try {
        window.localStorage.setItem(CLAVE_PREFS, JSON.stringify(nuevo));
      } catch {
        // Ignorado.
      }
      return nuevo;
    });
  };

  const anadirAlRadar = async () => {
    if (!sugeridosSel.length) return;
    setAnadiendo(true);
    setMsgRadar(null);
    try {
      const res = await validarTickers(sugeridosSel);
      const ok = res.filter((r) => r.valido).map((r) => r.ticker);
      const malos = res.filter((r) => !r.valido).map((r) => `${r.ticker} (${r.motivo})`);
      if (ok.length) {
        const cfg = await obtenerConfig();
        const actuales = Array.isArray(cfg.config.tickers) ? (cfg.config.tickers as string[]) : [];
        await guardarAjustes({ compartidos: { tickers: [...actuales, ...ok.filter((t) => !actuales.includes(t))] } });
        window.dispatchEvent(new CustomEvent('warren:config-actualizada'));
        onRadarCambiado?.();
      }
      setSugeridosSel([]);
      setMsgRadar({
        color: malos.length ? 'yellow' : 'green',
        texto: [
          ok.length ? `✅ Añadidos a 📡 Activos en Radar: ${ok.join(', ')}. Se descargan desde el siguiente refresco.` : '',
          malos.length ? `No añadidos: ${malos.join(', ')}` : '',
        ]
          .filter(Boolean)
          .join(' · '),
      });
    } catch (e) {
      setMsgRadar({ color: 'red', texto: e instanceof Error ? e.message : 'No se pudieron añadir.' });
    } finally {
      setAnadiendo(false);
    }
  };

  const marcoUi = datos?.marco_interfaz ?? '…';
  const r = datos?.resumen ?? {};
  const gestion = datos?.gestion_riesgo_activa ?? true;
  const avisos = useMemo(() => (datos?.disponible ? avisosPortafolio(datos) : []), [datos]);
  const colsMenuPortafolio = useMemo(
    () => (datos?.columnas ?? []).filter((c) => c !== 'Veredicto').map((c) => ({ id: c, etiqueta: c })),
    [datos],
  );
  const menuPortafolioLimpio = useMemo(
    () => ({
      ord: menuPortafolio.ord.filter((r) => r.col !== 'Veredicto'),
      flt: menuPortafolio.flt.filter((r) => r.col !== 'Veredicto'),
    }),
    [menuPortafolio],
  );
  const obtenerValorPortafolio = useCallback((f: Record<string, unknown>, col: string) => f[col], []);
  const filasPortafolio = useMemo(
    () => aplicarFiltrosYOrden(datos?.filas ?? [], menuPortafolioLimpio, obtenerValorPortafolio),
    [datos, menuPortafolioLimpio, obtenerValorPortafolio],
  );

  return (
    <Stack gap="md">
      <div>
        <Title order={4}>💼 Portafolio diversificado por sectores</Title>
        <Text size="sm" c="dimmed">
          Elige, en cada sector, los activos de tu radar con veredicto y mayor Confluencia. Solo propone: no abre
          posiciones. Cantidad, SL, TP y riesgo salen de tu 💼 Gestión de Riesgo. No es recomendación de inversión.
        </Text>
      </div>

      <Group align="flex-end" gap="md" wrap="wrap">
        <Stack gap={4}>
          <Tooltip label={renderAyuda(AYUDA_DIRECCION)} multiline w={340} withArrow openDelay={300}>
            <Text size="sm" fw={500} w="fit-content">
              Dirección
            </Text>
          </Tooltip>
          <SegmentedControl
            data={DIRECCIONES}
            value={prefs.direccion}
            onChange={(v) => cambiar({ direccion: v })}
            aria-label="Dirección"
          />
        </Stack>
        <Tooltip label={AYUDA_MARCO} multiline w={340} withArrow openDelay={300}>
          <Select
            label="Marco del veredicto"
            w={200}
            allowDeselect={false}
            value={prefs.marco}
            onChange={(v) => v && cambiar({ marco: v })}
            data={[{ value: 'global', label: `Marco global (${marcoUi})` }, ...MARCOS_TEMPORALES.map((m) => ({ value: m, label: m }))]}
          />
        </Tooltip>
        <Tooltip label={AYUDA_MAX} multiline w={300} withArrow openDelay={300}>
          <Select
            label="Máx. por sector"
            w={130}
            allowDeselect={false}
            value={String(prefs.max_por_sector)}
            onChange={(v) => v && cambiar({ max_por_sector: Number(v) })}
            data={['1', '2', '3', '4', '5']}
          />
        </Tooltip>
        <Tooltip label={AYUDA_INDICES} multiline w={300} withArrow openDelay={300}>
          <Switch
            label="Incluir índices"
            checked={prefs.incluir_indices}
            onChange={(e) => cambiar({ incluir_indices: e.currentTarget.checked })}
            mb={8}
          />
        </Tooltip>
        {cargando ? <Loader size="xs" mb={10} /> : null}
      </Group>

      {error ? (
        <Alert color="red" variant="light" title="No se pudo cargar el portafolio">
          {error}
        </Alert>
      ) : null}
      {datos && !datos.disponible ? (
        <Alert color="blue" variant="light">
          {datos.motivo}
        </Alert>
      ) : null}

      {datos?.disponible ? (
        <>
          {datos.modo_replay ? (
            <Alert color="violet" variant="light" py={6}>
              <Text size="xs">
                ⏪ <b>Modo Replay:</b> el portafolio usa los veredictos del instante{' '}
                <b>{datos.replay_ts_iso ? datos.replay_ts_iso.replace('T', ' ').slice(0, 16) + ' NY' : 'actual'}</b>.
              </Text>
            </Alert>
          ) : null}
          <SimpleGrid cols={{ base: 2, md: 4 }}>
            <Kpi
              titulo="Activos"
              valor={String(r.n_activos ?? 0)}
              ayuda={
                `${r.n_candidatos ?? 0} activos del radar tienen un veredicto en la dirección elegida.` +
                (gestion
                  ? ' Con 💼 Gestión de Riesgo activa, un activo del que tu capital no alcanza para comprar al menos una acción (por tu riesgo por operación o tu exposición máxima) pasa a ESPERAR y no entra.'
                  : '')
              }
            />
            <Kpi titulo="Sectores" valor={`${(r.sectores_cubiertos ?? []).length} de ${datos.n_sectores_total}`} />
            <Kpi
              titulo="Riesgo total"
              valor={gestion ? fmtDinero(r.riesgo_total) : '-'}
              delta={gestion && r.riesgo_pct_cuenta != null ? `${r.riesgo_pct_cuenta.toFixed(2)}% de la cuenta` : null}
              ayuda="Lo que perderías si todas las posiciones tocaran su SL a la vez."
            />
            <Kpi titulo="Capital necesario" valor={gestion ? fmtDinero(r.inversion_total) : '-'} />
          </SimpleGrid>

          {(r.n_activos ?? 0) === 0 ? (
            <Alert color="blue" variant="light">
              Ahora ningún activo del radar está en{' '}
              {{ 'Solo compras': 'COMPRA', 'Solo ventas': 'VENTA' }[datos.direccion] ?? 'COMPRA ni VENTA'} en {datos.marco}.
              El portafolio no se rellena con activos sin veredicto: vuelve a mirar cuando cambien las señales, prueba
              otro marco o añade activos de otros sectores al radar.
            </Alert>
          ) : (
            <>
              <MenuTabla
                tablaKey="portafolio"
                columnas={colsMenuPortafolio}
                filas={datos.filas}
                obtenerValor={obtenerValorPortafolio}
                estado={menuPortafolioLimpio}
                onChange={setMenuPortafolio}
              />
              {filasPortafolio.length ? (
                <>
                  {filasPortafolio.length < datos.filas.length ? (
                    <Text size="xs" c="dimmed">
                      Mostrando <b>{filasPortafolio.length}</b> de <b>{datos.filas.length}</b> activos por los filtros de
                      columna. Las cifras de arriba son del portafolio completo.
                    </Text>
                  ) : null}
                  <TablaRadar
                    columnas={columnas(datos.columnas, { 'Peso del riesgo': 'Parte del riesgo total que aporta cada activo.' })}
                    filas={filasPortafolio}
                    umbralEspacioPct={50}
                    umbralEspacioAtr={1.5}
                    etiqueta="Portafolio"
                    deshabilitarOrdenCabecera
                  />
                </>
              ) : (
                <Alert variant="light">Ningún activo del portafolio cumple los filtros de columna actuales.</Alert>
              )}
              {!gestion ? (
                <Text size="xs" c="dimmed">
                  Activa 💼 Gestión de Riesgo para ver cantidad, SL, TP y riesgo de cada activo.
                </Text>
              ) : null}
              {avisos.map((a) => (
                <Alert key={a} color="yellow" variant="light" p="xs">
                  <Text size="sm">{renderAyuda(a)}</Text>
                </Alert>
              ))}
              {datos.direccion === 'Compras y ventas' && gestion && r.riesgo_total ? (
                <Text size="xs" c="dimmed">
                  Riesgo en compras: {fmtDinero(r.riesgo_compras)} · en ventas: {fmtDinero(r.riesgo_ventas)}.
                  {(r.sectores_mixtos ?? []).length
                    ? ` En ${(r.sectores_mixtos ?? []).join(', ')} hay compra y venta a la vez: se compensan en parte.`
                    : ''}
                </Text>
              ) : null}
              <Text size="xs" c="dimmed">
                Sectores distintos no siempre se mueven distinto: en una caída general del mercado, las compras de
                todos los sectores suelen bajar juntas.
              </Text>
            </>
          )}

          <Accordion variant="separated" multiple>
            {datos.descartados.length ? (
              <Accordion.Item value="fuera">
                <Accordion.Control>Con veredicto pero fuera del portafolio ({datos.descartados.length})</Accordion.Control>
                <Accordion.Panel>
                  <TablaRadar
                    columnas={columnas(['Ticker', 'Sector', 'Veredicto', 'Confluencia', 'Motivo'])}
                    filas={datos.descartados}
                    umbralEspacioPct={50}
                    umbralEspacioAtr={1.5}
                    etiqueta="Fuera del portafolio"
                  />
                </Accordion.Panel>
              </Accordion.Item>
            ) : null}
            <Accordion.Item value="radar">
              <Accordion.Control>
                📡 Tu radar por sectores · {datos.n_sectores_total - datos.sectores_faltantes.length} de{' '}
                {datos.n_sectores_total}
              </Accordion.Control>
              <Accordion.Panel>
                <Stack gap="sm">
                  <TablaRadar
                    columnas={columnas(['Sector', 'Activos', 'N'])}
                    filas={datos.radar_por_sector}
                    umbralEspacioPct={50}
                    umbralEspacioAtr={1.5}
                    etiqueta="Radar por sectores"
                  />
                  {datos.sectores_faltantes.length ? (
                    <>
                      <Text size="sm">
                        <b>Sectores sin activos en tu radar:</b> {datos.sectores_faltantes.join(', ')}
                      </Text>
                      {datos.sugerencias.length ? (
                        <Group align="flex-end" gap="xs">
                          <Tooltip
                            label="Ejemplos líquidos de cada sector: su ETF sectorial (XLF, XLE…) y dos acciones grandes. Son ejemplos para cubrir sectores, no una recomendación. Se añaden a 📡 Activos en Radar y se descargan desde el siguiente refresco."
                            multiline
                            w={340}
                            withArrow
                            openDelay={300}
                          >
                            <MultiSelect
                              label="Añadir al radar"
                              placeholder="Elige activos de los sectores que faltan…"
                              data={datos.sugerencias.map((s) => ({ value: s.ticker, label: `${s.ticker} · ${s.sector}` }))}
                              value={sugeridosSel}
                              onChange={setSugeridosSel}
                              style={{ flex: 1, minWidth: 280 }}
                              searchable
                            />
                          </Tooltip>
                          <Button onClick={() => void anadirAlRadar()} loading={anadiendo} disabled={!sugeridosSel.length}>
                            ➕ Añadir al radar
                          </Button>
                        </Group>
                      ) : null}
                    </>
                  ) : null}
                  {msgRadar ? (
                    <Alert color={msgRadar.color} variant="light" p="xs" withCloseButton onClose={() => setMsgRadar(null)}>
                      <Text size="sm">{msgRadar.texto}</Text>
                    </Alert>
                  ) : null}
                </Stack>
              </Accordion.Panel>
            </Accordion.Item>
          </Accordion>
        </>
      ) : null}
    </Stack>
  );
}
