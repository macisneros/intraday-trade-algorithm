import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import {
  Accordion,
  ActionIcon,
  Alert,
  Badge,
  Box,
  Button,
  Checkbox,
  Divider,
  Group,
  Loader,
  Paper,
  Progress,
  SegmentedControl,
  Select,
  Stack,
  Switch,
  Text,
  TextInput,
  Tooltip,
} from '@mantine/core';
import {
  ErrorApi,
  copiarMarcoApi,
  guardarAjustes,
  obtenerAvanzados,
  obtenerConfig,
  obtenerEstadoGlobal,
  obtenerEstadoReplay,
  obtenerMacro,
  obtenerNotificacionesAjustes,
  restablecerAjustesApi,
  validarTickers,
} from '../api/cliente';
import type { AvanzadosMarco, MacroResponse, NotificacionesAjustesResponse } from '../api/tipos';
import { alTerminarEsperaVelas, iniciarEsperaVelas, useEsperandoVelas, useVelasSinRespuesta } from '../velas/cargaVelas';
import { useCargaMarco } from '../marco/cargaMarco';
import { useCargaReplay } from '../replay/cargaReplay';
import { useBloqueoUi } from '../util/bloqueoUi';
import { SeccionMacro } from './SeccionMacro';
import { MAX_LINEAS_CAMBIOS, etiquetaAjuste, lineasDeCambios, type LineaCambio } from './cambiosPendientes';
import { SeccionAvanzados } from './SeccionAvanzados';
import { SeccionVistas } from './SeccionVistas';
import { SectoresRadar } from './SectoresRadar';
import { COLOR_FEEDBACK, type Feedback } from './feedback';
import { SeccionNotificaciones } from './SeccionNotificaciones';
import { SeccionAlertas } from './SeccionAlertas';
import { SeccionGrabacion } from './SeccionGrabacion';
import { SeccionReplayRetro } from './SeccionReplayRetro';
import { SeccionDatos } from './SeccionDatos';
import { SeccionPresets } from './SeccionPresets';
import {
  DEFECTOS_STOP,
  MARCOS,
  MAX_PCT_STOP,
  METODOS_SL,
  PERIODOS,
  camposDeMetodo,
  diferencias,
  formatoUsd,
  leerCompartidos,
  leerStop,
  separarTickers,
  type Valores,
} from './campos';
import { esListaTextos, usePersistente } from '../util/usePersistente';
import { useMarcoGlobal } from '../marco/useMarcoGlobal';
import { CampoNumero } from '../util/CampoNumero';
import { MILES_CON_COMA } from '../tema';

interface Props {
  /** Se llama tras guardar, para que las pantallas vuelvan a pedir sus datos. */
  onGuardado?: () => void;
}



function num(v: unknown, def = 0): number {
  if (v === '' || v === null || v === undefined) return def;
  const n = typeof v === 'number' ? v : Number(v);
  return Number.isFinite(n) ? n : def;
}

function Campo({ ayuda, children }: { ayuda?: string; children: ReactNode }) {
  if (!ayuda) return <>{children}</>;
  return (
    <Tooltip label={ayuda} multiline w={300} withArrow openDelay={400} position="right">
      <div>{children}</div>
    </Tooltip>
  );
}

/** Los favoritos solo cuentan como cambio de esta barra al quitar activos del Radar o al deshacerlo. */
const compartidosConFavoritos = (config: Valores): Valores => ({
  ...leerCompartidos(config),
  favoritos_ejecucion: (config.favoritos_ejecucion as string[] | undefined) ?? [],
});

/** Lee varios marcos a la vez; el que falle se queda fuera. */
async function leerMarcos<T>(marcos: Set<string>, leer: (marco: string) => Promise<T>): Promise<Record<string, T>> {
  const pares = await Promise.all([...marcos].map(async (m) => [m, await leer(m).catch(() => null)] as const));
  return Object.fromEntries(pares.filter((p): p is readonly [string, Awaited<T>] => p[1] !== null));
}

const soloDe = <T,>(todos: Record<string, T>, marcos: Record<string, unknown>): Record<string, T> =>
  Object.fromEntries(Object.entries(todos).filter(([m]) => m in marcos));

/** Lo editado y sin guardar de cada marco, puesto sobre sus valores nuevos: solo lo que se tocó aquí, para no
 * deshacer lo que cambió otra pantalla. Si un marco no se pudo leer, se queda como estaba. */
function rebasarMarcos(
  editados: Record<string, Valores>,
  antes: (marco: string) => Valores | undefined,
  nuevos: (marco: string) => Valores | undefined,
): Record<string, Valores> {
  const salida: Record<string, Valores> = {};
  for (const [m, valores] of Object.entries(editados)) {
    const base = nuevos(m);
    const previos = antes(m);
    if (!base || !previos) {
      salida[m] = valores;
      continue;
    }
    const tocado = diferencias(previos, valores);
    if (Object.keys(tocado).length) salida[m] = { ...base, ...tocado };
  }
  return salida;
}

type Quitados = { tks: string[]; todos?: boolean; favs?: string[] };
const CLAVE_QUITADOS = 'warren.radar.quitados';

function leerQuitados(): Quitados[] {
  try {
    const v: unknown = JSON.parse(window.sessionStorage.getItem(CLAVE_QUITADOS) ?? '[]');
    return Array.isArray(v) ? v.filter((g): g is Quitados => Array.isArray(g?.tks)) : [];
  } catch {
    return [];
  }
}

