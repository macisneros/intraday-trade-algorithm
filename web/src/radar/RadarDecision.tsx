import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Accordion,
  Alert,
  Badge,
  Button,
  Group,
  Loader,
  MultiSelect,
  Paper,
  SegmentedControl,
  SimpleGrid,
  Stack,
  Text,
  TextInput,
  Title,
} from '@mantine/core';
import { guardarAjustes, obtenerRadar } from '../api/cliente';
import { MARCOS_TEMPORALES, type RadarResponse } from '../api/tipos';
import { useEventosWs } from '../api/useEventosWs';
import { BarraGuardarCache, BotonCargarCache } from '../cache/TickerCache';
import { usePrecargarCache, useTickerCache } from '../cache/useTickerCache';
import { MenuTabla } from '../tablas/MenuTabla';
import { aplicarFiltrosYOrden } from '../tablas/motorFiltros';
import { useEstadoMenuTabla } from '../tablas/useEstadoMenuTabla';
import { FILTROS_VEREDICTO, filtrarFilas, type FiltroVeredicto } from './formato';
import { MapasCalor } from './MapasCalor';
import { PosicionRapida } from './PosicionRapida';
import { TablaRadar } from './TablaRadar';
import { SeccionPreMarket } from '../volumen/SeccionPreMarket';
import { esListaTextos, usePersistente } from '../util/usePersistente';

const CLAVE_MARCO = 'warren.radar.marco';
const REFRESCO_MS = 60_000;

function marcoInicial(): string {
  try {
    const guardado = window.localStorage.getItem(CLAVE_MARCO);
    if (guardado && (MARCOS_TEMPORALES as readonly string[]).includes(guardado)) return guardado;
  } catch {
    // Sin almacenamiento local: se usa el marco por defecto.
  }
  return '5m';
}

function horaNy(epochSeg: number | null): string {
  if (!epochSeg) return '';
  return new Date(epochSeg * 1000).toLocaleString('es', {
    timeZone: 'America/New_York',
    weekday: 'short',
    hour: '2-digit',
    minute: '2-digit',
  });
}

