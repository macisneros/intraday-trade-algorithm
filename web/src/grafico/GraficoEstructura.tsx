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
import { cuentaAtras, type SenalGrafico } from './formato';
import { GraficoVelas, type CapasGrafico, type GraficoInferior } from './GraficoVelas';

const CLAVE_PREFS = 'warren.grafico';
const REFRESCO_MS = 60_000;
const MODOS = ['Todos los activos', 'Favoritos', 'Lista personalizada'] as const;
type Modo = (typeof MODOS)[number];
// Respaldo si la API aún no manda `resumen_columnas` (mismo orden que Streamlit encima de la gráfica).
const COLS_RESUMEN = ['Regimen', 'Setup', 'Divergencia', 'Ext_ATR', 'Espacio', 'Impulso', 'RVOL', 'ATR', 'Confluencia', 'Prob_1R', 'Veredicto'];
const AYUDA_R_ESPACIO =
  '1R: distancia en dólares por acción entre el precio y el Stop Loss (calculado con el método de Stop Loss del marco). ' +
  'Es la unidad con la que se mide el **Espacio**.';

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
  nivelesHtf: boolean;
  perfil: boolean;
  soloActivoAvisos: boolean;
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
  nivelesHtf: true,
  perfil: false,
  soloActivoAvisos: false,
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
      nivelesHtf: p.nivelesHtf ?? true,
      perfil: Boolean(p.perfil),
      soloActivoAvisos: Boolean(p.soloActivoAvisos),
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
            ticker: prev.modo === 'Lista personalizada' && res.activo ? res.activo : prev.ticker,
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
  const cargarRadar = useCallback(async () => {
    abortRadarRef.current?.abort();
    const ctrl = new AbortController();
    abortRadarRef.current = ctrl;
    try {
      const r = await obtenerRadar(marco, ctrl.signal, { sinHeatmaps: true });
      if (!ctrl.signal.aborted) setRadar(r);
    } catch (e) {
      if ((e as Error).name !== 'AbortError' && !ctrl.signal.aborted) setRadar(null);
    }
  }, [marco]);

  const todos = useMemo(() => (radar?.filas ?? []).map((f) => String(f.Ticker ?? '')).filter(Boolean), [radar]);
  const opciones = useMemo(() => {
    if (prefs.modo === 'Favoritos') return (radar?.favoritos ?? []).filter((t) => todos.includes(t));
    if (prefs.modo === 'Lista personalizada') return prefs.lista.filter((t) => todos.includes(t));
    return todos;
  }, [prefs.modo, prefs.lista, radar, todos]);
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
      })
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
    void cargarRadar();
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
    void cargarRadar();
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
  const filaResumen = useMemo(() => {
    const base = (radar?.resumen_filas ?? radar?.filas ?? []).filter((f) => String(f.Ticker) === ticker);
    if (!base.length) return base;
    const f = { ...base[0] };
    const espUsd = datosCoincide ? datos?.espacio_usd : null;
    const rEsp = datosCoincide ? datos?.r_espacio : null;
    if (typeof espUsd === 'number' && espUsd > 0 && typeof f.Espacio === 'string' && f.Espacio.trim() && f.Espacio !== '-') {
      let txt = f.Espacio;
      if (typeof rEsp === 'number' && rEsp > 0 && /\d+(?:\.\d+)?R \(/.test(txt)) {
        txt = txt.replace(/\d+(?:\.\d+)?R \(/, `${(espUsd / rEsp).toFixed(3)}R (`);
      }
      f.Espacio = `${txt} - $${espUsd.toFixed(2)}`;
    }
    f.R_Espacio = typeof rEsp === 'number' && rEsp > 0 ? `$${rEsp.toFixed(2)}` : '-';
    return [f];
  }, [radar, ticker, datosCoincide, datos?.espacio_usd, datos?.r_espacio]);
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
  const usarRadioRapido = prefs.modo !== 'Todos los activos' && opciones.length > 0 && opciones.length <= 12;
  const hayGrafico = Boolean(ticker && datos?.disponible);
  // Modo básico: aún no están las velas del activo y marco elegidos (las recargas silenciosas no cuentan).
  const cargandoGraficoBasico = basico && Boolean(ticker) && (cargando || !datosCoincide || datos?.marco !== marco);
  const restante = cuentaAtras(datos?.cierre_vela_ms ?? null, ahora);
  const esSwing = datos?.es_swing ?? ['4h', '1D', '1W'].includes(marco);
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
    <Stack gap="sm">
      <Group justify="space-between" align="flex-end">
        <div>
          <Title order={4}>Inspección Visual de Estructura</Title>
          <Text size="xs" c="dimmed">
            Rueda del ratón = zoom · arrastrar = desplazar, como en TradingView.
          </Text>
        </div>
      </Group>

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
              precio={datos?.ultimo_cierre ?? null}
              swing={esSwing}
              posiciones={posicionesBasico}
              gestion={radarMarco.gestion_riesgo_activa !== false}
              onCambiarMarco={cambiarMarcoGlobal}
            />
          ) : null}
        </Stack>
      ) : (
      <Group align="flex-end" gap="md" wrap="wrap">
        <Stack gap={4}>
          <Text size="sm" fw={500}>
            Modo de selección de activo:
          </Text>
          <SegmentedControl data={[...MODOS]} value={prefs.modo} onChange={(m) => cambiar({ modo: m as Modo })} aria-label="Modo de selección de activo" />
        </Stack>
        {prefs.modo === 'Lista personalizada' ? (
          <Group gap={6} align="flex-end" wrap="nowrap" style={{ flex: 1, minWidth: 260 }}>
            <MultiSelect
              label="Lista de activos para graficar:"
              placeholder="Elige activos…"
              data={todos}
              value={prefs.lista}
              onChange={actualizarLista}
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
        {opciones.length > 0 ? (
          usarRadioRapido ? (
            <Stack gap={4}>
              <Text size="sm" fw={500}>
                Selecciona el Activo:
              </Text>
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
            </Stack>
          ) : (
            <Select
              label="Selecciona el Activo:"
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
        {cargando ? <Loader size="xs" mb={10} /> : null}
      </Group>
      )}

      {!basico && prefs.modo === 'Favoritos' && radar && !opciones.length ? (
        <Alert color="blue" variant="light">
          No tienes activos en ⭐ Favoritos disponibles en este marco temporal. Puedes agregarlos en 1️⃣ Radar y Decisión.
        </Alert>
      ) : null}
      {!basico && prefs.modo === 'Lista personalizada' && !opciones.length ? (
        <Alert color="blue" variant="light">
          Selecciona uno o más activos en la lista.
        </Alert>
      ) : null}

      {!basico && filaResumen.length && colsResumen.length && radar ? (
        <TablaRadar
          columnas={colsResumen}
          filas={filaResumen}
          umbralEspacioPct={radar.umbral_espacio_pct}
          umbralEspacioAtr={radar.umbral_espacio_atr}
          etiqueta="Resumen del activo"
        />
      ) : null}

      {!basico && hayGrafico && !esSwing && sesionesDisp.length > 0 && (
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
          {(desdeFecha || hastaFecha) && (
            <Button
              size="compact-xs"
              variant="subtle"
              onClick={() =>
                cambiar({
                  desdeFecha: '',
                  desdeHora: '',
                  hastaFecha: '',
                  hastaHora: '',
                })
              }
            >
              ↺ Vista actual
            </Button>
          )}
        </Group>
      )}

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
        </Group>
      ) : null}

      {!basico && hayGrafico && (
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
          {restante ? (
            <Badge variant="light" color={datos?.ultima_alcista ? 'teal' : 'red'}>
              Cierra en {restante}
            </Badge>
          ) : null}
        </Group>
      )}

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
        <Stack gap={4} aria-label="Avisos de estructura">
          {(datos?.avisos ?? []).map((av) => (
            <div
              key={av.id}
              style={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                gap: 8,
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
        </Stack>
      ) : null}

      {hayGrafico && datos && !(basico && cargandoGraficoBasico) ? (
        <>
          {basico ? (
            <GraficoVelas datos={datosBasico ?? datos} capas={CAPAS_BASICO} inferior="volumen" nivelesHtf={false} perfil={false} basico senal={senalBasico} />
          ) : (
            <GraficoVelas datos={datos} capas={prefs.capas} inferior={prefs.inferior} nivelesHtf={prefs.nivelesHtf} perfil={prefs.perfil} />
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