export function BarraAjustes({ onGuardado }: Props) {
  const [config, setConfig] = useState<Valores | null>(null);
  const [capAbierto, setCapAbierto] = useState({ invertido: 0, n: 0, sumadoHoy: 0 });
  const [error, setError] = useState<string | null>(null);
  const [compartidos, setCompartidos] = useState<Valores>({});
  const [stopPorMarco, setStopPorMarco] = useState<Record<string, Valores>>({});
  const [marcoStop, setMarcoStop] = useState<string>('5m');
  const [guardando, setGuardando] = useState(false);
  // Descarga de velas tras cambiar el horario extendido u otro ajuste de descarga: estado global (sigue y se ve
  // en la cabecera aunque se cierre esta barra o se pase al modo básico).
  const esperandoVelas = useEsperandoVelas();
  const cargandoMarco = useCargaMarco();
  const bloqueoUi = useBloqueoUi();
  const cargandoReplay = useCargaReplay();
  // Cualquier capa que bloquea (marco, velas, Replay, escáner, veredictos, modo…).
  const hayCapaBloqueo = cargandoMarco || esperandoVelas || cargandoReplay || Boolean(bloqueoUi);
  const [feedback, setFeedback] = useState<Feedback>(null);
  const [erroresCampo, setErroresCampo] = useState<Record<string, string>>({});
  // Marco cuyo guardado se rechazó: sus errores solo se enseñan en él.
  const [marcoErrores, setMarcoErrores] = useState<string | null>(null);
  const [textoTickers, setTextoTickers] = useState('');
  const [validandoTk, setValidandoTk] = useState(false);
  const [feedbackTk, setFeedbackTk] = useState<Feedback>(null);
  // Lo quitado del Radar, del más antiguo al último: un activo o varios de una vez. Se puede deshacer aunque recargues.
  const [borradosTk, setBorradosTk] = useState<Quitados[]>(leerQuitados);
  useEffect(() => {
    try {
      window.sessionStorage.setItem(CLAVE_QUITADOS, JSON.stringify(borradosTk));
    } catch {
      // Sin almacenamiento: solo se puede deshacer mientras la página siga abierta.
    }
  }, [borradosTk]);
  const [tickersSinDatos, setTickersSinDatos] = useState<string[]>([]);
  const [copiarOrigen, setCopiarOrigen] = useState<string>('5m');
  const [copiarDestino, setCopiarDestino] = useState<string>('15m');
  const [confirmarReset, setConfirmarReset] = useState(false);
  const [conservarTkReset, setConservarTkReset] = useState(true);
  const [ocupadoUtil, setOcupadoUtil] = useState(false);
  const [marcoAvz, setMarcoAvz] = useState<string>('5m');
  const [avzOriginal, setAvzOriginal] = useState<Record<string, AvanzadosMarco>>({});
  const [avzEditado, setAvzEditado] = useState<Record<string, Valores>>({});
  const [errorAvz, setErrorAvz] = useState<{ marco: string; texto: string } | null>(null);
  const [macro, setMacro] = useState<MacroResponse | null>(null);
  const [macroEdit, setMacroEdit] = useState<Valores>({});
  const [abiertos, setAbiertos] = usePersistente<string[]>('warren.ajustes.secciones', ['cfg', 'radar', 'riesgo'], esListaTextos);
  const [marcoNtfy, setMarcoNtfy] = useState<string>('5m');
  const [ntfyOriginal, setNtfyOriginal] = useState<Record<string, NotificacionesAjustesResponse>>({});
  const [ntfyGenOriginal, setNtfyGenOriginal] = useState<Valores | null>(null);
  const [ntfyGenEdit, setNtfyGenEdit] = useState<Valores>({});
  const [ntfyEditado, setNtfyEditado] = useState<Record<string, Valores>>({});
  const [errorNtfy, setErrorNtfy] = useState<string | null>(null);
  const [intentoNtfy, setIntentoNtfy] = useState(0);
  const [replayActivo, setReplayActivo] = useState(false);
  const { marco: marcoGlobal } = useMarcoGlobal();
  const marcoGlobalPrevio = useRef<string | null>(null);

  const primeraCarga = useRef(true);
  const autoGuardarFalloSigRef = useRef<string | null>(null);
  const edicionSeqRef = useRef(0);
  const contenedorRef = useRef<HTMLDivElement | null>(null);
  const ultimoMetaNtfyRef = useRef<NotificacionesAjustesResponse | null>(null);
  const marcoAvzRef = useRef(marcoAvz);
  marcoAvzRef.current = marcoAvz;
  const marcoNtfyRef = useRef(marcoNtfy);
  marcoNtfyRef.current = marcoNtfy;
  const avzAbiertaRef = useRef(abiertos.includes('avanzados'));
  avzAbiertaRef.current = abiertos.includes('avanzados');
  const notifAbiertaRef = useRef(abiertos.includes('notif'));
  notifAbiertaRef.current = abiertos.includes('notif');

  // Fija el scroll del Drawer ante cambios de estado, desmontajes de botones (p. ej. "+ Vigilar") o Combobox.
  const preservarScroll = useCallback(() => {
    const raiz = contenedorRef.current;
    if (!raiz) return;
    let sc: HTMLElement | null = raiz.parentElement;
    while (sc && sc !== document.body) {
      const ov = window.getComputedStyle(sc).overflowY;
      if ((ov === 'auto' || ov === 'scroll') && sc.scrollHeight > sc.clientHeight) break;
      sc = sc.parentElement;
    }
    if (!sc || sc === document.body) return;
    const top = sc.scrollTop;
    const destino = sc;
    window.requestAnimationFrame(() => {
      if (Math.abs(destino.scrollTop - top) > 1) destino.scrollTop = top;
      window.requestAnimationFrame(() => {
        if (Math.abs(destino.scrollTop - top) > 1) destino.scrollTop = top;
      });
    });
  }, []);

  // Lo editado y sin guardar, para reaplicarlo encima de la configuración nueva al recargar.
  const borrador = {
    config, compartidos, macro, macroEdit, stopPorMarco, avzOriginal, avzEditado, ntfyOriginal, ntfyEditado, ntfyGenOriginal, ntfyGenEdit,
  };
  const borradorRef = useRef(borrador);
  borradorRef.current = borrador;
  // true mientras esta barra avisa de su propio guardado (para no recargar dos veces).
  const avisoPropioRef = useRef(false);
  const avisarConfigActualizada = useCallback(() => {
    avisoPropioRef.current = true;
    try {
      window.dispatchEvent(new CustomEvent('warren:config-actualizada'));
    } finally {
      avisoPropioRef.current = false;
    }
  }, []);

  /**
   * `seqEsperada`: tras un guardado, si se editó algo mientras tanto, se conserva el borrador.
   * `conservar`: recarga porque otra pantalla cambió la configuración; lo editado aquí y sin guardar se
   * reaplica sobre los valores nuevos (así no se reenvían valores viejos que deshagan ese cambio).
   */
  const cargar = useCallback(async (seqEsperada?: number, conservar = false) => {
    try {
      preservarScroll();
      const mAvz = marcoAvzRef.current;
      const mNtfy = marcoNtfyRef.current;
      // Cargar en paralelo Avanzados y Notificaciones si están abiertos para reemplazarlos atómicamente
      // sin colapsar el panel a <Loader /> (evita que el scroll del sidebar salte al guardar/autoguardar).
      // También los marcos con algo editado y sin guardar: lo editado se reaplica sobre sus valores nuevos.
      const b0 = borradorRef.current;
      const generalesEditadas = b0.ntfyGenOriginal ? Object.keys(diferencias(b0.ntfyGenOriginal, b0.ntfyGenEdit)).length > 0 : false;
      const marcosAvz = new Set([...(avzAbiertaRef.current ? [mAvz] : []), ...Object.keys(b0.avzEditado)]);
      const marcosNtfy = new Set([...(notifAbiertaRef.current || generalesEditadas ? [mNtfy] : []), ...Object.keys(b0.ntfyEditado)]);
      const [r, m, avzResps, ntfyResps] = await Promise.all([
        obtenerConfig(),
        obtenerMacro(),
        leerMarcos(marcosAvz, obtenerAvanzados),
        leerMarcos(marcosNtfy, obtenerNotificacionesAjustes),
      ]);
      // Las generales vienen en todas las respuestas.
      const ntfyResp = ntfyResps[mNtfy] ?? Object.values(ntfyResps)[0] ?? null;
      preservarScroll();
      obtenerEstadoGlobal()
        .then((eg) => setTickersSinDatos(eg.tickers_sin_datos ?? []))
        .catch(() => {});
      // Si el usuario editó otro control mientras un guardado estaba en curso, actualizar los originales
      // del servidor SIN pisar el borrador local más reciente (evita que switches/checkboxes se reviertan).
      const mantenerBorrador = conservar || (seqEsperada !== undefined && edicionSeqRef.current !== seqEsperada);
      const b = borradorRef.current;
      setMacro(m);
      setConfig(r.config);
      setCapAbierto({ invertido: r.capital_invertido ?? 0, n: r.n_abiertas ?? 0, sumadoHoy: r.capital_sumado_hoy ?? 0 });
      if (mantenerBorrador) {
        // Solo lo que se cambió aquí, sobre los valores nuevos del servidor.
        const baseComp: Valores = b.config ? compartidosConFavoritos(b.config) : {};
        const dComp = b.config ? diferencias(baseComp, b.compartidos) : {};
        const nuevosComp = leerCompartidos(r.config);
        if (dComp.vistas && typeof dComp.vistas === 'object') {
          // 👁️ Vistas es un diccionario: reaplicar solo las casillas tocadas aquí, no el diccionario viejo entero.
          const antes = (baseComp.vistas ?? {}) as Record<string, boolean>;
          const ahora = dComp.vistas as Record<string, boolean>;
          const vistas = { ...((nuevosComp.vistas ?? {}) as Record<string, boolean>) };
          for (const [k, v] of Object.entries(ahora)) if (antes[k] !== v) vistas[k] = v;
          dComp.vistas = vistas;
        }
        if (dComp.favoritos_ejecucion) {
          // ⭐ Igual con los favoritos: solo los que entraron o salieron aquí.
          const antes = baseComp.favoritos_ejecucion as string[];
          const ahora = dComp.favoritos_ejecucion as string[];
          const otros = compartidosConFavoritos(r.config).favoritos_ejecucion as string[];
          dComp.favoritos_ejecucion = Array.from(
            new Set([...otros.filter((t) => !antes.includes(t) || ahora.includes(t)), ...ahora.filter((t) => !antes.includes(t))]),
          );
        }
        setCompartidos({ ...nuevosComp, ...dComp });
        const dMacro = b.macro ? diferencias(b.macro.valores as Valores, b.macroEdit) : {};
        setMacroEdit({ ...(m.valores as Valores), ...dMacro });
        const dGen = b.ntfyGenOriginal ? diferencias(b.ntfyGenOriginal, b.ntfyGenEdit) : {};
        if (ntfyResp) {
          const nuevas = ntfyResp.generales as Valores;
          if (dGen.ntfy_mov_pct) {
            // % mínimo de cada marco: solo los que se tocaron aquí.
            dGen.ntfy_mov_pct = {
              ...(nuevas.ntfy_mov_pct as Valores),
              ...diferencias((b.ntfyGenOriginal?.ntfy_mov_pct ?? {}) as Valores, dGen.ntfy_mov_pct as Valores),
            };
          }
          setNtfyGenOriginal(nuevas);
          setNtfyGenEdit({ ...nuevas, ...dGen });
        } else if (!Object.keys(dGen).length) {
          setNtfyGenOriginal(null);
          setNtfyGenEdit({});
        }
        if (b.config) {
          const previa = b.config;
          setStopPorMarco(
            rebasarMarcos(b.stopPorMarco, (mk) => leerStop(previa, mk), (mk) => leerStop(r.config, mk)),
          );
        }
        // Los marcos sin nada editado que no se acaban de leer se olvidan: se vuelven a leer al abrirlos.
        setAvzOriginal({ ...soloDe(b.avzOriginal, b.avzEditado), ...avzResps });
        setAvzEditado(
          rebasarMarcos(b.avzEditado, (mk) => b.avzOriginal[mk]?.valores as Valores, (mk) => avzResps[mk]?.valores as Valores),
        );
        setNtfyOriginal({ ...soloDe(b.ntfyOriginal, b.ntfyEditado), ...ntfyResps });
        setNtfyEditado(
          rebasarMarcos(b.ntfyEditado, (mk) => b.ntfyOriginal[mk]?.marco_valores as Valores, (mk) => ntfyResps[mk]?.marco_valores as Valores),
        );
      } else {
        setAvzOriginal(avzResps);
        setNtfyOriginal(ntfyResps);
        setNtfyGenOriginal(ntfyResp ? (ntfyResp.generales as Valores) : null);
      }
      if (!mantenerBorrador) {
        setMacroEdit(m.valores as Valores);
        setCompartidos(leerCompartidos(r.config));
        setStopPorMarco({});
        setAvzEditado({});
        setNtfyGenEdit(ntfyResp ? (ntfyResp.generales as Valores) : {});
        setNtfyEditado({});
      }
      const marcoIni = String(r.config.marco ?? r.marco_activo ?? '5m');
      if (primeraCarga.current) {
        setMarcoStop(marcoIni);
        setMarcoAvz(marcoIni);
        setMarcoNtfy(marcoIni);
        primeraCarga.current = false;
      } else if (marcoIni && marcoIni !== marcoGlobalPrevio.current) {
        setMarcoStop(marcoIni);
        setMarcoAvz(marcoIni);
        setMarcoNtfy(marcoIni);
      }
      setErroresCampo({});
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'No se pudo leer la configuración.');
    }
  }, [preservarScroll]);

  useEffect(() => {
    void cargar();
  }, [cargar]);

  // Otra pantalla guardó (activos desde Pre-Market o Portafolio, vistas desde el Radar, grabación al vaciar el
  // historial…): recargar para no enviar después los valores viejos que tiene esta barra.
  useEffect(() => {
    const onCfg = () => {
      if (avisoPropioRef.current) return;
      void cargar(undefined, true);
    };
    window.addEventListener('warren:config-actualizada', onCfg);
    return () => window.removeEventListener('warren:config-actualizada', onCfg);
  }, [cargar]);

  // 🌐 Macro: al abrir la sección se relee (escena automática y eventos activos). Lo editado y sin guardar se conserva.
  const macroAbierta = abiertos.includes('macro');
  const macroAbiertaPrevia = useRef(macroAbierta);
  useEffect(() => {
    if (macroAbierta && !macroAbiertaPrevia.current) void cargar(undefined, true);
    macroAbiertaPrevia.current = macroAbierta;
  }, [macroAbierta, cargar]);

  // ⏪ Modo Replay: como en Streamlit, mientras está activo las notificaciones quedan en pausa.
  useEffect(() => {
    const ctrl = new AbortController();
    const leer = (signal?: AbortSignal) =>
      obtenerEstadoReplay(undefined, signal)
        .then((r) => setReplayActivo(Boolean(r.modo_replay)))
        .catch(() => {});
    void leer(ctrl.signal);
    const onReplay = () => void leer();
    window.addEventListener('warren:replay-cambiado', onReplay);
    return () => {
      ctrl.abort();
      window.removeEventListener('warren:replay-cambiado', onReplay);
    };
  }, []);

  // Al cambiar el ⏱️ Marco Temporal Global, las secciones por marco pasan a mostrar ese marco (como Streamlit).
  // Sin recargar: así no se pierden cambios aún sin guardar de otros marcos.
  useEffect(() => {
    if (marcoGlobalPrevio.current !== null && marcoGlobalPrevio.current !== marcoGlobal) {
      setMarcoStop(marcoGlobal);
      setMarcoAvz(marcoGlobal);
      setMarcoNtfy(marcoGlobal);
      setCopiarDestino(marcoGlobal);
      setCopiarOrigen((prev) => (prev === marcoGlobal ? (MARCOS.find((m) => m !== marcoGlobal) ?? '5m') : prev));
    }
    marcoGlobalPrevio.current = marcoGlobal;
  }, [marcoGlobal]);

  // 🔧 Ajustes Avanzados: se leen del marco elegido al abrir la sección.
  const avzAbierta = abiertos.includes('avanzados');
  useEffect(() => {
    if (!config || !avzAbierta || avzOriginal[marcoAvz]) return;
    let vivo = true;
    obtenerAvanzados(marcoAvz)
      .then((r) => {
        if (vivo) {
          setAvzOriginal((prev) => ({ ...prev, [marcoAvz]: r }));
          setErrorAvz(null);
        }
      })
      .catch((e) => vivo && setErrorAvz({ marco: marcoAvz, texto: e instanceof Error ? e.message : 'No se pudieron leer los ajustes avanzados.' }));
    return () => {
      vivo = false;
    };
  }, [config, avzAbierta, marcoAvz, avzOriginal]);

  // 🔔 Notificaciones: se leen al abrir la sección o cambiar de marco.
  const notifAbierta = abiertos.includes('notif');
  useEffect(() => {
    if (!config || !notifAbierta || ntfyOriginal[marcoNtfy]) return;
    let vivo = true;
    obtenerNotificacionesAjustes(marcoNtfy)
      .then((r) => {
        if (!vivo) return;
        setNtfyOriginal((prev) => ({ ...prev, [marcoNtfy]: r }));
        setNtfyGenOriginal((prev) => prev ?? (r.generales as Valores));
        setNtfyGenEdit((prev) => (Object.keys(prev).length ? prev : (r.generales as Valores)));
        setErrorNtfy(null);
      })
      .catch((e) => vivo && setErrorNtfy(e instanceof Error ? e.message : 'No se pudieron leer las notificaciones.'));
    return () => {
      vivo = false;
    };
  }, [config, notifAbierta, marcoNtfy, ntfyOriginal, intentoNtfy]);

  const originalCompartidos = useMemo<Valores>(() => (config ? compartidosConFavoritos(config) : {}), [config]);
  const stopActual = useMemo(
    () => stopPorMarco[marcoStop] ?? (config ? leerStop(config, marcoStop) : {}),
    [stopPorMarco, marcoStop, config],
  );

  const cambiosCompartidos = useMemo(
    () => ({
      ...diferencias(originalCompartidos, compartidos),
      ...(macro ? diferencias(macro.valores as Valores, macroEdit) : {}),
      ...(ntfyGenOriginal ? diferencias(ntfyGenOriginal, ntfyGenEdit) : {}),
    }),
    [originalCompartidos, compartidos, macro, macroEdit, ntfyGenOriginal, ntfyGenEdit],
  );
  const cambiosStop = useMemo(() => {
    const salida: Record<string, Valores> = {};
    if (!config) return salida;
    for (const [m, valores] of Object.entries(stopPorMarco)) {
      const d = diferencias(leerStop(config, m), valores);
      if (Object.keys(d).length) salida[m] = d;
    }
    return salida;
  }, [stopPorMarco, config]);
  const cambiosAvz = useMemo(() => {
    const salida: Record<string, Valores> = {};
    for (const [m, valores] of Object.entries(avzEditado)) {
      const orig = avzOriginal[m];
      if (!orig) continue;
      const d = diferencias(orig.valores as Valores, valores);
      if (Object.keys(d).length) salida[m] = d;
    }
    return salida;
  }, [avzEditado, avzOriginal]);
  const cambiosNtfy = useMemo(() => {
    const salida: Record<string, Valores> = {};
    for (const [m, valores] of Object.entries(ntfyEditado)) {
      const orig = ntfyOriginal[m];
      if (!orig) continue;
      const d = diferencias(orig.marco_valores as Valores, valores);
      if (Object.keys(d).length) salida[m] = d;
    }
    return salida;
  }, [ntfyEditado, ntfyOriginal]);
  // Detalle de «✏️ Cambios sin guardar»: por marco (stop, avanzados, notificaciones + ntfy_mov_pct[m]) y generales.
  const { detalleCambios, marcosConCambiosMovPct } = useMemo(() => {
    const origMovPct = ((ntfyGenOriginal?.ntfy_mov_pct as Record<string, unknown> | undefined) ?? {});
    const editMovPct = ((cambiosCompartidos.ntfy_mov_pct as Record<string, unknown> | undefined) ?? null);
    const marcosMovCambiados: string[] = [];
    const marcos: { marco: string; lineas: LineaCambio[] }[] = [];
    for (const m of MARCOS) {
      const lineasMov: LineaCambio[] = [];
      if (editMovPct && m in editMovPct) {
        const antesM = origMovPct[m];
        const ahoraM = editMovPct[m];
        const igualesM =
          typeof antesM === 'number' && typeof ahoraM === 'number'
            ? Math.abs(antesM - ahoraM) < 1e-9
            : JSON.stringify(antesM) === JSON.stringify(ahoraM);
        if (!igualesM) {
          marcosMovCambiados.push(m);
          lineasMov.push(...lineasDeCambios({ ntfy_mov_pct: antesM }, { ntfy_mov_pct: ahoraM }));
        }
      }
      const lineas = [
        ...(cambiosStop[m] && config ? lineasDeCambios(leerStop(config, m), cambiosStop[m]) : []),
        ...(cambiosAvz[m] ? lineasDeCambios((avzOriginal[m]?.valores as Valores) ?? {}, cambiosAvz[m]) : []),
        ...(cambiosNtfy[m] ? lineasDeCambios((ntfyOriginal[m]?.marco_valores as Valores) ?? {}, cambiosNtfy[m]) : []),
        ...lineasMov,
      ];
      if (lineas.length) marcos.push({ marco: m, lineas });
    }
    const origGen: Valores = {
      ...originalCompartidos,
      ...((macro?.valores as Valores | undefined) ?? {}),
      ...(ntfyGenOriginal ?? {}),
    };
    const compSinMovPct: Valores = { ...cambiosCompartidos };
    delete compSinMovPct.ntfy_mov_pct;
    return {
      detalleCambios: { marcos, generales: lineasDeCambios(origGen, compSinMovPct) },
      marcosConCambiosMovPct: marcosMovCambiados,
    };
  }, [cambiosStop, cambiosAvz, cambiosNtfy, cambiosCompartidos, config, avzOriginal, ntfyOriginal, originalCompartidos, macro, ntfyGenOriginal]);
  const hayCambios =
    Object.keys(cambiosCompartidos).length > 0 ||
    Object.keys(cambiosStop).length > 0 ||
    Object.keys(cambiosAvz).length > 0 ||
    Object.keys(cambiosNtfy).length > 0;
  const valoresAvz: Valores = avzEditado[marcoAvz] ?? ((avzOriginal[marcoAvz]?.valores as Valores | undefined) ?? {});
  const setA = (clave: string, valor: unknown) => {
    if (!avzOriginal[marcoAvz]) return;
    edicionSeqRef.current += 1;
    preservarScroll();
    setAvzEditado((prev) => ({
      ...prev,
      [marcoAvz]: { ...(prev[marcoAvz] ?? ((avzOriginal[marcoAvz]?.valores as Valores | undefined) ?? {})), [clave]: valor },
    }));
  };

  const valoresNtfyMarco: Valores =
    ntfyEditado[marcoNtfy] ?? ((ntfyOriginal[marcoNtfy]?.marco_valores as Valores | undefined) ?? {});
  const setNtfyMarco = (parcial: Valores) => {
    if (!ntfyOriginal[marcoNtfy]) return;
    edicionSeqRef.current += 1;
    preservarScroll();
    setNtfyEditado((prev) => ({
      ...prev,
      [marcoNtfy]: {
        ...(prev[marcoNtfy] ?? ((ntfyOriginal[marcoNtfy]?.marco_valores as Valores | undefined) ?? {})),
        ...parcial,
      },
    }));
  };
  const setNtfyGen = (parcial: Valores) => {
    edicionSeqRef.current += 1;
    preservarScroll();
    setNtfyGenEdit((prev) => {
      if (parcial.ntfy_mov_pct && typeof parcial.ntfy_mov_pct === 'object') {
        const prevPct = (prev.ntfy_mov_pct as Valores | undefined) ?? {};
        return {
          ...prev,
          ...parcial,
          ntfy_mov_pct: { ...prevPct, ...(parcial.ntfy_mov_pct as Valores) },
        };
      }
      return { ...prev, ...parcial };
    });
  };

  const setC = (clave: string, valor: unknown) => {
    edicionSeqRef.current += 1;
    preservarScroll();
    setCompartidos((prev) => ({ ...prev, [clave]: valor }));
  };
  const setS = (clave: string, valor: unknown) => {
    edicionSeqRef.current += 1;
    preservarScroll();
    setStopPorMarco((prev) => ({
      ...prev,
      [marcoStop]: { ...(prev[marcoStop] ?? stopActual), [clave]: valor },
    }));
  };
  const siNum = (v: string | number, fn: (n: number) => void) => {
    if (typeof v === 'number' && Number.isFinite(v)) fn(v);
  };

  const firmaCambios = useMemo(
    () =>
      hayCambios
        ? JSON.stringify({
            c: cambiosCompartidos,
            s: cambiosStop,
            a: cambiosAvz,
            n: cambiosNtfy,
          })
        : '',
    [hayCambios, cambiosCompartidos, cambiosStop, cambiosAvz, cambiosNtfy],
  );

  const guardar = useCallback(
    async (silencioso = false) => {
      if (!hayCambios) return;
      const seqAntesGuardar = edicionSeqRef.current;
      setGuardando(true);
      if (!silencioso) setFeedback(null);
      setErroresCampo({});
      // Marcos ya guardados en esta pasada: sus valores originales pasan a ser los guardados, para que no sigan
      // contando como «cambios sin guardar» (ni se pierdan los de otros marcos) aunque falle uno posterior.
      const guardados: string[] = [];
      let enCurso: string | null = null;
      const fijarOriginalesGuardados = () => {
        if (!guardados.length) return;
        setAvzOriginal((prev) => {
          const sig = { ...prev };
          for (const m of guardados) {
            const o = sig[m];
            if (o && cambiosAvz[m]) sig[m] = { ...o, valores: { ...(o.valores as Valores), ...cambiosAvz[m] } };
          }
          return sig;
        });
        setNtfyOriginal((prev) => {
          const sig = { ...prev };
          for (const m of guardados) {
            const o = sig[m];
            if (o && cambiosNtfy[m]) sig[m] = { ...o, marco_valores: { ...(o.marco_valores as Valores), ...cambiosNtfy[m] } };
          }
          return sig;
        });
      };
      try {
        const marcos = MARCOS.filter((m) => cambiosStop[m] || cambiosAvz[m] || cambiosNtfy[m]);
        let motorAvisado = false;
        let recargandoVelas = false;
        if (marcos.length === 0) {
          const res = await guardarAjustes({ compartidos: cambiosCompartidos });
          motorAvisado = res.motor_avisado;
          recargandoVelas = Boolean(res.recargando_velas);
        } else {
          for (const [i, m] of marcos.entries()) {
            enCurso = m;
            const r = await guardarAjustes({
              compartidos: i === 0 ? cambiosCompartidos : {},
              ...(cambiosStop[m] ? { stop: cambiosStop[m], marco_stop: m } : {}),
              ...(cambiosAvz[m] ? { avanzados: cambiosAvz[m], marco_avanzados: m } : {}),
              ...(cambiosNtfy[m] ? { notificaciones: cambiosNtfy[m], marco_notificaciones: m } : {}),
            });
            motorAvisado = motorAvisado || r.motor_avisado;
            recargandoVelas = recargandoVelas || Boolean(r.recargando_velas);
            guardados.push(m);
          }
        }
        autoGuardarFalloSigRef.current = null;
        fijarOriginalesGuardados();
        await cargar(seqAntesGuardar);
        if (recargandoVelas) {
          iniciarEsperaVelas(null);
          obtenerEstadoGlobal()
            .then((eg) => iniciarEsperaVelas(eg.descargado_en ?? null))
            .catch(() => {});
          setFeedback({
            nivel: 'info',
            texto: '⏳ Descargando velas actualizadas (horario extendido / historial / velas cerradas)…',
          });
        } else if (!silencioso) {
          setFeedback({
            nivel: 'success',
            texto: motorAvisado
              ? '✅ Configuración guardada. El motor reevaluará en unos segundos.'
              : '✅ Configuración guardada.',
          });
        } else {
          // Ya se guardó lo que antes falló: el error deja de valer.
          setFeedback((f) => (f?.nivel === 'error' ? null : f));
        }
        avisarConfigActualizada();
        onGuardado?.();
      } catch (e) {
        autoGuardarFalloSigRef.current = firmaCambios;
        const errores = e instanceof ErrorApi ? e.errores : {};
        const delMarco = enCurso !== null && Object.keys(errores).some((k) => !(k in cambiosCompartidos));
        const porAjuste = e instanceof ErrorApi ? Object.entries(e.errores).map(([k, v]) => `${etiquetaAjuste(k)}: ${v}`) : [];
        const msg = `${delMarco ? `En ${enCurso}: ` : ''}${porAjuste.join(' · ') || (e instanceof Error ? e.message : 'No se pudo guardar.')}`;
        if (guardados.length) {
          // Guardado a medias: lo ya guardado deja de figurar como pendiente; lo que falló sigue editado.
          fijarOriginalesGuardados();
          await cargar(undefined, true);
          avisarConfigActualizada();
          onGuardado?.();
          setFeedback({
            nivel: 'error',
            texto: `Se guardó ${guardados.join(', ')}, pero no el resto: ${msg}`,
          });
        } else {
          setFeedback({ nivel: 'error', texto: msg });
        }
        // Después de recargar, que los borra.
        setErroresCampo(errores);
        setMarcoErrores(delMarco ? enCurso : null);
      } finally {
        setGuardando(false);
      }
    },
    [hayCambios, cambiosCompartidos, cambiosStop, cambiosAvz, cambiosNtfy, cargar, onGuardado, firmaCambios, avisarConfigActualizada],
  );

  // Al terminar la descarga (la cabecera recarga las pantallas): solo el mensaje de esta barra.
  useEffect(
    () =>
      alTerminarEsperaVelas(() =>
        setFeedback((f) => (f?.nivel === 'info' && f.texto.startsWith('⏳ Descargando velas') ? { nivel: 'success', texto: '✅ Velas actualizadas.' } : f)),
      ),
    [],
  );

  const velasSinRespuesta = useVelasSinRespuesta();
  useEffect(() => {
    if (velasSinRespuesta) setFeedback((f) => (f?.nivel === 'info' && f.texto.startsWith('⏳ Descargando velas') ? null : f));
  }, [velasSinRespuesta]);

  // 💾 Guardado automático cuando el interruptor está activo (o al apagarlo para que el cambio persista).
  const autoGuardarOn = Boolean(compartidos.auto_guardar_config);
  const apagandoAutoGuardar = Boolean(originalCompartidos.auto_guardar_config) && !autoGuardarOn;
  useEffect(() => {
    if (!config || !hayCambios || guardando) return;
    if (!autoGuardarOn && !apagandoAutoGuardar) return;
    if (autoGuardarFalloSigRef.current === firmaCambios) return;
    const esperaMs = apagandoAutoGuardar ? 150 : 500;
    const id = window.setTimeout(() => {
      void guardar(true);
    }, esperaMs);
    return () => window.clearTimeout(id);
  }, [config, hayCambios, guardando, autoGuardarOn, apagandoAutoGuardar, firmaCambios, guardar]);

  // «Cambios descartados» solo tiene sentido sin guardado automático (es cuando existe el botón):
  // al activarlo, el aviso anterior ya no aplica y se quita.
  const TEXTO_DESCARTADOS = '✅ Cambios descartados: se restauró la última configuración guardada.';
  useEffect(() => {
    if (autoGuardarOn) setFeedback((f) => (f?.texto === TEXTO_DESCARTADOS ? null : f));
  }, [autoGuardarOn]);

  const descartar = () => {
    if (!config) return;
    setCompartidos(leerCompartidos(config));
    setStopPorMarco({});
    setAvzEditado({});
    setNtfyEditado({});
    if (ntfyGenOriginal) setNtfyGenEdit(ntfyGenOriginal);
    if (macro) setMacroEdit(macro.valores as Valores);
    setErroresCampo({});
    setFeedback({ nivel: 'success', texto: TEXTO_DESCARTADOS });
  };

  const tickers = (compartidos.tickers as string[]) ?? [];
  const pendientesTk = borradosTk.map((g) => ({ ...g, tks: g.tks.filter((t) => !tickers.includes(t)) })).filter((g) => g.tks.length);
  const ultimoBorrado = pendientesTk[pendientesTk.length - 1];
  // Un activo que sale del Radar deja de ser favorito; al deshacer vuelve con su marca.
  const favoritosTk = ((compartidos.favoritos_ejecucion ?? config?.favoritos_ejecucion) as string[] | undefined) ?? [];
  const quitarTk = (tks: string[], todos = false) => {
    const favs = favoritosTk.filter((t) => tks.includes(t));
    setBorradosTk((prev) => [...prev, { tks, todos, favs }]);
    setC('tickers', tickers.filter((t) => !tks.includes(t)));
    if (favs.length) setC('favoritos_ejecucion', favoritosTk.filter((t) => !tks.includes(t)));
  };
  const deshacerBorrado = () => {
    if (!ultimoBorrado) return;
    setBorradosTk(pendientesTk.slice(0, -1));
    // La lista entera vuelve a su sitio, con lo agregado después detrás.
    setC('tickers', ultimoBorrado.todos ? [...ultimoBorrado.tks, ...tickers] : [...tickers, ...ultimoBorrado.tks]);
    const favs = (ultimoBorrado.favs ?? []).filter((t) => ultimoBorrado.tks.includes(t));
    if (favs.length) {
      // En el orden en que estaban guardados, para que deshacer sin haber guardado no cuente como cambio.
      const juntos = [...favoritosTk, ...favs];
      const guardados = originalCompartidos.favoritos_ejecucion as string[];
      setC('favoritos_ejecucion', Array.from(new Set([...guardados.filter((t) => juntos.includes(t)), ...juntos])));
    }
  };

  /** Comprueba los activos, pone en el Radar los válidos y dice qué pasó con cada uno. */
  const validarYAgregar = async (tks: string[], invalidos: string[]): Promise<Feedback> => {
    const nuevos = tks.filter((t) => !tickers.includes(t));
    const repetidos = tks.filter((t) => tickers.includes(t));
    if (!nuevos.length) {
      return {
        nivel: 'info',
        texto: invalidos.length
          ? `Formato inválido: ${invalidos.join(', ')}`
          : repetidos.length
            ? `Ya están en el radar: ${repetidos.join(', ')}`
            : 'Escribe uno o más tickers.',
      };
    }
    try {
      const res = await validarTickers(nuevos);
      const ok = res.filter((r) => r.valido).map((r) => r.ticker);
      const malos = res.filter((r) => !r.valido).map((r) => `${r.ticker} (${r.motivo})`);
      if (ok.length) setC('tickers', [...tickers, ...ok]);
      const partes = [];
      if (ok.length) partes.push(`✅ Agregados: ${ok.join(', ')}`);
      if (malos.length || invalidos.length) partes.push(`No agregados: ${[...malos, ...invalidos].join(', ')}`);
      if (repetidos.length) partes.push(`Ya estaban: ${repetidos.join(', ')}`);
      return { nivel: malos.length || invalidos.length ? 'warning' : 'success', texto: partes.join(' · ') };
    } catch (e) {
      return { nivel: 'error', texto: e instanceof Error ? e.message : 'No se pudieron comprobar.' };
    }
  };

  const agregarTickers = async () => {
    const { validos, invalidos } = separarTickers(textoTickers);
    setValidandoTk(true);
    const resultado = await validarYAgregar(validos, invalidos);
    setFeedbackTk(resultado);
    // Si no se añadió nada o falló, lo escrito se queda para corregirlo.
    if (resultado?.nivel === 'success' || resultado?.nivel === 'warning') setTextoTickers('');
    setValidandoTk(false);
  };

  const onCambioReplayEstable = useCallback(() => {
    void cargar(edicionSeqRef.current);
    onGuardado?.();
  }, [cargar, onGuardado]);

  if (error && !config) {
    return (
      <Alert color="red" variant="light" title="No se pudo leer la configuración">
        {error}
      </Alert>
    );
  }
  if (!config) return <Loader size="sm" />;

  const deshabRiesgo = !compartidos.gestion_riesgo_activa;
  const deshabLimite = deshabRiesgo || !compartidos.limite_perdida_diaria_activo;
  const capital = num(compartidos.capital, 25000);
  const riesgoPct = num(compartidos.riesgo_pct, 0.5);
  const ratio = num(stopActual.ratio_rr, 2);
  const exposicion = num(compartidos.exposicion_max_pct, 50);
  // El capital ya suma los cierres de hoy; el tope diario en % se mide con el del inicio del día.
  const capitalInicioDia = Math.max(0, capital - capAbierto.sumadoHoy);
  /** $500 pasa a ser su % del capital, y al revés: con el mismo número, «500 %» no saltaría nunca. */
  const cambiarUnidadTope = (unidad: string) => {
    if (unidad === compartidos.limite_perdida_diaria_tipo) return;
    const valor = num(compartidos.limite_perdida_diaria_valor, 2);
    if (capitalInicioDia > 0) {
      const nuevo = unidad === '%' ? Math.min(100, (valor / capitalInicioDia) * 100) : (valor * capitalInicioDia) / 100;
      setC('limite_perdida_diaria_valor', Math.max(0.1, Math.round(nuevo * 100) / 100));
    }
    setC('limite_perdida_diaria_tipo', unidad);
  };
  /** Un margen en $ no tiene un % equivalente (depende del precio): si no cabe, vuelve al de por defecto. */
  const cambiarUnidadStop = (claveUnidad: string, claveValor: string, unidad: string) => {
    if (unidad === '%' && num(stopActual[claveValor], 0) > MAX_PCT_STOP) setS(claveValor, DEFECTOS_STOP[claveValor]);
    setS(claveUnidad, unidad);
  };
  const metodo = String(stopActual.metodo_sl ?? METODOS_SL[0]);
  const vis = camposDeMetodo(metodo);
  const err = (k: string) => erroresCampo[k];
  const marcoVigente = marcoGlobal || String(config.marco ?? '5m');
  if (ntfyOriginal[marcoNtfy]) ultimoMetaNtfyRef.current = ntfyOriginal[marcoNtfy];
  const metaNtfyBase = ntfyOriginal[marcoNtfy] ?? ultimoMetaNtfyRef.current;
  const metaNtfyViva =
    metaNtfyBase && marcoNtfy === marcoAvz && Object.keys(valoresAvz).length > 0
      ? {
          ...metaNtfyBase,
          deteccion_desaceleracion_activa: Boolean(
            valoresAvz.deteccion_agotamiento_activa && valoresAvz.deteccion_desaceleracion_activa,
          ),
          deteccion_divergencia_activa: Boolean(
            valoresAvz.deteccion_agotamiento_activa && valoresAvz.deteccion_divergencia_activa,
          ),
        }
      : metaNtfyBase;

  return (
    <Stack ref={contenedorRef} gap="sm" style={{ overflowAnchor: 'none' }}>
      <Accordion multiple value={abiertos} onChange={setAbiertos} variant="separated">
        <Accordion.Item value="cfg">
          <Accordion.Control>⚙️ Configuración</Accordion.Control>
          <Accordion.Panel>
            <Stack gap="xs">
              <Text size="xs" c="dimmed">
                ⏱️ Marco Temporal Global: <b>{marcoVigente}</b> (se cambia arriba, junto al título). Los ajustes por marco se
                abren en ese marco.
              </Text>
              <Campo
                ayuda={
                  replayActivo
                    ? 'Pausado temporalmente mientras Modo Replay está activo.'
                    : 'Sincroniza automáticamente al cierre de cada vela de 5m (:00, :05, :10…) más el margen post-cierre. Mientras está activo, el botón «🔄 Actualizar Datos Ahora» se oculta.'
                }
              >
                <Switch
                  label="🔁 Actualizar automáticamente"
                  checked={Boolean(compartidos.auto_refresh)}
                  disabled={replayActivo || hayCapaBloqueo}
                  onChange={(e) => setC('auto_refresh', e.currentTarget.checked)}
                />
              </Campo>
              <Campo ayuda="Guarda cualquier cambio automáticamente al instante sin necesidad de pulsar «💾 Guardar Configuración».">
                <Switch
                  label="💾 Guardar configuración automáticamente"
                  checked={Boolean(compartidos.auto_guardar_config)}
                  disabled={hayCapaBloqueo}
                  onChange={(e) => setC('auto_guardar_config', e.currentTarget.checked)}
                />
              </Campo>
              <Campo ayuda="Evalúa solo velas cerradas en 5m, 15m, 1h y 4h: descarta la vela aún en formación para evitar volumen parcial y repintado.">
                <Switch
                  label="🕯️ Solo velas cerradas"
                  checked={Boolean(compartidos.solo_velas_cerradas)}
                  disabled={hayCapaBloqueo}
                  onChange={(e) => setC('solo_velas_cerradas', e.currentTarget.checked)}
                />
              </Campo>
              <CampoNumero
                label="⏱️ Margen post-cierre (seg)"
                description="Espera tras cada cierre de vela de 5m antes de descargar de Yahoo Finance."
                min={5}
                max={60}
                step={5}
                allowDecimal={false}
                disabled={replayActivo || !compartidos.auto_refresh}
                value={num(compartidos.sync_buffer_seg, 15)}
                onChange={(v) => siNum(v, (n) => setC('sync_buffer_seg', n))}
                error={err('sync_buffer_seg')}
              />
              <Campo ayuda="Activa datos de pre-mercado y post-mercado (04:00–20:00 NY) en lugar de solo sesión regular (09:30–15:59 NY).">
                <Group gap="xs" align="center" wrap="nowrap">
                  <Switch
                    label="🌙 Incluir Horario Extendido (Pre / Post)"
                    checked={Boolean(compartidos.horario_extendido)}
                    // Mientras hay una capa de carga que bloquea la interfaz no se cambia el horario.
                    disabled={hayCapaBloqueo}
                    onChange={(e) => setC('horario_extendido', e.currentTarget.checked)}
                  />
                  {esperandoVelas && <Loader size="xs" />}
                </Group>
              </Campo>
              {esperandoVelas && (
                <Text size="xs" c="yellow">
                  ⏳ Descargando velas actualizadas de Yahoo Finance…
                </Text>
              )}
              <Campo ayuda="Los campos de tickers con botón 📋 vienen rellenos por defecto con los tickers de la memoria caché. Puedes editarlos después; se vuelven a rellenar cuando guardas una caché nueva.">
                <Switch
                  label="📋 Tickers precargados (caché)"
                  checked={Boolean(compartidos.cache_precargada)}
                  onChange={(e) => setC('cache_precargada', e.currentTarget.checked)}
                />
              </Campo>
              <Select
                label="Historial Intradía (5m)"
                data={[...PERIODOS]}
                value={String(compartidos.periodo)}
                onChange={(v) => v && setC('periodo', v)}
                allowDeselect={false}
                error={err('periodo')}
              />
              <Divider label="Copiar ajustes entre marcos" labelPosition="left" />
              <Group gap="xs" align="flex-end" wrap="nowrap">
                <Select
                  size="xs"
                  label="Origen"
                  data={[...MARCOS]}
                  value={copiarOrigen}
                  onChange={(v) => v && setCopiarOrigen(v)}
                  allowDeselect={false}
                  style={{ flex: 1 }}
                />
                <Select
                  size="xs"
                  label="Destino"
                  data={[...MARCOS]}
                  value={copiarDestino}
                  onChange={(v) => v && setCopiarDestino(v)}
                  allowDeselect={false}
                  style={{ flex: 1 }}
                />
                <Button
                  size="xs"
                  variant="light"
                  disabled={copiarOrigen === copiarDestino || ocupadoUtil}
                  loading={ocupadoUtil}
                  onClick={async () => {
                    setOcupadoUtil(true);
                    try {
                      const r = await copiarMarcoApi(copiarOrigen, copiarDestino);
                      await cargar();
                      setFeedback({ nivel: 'success', texto: r.mensaje });
                      avisarConfigActualizada();
                      onGuardado?.();
                    } catch (e) {
                      setFeedback({ nivel: 'error', texto: e instanceof Error ? e.message : 'No se pudo copiar.' });
                    } finally {
                      setOcupadoUtil(false);
                    }
                  }}
                >
                  📋 Copiar
                </Button>
              </Group>

              <Divider label="Restablecer valores por defecto" labelPosition="left" />
              <Checkbox
                size="xs"
                label="Conservar mis activos en Radar"
                checked={conservarTkReset}
                onChange={(e) => setConservarTkReset(e.currentTarget.checked)}
              />
              <Checkbox
                size="xs"
                label="Confirmo restablecer la configuración a valores de fábrica"
                checked={confirmarReset}
                onChange={(e) => setConfirmarReset(e.currentTarget.checked)}
              />
              <Button
                size="xs"
                color="red"
                variant="light"
                disabled={!confirmarReset || ocupadoUtil}
                loading={ocupadoUtil}
                onClick={async () => {
                  setOcupadoUtil(true);
                  try {
                    const r = await restablecerAjustesApi({ confirmar: true, conservar_tickers: conservarTkReset });
                    setConfirmarReset(false);
                    await cargar();
                    setFeedback({ nivel: 'success', texto: r.mensaje });
                    avisarConfigActualizada();
                    onGuardado?.();
                  } catch (e) {
                    setFeedback({ nivel: 'error', texto: e instanceof Error ? e.message : 'No se pudo restablecer.' });
                  } finally {
                    setOcupadoUtil(false);
                  }
                }}
              >
                ♻️ Restablecer valores por defecto
              </Button>
            </Stack>
          </Accordion.Panel>
        </Accordion.Item>

        <Accordion.Item value="radar">
          <Accordion.Control>📡 Activos en Radar ({tickers.length})</Accordion.Control>
          <Accordion.Panel>
            <Stack gap="xs">
              <Group gap="xs" align="flex-end" wrap="nowrap">
                <TextInput
                  label="Agregar tickers"
                  placeholder="Ej: COIN, PLTR, SMCI"
                  value={textoTickers}
                  onChange={(e) => setTextoTickers(e.currentTarget.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter') void agregarTickers();
                  }}
                  style={{ flex: 1 }}
                />
                <Button onClick={() => void agregarTickers()} loading={validandoTk} aria-label="Validar y agregar ticker(s)">
                  ➕
                </Button>
              </Group>
              {feedbackTk && (
                <Alert color={COLOR_FEEDBACK[feedbackTk.nivel]} variant="light" p="xs">
                  <Text size="xs">{feedbackTk.texto}</Text>
                </Alert>
              )}
              {tickersSinDatos.filter((t) => tickers.includes(t)).length > 0 && (
                <Alert color="yellow" variant="light" p="xs">
                  <Stack gap={4}>
                    <Text size="xs">
                      ⚠️ Sin datos recientes: <b>{tickersSinDatos.filter((t) => tickers.includes(t)).join(', ')}</b>
                    </Text>
                    <Button
                      size="compact-xs"
                      color="yellow"
                      variant="light"
                      onClick={() => {
                        const quitar = tickersSinDatos.filter((t) => tickers.includes(t));
                        quitarTk(quitar);
                      }}
                    >
                      🧹 Quitar sin datos ({tickersSinDatos.filter((t) => tickers.includes(t)).length})
                    </Button>
                  </Stack>
                </Alert>
              )}
              <Group grow gap="xs">
                <Button
                  size="compact-xs"
                  variant="default"
                  disabled={tickers.length <= 1}
                  onClick={() => setC('tickers', [...tickers].sort())}
                >
                  🔤 A–Z
                </Button>
                <Button
                  size="compact-xs"
                  variant="default"
                  disabled={!ultimoBorrado}
                  onClick={deshacerBorrado}
                >
                  {!ultimoBorrado ? '↩️ Deshacer' : ultimoBorrado.tks.length > 1 ? `↩️ ${ultimoBorrado.tks.length} activos` : `↩️ ${ultimoBorrado.tks[0]}`}
                </Button>
                <Button
                  size="compact-xs"
                  variant="default"
                  disabled={!tickers.length}
                  onClick={() => quitarTk(tickers, true)}
                >
                  🧹 Quitar todos
                </Button>
              </Group>
              <Group gap={6}>
                {tickers.map((t) => (
                  <Badge
                    key={t}
                    variant="light"
                    color="gray"
                    rightSection={
                      <ActionIcon
                        size="xs"
                        variant="transparent"
                        color="gray"
                        aria-label={`Quitar ${t}`}
                        onClick={() => quitarTk([t])}
                      >
                        ✕
                      </ActionIcon>
                    }
                  >
                    {t}
                  </Badge>
                ))}
              </Group>
              {err('tickers') && (
                <Text size="xs" c="red">
                  {err('tickers')}
                </Text>
              )}
              {abiertos.includes('radar') ? <SectoresRadar tickers={tickers} agregar={(tks) => validarYAgregar(tks, [])} /> : null}
            </Stack>
          </Accordion.Panel>
        </Accordion.Item>

        <Accordion.Item value="vistas">
          <Accordion.Control>👁️ Vistas</Accordion.Control>
          <Accordion.Panel>
            {abiertos.includes('vistas') ? (
              <SeccionVistas
                vistas={(compartidos.vistas as Record<string, boolean>) ?? {}}
                gestionRiesgoActiva={Boolean(compartidos.gestion_riesgo_activa)}
                contextoMacroActivo={Boolean(macroEdit.contexto_macro_activo ?? true)}
                onCambio={(v) => setC('vistas', v)}
              />
            ) : null}
          </Accordion.Panel>
        </Accordion.Item>

        <Accordion.Item value="riesgo">
          <Accordion.Control>💼 Gestión de Riesgo</Accordion.Control>
          <Accordion.Panel>
            <Stack gap="xs">
              <Campo ayuda="Si está desactivado, la plataforma funciona solo para análisis técnico: no calcula Acciones/Inversión/SL/TP, no cancela señales por capital y deshabilita su vista.">
                <Switch
                  label="Activar gestión de riesgo"
                  checked={Boolean(compartidos.gestion_riesgo_activa)}
                  onChange={(e) => setC('gestion_riesgo_activa', e.currentTarget.checked)}
                />
              </Campo>
              <CampoNumero
                label="Capital de Cuenta ($)"
                min={1}
                max={5_000_000}
                step={500}
                {...MILES_CON_COMA}
                prefix="$"
                disabled={deshabRiesgo}
                value={capital}
                onChange={(v) => siNum(v, (n) => setC('capital', n))}
                error={err('capital')}
              />
              <CampoNumero
                label="Riesgo Máximo por Operación (%)"
                min={0.1}
                max={15}
                step={0.1}
                decimalScale={2}
                suffix="%"
                disabled={deshabRiesgo}
                value={riesgoPct}
                onChange={(v) => siNum(v, (n) => setC('riesgo_pct', n))}
                error={err('riesgo_pct')}
              />
              {!deshabRiesgo && riesgoPct > 2 && (
                <Alert color="yellow" variant="light" p="xs">
                  <Text size="xs">
                    ⚠️ Arriesgar más de 2% por operación puede reducir rápido tu cuenta en una racha negativa.
                  </Text>
                </Alert>
              )}
              <CampoNumero
                label="Exposición Máx. por Operación (%)"
                description="Porcentaje máximo de tu efectivo que puedes invertir en una sola operación (10% a 100%)."
                min={10}
                max={100}
                step={5}
                allowDecimal={false}
                suffix="%"
                disabled={deshabRiesgo}
                value={exposicion}
                onChange={(v) => siNum(v, (n) => setC('exposicion_max_pct', n))}
                error={err('exposicion_max_pct')}
              />
              <Campo ayuda="Calcula cantidades decimales de acciones (2 decimales si ≥ 1 acción, 4 si < 1) para aprovechar al máximo tu riesgo o tope de inversión.">
                <Switch
                  label="Permitir acciones fraccionadas"
                  disabled={deshabRiesgo}
                  checked={Boolean(compartidos.permitir_fraccionadas)}
                  onChange={(e) => setC('permitir_fraccionadas', e.currentTarget.checked)}
                />
              </Campo>
              {!deshabRiesgo ? (
                <Text size="xs" c="dimmed">
                  Riesgo: <b>{formatoUsd((capital * riesgoPct) / 100)}</b> · Objetivo ({ratio.toFixed(1)}x):{' '}
                  <b>{formatoUsd(((capital * riesgoPct) / 100) * ratio)}</b> · Tope/op:{' '}
                  <b>{formatoUsd((capital * exposicion) / 100, 0)}</b>
                </Text>
              ) : null}
              {!deshabRiesgo ? (
                <BloqueCapital
                  capital={capital}
                  invertido={capAbierto.invertido}
                  nAbiertas={capAbierto.n}
                  topeOp={(capital * exposicion) / 100}
                  riesgoMayorQueTope={riesgoPct >= exposicion}
                />
              ) : (
                <Text size="xs" c="dimmed">
                  ⏸️ Gestión de riesgo desactivada (solo análisis técnico).
                </Text>
              )}

              <Divider label="Stop Loss y R:R (propios de cada marco)" labelPosition="left" />
              <SegmentedControl
                size="xs"
                value={marcoStop}
                onChange={setMarcoStop}
                data={MARCOS.map((m) => ({
                  value: m,
                  label: cambiosStop[m] ? `${m} •` : m,
                }))}
                aria-label="Marco del stop"
              />
              <CampoNumero
                key={`${marcoStop}_ratio_rr`}
                label={`Ratio Riesgo / Beneficio (R:R) · ${marcoStop}`}
                description="Objetivo en múltiplos de R (0.5 a 10.0 en pasos de 0.5). También fija el +R de la Prob. de Éxito."
                min={0.5}
                max={10}
                step={0.5}
                multiplo={0.5}
                decimalScale={1}
                fixedDecimalScale
                disabled={deshabRiesgo}
                value={ratio}
                onChange={(v) => siNum(v, (n) => setS('ratio_rr', n))}
                error={err('ratio_rr')}
              />
              <Select
                label="Método de Stop Loss"
                data={[...METODOS_SL]}
                value={metodo}
                onChange={(v) => v && setS('metodo_sl', v)}
                allowDeselect={false}
                disabled={deshabRiesgo}
              />
              {vis.multAtr && (
                <CampoNumero
                  key={`${marcoStop}_mult_atr_sl`}
                  label="Multiplicador ATR (SL)"
                  min={0.25}
                  max={6}
                  step={0.05}
                  decimalScale={2}
                  disabled={deshabRiesgo}
                  value={num(stopActual.mult_atr_sl, 1.5)}
                  onChange={(v) => siNum(v, (n) => setS('mult_atr_sl', n))}
                  error={err('mult_atr_sl')}
                />
              )}
              {vis.pctFijo && (
                <CampoNumero
                  key={`${marcoStop}_sl_pct_fijo`}
                  label="Distancia Fija SL (%)"
                  min={0.05}
                  max={10}
                  step={0.05}
                  decimalScale={2}
                  suffix="%"
                  disabled={deshabRiesgo}
                  value={num(stopActual.sl_pct_fijo, 0.5)}
                  onChange={(v) => siNum(v, (n) => setS('sl_pct_fijo', n))}
                  error={err('sl_pct_fijo')}
                />
              )}
              {vis.lookback && (
                <CampoNumero
                  key={`${marcoStop}_lookback_estructura_sl`}
                  label="Velas de Referencia (Lookback)"
                  min={5}
                  max={100}
                  step={1}
                  allowDecimal={false}
                  disabled={deshabRiesgo}
                  value={num(stopActual.lookback_estructura_sl, 20)}
                  onChange={(v) => siNum(v, (n) => setS('lookback_estructura_sl', n))}
                  error={err('lookback_estructura_sl')}
                />
              )}
              {vis.multRango && (
                <CampoNumero
                  key={`${marcoStop}_mult_rango_sl`}
                  label={vis.etiquetaMultRango}
                  min={0.25}
                  max={4}
                  step={0.05}
                  decimalScale={2}
                  disabled={deshabRiesgo}
                  value={num(stopActual.mult_rango_sl, 1)}
                  onChange={(v) => siNum(v, (n) => setS('mult_rango_sl', n))}
                  error={err('mult_rango_sl')}
                />
              )}
              {vis.piso && (
                <Group gap="xs" align="flex-start" wrap="nowrap">
                  <CampoNumero
                    key={`${marcoStop}_piso_sl_pct`}
                    label={stopActual.tipo_piso_sl === '$' ? 'Piso Mínimo SL ($)' : 'Piso Mínimo SL (%)'}
                    description="Piso mínimo aplicado a la distancia del Stop Loss."
                    min={0}
                    max={stopActual.tipo_piso_sl === '$' ? 10000 : MAX_PCT_STOP}
                    step={stopActual.tipo_piso_sl === '$' ? 0.1 : 0.05}
                    decimalScale={2}
                    disabled={deshabRiesgo}
                    value={num(stopActual.piso_sl_pct, 0.2)}
                    onChange={(v) => siNum(v, (n) => setS('piso_sl_pct', n))}
                    error={err('piso_sl_pct')}
                    style={{ flex: 3 }}
                  />
                  <Select
                    label="Tipo"
                    data={['%', '$']}
                    value={String(stopActual.tipo_piso_sl ?? '%')}
                    onChange={(v) => v && cambiarUnidadStop('tipo_piso_sl', 'piso_sl_pct', v)}
                    allowDeselect={false}
                    disabled={deshabRiesgo}
                    style={{ flex: 1 }}
                  />
                </Group>
              )}
              <Group gap="xs" align="flex-start" wrap="nowrap">
                <CampoNumero
                  key={`${marcoStop}_delta_sl_valor`}
                  label="Delta de Seguridad SL"
                  description="Margen extra sumado a la distancia base del Stop Loss."
                  min={0}
                  max={stopActual.tipo_delta_sl === '$' ? 10000 : MAX_PCT_STOP}
                  step={stopActual.tipo_delta_sl === '$' ? 0.1 : 0.05}
                  decimalScale={2}
                  disabled={deshabRiesgo}
                  value={num(stopActual.delta_sl_valor, 0.1)}
                  onChange={(v) => siNum(v, (n) => setS('delta_sl_valor', n))}
                  error={err('delta_sl_valor')}
                  style={{ flex: 3 }}
                />
                <Select
                  label="Tipo"
                  data={['%', '$']}
                  value={String(stopActual.tipo_delta_sl ?? '%')}
                  onChange={(v) => v && cambiarUnidadStop('tipo_delta_sl', 'delta_sl_valor', v)}
                  allowDeselect={false}
                  disabled={deshabRiesgo}
                  style={{ flex: 1 }}
                />
              </Group>

              <Divider label="🛑 Límite de Pérdida Diaria" labelPosition="left" />
              <Campo ayuda="Muestra un aviso global y exige confirmación antes de registrar nuevas posiciones si alcanzas tu tope de pérdida diaria o racha de pérdidas hoy.">
                <Switch
                  label="Activar freno de pérdida diaria"
                  disabled={deshabRiesgo}
                  checked={Boolean(compartidos.limite_perdida_diaria_activo)}
                  onChange={(e) => setC('limite_perdida_diaria_activo', e.currentTarget.checked)}
                />
              </Campo>
              <Group gap="xs" align="flex-start" wrap="nowrap">
                <CampoNumero
                  label="Tope diario de pérdida"
                  min={0.1}
                  max={compartidos.limite_perdida_diaria_tipo === '$' ? 1_000_000 : 100}
                  step={compartidos.limite_perdida_diaria_tipo === '$' ? 50 : 0.5}
                  decimalScale={2}
                  disabled={deshabLimite}
                  value={num(compartidos.limite_perdida_diaria_valor, 2)}
                  onChange={(v) => siNum(v, (n) => setC('limite_perdida_diaria_valor', n))}
                  error={err('limite_perdida_diaria_valor')}
                  style={{ flex: 3 }}
                />
                <Select
                  label="Unidad"
                  data={['%', '$']}
                  value={String(compartidos.limite_perdida_diaria_tipo ?? '%')}
                  onChange={(v) => v && cambiarUnidadTope(v)}
                  allowDeselect={false}
                  disabled={deshabLimite}
                  style={{ flex: 1 }}
                />
              </Group>
              <CampoNumero
                label="Máx. pérdidas seguidas hoy (0 = sin tope)"
                min={0}
                max={20}
                step={1}
                allowDecimal={false}
                disabled={deshabLimite}
                value={num(compartidos.limite_perdidas_seguidas, 0)}
                onChange={(v) => siNum(v, (n) => setC('limite_perdidas_seguidas', n))}
                error={err('limite_perdidas_seguidas')}
              />
              <Switch
                label="Incluir PnL flotante de posiciones abiertas"
                disabled={deshabLimite}
                checked={Boolean(compartidos.limite_perdida_incluir_flotante)}
                onChange={(e) => setC('limite_perdida_incluir_flotante', e.currentTarget.checked)}
              />
              {!deshabLimite && (
                <Text size="xs" c="dimmed">
                  Freno diario efectivo:{' '}
                  <b>
                    {formatoUsd(
                      compartidos.limite_perdida_diaria_tipo === '$'
                        ? num(compartidos.limite_perdida_diaria_valor, 2)
                        : (capitalInicioDia * num(compartidos.limite_perdida_diaria_valor, 2)) / 100,
                    )}
                  </b>
                  {compartidos.limite_perdida_diaria_tipo !== '$' && Math.abs(capAbierto.sumadoHoy) >= 0.01
                    ? ` (sobre los ${formatoUsd(capitalInicioDia)} con los que empezaste el día)`
                    : null}
                </Text>
              )}

              <Divider label="🧘 Disciplina" labelPosition="left" />
              <Campo ayuda="Cuenta las operaciones reales que abres hoy (hora NY; los cierres parciales cuentan como una). Al llegar al tope sale el aviso de límite diario y registrar otra pide confirmación. 0 = sin tope.">
                <CampoNumero
                  label="Máx. operaciones por día (0 = sin tope)"
                  min={0}
                  max={50}
                  step={1}
                  allowDecimal={false}
                  disabled={deshabRiesgo}
                  value={num(compartidos.limite_operaciones_dia, 0)}
                  onChange={(v) => siNum(v, (n) => setC('limite_operaciones_dia', n))}
                  error={err('limite_operaciones_dia')}
                />
              </Campo>
              <Campo ayuda="Tras este número de pérdidas seguidas hoy se sugiere una pausa contada desde la última pérdida. No cierra el día: solo avisa en la cabecera y en «¿Qué hago ahora?». 0 = sin pausa.">
                <Group gap="xs" align="flex-start" wrap="nowrap">
                  <CampoNumero
                    label="Pausa tras pérdidas seguidas (0 = no)"
                    min={0}
                    max={20}
                    step={1}
                    allowDecimal={false}
                    disabled={deshabRiesgo}
                    value={num(compartidos.pausa_perdidas_seguidas, 0)}
                    onChange={(v) => siNum(v, (n) => setC('pausa_perdidas_seguidas', n))}
                    error={err('pausa_perdidas_seguidas')}
                    style={{ flex: 3 }}
                  />
                  <CampoNumero
                    label="Minutos"
                    min={5}
                    max={240}
                    step={5}
                    allowDecimal={false}
                    disabled={deshabRiesgo || num(compartidos.pausa_perdidas_seguidas, 0) <= 0}
                    value={num(compartidos.pausa_minutos, 30)}
                    onChange={(v) => siNum(v, (n) => setC('pausa_minutos', n))}
                    error={err('pausa_minutos')}
                    style={{ flex: 2 }}
                  />
                </Group>
              </Campo>
              <Campo ayuda="Avisa en la cabecera cuando las posiciones abiertas del mismo sector y la misma dirección (p. ej. compras en NVDA, AMD y SMH) suman este % o más de tu riesgo abierto: se mueven casi a la vez, como una sola apuesta grande. Solo avisa. 0 = sin aviso.">
                <CampoNumero
                  label="Aviso de riesgo concentrado en un sector (%; 0 = no)"
                  min={0}
                  max={100}
                  step={5}
                  allowDecimal={false}
                  disabled={deshabRiesgo}
                  value={num(compartidos.pct_riesgo_correlacionado, 60)}
                  onChange={(v) => siNum(v, (n) => setC('pct_riesgo_correlacionado', n))}
                  error={err('pct_riesgo_correlacionado')}
                />
              </Campo>

              <Divider label="🪜 Entrada escalonada" labelPosition="left" />
              <Campo ayuda="Si está activo, una probabilidad por debajo del 55 % o sin calibrar cuenta como motivo de cautela y empuja a entrar en 2 o 3 partes. Apagado, el plan de «Entrada» solo mira el gráfico: extensión, impulso, espacio, régimen y resultados.">
                <Switch
                  label="Contar la probabilidad al escalonar"
                  disabled={deshabRiesgo}
                  checked={compartidos.escalonar_con_probabilidad !== false}
                  onChange={(e) => setC('escalonar_con_probabilidad', e.currentTarget.checked)}
                />
              </Campo>
            </Stack>
          </Accordion.Panel>
        </Accordion.Item>

        <Accordion.Item value="macro">
          <Accordion.Control>🌐 Contexto Macro y Eventos</Accordion.Control>
          <Accordion.Panel>
            {abiertos.includes('macro') && macro ? (
              <SeccionMacro
                valores={macroEdit}
                meta={macro}
                onCambio={(parcial) => {
                  edicionSeqRef.current += 1;
                  preservarScroll();
                  setMacroEdit((prev) => ({ ...prev, ...parcial }));
                }}
                errores={erroresCampo}
              />
            ) : null}
          </Accordion.Panel>
        </Accordion.Item>

        <Accordion.Item value="avanzados">
          <Accordion.Control>🔧 Ajustes Avanzados</Accordion.Control>
          <Accordion.Panel>
            {errorAvz?.marco === marcoAvz && !avzOriginal[marcoAvz] ? (
              <Alert color="red" variant="light" p="xs" mb="xs">
                <Text size="xs">{errorAvz.texto}</Text>
              </Alert>
            ) : null}
            {avzAbierta ? (
              <SeccionAvanzados
                marco={marcoAvz}
                onMarco={setMarcoAvz}
                marcosConCambios={Object.keys(cambiosAvz)}
                valores={valoresAvz}
                onCambio={setA}
                marcosSuperiores={avzOriginal[marcoAvz]?.marcos_superiores ?? []}
                gestionRiesgo={Boolean(compartidos.gestion_riesgo_activa)}
                errores={marcoErrores === null || marcoErrores === marcoAvz ? erroresCampo : {}}
                cargando={!avzOriginal[marcoAvz]}
                sinDatos={!avzOriginal[marcoAvz] && errorAvz?.marco === marcoAvz}
              />
            ) : null}
          </Accordion.Panel>
        </Accordion.Item>

        <Accordion.Item value="notif">
          <Accordion.Control>🔔 Notificaciones</Accordion.Control>
          <Accordion.Panel>
            {errorNtfy && !ntfyOriginal[marcoNtfy] ? (
              <Alert color="red" variant="light" p="xs">
                <Text size="xs">{errorNtfy}</Text>
                <Button
                  size="compact-xs"
                  variant="default"
                  mt={6}
                  onClick={() => {
                    setErrorNtfy(null);
                    setIntentoNtfy((n) => n + 1);
                  }}
                >
                  Reintentar
                </Button>
              </Alert>
            ) : notifAbierta ? (
              <SeccionNotificaciones
                marco={marcoNtfy}
                onMarco={(m) => {
                  preservarScroll();
                  setMarcoNtfy(m);
                }}
                marcosConCambios={Array.from(new Set([...Object.keys(cambiosNtfy), ...marcosConCambiosMovPct]))}
                generales={ntfyGenEdit}
                onCambioGeneral={setNtfyGen}
                valoresMarco={valoresNtfyMarco}
                onCambioMarco={setNtfyMarco}
                meta={metaNtfyViva}
                errores={erroresCampo}
                cargando={!ntfyOriginal[marcoNtfy]}
                replayActivo={replayActivo}
                onTemaGuardado={() =>
                  setNtfyOriginal((prev) =>
                    Object.fromEntries(Object.entries(prev).map(([m, o]) => [m, { ...o, ntfy_tema_configurado: true }])),
                  )
                }
              />
            ) : null}
          </Accordion.Panel>
        </Accordion.Item>

        <Accordion.Item value="alertas">
          <Accordion.Control>🎯 Alertas</Accordion.Control>
          <Accordion.Panel>
            {abiertos.includes('alertas') ? (
              <SeccionAlertas
                activasOn={Boolean(compartidos.ntfy_alertas_precio)}
                movilOn={Boolean(compartidos.ntfy_movil_alertas)}
                navegadorOn={Boolean(compartidos.browser_notif_alertas)}
                marcoRef={marcoVigente}
                replayActivo={replayActivo}
                onCambioInterruptor={(k, v) => setC(k, v)}
                onListaCambiada={() => onGuardado?.()}
              />
            ) : null}
          </Accordion.Panel>
        </Accordion.Item>

        <Accordion.Item value="grabacion">
          <Accordion.Control>📹 Registro de Señales</Accordion.Control>
          <Accordion.Panel>
            {abiertos.includes('grabacion') ? (
              <SeccionGrabacion
                grabarSenales={Boolean(compartidos.grabar_senales)}
                alcanceVivo={String(compartidos.grabar_vivo_alcance ?? 'Todos los activos')}
                tickersVivo={(compartidos.grabar_vivo_tickers as string[]) ?? []}
                sectoresVivo={(compartidos.grabar_vivo_sectores as string[]) ?? []}
                direccion={String(compartidos.grabar_direccion ?? 'Ambos')}
                tickersRadar={tickers}
                favoritos={(config.favoritos_ejecucion as string[]) ?? []}
                replayActivo={replayActivo}
                onCambio={(parcial) => {
                  edicionSeqRef.current += 1;
                  preservarScroll();
                  setCompartidos((prev) => ({ ...prev, ...parcial }));
                }}
              />
            ) : null}
          </Accordion.Panel>
        </Accordion.Item>

        <Accordion.Item value="replay">
          <Accordion.Control>⏪ Modo Replay y Retrospectiva</Accordion.Control>
          <Accordion.Panel>
            {abiertos.includes('replay') ? (
              <SeccionReplayRetro
                tickersRadar={tickers}
                favoritos={(config.favoritos_ejecucion as string[]) ?? []}
                onCambioReplay={onCambioReplayEstable}
              />
            ) : null}
          </Accordion.Panel>
        </Accordion.Item>

        <Accordion.Item value="presets">
          <Accordion.Control>🧩 Presets (Chunckies)</Accordion.Control>
          <Accordion.Panel>
            {abiertos.includes('presets') ? (
              <SeccionPresets
                valoresVivos={{
                  ...compartidos,
                  ...macroEdit,
                  ...ntfyGenEdit,
                  ...(marcoStop === marcoVigente ? stopActual : {}),
                  ...(marcoAvz === marcoVigente ? valoresAvz : {}),
                  ...(marcoNtfy === marcoVigente ? valoresNtfyMarco : {}),
                }}
                onAplicado={() => {
                  void cargar();
                  avisarConfigActualizada();
                  onGuardado?.();
                }}
              />
            ) : null}
          </Accordion.Panel>
        </Accordion.Item>

        <Accordion.Item value="datos">
          <Accordion.Control>📦 Exportar e importar</Accordion.Control>
          <Accordion.Panel>
            {abiertos.includes('datos') ? (
              <SeccionDatos
                onImportado={() => {
                  void cargar();
                  avisarConfigActualizada();
                  onGuardado?.();
                }}
              />
            ) : null}
          </Accordion.Panel>
        </Accordion.Item>
      </Accordion>

      {(!autoGuardarOn || hayCambios || feedback) && (
        <Paper withBorder p="xs" radius="md" className="pie-ajustes">
          <Stack gap="xs">
            {hayCambios &&
              (autoGuardarOn ? (
                <Text size="xs" c="teal">
                  💾 Guardando cambios automáticamente…
                </Text>
              ) : (
                <AvisoCambiosPendientes detalle={detalleCambios} />
              ))}
            {feedback && (
              <Alert color={COLOR_FEEDBACK[feedback.nivel]} variant="light" p="xs" withCloseButton onClose={() => setFeedback(null)}>
                <Text size="xs">{feedback.texto}</Text>
              </Alert>
            )}
            {!autoGuardarOn && (
              <Stack gap="xs">
                <Button fullWidth disabled={!hayCambios} loading={guardando} onClick={() => void guardar()}>
                  💾 Guardar Configuración
                </Button>
                <Button fullWidth variant="default" disabled={!hayCambios || guardando} onClick={descartar}>
                  ↩️ Descartar cambios
                </Button>
              </Stack>
            )}
          </Stack>
        </Paper>
      )}
    </Stack>
  );
}

