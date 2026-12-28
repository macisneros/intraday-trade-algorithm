import { useEffect, useMemo, useRef, useState } from 'react';
import {
  Alert,
  Button,
  Checkbox,
  Group,
  NumberInput,
  SegmentedControl,
  Select,
  SimpleGrid,
  Stack,
  Text,
} from '@mantine/core';
import { ErrorApi, calcularTamanoDesdeMonto, obtenerPlanRadar, registrarPosicion } from '../api/cliente';
import type { FilaRadar, PlanEntradaRadar, PosicionBasico } from '../api/tipos';
import { avisarPosicionesCambiadas } from '../basico/recargaSenales';
import { accionesTexto } from '../basico/semaforo';
import { PlanEntradaLinea } from '../posiciones/PlanEntradaLinea';
import { nivelesMal, seguirAlPrecio, textoNiveles } from '../posiciones/niveles';
import { CampoComision } from '../posiciones/CampoComision';
import { comisionEnviada } from '../posiciones/comision';
import { accionesDeMonto, ajustarPlanEntrada, senalEnContra, accionesDeParte } from '../posiciones/planEntrada';
import { NotaRiesgoParte } from '../posiciones/NotaRiesgoParte';
import { CampoApalancamiento } from '../posiciones/CampoApalancamiento';
import { CampoCantidad } from '../util/CampoCantidad';
import { apalancamientoPorDefecto, campoPrecio, clasePar, enDolares, motivoCerrado, nombreTamano, ocupaUsd, redondearPrecio, textoPrecio } from '../util/pares';

interface Props {
  filas: FilaRadar[];
  gestionRiesgoActiva: boolean;
  permitirFraccionadas: boolean;
  capitalCuenta: number;
  exposicionMaxPct: number;
  capitalDisponible: number | null;
  enHorarioRegular: boolean;
  motivoHorario: string;
  limiteDiarioAlcanzado: boolean;
  limiteDiarioMotivos: string[];
  modoReplay?: boolean;
  replayOperacionesFicticias?: boolean;
  replayTsIso?: string;
  onRegistrada?: () => void;
  /** Activo elegido al abrir (modo básico: el de la tarjeta pulsada). */
  tickerInicial?: string;
  /** Modo avanzado: propone la parte 1 del plan de entrada y lo guarda en la posición. */
  conPlanEntrada?: boolean;
  /** Posiciones abiertas, para avisar si ya tienes una en el activo y poder sumarle esta compra. */
  abiertas?: PosicionBasico[];
}

type Campo = 'precio' | 'tamano' | 'sl' | 'tp';
const alPrecio = (v: number, tk: string) => (clasePar(tk) ? redondearPrecio(v, tk) : Number(v.toFixed(2)));

const ACCIONABLES = new Set(['COMPRA', 'VENTA', 'COMPRA DESACELERANDO', 'VENTA DESACELERANDO']);

