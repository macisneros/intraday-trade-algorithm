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
} from '../api/tipos';
import { EditorCondicionesCierre } from './EditorCondicionesCierre';
import { PlantillaCierre } from './PlantillaCierre';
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
  onExito: (mensaje: string) => void;
  onError: (mensaje: string) => void;
}) {
  const [ficticia, setFicticia] = useState(false);
  const [origen, setOrigen] = useState<'radar' | 'manual'>(tickersRadar.length ? 'radar' : 'manual');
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

  const [condiciones, setCondiciones] = useState<CondicionesCierre>(condDefault ?? CONDICIONES_CIERRE_DEFECTO);
  const [modoExistente, setModoExistente] = useState<'separada' | 'promediar'>('separada');
  const [promediarId, setPromediarId] = useState<string>('');

  const [forzarRiesgo, setForzarRiesgo] = useState(false);
  const [fueraMercado, setFueraMercado] = useState(false);
  const [forzarLimiteDiario, setForzarLimiteDiario] = useState(false);

  const [calcMonto, setCalcMonto] = useState<CalculoTamanoResponse | null>(null);
  const [enviando, setEnviando] = useState(false);

  useEffect(() => {
    if (!tickerRadar && tickersRadar.length > 0) {
      setTickerRadar(tickersRadar[0].ticker);
    }
  }, [tickerRadar, tickersRadar]);

  useEffect(() => {
    if (!fechaNy && horarioMercado?.fecha_default) setFechaNy(horarioMercado.fecha_default);
    if (!horaNy && horarioMercado?.hora_default) setHoraNy(horarioMercado.hora_default);
  }, [fechaNy, horaNy, horarioMercado]);

  // Cargar plan sugerido al elegir ticker del radar o cambiar dirección/ficticia en modo radar
  useEffect(() => {
    if (origen !== 'radar' || !tickerRadar) return;
    const ctrl = new AbortController();
    obtenerPlanRadar(tickerRadar, undefined, ficticia, ctrl.signal)
      .then((res) => {
        if (ctrl.signal.aborted) return;
        const p = res.plan;
        setDireccion(p.direccion);
        setPrecioEntrada(Math.max(0.01, Number(p.precio_entrada.toFixed(2))));
        setCantidad(Math.max(0.01, p.cantidad));
        setMontoUsd(Math.max(1, Number((p.cantidad * p.precio_entrada).toFixed(2))));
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
  }, [origen, tickerRadar, ficticia]);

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

  const erroresCond = esPromediar ? [] : validarCondicionesCierre(condiciones);
  const fueraHorarioActual = Boolean(horarioMercado && !horarioMercado.en_horario_regular);
  const limiteDiarioAlcanzado = Boolean(!ficticia && limiteDiario?.alcanzado);
  const capDisp = ficticia
    ? (paramsRiesgo?.capital_disponible_ficticia ?? paramsRiesgo?.capital ?? 25000)
    : (paramsRiesgo?.capital_disponible_real ?? paramsRiesgo?.capital ?? 25000);
  const topeOp = paramsRiesgo ? paramsRiesgo.capital * (paramsRiesgo.exposicion_max_pct / 100) : 12500;

  const cambiarDireccionRadar = async (dirNueva: 'LONG' | 'SHORT') => {
    setDireccion(dirNueva);
    if (origen !== 'radar' || !tickerRadar) return;
    try {
      const res = await obtenerPlanRadar(tickerRadar, dirNueva, ficticia);
      const p = res.plan;
      setSl(Math.max(0, Number(p.sl.toFixed(2))));
      setTp(Math.max(0, Number(p.tp.toFixed(2))));
      setCantidad(Math.max(0.01, p.cantidad));
      setMontoUsd(Math.max(1, Number((p.cantidad * p.precio_entrada).toFixed(2))));
    } catch {
      // Ignorado.
    }
  };

  const enviar = async () => {
    setEnviando(true);
    try {
      const entradaTs =
        origen === 'radar'
          ? entradaTsRadar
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
        ficticia,
        condiciones_cierre: esPromediar ? null : condiciones,
        promediar_pos_id: esPromediar && posProm ? posProm.id : null,
        ignorar_limites_riesgo: forzarRiesgo,
        permitir_fuera_mercado: fueraMercado || origen === 'manual',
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
      onExito(r.mensaje);
    } catch (e) {
      onError(e instanceof Error ? e.message : 'No se pudo registrar la posición.');
    } finally {
      setEnviando(false);
    }
  };

  const botonDeshabilitado =
    !tickerActivo ||
    precioEntrada <= 0 ||
    (modoTamano === 'Monto ($)' ? Boolean(calcMonto?.error) || montoUsd <= 0 : cantidad <= 0) ||
    erroresCond.length > 0 ||
    (origen === 'radar' && fueraHorarioActual && !fueraMercado) ||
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
                  <Radio value="radar" label="Desde señal / radar" disabled={!tickersRadar.length} />
                  <Radio value="manual" label="Entrada manual (ticker y fecha/hora)" />
                </Group>
              </Radio.Group>

              <Checkbox
                label="🧪 Marcar como posición Ficticia (simulación / backtesting)"
                checked={ficticia}
                onChange={(e) => setFicticia(e.currentTarget.checked)}
                mt="md"
              />
            </Group>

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
                onChange={(v) => setPrecioEntrada(typeof v === 'number' ? v : 0.01)}
                size="xs"
              />

              {modoTamano === 'Monto ($)' ? (
                <NumberInput
                  label="Inversión ($)"
                  min={1}
                  step={50}
                  decimalScale={2}
                  value={montoUsd}
                  onChange={(v) => setMontoUsd(typeof v === 'number' ? v : 1)}
                  size="xs"
                />
              ) : (
                <NumberInput
                  label="Cantidad"
                  min={0.0001}
                  step={1}
                  decimalScale={2}
                  value={cantidad}
                  onChange={(v) => setCantidad(typeof v === 'number' ? v : 1)}
                  size="xs"
                />
              )}

              <NumberInput
                label="SL ($ · 0=sin SL)"
                min={0}
                step={0.05}
                decimalScale={2}
                value={sl}
                onChange={(v) => setSl(typeof v === 'number' ? v : 0)}
                size="xs"
              />
              <NumberInput
                label="TP ($ · 0=sin TP)"
                min={0}
                step={0.05}
                decimalScale={2}
                value={tp}
                onChange={(v) => setTp(typeof v === 'number' ? v : 0)}
                size="xs"
              />
            </SimpleGrid>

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
              <Text size="xs" c="dimmed">
                💵 Inversión{esPromediar ? ' extra' : ''}: <b>{fmtPrecio(precioEntrada * qtyEfectiva)}</b> ·{' '}
                {ficticia ? 'Disponible (ficticio)' : 'Disponible'}: <b>{fmtPrecio(capDisp)}</b> · Tope/op (
                {Math.round(paramsRiesgo.exposicion_max_pct)}%): <b>{fmtPrecio(topeOp)}</b>
              </Text>
            ) : null}

            <Checkbox
              size="xs"
              label="Forzar registro superando límites de Gestión de Riesgo / Capital (orden ya ejecutada en bróker)"
              checked={forzarRiesgo}
              onChange={(e) => setForzarRiesgo(e.currentTarget.checked)}
            />

            {fueraHorarioActual ? (
              <Stack gap={6}>
                <Alert color="orange" variant="light" py={6}>
                  🕒 {horarioMercado?.motivo}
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
                  🛑 Límite de pérdida diaria alcanzado: {(limiteDiario?.motivos ?? []).join(' · ')}.
                </Alert>
                <Checkbox
                  size="xs"
                  label="Confirmo abrir/promediar pese a haber alcanzado el límite de pérdida diaria"
                  checked={forzarLimiteDiario}
                  onChange={(e) => setForzarLimiteDiario(e.currentTarget.checked)}
                />
              </Stack>
            ) : null}

            {!esPromediar ? (
              <EditorCondicionesCierre
                valor={condiciones}
                onChange={setCondiciones}
                direccion={direccion}
                marcoDefault={marco}
                marcos={marcosCondicion}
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

            <Button loading={enviando} disabled={botonDeshabilitado} onClick={() => void enviar()}>
              {labelBoton}
            </Button>
          </Stack>
        </Accordion.Panel>
      </Accordion.Item>
    </Accordion>
  );
}
