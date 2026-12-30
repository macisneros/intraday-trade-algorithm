import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Accordion,
  Alert,
  Group,
  Loader,
  MultiSelect,
  Paper,
  SimpleGrid,
  Stack,
  Text,
  Title,
  UnstyledButton,
} from '@mantine/core';
import { guardarAjustes, obtenerRadar, obtenerRadarPorPasos } from '../api/cliente';
import { EVENTO_POSICIONES_CAMBIADAS } from '../basico/recargaSenales';
import { type FilaRadar, type RadarResponse } from '../api/tipos';
import { useEventosWs } from '../api/useEventosWs';
import { BarraGuardarCache, BotonCargarCache } from '../cache/TickerCache';
import { usePrecargarCache, useTickerCache } from '../cache/useTickerCache';
import { MenuTabla } from '../tablas/MenuTabla';
import { COL_SECTOR, useSectorEnMenu } from '../sectores/useSectorEnMenu';
import { aplicarFiltrosYOrden } from '../tablas/motorFiltros';
import { useEstadoMenuTabla } from '../tablas/useEstadoMenuTabla';
import { BotonColumnas } from './BotonColumnas';
import { EstrellaFavorito } from './EstrellaFavorito';
import { MapasCalor } from './MapasCalor';
import { PosicionRapida } from './PosicionRapida';
import { filasPorPagina } from './paginacion';
import { TablaRadar } from './TablaRadar';
import { useCompararIA } from './useCompararIA';
import { alternar, useVistaRadar, type SeccionRadar } from './vistaRadar';
import { SeccionPreMarket } from '../volumen/SeccionPreMarket';
import { useMarcoGlobal } from '../marco/useMarcoGlobal';
import { esListaTextos, usePersistente } from '../util/usePersistente';
import { useRecargaVisible } from '../util/pestanaActiva';

const REFRESCO_MS = 60_000;
/** Columnas que llegan un momento después que los veredictos. */
const COLS_CON_PROB = ['Prob_1R', 'Entrada'];
const CUADRO = 'Cuadro Detallado de Ejecución y Sizing';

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

/** Título de una tabla que se pliega al pulsarlo. */
function TituloPlegable({ plegada, onAlternar, children }: { plegada: boolean; onAlternar: () => void; children: string }) {
  return (
    <Title order={4}>
      <UnstyledButton style={{ font: 'inherit' }} onClick={onAlternar} aria-expanded={!plegada}>
        <span>{children}</span> {plegada ? '▸' : '▾'}
      </UnstyledButton>
    </Title>
  );
}

const CLAVE_VISIBLES = 'warren.visibles.cuadro';

function leerVisibles(): string[] {
  try {
    return (window.sessionStorage.getItem(CLAVE_VISIBLES) ?? '').split(',').filter(Boolean);
  } catch {
    return [];
  }
}