/** «💰 Disponible» e «Invertido» con su barra y avisos, igual que la barra lateral de Streamlit. */
function BloqueCapital({
  capital,
  invertido,
  nAbiertas,
  topeOp,
  riesgoMayorQueTope,
}: {
  capital: number;
  invertido: number;
  nAbiertas: number;
  topeOp: number;
  riesgoMayorQueTope: boolean;
}) {
  const cap = Math.max(0, capital);
  const disponible = Math.max(0, cap - invertido);
  const deficit = Math.max(0, invertido - cap);
  const pctInv = cap > 0 ? (invertido / cap) * 100 : 0;
  const pctDisp = cap > 0 ? (disponible / cap) * 100 : 0;
  return (
    <Stack gap={4}>
      <Text size="xs" c="dimmed">
        💰 Disponible: <b>{formatoUsd(disponible)}</b> ({pctDisp.toFixed(1)}%) · Invertido: <b>{formatoUsd(invertido)}</b> ({nAbiertas}{' '}
        pos.)
      </Text>
      <Progress value={Math.min(100, Math.max(0, pctInv))} size="sm" aria-label="Capital invertido" />
      {deficit > 0.01 ? (
        <Alert color="red" variant="light" p="xs">
          <Text size="xs">
            🚨 Capital invertido ({formatoUsd(invertido)}) supera tu Capital de Cuenta ({formatoUsd(cap)}) por {formatoUsd(deficit)}.
          </Text>
        </Alert>
      ) : disponible <= 0.01 && nAbiertas > 0 ? (
        <Alert color="yellow" variant="light" p="xs">
          <Text size="xs">⛔ Sin capital disponible para abrir nuevas operaciones.</Text>
        </Alert>
      ) : disponible < topeOp ? (
        <Text size="xs" c="dimmed">
          Tope efectivo próxima op.: <b>{formatoUsd(disponible)}</b> (limitado por disponible)
        </Text>
      ) : null}
      {riesgoMayorQueTope ? (
        <Alert color="yellow" variant="light" p="xs">
          <Text size="xs">
            ⚠️ Tu riesgo máximo es mayor o igual que tu exposición máxima por operación; el tamaño de la posición quedará limitado
            por el tope de inversión.
          </Text>
        </Alert>
      ) : null}
    </Stack>
  );
}

