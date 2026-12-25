import { useEffect, useMemo, useRef, useState } from 'react';
import {
  Accordion,
  Alert,
  Button,
  Checkbox,
  Group,
  NumberInput,
  Radio,
  Select,
  SimpleGrid,
  Stack,
  Text,
  TextInput,
} from '@mantine/core';
import { calcularTamanoDesdeMonto, obtenerPlanRadar, registrarPosicion } from '../api/cliente';
import type {
  CalculoTamanoResponse,
  CondicionesCierre,
  DetallePosAbierta,
  HorarioMercadoPos,
  LimiteDiarioPos,
  ParamsRiesgoPos,
  PlanEntradaRadar,
  PlanRadarResponse,
  PortafolioElegible,
} from '../api/tipos';
import { EditorCondicionesCierre } from './EditorCondicionesCierre';
import { PlanEntradaLinea } from './PlanEntradaLinea';
import { accionesDeMonto, ajustarPlanEntrada, esEntradaDeAhora, senalEnContra } from './planEntrada';
import { PlantillaCierre } from './PlantillaCierre';
import { limpiarCondicionesVivas, publicarCondicionesVivas } from './condicionesVivas';
import { SelectorPortafolio } from './SelectorPortafolio';
import { marcoEn, noCabeEn, portafoliosCon } from './portafolioElegible';
import {
  CONDICIONES_CIERRE_DEFECTO,
  MARCOS_CONDICION,
  SETUPS_MANUALES,
  fmtPrecio,
  fmtQty,
  validarCondicionesCierre,
} from './formato';

