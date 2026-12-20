import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { Button, Group, NumberInput, Select, Text, Tooltip } from '@mantine/core';
import { guardarCacheTickers, obtenerCacheTickers } from '../api/cliente';
import {
  TickerCacheContext,
  normalizarTickers,
  useTickerCache,
  type TickerCacheContextValue,
} from './useTickerCache';

export function TickerCacheProvider({
  versionAjustes = 0,
  children,
}: {
  versionAjustes?: number;
  children: ReactNode;
}) {
  const [tickers, setTickers] = useState<string[]>([]);
  const [origen, setOrigen] = useState<string>('');
  const [precargada, setPrecargada] = useState<boolean>(false);
  const [version, setVersion] = useState<number>(0);
  const precargadaPrevRef = useRef<boolean>(false);
  const firmasRef = useRef<Map<string, string>>(new Map());

  const recargar = useCallback(async (signal?: AbortSignal) => {
    try {
      const r = await obtenerCacheTickers(signal);
      if (signal?.aborted) return;
      const limpios = normalizarTickers(r.tickers ?? []);
      setTickers(limpios);
      setOrigen(r.origen ?? '');
      const nuevaPrec = Boolean(r.cache_precargada);
      setPrecargada(nuevaPrec);
      // Al encender «Tickers precargados», reinicia las firmas aplicadas (como reiniciar_precarga_cache).
      if (nuevaPrec && !precargadaPrevRef.current) {
        firmasRef.current.clear();
        setVersion((v) => v + 1);
      }
      precargadaPrevRef.current = nuevaPrec;
    } catch {
      // Sin API disponible todavía: mantiene estado local.
    }
  }, []);

  useEffect(() => {
    const ctrl = new AbortController();
    void recargar(ctrl.signal);
    return () => ctrl.abort();
  }, [recargar, versionAjustes]);

  const guardar = useCallback(async (nuevos: string[], orig: string): Promise<string[]> => {
    const limpios = normalizarTickers(nuevos);
    const r = await guardarCacheTickers(limpios, orig);
    const guardados = normalizarTickers(r.tickers ?? limpios);
    setTickers(guardados);
    setOrigen(orig);
    firmasRef.current.clear();
    setVersion((v) => v + 1);
    return guardados;
  }, []);

  const sincronizar = useCallback((entrantes: string[]) => {
    const limpios = normalizarTickers(entrantes);
    setTickers((prev) => (prev.join(',') === limpios.join(',') ? prev : limpios));
  }, []);

  const marcarAplicada = useCallback((idDestino: string, firma: string): boolean => {
    if (firmasRef.current.get(idDestino) === firma) return false;
    firmasRef.current.set(idDestino, firma);
    return true;
  }, []);

  const valor = useMemo<TickerCacheContextValue>(
    () => ({
      enProveedor: true,
      tickers,
      origen,
      precargada,
      version,
      guardar,
      sincronizar,
      marcarAplicada,
    }),
    [tickers, origen, precargada, version, guardar, sincronizar, marcarAplicada],
  );

  return <TickerCacheContext.Provider value={valor}>{children}</TickerCacheContext.Provider>;
}

/**
 * Botón compacto «📋» junto a cualquier selector de tickers (`render_boton_cargar_cache`).
 */
export function BotonCargarCache({
  opciones,
  disabled = false,
  tickersFallback,
  onCargar,
  ariaLabel = 'Cargar tickers desde caché',
}: {
  opciones?: readonly string[];
  disabled?: boolean;
  /** Respaldo si el componente se monta fuera de TickerCacheProvider (ej. pruebas unitarias). */
  tickersFallback?: readonly string[];
  onCargar: (tickers: string[]) => void;
  ariaLabel?: string;
}) {
  const ctx = useTickerCache();
  const fuente =
    ctx.enProveedor && ctx.tickers.length > 0 ? ctx.tickers : normalizarTickers(tickersFallback ?? ctx.tickers);
  const setOpc = opciones ? new Set(opciones.map((o) => String(o).trim().toUpperCase())) : null;
  const aplicables = setOpc ? fuente.filter((t) => setOpc.has(t)) : fuente;
  const tooltip =
    aplicables.length > 0
      ? `Cargar tickers desde caché (${aplicables.slice(0, 8).join(', ')}${aplicables.length > 8 ? ` +${aplicables.length - 8}` : ''})`
      : 'Cargar tickers desde caché (vacía o sin activos compatibles)';

  return (
    <Tooltip label={tooltip} withArrow>
      <Button
        size="xs"
        variant="default"
        disabled={disabled || aplicables.length === 0}
        onClick={() => aplicables.length > 0 && onCargar(aplicables)}
        aria-label={ariaLabel}
        px="xs"
      >
        📋
      </Button>
    </Tooltip>
  );
}