/** «✏️ Cambios sin guardar» con cada ajuste distinto (máx. 25 líneas), como en la barra lateral de Streamlit. */
function AvisoCambiosPendientes({ detalle }: { detalle: { marcos: { marco: string; lineas: LineaCambio[] }[]; generales: LineaCambio[] } }) {
  let restantes = MAX_LINEAS_CAMBIOS;
  const bloques: { titulo: string; lineas: LineaCambio[]; extra: number }[] = [];
  const agregar = (titulo: string, lineas: LineaCambio[]) => {
    if (!lineas.length) return;
    const visibles = lineas.slice(0, Math.max(restantes, 0));
    restantes -= visibles.length;
    bloques.push({ titulo, lineas: visibles, extra: lineas.length - visibles.length });
  };
  for (const { marco, lineas } of detalle.marcos) agregar(`Propios de ${marco}`, lineas);
  agregar('Generales', detalle.generales);
  return (
    <Alert color="yellow" variant="light" p="xs" aria-label="Cambios sin guardar">
      <Stack gap={4}>
        <Text size="xs" fw={700}>
          ✏️ Cambios sin guardar
        </Text>
        {bloques.map((b) => (
          <div key={b.titulo}>
            <Text size="xs" fw={700}>
              {b.titulo}
            </Text>
            <Box component="ul" m={0} pl="md">
              {b.lineas.map((l, i) => (
                <li key={i}>
                  <Text size="xs" component="span">
                    {l.nombre}: <b>{l.antes}</b> → <b>{l.ahora}</b>
                  </Text>
                </li>
              ))}
              {b.extra > 0 ? (
                <li>
                  <Text size="xs" component="span">
                    … y {b.extra} más
                  </Text>
                </li>
              ) : null}
            </Box>
          </div>
        ))}
        <Text size="xs" fs="italic" c="dimmed">
          Si no guardas, se descartan al recargar la página.
        </Text>
      </Stack>
    </Alert>
  );
}