export function PosicionRapida({
  filas,
  gestionRiesgoActiva,
  permitirFraccionadas,
  capitalCuenta,
  exposicionMaxPct,
  capitalDisponible,
  enHorarioRegular,
  motivoHorario,
  limiteDiarioAlcanzado,
  limiteDiarioMotivos,
  modoReplay = false,
  replayOperacionesFicticias = false,
  replayTsIso = '',
  onRegistrada,
  tickerInicial,
  conPlanEntrada = false,
  abiertas = [],
}: Props) {
  const esFicticiaReplay = Boolean(modoReplay && replayOperacionesFicticias);
  const opciones = useMemo(() => {
    const lista = filas
      .map((f) => ({
        ticker: String(f.Ticker ?? '').toUpperCase(),
        veredicto: String(f.Veredicto ?? 'NEUTRAL').trim(),
      }))
      .filter((x) => Boolean(x.ticker));
    lista.sort((a, b) => {
      const pa = ACCIONABLES.has(a.veredicto.toUpperCase()) ? 0 : 1;
      const pb = ACCIONABLES.has(b.veredicto.toUpperCase()) ? 0 : 1;
      return pa !== pb ? pa - pb : a.ticker.localeCompare(b.ticker);
    });
    return lista;
  }, [filas]);

  const [ticker, setTicker] = useState<string>(
    () => opciones.find((o) => o.ticker === tickerInicial)?.ticker ?? opciones[0]?.ticker ?? '',
  );
  const [direccion, setDireccion] = useState<'LONG' | 'SHORT'>('LONG');
  const [modoTamano, setModoTamano] = useState<'Acciones' | 'Monto ($)'>('Acciones');
  // Lo que se ve en el campo: si se borra queda vacío y cuenta como 0, para poder escribir otro número.
  const [entradaCampo, setEntrada] = useState<number | string>(100);
  const entrada = Number(entradaCampo) || 0;
  const entradaRef = useRef(entrada);
  entradaRef.current = entrada;
  // El Stop y el objetivo del último plan y el precio del que salen.
  const nivelesPlanRef = useRef<{ sl: number; tp: number; precio: number } | null>(null);
  const [cantidadCampo, setCantidad] = useState<number | string>(1);
  const [montoUsdCampo, setMontoUsd] = useState<number | string>(1000);
  const montoUsd = Number(montoUsdCampo) || 0;
  // Sin 💼 Gestión de Riesgo no hay regla de acciones enteras.
  const soloEnteras = gestionRiesgoActiva && !permitirFraccionadas;
  const [slCampo, setSl] = useState<number | string>(0);
  const sl = Number(slCampo) || 0;
  const [tpCampo, setTp] = useState<number | string>(0);
  const tp = Number(tpCampo) || 0;
  // De divisas: cuánto capital retienen y a cuánto está la moneda en la que se pagan.
  const [deDivisa, setDeDivisa] = useState<{ apalancamiento?: number; cambio?: number | null }>({});
  const par = clasePar(ticker);
  // ⚖️ El de esta orden: el elegido (hasta cambiar de activo) o, si no, ×1 (en divisas, el de Ajustes).
  const [apalElegido, setApalElegido] = useState<{ ticker: string; valor: number } | null>(null);
  const apalOrden = apalElegido?.ticker === ticker ? apalElegido.valor : apalancamientoPorDefecto(ticker, deDivisa.apalancamiento);
  const apalRef = useRef(apalOrden);
  apalRef.current = apalOrden;
  const ocupa = (precio: number, cant: number, d = deDivisa) => ocupaUsd(ticker, precio, cant, d.apalancamiento, d.cambio, apalRef.current);
  const [marcoPlan, setMarcoPlan] = useState<string>('5m');
  const [setupPlan, setSetupPlan] = useState<string>('');
  const [entradaTs, setEntradaTs] = useState<string | null>(null);
  const [capDispPlan, setCapDispPlan] = useState<number | null>(capitalDisponible);
  const [captionMonto, setCaptionMonto] = useState<string | null>(null);
  const [errorMonto, setErrorMonto] = useState<string | null>(null);
  const [forzarRiesgo, setForzarRiesgo] = useState(false);
  const [comisionCampo, setComision] = useState<number | string>(0);
  const [fueraMercado, setFueraMercado] = useState(false);
  const [forzarLimite, setForzarLimite] = useState(false);
  const [planEntrada, setPlanEntrada] = useState<{ ticker: string; direccion: string; plan: PlanEntradaRadar } | null>(null);
  // «Entrar por partes» de 💼 Gestión de Riesgo.
  const [entradaPorPartes, setEntradaPorPartes] = useState(true);
  const [sumar, setSumar] = useState(false);
  const [cargandoPlan, setCargandoPlan] = useState(false);
  // Activo del que son los datos del formulario: hasta que lleguen los del nuevo no se puede registrar.
  const [cargadoDe, setCargadoDe] = useState('');
  const [fallo, setFallo] = useState(false);
  // Lo escrito a mano: ni las lecturas nuevas del Radar ni un plan que llegue tarde lo pisan.
  const tocadosRef = useRef(new Set<Campo>());
  // Dirección elegida a mano: se respeta aunque la señal diga otra, hasta cambiar de activo.
  const dirManualRef = useRef<'LONG' | 'SHORT' | undefined>(undefined);
  // Acciones exactas detrás del monto que puso la app: pasar de acciones a monto y volver no las cambia.
  const [accExactas, setAccExactas] = useState<number | null>(null);
  // Tamaño que había antes de marcar «Sumar a la que tengo», para devolverlo al desmarcarla.
  const antesDeSumarRef = useRef<{ acc: number; escrito: boolean } | null>(null);
  const sumandoRef = useRef(false);
  // Al sumar: el Stop y el objetivo que escribiste (null: siguen a los de la posición).
  const [slSuma, setSlSuma] = useState<number | string | null>(null);
  const [tpSuma, setTpSuma] = useState<number | string | null>(null);
  // Activo y dirección en los que se marcó.
  const sumarARef = useRef('');
  const guardandoRef = useRef(false);
  const filasDelPlanRef = useRef(filas);
  const [guardando, setGuardando] = useState(false);
  const [feedback, setFeedback] = useState<{ nivel: 'success' | 'error'; texto: string } | null>(null);
  const abortPlanRef = useRef<AbortController | null>(null);

  // Se calcula aquí, igual que en el servidor: lo que se ve es siempre lo que se registra.
  const cantidad =
    modoTamano === 'Acciones' ? Number(cantidadCampo) || 0 : (accExactas ?? accionesDeMonto(montoUsd, entrada, soloEnteras, ticker, deDivisa.apalancamiento, deDivisa.cambio, apalOrden));

  const cantidadRef = useRef(cantidad);
  cantidadRef.current = cantidad;

  // Si tu activo sale un momento del tablero no se cambia a otro: perderías lo que estabas escribiendo.
  const enTablero = opciones.some((o) => o.ticker === ticker);
  useEffect(() => {
    if (opciones.length > 0 && !ticker) setTicker(opciones[0].ticker);
  }, [opciones, ticker]);

  const delActivo = abiertas.filter((p) => p.ticker === ticker);
  const mismaDir = delActivo.filter((p) => (p.direccion === 'COMPRA') === (direccion === 'LONG'));
  // Si tienes varias, se suma a la que aún tiene partes pendientes (o a la última que abriste).
  const destino = mismaDir.find((p) => p.siguiente) ?? mismaDir[mismaDir.length - 1] ?? null;
  const sumando = sumar && destino !== null;
  sumandoRef.current = sumando;
  // Al sumar, el Stop y el objetivo parten de los de la posición y se mueven lo mismo que su precio medio, mientras no los
  // cambies tú (`slSuma`/`tpSuma`); al registrar pasan a ser los de la posición.
  const totalSuma = sumando ? Number(destino.cantidad) + cantidad : 0;
  const medioSuma = sumando && totalSuma > 0 ? (Number(destino.cantidad) * Number(destino.precio_entrada) + cantidad * entrada) / totalSuma : 0;
  const nivelSuma = (nivel: number | null | undefined) =>
    sumando && nivel && nivel > 0 && medioSuma > 0 ? alPrecio(seguirAlPrecio(nivel, Number(destino.precio_entrada), medioSuma), ticker) : 0;
  const slEf = sumando ? (slSuma !== null ? Number(slSuma) || 0 : nivelSuma(destino.sl)) : sl;
  const tpEf = sumando ? (tpSuma !== null ? Number(tpSuma) || 0 : nivelSuma(destino.tp)) : tp;
  const cambiaNiveles = sumando && (Math.abs(slEf - (Number(destino.sl) || 0)) > 1e-9 || Math.abs(tpEf - (Number(destino.tp) || 0)) > 1e-9);
  // Una nueva: el Stop y el objetivo al lado que toca de la entrada (al sumar, los revisa la app con el precio medio).
  const niveles = nivelesMal({ venta: direccion === 'SHORT', entrada: sumando ? medioSuma : entrada, sl: slEf, tp: tpEf, apertura: !sumando, ticker });

  // El aviso de «Posición abierta» se va si esa posición ya no está (la cerraste o la borraste).
  const registradaRef = useRef<{ clave: string; vista: boolean } | null>(null);
  useEffect(() => {
    const reg = registradaRef.current;
    if (!reg) return;
    const esta = abiertas.some((p) => `${p.ticker}|${p.direccion === 'COMPRA' ? 'LONG' : 'SHORT'}` === reg.clave);
    if (esta) reg.vista = true;
    else if (reg.vista) {
      registradaRef.current = null;
      setFeedback((f) => (f?.nivel === 'success' ? null : f));
    }
  }, [abiertas]);

  /** Pone acciones y su monto, sin perder las acciones exactas al redondear el monto a centavos. */
  const usarAcciones = (acc: number, precio: number, d = deDivisa) => {
    setCantidad(acc);
    setAccExactas(acc);
    setMontoUsd(acc > 0 ? Math.round(ocupa(precio, acc, d) * 100) / 100 : 0);
  };

  // Carga el plan sugerido al cambiar de ticker (con su dirección recomendada, salvo que hayas elegido otra),
  // cancelando peticiones viejas.
  const cargarPlan = async (tk: string, silencioso = false, soloModo = false) => {
    if (!tk) return;
    abortPlanRef.current?.abort();
    const ctrl = new AbortController();
    abortPlanRef.current = ctrl;
    setCargandoPlan(true);
    setFallo(false);
    const tocados = tocadosRef.current;
    if (!silencioso) tocados.clear();
    filasDelPlanRef.current = filas;
    try {
      const res = await obtenerPlanRadar(tk, soloModo ? direccion : dirManualRef.current, esFicticiaReplay, ctrl.signal, apalElegido?.ticker === tk ? apalElegido.valor : null);
      if (ctrl.signal.aborted) return;
      setCapDispPlan(res.capital_disponible);
      // Has escrito algo mientras llegaba: se queda todo como lo tienes.
      if (silencioso && tocados.size > 0 && !soloModo) return;
      const p = res.plan;
      const d = { apalancamiento: res.apalancamiento_divisas, cambio: res.cambio_usd };
      setDeDivisa(d);
      setDireccion(p.direccion);
      if (!tocados.has('precio')) setEntrada(Number(p.precio_entrada) || 0.01);
      setEntradaPorPartes(res.entrada_por_partes !== false);
      const pe = conPlanEntrada ? (res.plan_entrada ?? null) : null;
      setPlanEntrada(pe ? { ticker: tk, direccion: p.direccion, plan: pe } : null);
      // Al sumar, las acciones son las de la parte que toca, no las del plan.
      const delPlan = pe && pe.partes > 1 ? pe.tramos[0].acciones : Number(p.cantidad) || 0;
      if (!tocados.has('tamano')) usarAcciones(sumandoRef.current ? cantidadRef.current : delPlan, Number(p.precio_entrada) || 0.01, d);
      setCargadoDe(tk);
      const base = Number(p.precio_entrada) || 0;
      nivelesPlanRef.current = { sl: Number(p.sl) || 0, tp: Number(p.tp) || 0, precio: base };
      // Con tu precio escrito, el Stop y el objetivo propuestos se mueven a él (al sumar, son los de la posición).
      const px = tocados.has('precio') && entradaRef.current > 0 && !sumandoRef.current ? entradaRef.current : base;
      if (!tocados.has('sl')) setSl(alPrecio(Math.max(0, seguirAlPrecio(Number(p.sl) || 0, base, px)), tk));
      if (!tocados.has('tp')) setTp(alPrecio(Math.max(0, seguirAlPrecio(Number(p.tp) || 0, base, px)), tk));
      setMarcoPlan(p.marco || '5m');
      setSetupPlan(p.setup || '');
      setEntradaTs((esFicticiaReplay && replayTsIso) || p.entrada_ts || null);
      if (!silencioso) setFeedback(null);
    } catch {
      if (!ctrl.signal.aborted && !silencioso) {
        setCargadoDe('');
        setFallo(true);
      }
    } finally {
      if (abortPlanRef.current === ctrl) setCargandoPlan(false);
    }
  };

  // Lectura nueva del Radar: precio, Stop y objetivo al día, si no has tocado nada.
  useEffect(() => {
    if (filas === filasDelPlanRef.current || guardando || cargadoDe !== ticker || !enTablero) return;
    // Al encender o apagar «Entrar por partes» cambia el plan aunque hayas escrito algo, que se queda como está.
    const deLaFila = filas.find((f) => String(f.Ticker ?? '').toUpperCase() === ticker)?.Entrada_Plan as PlanEntradaRadar | null | undefined;
    const cambiaModo = Boolean(deLaFila) && (deLaFila?.por_partes !== false) !== entradaPorPartes;
    if (tocadosRef.current.size > 0 && !cambiaModo) return;
    void cargarPlan(ticker, true, cambiaModo);
  }, [filas]); // eslint-disable-line react-hooks/exhaustive-deps

  // Al encender o apagar 💼 Gestión de Riesgo se vuelve a pedir: sin ella no hay entrada por partes.
  const porPartes = conPlanEntrada && gestionRiesgoActiva;
  useEffect(() => {
    setSumar(false);
    if (ticker) void cargarPlan(ticker);
    return () => {
      abortPlanRef.current?.abort();
    };
  }, [ticker, esFicticiaReplay, replayTsIso, porPartes]); // eslint-disable-line react-hooks/exhaustive-deps

  /** Vuelve al tamaño que había antes de marcar «Sumar a la que tengo». */
  const dejarDeSumar = () => {
    setSumar(false);
    sumandoRef.current = false;
    if (antesDeSumarRef.current) {
      usarAcciones(antesDeSumarRef.current.acc, entrada);
      if (antesDeSumarRef.current.escrito) tocadosRef.current.add('tamano');
    }
    antesDeSumarRef.current = null;
    if (tocadosRef.current.size === 0) void cargarPlan(ticker, true);
  };
  // La posición a la que ibas a sumar ya no está: lo que se registre es una nueva, con su tamaño.
  useEffect(() => {
    if (sumar && !destino && sumarARef.current === `${ticker}|${direccion}`) dejarDeSumar();
  }, [abiertas]); // eslint-disable-line react-hooks/exhaustive-deps

  // Al sumar a una entrada por partes a medias se propone la parte que toca, y si mientras tanto toca otra, esa.
  const parteQueToca = sumando && porPartes ? (destino.siguiente ?? null) : null;
  useEffect(() => {
    if (parteQueToca && !tocadosRef.current.has('tamano')) usarAcciones(accionesDeParte(parteQueToca), entrada);
  }, [parteQueToca?.parte, parteQueToca?.acciones, destino?.id, entrada]); // eslint-disable-line react-hooks/exhaustive-deps

  // ⚖️ Con otro apalancamiento caben otras acciones en tu capital libre: se vuelve a pedir el plan (sin pisar lo escrito).
  useEffect(() => {
    if (apalElegido?.ticker === ticker) void cargarPlan(ticker, true);
  }, [apalElegido?.valor]); // eslint-disable-line react-hooks/exhaustive-deps

  // Con Monto ($), el servidor explica la cuenta (o por qué no alcanza).
  useEffect(() => {
    if (modoTamano !== 'Monto ($)' || entrada <= 0 || montoUsd <= 0) {
      setCaptionMonto(null);
      setErrorMonto(null);
      return;
    }
    const ctrl = new AbortController();
    calcularTamanoDesdeMonto(montoUsd, entrada, ticker, ctrl.signal, apalOrden)
      .then((r) => {
        if (ctrl.signal.aborted) return;
        setCaptionMonto(r.caption);
        setErrorMonto(r.error);
      })
      .catch(() => {
        if (ctrl.signal.aborted) return;
        setCaptionMonto(null);
        setErrorMonto(null);
      });
    return () => ctrl.abort();
  }, [modoTamano, montoUsd, entrada, ticker, apalOrden]);

  if (modoReplay && !replayOperacionesFicticias) {
    return (
      <Alert color="violet" variant="light" p="xs">
        <Text size="xs">
          ⏪ Estás en Modo Replay sin backtesting ficticio: el registro rápido está bloqueado para no abrir operaciones
          reales con precios históricos. Activa <b>🧪 Operaciones ficticias (Backtesting)</b> en Ajustes → Modo Replay si
          quieres practicar desde el tablero.
        </Text>
      </Alert>
    );
  }

  if (!opciones.length) {
    return (
      <Text size="xs" c="dimmed">
        No hay activos en el tablero para registrar una posición rápida.
      </Text>
    );
  }

  // El plan solo vale para el activo y la dirección con los que se calculó, mientras la señal siga a favor. Al sumar a
  // una posición que aún espera partes, la compra es una de ellas; si ya no espera ninguna, sus partes se añaden a ella.
  const nuevaOperacion = !sumando || !destino.siguiente;
  const veredicto = opciones.find((o) => o.ticker === ticker)?.veredicto;
  const contra = porPartes && entradaPorPartes && nuevaOperacion ? senalEnContra(veredicto, direccion) : null;
  const aFavor = veredicto === undefined || veredicto.toUpperCase().startsWith(direccion === 'LONG' ? 'COMPRA' : 'VENTA');
  const planVigente =
    porPartes && nuevaOperacion && aFavor && planEntrada?.ticker === ticker && planEntrada.direccion === direccion
      ? ajustarPlanEntrada(planEntrada.plan, entrada, slEf, direccion === 'LONG', ticker)
      : null;
  const cambiarSumar = (si: boolean) => {
    setSlSuma(null);
    setTpSuma(null);
    if (si) {
      setSumar(true);
      sumarARef.current = `${ticker}|${direccion}`;
      antesDeSumarRef.current = { acc: cantidad, escrito: tocadosRef.current.has('tamano') };
      // Las acciones de una posición nueva no son las de la parte que toca, ni aunque las hayas escrito tú.
      if (porPartes && destino?.siguiente) {
        tocadosRef.current.delete('tamano');
        usarAcciones(accionesDeParte(destino.siguiente), entrada);
      }
      return;
    }
    dejarDeSumar();
  };
  const escribir = (campo: Campo, poner: (v: number | string) => void) => (v: number | string) => {
    tocadosRef.current.add(campo);
    // Con otro monto o a otro precio, las acciones vuelven a salir del monto.
    if (campo === 'tamano' || campo === 'precio') setAccExactas(null);
    // Lo que escribes al sumar se queda aunque luego desmarques la casilla.
    if (campo === 'tamano') antesDeSumarRef.current = null;
    poner(v);
    // Otro precio: el Stop y el objetivo propuestos que no tocaste lo siguen, a la misma distancia.
    const plan = nivelesPlanRef.current;
    const px = Number(v) || 0;
    if (campo === 'precio' && plan && px > 0 && !sumandoRef.current) {
      if (!tocadosRef.current.has('sl') && plan.sl > 0) setSl(alPrecio(seguirAlPrecio(plan.sl, plan.precio, px), ticker));
      if (!tocadosRef.current.has('tp') && plan.tp > 0) setTp(alPrecio(seguirAlPrecio(plan.tp, plan.precio, px), ticker));
    }
  };
  const elegirTicker = (tk: string) => {
    if (tk === ticker) return;
    dirManualRef.current = undefined;
    // Saltarse un límite se confirma para cada operación.
    setForzarRiesgo(false);
    setForzarLimite(false);
    setTicker(tk);
  };
  // Una posición que ya tiene fracciones se puede completar aunque hayas apagado las fraccionadas (como en el servidor).
  const conDecimales = !soloEnteras || (sumando && !Number.isInteger(Number(destino.cantidad)));
  const inversion = ocupa(entrada, cantidad);
  const topeOp = (capitalCuenta * exposicionMaxPct) / 100;
  const cerrado = par && !modoReplay ? motivoCerrado(ticker, '') : enHorarioRegular ? '' : motivoHorario || 'Fuera de horario regular de mercado (L–V 09:30–16:00 NY).';
  const bloqueadoHorario = cerrado !== '' && !fueraMercado;
  const bloqueadoLimite = !esFicticiaReplay && limiteDiarioAlcanzado && !forzarLimite;

  const enviar = async () => {
    if (!ticker || guardandoRef.current) return;
    guardandoRef.current = true;
    setGuardando(true);
    setFeedback(null);
    try {
      const res = await registrarPosicion({
        origen: 'radar',
        ticker,
        direccion,
        precio_entrada: entrada,
        cantidad,
        monto_usd: null,
        sl: slEf > 0 ? slEf : null,
        tp: tpEf > 0 ? tpEf : null,
        cambia_niveles: cambiaNiveles,
        marco: marcoPlan,
        setup: setupPlan,
        entrada_ts: (esFicticiaReplay && replayTsIso) || entradaTs,
        ficticia: esFicticiaReplay,
        ignorar_limites_riesgo: forzarRiesgo,
        comision: comisionEnviada(comisionCampo),
        permitir_fuera_mercado: fueraMercado,
        permitir_duplicado: false,
        plan_entrada: planVigente,
        promediar_pos_id: sumando ? destino.id : null,
        // Al sumar manda el de la posición.
        apalancamiento: sumando ? null : apalOrden,
        parte_plan: parteQueToca?.parte ?? null,
        // Si esta compra ya se apuntó (doble clic, otra pestaña), el servidor lo ve y no la suma otra vez.
        tenia: sumando && destino.cantidad != null ? Number(destino.cantidad) : null,
      });
      setSumar(false);
      antesDeSumarRef.current = null;
      setForzarRiesgo(false);
      setForzarLimite(false);
      tocadosRef.current.clear();
      setFeedback({
        nivel: 'success',
        texto: res.mensaje || `✅ Posición ${ticker} (${direccion}) registrada (@ ${textoPrecio(entrada, ticker)}).`,
      });
      registradaRef.current = { clave: `${ticker}|${direccion}`, vista: sumando };
      window.dispatchEvent(new CustomEvent('warren:config-actualizada'));
      avisarPosicionesCambiadas();
      onRegistrada?.();
    } catch (e) {
      // La posición a la que sumabas cambió o ya no está (otra ventana): se ponen al día.
      if (sumando && e instanceof ErrorApi && (e.status === 404 || e.status === 409)) avisarPosicionesCambiadas();
      setFeedback({
        nivel: 'error',
        texto: e instanceof Error ? e.message : 'No se pudo registrar la posición.',
      });
    } finally {
      guardandoRef.current = false;
      setGuardando(false);
    }
  };

  return (
    <Stack gap="xs">
      <Group gap="sm" align="flex-end" wrap="wrap">
        <Select
          label="Activo a operar:"
          size="xs"
          w={260}
          searchable
          allowDeselect={false}
          data={[
            ...opciones.map((o) => ({ value: o.ticker, label: `${o.ticker} — ${o.veredicto}` })),
            ...(ticker && !enTablero ? [{ value: ticker, label: `${ticker} — sin datos ahora` }] : []),
          ]}
          value={ticker}
          onChange={(v) => v && elegirTicker(v)}
        />
        <div>
          <Text size="xs" fw={500} mb={4}>
            Definir tamaño por:
          </Text>
          <SegmentedControl
            size="xs"
            value={modoTamano}
            onChange={(v) => {
              if (v !== modoTamano) usarAcciones(cantidad, entrada);
              setModoTamano(v as 'Acciones' | 'Monto ($)');
            }}
            data={[{ value: 'Acciones', label: nombreTamano(ticker) }, { value: 'Monto ($)', label: par === 'divisa' ? 'Capital que retiene' : 'Monto ($)' }]}
          />
        </div>
      </Group>

      <SimpleGrid cols={{ base: 2, sm: 6 }} spacing="xs">
        <Select
          label="Dir."
          size="xs"
          data={['LONG', 'SHORT']}
          value={direccion}
          allowDeselect={false}
          onChange={(v) => {
            if (v === 'LONG' || v === 'SHORT') {
              dirManualRef.current = v;
              setSumar(false);
              antesDeSumarRef.current = null;
              sumandoRef.current = false;
              setDireccion(v);
              void cargarPlan(ticker);
            }
          }}
        />
        <NumberInput
          label={enDolares(ticker) ? 'Entrada ($)' : 'Entrada'}
          size="xs"
          min={0.01}
          step={0.05}
          decimalScale={2}
          fixedDecimalScale
          {...campoPrecio(ticker, entrada)}
          value={entradaCampo}
          onChange={escribir('precio', setEntrada)}
        />
        {modoTamano === 'Acciones' ? (
          <CampoCantidad
            ticker={ticker}
            size="xs"
            min={0}
            step={conDecimales ? 0.5 : 1}
            decimalScale={conDecimales ? 4 : 0}
            value={cantidadCampo}
            onChange={escribir('tamano', setCantidad)}
          />
        ) : (
          <NumberInput
            label={par === 'divisa' || apalOrden > 1 ? 'Capital que retiene ($)' : 'Monto ($)'}
            size="xs"
            min={0}
            step={100}
            decimalScale={2}
            value={montoUsdCampo}
            onChange={escribir('tamano', setMontoUsd)}
            error={errorMonto ?? undefined}
          />
        )}
        <NumberInput
          label={enDolares(ticker) ? 'SL ($ · 0=sin SL)' : 'SL (0=sin SL)'}
          size="xs"
          min={0}
          step={0.05}
          decimalScale={2}
          fixedDecimalScale
          {...campoPrecio(ticker, entrada)}
          value={sumando ? (slSuma ?? (slEf || '')) : slCampo}
          onChange={sumando ? setSlSuma : escribir('sl', setSl)}
          title={sumando ? 'El de la posición a la que sumas, movido con su precio medio' : undefined}
          allowNegative={false}
          error={Boolean(niveles.sl)}
        />
        <NumberInput
          label={enDolares(ticker) ? 'TP ($ · 0=sin TP)' : 'TP (0=sin TP)'}
          size="xs"
          min={0}
          step={0.05}
          decimalScale={2}
          fixedDecimalScale
          {...campoPrecio(ticker, entrada)}
          value={sumando ? (tpSuma ?? (tpEf || '')) : tpCampo}
          onChange={sumando ? setTpSuma : escribir('tp', setTp)}
          title={sumando ? 'El de la posición a la que sumas, movido con su precio medio' : undefined}
          allowNegative={false}
          error={Boolean(niveles.tp)}
        />
        {sumando ? null : (
          <CampoApalancamiento
            valor={apalOrden}
            onChange={(v) => setApalElegido({ ticker, valor: v })}
            ticker={ticker}
            precio={entrada}
            sl={sl}
            direccion={direccion}
            valorUsd={ocupaUsd(ticker, entrada, cantidad, deDivisa.apalancamiento, deDivisa.cambio, 1)}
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
      <PlanEntradaLinea ticker={ticker} plan={planVigente} cantidad={cantidad} contra={contra ? { ticker, senal: contra } : null} dinero={modoTamano === 'Monto ($)' ? (p, acc) => ocupa(p, acc) : undefined} sl={slEf} cambio={deDivisa?.cambio} onUsar={(acc) => {
          tocadosRef.current.add('tamano');
          usarAcciones(acc, entrada);
        }}
      />

      {captionMonto && (
        <Text size="xs" c="dimmed">
          {captionMonto}
        </Text>
      )}

      {delActivo.length > 0 && (
        <Alert color={destino ? 'blue' : 'orange'} variant="light" p="xs">
          <Text size="xs">
            {destino
              ? `📌 Ya tienes ${mismaDir.length === 1 ? 'una posición abierta' : `${mismaDir.length} posiciones abiertas`} en ${ticker} (${direccion}). Si no la sumas, se abrirá otra aparte con su propio plan.`
              : `⚠️ Tienes una posición abierta en ${ticker} en la dirección contraria.`}
          </Text>
          {destino ? (
            <Checkbox
              mt={6}
              size="xs"
              label={`Sumar a la que tengo (${par ? accionesTexto(Number(destino.cantidad), ticker) : `${accionesTexto(Number(destino.cantidad))} acc.`} @ ${textoPrecio(Number(destino.precio_entrada), ticker)}): su Stop y su objetivo pasan a ser los de arriba`}
              checked={sumar}
              onChange={(e) => cambiarSumar(e.currentTarget.checked)}
            />
          ) : null}
          {sumando && destino.siguiente ? (
            <Text size="xs" c="orange.4" mt={4}>
              🪜 Esta compra contará como la <b>parte {destino.siguiente.parte}</b> de esa operación, la que le falta. Si es una operación nueva, regístrala
              aparte (sin «Sumar a la que tengo») para que conserve sus propias partes.
              {destino.siguiente.por_riesgo ? <NotaRiesgoParte sig={destino.siguiente} /> : null}
            </Text>
          ) : null}
        </Alert>
      )}

      {gestionRiesgoActiva && (
        <Text size="xs" c="dimmed">
          💵 {par === 'divisa' ? 'Retiene de tu capital' : 'Inversión'}: <b>${inversion.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</b>
          {capDispPlan !== null && (
            <>
              {' · '}Disponible:{' '}
              <b>${capDispPlan.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</b>
            </>
          )}
          {' · '}Tope/op ({exposicionMaxPct.toFixed(0)}%):{' '}
          <b>${topeOp.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</b>
        </Text>
      )}

      {cerrado && (
        <Stack gap={4}>
          <Alert color="yellow" variant="light" p="xs">
            <Text size="xs">🕒 {cerrado}</Text>
          </Alert>
          <Checkbox
            size="xs"
            label="🕒 Habilitar operación fuera de mercado"
            checked={fueraMercado}
            onChange={(e) => setFueraMercado(e.currentTarget.checked)}
          />
        </Stack>
      )}

      {!esFicticiaReplay && limiteDiarioAlcanzado && (
        <Stack gap={4}>
          <Alert color="red" variant="light" p="xs">
            <Text size="xs">🛑 Límite diario alcanzado: {limiteDiarioMotivos.join(' · ')}.</Text>
          </Alert>
          <Checkbox
            size="xs"
            label={`Confirmo tomar posición en ${ticker} pese al límite de pérdida diaria`}
            checked={forzarLimite}
            onChange={(e) => setForzarLimite(e.currentTarget.checked)}
          />
        </Stack>
      )}

      <Checkbox
        size="xs"
        label="Forzar registro superando límites de Gestión de Riesgo / Capital (orden ya ejecutada en bróker)"
        checked={forzarRiesgo}
        onChange={(e) => setForzarRiesgo(e.currentTarget.checked)}
      />

      {ticker && !enTablero && (
        <Alert color="orange" variant="light" p="xs">
          <Text size="xs">⚠️ {ticker} no está ahora en el tablero: lo que escribiste se queda como está hasta que vuelva.</Text>
        </Alert>
      )}

      {fallo && (
        <Alert color="orange" variant="light" p="xs">
          <Group gap="sm">
            <Text size="xs">⚠️ No se pudieron cargar los datos de {ticker}.</Text>
            <Button size="compact-xs" variant="light" onClick={() => void cargarPlan(ticker)}>
              Reintentar
            </Button>
          </Group>
        </Alert>
      )}

      {feedback && (
        <Alert
          color={feedback.nivel === 'success' ? 'green' : 'red'}
          variant="light"
          p="xs"
          withCloseButton
          onClose={() => setFeedback(null)}
        >
          <Text size="xs">{feedback.texto}</Text>
        </Alert>
      )}

      <Button
        size="xs"
        fullWidth
        color={esFicticiaReplay ? 'cyan' : undefined}
        loading={guardando}
        disabled={cargandoPlan || cargadoDe !== ticker || !enTablero || entrada <= 0 || cantidad <= 0 || Boolean(errorMonto) || bloqueadoHorario || bloqueadoLimite || Boolean(niveles.sl || niveles.tp)}
        onClick={() => void enviar()}
      >
        {cargandoPlan
          ? `⏳ Cargando plan de ${ticker}…`
          : sumando
            ? `➕ Sumar ${esFicticiaReplay ? 'FICTICIA ' : ''}a tu posición en ${ticker} (${direccion})`
            : `${esFicticiaReplay ? '🧪 Registrar posición FICTICIA' : '📌 Tomar posición'} en ${ticker} (${direccion})`}
      </Button>
    </Stack>
  );
}
