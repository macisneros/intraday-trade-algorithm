import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Alert,
  Badge,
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
import { obtenerGrafico, obtenerRadar } from '../api/cliente';
import { MARCOS_TEMPORALES, type GraficoResponse, type RadarResponse } from '../api/tipos';
import { useEventosWs } from '../api/useEventosWs';
import { TablaRadar } from '../radar/TablaRadar';
import { cuentaAtras } from './formato';
import { GraficoVelas, type CapasGrafico, type GraficoInferior } from './GraficoVelas';

const CLAVE_PREFS = 'warren.grafico';
const REFRESCO_MS = 60_000;
const MODOS = ['Todos los activos', 'Favoritos', 'Lista personalizada'] as const;
type Modo = (typeof MODOS)[number];
// Columnas del resumen del activo (las mismas que muestra Streamlit encima de la gráfica).
const COLS_RESUMEN = ['Ticker', 'Veredicto', 'Confluencia', 'Setup', 'Regimen', 'Divergencia', 'Ext_ATR', 'Espacio', 'Prob_1R', 'Impulso', 'RVOL', 'ATR', 'SL', 'TP'];

const AYUDA_HTF =
  'Dibuja el máximo o mínimo del día anterior (1D), de la semana anterior (1W) o del mes anterior (1M) cuando ' +
  'el precio está a 3 ATR o menos. Por encima del precio es Resistencia; por debajo, Soporte. Es informativo: ' +
  'en las simulaciones el precio no rebota más en estos niveles que en otros sitios.';
const AYUDA_PERFIL =
  'Muestra a la derecha de las velas cuánto volumen se negoció en cada precio en las últimas 120 velas (en 5m–4h, ' +
  'solo horario normal 9:30–16:00, con velas de 5m). POC (amarillo) es el precio con más volumen; VAH–VAL (azul) ' +
  'es la zona donde se hizo el 70% del volumen.';

interface Prefs {
  marco: string;
  modo: Modo;
  ticker: string;
  lista: string[];
  nivelesHtf: boolean;
  perfil: boolean;
  capas: CapasGrafico;
  inferior: GraficoInferior;
}

const DEFECTO: Prefs = {
  marco: '5m',
  modo: 'Todos los activos',
  ticker: '',
  lista: [],
  nivelesHtf: true,
  perfil: false,
  capas: { vwap: false, bandas: false, ema9: false, ema21: false, supertrend: false },
  inferior: 'volumen',
};

function prefsIniciales(): Prefs {
  try {
    const p = JSON.parse(window.localStorage.getItem(CLAVE_PREFS) ?? '{}') as Partial<Prefs>;
    return {
      marco: (MARCOS_TEMPORALES as readonly string[]).includes(String(p.marco)) ? String(p.marco) : DEFECTO.marco,
      modo: (MODOS as readonly string[]).includes(String(p.modo)) ? (p.modo as Modo) : DEFECTO.modo,
      ticker: typeof p.ticker === 'string' ? p.ticker : '',
      lista: Array.isArray(p.lista) ? p.lista.map(String) : [],
      nivelesHtf: p.nivelesHtf ?? true,
      perfil: Boolean(p.perfil),
      capas: { ...DEFECTO.capas, ...(p.capas ?? {}) },
      inferior: p.inferior === 'squeeze' ? 'squeeze' : 'volumen',
    };
  } catch {
    return DEFECTO;
  }
}

