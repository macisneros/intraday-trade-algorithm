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
import { calcularTamanoDesdeMonto, obtenerPlanRadar, registrarPosicion } from '../api/cliente';
import type { FilaRadar, PlanEntradaRadar, PosicionBasico } from '../api/tipos';
import { avisarPosicionesCambiadas } from '../basico/recargaSenales';
import { accionesTexto } from '../basico/semaforo';
import { PlanEntradaLinea } from '../posiciones/PlanEntradaLinea';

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
  const [entrada, setEntrada] = useState<number>(100);
  const [cantidad, setCantidad] = useState<number>(1);
  const [montoUsd, setMontoUsd] = useState<number>(1000);
  const [sl, setSl] = useState<number>(0);
  const [tp, setTp] = useState<number>(0);
  const [marcoPlan, setMarcoPlan] = useState<string>('5m');
  const [setupPlan, setSetupPlan] = useState<string>('');
  const [entradaTs, setEntradaTs] = useState<string | null>(null);
  const [capDispPlan, setCapDispPlan] = useState<number | null>(capitalDisponible);
  const [captionMonto, setCaptionMonto] = useState<string | null>(null);
  const [errorMonto, setErrorMonto] = useState<string | null>(null);
  const [forzarRiesgo, setForzarRiesgo] = useState(false);
  const [fueraMercado, setFueraMercado] = useState(false);
  const [forzarLimite, setForzarLimite] = useState(false);
  const [planEntrada, setPlanEntrada] = useState<{ ticker: string; direccion: string; plan: PlanEntradaRadar } | null>(null);
  const [sumar, setSumar] = useState(false);
  const [cargandoPlan, setCargandoPlan] = useState(false);
  const [guardando, setGuardando] = useState(false);
  const [feedback, setFeedback] = useState<{ nivel: 'success' | 'error'; texto: string } | null>(null);
  const abortPlanRef = useRef<AbortController | null>(null);

  useEffect(() => {
    if (opciones.length > 0 && (!ticker || !opciones.some((o) => o.ticker === ticker))) {
      setTicker(opciones[0].ticker);
    }
  }, [opciones, ticker]);

  /** Pone acciones y su monto (redondeado hacia arriba para no perder una acción al convertirlo). */
  const usarAcciones = (acc: number, precio: number) => {
    setCantidad(acc);
    setMontoUsd(Math.max(1, Math.ceil(acc * precio)));
  };

  // Carga el plan sugerido al cambiar de ticker (y toma su dirección recomendada), cancelando peticiones viejas.
  const cargarPlan = async (tk: string, dir?: 'LONG' | 'SHORT') => {
    if (!tk) return;
    abortPlanRef.current?.abort();
    const ctrl = new AbortController();
    abortPlanRef.current = ctrl;
    setCargandoPlan(true);
    try {
      const res = await obtenerPlanRadar(tk, dir, esFicticiaReplay, ctrl.signal);
      if (ctrl.signal.aborted) return;
      const p = res.plan;
      setDireccion(p.direccion);
      setEntrada(Number(p.precio_entrada) || 0.01);
      setCantidad(Math.max(0.01, Number(p.cantidad) || 1));
      setMontoUsd(Math.max(1, Math.round((Number(p.precio_entrada) || 1) * (Number(p.cantidad) || 1))));
      const pe = conPlanEntrada ? (res.plan_entrada ?? null) : null;
      setPlanEntrada(pe ? { ticker: tk, direccion: p.direccion, plan: pe } : null);
      if (pe && pe.partes > 1) usarAcciones(pe.tramos[0].acciones, Number(p.precio_entrada) || 0.01);
      setSl(Math.max(0, Number(p.sl) || 0));
      setTp(Math.max(0, Number(p.tp) || 0));
      setMarcoPlan(p.marco || '5m');
      setSetupPlan(p.setup || '');
      setEntradaTs((esFicticiaReplay && replayTsIso) || p.entrada_ts || null);
      setCapDispPlan(res.capital_disponible);
      setFeedback(null);
    } catch {
      // Si se abortó o el motor no tiene plan para ese ticker, se ignora sin pisar el estado vigente.
    } finally {
      if (abortPlanRef.current === ctrl) setCargandoPlan(false);
    }
  };

  // Al encender o apagar 💼 Gestión de Riesgo se vuelve a pedir: sin ella no hay entrada por partes.
  const porPartes = conPlanEntrada && gestionRiesgoActiva;
  useEffect(() => {
    if (ticker) void cargarPlan(ticker);
    return () => {
      abortPlanRef.current?.abort();
    };
  }, [ticker, esFicticiaReplay, replayTsIso, porPartes]); // eslint-disable-line react-hooks/exhaustive-deps

  // Recalcula cantidad cuando se define por Monto ($)
  useEffect(() => {
    if (modoTamano !== 'Monto ($)' || entrada <= 0 || montoUsd <= 0) {
      setCaptionMonto(null);
      setErrorMonto(null);
      return;
    }
    const ctrl = new AbortController();
    calcularTamanoDesdeMonto(montoUsd, entrada, ctrl.signal)
      .then((r) => {
        if (ctrl.signal.aborted) return;
        setCantidad(r.cantidad);
        setCaptionMonto(r.caption);
        setErrorMonto(r.error);
      })
      .catch(() => {});
    return () => ctrl.abort();
  }, [modoTamano, montoUsd, entrada]);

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

  const delActivo = abiertas.filter((p) => p.ticker === ticker);
  const mismaDir = delActivo.filter((p) => (p.direccion === 'COMPRA') === (direccion === 'LONG'));
  // Si tienes varias, se suma a la que aún tiene partes pendientes (o a la última que abriste).
  const destino = mismaDir.find((p) => p.siguiente) ?? mismaDir[mismaDir.length - 1] ?? null;
  const sumando = sumar && destino !== null;
  // Solo vale para el activo y la dirección con los que se calculó, y no al sumar a otra posición.
  const planVigente =
    porPartes && !sumando && planEntrada?.ticker === ticker && planEntrada.direccion === direccion ? planEntrada.plan : null;
  const inversion = entrada * cantidad;
  const topeOp = (capitalCuenta * exposicionMaxPct) / 100;
  const bloqueadoHorario = !enHorarioRegular && !fueraMercado;
  const bloqueadoLimite = !esFicticiaReplay && limiteDiarioAlcanzado && !forzarLimite;

  const enviar = async () => {
    if (!ticker || guardando) return;
    setGuardando(true);
    setFeedback(null);
    try {
      const res = await registrarPosicion({
        origen: 'radar',
        ticker,
        direccion,
        precio_entrada: entrada,
        cantidad: modoTamano === 'Acciones' ? cantidad : null,
        monto_usd: modoTamano === 'Monto ($)' ? montoUsd : null,
        sl: sl > 0 ? sl : null,
        tp: tp > 0 ? tp : null,
        marco: marcoPlan,
        setup: setupPlan,
        entrada_ts: (esFicticiaReplay && replayTsIso) || entradaTs,
        ficticia: esFicticiaReplay,
        ignorar_limites_riesgo: forzarRiesgo,
        permitir_fuera_mercado: fueraMercado,
        permitir_duplicado: false,
        plan_entrada: planVigente,
        promediar_pos_id: sumando ? destino.id : null,
      });
      setSumar(false);
      setFeedback({
        nivel: 'success',
        texto: res.mensaje || `✅ Posición ${ticker} (${direccion}) registrada (@ $${entrada.toFixed(2)}).`,
      });
      window.dispatchEvent(new CustomEvent('warren:config-actualizada'));
      avisarPosicionesCambiadas();
      onRegistrada?.();
    } catch (e) {
      setFeedback({
        nivel: 'error',
        texto: e instanceof Error ? e.message : 'No se pudo registrar la posición.',
      });
    } finally {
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
          data={opciones.map((o) => ({ value: o.ticker, label: `${o.ticker} — ${o.veredicto}` }))}
          value={ticker}
          onChange={(v) => v && setTicker(v)}
        />
        <div>
          <Text size="xs" fw={500} mb={4}>
            Definir tamaño por:
          </Text>
          <SegmentedControl
            size="xs"
            value={modoTamano}
            onChange={(v) => setModoTamano(v as 'Acciones' | 'Monto ($)')}
            data={['Acciones', 'Monto ($)']}
          />
        </div>
      </Group>

      <SimpleGrid cols={{ base: 2, sm: 5 }} spacing="xs">
        <Select
          label="Dir."
          size="xs"
          data={['LONG', 'SHORT']}
          value={direccion}
          allowDeselect={false}
          onChange={(v) => {
            if (v === 'LONG' || v === 'SHORT') {
              setDireccion(v);
              void cargarPlan(ticker, v);
            }
          }}
        />
        <NumberInput
          label="Entrada ($)"
          size="xs"
          min={0.01}
          step={0.05}
          decimalScale={2}
          fixedDecimalScale
          value={entrada}
          onChange={(v) => setEntrada(Number(v) || 0.01)}
        />
        {modoTamano === 'Acciones' ? (
          <NumberInput
            label="Acciones"
            size="xs"
            min={permitirFraccionadas ? 0.0001 : 1}
            step={permitirFraccionadas ? 0.5 : 1}
            decimalScale={permitirFraccionadas ? 4 : 0}
            value={cantidad}
            onChange={(v) => setCantidad(Number(v) || 0)}
          />
        ) : (
          <NumberInput
            label="Monto ($)"
            size="xs"
            min={1}
            step={100}
            decimalScale={2}
            value={montoUsd}
            onChange={(v) => setMontoUsd(Number(v) || 0)}
            error={errorMonto ?? undefined}
          />
        )}
        <NumberInput
          label="SL ($ · 0=sin SL)"
          size="xs"
          min={0}
          step={0.05}
          decimalScale={2}
          fixedDecimalScale
          value={sl}
          onChange={(v) => setSl(Number(v) || 0)}
        />
        <NumberInput
          label="TP ($ · 0=sin TP)"
          size="xs"
          min={0}
          step={0.05}
          decimalScale={2}
          fixedDecimalScale
          value={tp}
          onChange={(v) => setTp(Number(v) || 0)}
        />
      </SimpleGrid>

      <PlanEntradaLinea plan={planVigente} cantidad={cantidad} onUsar={(acc) => usarAcciones(acc, entrada)} />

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
              label={`Sumar a la que tengo (${accionesTexto(Number(destino.cantidad))} acc. @ $${Number(destino.precio_entrada).toFixed(2)}): conserva su Stop y objetivo`}
              checked={sumar}
              onChange={(e) => setSumar(e.currentTarget.checked)}
            />
          ) : null}
        </Alert>
      )}

      {gestionRiesgoActiva && (
        <Text size="xs" c="dimmed">
          💵 Inversión: <b>${inversion.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</b>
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

      {!enHorarioRegular && (
        <Stack gap={4}>
          <Alert color="yellow" variant="light" p="xs">
            <Text size="xs">🕒 {motivoHorario || 'Fuera de horario regular de mercado (L–V 09:30–16:00 NY).'}</Text>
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
        disabled={cargandoPlan || Boolean(errorMonto) || bloqueadoHorario || bloqueadoLimite}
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