function formatearUsd(valor: number): string {
  return valor.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

function Kpi({ titulo, valor, delta, colorDelta }: { titulo: string; valor: string; delta?: string | null; colorDelta?: string }) {
  return (
    <Paper withBorder p="xs" radius="md">
      <Text size="xs" c="dimmed">
        {titulo}
      </Text>
      <Text fw={700} size="xl">
        {valor}
      </Text>
      {delta ? (
        <Text size="xs" c={colorDelta ?? 'dimmed'}>
          {delta}
        </Text>
      ) : null}
    </Paper>
  );
}

function AvisoSinVistas({ onEncender, cargando }: { onEncender: () => void; cargando: boolean }) {
  return (
    <Stack gap="xs">
      <Alert color="blue" variant="light">
        Todavía no se han añadido vistas: no hay ninguna columna marcada en 👁️ Vistas (⚙️ Ajustes), así que la tabla no
        tiene nada que mostrar.
      </Alert>
      <div>
        <Button size="xs" variant="light" loading={cargando} onClick={onEncender}>
          👁️ Mostrar todas las columnas
        </Button>
      </div>
    </Stack>
  );
}

export function RadarDecision({ versionAjustes = 0 }: { versionAjustes?: number }) {
  const [marco, setMarco] = useState<string>(marcoInicial);
  const [datos, setDatos] = useState<RadarResponse | null>(null);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busqueda, setBusqueda] = useState('');
  const [filtroVer, setFiltroVer] = useState<FiltroVeredicto>('Todos');
  const [menuCuadro, setMenuCuadro] = useEstadoMenuTabla('tab1_ejecucion');
  const [favoritosLocal, setFavoritosLocal] = useState<string[] | null>(null);
  const [tickersCacheFallback, setTickersCacheFallback] = useState<string[]>([]);
  const [guardandoFav, setGuardandoFav] = useState(false);
  const [encendiendoVistas, setEncendiendoVistas] = useState(false);
  const [seccionesAbiertas, setSeccionesAbiertas] = usePersistente<string[]>('warren.radar.secciones', ['heatmaps'], esListaTextos);
  const abortRef = useRef<AbortController | null>(null);
  const { sincronizar: sincronizarCache } = useTickerCache();

  const cargar = useCallback(
    async (silencioso = false) => {
      abortRef.current?.abort();
      const ctrl = new AbortController();
      abortRef.current = ctrl;
      if (!silencioso) setCargando(true);
      try {
        const r = await obtenerRadar(marco, ctrl.signal);
        if (!ctrl.signal.aborted) {
          setDatos(r);
          setFavoritosLocal(r.favoritos);
          const cacheResp = r.tickers_cache ?? [];
          setTickersCacheFallback(cacheResp);
          if (cacheResp.length > 0) sincronizarCache(cacheResp);
          setError(null);
        }
      } catch (e) {
        if (!ctrl.signal.aborted) setError(e instanceof Error ? e.message : 'Error al cargar el radar.');
      } finally {
        if (!ctrl.signal.aborted) setCargando(false);
      }
    },
    [marco, sincronizarCache],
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

  // Tras guardar ajustes: ahora y otra vez cuando el motor ya reevaluó (~3 s).
  useEffect(() => {
    if (!versionAjustes) return;
    void cargar(true);
    const id = window.setTimeout(() => void cargar(true), 5000);
    return () => window.clearTimeout(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [versionAjustes]);

  const cambiarMarco = (m: string) => {
    setMarco(m);
    try {
      window.localStorage.setItem(CLAVE_MARCO, m);
    } catch {
      // Ignorado.
    }
  };

  const tickersDisponibles = useMemo(
    () => (datos ? datos.filas.map((f) => String(f.Ticker ?? '').toUpperCase()).filter(Boolean) : []),
    [datos],
  );

  const favoritosActivos = favoritosLocal ?? datos?.favoritos ?? [];

  const actualizarFavoritos = useCallback(async (nuevos: string[]) => {
    const limpios = Array.from(new Set(nuevos.map((t) => t.trim().toUpperCase()).filter(Boolean)));
    setFavoritosLocal(limpios);
    setGuardandoFav(true);
    try {
      await guardarAjustes({ compartidos: { favoritos_ejecucion: limpios } });
    } catch (e) {
      setError(e instanceof Error ? e.message : 'No se pudieron guardar los favoritos.');
    } finally {
      setGuardandoFav(false);
    }
  }, []);

  usePrecargarCache('tab1_favoritos', {
    opciones: tickersDisponibles,
    disabled: !datos?.disponible || !datos.mostrar_favoritos,
    onAplicar: (tks) => void actualizarFavoritos(tks),
  });

  const encenderTodasLasVistas = async () => {
    setEncendiendoVistas(true);
    try {
      await guardarAjustes({
        compartidos: {
          vistas: {
            ticker: true,
            contexto: true,
            mtf: true,
            estructura: true,
            gestion_riesgo: true,
            volumen: true,
            veredicto: true,
            metricas: true,
          },
        },
      });
      await cargar(true);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'No se pudieron restaurar las columnas.');
    } finally {
      setEncendiendoVistas(false);
    }
  };

  const k = datos?.kpis;
  const filasFiltradas = useMemo(() => {
    if (!datos) return [];
    const base = filtrarFilas(datos.filas, busqueda, filtroVer);
    return aplicarFiltrosYOrden(base, menuCuadro, (f, col) => f[col]);
  }, [datos, busqueda, filtroVer, menuCuadro]);
  const filasFav = datos
    ? favoritosActivos
        .map((tk) => datos.filas.find((f) => String(f.Ticker).toUpperCase() === tk))
        .filter((f): f is NonNullable<typeof f> => Boolean(f))
    : [];
  const sinColumnas = Boolean(datos?.disponible && datos.columnas.length === 0);
  const hayHeatmaps = Boolean(
    datos?.disponible &&
      (datos.heatmap_estrategias?.length ?? 0) > 0 &&
      (datos.heatmap_indicadores?.length ?? 0) > 0,
  );

  return (
    <Stack gap="md">
      <Group justify="space-between" align="flex-end" wrap="wrap">
        <SegmentedControl
          value={marco}
          onChange={cambiarMarco}
          data={MARCOS_TEMPORALES.map((m) => ({ label: m, value: m }))}
          aria-label="Marco temporal"
        />
        <Group gap="xs">
          {cargando && <Loader size="xs" />}
          {datos?.descargado_en ? (
            <Text size="xs" c="dimmed">
              Velas: {horaNy(datos.descargado_en)} NY
            </Text>
          ) : null}
          {datos && (
            <Badge variant="dot" color={datos.motor_activo ? 'green' : 'red'} size="sm">
              {datos.motor_activo ? 'Motor activo' : 'Motor detenido'}
            </Badge>
          )}
        </Group>
      </Group>

      {error && (
        <Alert color="red" variant="light" title="No se pudo cargar el radar" withCloseButton onClose={() => setError(null)}>
          {error}
        </Alert>
      )}

      {k && (
        <SimpleGrid cols={{ base: 2, sm: 5 }} spacing="xs">
          <Kpi titulo="Marco" valor={k.marco} />
          <Kpi
            titulo="🟢 Compras"
            valor={String(k.compras)}
            delta={k.compras_desacelerando > 0 ? `${k.compras_desacelerando} desacelerando` : null}
            colorDelta="orange"
          />
          <Kpi
            titulo="🔴 Ventas"
            valor={String(k.ventas)}
            delta={k.ventas_desacelerando > 0 ? `${k.ventas_desacelerando} desacelerando` : null}
            colorDelta="orange"
          />
          <Kpi titulo="Líder RVOL" valor={`${k.lider_rvol} ${k.rvol_top.toFixed(1)}x`} />
          <Kpi
            titulo="Riesgo / op."
            valor={k.gestion_riesgo_activa ? `$${formatearUsd(k.riesgo_por_op)}` : 'Off'}
            delta={k.riesgo_delta}
            colorDelta={k.riesgo_alto ? 'red' : 'dimmed'}
          />
        </SimpleGrid>
      )}

      {datos && !datos.disponible && (
        <Alert color="yellow" variant="light" title={`Radar ${datos.marco} no disponible`}>
          {datos.motivo}
        </Alert>
      )}

      <SeccionPreMarket onRadarCambiado={() => void cargar(true)} />

      {datos?.disponible && datos.mostrar_favoritos && (
        <Stack gap="xs">
          <Title order={4}>⭐ Favoritos</Title>
          <Group gap="xs" align="flex-end" wrap="nowrap">
            <MultiSelect
              label="Selecciona activos para fijar en Favoritos:"
              placeholder="Elige activos…"
              data={tickersDisponibles}
              value={favoritosActivos}
              onChange={(v) => void actualizarFavoritos(v)}
              searchable
              clearable
              disabled={guardandoFav}
              size="xs"
              style={{ flex: 1 }}
            />
            <BotonCargarCache
              opciones={tickersDisponibles}
              disabled={guardandoFav}
              tickersFallback={tickersCacheFallback}
              onCargar={(tks) => void actualizarFavoritos(tks)}
              ariaLabel="Cargar favoritos desde caché"
            />
          </Group>

          {sinColumnas ? (
            <AvisoSinVistas onEncender={() => void encenderTodasLasVistas()} cargando={encendiendoVistas} />
          ) : filasFav.length === 0 ? (
            <Alert color="blue" variant="light">
              Todavía no hay favoritos
            </Alert>
          ) : (
            <TablaRadar
              etiqueta="Favoritos"
              columnas={datos.columnas}
              filas={filasFav}
              umbralEspacioPct={datos.umbral_espacio_pct}
              umbralEspacioAtr={datos.umbral_espacio_atr}
              pieTabla={(vis) => (
                <BarraGuardarCache
                  tickersVisibles={vis.map((f) => String(f.Ticker ?? '').toUpperCase()).filter(Boolean)}
                  origen="Favoritos"
                  tickersCacheFallback={tickersCacheFallback}
                />
              )}
            />
          )}
        </Stack>
      )}

      {datos?.disponible && datos.mostrar_cuadro && (
        <Stack gap="xs">
          <Title order={4}>Cuadro Detallado de Ejecución y Sizing</Title>
          {datos.aviso_capital &&
            (datos.aviso_capital.nivel === 'warning' ? (
              <Alert color="orange" variant="light">
                {datos.aviso_capital.texto}
              </Alert>
            ) : (
              <Text size="xs" c="dimmed">
                {datos.aviso_capital.texto}
              </Text>
            ))}
          {datos.posiciones_en_radar && (
            <Text size="xs" c="dimmed">
              {datos.posiciones_en_radar}
            </Text>
          )}
          {sinColumnas ? (
            <AvisoSinVistas onEncender={() => void encenderTodasLasVistas()} cargando={encendiendoVistas} />
          ) : (
            <>
              <Group gap="xs" wrap="wrap">
                <TextInput
                  size="xs"
                  placeholder="Buscar activo…"
                  value={busqueda}
                  onChange={(e) => setBusqueda(e.currentTarget.value)}
                  aria-label="Buscar activo"
                  w={180}
                />
                <SegmentedControl
                  size="xs"
                  value={filtroVer}
                  onChange={(v) => setFiltroVer(v as FiltroVeredicto)}
                  data={[...FILTROS_VEREDICTO]}
                  aria-label="Filtrar por veredicto"
                />
              </Group>
              <MenuTabla
                tablaKey="tab1_ejecucion"
                columnas={datos.columnas}
                filas={datos.filas}
                obtenerValor={(f, col) => f[col]}
                estado={menuCuadro}
                onChange={setMenuCuadro}
                tickersCacheFallback={tickersCacheFallback}
              />
              {filasFiltradas.length === 0 ? (
                <Alert color="blue" variant="light">
                  Ningún activo cumple los filtros actuales en el cuadro de ejecución.
                </Alert>
              ) : (
                <TablaRadar
                  etiqueta="Cuadro Detallado de Ejecución y Sizing"
                  columnas={datos.columnas}
                  filas={filasFiltradas}
                  umbralEspacioPct={datos.umbral_espacio_pct}
                  umbralEspacioAtr={datos.umbral_espacio_atr}
                  paginar
                  pieTabla={(vis, ord) => (
                    <BarraGuardarCache
                      tickersVisibles={vis.map((f) => String(f.Ticker ?? '').toUpperCase()).filter(Boolean)}
                      tickersCompletos={ord.map((f) => String(f.Ticker ?? '').toUpperCase()).filter(Boolean)}
                      origen="Cuadro Detallado"
                      tickersCacheFallback={tickersCacheFallback}
                    />
                  )}
                />
              )}
            </>
          )}
        </Stack>
      )}

      {datos?.disponible && (
        <Accordion multiple value={seccionesAbiertas} onChange={setSeccionesAbiertas} variant="separated">
          <Accordion.Item value="pos_rapida">
            <Accordion.Control>📌 Registrar posición rápida desde el tablero</Accordion.Control>
            <Accordion.Panel>
              {seccionesAbiertas.includes('pos_rapida') && (
                <PosicionRapida
                  filas={datos.filas}
                  gestionRiesgoActiva={datos.gestion_riesgo_activa ?? true}
                  permitirFraccionadas={datos.permitir_fraccionadas ?? false}
                  capitalCuenta={datos.capital_cuenta ?? 25000}
                  exposicionMaxPct={datos.exposicion_max_pct ?? 50}
                  capitalDisponible={datos.capital_disponible ?? null}
                  enHorarioRegular={datos.en_horario_regular ?? true}
                  motivoHorario={datos.motivo_horario ?? ''}
                  limiteDiarioAlcanzado={datos.limite_diario_alcanzado ?? false}
                  limiteDiarioMotivos={datos.limite_diario_motivos ?? []}
                  onRegistrada={() => void cargar(true)}
                />
              )}
            </Accordion.Panel>
          </Accordion.Item>

          {hayHeatmaps && (
            <Accordion.Item value="heatmaps">
              <Accordion.Control>🗺️ Matriz de votos y salud (mapas de calor)</Accordion.Control>
              <Accordion.Panel>
                {seccionesAbiertas.includes('heatmaps') && (
                  <MapasCalor
                    colsEst={datos.heatmap_estrategias_cols ?? []}
                    filasEst={datos.heatmap_estrategias ?? []}
                    colsInd={datos.heatmap_indicadores_cols ?? []}
                    filasInd={datos.heatmap_indicadores ?? []}
                    favoritos={favoritosActivos}
                    tickersCacheFallback={tickersCacheFallback}
                  />
                )}
              </Accordion.Panel>
            </Accordion.Item>
          )}
        </Accordion>
      )}

      <Text size="xs" c="dimmed">
        No es recomendación de inversión.
      </Text>
    </Stack>
  );
}