/**
 * Barra compacta debajo de cualquier tabla (`render_barra_guardar_cache_tabla`):
 * muestra el contenido actual de la memoria caché, selector «Visibles» / «Primeros N» y botón «💾».
 */
export function BarraGuardarCache({
  tickersVisibles,
  tickersCompletos,
  origen,
  tickersCacheFallback,
  onGuardado,
}: {
  tickersVisibles: readonly string[];
  tickersCompletos?: readonly string[];
  origen: string;
  tickersCacheFallback?: readonly string[];
  onGuardado?: (tickers: string[], origen: string) => void;
}) {
  const ctx = useTickerCache();
  const [modo, setModo] = useState<'Visibles' | 'Primeros N'>('Visibles');
  const [nPrimeros, setNPrimeros] = useState<number | string>(5);
  const [guardando, setGuardando] = useState(false);
  const [cacheLocal, setCacheLocal] = useState<string[] | null>(null);

  const base = useMemo(() => {
    const vis = normalizarTickers(tickersVisibles);
    return vis.length > 0 ? vis : normalizarTickers(tickersCompletos ?? []);
  }, [tickersVisibles, tickersCompletos]);

  if (base.length === 0) return null;

  const maxN = Math.max(1, base.length);
  const numVal = typeof nPrimeros === 'number' ? nPrimeros : Number(nPrimeros);
  const nSeguro = Number.isFinite(numVal) && numVal >= 1 ? Math.min(maxN, Math.floor(numVal)) : 1;
  const valorInput = nPrimeros === '' ? '' : nSeguro;
  const objetivo = modo === 'Primeros N' ? base.slice(0, nSeguro) : base;

  const cacheActual = ctx.enProveedor
    ? ctx.tickers
    : cacheLocal ?? normalizarTickers(tickersCacheFallback ?? []);

  const guardar = async () => {
    if (objetivo.length === 0 || guardando) return;
    setGuardando(true);
    try {
      const guardados = await ctx.guardar(objetivo, origen);
      if (!ctx.enProveedor) setCacheLocal(guardados);
      onGuardado?.(guardados, origen);
    } finally {
      setGuardando(false);
    }
  };

  const muestra =
    cacheActual.slice(0, 8).join(', ') + (cacheActual.length > 8 ? ` (+${cacheActual.length - 8})` : '');

  return (
    <Group justify="space-between" align="center" gap="xs" wrap="wrap" mt={4}>
      <Text size="xs" c="dimmed" style={{ flex: 1, minWidth: 180 }}>
        {cacheActual.length > 0 ? (
          <>
            💾 Memoria caché ({cacheActual.length}): <b>{muestra}</b>
          </>
        ) : (
          <>
            💾 Caché vacía · Listo para cargar <b>{objetivo.length}</b> ticker(s).
          </>
        )}
      </Text>
      <Group gap={6} wrap="nowrap">
        <Select
          size="xs"
          w={120}
          aria-label={`Modo caché (${origen})`}
          data={['Visibles', 'Primeros N']}
          value={modo}
          onChange={(v) => v && setModo(v as 'Visibles' | 'Primeros N')}
          allowDeselect={false}
        />
        {modo === 'Primeros N' && (
          <NumberInput
            size="xs"
            w={68}
            aria-label={`Cantidad N caché (${origen})`}
            min={1}
            max={maxN}
            step={1}
            allowDecimal={false}
            value={valorInput}
            onChange={(v) => setNPrimeros(v === '' ? '' : Number(v))}
          />
        )}
        <Tooltip label={`Cargar ${objetivo.length} ticker(s) a memoria caché (${origen})`} withArrow>
          <Button
            size="xs"
            variant="default"
            px="xs"
            loading={guardando}
            disabled={objetivo.length === 0}
            onClick={() => void guardar()}
            aria-label={`Guardar en caché (${origen})`}
          >
            💾
          </Button>
        </Tooltip>
      </Group>
    </Group>
  );
}
