import { useEffect, useMemo, useState } from 'react';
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
} from '../api/tipos';
import { EditorCondicionesCierre } from './EditorCondicionesCierre';
import { PlanEntradaLinea } from './PlanEntradaLinea';
import { PlantillaCierre } from './PlantillaCierre';
import { publicarCondicionesVivas } from './condicionesVivas';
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
  const [precioEntrada, setPrecioEntrada] = useState<number>(100);
  const [cantidad, setCantidad] = useState<number>(10);
  const [montoUsd, setMontoUsd] = useState<number>(1000);
  const [sl, setSl] = useState<number>(0);
  const [tp, setTp] = useState<number>(0);
  const [marco, setMarco] = useState<string>('5m');
  const [setup, setSetup] = useState<string>('-');
  const [fechaNy, setFechaNy] = useState<string>(horarioMercado?.fecha_default ?? '');
  const [horaNy, setHoraNy] = useState<string>(horarioMercado?.hora_default ?? '10:00');
  const [entradaTsRadar, setEntradaTsRadar] = useState<string | null>(null);
  const [nota, setNota] = useState<string>('');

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
  const [planEntrada, setPlanEntrada] = useState<{ ticker: string; direccion: string; plan: PlanEntradaRadar } | null>(null);
  const [calcMonto, setCalcMonto] = useState<CalculoTamanoResponse | null>(null);
  const [enviando, setEnviando] = useState(false);

  useEffect(() => {
    if (!tickerRadar && tickersRadar.length > 0) {
      setTickerRadar(tickersRadar[0].ticker);
    }
  }, [tickerRadar, tickersRadar]);

  useEffect(() => {
    setFicticia(esReplayFicticio);
  }, [esReplayFicticio]);

  useEffect(() => {
    if (bloquearRadarReplay && origen === 'radar') setOrigen('manual');
  }, [bloquearRadarReplay, origen]);

  // Sincronizar plantilla por defecto de condiciones cuando se guarda/desactiva o se aplica un Chunckie.
  const sigCondDef = JSON.stringify(condDefault ?? null);
  useEffect(() => {
    if (condDefault) setCondiciones({ ...condDefault, marco_eval: '' });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sigCondDef, syncCondToken]);

  // Fix: al elegir "Cargar desde caché", rellenar tickerManual con el primero si está vacío.
  useEffect(() => {
    if (modoTickerManual === 'cache' && !tickerManual && tickersCache.length > 0) {
      setTickerManual(tickersCache[0]);
    }
  }, [modoTickerManual, tickerManual, tickersCache]);

  useEffect(() => {
    if (!fechaNy && horarioMercado?.fecha_default) setFechaNy(horarioMercado.fecha_default);
    if (!horaNy && horarioMercado?.hora_default) setHoraNy(horarioMercado.hora_default);
  }, [fechaNy, horaNy, horarioMercado]);

  // En Replay Backtesting, sincronizar fecha/hora manual al avanzar o retroceder velas.
  useEffect(() => {
    if (!esReplayFicticio) return;
    if (horarioMercado?.fecha_default) setFechaNy(horarioMercado.fecha_default);
    if (horarioMercado?.hora_default) setHoraNy(horarioMercado.hora_default);
  }, [esReplayFicticio, replayTsIso, horarioMercado?.fecha_default, horarioMercado?.hora_default]);

  /** Pone acciones y su monto (redondeado hacia arriba para no perder una acción al convertirlo). */
  const usarAcciones = (acc: number, precio: number) => {
    setCantidad(Math.max(0.01, acc));
    setMontoUsd(Math.max(1, Math.ceil(acc * precio * 100) / 100));
  };
  /** Tamaño sugerido: la parte 1 si la señal pide entrar por partes; si no, el total. */
  const aplicarTamano = (res: PlanRadarResponse, tk: string) => {
    const pe = res.plan_entrada ?? null;
    setPlanEntrada(pe ? { ticker: tk, direccion: res.plan.direccion, plan: pe } : null);
    if (pe && pe.partes > 1) usarAcciones(pe.tramos[0].acciones, res.plan.precio_entrada);
    else {
      setCantidad(Math.max(0.01, res.plan.cantidad));
      setMontoUsd(Math.max(1, Number((res.plan.cantidad * res.plan.precio_entrada).toFixed(2))));
    }
  };

  // Cargar plan sugerido al elegir ticker del radar, cambiar ficticia, avanzar velas en Replay o encender/apagar
  // 💼 Gestión de Riesgo (sin ella no hay entrada por partes).
  const gestionActiva = paramsRiesgo?.gestion_riesgo_activa !== false;
  useEffect(() => {
    if (origen !== 'radar' || !tickerRadar) return;
    const ctrl = new AbortController();
    obtenerPlanRadar(tickerRadar, undefined, ficticia, ctrl.signal)
      .then((res) => {
        if (ctrl.signal.aborted) return;
        const p = res.plan;
        setDireccion(p.direccion);
        setPrecioEntrada(Math.max(0.01, Number(p.precio_entrada.toFixed(2))));
        aplicarTamano(res, tickerRadar);
        setSl(Math.max(0, Number(p.sl.toFixed(2))));
        setTp(Math.max(0, Number(p.tp.toFixed(2))));
        setMarco(p.marco || '5m');
        setSetup(p.setup || '-');
        setEntradaTsRadar(p.entrada_ts || null);
      })
      .catch(() => {
        // Silencioso si se aborta o no hay plan disponible.
      });
    return () => ctrl.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [origen, tickerRadar, ficticia, replayTsIso, gestionActiva]);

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

  const tickerActivo = (origen === 'radar' ? tickerRadar : tickerManual).trim().toUpperCase();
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

  // Solo desde el radar y en la misma dirección de la señal; al promediar, las acciones se suman al plan que ya tenga.
  const planVigente =
    gestionActiva && origen === 'radar' && !esPromediar && planEntrada?.ticker === tickerRadar && planEntrada.direccion === direccion
      ? planEntrada.plan
      : null;
  const erroresCond = esPromediar ? [] : validarCondicionesCierre(condiciones);
  const fueraHorarioActual = Boolean(horarioMercado && !horarioMercado.en_horario_regular);
  const manualFueraHorario = useMemo(() => {
    if (origen !== 'manual' || !fechaNy || !horaNy) return false;
    const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(fechaNy);
    const h = /^(\d{2}):(\d{2})/.exec(horaNy);
    if (!m || !h) return false;
    const dia = new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3]))).getUTCDay();
    if (dia === 0 || dia === 6) return true;
    const mins = Number(h[1]) * 60 + Number(h[2]);
    return mins < 9 * 60 + 30 || mins > 16 * 60;
  }, [origen, fechaNy, horaNy]);
  const requiereFueraMercado = origen === 'radar' ? fueraHorarioActual : manualFueraHorario;
  const limiteDiarioAlcanzado = Boolean(!(esReplayFicticio ? true : ficticia) && limiteDiario?.alcanzado);
  const capDisp = ficticia
    ? (paramsRiesgo?.capital_disponible_ficticia ?? paramsRiesgo?.capital ?? 25000)
    : (paramsRiesgo?.capital_disponible_real ?? paramsRiesgo?.capital ?? 25000);
  const topeOp = paramsRiesgo ? paramsRiesgo.capital * (paramsRiesgo.exposicion_max_pct / 100) : 12500;

  const superaCapital = precioEntrada * qtyEfectiva > capDisp + 0.01;

  const cambiarDireccionRadar = async (dirNueva: 'LONG' | 'SHORT') => {
    setDireccion(dirNueva);
    if (origen !== 'radar' || !tickerRadar) return;
    try {
      const res = await obtenerPlanRadar(tickerRadar, dirNueva, ficticia);
      const p = res.plan;
      setSl(Math.max(0, Number(p.sl.toFixed(2))));
      setTp(Math.max(0, Number(p.tp.toFixed(2))));
      aplicarTamano(res, tickerRadar);
    } catch {
      // Ignorado.
    }
  };

  const enviar = async () => {
    setEnviando(true);
    setErrorRegistro(null);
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
        marco,
        setup,
        entrada_ts: entradaTs,
        nota,
        ficticia: esReplayFicticio ? true : ficticia,
        condiciones_cierre: esPromediar ? null : { ...condiciones, marco_eval: '' },
        plan_entrada: planVigente,
        promediar_pos_id: esPromediar && posProm ? posProm.id : null,
        ignorar_limites_riesgo: forzarRiesgo,
        permitir_fuera_mercado: fueraMercado,
        permitir_duplicado: existentesMismoTicker.length > 0 && !esPromediar,
        // Como Streamlit: un ticker escrito a mano se comprueba en el mercado antes de registrarlo.
        validar_ticker_mercado: origen === 'manual',
      });
      if (origen === 'manual') {
        setTickerManual('');
        setNota('');
        setSl(0);
        setTp(0);
      }
      setForzarRiesgo(false);
      setForzarLimiteDiario(false);
      setFueraMercado(false);
      onExito(r.mensaje);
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
    precioEntrada <= 0 ||
    (modoTamano === 'Monto ($)' ? Boolean(calcMonto?.error) || montoUsd <= 0 : cantidad <= 0) ||
    erroresCond.length > 0 ||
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
    <Accordion variant="contained" defaultValue={defaultAbierto ? 'nueva' : null}>
      <Accordion.Item value="nueva">
        <Accordion.Control>➕ Registrar Nueva Posición</Accordion.Control>
        <Accordion.Panel>
          <Stack gap="sm">
            <Group justify="space-between" wrap="wrap" gap="sm">
              <Radio.Group
                label="Origen de la entrada:"
                value={origen}
                onChange={(v) => setOrigen(v === 'radar' ? 'radar' : 'manual')}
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
                  } else if (nuevo === 'Acciones' && calcMonto && calcMonto.cantidad > 0) {
                    setCantidad(calcMonto.cantidad);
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
                onChange={(v) => v && setTickerRadar(v)}
                searchable
                allowDeselect={false}
                size="xs"
              />
            ) : null}

            <SimpleGrid cols={{ base: 2, md: 5 }} spacing="xs">
              {origen === 'manual' ? (
                modoTickerManual === 'cache' && tickersCache.length ? (
                  <Select
                    label="Ticker (desde caché)"
                    data={tickersCache}
                    value={tickerManual || tickersCache[0]}
                    onChange={(v) => setTickerManual(v ?? '')}
                    searchable
                    size="xs"
                  />
                ) : (
                  <TextInput
                    label="Ticker"
                    placeholder="Ej: NVDA, PLTR"
                    value={tickerManual}
                    onChange={(e) => setTickerManual(e.currentTarget.value.toUpperCase())}
                    size="xs"
                  />
                )
              ) : null}

              <Select
                label="Dirección"
                data={['LONG', 'SHORT']}
                value={direccion}
                onChange={(v) => {
                  if (v === 'LONG' || v === 'SHORT') void cambiarDireccionRadar(v);
                }}
                allowDeselect={false}
                size="xs"
              />

              <NumberInput
                label="Precio entrada ($)"
                min={0.01}
                step={0.05}
                decimalScale={2}
                value={precioEntrada}
                onChange={(v) => {
                  if (typeof v === 'number' && Number.isFinite(v)) setPrecioEntrada(v);
                }}
                size="xs"
              />

              {modoTamano === 'Monto ($)' ? (
                <NumberInput
                  label="Inversión ($)"
                  min={1}
                  step={50}
                  decimalScale={2}
                  value={montoUsd}
                  onChange={(v) => {
                    if (typeof v === 'number' && Number.isFinite(v)) setMontoUsd(v);
                  }}
                  size="xs"
                />
              ) : (
                <NumberInput
                  label="Cantidad"
                  min={0.0001}
                  step={1}
                  decimalScale={2}
                  value={cantidad}
                  onChange={(v) => {
                    if (typeof v === 'number' && Number.isFinite(v)) setCantidad(v);
                  }}
                  size="xs"
                />
              )}

              <NumberInput
                label="SL ($ · 0=sin SL)"
                min={0}
                step={0.05}
                decimalScale={2}
                value={sl}
                onChange={(v) => {
                  if (typeof v === 'number' && Number.isFinite(v)) setSl(v);
                }}
                size="xs"
              />
              <NumberInput
                label="TP ($ · 0=sin TP)"
                min={0}
                step={0.05}
                decimalScale={2}
                value={tp}
                onChange={(v) => {
                  if (typeof v === 'number' && Number.isFinite(v)) setTp(v);
                }}
                size="xs"
              />
            </SimpleGrid>

            <PlanEntradaLinea plan={planVigente} cantidad={qtyEfectiva} onUsar={(acc) => usarAcciones(acc, precioEntrada)} />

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
                  onChange={(e) => setFechaNy(e.currentTarget.value)}
                  size="xs"
                />
                <TextInput
                  type="time"
                  label="Hora entrada (NY)"
                  value={horaNy}
                  onChange={(e) => setHoraNy(e.currentTarget.value)}
                  size="xs"
                />
                <Select
                  label="Marco"
                  data={marcosCondicion}
                  value={marco}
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
                    onChange={(v) => setModoExistente(v === 'promediar' ? 'promediar' : 'separada')}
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
                    onChange={(v) => v && setPromediarId(v)}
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
                    ? `La fecha/hora elegida (${fechaNy} ${horaNy} NY) está fuera del horario regular (L–V 09:30–16:00 NY).`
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
                onGuardada={(m) => onExito(m)}
              />
            ) : null}

            {errorRegistro ? (
              <Alert color="red" variant="light" py={6} withCloseButton onClose={() => setErrorRegistro(null)}>
                {errorRegistro}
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