export function GraficoEstructura({ versionAjustes = 0 }: { versionAjustes?: number }) {
  const [prefs, setPrefs] = useState<Prefs>(prefsIniciales);
  const [radar, setRadar] = useState<RadarResponse | null>(null);
  const [datos, setDatos] = useState<GraficoResponse | null>(null);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [ahora, setAhora] = useState(() => Date.now());
  const abortRef = useRef<AbortController | null>(null);

  const cambiar = (parcial: Partial<Prefs>) =>
    setPrefs((prev) => {
      const nuevo = { ...prev, ...parcial };
      try {
        window.localStorage.setItem(CLAVE_PREFS, JSON.stringify(nuevo));
      } catch {
        // Ignorado.
      }
      return nuevo;
    });

  // Activos del radar en este marco (y el resumen de cada uno).
  const cargarRadar = useCallback(async () => {
    try {
      setRadar(await obtenerRadar(prefs.marco));
    } catch {
      setRadar(null);
    }
  }, [prefs.marco]);

  const todos = useMemo(() => (radar?.filas ?? []).map((f) => String(f.Ticker ?? '')).filter(Boolean), [radar]);
  const opciones = useMemo(() => {
    if (prefs.modo === 'Favoritos') return (radar?.favoritos ?? []).filter((t) => todos.includes(t));
    if (prefs.modo === 'Lista personalizada') return prefs.lista.filter((t) => todos.includes(t));
    return todos;
  }, [prefs.modo, prefs.lista, radar, todos]);
  const ticker = opciones.includes(prefs.ticker) ? prefs.ticker : (opciones[0] ?? '');

  const cargarGrafico = useCallback(
    async (silencioso = false) => {
      if (!ticker) {
        setDatos(null);
        setCargando(false);
        return;
      }
      abortRef.current?.abort();
      const ctrl = new AbortController();
      abortRef.current = ctrl;
      if (!silencioso) setCargando(true);
      try {
        const r = await obtenerGrafico(ticker, prefs.marco, { nivelesHtf: prefs.nivelesHtf, perfilVolumen: prefs.perfil }, ctrl.signal);
        setDatos(r);
        setError(null);
      } catch (e) {
        if ((e as Error).name !== 'AbortError') setError(e instanceof Error ? e.message : 'No se pudo cargar.');
      } finally {
        if (!ctrl.signal.aborted) setCargando(false);
      }
    },
    [ticker, prefs.marco, prefs.nivelesHtf, prefs.perfil],
  );

  useEffect(() => {
    void cargarRadar();
  }, [cargarRadar]);
  useEffect(() => {
    void cargarGrafico();
    const id = window.setInterval(() => {
      void cargarRadar();
      void cargarGrafico(true);
    }, REFRESCO_MS);
    return () => {
      window.clearInterval(id);
      abortRef.current?.abort();
    };
  }, [cargarGrafico, cargarRadar]);
  useEffect(() => {
    const id = window.setInterval(() => setAhora(Date.now()), 1000);
    return () => window.clearInterval(id);
  }, []);

  // Tras guardar ajustes (p. ej. otra lista de activos): ahora y otra vez cuando el motor ya reevaluó (~3 s).
  useEffect(() => {
    if (!versionAjustes) return;
    void cargarRadar();
    const id = window.setTimeout(() => void cargarRadar(), 5000);
    return () => window.clearTimeout(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [versionAjustes]);

  useEventosWs({
    onCuadroActualizado: () => {
      void cargarRadar();
      void cargarGrafico(true);
    },
  });

  const filaResumen = useMemo(() => (radar?.filas ?? []).filter((f) => String(f.Ticker) === ticker), [radar, ticker]);
  const colsResumen = useMemo(
    () => (radar?.columnas ?? []).filter((c) => COLS_RESUMEN.includes(c.id)).sort((a, b) => COLS_RESUMEN.indexOf(a.id) - COLS_RESUMEN.indexOf(b.id)),
    [radar],
  );
  const restante = cuentaAtras(datos?.cierre_vela_ms ?? null, ahora);
  const esSwing = datos?.es_swing ?? ['4h', '1D', '1W'].includes(prefs.marco);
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
        <SegmentedControl
          size="xs"
          data={[...MARCOS_TEMPORALES]}
          value={prefs.marco}
          onChange={(m) => cambiar({ marco: m })}
          aria-label="Marco temporal"
        />
      </Group>

      <Group align="flex-end" gap="md" wrap="wrap">
        <Stack gap={4}>
          <Text size="sm" fw={500}>
            Modo de selección de activo:
          </Text>
          <SegmentedControl data={[...MODOS]} value={prefs.modo} onChange={(m) => cambiar({ modo: m as Modo })} aria-label="Modo de selección de activo" />
        </Stack>
        {prefs.modo === 'Lista personalizada' ? (
          <MultiSelect
            label="Lista de activos para graficar:"
            placeholder="Elige activos…"
            data={todos}
            value={prefs.lista}
            onChange={(v) => cambiar({ lista: v })}
            searchable
            style={{ flex: 1, minWidth: 260 }}
          />
        ) : null}
        <Select
          label="Selecciona el Activo:"
          data={opciones}
          value={ticker || null}
          onChange={(v) => v && cambiar({ ticker: v })}
          searchable
          allowDeselect={false}
          w={160}
          disabled={!opciones.length}
        />
        {cargando ? <Loader size="xs" mb={10} /> : null}
      </Group>

      {prefs.modo === 'Favoritos' && radar && !opciones.length ? (
        <Alert color="blue" variant="light">
          No tienes activos en ⭐ Favoritos disponibles en este marco temporal. Puedes agregarlos en 1️⃣ Radar y Decisión.
        </Alert>
      ) : null}
      {prefs.modo === 'Lista personalizada' && !opciones.length ? (
        <Alert color="blue" variant="light">
          Selecciona uno o más activos en la lista.
        </Alert>
      ) : null}

      {filaResumen.length && colsResumen.length && radar ? (
        <TablaRadar
          columnas={colsResumen}
          filas={filaResumen}
          umbralEspacioPct={radar.umbral_espacio_pct}
          umbralEspacioAtr={radar.umbral_espacio_atr}
          etiqueta="Resumen del activo"
        />
      ) : null}

      <Group gap="lg" wrap="wrap">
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

      {datos?.disponible ? (
        <GraficoVelas datos={datos} capas={prefs.capas} inferior={prefs.inferior} nivelesHtf={prefs.nivelesHtf} perfil={prefs.perfil} />
      ) : null}

      <Group align="flex-end" gap="sm">
        <Select
          label="Gráfico inferior:"
          w={260}
          allowDeselect={false}
          value={prefs.inferior}
          onChange={(v) => v && cambiar({ inferior: v as GraficoInferior })}
          data={[
            { value: 'volumen', label: 'Volumen' },
            { value: 'squeeze', label: 'TTM Squeeze Momentum' },
            { value: 'votos', label: 'Votos por vela (en Streamlit por ahora)', disabled: true },
            { value: 'confluencia', label: 'Confluencia (EMA) (en Streamlit por ahora)', disabled: true },
          ]}
        />
        <Text size="xs" c="dimmed" mb={8}>
          Los avisos de quiebre, divergencia y desaceleración de esta pestaña siguen en Streamlit por ahora.
        </Text>
      </Group>
    </Stack>
  );
}
