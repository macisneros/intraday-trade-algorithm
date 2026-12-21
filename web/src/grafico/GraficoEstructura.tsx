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
import { type AvisoGrafico, type GraficoResponse, type RadarResponse } from '../api/tipos';
import { useEventosWs } from '../api/useEventosWs';
import { BotonCargarCache } from '../cache/TickerCache';
import { usePrecargarCache } from '../cache/useTickerCache';
import { TablaRadar } from '../radar/TablaRadar';
import { cuentaAtras } from './formato';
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

interface Prefs {
  modo: Modo;
  ticker: string;
  lista: string[];
  nivelesHtf: boolean;
  perfil: boolean;
  soloActivoAvisos: boolean;
  capas: CapasGrafico;
  inferior: GraficoInferior;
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
    };
  } catch {
    return DEFECTO;
  }
}

export function GraficoEstructura({ versionAjustes = 0 }: { versionAjustes?: number }) {
  const [prefs, setPrefs] = useState<Prefs>(prefsIniciales);
  const { marco } = useMarcoGlobal();
  const [radar, setRadar] = useState<RadarResponse | null>(null);
  const [datos, setDatos] = useState<GraficoResponse | null>(null);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [ahora, setAhora] = useState(() => Date.now());
  const [desdeFecha, setDesdeFecha] = useState<string>('');
  const [desdeHora, setDesdeHora] = useState<string>('');
  const [hastaFecha, setHastaFecha] = useState<string>('');
  const [hastaHora, setHastaHora] = useState<string>('');
  const abortRef = useRef<AbortController | null>(null);
  // Petición en curso: una recarga automática no la corta (en Replay, un instante nuevo tarda unos segundos).
  const enCursoRef = useRef(false);

  // Carga inicial de Lista personalizada compartida con Streamlit en `.ticker_cache.json`.
  useEffect(() => {
    const ctrl = new AbortController();
    obtenerListaGraficoApi(ctrl.signal)
      .then((res) => {
        if (Array.isArray(res.tickers) && res.tickers.length > 0) {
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
      setRadar(await obtenerRadar(marco));
    } catch {
      setRadar(null);
    }
  }, [marco]);

  const todos = useMemo(() => (radar?.filas ?? []).map((f) => String(f.Ticker ?? '')).filter(Boolean), [radar]);
  usePrecargarCache('tab4_grafico_lista', {
    opciones: todos,
    disabled: prefs.modo !== 'Lista personalizada',
    onAplicar: (tks) => cambiar({ lista: tks }),
  });
  const opciones = useMemo(() => {
    if (prefs.modo === 'Favoritos') return (radar?.favoritos ?? []).filter((t) => todos.includes(t));
    if (prefs.modo === 'Lista personalizada') return prefs.lista.filter((t) => todos.includes(t));
    return todos;
  }, [prefs.modo, prefs.lista, radar, todos]);
  const ticker = opciones.includes(prefs.ticker) ? prefs.ticker : (opciones[0] ?? '');

  const actualizarLista = (nuevaLista: string[]) => {
    const activo = nuevaLista.includes(ticker) ? ticker : (nuevaLista[0] ?? '');
    cambiar({ lista: nuevaLista, ...(prefs.modo === 'Lista personalizada' && activo ? { ticker: activo } : {}) });
    void guardarListaGraficoApi(nuevaLista, activo).catch(() => {});
  };

  const cargarGrafico = useCallback(
    async (silencioso = false) => {
      if (!ticker) {
        setDatos(null);
        setCargando(false);
        return;
      }
      if (silencioso && enCursoRef.current) return;
      abortRef.current?.abort();
      const ctrl = new AbortController();
      abortRef.current = ctrl;
      enCursoRef.current = true;
      if (!silencioso) setCargando(true);
      try {
        const r = await obtenerGrafico(
          ticker,
          marco,
          {
            nivelesHtf: prefs.nivelesHtf,
            perfilVolumen: prefs.perfil,
            inferior: prefs.inferior,
            soloActivoAvisos: prefs.soloActivoAvisos,
            activosAvisos: prefs.soloActivoAvisos ? [ticker] : opciones,
            desdeFecha: desdeFecha || undefined,
            desdeHora: desdeHora || undefined,
            hastaFecha: hastaFecha || undefined,
            hastaHora: hastaHora || undefined,
          },
          ctrl.signal,
        );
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
    try {
      await cerrarAvisoGraficoApi({ tipo: av.tipo, clave: av.clave, valor: av.valor });
    } catch {
      // Si falla, la siguiente recarga restaurará el estado desde disco.
    }
  };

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
    // Las velas también: al avanzar en Replay el gráfico debe mostrar el nuevo instante.
    void cargarGrafico(false);
    const id = window.setTimeout(() => {
      void cargarRadar();
      void cargarGrafico(true);
    }, 5000);
    return () => window.clearTimeout(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [versionAjustes]);

  useEventosWs({
    onCuadroActualizado: () => {
      void cargarRadar();
      void cargarGrafico(true);
    },
  });

  const filaResumen = useMemo(() => {
    const base = (radar?.resumen_filas ?? radar?.filas ?? []).filter((f) => String(f.Ticker) === ticker);
    if (!base.length) return base;
    const f = { ...base[0] };
    const espUsd = datos?.espacio_usd;
    const rEsp = datos?.r_espacio;
    if (typeof espUsd === 'number' && espUsd > 0 && typeof f.Espacio === 'string' && f.Espacio.trim() && f.Espacio !== '-') {
      let txt = f.Espacio;
      if (typeof rEsp === 'number' && rEsp > 0 && /\d+(?:\.\d+)?R \(/.test(txt)) {
        txt = txt.replace(/\d+(?:\.\d+)?R \(/, `${(espUsd / rEsp).toFixed(3)}R (`);
      }
      f.Espacio = `${txt} - $${espUsd.toFixed(2)}`;
    }
    if (typeof rEsp === 'number' && rEsp > 0) {
      f.R_Espacio = `$${rEsp.toFixed(2)}`;
    }
    return [f];
  }, [radar, ticker, datos?.espacio_usd, datos?.r_espacio]);
  const colsResumen = useMemo(() => {
    const base = radar?.resumen_columnas
      ? [...radar.resumen_columnas]
      : (radar?.columnas ?? [])
          .filter((c) => COLS_RESUMEN.includes(c.id))
          .sort((a, b) => COLS_RESUMEN.indexOf(a.id) - COLS_RESUMEN.indexOf(b.id));
    if (typeof datos?.r_espacio === 'number' && datos.r_espacio > 0) {
      const idxEsp = base.findIndex((c) => c.id === 'Espacio');
      const colR = { id: 'R_Espacio', etiqueta: 'R', ayuda: AYUDA_R_ESPACIO, formato: null };
      if (idxEsp >= 0) base.splice(idxEsp + 1, 0, colR);
      else base.push(colR);
    }
    return base;
  }, [radar, datos?.r_espacio]);
  const sesionesDisp = datos?.sesiones_disponibles ?? [];
  const horasDesde = desdeFecha ? (datos?.horas_por_sesion?.[desdeFecha] ?? []) : [];
  const horasHasta = hastaFecha ? (datos?.horas_por_sesion?.[hastaFecha] ?? []) : [];
  const usarRadioRapido = prefs.modo !== 'Todos los activos' && opciones.length > 0 && opciones.length <= 12;
  const restante = cuentaAtras(datos?.cierre_vela_ms ?? null, ahora);
  const esSwing = datos?.es_swing ?? ['4h', '1D', '1W'].includes(marco);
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
        {usarRadioRapido ? (
          <Stack gap={4}>
            <Text size="sm" fw={500}>
              Selecciona el Activo:
            </Text>
            <SegmentedControl
              size="xs"
              data={opciones}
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
            disabled={!opciones.length}
          />
        )}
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

      {sesionesDisp.length > 0 && (
        <Group gap="xs" align="flex-end" wrap="wrap">
          <Select
            size="xs"
            label="Desde sesión"
            placeholder="Últimas velas"
            data={sesionesDisp}
            value={desdeFecha || null}
            onChange={(v) => {
              setDesdeFecha(v ?? '');
              setDesdeHora('');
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
              onChange={(v) => setDesdeHora(v ?? '')}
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
            onChange={(v) => {
              setHastaFecha(v ?? '');
              setHastaHora('');
            }}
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
              onChange={(v) => setHastaHora(v ?? '')}
              clearable
              w={120}
            />
          )}
          {(desdeFecha || hastaFecha) && (
            <Button
              size="compact-xs"
              variant="subtle"
              onClick={() => {
                setDesdeFecha('');
                setDesdeHora('');
                setHastaFecha('');
                setHastaHora('');
              }}
            >
              ↺ Vista actual
            </Button>
          )}
        </Group>
      )}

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

      {(datos?.avisos ?? []).length > 0 ? (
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

      {datos?.disponible ? (
        <GraficoVelas datos={datos} capas={prefs.capas} inferior={prefs.inferior} nivelesHtf={prefs.nivelesHtf} perfil={prefs.perfil} />
      ) : null}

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
    </Stack>
  );
}
