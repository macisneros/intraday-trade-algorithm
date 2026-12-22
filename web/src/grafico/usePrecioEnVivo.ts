import { useEffect, useState, type RefObject } from 'react';
import { obtenerVelaFantasma } from '../api/cliente';
import type { VelaFantasmaResponse } from '../api/tipos';

// Yahoo cambia el precio cada ~12 s.
const REFRESCO_MS = 13_000;
// Con Yahoo caído, la API repite su último dato: pasado este tiempo ya no es «en vivo».
const MAX_ANTIGUEDAD_S = 60;

/** Vela en curso del activo a la vista, cada 13 s (solo con la casilla marcada y la pestaña visible). */
export function usePrecioEnVivo(
  activo: boolean,
  ticker: string,
  marco: string,
  /** Cambia con cada publicación de velas o cambio de ajustes. */
  version: string,
  caja: RefObject<HTMLElement | null>,
): { vivo: VelaFantasmaResponse | null; aviso: string } {
  const [res, setRes] = useState<VelaFantasmaResponse | null>(null);
  const [fallo, setFallo] = useState(false);

  useEffect(() => {
    if (!activo || !ticker) return;
    let ctrl: AbortController | null = null;
    const pedir = async () => {
      if (document.hidden || !caja.current?.offsetParent) return;
      ctrl?.abort();
      const c = new AbortController();
      ctrl = c;
      try {
        const r = await obtenerVelaFantasma(ticker, marco, null, c.signal);
        if (c.signal.aborted) return;
        setRes(r);
        setFallo(false);
      } catch {
        if (!c.signal.aborted) setFallo(true);
      }
    };
    void pedir();
    const id = window.setInterval(() => void pedir(), REFRESCO_MS);
    return () => {
      window.clearInterval(id);
      ctrl?.abort();
    };
  }, [activo, ticker, marco, version, caja]);

  if (!activo) return { vivo: null, aviso: '' };
  if (fallo) return { vivo: null, aviso: 'No se pudo leer el precio en vivo; se reintenta solo.' };
  if (!res || res.ticker !== ticker || res.marco !== marco) return { vivo: null, aviso: 'Leyendo el precio en vivo…' };
  if (!res.disponible) return { vivo: null, aviso: res.motivo };
  if (!res.en_vivo) return { vivo: null, aviso: 'Yahoo aún no trae la vela en curso.' };
  if ((res.antiguedad_seg ?? 0) > MAX_ANTIGUEDAD_S) return { vivo: null, aviso: 'Yahoo no responde: se ve la última vela cerrada.' };
  return { vivo: res, aviso: '' };
}