export function RadarDecision({ versionAjustes = 0 }: { versionAjustes?: number }) {
  const { marco, autoRefresh } = useMarcoGlobal();
  const [datos, setDatos] = useState<RadarResponse | null>(null);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [menuCuadro, setMenuCuadro] = useEstadoMenuTabla('tab1_ejecucion');
  const [favoritosLocal, setFavoritosLocal] = useState<string[] | null>(null);
  const [tickersCacheFallback, setTickersCacheFallback] = useState<string[]>([]);
  const [guardandoFav, setGuardandoFav] = useState(false);
  const [vista, setVista] = useVistaRadar();
  const [seccionesAbiertas, setSeccionesAbiertas] = usePersistente<string[]>('warren.radar.secciones', ['heatmaps'], esListaTextos);
  const abortRef = useRef<AbortController | null>(null);
  // Petición en curso: una recarga automática no la corta (en Replay, un instante nuevo tarda unos segundos).
  const enCursoRef = useRef(false);
  const completosRef = useRef<RadarResponse | null>(null);
  // Si la tabla se filtra u ordena por la Prob. Éxito se espera a tenerla: si no, las filas saltarían al llegar.
  const esperarProbRef = useRef(false);
  esperarProbRef.current = [...menuCuadro.flt, ...menuCuadro.ord].some((r) => COLS_CON_PROB.includes(r.col));
  // Activos a la vista en el Cuadro: se calculan los primeros. Con filtros u orden hacen falta todos para saberlos.
  // Se recuerdan con la página de la tabla: al recargar en la 3 se adelantan los de la 3, no los de la 1.
  const [visiblesIniciales] = useState(leerVisibles);
  const visiblesRef = useRef<string[]>(visiblesIniciales);
  const guardarVisibles = useCallback((tks: string[]) => {
    visiblesRef.current = tks;
    try {
      window.sessionStorage.setItem(CLAVE_VISIBLES, tks.join(','));
    } catch {
      // Sin almacenamiento: al recargar se adelantan los primeros.
    }
  }, []);
  const conReglas = menuCuadro.flt.length + menuCuadro.ord.length > 0;
  const conReglasRef = useRef(false);
  conReglasRef.current = conReglas;
  const { sincronizar: sincronizarCache } = useTickerCache();
  // Favoritos guardándose y versión del último cambio: una recarga pedida antes de guardarlos no debe
  // devolver en pantalla los favoritos viejos.
  const favPendientesRef = useRef(0);
  const favVersionRef = useRef(0);

  const cargar = useCallback(
    async (silencioso = false, cortar = false) => {
      if (silencioso && enCursoRef.current && !cortar) return;
      const favVersion = favVersionRef.current;
      abortRef.current?.abort();
      const ctrl = new AbortController();
      abortRef.current = ctrl;
      enCursoRef.current = true;
      if (!silencioso) setCargando(true);
      const recibir = (r: RadarResponse) => {
        if (ctrl.signal.aborted) return;
        if (!r.parcial && !r.prob_pendiente) completosRef.current = r;
        setDatos(r);
        if (favPendientesRef.current === 0 && favVersionRef.current === favVersion) setFavoritosLocal(r.favoritos);
        const cacheResp = r.tickers_cache ?? [];
        setTickersCacheFallback(cacheResp);
        sincronizarCache(cacheResp);
        setError(null);
        setCargando(false);
      };
      try {
        // Las recargas automáticas dejan la tabla anterior hasta tener la nueva entera.
        if (silencioso || esperarProbRef.current)
          recibir(await obtenerRadar(marco, ctrl.signal, { enSegundoPlano: silencioso && !cortar }));
        else {
          const aLaVista = conReglasRef.current ? undefined : { tickers: visiblesRef.current, primeros: filasPorPagina(CUADRO) };
          await obtenerRadarPorPasos(marco, ctrl.signal, recibir, { aLaVista });
        }
      } catch (e) {
        if (!ctrl.signal.aborted) {
          setError(e instanceof Error ? e.message : 'Error al cargar el radar.');
          // Si falló a medias, vuelve lo último completo: no se quedan filas en «Calculando…».
          setDatos((d) => (d?.parcial || d?.prob_pendiente ? completosRef.current : d));
        }
      } finally {
        if (abortRef.current === ctrl) enCursoRef.current = false;
        if (!ctrl.signal.aborted) setCargando(false);
      }
    },
    [marco, sincronizarCache],
  );

  useEffect(() => {
    void cargar();
    return () => {
      abortRef.current?.abort();
    };
  }, [cargar]);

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

  // Posición abierta, cerrada o borrada (en cualquier pestaña): el registro rápido no debe ofrecer sumarle a una que ya
  // no está. Se corta la recarga en curso, si la hay: puede traer aún las de antes.
  useEffect(() => {
    const onPosiciones = () => siVisible(() => void cargar(true, true));
    window.addEventListener(EVENTO_POSICIONES_CAMBIADAS, onPosiciones);
    return () => window.removeEventListener(EVENTO_POSICIONES_CAMBIADAS, onPosiciones);
  }, [cargar, siVisible]);

  // Tras guardar ajustes: ahora y otra vez cuando el motor ya reevaluó (~3 s).
  useEffect(() => {
    if (!versionAjustes) return;
    void cargar(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [versionAjustes]);

  const tickersDisponibles = useMemo(
    () => (datos ? datos.filas.map((f) => String(f.Ticker ?? '').toUpperCase()).filter(Boolean) : []),
    [datos],
  );

  const favoritosActivos = useMemo(() => favoritosLocal ?? datos?.favoritos ?? [], [favoritosLocal, datos?.favoritos]);

  const actualizarFavoritos = useCallback(async (nuevos: string[]) => {
    const limpios = Array.from(new Set(nuevos.map((t) => t.trim().toUpperCase()).filter(Boolean)));
    setFavoritosLocal(limpios);
    setGuardandoFav(true);
    favVersionRef.current += 1;
    favPendientesRef.current += 1;
    try {
      await guardarAjustes({ compartidos: { favoritos_ejecucion: limpios } });
      window.dispatchEvent(new CustomEvent('warren:config-actualizada'));
    } catch (e) {
      setError(e instanceof Error ? e.message : 'No se pudieron guardar los favoritos.');
    } finally {
      favPendientesRef.current -= 1;
      setGuardandoFav(favPendientesRef.current > 0);
    }
  }, []);

  // ⭐ En el Cuadro, la estrella junto al nombre añade o quita el activo de Favoritos.
  const estrellaEnCelda = useCallback(
    (columna: string, ticker: string) =>
      columna === 'Ticker' && ticker ? (
        <EstrellaFavorito
          ticker={ticker}
          favorito={favoritosActivos.includes(ticker)}
          onAlternar={(t) =>
            void actualizarFavoritos(
              favoritosActivos.includes(t) ? favoritosActivos.filter((f) => f !== t) : [...favoritosActivos, t],
            )
          }
        />
      ) : null,
    [favoritosActivos, actualizarFavoritos],
  );

  usePrecargarCache('tab1_favoritos', {
    opciones: tickersDisponibles,
    disabled: !datos?.disponible,
    onAplicar: (tks) => void actualizarFavoritos(tks),
  });

  const columnasVis = useMemo(() => (datos?.columnas ?? []).filter((c) => !vista.ocultas.includes(c.id)), [datos, vista.ocultas]);
  const plegar = (s: SeccionRadar) => setVista({ ...vista, plegadas: alternar(vista.plegadas, [s], !vista.plegadas.includes(s)) });
  const cuadroPlegado = vista.plegadas.includes('cuadro');
  const favoritosPlegados = vista.plegadas.includes('favoritos');
  const botonColumnas = <BotonColumnas columnas={datos?.columnas ?? []} ocultas={vista.ocultas} onChange={(ocultas) => setVista({ ...vista, ocultas })} />;

  const k = datos?.kpis;
  const parcial = Boolean(datos?.parcial);
  // El registro rápido elige entre todos los activos: sigue con los últimos completos mientras se calculan.
  const filasCompletasRef = useRef<FilaRadar[]>([]);
  if (datos && !parcial) filasCompletasRef.current = datos.filas;
  /** Junto a 🎛️ Filtros y 👁️ Columnas, donde el Cuadro pone sus botones de barrer y de la IA. */
  const [ranuraCuadro, setRanuraCuadro] = useState<HTMLElement | null>(null);
  const comparar = useCompararIA(filasCompletasRef.current, Boolean(datos?.modo_replay));
  const sector = useSectorEnMenu(datos?.filas, (f) => f.Ticker);
  const valorCuadro = useCallback((f: FilaRadar, col: string) => (col === COL_SECTOR ? sector.de(f.Ticker) : f[col]), [sector]);
  const filasFiltradas = useMemo(() => {
    if (!datos) return [];
    // Mientras se calcula la Prob. Éxito, sin sus filtros ni su orden: dejarían la tabla vacía.
    const conDato = <R extends { col: string }>(reglas: R[]) => (datos.prob_pendiente ? reglas.filter((r) => !COLS_CON_PROB.includes(r.col)) : reglas);
    const { ord, flt } = sector.reglas(menuCuadro);
    return aplicarFiltrosYOrden(datos.filas, { ord: conDato(ord), flt: conDato(flt) }, valorCuadro);
  }, [datos, menuCuadro, sector, valorCuadro]);
  const filasFav = datos
    ? favoritosActivos
        .map((tk) => datos.filas.find((f) => String(f.Ticker).toUpperCase() === tk))
        .filter((f): f is NonNullable<typeof f> => Boolean(f))
    : [];
  // Favoritos y el Cuadro llevan cada uno su 📏 Barrido.
  const barrido = useMemo(
    () => (datos ? { marco: datos.marco, clave: String(versionAjustes), enReplay: Boolean(datos.modo_replay) } : undefined),
    [datos, versionAjustes],
  );
  const hayHeatmaps = Boolean(
    datos?.disponible &&
      (parcial || ((datos.heatmap_estrategias?.length ?? 0) > 0 && (datos.heatmap_indicadores?.length ?? 0) > 0)),
  );

  return (
    <Stack gap="md">
      {cargando && !datos && (
        <Group justify="flex-end">
          <Loader size="xs" />
        </Group>
      )}

      {error && (
        <Alert color="red" variant="light" title="No se pudo cargar el radar" withCloseButton onClose={() => setError(null)}>
          {error}
        </Alert>
      )}

      {parcial && (
        <SimpleGrid cols={{ base: 2, sm: 5 }} spacing="xs" aria-busy="true">
          <Kpi titulo="Marco" valor={datos?.marco ?? marco} />
          {['🟢 Compras', '🔴 Ventas', 'Líder RVOL', 'Riesgo / op.'].map((t) => (
            <Kpi key={t} titulo={t} valor="-" />
          ))}
        </SimpleGrid>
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
        <Alert
          color={datos.radar_vacio ? 'blue' : 'yellow'}
          variant="light"
          title={datos.radar_vacio ? undefined : `Radar ${datos.marco} no disponible`}
        >
          {datos.motivo}
        </Alert>
      )}

      <SeccionPreMarket onRadarCambiado={() => void cargar(true)} />

      {datos?.disponible && (
        <Stack gap="xs">
          <Group gap="sm">
            <TituloPlegable plegada={favoritosPlegados} onAlternar={() => plegar('favoritos')}>
              ⭐ Favoritos
            </TituloPlegable>
            {/* Va junto a los filtros del Cuadro; con él plegado, aquí. */}
            {cuadroPlegado && !favoritosPlegados && botonColumnas}
          </Group>
          {!favoritosPlegados && (
            <>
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

              {filasFav.length === 0 ? (
                <Alert color="blue" variant="light">
                  Todavía no hay favoritos
                </Alert>
              ) : (
                <TablaRadar
                  etiqueta="Favoritos"
                  columnas={columnasVis}
                  filas={filasFav}
                  umbralEspacioPct={datos.umbral_espacio_pct}
                  umbralEspacioAtr={datos.umbral_espacio_atr}
                  barrido={barrido}
                  junto={comparar.boton}
                  encima={comparar.barra(filasFav)}
                  accion={comparar.columna}
                  pieTabla={(vis) => (
                    <BarraGuardarCache
                      tickersVisibles={vis.map((f) => String(f.Ticker ?? '').toUpperCase()).filter(Boolean)}
                      origen="Favoritos"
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
        <Stack gap="xs">
          <TituloPlegable plegada={cuadroPlegado} onAlternar={() => plegar('cuadro')}>
            Cuadro Detallado de Ejecución y Sizing
          </TituloPlegable>
          {!cuadroPlegado && (
            <>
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
              <MenuTabla
                tablaKey="tab1_ejecucion"
                columnas={sector.columnas(datos.columnas)}
                filas={datos.filas}
                obtenerValor={valorCuadro}
                estado={menuCuadro}
                onChange={setMenuCuadro}
                tickersCacheFallback={tickersCacheFallback}
                junto={
                  <>
                    {botonColumnas}
                    <div ref={setRanuraCuadro} />
                  </>
                }
              />
              {parcial && conReglas ? (
                <Alert color="blue" variant="light">
                  ⏳ Calculando los {datos.filas.length} activos para filtrar y ordenar…
                </Alert>
              ) : filasFiltradas.length === 0 ? (
                <Alert color="blue" variant="light">
                  Ningún activo cumple los filtros actuales en el cuadro de ejecución.
                </Alert>
              ) : (
                <TablaRadar
                  etiqueta={CUADRO}
                  onVisibles={guardarVisibles}
                  enCelda={estrellaEnCelda}
                  ayudaTicker="Pulsa la ☆ junto a un nombre para añadirlo a ⭐ Favoritos, y la ★ para quitarlo."
                  columnas={columnasVis}
                  filas={filasFiltradas}
                  umbralEspacioPct={datos.umbral_espacio_pct}
                  umbralEspacioAtr={datos.umbral_espacio_atr}
                  paginar
                  deshabilitarOrdenCabecera
                  barrido={barrido}
                  junto={comparar.boton}
                  encima={comparar.barra(filasFiltradas)}
                  ranura={ranuraCuadro}
                  accion={comparar.columna}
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
              {seccionesAbiertas.includes('pos_rapida') && filasCompletasRef.current.length > 0 && (
                <PosicionRapida
                  filas={filasCompletasRef.current}
                  gestionRiesgoActiva={datos.gestion_riesgo_activa ?? true}
                  permitirFraccionadas={datos.permitir_fraccionadas ?? false}
                  capitalCuenta={datos.capital_cuenta ?? 25000}
                  exposicionMaxPct={datos.exposicion_max_pct ?? 50}
                  capitalDisponible={datos.capital_disponible ?? null}
                  enHorarioRegular={datos.en_horario_regular ?? true}
                  motivoHorario={datos.motivo_horario ?? ''}
                  limiteDiarioAlcanzado={datos.limite_diario_alcanzado ?? false}
                  limiteDiarioMotivos={datos.limite_diario_motivos ?? []}
                  modoReplay={datos.modo_replay ?? false}
                  replayOperacionesFicticias={datos.replay_operaciones_ficticias ?? false}
                  replayTsIso={datos.replay_ts_iso ?? ''}
                  onRegistrada={() => void cargar(true)}
                  conPlanEntrada
                  abiertas={datos.posiciones_basico ?? []}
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
                    resumen={datos.resumen_filas ?? datos.filas}
                    favoritos={favoritosActivos}
                    tickersCacheFallback={tickersCacheFallback}
                    calculando={parcial}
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
