import { createContext, useContext, useEffect, useRef } from 'react';
import { guardarCacheTickers } from '../api/cliente';

export interface TickerCacheContextValue {
  enProveedor: boolean;
  tickers: string[];
  origen: string;
  precargada: boolean;
  version: number;
  guardar: (tickers: string[], origen: string) => Promise<string[]>;
  sincronizar: (tickers: string[]) => void;
  marcarAplicada: (idDestino: string, firma: string) => boolean;
}

export const CONTEXTO_DEFECTO: TickerCacheContextValue = {
  enProveedor: false,
  tickers: [],
  origen: '',
  precargada: false,
  version: 0,
  guardar: async (tks, orig) => {
    const r = await guardarCacheTickers(tks, orig);
    return r.tickers;
  },
  sincronizar: () => {},
  marcarAplicada: () => false,
};

export const TickerCacheContext = createContext<TickerCacheContextValue>(CONTEXTO_DEFECTO);

export function normalizarTickers(lista: readonly string[]): string[] {
  const out: string[] = [];
  const vistos = new Set<string>();
  for (const raw of lista) {
    const tk = String(raw ?? '').trim().toUpperCase();
    if (tk && !vistos.has(tk)) {
      vistos.add(tk);
      out.push(tk);
    }
  }
  return out;
}

export function useTickerCache(): TickerCacheContextValue {
  return useContext(TickerCacheContext);
}

/**
 * Equivalente a `precargar_campo_cache` en Streamlit: si «📋 Tickers precargados (caché)»
 * está activo, rellena el campo una vez al abrir o cuando se guarda una caché nueva,
 * respetando después las ediciones manuales del usuario.
 */
export function usePrecargarCache(
  idDestino: string,
  {
    opciones,
    disabled = false,
    onAplicar,
  }: {
    opciones?: readonly string[];
    disabled?: boolean;
    onAplicar: (tickers: string[]) => void;
  },
): void {
  const { enProveedor, tickers, precargada, version, marcarAplicada } = useTickerCache();
  const onAplicarRef = useRef(onAplicar);
  onAplicarRef.current = onAplicar;
  const claveOpciones = opciones ? opciones.join(',') : '*';

  useEffect(() => {
    if (!enProveedor || disabled || !precargada || tickers.length === 0) return;
    const setOpc = opciones ? new Set(opciones.map((o) => String(o).trim().toUpperCase())) : null;
    const aplicables = setOpc ? tickers.filter((t) => setOpc.has(t)) : [...tickers];
    if (aplicables.length === 0) return;
    const firma = `${version}|${tickers.join(',')}`;
    if (!marcarAplicada(idDestino, firma)) return;
    onAplicarRef.current(aplicables);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [enProveedor, disabled, precargada, tickers, version, idDestino, claveOpciones, marcarAplicada]);
}
