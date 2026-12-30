import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ActionIcon,
  Alert,
  Badge,
  Button,
  Checkbox,
  Chip,
  Group,
  Loader,
  MultiSelect,
  Paper,
  SegmentedControl,
  Select,
  Stack,
  Text,
  Title,
  Tooltip,
} from '@mantine/core';
import {
  cerrarAvisoGraficoApi,
  guardarListaGraficoApi,
  obtenerGrafico,
  obtenerListaGraficoApi,
  obtenerRadar,
  obtenerRadarPorPasos,
} from '../api/cliente';
import { useMarcoGlobal } from '../marco/useMarcoGlobal';
import { useModoInterfaz } from '../modo/useModoInterfaz';
import { direccionDe } from '../basico/semaforo';
import { EVENTO_VER_GRAFICO, guardarActivoGrafico, leerActivoGrafico } from '../basico/seleccionGrafico';
import { PanelSenalGrafico } from '../basico/PanelSenalGrafico';
import { CargaGrande } from '../basico/CargaGrande';
import { EVENTO_POSICIONES_CAMBIADAS } from '../basico/recargaSenales';
import { actualizarSeguimiento, leerSeguimiento, type Seguimiento } from '../basico/seguimientoSenal';
import { type AvisoGrafico, type GraficoResponse, type RadarResponse } from '../api/tipos';
import { useEventosWs } from '../api/useEventosWs';
import { BotonCargarCache } from '../cache/TickerCache';
import { usePrecargarCache } from '../cache/useTickerCache';
import { TablaRadar } from '../radar/TablaRadar';
import { SelectorSectores } from '../sectores/SelectorSectores';
import { filtrarPorSector, POR_SECTOR, useSectores } from '../sectores/sectores';
import { conFecha, cuentaAtras, esMarcoDias, filaConEspacio, horaDeVela, sinCompararConSpy, textoRecorrido, type GraficoInferior, type SenalGrafico, type VelaSupuesta } from './formato';
import { GraficoVelas, type CapasGrafico } from './GraficoVelas';
import { PanelVelaFantasma, type ResultadoFantasma } from './PanelVelaFantasma';
import { EVENTO_VER_ACTIVO, tomarPeticionActivo } from './pedirActivo';
import { EVENTO_VER_BARRIDO, tomarPeticionBarrido } from './pedirBarrido';
import { usePrecioEnVivo } from './usePrecioEnVivo';
import { clasePar, textoPrecio } from '../util/pares';
import { useRecargaVisible } from '../util/pestanaActiva';
import { resumenOperacion } from './operacion';
import { resumenVale } from './vale';
import { gananciaAbierta, tituloDeActivo, useTituloPestana } from './tituloPestana';
import { BotonIA } from '../ia/BotonIA';

const CLAVE_PREFS = 'warren.grafico';
const REFRESCO_MS = 60_000;
const REINTENTO_RADAR_MS = 10_000;
const NINGUNA: string[] = [];
const MODOS = ['Todos los activos', 'Favoritos', POR_SECTOR, 'Lista personalizada'] as const;
type Modo = (typeof MODOS)[number];
// Respaldo si la API aún no manda `resumen_columnas` (mismo orden que Streamlit encima de la gráfica).
const COLS_RESUMEN = ['Regimen', 'Setup', 'Divergencia', 'Ext_ATR', 'Espacio', 'Impulso', 'RVOL', 'ATR', 'Confluencia', 'Prob_1R', 'Veredicto'];
const AYUDA_R_ESPACIO =
  '1R: distancia en dólares por acción entre el precio y el Stop Loss (calculado con el método de Stop Loss del marco). ' +
  'Es la unidad con la que se mide el **Espacio**.';

const AYUDA_ZOOM = 'Rueda del ratón = zoom · arrastrar = desplazar, como en TradingView.';
const FILA_FANTASMA = '👻';
const AYUDA_VELA =
  'Con qué vela se calcula cada fila. **Ahora**: la última vela cerrada (o la que está en curso, si marcas «Precio en vivo»). ' +
  '**👻**: la vela en curso si cerrara al precio que pones en la vela fantasma.';

const AYUDA_HTF =
  'Dibuja el máximo o mínimo del día anterior (1D), de la semana anterior (1W) o del mes anterior (1M) cuando ' +
  'el precio está a 3 ATR o menos. Por encima del precio es Resistencia; por debajo, Soporte. Es informativo: ' +
  'en las simulaciones el precio no rebota más en estos niveles que en otros sitios.';
const AYUDA_RECORRIDO =
  'Distancia entre el máximo y el mínimo de toda la sesión, comparada con lo que este activo suele moverse en un día (su ATR ' +
  'diario de 14 días, sin contar el de hoy). Cerca del 100% ya hizo lo de un día normal y suele quedar menos espacio, ' +
  'aunque algunos días lo supera de largo. No dice hacia dónde irá. El salto de apertura no cuenta en lo recorrido, ' +
  'pero sí en el ATR.';
const AYUDA_PERFIL =
  'Muestra a la derecha de las velas cuánto volumen se negoció en cada precio en las últimas 120 velas (en 5m–4h, ' +
  'solo horario normal 9:30–16:00, con velas de 5m). POC (amarillo) es el precio con más volumen; VAH–VAL (azul) ' +
  'es la zona donde se hizo el 70% del volumen.';

const CAPAS_BASICO: CapasGrafico = { vwap: false, bandas: false, ema9: false, ema21: false, supertrend: false };

interface Prefs {
  modo: Modo;
  ticker: string;
  lista: string[];
  sectores: string[];
  nivelesHtf: boolean;
  perfil: boolean;
  soloActivoAvisos: boolean;
  enVivo: boolean;
  /** 📏 El barrido se repite solo con cada precio en vivo. */
  barridoVivo: boolean;
  capas: CapasGrafico;
  inferior: GraficoInferior;
  desdeFecha: string;
  desdeHora: string;
  hastaFecha: string;
  hastaHora: string;
}

const DEFECTO: Prefs = {
  modo: 'Todos los activos',
  ticker: '',
  lista: [],
  sectores: [],
  nivelesHtf: true,
  perfil: false,
  soloActivoAvisos: false,
  enVivo: false,
  barridoVivo: true,
  capas: { vwap: false, bandas: false, ema9: false, ema21: false, supertrend: false },
  inferior: 'volumen',
  desdeFecha: '',
  desdeHora: '',
  hastaFecha: '',
  hastaHora: '',
};

const INFERIORES_VALIDOS: readonly GraficoInferior[] = ['volumen', 'squeeze', 'votos', 'confluencia', 'atr', 'rvol', 'fuerza', 'operacion', 'vale'];

function prefsIniciales(): Prefs {
  try {
    const p = JSON.parse(window.localStorage.getItem(CLAVE_PREFS) ?? '{}') as Partial<Prefs>;
    return {
      modo: (MODOS as readonly string[]).includes(String(p.modo)) ? (p.modo as Modo) : DEFECTO.modo,
      ticker: typeof p.ticker === 'string' ? p.ticker : '',
      lista: Array.isArray(p.lista) ? p.lista.map(String) : [],
      sectores: Array.isArray(p.sectores) ? p.sectores.map(String) : [],
      nivelesHtf: p.nivelesHtf ?? true,
      perfil: Boolean(p.perfil),
      soloActivoAvisos: Boolean(p.soloActivoAvisos),
      enVivo: Boolean(p.enVivo),
      barridoVivo: p.barridoVivo ?? true,
      capas: { ...DEFECTO.capas, ...(p.capas ?? {}) },
      inferior: INFERIORES_VALIDOS.includes(p.inferior as GraficoInferior) ? (p.inferior as GraficoInferior) : 'volumen',
      desdeFecha: typeof p.desdeFecha === 'string' ? p.desdeFecha : '',
      desdeHora: typeof p.desdeHora === 'string' ? p.desdeHora : '',
      hastaFecha: typeof p.hastaFecha === 'string' ? p.hastaFecha : '',
      hastaHora: typeof p.hastaHora === 'string' ? p.hastaHora : '',
    };
  } catch {
    return DEFECTO;
  }
}

/** Avisos que la API ya da por terminados: van detrás de los que siguen activos. */
const yaNoSeMarca = (av: AvisoGrafico) => av.texto.trimEnd().endsWith('ya no se marca');

