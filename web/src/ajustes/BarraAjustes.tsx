import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import {
  Accordion,
  ActionIcon,
  Alert,
  Badge,
  Button,
  Divider,
  Group,
  Loader,
  NumberInput,
  Paper,
  SegmentedControl,
  Select,
  Stack,
  Switch,
  Text,
  TextInput,
  Tooltip,
} from '@mantine/core';
import { ErrorApi, guardarAjustes, obtenerConfig, validarTickers } from '../api/cliente';
import {
  MARCOS,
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

interface Props {
  /** Se llama tras guardar, para que las pantallas vuelvan a pedir sus datos. */
  onGuardado?: () => void;
}

type Feedback = { nivel: 'success' | 'warning' | 'error' | 'info'; texto: string } | null;

const COLOR_FEEDBACK = { success: 'green', warning: 'yellow', error: 'red', info: 'blue' } as const;

function num(v: unknown, def = 0): number {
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

export function BarraAjustes({ onGuardado }: Props) {
  const [config, setConfig] = useState<Valores | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [compartidos, setCompartidos] = useState<Valores>({});
  const [stopPorMarco, setStopPorMarco] = useState<Record<string, Valores>>({});
  const [marcoStop, setMarcoStop] = useState<string>('5m');
  const [guardando, setGuardando] = useState(false);
  const [feedback, setFeedback] = useState<Feedback>(null);
  const [erroresCampo, setErroresCampo] = useState<Record<string, string>>({});
  const [textoTickers, setTextoTickers] = useState('');
  const [validandoTk, setValidandoTk] = useState(false);
  const [feedbackTk, setFeedbackTk] = useState<Feedback>(null);

  const primeraCarga = useRef(true);

  const cargar = useCallback(async () => {
    try {
      const r = await obtenerConfig();
      setConfig(r.config);
      setCompartidos(leerCompartidos(r.config));
      setStopPorMarco({});
      if (primeraCarga.current) {
        // Al abrir, el stop que se ve es el del marco que tiene Streamlit; luego se respeta tu elección.
        setMarcoStop(String(r.config.marco ?? r.marco_activo ?? '5m'));
        primeraCarga.current = false;
      }
      setErroresCampo({});
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'No se pudo leer la configuración.');
    }
  }, []);

  useEffect(() => {
    void cargar();
  }, [cargar]);

  const originalCompartidos = useMemo(() => (config ? leerCompartidos(config) : {}), [config]);
  const stopActual = useMemo(
    () => stopPorMarco[marcoStop] ?? (config ? leerStop(config, marcoStop) : {}),
    [stopPorMarco, marcoStop, config],
  );

  const cambiosCompartidos = useMemo(
    () => diferencias(originalCompartidos, compartidos),
    [originalCompartidos, compartidos],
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
  const hayCambios = Object.keys(cambiosCompartidos).length > 0 || Object.keys(cambiosStop).length > 0;

  const setC = (clave: string, valor: unknown) => setCompartidos((prev) => ({ ...prev, [clave]: valor }));
  const setS = (clave: string, valor: unknown) =>
    setStopPorMarco((prev) => ({ ...prev, [marcoStop]: { ...stopActual, [clave]: valor } }));

  const guardar = async () => {
    if (!hayCambios) return;
    setGuardando(true);
    setFeedback(null);
    setErroresCampo({});
    try {
      const marcosStop = Object.keys(cambiosStop);
      let motorAvisado = false;
      if (marcosStop.length === 0) {
        motorAvisado = (await guardarAjustes({ compartidos: cambiosCompartidos })).motor_avisado;
      } else {
        for (const [i, m] of marcosStop.entries()) {
          const r = await guardarAjustes({
            compartidos: i === 0 ? cambiosCompartidos : {},
            stop: cambiosStop[m],
            marco_stop: m,
          });
          motorAvisado = motorAvisado || r.motor_avisado;
        }
      }
      await cargar();
      setFeedback({
        nivel: 'success',
        texto: motorAvisado
          ? '✅ Configuración guardada. El motor reevaluará en unos segundos.'
          : '✅ Configuración guardada.',
      });
      onGuardado?.();
    } catch (e) {
      if (e instanceof ErrorApi && Object.keys(e.errores).length) setErroresCampo(e.errores);
      setFeedback({ nivel: 'error', texto: e instanceof Error ? e.message : 'No se pudo guardar.' });
    } finally {
      setGuardando(false);
    }
  };

  const descartar = () => {
    if (!config) return;
    setCompartidos(leerCompartidos(config));
    setStopPorMarco({});
    setErroresCampo({});
    setFeedback({ nivel: 'success', texto: '✅ Cambios descartados: se restauró la última configuración guardada.' });
  };

  const tickers = (compartidos.tickers as string[]) ?? [];

  const agregarTickers = async () => {
    const { validos, invalidos } = separarTickers(textoTickers);
    const nuevos = validos.filter((t) => !tickers.includes(t));
    const repetidos = validos.filter((t) => tickers.includes(t));
    if (!nuevos.length) {
      setFeedbackTk({
        nivel: 'info',
        texto: invalidos.length
          ? `Formato inválido: ${invalidos.join(', ')}`
          : repetidos.length
            ? `Ya están en el radar: ${repetidos.join(', ')}`
            : 'Escribe uno o más tickers.',
      });
      return;
    }
    setValidandoTk(true);
    try {
      const res = await validarTickers(nuevos);
      const ok = res.filter((r) => r.valido).map((r) => r.ticker);
      const malos = res.filter((r) => !r.valido).map((r) => `${r.ticker} (${r.motivo})`);
      if (ok.length) setC('tickers', [...tickers, ...ok]);
      const partes = [];
      if (ok.length) partes.push(`✅ Agregados: ${ok.join(', ')}`);
      if (malos.length || invalidos.length) partes.push(`No agregados: ${[...malos, ...invalidos].join(', ')}`);
      if (repetidos.length) partes.push(`Ya estaban: ${repetidos.join(', ')}`);
      setFeedbackTk({ nivel: malos.length || invalidos.length ? 'warning' : 'success', texto: partes.join(' · ') });
      setTextoTickers('');
    } catch (e) {
      setFeedbackTk({ nivel: 'error', texto: e instanceof Error ? e.message : 'No se pudieron comprobar.' });
    } finally {
      setValidandoTk(false);
    }
  };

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
  const metodo = String(stopActual.metodo_sl ?? METODOS_SL[0]);
  const vis = camposDeMetodo(metodo);
  const err = (k: string) => erroresCampo[k];
  const marcoVigente = String(config.marco ?? '5m');

  return (
    <Stack gap="sm">
      <Accordion multiple defaultValue={['cfg', 'radar', 'riesgo']} variant="separated">
        <Accordion.Item value="cfg">
          <Accordion.Control>⚙️ Configuración</Accordion.Control>
          <Accordion.Panel>
            <Stack gap="xs">
              <Text size="xs" c="dimmed">
                El marco temporal se elige en cada pantalla (en Streamlit sigue siendo {marcoVigente}).
              </Text>
              <Switch
                label="🔁 Actualizar automáticamente"
                checked={Boolean(compartidos.auto_refresh)}
                onChange={(e) => setC('auto_refresh', e.currentTarget.checked)}
              />
              <Switch
                label="💾 Guardar configuración automáticamente (Streamlit)"
                checked={Boolean(compartidos.auto_guardar_config)}
                onChange={(e) => setC('auto_guardar_config', e.currentTarget.checked)}
              />
              <Campo ayuda="Evalúa solo velas cerradas en 5m, 15m, 1h y 4h: descarta la vela aún en formación para evitar volumen parcial y repintado.">
                <Switch
                  label="🕯️ Solo velas cerradas"
                  checked={Boolean(compartidos.solo_velas_cerradas)}
                  onChange={(e) => setC('solo_velas_cerradas', e.currentTarget.checked)}
                />
              </Campo>
              <NumberInput
                label="⏱️ Margen post-cierre (seg)"
                description="Espera tras cada cierre de vela de 5m antes de descargar de Yahoo Finance."
                min={5}
                max={60}
                step={5}
                allowDecimal={false}
                disabled={!compartidos.auto_refresh}
                value={num(compartidos.sync_buffer_seg, 15)}
                onChange={(v) => setC('sync_buffer_seg', num(v, 15))}
                error={err('sync_buffer_seg')}
              />
              <Campo ayuda="Activa datos de pre-mercado y post-mercado (04:00–20:00 NY) en lugar de solo sesión regular (09:30–15:59 NY).">
                <Switch
                  label="🌙 Incluir Horario Extendido (Pre / Post)"
                  checked={Boolean(compartidos.horario_extendido)}
                  onChange={(e) => setC('horario_extendido', e.currentTarget.checked)}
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
                        disabled={tickers.length <= 1}
                        onClick={() => setC('tickers', tickers.filter((x) => x !== t))}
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
            </Stack>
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
              <NumberInput
                label="Capital de Cuenta ($)"
                min={500}
                max={5_000_000}
                step={500}
                thousandSeparator=","
                prefix="$"
                disabled={deshabRiesgo}
                value={capital}
                onChange={(v) => setC('capital', num(v, capital))}
                error={err('capital')}
              />
              <NumberInput
                label="Riesgo Máximo por Operación (%)"
                min={0.1}
                max={15}
                step={0.1}
                decimalScale={2}
                suffix="%"
                disabled={deshabRiesgo}
                value={riesgoPct}
                onChange={(v) => setC('riesgo_pct', num(v, riesgoPct))}
                error={err('riesgo_pct')}
              />
              {!deshabRiesgo && riesgoPct > 2 && (
                <Alert color="yellow" variant="light" p="xs">
                  <Text size="xs">
                    ⚠️ Arriesgar más de 2% por operación puede reducir rápido tu cuenta en una racha negativa.
                  </Text>
                </Alert>
              )}
              <NumberInput
                label="Exposición Máx. por Operación (%)"
                description="Porcentaje máximo de tu efectivo que puedes invertir en una sola operación (10% a 100%)."
                min={10}
                max={100}
                step={5}
                suffix="%"
                disabled={deshabRiesgo}
                value={exposicion}
                onChange={(v) => setC('exposicion_max_pct', num(v, exposicion))}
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
              <NumberInput
                label={`Ratio Riesgo / Beneficio (R:R) · ${marcoStop}`}
                description="Objetivo en múltiplos de R (0.5 a 10.0 en pasos de 0.5). También fija el +R de la Prob. de Éxito."
                min={0.5}
                max={10}
                step={0.5}
                decimalScale={1}
                fixedDecimalScale
                disabled={deshabRiesgo}
                value={ratio}
                onChange={(v) => setS('ratio_rr', num(v, ratio))}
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
                <NumberInput
                  label="Multiplicador ATR (SL)"
                  min={0.25}
                  max={6}
                  step={0.05}
                  decimalScale={2}
                  disabled={deshabRiesgo}
                  value={num(stopActual.mult_atr_sl, 1.5)}
                  onChange={(v) => setS('mult_atr_sl', num(v, 1.5))}
                  error={err('mult_atr_sl')}
                />
              )}
              {vis.pctFijo && (
                <NumberInput
                  label="Distancia Fija SL (%)"
                  min={0.05}
                  max={10}
                  step={0.05}
                  decimalScale={2}
                  suffix="%"
                  disabled={deshabRiesgo}
                  value={num(stopActual.sl_pct_fijo, 0.5)}
                  onChange={(v) => setS('sl_pct_fijo', num(v, 0.5))}
                  error={err('sl_pct_fijo')}
                />
              )}
              {vis.lookback && (
                <NumberInput
                  label="Velas de Referencia (Lookback)"
                  min={5}
                  max={100}
                  step={1}
                  allowDecimal={false}
                  disabled={deshabRiesgo}
                  value={num(stopActual.lookback_estructura_sl, 20)}
                  onChange={(v) => setS('lookback_estructura_sl', num(v, 20))}
                  error={err('lookback_estructura_sl')}
                />
              )}
              {vis.multRango && (
                <NumberInput
                  label={vis.etiquetaMultRango}
                  min={0.25}
                  max={4}
                  step={0.05}
                  decimalScale={2}
                  disabled={deshabRiesgo}
                  value={num(stopActual.mult_rango_sl, 1)}
                  onChange={(v) => setS('mult_rango_sl', num(v, 1))}
                  error={err('mult_rango_sl')}
                />
              )}
              {vis.piso && (
                <Group gap="xs" align="flex-start" wrap="nowrap">
                  <NumberInput
                    label={stopActual.tipo_piso_sl === '$' ? 'Piso Mínimo SL ($)' : 'Piso Mínimo SL (%)'}
                    description="Piso mínimo aplicado a la distancia del Stop Loss."
                    min={0}
                    max={10000}
                    step={stopActual.tipo_piso_sl === '$' ? 0.1 : 0.05}
                    decimalScale={2}
                    disabled={deshabRiesgo}
                    value={num(stopActual.piso_sl_pct, 0.2)}
                    onChange={(v) => setS('piso_sl_pct', num(v, 0))}
                    error={err('piso_sl_pct')}
                    style={{ flex: 3 }}
                  />
                  <Select
                    label="Tipo"
                    data={['%', '$']}
                    value={String(stopActual.tipo_piso_sl ?? '%')}
                    onChange={(v) => v && setS('tipo_piso_sl', v)}
                    allowDeselect={false}
                    disabled={deshabRiesgo}
                    style={{ flex: 1 }}
                  />
                </Group>
              )}
              <Group gap="xs" align="flex-start" wrap="nowrap">
                <NumberInput
                  label="Delta de Seguridad SL"
                  description="Margen extra sumado a la distancia base del Stop Loss."
                  min={0}
                  max={10000}
                  step={stopActual.tipo_delta_sl === '$' ? 0.1 : 0.05}
                  decimalScale={2}
                  disabled={deshabRiesgo}
                  value={num(stopActual.delta_sl_valor, 0)}
                  onChange={(v) => setS('delta_sl_valor', num(v, 0))}
                  error={err('delta_sl_valor')}
                  style={{ flex: 3 }}
                />
                <Select
                  label="Tipo"
                  data={['%', '$']}
                  value={String(stopActual.tipo_delta_sl ?? '%')}
                  onChange={(v) => v && setS('tipo_delta_sl', v)}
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
                <NumberInput
                  label="Tope diario de pérdida"
                  min={0.1}
                  max={1_000_000}
                  step={compartidos.limite_perdida_diaria_tipo === '$' ? 50 : 0.5}
                  decimalScale={2}
                  disabled={deshabLimite}
                  value={num(compartidos.limite_perdida_diaria_valor, 2)}
                  onChange={(v) => setC('limite_perdida_diaria_valor', num(v, 2))}
                  error={err('limite_perdida_diaria_valor')}
                  style={{ flex: 3 }}
                />
                <Select
                  label="Unidad"
                  data={['%', '$']}
                  value={String(compartidos.limite_perdida_diaria_tipo ?? '%')}
                  onChange={(v) => v && setC('limite_perdida_diaria_tipo', v)}
                  allowDeselect={false}
                  disabled={deshabLimite}
                  style={{ flex: 1 }}
                />
              </Group>
              <NumberInput
                label="Máx. pérdidas seguidas hoy (0 = sin tope)"
                min={0}
                max={20}
                step={1}
                allowDecimal={false}
                disabled={deshabLimite}
                value={num(compartidos.limite_perdidas_seguidas, 0)}
                onChange={(v) => setC('limite_perdidas_seguidas', num(v, 0))}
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
                        : (capital * num(compartidos.limite_perdida_diaria_valor, 2)) / 100,
                    )}
                  </b>
                </Text>
              )}
            </Stack>
          </Accordion.Panel>
        </Accordion.Item>
      </Accordion>

      <Text size="xs" c="dimmed">
        Las demás secciones (macro, ajustes avanzados, notificaciones, alertas, grabación y presets) se siguen
        editando en Streamlit por ahora.
      </Text>

      <Paper withBorder p="xs" radius="md" className="pie-ajustes">
        <Stack gap="xs">
          {hayCambios && (
            <Text size="xs" c="yellow">
              ⚠️ Cambios sin guardar
            </Text>
          )}
          {feedback && (
            <Alert color={COLOR_FEEDBACK[feedback.nivel]} variant="light" p="xs" withCloseButton onClose={() => setFeedback(null)}>
              <Text size="xs">{feedback.texto}</Text>
            </Alert>
          )}
          <Group grow gap="xs">
            <Button variant="default" disabled={!hayCambios || guardando} onClick={descartar}>
              ↩️ Descartar cambios
            </Button>
            <Button disabled={!hayCambios} loading={guardando} onClick={() => void guardar()}>
              💾 Guardar Configuración
            </Button>
          </Group>
        </Stack>
      </Paper>
    </Stack>
  );
}
