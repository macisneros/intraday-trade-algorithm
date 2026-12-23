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
import { cuentaAtras, esMarcoDias, filaConEspacio, type GraficoInferior, type SenalGrafico, type VelaSupuesta } from './formato';
import { GraficoVelas, type CapasGrafico } from './GraficoVelas';
import { PanelVelaFantasma, type ResultadoFantasma } from './PanelVelaFantasma';
import { EVENTO_VER_BARRIDO, tomarPeticionBarrido } from './pedirBarrido';
import { usePrecioEnVivo } from './usePrecioEnVivo';

const CLAVE_PREFS = 'warren.grafico';
const REFRESCO_MS = 60_000;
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
  capas: { vwap: false, bandas: false, ema9: false, ema21: false, supertrend: false },
  inferior: 'volumen',
  desdeFecha: '',
  desdeHora: '',
  hastaFecha: '',
  hastaHora: '',
};

const INFERIORES_VALIDOS: readonly GraficoInferior[] = ['volumen', 'squeeze', 'votos', 'confluencia'];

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
  const [ahora, setAhora] = useState(() => Date.now());
  const [fantasmaAbierta, setFantasmaAbierta] = useState(false);
  const [opcionesAbiertas, setOpcionesAbiertas] = useState(false);
  const [fantasma, setFantasma] = useState<VelaSupuesta | null>(null);
  const [resFantasma, setResFantasma] = useState<ResultadoFantasma | null>(null);
  const desdeFecha = prefs.desdeFecha;
  const desdeHora = prefs.desdeHora;
  const hastaFecha = prefs.hastaFecha;
  const hastaHora = prefs.hastaHora;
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

  // Carga inicial de Lista personalizada compartida con Streamlit en `.ticker_cache.json`.
  useEffect(() => {
    const ctrl = new AbortController();
    obtenerListaGraficoApi(ctrl.signal)
      .then((res) => {
        if (precargadoDesdeCacheRef.current) return;
        if (Array.isArray(res.tickers)) {
          setPrefs((prev) => ({
            ...prev,
            lista: res.tickers,
            ticker: prev.modo === 'Lista personalizada' && res.activo && !pedidoRef.current ? res.activo : prev.ticker,
          }));
        }
      })
      .catch(() => {});
    return () => ctrl.abort();
  }, []);

  const cambiar = useCallback(
    (parcial: Partial<Prefs>) =>
      setPrefs((prev) => {
        const nuevo = { ...prev, ...parcial };
        try {
          window.localStorage.setItem(CLAVE_PREFS, JSON.stringify(nuevo));
        } catch {
          // Ignorado.
        }
        return nuevo;
      }),
    [],
  );

  // Activos del radar en este marco (sin heatmaps para reducir tamaño de payload y tiempo de parseo).
  // `porPasos`: el resumen sale con el veredicto y su Prob. Éxito llega un momento después. En el modo
  // básico no: la probabilidad decide el color y el plan de la señal.
  const cargarRadar = useCallback(async (porPasos = false) => {
    abortRadarRef.current?.abort();
    const ctrl = new AbortController();
    abortRadarRef.current = ctrl;
    const recibir = (r: RadarResponse) => {
      if (!ctrl.signal.aborted) setRadar(r);
    };
    try {
      if (porPasos && !basico) await obtenerRadarPorPasos(marco, ctrl.signal, recibir, { sinHeatmaps: true });
      else recibir(await obtenerRadar(marco, ctrl.signal, { sinHeatmaps: true }));
    } catch (e) {
      if ((e as Error).name !== 'AbortError' && !ctrl.signal.aborted) setRadar(null);
    }
  }, [marco, basico]);

  const todos = useMemo(() => (radar?.filas ?? []).map((f) => String(f.Ticker ?? '')).filter(Boolean), [radar]);
  const mapaSectores = useSectores(!basico && prefs.modo === POR_SECTOR);
  const opciones = useMemo(() => {
    if (prefs.modo === 'Favoritos') return (radar?.favoritos ?? []).filter((t) => todos.includes(t));
    if (prefs.modo === 'Lista personalizada') return prefs.lista.filter((t) => todos.includes(t));
    // Mientras llegan los sectores se ven todos: así no se cambia de activo.
    if (prefs.modo === POR_SECTOR && mapaSectores) return filtrarPorSector(todos, prefs.sectores, mapaSectores);
    return todos;
  }, [prefs.modo, prefs.lista, prefs.sectores, mapaSectores, radar, todos]);
  useEffect(() => {
    const atender = () => {
      const p = tomarPeticionBarrido();
      if (!p) return;
      pedidoRef.current = true;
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
      if (tk) setElegidoBasico(tk);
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
    elegidoBasico && !conSenal.some((x) => x.ticker === elegidoBasico) && todosMarco.includes(elegidoBasico) ? elegidoBasico : '';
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
    setElegidoBasico(tk);
    guardarActivoGrafico(tk);
  };
  const ticker = basico ? tickerBasico : tickerAvanzado;

  const actualizarLista = (nuevaLista: string[], forzarModoLista = false) => {
    const activo = nuevaLista.includes(ticker) ? ticker : (nuevaLista[0] ?? '');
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
  const claveCacheGrafico = useCallback(
    (tk: string) =>
      // Sin el instante de Replay del radar: cada paso de Replay ya cambia `versionAjustes`, y si la clave
      // dependiera de la respuesta del radar el gráfico se volvería a descargar al llegar esta.
      [
        radar?.datos_id ?? '',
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
      radar?.datos_id,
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
      const esMarcoSwing = ['4h', '1D', '1W'].includes(marco);
      void obtenerGrafico(tk, marco, {
        nivelesHtf: prefs.nivelesHtf,
        perfilVolumen: prefs.perfil,
        inferior: prefs.inferior,
        soloActivoAvisos: prefs.soloActivoAvisos,
        activosAvisos: prefs.soloActivoAvisos ? [tk] : opciones,
        desdeFecha: !esMarcoSwing && desdeFecha ? desdeFecha : undefined,
        desdeHora: !esMarcoSwing && desdeHora ? desdeHora : undefined,
        hastaFecha: !esMarcoSwing && hastaFecha ? hastaFecha : undefined,
        hastaHora: !esMarcoSwing && hastaHora ? hastaHora : undefined,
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
      opciones,
      desdeFecha,
      desdeHora,
      hastaFecha,
      hastaHora,
      guardarEnCacheGrafico,
    ],
  );

  const cargarGrafico = useCallback(
    async (silencioso = false) => {
      if (!ticker) {
        setDatos(null);
        setCargando(false);
        return;
      }
      const clave = radar?.datos_id ? claveCacheGrafico(ticker) : '';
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
        const esMarcoSwing = ['4h', '1D', '1W'].includes(marco);
        const r = await obtenerGrafico(
          ticker,
          marco,
          {
            nivelesHtf: prefs.nivelesHtf,
            perfilVolumen: prefs.perfil,
            inferior: prefs.inferior,
            soloActivoAvisos: prefs.soloActivoAvisos,
            activosAvisos: prefs.soloActivoAvisos ? [ticker] : opciones,
            desdeFecha: !esMarcoSwing && desdeFecha ? desdeFecha : undefined,
            desdeHora: !esMarcoSwing && desdeHora ? desdeHora : undefined,
            hastaFecha: !esMarcoSwing && hastaFecha ? hastaFecha : undefined,
            hastaHora: !esMarcoSwing && hastaHora ? hastaHora : undefined,
          },
          ctrl.signal,
        );
        if (clave) guardarEnCacheGrafico(clave, r);
        setDatos(r);
        setError(null);
      } catch (e) {
        if ((e as Error).name !== 'AbortError') setError(e instanceof Error ? e.message : 'No se pudo cargar.');
      } finally {
        if (abortRef.current === ctrl) enCursoRef.current = false;
        if (!ctrl.signal.aborted) setCargando(false);
      }
    },
    [
      ticker,
      radar?.datos_id,
      claveCacheGrafico,
      guardarEnCacheGrafico,
      marco,
      prefs.nivelesHtf,
      prefs.perfil,
      prefs.inferior,
      prefs.soloActivoAvisos,
      opciones,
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
    if (!autoRefresh) return;
    const id = window.setInterval(() => {
      void cargarRadar();
      void cargarGrafico(true);
    }, REFRESCO_MS);
    return () => window.clearInterval(id);
  }, [cargarGrafico, cargarRadar, autoRefresh]);
  // Posición abierta, ampliada o cerrada (en cualquier pestaña): sin caché del cliente para no volver a pintar
  // la posición anterior.
  useEffect(() => {
    const onPosiciones = () => {
      cacheGraficoRef.current.clear();
      abortRef.current?.abort();
      enCursoRef.current = false;
      void cargarGrafico(true);
      void cargarRadar();
    };
    window.addEventListener(EVENTO_POSICIONES_CAMBIADAS, onPosiciones);
    return () => window.removeEventListener(EVENTO_POSICIONES_CAMBIADAS, onPosiciones);
  }, [cargarGrafico, cargarRadar]);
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
      void cargarRadar();
      void cargarGrafico(true);
    },
  });

  const datosCoincide = datos?.ticker === ticker;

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
    !enReplay && !hastaFecha && datosCoincide && datos?.marco === marco && Boolean(datos?.disponible);
  const { vivo: enVivo, aviso: avisoVivo, fallo: falloVivo } = usePrecioEnVivo(
    puedeEnVivo && (basico || prefs.enVivo),
    ticker,
    marco,
    `${datos?.datos_id ?? ''}|${ultimaVela?.time ?? ''}|${versionAjustes}`,
    cajaRef,
  );
  const velaViva = useMemo<VelaSupuesta | null>(
    () =>
      enVivo && enVivo.time !== null && ultimaVela && enVivo.time >= ultimaVela.time
        ? { time: enVivo.time, open: enVivo.open!, high: enVivo.high!, low: enVivo.low!, close: enVivo.close!, abajo: enVivo.abajo }
        : null,
    [enVivo, ultimaVela],
  );
  const filaResumen = useMemo(() => {
    const base = (radar?.resumen_filas ?? radar?.filas ?? []).filter((f) => String(f.Ticker) === ticker);
    if (!base.length) return base;
    if (velaViva && enVivo) return [filaConEspacio({ ...base[0], ...enVivo.resumen_fila }, enVivo.espacio_usd, enVivo.r_espacio)];
    return [filaConEspacio(base[0], datosCoincide ? datos?.espacio_usd : null, datosCoincide ? datos?.r_espacio : null)];
  }, [radar, ticker, datosCoincide, datos?.espacio_usd, datos?.r_espacio, velaViva, enVivo]);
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
  const sesionesDisp = datos?.sesiones_disponibles ?? [];
  const horasDesde = desdeFecha ? (datos?.horas_por_sesion?.[desdeFecha] ?? []) : [];
  const horasHastaRaw = hastaFecha ? (datos?.horas_por_sesion?.[hastaFecha] ?? []) : [];
  const horasHasta =
    desdeFecha && hastaFecha === desdeFecha && desdeHora
      ? horasHastaRaw.filter((h) => h >= desdeHora)
      : horasHastaRaw;

  // Limpiar fechas/horas si dejan de existir tras cambiar marco o retroceder en Modo Replay.
  useEffect(() => {
    if (!sesionesDisp.length) return;
    const parcial: Partial<Prefs> = {};
    if (desdeFecha && !sesionesDisp.includes(desdeFecha)) {
      parcial.desdeFecha = '';
      parcial.desdeHora = '';
    }
    if (hastaFecha && !sesionesDisp.includes(hastaFecha)) {
      parcial.hastaFecha = '';
      parcial.hastaHora = '';
    }
    if (Object.keys(parcial).length > 0) cambiar(parcial);
  }, [sesionesDisp, desdeFecha, hastaFecha, cambiar]);

  useEffect(() => {
    if (hastaHora && horasHasta.length > 0 && !horasHasta.includes(hastaHora)) {
      cambiar({ hastaHora: '' });
    }
  }, [hastaHora, horasHasta, cambiar]);
  // Sin activos que elegir (Favoritos o lista vacíos), las opciones se abren solas: ahí se cambia el modo o la lista.
  const verOpciones = opcionesAbiertas || Boolean(radar && todos.length && !opciones.length);
  const usarRadioRapido = prefs.modo !== 'Todos los activos' && opciones.length > 0 && opciones.length <= 12;
  const hayGrafico = Boolean(ticker && datos?.disponible);
  // Modo básico: aún no están las velas del activo y marco elegidos (las recargas silenciosas no cuentan).
  const cargandoGraficoBasico = basico && Boolean(ticker) && (cargando || !datosCoincide || datos?.marco !== marco);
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
    const actual = velaViva?.close ?? datos?.ultimo_cierre;
    return [
      { ...filaResumen[0], Vela: `${velaViva ? 'En vivo' : 'Ahora'}${typeof actual === 'number' ? ` $${actual.toFixed(2)}` : ''}` },
      { ...filaConEspacio(res.resumen_fila, res.espacio_usd, res.r_espacio), Ticker: FILA_FANTASMA, Vela: `👻 $${precio.toFixed(2)}` },
    ];
  }, [filaResumen, resFantasma, velaViva, datos?.ultimo_cierre]);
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
        {prefs.modo !== 'Todos los activos' ? (
          <Text size="xs" c="dimmed">
            {prefs.modo === 'Favoritos' ? '⭐ Favoritos:' : prefs.modo === POR_SECTOR ? `${prefs.sectores.join(', ') || 'Por sector'}:` : 'Lista personalizada:'}
          </Text>
        ) : null}
        {opciones.length > 0 ? (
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
                cambiar({ ticker: v });
                if (prefs.modo === 'Lista personalizada') void guardarListaGraficoApi(prefs.lista, v).catch(() => {});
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
                cambiar({ ticker: v });
                if (prefs.modo === 'Lista personalizada') void guardarListaGraficoApi(prefs.lista, v).catch(() => {});
              }}
              searchable
              allowDeselect={false}
              w={160}
            />
          )
        ) : null}
        {puedeEnVivo ? (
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
                <SegmentedControl data={[...MODOS]} value={prefs.modo} onChange={(m) => cambiar({ modo: m as Modo })} aria-label="Modo de selección de activo" />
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
                    tickersFallback={radar?.tickers_cache}
                    onCargar={actualizarLista}
                    ariaLabel="Cargar lista del gráfico desde caché"
                  />
                </Group>
              ) : null}
            </Group>
            {hayGrafico && !esSwing && sesionesDisp.length > 0 ? (
              <Group gap="xs" align="flex-end" wrap="wrap">
                <Select
                  size="xs"
                  label="Desde sesión"
                  placeholder="Últimas velas"
                  data={sesionesDisp}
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
                  data={desdeFecha ? sesionesDisp.filter((f) => f >= desdeFecha) : sesionesDisp}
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

      {!basico && prefs.modo === 'Favoritos' && radar && !opciones.length ? (
        <Alert color="blue" variant="light">
          No tienes activos en ⭐ Favoritos disponibles en este marco temporal. Puedes agregarlos en 1️⃣ Radar y Decisión.
        </Alert>
      ) : null}
      {!basico && prefs.modo === POR_SECTOR && radar && !opciones.length ? (
        <Alert color="blue" variant="light">
          {prefs.sectores.length ? 'No hay activos de esos sectores en tu Radar.' : 'Selecciona uno o más sectores.'}
        </Alert>
      ) : null}
      {!basico && prefs.modo === 'Lista personalizada' && !opciones.length ? (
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
      {!basico && puedeEnVivo && prefs.enVivo ? (
        <Text size="xs" c={velaViva ? 'teal' : 'dimmed'}>
          {velaViva && enVivo ? `● En vivo con la vela ${enVivo.horario}, que aún no cierra: el veredicto puede cambiar.` : avisoVivo}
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
              ]}
            />
            {prefs.inferior === 'votos' ? (
              <Text size="xs" c="dimmed" mb={8}>
                Azul = estrategias (LONG arriba / SHORT abajo) · Verde = indicadores alcistas · Rojo = indicadores bajistas.
              </Text>
            ) : prefs.inferior === 'confluencia' ? (
              <Text size="xs" c="dimmed" mb={8}>
                Línea fina = Confluencia por vela · Línea gruesa = EMA {datos?.confluencia?.periodo_ema ?? 9} (verde ≥ 0, roja &lt; 0) · Punteadas = umbral del veredicto.
              </Text>
            ) : null}
          </Group>
          )}
        </>
      ) : null}
    </Stack>
  );
}