export function RegistrarPosicion({
  abiertas,
  tickersRadar,
  tickersCache,
  paramsRiesgo,
  condDefault,
  horarioMercado,
  limiteDiario,
  marcosCondicion = MARCOS_CONDICION,
  defaultAbierto = false,
  modoReplay = false,
  replayOperacionesFicticias = false,
  replayTsIso = '',
  syncCondToken = 0,
  marcoGlobal = '',
  version = 0,
  portafolios = [],
  onExito,
  onError,
}: {
  abiertas: DetallePosAbierta[];
  tickersRadar: { ticker: string; veredicto: string }[];
  tickersCache: string[];
  paramsRiesgo?: ParamsRiesgoPos;
  condDefault?: CondicionesCierre;
  horarioMercado?: HorarioMercadoPos;
  limiteDiario?: LimiteDiarioPos;
  marcosCondicion?: string[];
  defaultAbierto?: boolean;
  modoReplay?: boolean;
  replayOperacionesFicticias?: boolean;
  replayTsIso?: string;
  syncCondToken?: number;
  /** Marco Temporal Global: al cambiarlo, precio, Stop y objetivo se vuelven a pedir. */
  marcoGlobal?: string;
  /** Cambia con cada lectura de la pestaña: lo que no hayas tocado sigue al mercado. */
  version?: number;
  portafolios?: PortafolioElegible[];
  onExito: (mensaje: string) => void;
  onError: (mensaje: string) => void;
}) {
  const esReplayFicticio = Boolean(modoReplay && replayOperacionesFicticias);
  const bloquearRadarReplay = Boolean(modoReplay && !replayOperacionesFicticias);
  const [ficticia, setFicticia] = useState(esReplayFicticio);
  const [origen, setOrigen] = useState<'radar' | 'manual'>(
    !bloquearRadarReplay && tickersRadar.length ? 'radar' : 'manual',
  );
  const [modoTamano, setModoTamano] = useState<'Acciones' | 'Monto ($)'>('Acciones');
  const [modoTickerManual, setModoTickerManual] = useState<'manual' | 'cache'>('manual');

  const [tickerRadar, setTickerRadar] = useState<string>(tickersRadar[0]?.ticker ?? '');
  const [tickerManual, setTickerManual] = useState<string>('');
  const [direccion, setDireccion] = useState<'LONG' | 'SHORT'>('LONG');
  // Lo que se ve en el campo: si se borra queda vacío y cuenta como 0, no como el último número escrito.
  const [precioEntradaCampo, setPrecioEntrada] = useState<number | string>(100);
  const precioEntrada = Number(precioEntradaCampo) || 0;
  const precioRef = useRef(precioEntrada);
  precioRef.current = precioEntrada;
  const [cantidadCampo, setCantidad] = useState<number | string>(10);
  const cantidad = Number(cantidadCampo) || 0;
  const [montoUsdCampo, setMontoUsd] = useState<number | string>(1000);
  const montoUsd = Number(montoUsdCampo) || 0;
  const [slCampo, setSl] = useState<number | string>(0);
  const sl = Number(slCampo) || 0;
  const [tpCampo, setTp] = useState<number | string>(0);
  const tp = Number(tpCampo) || 0;
  const [marco, setMarco] = useState<string>('5m');
  const [setup, setSetup] = useState<string>('-');
  const [fechaNy, setFechaNy] = useState<string>(horarioMercado?.fecha_default ?? '');
  const [horaNy, setHoraNy] = useState<string>(horarioMercado?.hora_default ?? '10:00');
  const [entradaTsRadar, setEntradaTsRadar] = useState<string | null>(null);
  const [nota, setNota] = useState<string>('');
  const [portafolioId, setPortafolioId] = useState<string>('');

  const [condiciones, setCondiciones] = useState<CondicionesCierre>(() => ({
    ...(condDefault ?? CONDICIONES_CIERRE_DEFECTO),
    marco_eval: '',
  }));
  const [modoExistente, setModoExistente] = useState<'separada' | 'promediar'>('separada');
  const [promediarId, setPromediarId] = useState<string>('');

  const [forzarRiesgo, setForzarRiesgo] = useState(false);
  const [fueraMercado, setFueraMercado] = useState(false);
  const [forzarLimiteDiario, setForzarLimiteDiario] = useState(false);

  // Motivo del último rechazo, junto al botón (el aviso de arriba de la página queda fuera de la vista).
  const [errorRegistro, setErrorRegistro] = useState<string | null>(null);
  /** Lo último que se registró, también junto al botón. */
  const [exito, setExito] = useState<{ titulo: string; mensaje: string; datos: string } | null>(null);
  const [planEntrada, setPlanEntrada] = useState<{ ticker: string; direccion: string; plan: PlanEntradaRadar } | null>(null);
  const [senal, setSenal] = useState<{ ticker: string; veredicto: string } | null>(null);
  const [calcMonto, setCalcMonto] = useState<CalculoTamanoResponse | null>(null);
  const [enviando, setEnviando] = useState(false);
  const [abierto, setAbierto] = useState(defaultAbierto);

  /** Dirección elegida a mano para este activo; null = la de la señal. */
  const [dirElegida, setDirElegida] = useState<'LONG' | 'SHORT' | null>(null);
  // Lo que escribiste tú: las recargas no lo pisan. En el tamaño, además, si elegiste la parte 1 o todo.
  const tocadosRef = useRef<Set<'precio' | 'tamano' | 'sl' | 'tp'>>(new Set());
  const conTodoRef = useRef(false);
  const momentoTocadoRef = useRef(false);
  const ultimoPlanRef = useRef<PlanRadarResponse | null>(null);
  const [intento, setIntento] = useState(0);
  // De qué son los datos que hay en el formulario, y de qué falló la carga.
  const [claveCargada, setClaveCargada] = useState('');
  const [claveFallida, setClaveFallida] = useState('');

  const olvidarTocado = () => {
    tocadosRef.current.clear();
    conTodoRef.current = false;
  };
  /** Entrada manual sin datos del Radar: los valores de partida, salvo en lo que ya hayas escrito. */
  const ponerIniciales = () => {
    const tocados = tocadosRef.current;
    if (!tocados.has('precio')) setPrecioEntrada(100);
    if (!tocados.has('tamano')) {
      setCantidad(10);
      setMontoUsd(1000);
    }
    if (!tocados.has('sl')) setSl(0);
    if (!tocados.has('tp')) setTp(0);
  };
  /** Otro activo: fuera los datos del anterior, para que no se registren con su nombre. */
  const cambiarTicker = (tk: string) => {
    if (tk === tickerRadar) return;
    setExito(null);
    olvidarTocado();
    setDirElegida(null);
    setTickerRadar(tk);
    setClaveCargada('');
    setPlanEntrada(null);
    setModoExistente('separada');
    for (const poner of [setPrecioEntrada, setCantidad, setMontoUsd, setSl, setTp]) poner('');
  };
  const cambiarOrigen = (nuevo: 'radar' | 'manual') => {
    if (nuevo === origen) return;
    setExito(null);
    olvidarTocado();
    setDirElegida(null);
    setModoExistente('separada');
    setClaveCargada('');
    momentoTocadoRef.current = false;
    if (nuevo === 'manual') {
      ponerIniciales();
      setSetup('-');
      if (marcoGlobal) setMarco(marcoGlobal);
    }
    setOrigen(nuevo);
  };

  // Al abrir, o si quitas del Radar el activo elegido, se pasa al primero.
  useEffect(() => {
    if (tickersRadar.length > 0 && !tickersRadar.some((t) => t.ticker === tickerRadar)) cambiarTicker(tickersRadar[0].ticker);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tickerRadar, tickersRadar]);

  useEffect(() => {
    setFicticia(esReplayFicticio);
  }, [esReplayFicticio]);

  useEffect(() => {
    if ((bloquearRadarReplay || !tickersRadar.length) && origen === 'radar') cambiarOrigen('manual');
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [bloquearRadarReplay, tickersRadar.length, origen]);

  // Las condiciones siguen a la plantilla por defecto mientras no las toques; un Chunckie que la cambia sí las sustituye.
  const condTocadasRef = useRef(false);
  const ponerPlantilla = () => {
    condTocadasRef.current = false;
    setCondiciones({ ...(condDefault ?? CONDICIONES_CIERRE_DEFECTO), marco_eval: '' });
  };
  const sigCondDef = JSON.stringify(condDefault ?? null);
  useEffect(() => {
    if (condDefault && !condTocadasRef.current) ponerPlantilla();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sigCondDef]);
  useEffect(() => {
    if (condDefault && syncCondToken) ponerPlantilla();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [syncCondToken]);

  // Fix: al elegir "Cargar desde caché", rellenar tickerManual con el primero si está vacío.
  useEffect(() => {
    if (modoTickerManual === 'cache' && !tickerManual && tickersCache.length > 0) {
      setTickerManual(tickersCache[0]);
    }
  }, [modoTickerManual, tickerManual, tickersCache]);

  useEffect(() => {
    if (momentoTocadoRef.current) return; // Con el formulario abierto siguen a la última vela hasta que las cambies.
    if (horarioMercado?.fecha_default) setFechaNy(horarioMercado.fecha_default);
    if (horarioMercado?.hora_default) setHoraNy(horarioMercado.hora_default);
  }, [origen, horarioMercado?.fecha_default, horarioMercado?.hora_default]);

  // En Replay Backtesting, sincronizar fecha/hora manual al avanzar o retroceder velas.
  useEffect(() => {
    if (!esReplayFicticio) return;
    if (horarioMercado?.fecha_default) setFechaNy(horarioMercado.fecha_default);
    if (horarioMercado?.hora_default) setHoraNy(horarioMercado.hora_default);
  }, [esReplayFicticio, replayTsIso, horarioMercado?.fecha_default, horarioMercado?.hora_default]);

  /** Pone acciones y su monto (redondeado hacia arriba para no perder una acción al convertirlo). */
  const usarAcciones = (acc: number, precio: number) => {
    // 0: no hay capital libre. El campo queda vacío para que lo decidas tú.
    setCantidad(acc > 0 ? acc : '');
    setMontoUsd(acc > 0 ? Math.max(1, Math.ceil(Number((acc * precio * 100).toFixed(4))) / 100) : '');
  };
  /** Tamaño sugerido: la parte 1 si la señal pide entrar por partes; si no, el total. */
  const aplicarTamano = (res: PlanRadarResponse) => {
    const pe = res.plan_entrada ?? null;
    const precio = tocadosRef.current.has('precio') && precioRef.current > 0 ? precioRef.current : res.plan.precio_entrada;
    usarAcciones(pe && pe.partes > 1 && !conTodoRef.current ? pe.tramos[0].acciones : res.plan.cantidad, precio);
  };

  // Cargar plan sugerido al elegir ticker o dirección, cambiar ficticia o de marco, avanzar velas en Replay o
  // encender/apagar 💼 Gestión de Riesgo (sin ella no hay entrada por partes). Con el formulario abierto se repite en
  // cada lectura de la pestaña y pone al día lo que no hayas escrito tú.
  const gestionActiva = paramsRiesgo?.gestion_riesgo_activa !== false;
  const tickerActivo = (origen === 'radar' ? tickerRadar : tickerManual).trim().toUpperCase();
  // A mano también valen los datos del Radar si el activo está en él, en su marco, y la entrada es de ahora: la señal de
  // hoy no es la que había cuando compraste hace días.
  const conSenal =
    origen === 'radar'
      ? tickerRadar !== ''
      : !bloquearRadarReplay &&
        tickersRadar.some((x) => x.ticker === tickerActivo) &&
        (!marcoGlobal || marco === marcoGlobal) &&
        esEntradaDeAhora(fechaNy, horaNy, horarioMercado, marco);
  // La dirección de una entrada manual la pones tú: la señal no la cambia.
  const dirPedida = origen === 'manual' ? direccion : dirElegida;
  const clave = [origen, tickerActivo, dirPedida, ficticia, marcoGlobal, gestionActiva, replayTsIso].join('|');
  const planFallido = conSenal && claveCargada !== clave && claveFallida === clave;
  const planListo = !conSenal || claveCargada === clave || (origen === 'manual' && planFallido);
  useEffect(() => {
    if (!conSenal) {
      if (origen === 'manual') {
        ponerIniciales();
        setPlanEntrada(null);
        setClaveCargada('');
      }
      return;
    }
    const ctrl = new AbortController();
    setClaveFallida('');
    // Con algo ya escrito, una recarga no cambia la dirección aunque la señal se dé la vuelta: sería otra operación.
    const aMedias = claveCargada === clave && (tocadosRef.current.size > 0 || modoExistente === 'promediar');
    obtenerPlanRadar(tickerActivo, dirPedida ?? (aMedias ? direccion : undefined), ficticia, ctrl.signal)
      .then((res) => {
        if (ctrl.signal.aborted) return;
        const p = res.plan;
        setDireccion(p.direccion);
        ultimoPlanRef.current = res;
        setSenal({ ticker: tickerActivo, veredicto: p.veredicto });
        const tocados = tocadosRef.current;
        setPlanEntrada(res.plan_entrada ? { ticker: tickerActivo, direccion: p.direccion, plan: res.plan_entrada } : null);
        if (!tocados.has('precio')) setPrecioEntrada(Math.max(0.01, Number(p.precio_entrada.toFixed(2))));
        if (!tocados.has('tamano')) aplicarTamano(res);
        if (!tocados.has('sl')) setSl(Math.max(0, Number(p.sl.toFixed(2))));
        if (!tocados.has('tp')) setTp(Math.max(0, Number(p.tp.toFixed(2))));
        if (origen === 'radar') {
          setMarco(p.marco || '5m');
          setSetup(p.setup || '-');
          setEntradaTsRadar(p.entrada_ts || null);
        }
        setClaveCargada(clave);
      })
      .catch(() => {
        if (!ctrl.signal.aborted) setClaveFallida(clave);
      });
    return () => ctrl.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [conSenal, clave, intento, abierto ? version : 0]);

  // Recalcular cantidad desde monto mediante el backend (`nucleo/posiciones_logica.py`)
  useEffect(() => {
    if (modoTamano !== 'Monto ($)' || montoUsd <= 0 || precioEntrada <= 0) {
      setCalcMonto(null);
      return;
    }
    const ctrl = new AbortController();
    const timer = window.setTimeout(() => {
      calcularTamanoDesdeMonto(montoUsd, precioEntrada, ctrl.signal)
        .then((res) => {
          if (!ctrl.signal.aborted) setCalcMonto(res);
        })
        .catch(() => {
          if (!ctrl.signal.aborted) setCalcMonto(null);
        });
    }, 120);
    return () => {
      window.clearTimeout(timer);
      ctrl.abort();
    };
  }, [modoTamano, montoUsd, precioEntrada]);

  const qtyEfectiva = modoTamano === 'Monto ($)' ? (calcMonto?.cantidad ?? 0) : cantidad;

  const existentesMismoTicker = useMemo(
    () => abiertas.filter((a) => tickerActivo && a.ticker === tickerActivo && a.ficticia === ficticia),
    [abiertas, tickerActivo, ficticia],
  );
  const mismaDireccion = useMemo(
    () => existentesMismoTicker.filter((a) => a.direccion === direccion),
    [existentesMismoTicker, direccion],
  );

  useEffect(() => {
    if (!mismaDireccion.length) {
      setModoExistente('separada');
      setPromediarId('');
    } else if (!mismaDireccion.some((a) => a.id === promediarId)) {
      setPromediarId(mismaDireccion[0].id);
    }
  }, [mismaDireccion, promediarId]);

  const posProm = mismaDireccion.find((a) => a.id === promediarId) ?? mismaDireccion[0] ?? null;
  const esPromediar = modoExistente === 'promediar' && posProm !== null;
  const qtyPromTotal = esPromediar && posProm ? Number((posProm.cantidad + qtyEfectiva).toFixed(4)) : qtyEfectiva;
  const pxProm =
    esPromediar && posProm && qtyPromTotal > 0
      ? Number(((posProm.cantidad * posProm.precio_entrada + qtyEfectiva * precioEntrada) / qtyPromTotal).toFixed(4))
      : precioEntrada;

  // Solo con datos del Radar y en la misma dirección de la señal; al promediar, las acciones se suman al plan que ya tenga.
  const planVigente =
    gestionActiva && conSenal && !esPromediar && planEntrada?.ticker === tickerActivo && planEntrada.direccion === direccion
      ? ajustarPlanEntrada(planEntrada.plan, precioEntrada, sl, direccion === 'LONG')
      : null;
  const contra =
    gestionActiva && conSenal && !esPromediar && senal?.ticker === tickerActivo ? senalEnContra(senal.veredicto, direccion) : null;
  /** Al promediar en una entrada por partes a medias se propone lo que le falta, no otra vez la parte 1. */
  const elegirExistente = (modo: 'separada' | 'promediar', id: string) => {
    setModoExistente(modo);
    if (id) setPromediarId(id);
    const falta = modo === 'promediar' ? mismaDireccion.find((a) => a.id === id)?.plan?.siguiente : null;
    if (falta) {
      tocadosRef.current.add('tamano');
      usarAcciones(falta.acciones, precioEntrada);
    } else if (modo === 'separada' && conSenal && ultimoPlanRef.current) {
      tocadosRef.current.delete('tamano');
      aplicarTamano(ultimoPlanRef.current);
    }
  };
  // 💾 Al promediar, el portafolio es el de esa posición; las ficticias no son de ninguno. Si cambias a un activo que no lleva
  // el elegido, deja de contar.
  const eligePortafolio = !esPromediar && !ficticia;
  const portafolio = eligePortafolio ? portafoliosCon(portafolios, tickerActivo, direccion).find((p) => p.id === portafolioId) : undefined;
  const marcoEfectivo = marcoEn(portafolio, marco);
  const erroresCond = esPromediar ? [] : validarCondicionesCierre(condiciones);
  const fueraHorarioActual = Boolean(horarioMercado && !horarioMercado.en_horario_regular);
  // Motivo por el que esa fecha y hora no son de bolsa abierta (también festivos y cierres tempranos), o '' si lo son.
  const manualFueraHorario = useMemo(() => {
    if (origen !== 'manual' || !fechaNy || !horaNy) return '';
    const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(fechaNy);
    const h = /^(\d{2}):(\d{2})/.exec(horaNy);
    if (!m || !h) return '';
    const dia = new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3]))).getUTCDay();
    if (horarioMercado?.festivos?.includes(fechaNy)) return 'es festivo: ese día la bolsa no abre';
    const cierre = horarioMercado?.cierres?.[fechaNy] ?? '16:00';
    const [hc, mc] = cierre.split(':').map(Number);
    const mins = Number(h[1]) * 60 + Number(h[2]);
    if (dia !== 0 && dia !== 6 && mins >= 9 * 60 + 30 && mins <= hc * 60 + mc) return '';
    return cierre === '16:00'
      ? 'está fuera del horario regular (L–V 09:30–16:00 NY)'
      : `está fuera de horario: ese día la bolsa cerró antes (09:30–${cierre} NY)`;
  }, [origen, fechaNy, horaNy, horarioMercado]);
  const requiereFueraMercado = origen === 'radar' ? fueraHorarioActual : manualFueraHorario !== '';
  const limiteDiarioAlcanzado = Boolean(!(esReplayFicticio ? true : ficticia) && limiteDiario?.alcanzado);
  const capDisp = ficticia
    ? (paramsRiesgo?.capital_disponible_ficticia ?? paramsRiesgo?.capital ?? 25000)
    : (paramsRiesgo?.capital_disponible_real ?? paramsRiesgo?.capital ?? 25000);
  const topeOp = paramsRiesgo ? paramsRiesgo.capital * (paramsRiesgo.exposicion_max_pct / 100) : 12500;

  const noCabe = noCabeEn(portafolio, precioEntrada * qtyEfectiva);
  const superaCapital = precioEntrada * qtyEfectiva > capDisp + 0.01;

  const cambiarDireccion = (dirNueva: 'LONG' | 'SHORT') => {
    if (dirNueva === direccion) return;
    setDireccion(dirNueva);
    if (origen !== 'radar') return;
    // Stop, objetivo y tamaño son de la otra dirección: se vuelven a pedir. El precio que escribiste se queda.
    for (const campo of ['tamano', 'sl', 'tp'] as const) tocadosRef.current.delete(campo);
    conTodoRef.current = false;
    setModoExistente('separada');
    setDirElegida(dirNueva);
  };

  /** Escrito a mano: desde ahora las recargas no lo pisan. */
  const escribir = (
    campo: 'precio' | 'tamano' | 'sl' | 'tp',
    valor: number | string,
    poner: (v: number | string) => void,
  ) => {
    tocadosRef.current.add(campo);
    poner(valor);
  };
  const usarParteOTodo = (acc: number) => {
    tocadosRef.current.delete('tamano');
    conTodoRef.current = acc > (planVigente?.tramos[0].acciones ?? 0) + 1e-6;
    usarAcciones(acc, precioEntrada);
  };

  const enviar = async () => {
    setEnviando(true);
    setErrorRegistro(null);
    setExito(null);
    try {
      const entradaTs =
        origen === 'radar'
          ? (esReplayFicticio && replayTsIso) || entradaTsRadar
          : fechaNy && horaNy
            ? `${fechaNy}T${horaNy}:00`
            : null;
      const r = await registrarPosicion({
        origen,
        ticker: tickerActivo,
        direccion,
        precio_entrada: precioEntrada,
        cantidad: modoTamano === 'Acciones' ? cantidad : undefined,
        monto_usd: modoTamano === 'Monto ($)' ? montoUsd : undefined,
        sl: sl > 0 ? sl : null,
        tp: tp > 0 ? tp : null,
        marco: marcoEfectivo,
        setup,
        entrada_ts: entradaTs,
        nota,
        ficticia: esReplayFicticio ? true : ficticia,
        condiciones_cierre: esPromediar ? null : { ...condiciones, marco_eval: '' },
        plan_entrada: planVigente,
        promediar_pos_id: esPromediar && posProm ? posProm.id : null,
        parte_plan: esPromediar ? (posProm?.plan?.siguiente?.parte ?? null) : null,
        portafolio_id: portafolio?.id ?? null,
        ignorar_limites_riesgo: forzarRiesgo,
        permitir_fuera_mercado: fueraMercado,
        permitir_duplicado: existentesMismoTicker.length > 0 && !esPromediar,
        // Como Streamlit: un ticker escrito a mano se comprueba en el mercado antes de registrarlo.
        validar_ticker_mercado: origen === 'manual',
      });
      const pos = r.posicion as { cantidad: number; precio_entrada: number; marco: string; entrada_ts?: string } | undefined;
      const primeraParte = planVigente && planVigente.partes > 1 && qtyEfectiva <= planVigente.tramos[0].acciones + 1e-6;
      setExito({
        titulo: esPromediar ? '✅ Acciones añadidas a tu posición' : '✅ Posición registrada',
        mensaje: r.mensaje,
        datos: pos
          ? [
              `Inversión${esPromediar ? ' total' : ''}: ${fmtPrecio(pos.cantidad * pos.precio_entrada)}`,
              `Marco: ${pos.marco}`,
              pos.entrada_ts ? `Entrada: ${pos.entrada_ts.slice(0, 16).replace('T', ' ')} NY` : '',
              primeraParte ? `🪜 Parte 1 de ${planVigente.partes}` : '',
            ]
              .filter(Boolean)
              .join(' · ')
          : '',
      });
      if (origen === 'manual') {
        setTickerManual('');
      }
      setNota('');
      if (!esPromediar) {
        if (condTocadasRef.current) limpiarCondicionesVivas();
        ponerPlantilla(); // Las reglas eran de esta posición, no de la siguiente.
      }
      setPortafolioId('');
      setModoExistente('separada');
      olvidarTocado();
      setIntento((n) => n + 1);
      setForzarRiesgo(false);
      setForzarLimiteDiario(false);
      setFueraMercado(false);
      onExito(''); // El aviso ya sale aquí, junto al botón.
    } catch (e) {
      const motivo = e instanceof Error ? e.message : 'No se pudo registrar la posición.';
      setErrorRegistro(motivo);
      onError(motivo);
    } finally {
      setEnviando(false);
    }
  };

  const botonDeshabilitado =
    !tickerActivo ||
    !planListo ||
    precioEntrada <= 0 ||
    (modoTamano === 'Monto ($)' ? Boolean(calcMonto?.error) || montoUsd <= 0 : cantidad <= 0) ||
    erroresCond.length > 0 ||
    noCabe ||
    (requiereFueraMercado && !fueraMercado) ||
    (limiteDiarioAlcanzado && !forzarLimiteDiario);

  const labelBoton = esPromediar
    ? ficticia
      ? `🧪 Promediar FICTICIA en ${tickerActivo} (+${fmtQty(qtyEfectiva)} acc → prom. ${fmtPrecio(pxProm)})`
      : `➕ Promediar en ${tickerActivo} (+${fmtQty(qtyEfectiva)} acc → prom. ${fmtPrecio(pxProm)})`
    : origen === 'radar'
      ? ficticia
        ? `🧪 Abrir posición FICTICIA en ${tickerActivo} (${direccion})`
        : `📌 Abrir posición en ${tickerActivo} (${direccion})`
      : ficticia
        ? '🧪 Registrar posición manual FICTICIA'
        : '📌 Registrar posición manual';

  return (
    <Accordion variant="contained" value={abierto ? 'nueva' : null} onChange={(v) => setAbierto(v === 'nueva')}>
      <Accordion.Item value="nueva">
        <Accordion.Control>➕ Registrar Nueva Posición</Accordion.Control>
        <Accordion.Panel>
          <Stack gap="sm">
            <Group justify="space-between" wrap="wrap" gap="sm">
              <Radio.Group
                label="Origen de la entrada:"
                value={origen}
                onChange={(v) => cambiarOrigen(v === 'radar' ? 'radar' : 'manual')}
              >
                <Group mt={4} gap="md">
                  <Radio value="radar" label="Desde señal / radar" disabled={bloquearRadarReplay || !tickersRadar.length} />
                  <Radio value="manual" label="Entrada manual (ticker y fecha/hora)" />
                </Group>
              </Radio.Group>

              <Checkbox
                label="🧪 Marcar como posición Ficticia (simulación / backtesting)"
                checked={esReplayFicticio ? true : ficticia}
                disabled={esReplayFicticio}
                onChange={(e) => setFicticia(e.currentTarget.checked)}
                mt="md"
              />
            </Group>

            {bloquearRadarReplay ? (
              <Alert color="violet" variant="light" py={6}>
                ⏪ Modo Replay sin backtesting: el alta <b>Desde señal / radar</b> está bloqueada para evitar abrir
                posiciones reales con precios históricos. Activa <b>🧪 Operaciones ficticias</b> en Ajustes → Modo Replay si
                quieres practicar.
              </Alert>
            ) : null}

            {ficticia ? (
              <Alert color="violet" variant="light" py={6}>
                🧪 La posición se guardará marcada como <b>Ficticia</b> (no afecta tu límite diario real ni envía notificaciones ntfy).
              </Alert>
            ) : null}

            <Group gap="xl" wrap="wrap">
              <Radio.Group
                label="Definir tamaño por:"
                value={modoTamano}
                onChange={(v) => {
                  const nuevo = v === 'Monto ($)' ? 'Monto ($)' : 'Acciones';
                  if (nuevo === 'Monto ($)' && modoTamano === 'Acciones') {
                    setMontoUsd(Math.max(1, Number((cantidad * precioEntrada).toFixed(2))));
                  } else if (nuevo === 'Acciones' && modoTamano !== 'Acciones') {
                    // Se calcula aquí: la cuenta del servidor aún puede ser la del monto anterior.
                    const acc = accionesDeMonto(montoUsd, precioEntrada, gestionActiva && !paramsRiesgo?.permitir_fraccionadas);
                    if (acc > 0) setCantidad(acc);
                  }
                  setModoTamano(nuevo);
                }}
              >
                <Group mt={4} gap="md">
                  <Radio value="Acciones" label="Acciones" />
                  <Radio value="Monto ($)" label="Monto ($)" />
                </Group>
              </Radio.Group>

              {origen === 'manual' ? (
                <Radio.Group
                  label="Selección de ticker:"
                  value={modoTickerManual}
                  onChange={(v) => setModoTickerManual(v === 'cache' ? 'cache' : 'manual')}
                >
                  <Group mt={4} gap="md">
                    <Radio value="manual" label="Escribir manual" />
                    <Radio value="cache" label="Cargar desde caché" disabled={!tickersCache.length} />
                  </Group>
                </Radio.Group>
              ) : null}
            </Group>

            {origen === 'radar' ? (
              <Select
                label="Activo del radar:"
                data={tickersRadar.map((t) => ({ value: t.ticker, label: `${t.ticker} — ${t.veredicto}` }))}
                value={tickerRadar}
                onChange={(v) => v && cambiarTicker(v)}
                searchable
                allowDeselect={false}
                size="xs"
              />
            ) : null}
            {planFallido && origen === 'radar' ? (
              <Alert color="orange" variant="light" py={6}>
                <Group gap="sm">
                  <Text size="xs">⚠️ No se pudieron cargar los datos de {tickerRadar}.</Text>
                  <Button size="compact-xs" variant="light" onClick={() => setIntento((n) => n + 1)}>
                    Reintentar
                  </Button>
                </Group>
              </Alert>
            ) : null}

            <SimpleGrid cols={{ base: 2, md: 5 }} spacing="xs">
              {origen === 'manual' ? (
                modoTickerManual === 'cache' && tickersCache.length ? (
                  <Select
                    label="Ticker (desde caché)"
                    data={tickersCache}
                    value={tickerManual || tickersCache[0]}
                    onChange={(v) => {
                      setExito(null);
                      setTickerManual(v ?? '');
                    }}
                    searchable
                    size="xs"
                  />
                ) : (
                  <TextInput
                    label="Ticker"
                    placeholder="Ej: NVDA, PLTR"
                    value={tickerManual}
                    onChange={(e) => {
                      setExito(null);
                      setTickerManual(e.currentTarget.value.toUpperCase());
                    }}
                    size="xs"
                  />
                )
              ) : null}

              <Select
                label="Dirección"
                data={['LONG', 'SHORT']}
                value={direccion}
                onChange={(v) => {
                  if (v === 'LONG' || v === 'SHORT') cambiarDireccion(v);
                }}
                allowDeselect={false}
                size="xs"
              />

              <NumberInput
                label="Precio entrada ($)"
                min={0.01}
                step={0.05}
                decimalScale={2}
                value={precioEntradaCampo}
                onChange={(v) => escribir('precio', v, setPrecioEntrada)}
                size="xs"
              />

              {modoTamano === 'Monto ($)' ? (
                <NumberInput
                  label="Inversión ($)"
                  min={1}
                  step={50}
                  decimalScale={2}
                  value={montoUsdCampo}
                  onChange={(v) => escribir('tamano', v, setMontoUsd)}
                  size="xs"
                />
              ) : (
                <NumberInput
                  label="Cantidad"
                  min={0.0001}
                  step={1}
                  decimalScale={4}
                  value={cantidadCampo}
                  onChange={(v) => escribir('tamano', v, setCantidad)}
                  size="xs"
                />
              )}

              <NumberInput
                label="SL ($ · 0=sin SL)"
                min={0}
                step={0.05}
                decimalScale={2}
                value={slCampo}
                onChange={(v) => escribir('sl', v, setSl)}
                size="xs"
              />
              <NumberInput
                label="TP ($ · 0=sin TP)"
                min={0}
                step={0.05}
                decimalScale={2}
                value={tpCampo}
                onChange={(v) => escribir('tp', v, setTp)}
                size="xs"
              />
            </SimpleGrid>

            <PlanEntradaLinea plan={planVigente} cantidad={qtyEfectiva} onUsar={usarParteOTodo} contra={contra ? { ticker: tickerActivo, senal: contra } : null} />

            {modoTamano === 'Monto ($)' && calcMonto?.caption ? (
              <Text size="xs" c="dimmed">
                {calcMonto.caption}
              </Text>
            ) : null}
            {modoTamano === 'Monto ($)' && calcMonto?.error ? (
              <Alert color="red" variant="light" py={6}>
                ⚠️ {calcMonto.error}
              </Alert>
            ) : null}

            {origen === 'manual' ? (
              <SimpleGrid cols={{ base: 2, md: 4 }} spacing="xs">
                <TextInput
                  type="date"
                  label="Fecha entrada (NY)"
                  value={fechaNy}
                  max={horarioMercado?.ultimo_dia_habil}
                  onChange={(e) => {
                    momentoTocadoRef.current = true;
                    setFechaNy(e.currentTarget.value);
                  }}
                  size="xs"
                />
                <TextInput
                  type="time"
                  label="Hora entrada (NY)"
                  value={horaNy}
                  onChange={(e) => {
                    momentoTocadoRef.current = true;
                    setHoraNy(e.currentTarget.value);
                  }}
                  size="xs"
                />
                <Select
                  label="Marco"
                  data={marcosCondicion.filter((m) => marcoEn(portafolio, m) === m)}
                  value={marcoEfectivo}
                  onChange={(v) => v && setMarco(v)}
                  allowDeselect={false}
                  size="xs"
                />
                <Select
                  label="Setup"
                  data={SETUPS_MANUALES}
                  value={setup}
                  onChange={(v) => v && setSetup(v)}
                  allowDeselect={false}
                  size="xs"
                />
              </SimpleGrid>
            ) : null}

            <TextInput
              label="Nota (opcional)"
              placeholder="Ej: Pullback limpio a VWAP con RVOL alto"
              value={nota}
              onChange={(e) => setNota(e.currentTarget.value)}
              size="xs"
            />

            {eligePortafolio ? (
              <SelectorPortafolio
                portafolios={portafolios}
                ticker={tickerActivo}
                direccion={direccion}
                valor={portafolio?.id ?? ''}
                marco={marco}
                precio={precioEntrada}
                cantidad={qtyEfectiva}
                onChange={setPortafolioId}
              />
            ) : null}

            {/* Detección de posición abierta existente en el mismo ticker */}
            {existentesMismoTicker.length > 0 ? (
              <Stack gap={6}>
                <Alert color="blue" variant="light" py={6}>
                  📌 Ya tienes <b>{existentesMismoTicker.length}</b> posición(es){ficticia ? ' ficticia(s)' : ''} abierta(s) en <b>{tickerActivo}</b>.
                </Alert>
                {mismaDireccion.length > 0 ? (
                  <Radio.Group
                    label={`¿Cómo registrar esta entrada en ${tickerActivo} (${direccion})?`}
                    value={modoExistente}
                    onChange={(v) => elegirExistente(v === 'promediar' ? 'promediar' : 'separada', posProm?.id ?? '')}
                  >
                    <Group mt={4} gap="md">
                      <Radio value="separada" label="Añadir como posición separada" />
                      <Radio value="promediar" label="➕ Promediar con posición abierta" />
                    </Group>
                  </Radio.Group>
                ) : null}
                {esPromediar && mismaDireccion.length > 1 ? (
                  <Select
                    label="Posición abierta a promediar:"
                    data={mismaDireccion.map((a) => ({ value: a.id, label: a.etiqueta_selector }))}
                    value={promediarId}
                    onChange={(v) => v && elegirExistente('promediar', v)}
                    allowDeselect={false}
                    size="xs"
                  />
                ) : null}
                {esPromediar && posProm ? (
                  <Text size="xs" c="dimmed">
                    📊 <b>Promediar</b>: {fmtQty(posProm.cantidad)} @ {fmtPrecio(posProm.precio_entrada)} + {fmtQty(qtyEfectiva)} @{' '}
                    {fmtPrecio(precioEntrada)} → <b>{fmtQty(qtyPromTotal)} acc · Precio promedio: {fmtPrecio(pxProm)}</b> (conserva SL, TP y
                    condiciones de la posición elegida)
                  </Text>
                ) : null}
              </Stack>
            ) : null}

            {paramsRiesgo?.gestion_riesgo_activa ? (
              <Text size="xs" c={superaCapital && !forzarRiesgo ? 'red' : 'dimmed'}>
                💵 Inversión{esPromediar ? ' extra' : ''}: <b>{fmtPrecio(precioEntrada * qtyEfectiva)}</b> ·{' '}
                {ficticia ? 'Disponible (ficticio)' : 'Disponible'}: <b>{fmtPrecio(capDisp)}</b> · Tope/op (
                {Math.round(paramsRiesgo.exposicion_max_pct)}%): <b>{fmtPrecio(topeOp)}</b>
                {superaCapital && !forzarRiesgo ? ' · No te alcanza el capital disponible' : ''}
              </Text>
            ) : null}

            <Checkbox
              size="xs"
              label="Forzar registro superando límites de Gestión de Riesgo / Capital (orden ya ejecutada en bróker)"
              checked={forzarRiesgo}
              onChange={(e) => setForzarRiesgo(e.currentTarget.checked)}
            />

            {requiereFueraMercado ? (
              <Stack gap={6}>
                <Alert color="orange" variant="light" py={6}>
                  🕒{' '}
                  {origen === 'manual'
                    ? `La fecha/hora elegida (${fechaNy} ${horaNy} NY) ${manualFueraHorario}.`
                    : horarioMercado?.motivo}
                </Alert>
                <Checkbox
                  size="xs"
                  label="🕒 Habilitar operación fuera de mercado"
                  checked={fueraMercado}
                  onChange={(e) => setFueraMercado(e.currentTarget.checked)}
                />
              </Stack>
            ) : null}

            {limiteDiarioAlcanzado ? (
              <Stack gap={6}>
                <Alert color="red" variant="light" py={6}>
                  🛑 Límite diario alcanzado: {(limiteDiario?.motivos ?? []).join(' · ')}.
                </Alert>
                <Checkbox
                  size="xs"
                  label="Confirmo abrir/promediar pese a haber alcanzado el límite diario"
                  checked={forzarLimiteDiario}
                  onChange={(e) => setForzarLimiteDiario(e.currentTarget.checked)}
                />
              </Stack>
            ) : null}

            {!esPromediar ? (
              <EditorCondicionesCierre
                valor={condiciones}
                onChange={(nuevo) => {
                  condTocadasRef.current = true;
                  setCondiciones(nuevo);
                  publicarCondicionesVivas(nuevo);
                }}
                direccion={direccion}
                desaceleracionActiva={paramsRiesgo?.desaceleracion_activa ?? true}
              />
            ) : null}
            {!esPromediar ? (
              <PlantillaCierre
                modo="alta"
                condiciones={condiciones}
                plantilla={condDefault}
                hayErrores={erroresCond.length > 0}
                onGuardada={(m) => {
                  condTocadasRef.current = false;
                  onExito(m);
                }}
              />
            ) : null}

            {errorRegistro ? (
              <Alert color="red" variant="light" py={6} withCloseButton onClose={() => setErrorRegistro(null)}>
                {errorRegistro}
              </Alert>
            ) : null}
            {exito ? (
              <Alert color="green" variant="light" py={6} title={exito.titulo} withCloseButton closeButtonLabel="Cerrar" onClose={() => setExito(null)}>
                <Text size="sm">{exito.mensaje}</Text>
                {exito.datos ? <Text size="sm">{exito.datos}</Text> : null}
              </Alert>
            ) : null}
            <Button loading={enviando} disabled={botonDeshabilitado} onClick={() => void enviar()}>
              {labelBoton}
            </Button>
          </Stack>
        </Accordion.Panel>
      </Accordion.Item>
    </Accordion>
  );
}
