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
import { simboloYahoo } from '../util/pares';
import { useDebouncedValue } from '@mantine/hooks';
import { calcularTamanoDesdeMonto, obtenerPlanRadar, registrarPosicion } from '../api/cliente';
import { CampoApalancamiento } from './CampoApalancamiento';
import type {
  CalculoTamanoResponse,
  CondicionesCierre,
  DetallePosAbierta,
  HorarioMercadoPos,
  LimiteDiarioPos,
  OrdenLeida,
  ParamsRiesgoPos,
  PlanEntradaRadar,
  PlanRadarResponse,
  PortafolioElegible,
} from '../api/tipos';
import { EditorCondicionesCierre } from './EditorCondicionesCierre';
import { PlanEntradaLinea } from './PlanEntradaLinea';
import { nivelesMal, seguirAlPrecio, textoNiveles } from './niveles';
import { accionesDeMonto, ajustarPlanEntrada, esEntradaDeAhora, senalEnContra, accionesDeParte } from './planEntrada';
import { NotaRiesgoParte } from './NotaRiesgoParte';
import { PlantillaCierre } from './PlantillaCierre';
import { limpiarCondicionesVivas, publicarCondicionesVivas } from './condicionesVivas';
import { LectorOrden, type DecisionesOrden } from './LectorOrden';
import { camposDeOrden } from './ordenImagen';
import { SelectorPortafolio } from './SelectorPortafolio';
import { CampoComision } from './CampoComision';
import { comisionEnviada } from './comision';
import { marcoEn, noCabeEn, portafoliosCon } from './portafolioElegible';
import {
  CONDICIONES_CIERRE_DEFECTO,
  MARCOS_CONDICION,
  SETUPS_MANUALES,
  fmtCuantas,
  fmtPrecio,
  fmtQty,
  validarCondicionesCierre,
} from './formato';
import { CampoCantidad } from '../util/CampoCantidad';
import { ahoraNy, apalancamientoPorDefecto, campoPrecio, clasePar, cuandoPara, enDolares, monedas, motivoCerrado, nombreTamano, ocupaUsd, parado, redondearCantidad, redondearPrecio } from '../util/pares';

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
  enPopUp = false,
  onExito,
  onRegistrada,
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
  /** Dentro de un pop-up: solo el formulario, siempre abierto (sin su desplegable). */
  enPopUp?: boolean;
  onExito: (mensaje: string) => void;
  /** En el pop-up: al registrarla, quien lo abrió enseña el aviso (y cierra el pop-up) en vez de enseñarlo aquí. */
  onRegistrada?: (exito: { titulo: string; mensaje: string; datos: string }) => void;
  onError: (mensaje: string) => void;
}) {
  const esReplayFicticio = Boolean(modoReplay && replayOperacionesFicticias);
  const bloquearRadarReplay = Boolean(modoReplay && !replayOperacionesFicticias);
  const [ficticia, setFicticia] = useState(esReplayFicticio);
  const [origen, setOrigen] = useState<'radar' | 'manual'>(
    !bloquearRadarReplay && tickersRadar.length ? 'radar' : 'manual',
  );
  // 📷 «Desde una imagen»: la registra `LectorOrden`, sin formulario.
  const [deImagen, setConImagen] = useState(false);
  const conImagen = deImagen && !modoReplay;
  const [lector, setLector] = useState(0);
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
  // El Stop y el objetivo del último plan y el precio del que salen: si escribes otro precio, los que no tocaste lo siguen.
  const nivelesPlanRef = useRef<{ sl: number; tp: number; precio: number } | null>(null);
  const [cantidadCampo, setCantidad] = useState<number | string>(10);
  const cantidad = Number(cantidadCampo) || 0;
  const [montoUsdCampo, setMontoUsd] = useState<number | string>(1000);
  const montoUsd = Number(montoUsdCampo) || 0;
  const [slCampo, setSl] = useState<number | string>(0);
  const sl = Number(slCampo) || 0;
  const [tpCampo, setTp] = useState<number | string>(0);
  const tp = Number(tpCampo) || 0;
  // Al promediar: el Stop y el objetivo que escribiste (null: siguen a los de la posición).
  const [slProm, setSlProm] = useState<number | string | null>(null);
  const [tpProm, setTpProm] = useState<number | string | null>(null);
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
  const [comisionCampo, setComision] = useState<number | string>(0);
  const [fueraMercado, setFueraMercado] = useState(false);
  const [forzarLimiteDiario, setForzarLimiteDiario] = useState(false);

  // Motivo del último rechazo, junto al botón (el aviso de arriba de la página queda fuera de la vista).
  const [errorRegistro, setErrorRegistro] = useState<string | null>(null);
  /** Lo último que se registró, también junto al botón. */
  const [exito, setExito] = useState<{ titulo: string; mensaje: string; datos: string } | null>(null);
  const [avisoPlantilla, setAvisoPlantilla] = useState<string | null>(null);
  const [planEntrada, setPlanEntrada] = useState<{ ticker: string; direccion: string; plan: PlanEntradaRadar } | null>(null);
  const [senal, setSenal] = useState<{ ticker: string; veredicto: string; porPartes: boolean } | null>(null);
  const [calcMonto, setCalcMonto] = useState<CalculoTamanoResponse | null>(null);
  const [enviando, setEnviando] = useState(false);
  const [abiertoDesplegable, setAbierto] = useState(defaultAbierto);
  const abierto = enPopUp || abiertoDesplegable;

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
  const tickerActivo = origen === 'radar' ? tickerRadar.trim().toUpperCase() : simboloYahoo(tickerManual);
  const par = clasePar(tickerActivo);
  const apalancamiento = paramsRiesgo?.apalancamiento_divisas;
  const cambio = paramsRiesgo?.cambios_usd?.[monedas(tickerActivo)[1]];
  // ⚖️ El de esta orden: el elegido (hasta cambiar de activo) o, si no, ×1 (en divisas, el de Ajustes).
  const [apalElegido, setApalElegido] = useState<{ ticker: string; valor: number } | null>(null);
  const apalOrden = apalElegido?.ticker === tickerActivo ? apalElegido.valor : apalancamientoPorDefecto(tickerActivo, apalancamiento);
  /** Los dólares de tu capital que ocupa esa cantidad (con apalancamiento, el margen). */
  const ocupa = (precio: number, cant: number) => ocupaUsd(tickerActivo, precio, cant, apalancamiento, cambio, apalOrden);
  /** Entrada manual sin datos del Radar: los valores de partida, salvo en lo que ya hayas escrito. */
  const ponerIniciales = () => {
    const tocados = tocadosRef.current;
    if (!tocados.has('precio')) setPrecioEntrada(par ? '' : 100);
    if (!tocados.has('tamano')) {
      setCantidad(par ? '' : 10);
      setMontoUsd(1000);
    }
    if (!tocados.has('sl')) setSl(0);
    if (!tocados.has('tp')) setTp(0);
    nivelesPlanRef.current = null;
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
    nivelesPlanRef.current = null;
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

  /** No sigue el horario de la bolsa y su mercado está abierto: la entrada es de ahora. Cerrado, vale la última sesión. */
  const abiertoAhora = par !== '' && !modoReplay && !motivoCerrado(tickerActivo, '', horarioMercado ?? undefined);
  useEffect(() => {
    if (momentoTocadoRef.current) return; // Con el formulario abierto siguen a la última vela hasta que las cambies.
    if (abiertoAhora) {
      // Las criptos y las divisas no esperan a que abra la bolsa: la entrada es de ahora.
      const [dia, hora] = ahoraNy();
      setFechaNy(dia);
      setHoraNy(hora);
      return;
    }
    if (horarioMercado?.fecha_default) setFechaNy(horarioMercado.fecha_default);
    if (horarioMercado?.hora_default) setHoraNy(horarioMercado.hora_default);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [origen, horarioMercado?.fecha_default, horarioMercado?.hora_default, par, abiertoAhora, par ? version : 0]);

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
    setMontoUsd(acc > 0 ? Math.max(par ? 0.01 : 1, Math.ceil(Number((ocupa(precio, acc) * 100).toFixed(4))) / 100) : '');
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
  // A mano también valen los datos del Radar si el activo está en él, en su marco, y la entrada es de ahora: la señal de
  // hoy no es la que había cuando compraste hace días.
  const conSenal =
    origen === 'radar'
      ? tickerRadar !== ''
      : !bloquearRadarReplay &&
        tickersRadar.some((x) => x.ticker === tickerActivo) &&
        (!marcoGlobal || marco === marcoGlobal) &&
        esEntradaDeAhora(fechaNy, horaNy, abiertoAhora && horarioMercado ? { ...horarioMercado, fecha_default: ahoraNy()[0], hora_default: ahoraNy()[1] } : horarioMercado, marco);
  // Con una pausa, para no avisar a cada letra. Sin ningún activo en la lista no se sabe (aún no hay datos).
  const [tickerEscrito] = useDebouncedValue(tickerActivo, 500);
  const fueraDelRadar =
    origen === 'manual' &&
    tickerActivo !== '' &&
    tickerEscrito === tickerActivo &&
    tickersRadar.length > 0 &&
    !tickersRadar.some((x) => x.ticker === tickerActivo);
  // La dirección de una entrada manual la pones tú: la señal no la cambia.
  const dirPedida = origen === 'manual' ? direccion : dirElegida;
  const clave = [origen, tickerActivo, dirPedida, ficticia, marcoGlobal, gestionActiva, replayTsIso, apalOrden].join('|');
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
    const alCampo = (v: number, minimo = 0) => (par ? redondearPrecio(v, tickerActivo) : Math.max(minimo, Number(v.toFixed(2))));
    setClaveFallida('');
    // Con algo ya escrito, una recarga no cambia la dirección aunque la señal se dé la vuelta: sería otra operación.
    const aMedias = claveCargada === clave && (tocadosRef.current.size > 0 || modoExistente === 'promediar');
    obtenerPlanRadar(tickerActivo, dirPedida ?? (aMedias ? direccion : undefined), ficticia, ctrl.signal, apalOrden)
      .then((res) => {
        if (ctrl.signal.aborted) return;
        const p = res.plan;
        setDireccion(p.direccion);
        const porPartes = res.entrada_por_partes !== false;
        setSenal({ ticker: tickerActivo, veredicto: p.veredicto, porPartes });
        const tocados = tocadosRef.current;
        // Con algo escrito, el plan y sus acciones se quedan como los viste: otro reparto no cuadraría con lo tuyo. Solo
        // desaparece mientras la señal no vaya a favor, o cambia si enciendes o apagas «Entrar por partes».
        const mismoModo = (ultimoPlanRef.current?.entrada_por_partes !== false) === porPartes;
        const quieto = claveCargada === clave && tocados.size > 0 && mismoModo;
        if (!quieto) ultimoPlanRef.current = res;
        const pe = res.plan_entrada ? ultimoPlanRef.current?.plan_entrada : null;
        setPlanEntrada(pe ? { ticker: tickerActivo, direccion: p.direccion, plan: pe } : null);
        if (!tocados.has('precio')) setPrecioEntrada(alCampo(p.precio_entrada, 0.01));
        if (!quieto && !tocados.has('tamano')) aplicarTamano(res);
        nivelesPlanRef.current = { sl: p.sl, tp: p.tp, precio: p.precio_entrada };
        // Con tu precio escrito, el Stop y el objetivo propuestos se mueven a él (al promediar, son los de la posición).
        const px = tocados.has('precio') && precioRef.current > 0 && modoExistente !== 'promediar' ? precioRef.current : p.precio_entrada;
        if (!tocados.has('sl')) setSl(alCampo(seguirAlPrecio(p.sl, p.precio_entrada, px)));
        if (!tocados.has('tp')) setTp(alCampo(seguirAlPrecio(p.tp, p.precio_entrada, px)));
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
      calcularTamanoDesdeMonto(montoUsd, precioEntrada, tickerActivo, ctrl.signal, apalOrden)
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
  }, [modoTamano, montoUsd, precioEntrada, tickerActivo, apalOrden]);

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
  const qtyPromTotal = esPromediar && posProm ? redondearCantidad(posProm.cantidad + qtyEfectiva, tickerActivo) : qtyEfectiva;
  const pxProm =
    esPromediar && posProm && qtyPromTotal > 0
      ? Number(((posProm.cantidad * posProm.precio_entrada + qtyEfectiva * precioEntrada) / qtyPromTotal).toFixed(par ? 12 : 4))
      : precioEntrada;
  // Al promediar, el Stop y el objetivo parten de los de la posición y se mueven lo mismo que su precio medio (con lo que
  // escribas en precio y cantidad), mientras no los cambies tú; al registrar pasan a ser los de la posición.
  const nivelProm = (nivel: number | null | undefined) =>
    posProm && nivel && nivel > 0 ? Number(redondearPrecio(seguirAlPrecio(nivel, posProm.precio_entrada, pxProm), tickerActivo)) : 0;
  const slEf = esPromediar ? (slProm !== null ? Number(slProm) || 0 : nivelProm(posProm?.sl)) : sl;
  const tpEf = esPromediar ? (tpProm !== null ? Number(tpProm) || 0 : nivelProm(posProm?.tp)) : tp;
  const cambiaNiveles = Boolean(esPromediar && posProm && (Math.abs(slEf - (Number(posProm.sl) || 0)) > 1e-9 || Math.abs(tpEf - (Number(posProm.tp) || 0)) > 1e-9));

  // Solo con datos del Radar y en la misma dirección de la señal. Al promediar, las acciones se suman a la parte que le
  // falte a la posición; si ya no espera ninguna, esta es una operación nueva y sus partes se añaden a su plan.
  const nuevaOperacion = !esPromediar || !posProm?.plan?.siguiente;
  const planVigente =
    gestionActiva && conSenal && nuevaOperacion && planEntrada?.ticker === tickerActivo && planEntrada.direccion === direccion
      ? ajustarPlanEntrada(planEntrada.plan, precioEntrada, slEf, direccion === 'LONG', tickerActivo)
      : null;
  const contra =
    gestionActiva && conSenal && nuevaOperacion && senal?.ticker === tickerActivo && senal.porPartes ? senalEnContra(senal.veredicto, direccion) : null;
  /** Al promediar en una entrada por partes a medias se propone lo que le falta, no otra vez la parte 1. */
  const elegirExistente = (modo: 'separada' | 'promediar', id: string) => {
    setModoExistente(modo);
    setSlProm(null);
    setTpProm(null);
    if (id) setPromediarId(id);
    const falta = modo === 'promediar' ? mismaDireccion.find((a) => a.id === id)?.plan?.siguiente : null;
    if (falta) {
      tocadosRef.current.add('tamano');
      usarAcciones(accionesDeParte(falta), precioEntrada);
    } else if (modo === 'separada' && conSenal && ultimoPlanRef.current) {
      tocadosRef.current.delete('tamano');
      aplicarTamano(ultimoPlanRef.current);
    }
  };
  // 💾 Al promediar, el portafolio es el de esa posición; las ficticias no son de ninguno. Si cambias a un activo que no lleva
  // el elegido, deja de contar.
  // ⚖️ Una operación apalancada no puede ser de un portafolio guardado (son sin apalancar).
  const eligePortafolio = !esPromediar && !ficticia && apalOrden <= 1;
  const portafolio = eligePortafolio ? portafoliosCon(portafolios, tickerActivo, direccion).find((p) => p.id === portafolioId) : undefined;
  const marcoEfectivo = marcoEn(portafolio, marco);
  const erroresCond = esPromediar ? [] : validarCondicionesCierre(condiciones);
  const motivoAhora = motivoCerrado(tickerActivo, horarioMercado && !horarioMercado.en_horario_regular ? horarioMercado.motivo : '', horarioMercado ?? undefined);
  const fueraHorarioActual = par && !modoReplay ? motivoAhora !== '' : Boolean(horarioMercado && !horarioMercado.en_horario_regular);
  // Motivo por el que esa fecha y hora no son de bolsa abierta (también festivos y cierres tempranos), o '' si lo son.
  const manualFueraHorario = useMemo(() => {
    if (origen !== 'manual' || !fechaNy || !horaNy) return '';
    const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(fechaNy);
    const h = /^(\d{2}):(\d{2})/.exec(horaNy);
    if (!m || !h) return '';
    if (par) return parado(tickerActivo, fechaNy, horaNy, horarioMercado ?? undefined) ? `está fuera de horario: ${cuandoPara(tickerActivo)}` : '';
    const dia = new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3]))).getUTCDay();
    if (horarioMercado?.festivos?.includes(fechaNy)) return 'es festivo: ese día la bolsa no abre';
    const cierre = horarioMercado?.cierres?.[fechaNy] ?? '16:00';
    const [hc, mc] = cierre.split(':').map(Number);
    const mins = Number(h[1]) * 60 + Number(h[2]);
    if (dia !== 0 && dia !== 6 && mins >= 9 * 60 + 30 && mins <= hc * 60 + mc) return '';
    return cierre === '16:00'
      ? 'está fuera del horario regular (L–V 09:30–16:00 NY)'
      : `está fuera de horario: ese día la bolsa cerró antes (09:30–${cierre} NY)`;
  }, [origen, fechaNy, horaNy, horarioMercado, par, tickerActivo]);
  // Con la bolsa sin abrir, la fecha que viene puesta es la de la última sesión: que no pase por la de hoy.
  const hoyNy = horarioMercado?.hora_ny_txt.slice(0, 10) ?? '';
  const noEsHoy = hoyNy && fechaNy !== hoyNy && fechaNy === horarioMercado?.fecha_default;
  const hoyNoAbre = horarioMercado?.es_fin_de_semana || horarioMercado?.festivos?.includes(hoyNy);
  const avisoFecha = noEsHoy && !(par && !motivoAhora) ? par ? `${par === 'divisa' ? 'Las divisas están paradas' : 'Este mercado está cerrado'}: es la última sesión.` : `${hoyNoAbre ? 'Hoy la bolsa está cerrada' : 'La bolsa aún no ha abierto'}: es la última sesión.` : undefined;
  const requiereFueraMercado = origen === 'radar' ? fueraHorarioActual : manualFueraHorario !== '';
  const limiteDiarioAlcanzado = Boolean(!(esReplayFicticio ? true : ficticia) && limiteDiario?.alcanzado);
  const capDisp = ficticia
    ? (paramsRiesgo?.capital_disponible_ficticia ?? paramsRiesgo?.capital ?? 25000)
    : (paramsRiesgo?.capital_disponible_real ?? paramsRiesgo?.capital ?? 25000);
  const topeOp = paramsRiesgo ? paramsRiesgo.capital * (paramsRiesgo.exposicion_max_pct / 100) : 12500;

  const noCabe = noCabeEn(portafolio, ocupa(precioEntrada, qtyEfectiva));
  const superaCapital = ocupa(precioEntrada, qtyEfectiva) > capDisp + 0.01;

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
    const plan = nivelesPlanRef.current;
    const px = Number(valor) || 0;
    if (campo === 'precio' && plan && px > 0 && !esPromediar) {
      const alPrecio = (v: number) => (par ? redondearPrecio(v, tickerActivo) : Number(v.toFixed(2)));
      if (!tocadosRef.current.has('sl') && plan.sl > 0) setSl(alPrecio(seguirAlPrecio(plan.sl, plan.precio, px)));
      if (!tocadosRef.current.has('tp') && plan.tp > 0) setTp(alPrecio(seguirAlPrecio(plan.tp, plan.precio, px)));
    }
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
        sl: slEf > 0 ? slEf : null,
        tp: tpEf > 0 ? tpEf : null,
        cambia_niveles: cambiaNiveles,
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
        // Al promediar manda el de la posición.
        apalancamiento: esPromediar ? null : apalOrden,
        ignorar_limites_riesgo: forzarRiesgo,
        comision: comisionEnviada(comisionCampo),
        permitir_fuera_mercado: fueraMercado,
        permitir_duplicado: existentesMismoTicker.length > 0 && !esPromediar,
        // Como Streamlit: un ticker escrito a mano se comprueba en el mercado antes de registrarlo.
        validar_ticker_mercado: origen === 'manual',
      });
      const pos = r.posicion as { cantidad: number; precio_entrada: number; marco: string; entrada_ts?: string } | undefined;
      const primeraParte = planVigente && planVigente.partes > 1 && qtyEfectiva <= planVigente.tramos[0].acciones + 1e-6;
      const hecho = {
        titulo: esPromediar ? '✅ Acciones añadidas a tu posición' : '✅ Posición registrada',
        mensaje: r.mensaje,
        datos: pos
          ? [
              `${par === 'divisa' ? 'Retiene de tu capital' : 'Inversión'}${esPromediar ? ' total' : ''}: ${fmtPrecio(ocupa(pos.precio_entrada, pos.cantidad))}`,
              `Marco: ${pos.marco}`,
              pos.entrada_ts ? `Entrada: ${pos.entrada_ts.slice(0, 16).replace('T', ' ')} NY` : '',
              primeraParte ? `🪜 Parte 1 de ${planVigente.partes}` : '',
            ]
              .filter(Boolean)
              .join(' · ')
          : '',
      };
      if (!onRegistrada) setExito(hecho);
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
      if (onRegistrada) onRegistrada(hecho);
      else onExito(''); // El aviso ya sale aquí, junto al botón.
    } catch (e) {
      const motivo = e instanceof Error ? e.message : 'No se pudo registrar la posición.';
      setErrorRegistro(motivo);
      // En el pop-up el error ya sale en él, junto al botón: no se repite en la pestaña.
      if (!enPopUp) onError(motivo);
    } finally {
      setEnviando(false);
    }
  };

  /** 📷 Desde la imagen: la posición tal como sale en la orden, sin Stop ni objetivo si no los trae. Falla si la app no la admite. */
  const registrarOrden = async (o: OrdenLeida, [dia, hora]: [string, string], d: DecisionesOrden) => {
    const c = camposDeOrden(o);
    const r = await registrarPosicion({
      origen: 'manual',
      ticker: c.ticker,
      direccion: c.direccion,
      precio_entrada: c.precio ?? 0,
      cantidad: c.cantidad,
      sl: c.sl,
      tp: c.tp,
      marco,
      setup: '-',
      entrada_ts: `${dia}T${hora}:00`,
      nota: '',
      ficticia,
      condiciones_cierre: d.promediar ? null : { ...(d.condiciones ?? condiciones), marco_eval: '' },
      promediar_pos_id: d.promediar?.id ?? null,
      parte_plan: d.promediar?.plan?.siguiente?.parte ?? null,
      tenia: d.promediar?.cantidad ?? null,
      apalancamiento: d.promediar ? null : (d.apalancamiento ?? apalancamientoPorDefecto(c.ticker, apalancamiento)),
      comision: c.comision,
      ignorar_limites_riesgo: d.forzarRiesgo,
      permitir_fuera_mercado: d.fueraMercado,
      permitir_duplicado: d.separada,
      validar_ticker_mercado: true,
    });
    const hecho = {
      titulo: d.promediar ? '✅ Acciones añadidas a tu posición' : '✅ Posición registrada desde la imagen',
      mensaje: r.mensaje,
      datos: [
        d.promediar ? '' : `Marco: ${marco}`,
        `Entrada: ${dia} ${hora} NY`,
        c.comision ? `Comisión: ${fmtPrecio(c.comision)}` : '',
        d.apalancamiento && d.apalancamiento > 1 ? `Apalancamiento: ×${d.apalancamiento}` : '',
        d.condiciones?.activa ? '⚡ Con cierre por condiciones' : '',
        c.sl || d.promediar?.sl ? '' : '⚠️ Sin Stop: ponlo pulsando su fila',
      ]
        .filter(Boolean)
        .join(' · '),
    };
    setLector((n) => n + 1);
    if (onRegistrada) onRegistrada(hecho);
    else {
      setExito(hecho);
      onExito('');
    }
  };

  // Al promediar, el objetivo se mide con el precio medio que quedará, y el Stop puede estar ya en ganancias.
  const niveles = nivelesMal({ venta: direccion === 'SHORT', entrada: esPromediar && pxProm > 0 ? pxProm : precioEntrada, sl: slEf, tp: tpEf, apertura: !esPromediar, ticker: tickerActivo });
  const botonDeshabilitado =
    Boolean(niveles.sl || niveles.tp) ||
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
      ? `🧪 Promediar FICTICIA en ${tickerActivo} (+${fmtCuantas(qtyEfectiva, tickerActivo)} → prom. ${fmtPrecio(pxProm, tickerActivo)})`
      : `➕ Promediar en ${tickerActivo} (+${fmtCuantas(qtyEfectiva, tickerActivo)} → prom. ${fmtPrecio(pxProm, tickerActivo)})`
    : origen === 'radar'
      ? ficticia
        ? `🧪 Abrir posición FICTICIA en ${tickerActivo} (${direccion})`
        : `📌 Abrir posición en ${tickerActivo} (${direccion})`
      : ficticia
        ? '🧪 Registrar posición manual FICTICIA'
        : '📌 Registrar posición manual';

  const formulario = (
    <Stack gap="sm">
      <Group justify="space-between" wrap="wrap" gap="sm">
        <Radio.Group
          label="Origen de la entrada:"
          value={conImagen ? 'imagen' : origen}
          onChange={(v) => {
            setConImagen(v === 'imagen');
            cambiarOrigen(v === 'radar' ? 'radar' : 'manual');
          }}
        >
          <Group mt={4} gap="md">
            <Radio value="radar" label="Desde señal / radar" disabled={bloquearRadarReplay || !tickersRadar.length} />
            <Radio value="manual" label="Entrada manual (ticker y fecha/hora)" />
            <Radio value="imagen" label="📷 Desde una imagen de tu orden" disabled={modoReplay} />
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

      {conImagen ? (
        <>
          <LectorOrden
            key={lector}
            abiertas={abiertas}
            ficticia={ficticia}
            limiteDiario={limiteDiarioAlcanzado ? `${(limiteDiario?.motivos ?? []).join(' · ')}.` : ''}
            condiciones={condiciones}
            desaceleracionActiva={paramsRiesgo?.desaceleracion_activa ?? true}
            valorOrden={(o) => {
              const c = camposDeOrden(o);
              return ocupaUsd(c.ticker, c.precio ?? 0, c.cantidad ?? 0, undefined, paramsRiesgo?.cambios_usd?.[monedas(c.ticker)[1]], 1);
            }}
            onRegistrar={registrarOrden}
          />
          {exito ? (
            <Alert color="green" variant="light" py={6} title={exito.titulo}>
              <Text size="sm">{exito.mensaje}</Text>
              {exito.datos ? <Text size="sm">{exito.datos}</Text> : null}
            </Alert>
          ) : null}
        </>
      ) : (
        <>
      <Group gap="xl" wrap="wrap">
        <Radio.Group
          label="Definir tamaño por:"
          value={modoTamano}
          onChange={(v) => {
            const nuevo = v === 'Monto ($)' ? 'Monto ($)' : 'Acciones';
            if (nuevo === 'Monto ($)' && modoTamano === 'Acciones') {
              setMontoUsd(Math.max(1, Number(ocupa(precioEntrada, cantidad).toFixed(2))));
            } else if (nuevo === 'Acciones' && modoTamano !== 'Acciones') {
              // Se calcula aquí: la cuenta del servidor aún puede ser la del monto anterior.
              const acc = accionesDeMonto(montoUsd, precioEntrada, gestionActiva && !paramsRiesgo?.permitir_fraccionadas, tickerActivo, apalancamiento, cambio, apalOrden);
              if (acc > 0) setCantidad(acc);
            }
            setModoTamano(nuevo);
          }}
        >
          <Group mt={4} gap="md">
            <Radio value="Acciones" label={nombreTamano(tickerActivo)} />
            <Radio value="Monto ($)" label={par === 'divisa' || apalOrden > 1 ? 'Capital que retiene ($)' : 'Monto ($)'} />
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
              onBlur={() => setTickerManual(simboloYahoo(tickerManual))}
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
          label={enDolares(tickerActivo) ? 'Precio entrada ($)' : 'Precio entrada'}
          min={0.01}
          step={0.05}
          decimalScale={2}
          {...campoPrecio(tickerActivo, precioEntrada)}
          value={precioEntradaCampo}
          onChange={(v) => escribir('precio', v, setPrecioEntrada)}
          size="xs"
        />

        {modoTamano === 'Monto ($)' ? (
          <NumberInput
            label={par === 'divisa' || apalOrden > 1 ? 'Capital que retiene ($)' : 'Inversión ($)'}
            min={1}
            step={50}
            decimalScale={2}
            value={montoUsdCampo}
            onChange={(v) => escribir('tamano', v, setMontoUsd)}
            size="xs"
          />
        ) : (
          <CampoCantidad
            ticker={tickerActivo}
            label={par === 'divisa' ? 'Lotes' : 'Cantidad'}
            min={0.0001}
            step={1}
            decimalScale={4}
            value={cantidadCampo}
            onChange={(v) => escribir('tamano', v, setCantidad)}
            size="xs"
          />
        )}

        <NumberInput
          label={enDolares(tickerActivo) ? 'SL ($ · 0=sin SL)' : 'SL (0=sin SL)'}
          min={0}
          step={0.05}
          decimalScale={2}
          {...campoPrecio(tickerActivo, precioEntrada)}
          value={esPromediar ? (slProm ?? (slEf || '')) : slCampo}
          onChange={(v) => (esPromediar ? setSlProm(v) : escribir('sl', v, setSl))}
          title={esPromediar ? 'El de la posición, movido con su precio medio' : undefined}
          allowNegative={false}
          error={Boolean(niveles.sl)}
          size="xs"
        />
        <NumberInput
          label={enDolares(tickerActivo) ? 'TP ($ · 0=sin TP)' : 'TP (0=sin TP)'}
          min={0}
          step={0.05}
          decimalScale={2}
          {...campoPrecio(tickerActivo, precioEntrada)}
          value={esPromediar ? (tpProm ?? (tpEf || '')) : tpCampo}
          onChange={(v) => (esPromediar ? setTpProm(v) : escribir('tp', v, setTp))}
          title={esPromediar ? 'El de la posición, movido con su precio medio' : undefined}
          allowNegative={false}
          error={Boolean(niveles.tp)}
          size="xs"
        />
        {esPromediar ? null : (
          <CampoApalancamiento
            valor={apalOrden}
            onChange={(v) => setApalElegido({ ticker: tickerActivo, valor: v })}
            ticker={tickerActivo}
            precio={precioEntrada}
            sl={sl}
            direccion={direccion}
            valorUsd={ocupaUsd(tickerActivo, precioEntrada, qtyEfectiva, apalancamiento, cambio, 1)}
            bloqueado={portafolio ? 'Las posiciones de un portafolio guardado van sin apalancamiento.' : null}
            size="xs"
          />
        )}
        <CampoComision valor={comisionCampo} onChange={setComision} />
      </SimpleGrid>

      {niveles.sl || niveles.tp ? (
        <Text size="xs" c="orange" data-testid="niveles-mal">
          {textoNiveles(niveles)}
        </Text>
      ) : null}
      {fueraDelRadar ? (
        <Text size="xs" c="dimmed">
          📡 <b>{tickerActivo} no está en el Radar</b>: pon tú el precio, el Stop y el objetivo
        </Text>
      ) : null}
      <PlanEntradaLinea ticker={tickerActivo} plan={planVigente} cantidad={qtyEfectiva} onUsar={usarParteOTodo} contra={contra ? { ticker: tickerActivo, senal: contra } : null} dinero={modoTamano === 'Monto ($)' ? ocupa : undefined} sl={slEf} cambio={cambio} />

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
            description={avisoFecha}
            inputWrapperOrder={['label', 'input', 'description', 'error']}
            value={fechaNy}
            max={par && !modoReplay ? ahoraNy()[0] : horarioMercado?.ultimo_dia_habil}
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
          onChange={(id) => {
            setPortafolioId(id);
            // ⚖️ Un portafolio es sin apalancar.
            if (id) setApalElegido({ ticker: tickerActivo, valor: 1 });
          }}
        />
      ) : !esPromediar && !ficticia && apalOrden > 1 && portafoliosCon(portafolios, tickerActivo, direccion).length > 0 ? (
        <Text size="xs" c="dimmed">
          💾 Con apalancamiento no se enlaza a un portafolio guardado: los portafolios son sin apalancar.
        </Text>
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
              📊 <b>Promediar</b>: {fmtQty(posProm.cantidad, tickerActivo)} @ {fmtPrecio(posProm.precio_entrada, tickerActivo)} + {fmtQty(qtyEfectiva, tickerActivo)} @{' '}
              {fmtPrecio(precioEntrada, tickerActivo)} → <b>{fmtCuantas(qtyPromTotal, tickerActivo)} · Precio promedio: {fmtPrecio(pxProm, tickerActivo)}</b> (conserva las condiciones de la posición elegida; su Stop y su objetivo, movidos con su precio medio, pasan a ser los de arriba)
            </Text>
          ) : null}
          {esPromediar && posProm?.plan?.siguiente ? (
            <Text size="xs" c="orange.4">
              🪜 Esta compra contará como la <b>parte {posProm.plan.siguiente.parte}</b> de esa operación, la que le falta. Si es una operación nueva, regístrala
              aparte («Añadir como posición separada») para que conserve sus propias partes.
              {posProm.plan.siguiente.por_riesgo ? <NotaRiesgoParte sig={posProm.plan.siguiente} /> : null}
            </Text>
          ) : null}
        </Stack>
      ) : null}

      {paramsRiesgo?.gestion_riesgo_activa ? (
        <Text size="xs" c={superaCapital && !forzarRiesgo ? 'red' : 'dimmed'}>
          💵 {par === 'divisa' ? 'Retiene de tu capital' : 'Inversión'}{esPromediar ? ' extra' : ''}: <b>{fmtPrecio(ocupa(precioEntrada, qtyEfectiva))}</b> ·{' '}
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
              : par ? motivoAhora : horarioMercado?.motivo}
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
            // En el pop-up, el aviso sale en él (detrás no se vería) y la pestaña solo recarga.
            if (enPopUp) {
              setAvisoPlantilla(m);
              onExito('');
            } else onExito(m);
          }}
        />
      ) : null}
      {enPopUp && avisoPlantilla ? (
        <Alert color="green" variant="light" py={6} withCloseButton closeButtonLabel="Cerrar" onClose={() => setAvisoPlantilla(null)}>
          <Text size="sm">{avisoPlantilla}</Text>
        </Alert>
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
        </>
      )}
    </Stack>
  );
  if (enPopUp) return formulario;

  return (
    <Accordion variant="contained" value={abierto ? 'nueva' : null} onChange={(v) => setAbierto(v === 'nueva')}>
      {/* Del mismo gris abierta que cerrada. */}
      <Accordion.Item value="nueva" bg="var(--item-filled-color)">
        <Accordion.Control>➕ Registrar Nueva Posición</Accordion.Control>
        <Accordion.Panel>
          {formulario}
        </Accordion.Panel>
      </Accordion.Item>
    </Accordion>
  );
}