export function GraficoEstructura({ versionAjustes = 0 }: { versionAjustes?: number }) {
  const [prefs, setPrefs] = useState<Prefs>(prefsIniciales);
  const { marco, autoRefresh, cambiar: cambiarMarcoGlobal } = useMarcoGlobal();
  // Modo básico: velas + volumen, tus operaciones y el plan de la señal; sin capas ni controles técnicos.
  // No toca las preferencias guardadas: al volver a avanzado el gráfico queda como estaba.
  const { basico } = useModoInterfaz();
  const [radar, setRadar] = useState<RadarResponse | null>(null);
  const [datos, setDatos] = useState<GraficoResponse | null>(null);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  // Lecturas del Radar fallidas seguidas: se reintenta sin borrar lo que ya se veía.
  const [fallosRadar, setFallosRadar] = useState(0);
  const [listaCargada, setListaCargada] = useState(false);
  const activoTocadoRef = useRef(false);
  const [ahora, setAhora] = useState(() => Date.now());
  const [fantasmaAbierta, setFantasmaAbierta] = useState(false);
  const [opcionesAbiertas, setOpcionesAbiertas] = useState(false);
  const [fantasma, setFantasma] = useState<VelaSupuesta | null>(null);
  const [resFantasma, setResFantasma] = useState<ResultadoFantasma | null>(null);
  // La ventana Desde/Hasta solo existe donde se ve y se puede quitar (avanzado, 5m a 1h); en los demás marcos
  // queda guardada para cuando vuelvas, sin efecto.
  const conVentana = !basico && !['4h', '1D', '1W'].includes(marco);
  const desdeFecha = conVentana ? prefs.desdeFecha : '';
  const desdeHora = conVentana ? prefs.desdeHora : '';
  const hastaFecha = conVentana ? prefs.hastaFecha : '';
  const hastaHora = conVentana ? prefs.hastaHora : '';
  const abortRef = useRef<AbortController | null>(null);
  const abortRadarRef = useRef<AbortController | null>(null);
  // Petición en curso: una recarga automática no la corta (en Replay, un instante nuevo tarda unos segundos).
  const enCursoRef = useRef(false);
  // Evita que la carga inicial de `.ticker_cache.json` sobreescriba una precarga ya aplicada desde la caché global.
  const precargadoDesdeCacheRef = useRef(false);
  // Caché LRU en memoria del cliente (máx. 10 gráficos) + prefetch al pasar el cursor por tickers rápidos.
  const cacheGraficoRef = useRef<Map<string, GraficoResponse>>(new Map());
  const prefetchEnVueloRef = useRef<Set<string>>(new Set());

  // 📏 Barrido pedido desde una tabla del Radar: activo que hay que abrir con su vela fantasma.
  const [pedido, setPedido] = useState<string | null>(null);
  // Entrada desde el Radar: el barrido queda puesto al cambiar de activo, hasta que lo quites o cierres la fantasma.
  const [barridoAuto, setBarridoAuto] = useState(0);
  const pedidoRef = useRef(false);
  // Activo de una notificación: se abre con «Todos los activos». `fueraRadar`: el que no está en él (una posición o una
  // alerta de un activo que quitaste); el motor sigue bajando sus velas, así que se añade al selector hasta elegir otro.
  const [activoPedido, setActivoPedido] = useState<string | null>(null);
  const [fueraRadar, setFueraRadar] = useState<string | null>(null);
  // Lo que mirabas antes de la primera notificación (o activo de Portafolio) que pulsaste: «← Volver a…», hasta que vuelves o eliges tú otra cosa.
  const [volverA, setVolverA] = useState<{ ticker: string; modo: Modo } | null>(null);

  const cambiar = useCallback(
    (parcial: Partial<Prefs> | ((prev: Prefs) => Partial<Prefs>)) =>
      setPrefs((prev) => {
        const nuevo = { ...prev, ...(typeof parcial === 'function' ? parcial(prev) : parcial) };
        try {
          window.localStorage.setItem(CLAVE_PREFS, JSON.stringify(nuevo));
        } catch {
          // Ignorado.
        }
        return nuevo;
      }),
    [],
  );

  // Carga inicial de Lista personalizada compartida con Streamlit en `.ticker_cache.json`. Hasta que llega, la lista
  // no se edita ni se guarda: se perdería lo que acabas de elegir o lo que había guardado.
  useEffect(() => {
    const ctrl = new AbortController();
    obtenerListaGraficoApi(ctrl.signal)
      .then((res) => {
        if (ctrl.signal.aborted || precargadoDesdeCacheRef.current || !Array.isArray(res.tickers)) return;
        cambiar((prev) => ({
          lista: res.tickers,
          ticker:
            prev.modo === 'Lista personalizada' && res.activo && !pedidoRef.current && !activoTocadoRef.current ? res.activo : prev.ticker,
        }));
      })
      .catch(() => {})
      .finally(() => {
        if (!ctrl.signal.aborted) setListaCargada(true);
      });
    return () => ctrl.abort();
  }, [cambiar]);

  // Activos del radar en este marco (sin heatmaps para reducir tamaño de payload y tiempo de parseo).
  // `porPasos`: el resumen sale con el veredicto y su Prob. Éxito llega un momento después. En el modo
  // básico no: la probabilidad decide el color y el plan de la señal.
  // `automatica`: velas nuevas; no corta una lectura en curso (empezaría otra vez la espera), se piden al acabar.
  const radarEnCursoRef = useRef(false);
  const radarOtraVezRef = useRef(false);
  const cargarRadarRef = useRef<(porPasos?: boolean, automatica?: boolean) => Promise<void>>(async () => {});
  const cargarRadar = useCallback(async (porPasos = false, automatica = false) => {
    if (automatica && radarEnCursoRef.current) {
      radarOtraVezRef.current = true;
      return;
    }
    abortRadarRef.current?.abort();
    const ctrl = new AbortController();
    abortRadarRef.current = ctrl;
    radarEnCursoRef.current = true;
    const recibir = (r: RadarResponse) => {
      if (ctrl.signal.aborted) return;
      setRadar(r);
      setFallosRadar(0);
    };
    try {
      if (porPasos && !basico) await obtenerRadarPorPasos(marco, ctrl.signal, recibir, { sinHeatmaps: true });
      else recibir(await obtenerRadar(marco, ctrl.signal, { sinHeatmaps: true, enSegundoPlano: automatica }));
    } catch (e) {
      if ((e as Error).name !== 'AbortError' && !ctrl.signal.aborted) setFallosRadar((n) => n + 1);
    } finally {
      if (!ctrl.signal.aborted) {
        radarEnCursoRef.current = false;
        if (radarOtraVezRef.current) {
          radarOtraVezRef.current = false;
          void cargarRadarRef.current(false, true);
        }
      }
    }
  }, [marco, basico]);
  cargarRadarRef.current = cargarRadar;

  const todos = useMemo(() => (radar?.filas ?? []).map((f) => String(f.Ticker ?? '')).filter(Boolean), [radar]);
  const mapaSectores = useSectores(!basico && prefs.modo === POR_SECTOR);
  const opciones = useMemo(() => {
    if (prefs.modo === 'Favoritos') return (radar?.favoritos ?? []).filter((t) => todos.includes(t));
    if (prefs.modo === 'Lista personalizada') return prefs.lista.filter((t) => todos.includes(t));
    // Mientras llegan los sectores se ven todos: así no se cambia de activo.
    if (prefs.modo === POR_SECTOR && mapaSectores) return filtrarPorSector(todos, prefs.sectores, mapaSectores);
    return fueraRadar && prefs.modo === 'Todos los activos' && !todos.includes(fueraRadar) ? [...todos, fueraRadar] : todos;
  }, [prefs.modo, prefs.lista, prefs.sectores, mapaSectores, radar, todos, fueraRadar]);
  useEffect(() => {
    const atender = () => {
      const p = tomarPeticionBarrido();
      if (!p) return;
      pedidoRef.current = true;
      setActivoPedido(null);
      setVolverA(null);
      setPedido(p);
      setFantasmaAbierta(true);
      setBarridoAuto((n) => n + 1);
    };
    atender();
    window.addEventListener(EVENTO_VER_BARRIDO, atender);
    return () => window.removeEventListener(EVENTO_VER_BARRIDO, atender);
  }, []);
  // Hasta que su gráfico carga: si el activo no está en la lista elegida, se pasa a «Todos los activos».
  useEffect(() => {
    if (!pedido || todos.length === 0) return;
    if (!todos.includes(pedido)) setPedido(null);
    else if (!opciones.includes(pedido)) cambiar({ ticker: pedido, modo: 'Todos los activos' });
    else if (prefs.ticker !== pedido) cambiar({ ticker: pedido });
    else if (datos?.ticker === pedido) setPedido(null);
  }, [pedido, todos, opciones, prefs.ticker, datos?.ticker, cambiar]);
  useEffect(() => {
    const atender = () => {
      const p = tomarPeticionActivo();
      if (!p) return;
      pedidoRef.current = true;
      setPedido(null);
      setActivoPedido(p);
    };
    atender();
    window.addEventListener(EVENTO_VER_ACTIVO, atender);
    return () => window.removeEventListener(EVENTO_VER_ACTIVO, atender);
  }, []);
  const tickerAvanzado = opciones.includes(prefs.ticker) ? prefs.ticker : (opciones[0] ?? '');

  // Modo básico: solo los activos con tarjeta en «🎯 ¿Qué hago ahora?». El que eligió el usuario se
  // mantiene aunque pierda la señal en la vela siguiente (marcado «sin señal») hasta que elija otro,
  // mientras siga en su lista de activos.
  const [elegidoBasico, setElegidoBasico] = useState<string>(leerActivoGrafico);
  // Al cambiar de marco, el Radar anterior sigue en memoria hasta que llega el nuevo (el gráfico suele llegar
  // antes, a veces desde la caché): el modo básico no lo usa para no mezclar señales de otro marco.
  const radarMarco = radar && radar.marco === marco ? radar : null;
  // En Replay las señales son del pasado: no se guardan en el seguimiento ni se buscan en otros marcos.
  const enReplay = Boolean(radarMarco?.modo_replay);
  // El modo básico no tiene operaciones de prueba: solo las reales, en el panel y en las líneas del gráfico
  // (salvo en Replay, donde sí se practica con ficticias).
  const posicionesBasico = useMemo(
    () => (datos?.posiciones ?? []).filter((p) => enReplay || !p.ficticia),
    [datos, enReplay],
  );
  const datosBasico = useMemo(
    () => (datos && posicionesBasico.length !== (datos.posiciones ?? []).length ? { ...datos, posiciones: posicionesBasico } : null),
    [datos, posicionesBasico],
  );
  const todosMarco = useMemo(
    () => (radarMarco?.filas ?? []).map((f) => String(f.Ticker ?? '')).filter(Boolean),
    [radarMarco],
  );
  useEffect(() => {
    const alPedir = (e: Event) => {
      const tk = String((e as CustomEvent<string>).detail ?? '');
      if (!tk) return;
      setVolverA(null);
      setElegidoBasico(tk);
    };
    window.addEventListener(EVENTO_VER_GRAFICO, alPedir);
    return () => window.removeEventListener(EVENTO_VER_GRAFICO, alPedir);
  }, []);
  const conSenal = useMemo(
    () =>
      (radarMarco?.basico_filas ?? [])
        .map((f) => ({ ticker: String(f.Ticker ?? ''), direccion: direccionDe(f) }))
        .filter((x): x is { ticker: string; direccion: 'COMPRA' | 'VENTA' } => Boolean(x.ticker && x.direccion)),
    [radarMarco],
  );
  const retenido =
    elegidoBasico && !conSenal.some((x) => x.ticker === elegidoBasico) && (todosMarco.includes(elegidoBasico) || elegidoBasico === fueraRadar) ? elegidoBasico : '';
  // 🔵 Activos con alguna operación abierta (real o de prueba).
  const conPosicion = useMemo(() => new Set(radarMarco?.tickers_con_posicion ?? []), [radarMarco]);
  const opcionesBasico = useMemo(
    () => [
      ...conSenal.map((x) => ({ value: x.ticker, label: `${x.ticker} · ${x.direccion === 'COMPRA' ? 'Comprar' : 'Vender'}` })),
      ...(retenido ? [{ value: retenido, label: `${retenido} · sin señal` }] : []),
    ].map((o) => ({ ...o, abierta: conPosicion.has(o.value) })),
    [conSenal, retenido, conPosicion],
  );
  const hayAbiertasEnSelector = opcionesBasico.some((o) => o.abierta);
  const tickerBasico = opcionesBasico.some((o) => o.value === elegidoBasico) ? elegidoBasico : (opcionesBasico[0]?.value ?? '');
  const elegirBasico = (tk: string) => {
    setVolverA(null);
    if (tk !== fueraRadar) setFueraRadar(null);
    setElegidoBasico(tk);
    guardarActivoGrafico(tk);
  };
  const ticker = basico ? tickerBasico : tickerAvanzado;
  // Hasta que carga su gráfico (la lista guardada puede llegar mientras tanto y cambiar el modo).
  useEffect(() => {
    if (!activoPedido || !radarMarco) return;
    setFueraRadar(todosMarco.includes(activoPedido) ? null : activoPedido);
    const recordar = () => {
      if (ticker) setVolverA((prev) => prev ?? { ticker, modo: prefs.modo });
    };
    if (basico) {
      if (ticker !== activoPedido) recordar();
      setElegidoBasico(activoPedido);
      guardarActivoGrafico(activoPedido);
      setActivoPedido(null);
    } else if (prefs.modo !== 'Todos los activos' || prefs.ticker !== activoPedido) {
      recordar();
      cambiar({ ticker: activoPedido, modo: 'Todos los activos' });
    } else if (datos?.ticker === activoPedido) {
      setActivoPedido(null);
    }
  }, [activoPedido, radarMarco, todosMarco, basico, prefs.modo, prefs.ticker, datos?.ticker, ticker, cambiar]);
  const volver = () => {
    if (!volverA) return;
    setVolverA(null);
    setActivoPedido(null);
    if (basico) {
      setFueraRadar(todosMarco.includes(volverA.ticker) ? null : volverA.ticker);
      setElegidoBasico(volverA.ticker);
      guardarActivoGrafico(volverA.ticker);
    } else if (todos.includes(volverA.ticker)) {
      setFueraRadar(null);
      cambiar(volverA);
      // Si mientras tanto salió de ese grupo, se abre con «Todos los activos».
      setPedido(volverA.ticker);
    } else setActivoPedido(volverA.ticker);
  };

  const elegirActivo = (tk: string) => {
    activoTocadoRef.current = true;
    setActivoPedido(null);
    setPedido(null);
    setVolverA(null);
    if (tk !== fueraRadar) setFueraRadar(null);
    cambiar({ ticker: tk });
    if (prefs.modo === 'Lista personalizada' && listaCargada) void guardarListaGraficoApi(prefs.lista, tk).catch(() => {});
  };
  const actualizarLista = (nuevaLista: string[], forzarModoLista = false) => {
    const activo = nuevaLista.includes(ticker) ? ticker : (nuevaLista[0] ?? '');
    if (forzarModoLista) setVolverA(null);
    const enLista = forzarModoLista || prefs.modo === 'Lista personalizada';
    cambiar({
      ...(forzarModoLista ? { modo: 'Lista personalizada' as const } : {}),
      lista: nuevaLista,
      ...(enLista && activo ? { ticker: activo } : {}),
    });
    void guardarListaGraficoApi(nuevaLista, activo).catch(() => {});
  };
  usePrecargarCache('tab4_grafico_lista', {
    opciones: todos,
    disabled: todos.length === 0,
    onAplicar: (tks) => {
      precargadoDesdeCacheRef.current = true;
      actualizarLista(tks, true);
    },
  });

  const claveOpcionesAvisos = prefs.soloActivoAvisos ? '' : opciones.join(',');
  // La última publicación que trajo el Radar, sin que cambiarla vuelva a pedir el gráfico (ver más abajo).
  const radarIdRef = useRef('');
  radarIdRef.current = radar?.datos_id ?? '';
  const claveCacheGrafico = useCallback(
    (tk: string) =>
      // Sin el instante de Replay del radar: cada paso de Replay ya cambia `versionAjustes`, y si la clave
      // dependiera de la respuesta del radar el gráfico se volvería a descargar al llegar esta.
      [
        radarIdRef.current,
        versionAjustes,
        tk,
        marco,
        prefs.modo,
        prefs.nivelesHtf ? 1 : 0,
        prefs.perfil ? 1 : 0,
        prefs.inferior,
        prefs.soloActivoAvisos ? 1 : 0,
        claveOpcionesAvisos,
        desdeFecha,
        desdeHora,
        hastaFecha,
        hastaHora,
      ].join('|'),
    [
      versionAjustes,
      marco,
      prefs.modo,
      prefs.nivelesHtf,
      prefs.perfil,
      prefs.inferior,
      prefs.soloActivoAvisos,
      claveOpcionesAvisos,
      desdeFecha,
      desdeHora,
      hastaFecha,
      hastaHora,
    ],
  );

  const guardarEnCacheGrafico = useCallback((clave: string, resp: GraficoResponse) => {
    const cache = cacheGraficoRef.current;
    cache.delete(clave);
    cache.set(clave, resp);
    while (cache.size > 10) {
      const primera = cache.keys().next().value;
      if (primera !== undefined) cache.delete(primera);
      else break;
    }
  }, []);

  const precargarTicker = useCallback(
    (tk: string) => {
      if (!tk || tk === ticker || !radar?.datos_id) return;
      const clave = claveCacheGrafico(tk);
      if (cacheGraficoRef.current.has(clave) || prefetchEnVueloRef.current.has(clave)) return;
      prefetchEnVueloRef.current.add(clave);
      void obtenerGrafico(tk, marco, {
        nivelesHtf: prefs.nivelesHtf,
        perfilVolumen: prefs.perfil,
        inferior: prefs.inferior,
        soloActivoAvisos: prefs.soloActivoAvisos,
        activosAvisos: prefs.soloActivoAvisos ? [tk] : claveOpcionesAvisos.split(',').filter(Boolean),
        desdeFecha: desdeFecha || undefined,
        desdeHora: desdeHora || undefined,
        hastaFecha: hastaFecha || undefined,
        hastaHora: hastaHora || undefined,
      }, undefined, true)
        .then((r) => guardarEnCacheGrafico(clave, r))
        .catch(() => {})
        .finally(() => prefetchEnVueloRef.current.delete(clave));
    },
    [
      ticker,
      radar?.datos_id,
      claveCacheGrafico,
      marco,
      prefs.nivelesHtf,
      prefs.perfil,
      prefs.inferior,
      prefs.soloActivoAvisos,
      claveOpcionesAvisos,
      desdeFecha,
      desdeHora,
      hastaFecha,
      hastaHora,
      guardarEnCacheGrafico,
    ],
  );

  const cargarGrafico = useCallback(
    async (silencioso = false, automatica = false) => {
      if (!ticker) {
        setDatos(null);
        setCargando(false);
        return;
      }
      const clave = radarIdRef.current ? claveCacheGrafico(ticker) : '';
      if (!silencioso && clave) {
        const hit = cacheGraficoRef.current.get(clave);
        if (hit) {
          setDatos(hit);
          setError(null);
          setCargando(false);
          return;
        }
      }
      if (silencioso && enCursoRef.current) return;
      abortRef.current?.abort();
      const ctrl = new AbortController();
      abortRef.current = ctrl;
      enCursoRef.current = true;
      if (!silencioso) setCargando(true);
      try {
        const r = await obtenerGrafico(
          ticker,
          marco,
          {
            nivelesHtf: prefs.nivelesHtf,
            perfilVolumen: prefs.perfil,
            inferior: prefs.inferior,
            soloActivoAvisos: prefs.soloActivoAvisos,
            activosAvisos: prefs.soloActivoAvisos ? [ticker] : claveOpcionesAvisos.split(',').filter(Boolean),
            desdeFecha: desdeFecha || undefined,
            desdeHora: desdeHora || undefined,
            hastaFecha: hastaFecha || undefined,
            hastaHora: hastaHora || undefined,
          },
          ctrl.signal,
          automatica,
        );
        if (ctrl.signal.aborted) return;
        if (clave) guardarEnCacheGrafico(clave, r);
        setDatos(r);
        setError(null);
      } catch (e) {
        if ((e as Error).name !== 'AbortError' && !ctrl.signal.aborted) {
          setError(e instanceof Error ? e.message : 'No se pudo cargar.');
          // El de otro activo o marco no se queda debajo del error.
          setDatos((prev) => (prev?.ticker === ticker && prev.marco === marco ? prev : null));
        }
      } finally {
        if (abortRef.current === ctrl) enCursoRef.current = false;
        if (!ctrl.signal.aborted) setCargando(false);
      }
    },
    [
      ticker,
      claveCacheGrafico,
      guardarEnCacheGrafico,
      marco,
      prefs.nivelesHtf,
      prefs.perfil,
      prefs.inferior,
      prefs.soloActivoAvisos,
      claveOpcionesAvisos,
      desdeFecha,
      desdeHora,
      hastaFecha,
      hastaHora,
    ],
  );

  const cerrarAviso = async (av: AvisoGrafico) => {
    setDatos((prev) => (prev ? { ...prev, avisos: (prev.avisos ?? []).filter((x) => x.id !== av.id) } : prev));
    // Purgar el aviso cerrado de todas las entradas cacheadas para que no reaparezca al cambiar de ticker.
    for (const [k, v] of cacheGraficoRef.current.entries()) {
      if ((v.avisos ?? []).some((x) => x.id === av.id)) {
        cacheGraficoRef.current.set(k, { ...v, avisos: (v.avisos ?? []).filter((x) => x.id !== av.id) });
      }
    }
    try {
      await cerrarAvisoGraficoApi({ tipo: av.tipo, clave: av.clave, valor: av.valor });
    } catch {
      // Si falla, la siguiente recarga restaurará el estado desde disco.
    }
  };

  useEffect(() => {
    const onCfg = () => {
      cacheGraficoRef.current.clear();
    };
    window.addEventListener('warren:config-actualizada', onCfg);
    return () => window.removeEventListener('warren:config-actualizada', onCfg);
  }, []);

  useEffect(() => {
    void cargarRadar(true);
    return () => abortRadarRef.current?.abort();
  }, [cargarRadar]);
  useEffect(() => {
    void cargarGrafico();
    return () => {
      abortRef.current?.abort();
    };
  }, [cargarGrafico]);
  useEffect(() => {
    if (!fallosRadar) return;
    const id = window.setTimeout(() => void cargarRadar(true), REINTENTO_RADAR_MS);
    return () => window.clearTimeout(id);
  }, [fallosRadar, cargarRadar]);
  // Con cada publicación, el Radar y el gráfico se piden a la vez. Solo si el gráfico se quedó en una anterior a la
  // del Radar se vuelve a pedir, una vez.
  const idsRadarRef = useRef<{ actual: string; anteriores: string[]; pedido: string }>({ actual: '', anteriores: [], pedido: '' });
  useEffect(() => {
    const ids = idsRadarRef.current;
    const id = radar?.datos_id ?? '';
    if (!id) return;
    if (id !== ids.actual) {
      if (ids.actual) ids.anteriores = [...ids.anteriores, ids.actual].slice(-20);
      ids.actual = id;
    }
    if (!datos?.datos_id || !ids.anteriores.includes(datos.datos_id) || datos.datos_id === id) return;
    if (ids.pedido === id || enCursoRef.current) return;
    ids.pedido = id;
    void cargarGrafico(true, true);
  }, [radar?.datos_id, datos, cargarGrafico]);
  // Oculta, no recarga sola: al volver a ella, una vez.
  const siVisible = useRecargaVisible(() => {
    void cargarRadar(false, true);
    void cargarGrafico(true, true);
  });
  useEffect(() => {
    if (!autoRefresh) return;
    const id = window.setInterval(() => siVisible(() => {
      void cargarRadar(false, true);
      void cargarGrafico(true, true);
    }), REFRESCO_MS);
    return () => window.clearInterval(id);
  }, [cargarGrafico, cargarRadar, autoRefresh, siVisible]);
  // Posición abierta, ampliada o cerrada (en cualquier pestaña): sin caché del cliente para no volver a pintar
  // la posición anterior.
  useEffect(() => {
    const onPosiciones = () => {
      cacheGraficoRef.current.clear();
      abortRef.current?.abort();
      enCursoRef.current = false;
      siVisible(() => {
        void cargarGrafico(true);
        void cargarRadar();
      });
    };
    window.addEventListener(EVENTO_POSICIONES_CAMBIADAS, onPosiciones);
    return () => window.removeEventListener(EVENTO_POSICIONES_CAMBIADAS, onPosiciones);
  }, [cargarGrafico, cargarRadar, siVisible]);
  const tieneCuentaAtras = Boolean(datos?.cierre_vela_ms);
  useEffect(() => {
    if (!tieneCuentaAtras) return;
    const id = window.setInterval(() => setAhora(Date.now()), 1000);
    return () => window.clearInterval(id);
  }, [tieneCuentaAtras]);

  // Tras guardar ajustes o avanzar velas en Replay: recargar radar y gráfico una sola vez (WS cubre el ciclo del motor).
  // El gráfico ya se recarga solo: `versionAjustes` forma parte de su clave, así que cambia `cargarGrafico`.
  useEffect(() => {
    if (!versionAjustes) return;
    void cargarRadar(true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [versionAjustes]);

  useEventosWs({
    onCuadroActualizado: () => {
      if (!autoRefresh) return;
      siVisible(() => {
        void cargarRadar(false, true);
        void cargarGrafico(true, true);
      });
    },
  });

  const datosCoincide = datos?.ticker === ticker;
  const datosDeMarco = datosCoincide && datos?.marco === marco;

  // Modo básico: recuerda la última vela con señal del activo para explicar cuándo/por qué la pierde y si vuelve.
  const filaBasico = useMemo(
    () => (radarMarco?.basico_filas ?? []).find((f) => String(f.Ticker ?? '') === ticker) ?? null,
    [radarMarco, ticker],
  );
  const ultimaVela = datosCoincide ? (datos?.velas?.[datos.velas.length - 1] ?? null) : null;
  const [seguimiento, setSeguimiento] = useState<Seguimiento | null>(null);
  useEffect(() => {
    if (!basico || !ticker) return;
    if (enReplay) {
      setSeguimiento(null);
      return;
    }
    if (!ultimaVela || !radarMarco || datos?.marco !== marco) {
      setSeguimiento(leerSeguimiento(marco, ticker));
      return;
    }
    setSeguimiento(actualizarSeguimiento(marco, ticker, filaBasico, ultimaVela.time, ultimaVela.close));
  }, [basico, ticker, marco, radarMarco, enReplay, filaBasico, ultimaVela, datos?.marco]);
  // «Precio en vivo» (en básico, siempre puesto): la vela en curso del activo a la vista; el Radar y los avisos siguen con velas cerradas.
  const cajaRef = useRef<HTMLDivElement | null>(null);
  const puedeEnVivo =
    !enReplay && !hastaFecha && datosDeMarco && Boolean(datos?.disponible);
  const { vivo: enVivo, aviso: avisoVivo, fallo: falloVivo } = usePrecioEnVivo(
    puedeEnVivo && (basico || prefs.enVivo),
    ticker,
    marco,
    `${datos?.datos_id ?? ''}|${ultimaVela?.time ?? ''}|${versionAjustes}`,
    cajaRef,
  );
  // Una cripto o divisa con la bolsa cerrada: nadie avisa de las velas que van cerrando, así que el gráfico se pide con cada una.
  const velaSinMotor = enVivo?.sin_motor ? `${ticker}|${marco}|${enVivo.time}` : '';
  const velaSinMotorRef = useRef('');
  useEffect(() => {
    if (!velaSinMotor || velaSinMotor === velaSinMotorRef.current) return;
    velaSinMotorRef.current = velaSinMotor;
    void cargarGrafico(true, true);
  }, [velaSinMotor, cargarGrafico]);
  const velaViva = useMemo<VelaSupuesta | null>(
    () =>
      enVivo && enVivo.time !== null && ultimaVela && enVivo.time >= ultimaVela.time
        ? { time: enVivo.time, open: enVivo.open!, high: enVivo.high!, low: enVivo.low!, close: enVivo.close!, abajo: enVivo.abajo }
        : null,
    [enVivo, ultimaVela],
  );
  // En 1D y 1W no sale: lo que se movió hoy dice poco de una operación de días o semanas.
  const recorrido = useMemo(
    () => (datos && !esMarcoDias(datos.marco) ? textoRecorrido(datos.recorrido, datos.ticker, datos.marco, velaViva) : null),
    [datos, velaViva],
  );
  const filaResumen = useMemo(() => {
    // Al cambiar de marco, el Radar anterior no vale: su veredicto es de otro marco.
    const base = (radarMarco?.resumen_filas ?? radarMarco?.filas ?? []).filter((f) => String(f.Ticker) === ticker);
    if (!base.length) return base;
    if (velaViva && enVivo) return [filaConEspacio({ ...base[0], ...enVivo.resumen_fila }, enVivo.espacio_usd, enVivo.r_espacio, velaViva.close)];
    return [filaConEspacio(base[0], datosDeMarco ? datos?.espacio_usd : null, datosDeMarco ? datos?.r_espacio : null, datos?.ultimo_cierre)];
  }, [radarMarco, ticker, datosDeMarco, datos?.espacio_usd, datos?.r_espacio, datos?.ultimo_cierre, velaViva, enVivo]);
  const colsResumen = useMemo(() => {
    const base = radar?.resumen_columnas
      ? [...radar.resumen_columnas]
      : (radar?.columnas ?? [])
          .filter((c) => COLS_RESUMEN.includes(c.id))
          .sort((a, b) => COLS_RESUMEN.indexOf(a.id) - COLS_RESUMEN.indexOf(b.id));
    if (!base.some((c) => c.id === 'R_Espacio')) {
      const idxEsp = base.findIndex((c) => c.id === 'Espacio');
      const colR = { id: 'R_Espacio', etiqueta: 'R', ayuda: AYUDA_R_ESPACIO, formato: null };
      if (idxEsp >= 0) base.splice(idxEsp + 1, 0, colR);
      else base.push(colR);
    }
    return base;
  }, [radar]);
  const sesionesDisp = datos?.sesiones_disponibles ?? NINGUNA;
  const horasDesde = desdeFecha ? (datos?.horas_por_sesion?.[desdeFecha] ?? NINGUNA) : NINGUNA;
  const horasHastaRaw = hastaFecha ? (datos?.horas_por_sesion?.[hastaFecha] ?? NINGUNA) : NINGUNA;
  const horasHasta =
    desdeFecha && hastaFecha === desdeFecha && desdeHora
      ? horasHastaRaw.filter((h) => h >= desdeHora)
      : horasHastaRaw;

  // Limpiar fechas/horas si dejan de existir tras cambiar marco o retroceder en Modo Replay.
  useEffect(() => {
    if (!sesionesDisp.length || !datosDeMarco) return;
    // En vivo, una sesión más nueva que las que hay es la de hoy, que en este marco aún no tiene velas: se conserva.
    const falta = (f: string) => !sesionesDisp.includes(f) && (Boolean(radar?.modo_replay) || f < sesionesDisp[0]);
    const parcial: Partial<Prefs> = {};
    if (desdeFecha && falta(desdeFecha)) {
      parcial.desdeFecha = '';
      parcial.desdeHora = '';
    }
    if (hastaFecha && falta(hastaFecha)) {
      parcial.hastaFecha = '';
      parcial.hastaHora = '';
    }
    if (Object.keys(parcial).length > 0) cambiar(parcial);
  }, [sesionesDisp, datosDeMarco, radar?.modo_replay, desdeFecha, hastaFecha, cambiar]);

  useEffect(() => {
    if (!datosDeMarco) return;
    // Una hora que no existe en este marco pasa a la de la vela que la contiene (10:05 en 1h es la vela de las 09:30).
    const desde = horaDeVela(desdeHora, horasDesde);
    let hasta = horaDeVela(hastaHora, horasHastaRaw);
    if (hasta && desde && desdeFecha === hastaFecha && hasta < desde) hasta = '';
    if (desde !== desdeHora || hasta !== hastaHora) cambiar({ desdeHora: desde, hastaHora: hasta });
  }, [datosDeMarco, desdeFecha, desdeHora, hastaFecha, hastaHora, horasDesde, horasHastaRaw, cambiar]);
  // Sin activos que elegir (Favoritos o lista vacíos), las opciones se abren solas: ahí se cambia el modo o la lista.
  const verOpciones = opcionesAbiertas || Boolean(radar && todos.length && !opciones.length);
  const usarRadioRapido = prefs.modo !== 'Todos los activos' && opciones.length > 0 && opciones.length <= 12;
  // Con las opciones abiertas, el activo se elige junto a los sectores; cerradas, en la barra de arriba.
  const selectorEnOpciones = verOpciones && prefs.modo === POR_SECTOR;
  const selectorActivo = opciones.length > 0 ? (
      usarRadioRapido ? (
        <SegmentedControl
          size="xs"
          data={opciones.map((tk) => ({
            value: tk,
            label: (
              <span onMouseEnter={() => precargarTicker(tk)} style={{ display: 'inline-block', padding: '0 2px' }}>
                {tk}
              </span>
            ),
          }))}
          value={ticker}
          onChange={(v) => {
            elegirActivo(v);
          }}
          aria-label="Selecciona el Activo:"
        />
      ) : (
        <Select
          aria-label="Selecciona el Activo:"
          size="xs"
          data={opciones}
          value={ticker || null}
          onChange={(v) => {
            if (!v) return;
            elegirActivo(v);
          }}
          searchable
          allowDeselect={false}
          w={160}
        />
      )
    ) : null;
  const hayGrafico = Boolean(ticker && datos?.disponible);
  // Modo básico: aún no están las velas del activo y marco elegidos (las recargas silenciosas no cuentan).
  const cargandoGraficoBasico = basico && Boolean(ticker) && (cargando || !datosCoincide || datos?.marco !== marco);
  // Se queda puesta mientras carga otro activo o marco.
  const verCasillaVivo =
    Boolean(ticker) && !radar?.modo_replay && !hastaFecha && (cargando || hayGrafico) && !(datosDeMarco && !datos?.disponible);
  const restante = cuentaAtras(datos?.cierre_vela_ms ?? null, ahora);
  const esSwing = datos?.es_swing ?? ['4h', '1D', '1W'].includes(marco);
  // Con «Hasta sesión» la última vela a la vista no es la actual: no hay dónde dibujarla.
  const puedeFantasma = !basico && hayGrafico && !hastaFecha;
  const cabeFantasma = fantasma && ultimaVela && (esMarcoDias(marco) ? fantasma.time >= ultimaVela.time : fantasma.time > ultimaVela.time);
  const fantasmaVisible = puedeFantasma && cabeFantasma ? fantasma : null;
  // Con la vela fantasma abierta, la tabla lleva dos filas para comparar: la de ahora y la suya.
  const filasTabla = useMemo(() => {
    if (!resFantasma || !filaResumen.length) return filaResumen;
    const { res, precio } = resFantasma;
    const actual = velaViva?.close ?? (datosDeMarco ? datos?.ultimo_cierre : null);
    const atr = res.resumen_fila.ATR;
    // Su fila no lleva el nombre del activo: el ATR de una divisa ya va escrito con sus decimales.
    const atrFantasma = clasePar(ticker) && typeof atr === 'number' ? { ATR: textoPrecio(atr, ticker, precio) } : null;
    return [
      { ...filaResumen[0], Vela: `${velaViva ? 'En vivo' : 'Ahora'}${typeof actual === 'number' ? ` ${textoPrecio(actual, ticker)}` : ''}` },
      { ...filaConEspacio(res.resumen_fila, res.espacio_usd, res.r_espacio, precio), ...atrFantasma, Ticker: FILA_FANTASMA, Vela: `👻 ${textoPrecio(precio, ticker)}` },
    ];
  }, [filaResumen, resFantasma, velaViva, datosDeMarco, datos?.ultimo_cierre, ticker]);
  // 🏷️ En la pestaña del navegador, como TradingView: el activo, el marco, su precio y ▲ ▼ – según su veredicto.
  const filaTitulo = filaResumen[0] ?? (radarMarco?.basico_filas ?? []).find((x) => String(x.Ticker ?? '') === ticker);
  const precioTitulo = velaViva?.close ?? datos?.ultimo_cierre;
  const miOperacion = !basico && datos && prefs.inferior === 'operacion' ? resumenOperacion(datos, velaViva, precioTitulo) : null;
  const miVale = !basico && datos && prefs.inferior === 'vale' ? resumenVale(datos, velaViva) : null;
  useTituloPestana(
    ticker && datosDeMarco
      ? tituloDeActivo(
          ticker,
          marco,
          precioTitulo,
          filaTitulo?.Veredicto,
          filaTitulo?.Confluencia,
          datos?.umbral_veredicto ?? datos?.confluencia?.umbral,
          // Las reales (en ⏪ Replay, también las ficticias), como en el panel del modo básico.
          gananciaAbierta(posicionesBasico, precioTitulo, ticker),
        )
      : null,
  );
  const colsTabla = useMemo(
    // El Veredicto, delante: al final se salía de la pantalla cuando el Impulso trae mucho texto.
    () => [
      ...(resFantasma ? [{ id: 'Vela', etiqueta: 'Vela', ayuda: AYUDA_VELA, formato: null }] : []),
      ...colsResumen.filter((c) => c.id === 'Veredicto'),
      ...colsResumen.filter((c) => c.id !== 'Veredicto'),
    ],
    [colsResumen, resFantasma],
  );
  const avisosOrdenados = useMemo(() => {
    const todosAvisos = datos?.avisos ?? [];
    return [...todosAvisos.filter((a) => !yaNoSeMarca(a)), ...todosAvisos.filter(yaNoSeMarca)];
  }, [datos?.avisos]);
  const senalBasico = useMemo<SenalGrafico | null>(() => {
    if (!basico || !ticker) return null;
    const f = (radarMarco?.basico_filas ?? []).find((x) => String(x.Ticker ?? '') === ticker);
    const v = String(f?.Veredicto ?? '').toUpperCase();
    const direccion = v.startsWith('COMPRA') ? 'COMPRA' : v.startsWith('VENTA') ? 'VENTA' : null;
    if (!f || !direccion) return null;
    const precio = (x: unknown) => {
      const n = Number.parseFloat(String(x ?? '').replace(/[$,]/g, ''));
      return Number.isFinite(n) ? n : null;
    };
    return { direccion, sl: precio(f.SL), tp: precio(f.TP) };
  }, [basico, radarMarco, ticker]);
  const capa = (clave: keyof CapasGrafico) => ({
    checked: prefs.capas[clave],
    onChange: (v: boolean) => cambiar({ capas: { ...prefs.capas, [clave]: v } }),
  });

  const botonVolver =
    volverA && volverA.ticker !== ticker ? (
      <Button size="compact-xs" variant="light" onClick={volver} title={`Lo que mirabas antes${basico ? '' : ` (${volverA.modo})`}`}>
        ← Volver a {volverA.ticker}
      </Button>
    ) : null;

  // Con una operación abierta en ese activo se pregunta por ella; sin ninguna, por entrar, hacia donde apunta su señal.
  const abiertaIA = (datos?.posiciones ?? []).find((p) => !p.ficticia);
  const haciaIA = filaResumen[0] ? direccionDe(filaResumen[0]) : null;
  const botonIA =
    enReplay || !ticker || !datosDeMarco ? null : (
      <BotonIA
        peticion={
          abiertaIA
            ? { tipo: 'posicion', ticker, posId: abiertaIA.id }
            : { tipo: 'entrada', ticker, direccion: haciaIA === 'VENTA' ? 'SHORT' : 'LONG', opciones: todos }
        }
      />
    );

  return (
    <Stack gap="sm" ref={cajaRef}>
      {basico ? (
        <div>
          <Title order={4}>Inspección Visual de Estructura</Title>
          <Text size="xs" c="dimmed">
            {AYUDA_ZOOM}
          </Text>
        </div>
      ) : null}

      {basico ? (
        <Stack gap="xs">
          {opcionesBasico.length ? (
            <Stack gap={6}>
              <Group gap="md" align="center" wrap="wrap">
                <Text size="sm" fw={500}>
                  Activo (de tus tarjetas de 🎯):
                </Text>
                {hayAbiertasEnSelector ? (
                  <Group gap={5} wrap="nowrap">
                    <span
                      aria-hidden
                      style={{
                        width: 8,
                        height: 8,
                        borderRadius: '50%',
                        background: 'var(--mantine-color-blue-5)',
                        display: 'inline-block',
                        flexShrink: 0,
                      }}
                    />
                    <Text size="xs" c="dimmed">
                      = tienes una operación abierta
                    </Text>
                  </Group>
                ) : null}
                {botonVolver}
        {botonIA}
                {cargando ? <Loader size="xs" /> : null}
              </Group>
              {/* Botones que saltan de línea: se ven todos los activos, sean cuantos sean. */}
              <Group gap={6} wrap="wrap" role="radiogroup" aria-label="Activo del gráfico">
                {opcionesBasico.map((o) => {
                  const activo = o.value === tickerBasico;
                  return (
                    <Button
                      key={o.value}
                      size="compact-sm"
                      radius="sm"
                      variant={activo ? 'filled' : 'default'}
                      role="radio"
                      aria-checked={activo}
                      aria-label={o.abierta ? `${o.label} (tienes una operación abierta)` : o.label}
                      onClick={() => elegirBasico(o.value)}
                      leftSection={
                        o.abierta ? (
                          <span
                      aria-hidden
                      style={{
                        width: 8,
                        height: 8,
                        borderRadius: '50%',
                        background: 'var(--mantine-color-blue-5)',
                        display: 'inline-block',
                        flexShrink: 0,
                      }}
                    />
                        ) : undefined
                      }
                      fw={activo ? 600 : 400}
                    >
                      {o.label}
                    </Button>
                  );
                })}
              </Group>
            </Stack>
          ) : radarMarco ? (
            <Alert color="blue" variant="light">
              Ahora no hay activos con señal en «🎯 ¿Qué hago ahora?». Cuando aparezca una tarjeta podrás verla aquí.
            </Alert>
          ) : (
            <CargaGrande texto={`Cargando señales del marco ${marco}…`} />
          )}
          {/* Activo nuevo, otro marco o primera carga: spinner grande en lugar del gráfico anterior. */}
          {radarMarco && tickerBasico && cargandoGraficoBasico ? (
            <CargaGrande texto={`Cargando el gráfico de ${tickerBasico} (${marco})…`} />
          ) : null}
          {tickerBasico && datosCoincide && radarMarco && datos?.marco === marco ? (
            <PanelSenalGrafico
              replay={enReplay}
              ticker={tickerBasico}
              marco={marco}
              fila={filaBasico}
              seg={seguimiento}
              precio={velaViva?.close ?? datos?.ultimo_cierre ?? null}
              swing={esSwing}
              posiciones={posicionesBasico}
              gestion={radarMarco.gestion_riesgo_activa !== false}
              onCambiarMarco={cambiarMarcoGlobal}
            />
          ) : null}
        </Stack>
      ) : (
      <Group align="center" gap="md" wrap="wrap">
        {prefs.modo !== 'Todos los activos' && !selectorEnOpciones ? (
          <Text size="xs" c="dimmed">
            {prefs.modo === 'Favoritos' ? '⭐ Favoritos:' : prefs.modo === POR_SECTOR ? `${prefs.sectores.join(', ') || 'Por sector'}:` : 'Lista personalizada:'}
          </Text>
        ) : null}
        {selectorEnOpciones ? null : selectorActivo}
        {botonVolver}
        {botonIA}
        {verCasillaVivo ? (
          <Tooltip
            label="Mueve la última vela con el precio de Yahoo cada 13 segundos y calcula con ella la tabla de arriba, solo de este activo. El RVOL usa el volumen estimado al cierre. El Radar, los avisos y las señales siguen con velas cerradas."
            multiline
            w={320}
            withArrow
            openDelay={300}
          >
            <Checkbox label="Precio en vivo" checked={prefs.enVivo} onChange={(e) => cambiar({ enVivo: e.currentTarget.checked })} />
          </Tooltip>
        ) : null}
        {puedeFantasma ? (
          <Tooltip
            label="Dibuja cómo podría cerrar la vela en curso y mira qué veredicto daría. Es solo una prueba: no cambia el Radar ni envía avisos."
            multiline
            w={300}
            withArrow
            openDelay={300}
          >
            <Button size="compact-xs" variant={fantasmaAbierta ? 'filled' : 'light'} color="violet" onClick={() => {
                setFantasmaAbierta((x) => !x);
                setBarridoAuto(0);
              }}>
              👻 Vela fantasma
            </Button>
          </Tooltip>
        ) : null}
        <Button
          size="compact-xs"
          variant={verOpciones ? 'filled' : 'light'}
          color="gray"
          aria-expanded={verOpciones}
          onClick={() => setOpcionesAbiertas(!verOpciones)}
        >
          ⚙️ Opciones
        </Button>
        {!esSwing && (desdeFecha || hastaFecha) ? (
          <Group gap={4} wrap="nowrap">
            <Badge variant="light" color="orange" tt="none">
              📅 {desdeFecha ? `${desdeFecha}${desdeHora ? ` ${desdeHora}` : ''}` : 'Inicio'} → {hastaFecha ? `${hastaFecha}${hastaHora ? ` ${hastaHora}` : ''}` : 'hoy'}
            </Badge>
            <Button
              size="compact-xs"
              variant="subtle"
              onClick={() => cambiar({ desdeFecha: '', desdeHora: '', hastaFecha: '', hastaHora: '' })}
            >
              ↺ Vista actual
            </Button>
          </Group>
        ) : null}
        {restante ? (
          <Badge variant="light" color={datos?.ultima_alcista ? 'teal' : 'red'}>
            Cierra en {restante}
          </Badge>
        ) : null}
        {cargando ? <Loader size="xs" /> : null}
      </Group>
      )}
      {!basico && verOpciones ? (
        <Paper withBorder p="sm" radius="md" aria-label="Opciones del gráfico">
          <Stack gap="sm">
            <Group align="flex-end" gap="md" wrap="wrap">
              <Stack gap={4}>
                <Text size="sm" fw={500}>
                  Modo de selección de activo:
                </Text>
                <SegmentedControl data={[...MODOS]} value={prefs.modo} onChange={(m) => {
                    setActivoPedido(null);
                    setPedido(null);
                    setVolverA(null);
                    cambiar({ modo: m as Modo });
                  }} aria-label="Modo de selección de activo" />
              </Stack>
              {prefs.modo === POR_SECTOR ? (
                <SelectorSectores
                  tickers={todos}
                  sectores={prefs.sectores}
                  onCambio={(s) => {
                    setOpcionesAbiertas(true); // que no se cierre a medio elegir, al dejar de estar vacía
                    cambiar({ sectores: s });
                  }}
                  ariaLabel="Sectores del gráfico"
                />
              ) : null}
              {prefs.modo === 'Lista personalizada' ? (
                <Group gap={6} align="flex-end" wrap="nowrap" style={{ flex: 1, minWidth: 260 }}>
                  <MultiSelect
                    label="Lista de activos para graficar:"
                    placeholder="Elige activos…"
                    data={todos}
                    disabled={!listaCargada}
                    value={prefs.lista}
                    onChange={(l) => {
                      setOpcionesAbiertas(true); // que no se cierre a medio elegir, al dejar de estar vacía
                      actualizarLista(l);
                    }}
                    searchable
                    style={{ flex: 1 }}
                  />
                  <BotonCargarCache
                    opciones={todos}
                    disabled={!listaCargada}
                    tickersFallback={radar?.tickers_cache}
                    onCargar={actualizarLista}
                    ariaLabel="Cargar lista del gráfico desde caché"
                  />
                </Group>
              ) : null}
            </Group>
            {selectorEnOpciones && prefs.sectores.length > 0 && opciones.length > 0 ? (
              <Stack gap={4} align="flex-start">
                <Text size="sm" fw={500}>
                  Activo:
                </Text>
                {selectorActivo}
              </Stack>
            ) : null}
            {hayGrafico && !esSwing && sesionesDisp.length > 0 ? (
              <Group gap="xs" align="flex-end" wrap="wrap">
                <Select
                  size="xs"
                  label="Desde sesión"
                  placeholder="Últimas velas"
                  data={conFecha(sesionesDisp, desdeFecha)}
                  value={desdeFecha || null}
                  onChange={(v) => {
                    const nueva = v ?? '';
                    const parche: Partial<Prefs> = { desdeFecha: nueva, desdeHora: '' };
                    if (nueva && hastaFecha && hastaFecha < nueva) {
                      parche.hastaFecha = nueva;
                      parche.hastaHora = '';
                    }
                    cambiar(parche);
                  }}
                  clearable
                  w={135}
                />
                {!esSwing && desdeFecha && horasDesde.length > 0 && (
                  <Select
                    size="xs"
                    label={`Desde hora (${marco})`}
                    placeholder="09:30"
                    data={horasDesde}
                    value={desdeHora || null}
                    onChange={(v) => cambiar({ desdeHora: v ?? '' })}
                    clearable
                    w={120}
                  />
                )}
                <Select
                  size="xs"
                  label="Hasta sesión"
                  placeholder="Hoy"
                  data={conFecha(desdeFecha ? sesionesDisp.filter((f) => f >= desdeFecha) : sesionesDisp, hastaFecha)}
                  value={hastaFecha || null}
                  onChange={(v) => cambiar({ hastaFecha: v ?? '', hastaHora: '' })}
                  clearable
                  w={135}
                />
                {!esSwing && hastaFecha && horasHasta.length > 0 && (
                  <Select
                    size="xs"
                    label={`Hasta hora (${marco})`}
                    placeholder="Última vela"
                    data={horasHasta}
                    value={hastaHora || null}
                    onChange={(v) => cambiar({ hastaHora: v ?? '' })}
                    clearable
                    w={120}
                  />
                )}
              </Group>
            ) : null}
            {hayGrafico ? (
              <Group gap="lg" wrap="wrap">
                <Tooltip
                  label="Marcada: solo ves los avisos del activo en vista. Desmarcada: ves los avisos de todos los activos del grupo elegido."
                  multiline
                  w={320}
                  withArrow
                  openDelay={300}
                >
                  <Checkbox
                    label="Permitir avisos solo del activo en vista"
                    checked={prefs.soloActivoAvisos}
                    onChange={(e) => cambiar({ soloActivoAvisos: e.currentTarget.checked })}
                  />
                </Tooltip>
                {datos?.niveles_htf_disponible ? (
                  <Tooltip label={AYUDA_HTF} multiline w={340} withArrow openDelay={300}>
                    <Checkbox
                      label="🧱 Máx./mín. 1D·1W·1M cerca"
                      checked={prefs.nivelesHtf}
                      onChange={(e) => cambiar({ nivelesHtf: e.currentTarget.checked })}
                    />
                  </Tooltip>
                ) : null}
                <Tooltip label={AYUDA_PERFIL} multiline w={340} withArrow openDelay={300}>
                  <Checkbox label="📊 Perfil de volumen" checked={prefs.perfil} onChange={(e) => cambiar({ perfil: e.currentTarget.checked })} />
                </Tooltip>
                <Group gap={6}>
                  <Chip size="xs" {...capa('vwap')}>
                    {esSwing ? 'Ref Vol (20)' : 'VWAP'}
                  </Chip>
                  {!esSwing ? (
                    <Chip size="xs" {...capa('bandas')}>
                      VWAP ±2σ
                    </Chip>
                  ) : null}
                  <Chip size="xs" {...capa('ema9')}>
                    EMA 9
                  </Chip>
                  <Chip size="xs" {...capa('ema21')}>
                    EMA 21
                  </Chip>
                  <Chip size="xs" {...capa('supertrend')}>
                    SuperTrend
                  </Chip>
                </Group>
              </Group>
            ) : null}
            <Text size="xs" c="dimmed">
              {AYUDA_ZOOM}
            </Text>
          </Stack>
        </Paper>
      ) : null}

      {!basico && prefs.modo === 'Favoritos' && radar && !radar.radar_vacio && !opciones.length ? (
        <Alert color="blue" variant="light">
          No tienes activos en ⭐ Favoritos disponibles en este marco temporal. Puedes agregarlos en Radar y Decisión.
        </Alert>
      ) : null}
      {!basico && prefs.modo === POR_SECTOR && radar && !radar.radar_vacio && !opciones.length ? (
        <Alert color="blue" variant="light">
          {prefs.sectores.length ? 'No hay activos de esos sectores en tu Radar.' : 'Selecciona uno o más sectores.'}
        </Alert>
      ) : null}
      {!basico && prefs.modo === 'Lista personalizada' && !radar?.radar_vacio && !opciones.length ? (
        <Alert color="blue" variant="light">
          Selecciona uno o más activos en la lista.
        </Alert>
      ) : null}

      {!basico && filaResumen.length && colsResumen.length && radar ? (
        <TablaRadar
          columnas={colsTabla}
          filas={filasTabla}
          deshabilitarOrdenCabecera
          atenuarFila={(f) => f.Ticker === FILA_FANTASMA && !resFantasma?.alDia}
          umbralEspacioPct={radar.umbral_espacio_pct}
          umbralEspacioAtr={radar.umbral_espacio_atr}
          etiqueta="Resumen del activo"
        />
      ) : null}
      {!basico && ticker && ticker === fueraRadar && !todos.includes(ticker) ? (
        <Text size="xs" c="dimmed">
          {ticker} no está en 📡 Activos en Radar: solo se ve su gráfico, sin veredicto.
        </Text>
      ) : null}
      {!basico && !radarMarco && (fallosRadar || (ticker && radar)) ? (
        <Text size="xs" c="dimmed">
          {fallosRadar ? `No se pudo leer el resumen de ${marco}; se reintenta solo.` : `Cargando el resumen de ${marco}…`}
        </Text>
      ) : null}
      {!basico && verCasillaVivo && prefs.enVivo ? (
        <Text size="xs" c={velaViva ? 'teal' : 'dimmed'}>
          {velaViva && enVivo
            ? `● En vivo con la vela ${enVivo.horario}, que aún no cierra: el veredicto puede cambiar.`
            : avisoVivo || (puedeEnVivo ? 'Esperando el primer precio de la vela siguiente…' : 'Leyendo el precio en vivo…')}
        </Text>
      ) : null}
      {puedeFantasma && fantasmaAbierta && datosCoincide && datos?.marco === marco ? (
        <PanelVelaFantasma
          key={`${ticker}|${marco}`}
          ticker={ticker}
          marco={marco}
          version={`${datos.datos_id ?? ''}|${ultimaVela?.time ?? ''}|${versionAjustes}`}
          enReplay={enReplay}
          onVela={setFantasma}
          onResultado={setResFantasma}
          verOficial={Boolean(velaViva)}
          onCerrar={() => {
            setFantasmaAbierta(false);
            setBarridoAuto(0);
          }}
          // Mientras se cambia al activo pedido, el anterior no se barre.
          barridoAuto={pedido ? 0 : barridoAuto}
          onQuitarBarridoAuto={() => setBarridoAuto(0)}
          ajustes={versionAjustes}
          seguir={
            puedeEnVivo
              ? { puesto: prefs.barridoVivo, posible: prefs.enVivo, vivo: velaViva ? enVivo : null, onCambiar: (barridoVivo) => cambiar({ barridoVivo }) }
              : null
          }
        />
      ) : null}

      {basico && hayGrafico ? (
        <Group gap="sm" wrap="wrap">
          {senalBasico ? (
            <Badge variant="light" color={senalBasico.direccion === 'COMPRA' ? 'teal' : 'red'}>
              Señal: {senalBasico.direccion === 'COMPRA' ? 'comprar' : 'vender'}
            </Badge>
          ) : (
            <Badge variant="light" color="gray">
              Sin señal ahora (esperar)
            </Badge>
          )}
          <Text size="xs" c="dimmed">
            Líneas: Stop y objetivo de la señal (punteadas) y tus operaciones abiertas (entrada, SL y TP).
          </Text>
          {restante ? (
            <Badge variant="light" color={datos?.ultima_alcista ? 'teal' : 'red'}>
              Cierra en {restante}
            </Badge>
          ) : null}
          {velaViva ? (
            <Tooltip
              label={`La última vela se mueve con el precio de Yahoo cada 13 segundos. ${
                esMarcoDias(marco) ? 'La señal se revisa cada 30 minutos y puede cambiar hasta que cierre.' : 'La señal se decide cuando la vela cierra.'
              }`}
              multiline
              w={260}
              withArrow
            >
              <Badge variant="light" color="teal" style={{ cursor: 'help' }}>
                ● En vivo
              </Badge>
            </Tooltip>
          ) : falloVivo ? (
            <Text size="xs" c="dimmed">
              {avisoVivo}
            </Text>
          ) : null}
        </Group>
      ) : null}

      {error ? (
        <Alert color="red" variant="light" title="No se pudo cargar el gráfico">
          {error}
        </Alert>
      ) : null}
      {datos && !datos.disponible ? (
        <Alert color="blue" variant="light">
          {datos.motivo}
        </Alert>
      ) : null}
      {datos?.aviso_rango && datosDeMarco && (desdeFecha || hastaFecha) ? (
        <Alert color="orange" variant="light">
          {datos.aviso_rango}
        </Alert>
      ) : null}
      {radar && !radar.disponible && !todos.length ? (
        <Alert color="blue" variant="light">
          {radar.motivo}
        </Alert>
      ) : null}

      {!basico && (datos?.avisos ?? []).length > 0 ? (
        <Group gap={6} wrap="wrap" aria-label="Avisos de estructura">
          {avisosOrdenados.map((av) => (
            <div
              key={av.id}
              style={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                gap: 8,
                // Los que caben en cada línea se reparten todo el ancho.
                flex: '1 1 auto',
                maxWidth: '100%',
                opacity: yaNoSeMarca(av) ? 0.7 : 1,
                fontSize: '0.82rem',
                padding: '4px 10px',
                borderRadius: 6,
                borderLeft: `4px solid ${av.color}`,
                background: 'rgba(255,255,255,0.05)',
              }}
            >
              <span>{av.texto}</span>
              <ActionIcon
                size="xs"
                variant="subtle"
                color="gray"
                aria-label={`Cerrar aviso ${av.ticker}`}
                onClick={() => void cerrarAviso(av)}
              >
                ✕
              </ActionIcon>
            </div>
          ))}
        </Group>
      ) : null}

      {hayGrafico && datos && !(basico && cargandoGraficoBasico) ? (
        <>
          {basico ? (
            <GraficoVelas datos={datosBasico ?? datos} capas={CAPAS_BASICO} inferior="volumen" nivelesHtf={false} perfil={false} basico senal={senalBasico} vivo={velaViva} />
          ) : (
            <GraficoVelas datos={datos} capas={prefs.capas} inferior={prefs.inferior} nivelesHtf={prefs.nivelesHtf} perfil={prefs.perfil} fantasma={fantasmaVisible} vivo={velaViva} />
          )}

          {basico ? null : (
          <Group align="flex-end" gap="sm" wrap="wrap">
            <Select
              label="Gráfico inferior:"
              w={260}
              allowDeselect={false}
              value={prefs.inferior}
              onChange={(v) => v && cambiar({ inferior: v as GraficoInferior })}
              data={[
                { value: 'volumen', label: 'Volumen' },
                { value: 'squeeze', label: 'TTM Squeeze Momentum' },
                { value: 'votos', label: 'Votos por vela' },
                { value: 'confluencia', label: 'Confluencia (EMA)' },
                { value: 'atr', label: 'ATR (14)' },
                { value: 'rvol', label: 'RVOL (volumen relativo)' },
                { value: 'fuerza', label: 'Fuerza frente al SPY' },
                { value: 'operacion', label: 'Tu operación' },
                { value: 'vale', label: '¿Vale la pena?' },
              ]}
            />
            {prefs.inferior === 'vale' ? (
              <Stack gap={2} mb={4}>
                {miVale ? (
                  <Text size="sm" fw={600} c={miVale.alerta ? 'orange.4' : undefined}>
                    {miVale.texto}
                  </Text>
                ) : (
                  <Text size="xs" c="dimmed">Aún no hay datos para calcularlo en este activo.</Text>
                )}
                {miVale?.sinStop ? (
                  <Text size="xs" fw={600} c="orange.4">
                    ⚠️ Tu operación no tiene Stop en la app: se mide con el que habría propuesto al entrar. Ponlo en la pestaña Posiciones, pulsando su fila.
                  </Text>
                ) : null}
                <Text size="xs" c="dimmed">
                  Línea = lo que queda hasta el próximo freno ÷ lo que hay hasta el Stop. Por encima de 1 (verde), queda más por ganar; por debajo (rojo), arriesgas más. Naranja, bajo cero = tu operación va perdiendo: cuánto lleva del camino de tu entrada a tu Stop (−100%, llegó). El freno es lo que esté más cerca: tu objetivo o un máximo o mínimo anterior (del día, la semana o el mes; en marcos grandes, sin el del día). Sin operación, se mide como si entraras en cada vela con el Stop y el objetivo de la app. Se corta si no hay ninguno delante. Solo mide distancias: no dice qué es más probable, y el precio puede pasar de largo el freno o darse la vuelta antes.
                </Text>
              </Stack>
            ) : prefs.inferior === 'operacion' ? (
              miOperacion ? (
                <Stack gap={2} mb={4}>
                  <Text size="sm" fw={600} c={miOperacion.alerta ? 'orange.4' : undefined}>
                    {miOperacion.ahora}. {miOperacion.maximo}
                  </Text>
                  {miOperacion.sinStop ? (
                    <Text size="xs" fw={600} c="orange.4">
                      ⚠️ No tiene Stop en la app: ningún aviso te dirá cuándo cortar la pérdida. Se pone en la pestaña Posiciones, pulsando su fila.
                    </Text>
                  ) : null}
                  <Text size="xs" c="dimmed">
                    Línea = lo que ganabas (verde) o perdías (rojo) al cierre de cada vela, sin comisiones. Punto amarillo = lo máximo que llegaste a ganar dentro de una vela: si queda separado de la línea, la vela cerró peor · Azul = tus ventas{miOperacion.cerrada ? ' (la última, tu salida) · Punteada = tu entrada.' : ' parciales · Punteadas = tu entrada, tu Stop y tu objetivo.'}
                    {miOperacion.porPartes ? ' Todo cuenta la operación entera: lo que ya cobraste más lo que queda abierto.' : ''}
                    {miOperacion.otras ? ` Tienes ${miOperacion.otras} más abierta${miOperacion.otras === 1 ? '' : 's'} en ${datos.ticker}: aquí se ve la última en la que entraste.` : ''}
                  </Text>
                </Stack>
              ) : (
                <Text size="xs" c="dimmed" mb={8}>
                  No tienes ninguna operación abierta en {datos.ticker}, ni cerrada dentro de las velas que se ven. Cuando registres una, aquí verás lo que ganas o pierdes vela a vela, tu máximo y cuánto has devuelto.
                </Text>
              )
            ) : prefs.inferior === 'volumen' ? (
              <Stack gap={2} mb={4}>
                <Text size="xs" c="dimmed">
                  {datos && clasePar(datos.ticker) === 'divisa'
                    ? 'Las divisas no tienen volumen real en Yahoo: aquí estas barras no dicen nada.'
                    : 'Barras = cuánto se negoció en cada vela. Alta = mucho interés; baja = poco. Un movimiento con barras altas es más fiable que uno con barras bajas.'}
                </Text>
                <Text size="xs" c="dimmed">
                  Verde = la vela cerró por encima de donde abrió · Rojo = por debajo. El color es el de la vela: no dice si hubo más compradores o vendedores.
                  {datos && ['5m', '15m', '1h'].includes(datos.marco) && !clasePar(datos.ticker) ? ' Al abrir y al cerrar la bolsa casi siempre es alto: para saber si es más de lo normal a esa hora, mira el RVOL.' : ''}
                </Text>
              </Stack>
            ) : prefs.inferior === 'squeeze' ? (
              <Stack gap={2} mb={4}>
                <Text size="xs" c="dimmed">
                  Barras = impulso: hacia dónde empuja el precio y con cuánta fuerza. Verde claro = sube y gana fuerza · Verde oscuro = sube, pero la pierde · Rojo claro = baja y gana fuerza · Rojo oscuro = baja, pero la pierde.
                </Text>
                <Text size="xs" c="dimmed">
                  Puntos = compresión. Rojo = el precio está comprimido y puede venir un movimiento fuerte, sin decir hacia qué lado · Verde = sin comprimir. Al pasar de rojo a verde se libera: mira entonces el color de las barras.
                </Text>
              </Stack>
            ) : prefs.inferior === 'votos' ? (
              <Text size="xs" c="dimmed" mb={8}>
                Azul = estrategias (LONG arriba / SHORT abajo) · Verde = indicadores alcistas · Rojo = indicadores bajistas.
              </Text>
            ) : prefs.inferior === 'confluencia' ? (
              <Text size="xs" c="dimmed" mb={8}>
                Línea fina = Confluencia por vela · Línea gruesa = EMA {datos?.confluencia?.periodo_ema ?? 9} (verde ≥ 0, roja &lt; 0) · Punteadas = umbral del veredicto.
              </Text>
            ) : prefs.inferior === 'rvol' ? (
              <Stack gap={2} mb={4}>
                <Text size="xs" c="dimmed">
                  {clasePar(datos.ticker) === 'divisa'
                    ? 'Las divisas no tienen volumen real en Yahoo: aquí el RVOL no dice nada.'
                    : `Volumen de cada vela frente a lo normal ${['5m', '15m', '1h'].includes(datos.marco) ? 'a esa misma hora' : `en las ${datos.marco === '1W' ? 12 : 20} velas anteriores`}. Punteada = 1x, lo normal.`}
                </Text>
                <Text size="xs" c="dimmed">
                  Gris = menos de lo normal: los movimientos fallan más · Azul = normal · Ámbar = desde 1.5x, mucho interés. No dice la dirección.
                </Text>
              </Stack>
            ) : prefs.inferior === 'fuerza' ? (
              <Stack gap={2} mb={4}>
                <Text size="xs" c="dimmed">
                  {sinCompararConSpy(datos.ticker)
                    ? `En ${datos.ticker} no se compara con el SPY: es solo lo que lleva ${datos.es_swing ? 'en cada vela' : 'desde que abrió su sesión'}.`
                    : datos.es_swing
                      ? 'Lo que hizo el activo en cada vela menos lo que hizo el SPY en la misma.'
                      : 'Lo que lleva el activo desde la apertura menos lo que lleva el SPY. Cada día empieza de cero.'}
                </Text>
                {sinCompararConSpy(datos.ticker) ? null : (
                  <Text size="xs" c="dimmed">
                    Verde = va mejor que el mercado · Rojo = va peor. Puede estar en verde y bajando, si el SPY baja más.
                  </Text>
                )}
              </Stack>
            ) : prefs.inferior === 'atr' ? (
              <Stack gap={2} mb={4}>
                {recorrido ? (
                  <Tooltip label={AYUDA_RECORRIDO} multiline w={340} withArrow openDelay={300}>
                    <Text size="sm" fw={600} c={recorrido.pct >= 80 ? 'orange.4' : undefined} style={{ cursor: 'help', width: 'fit-content' }}>
                      {recorrido.texto}
                    </Text>
                  </Tooltip>
                ) : null}
                <Text size="xs" c="dimmed">
                  {esMarcoDias(datos.marco)
                    ? `Línea roja = cuánto suele moverse en ${datos.marco === '1D' ? 'un día (media de 14 días' : 'una semana (media de 14 semanas'}, contando los saltos). Si sube, últimamente se mueve más; si baja, se está calmando.`
                    : `Línea roja = tamaño medio de cada vela de ${datos.marco} (14 velas, contando los saltos). Alta = velas grandes, va rápido; baja = velas pequeñas, va despacio.${recorrido ? ' No es lo que queda del recorrido: puede estar abajo y haber hecho solo la mitad de un día normal.' : ''}`}
                </Text>
                <Text size="xs" c="dimmed">
                  El ATR dice cuánto se mueve el precio, no hacia dónde. Para la dirección, mira el veredicto y la confluencia.
                </Text>
              </Stack>
            ) : null}
          </Group>
          )}
        </>
      ) : null}
    </Stack>
  );
}
