import { useEffect, useState, type RefObject } from 'react';
import { obtenerVelaFantasma } from '../api/cliente';
import type { VelaFantasmaResponse } from '../api/tipos';
import { alCambiarPestanaVisible } from '../replay/cargaReplay';

// Yahoo cambia el precio cada ~12 s.
const REFRESCO_MS = 13_000;
// Con Yahoo caído, la API repite su último dato: pasado este tiempo ya no es «en vivo».
const MAX_ANTIGUEDAD_S = 60;

/** Vela en curso del activo a la vista, cada 13 s (en avanzado, solo con la casilla marcada; en básico, siempre) y con la pestaña visible. */
export function usePrecioEnVivo(
  activo: boolean,
  ticker: string,
  marco: string,
  /** Cambia con cada publicación de velas o cambio de ajustes. */
  version: string,
  caja: RefObject<HTMLElement | null>,
): { vivo: VelaFantasmaResponse | null; aviso: string; /** No se pudo leer: no es solo que la bolsa esté cerrada. */ fallo: boolean } {
  const [res, setRes] = useState<VelaFantasmaResponse | null>(null);
  const [fallo, setFallo] = useState(false);

  useEffect(() => {
    if (!activo || !ticker) {
      setRes(null); // al volver a ponerlo no se enseña el precio de antes
      setFallo(false);
      return;
    }
    let ctrl: AbortController | null = null;
    let ultima = Date.now();
    let saltada = false;
    // Con el navegador en otra pestaña se sigue pidiendo (para el título), pero el navegador espacia las lecturas: al
    // volver, se lee otra vez.
    let estuvoOculta = false;
    const pedir = async () => {
      // Con otra pestaña de la app o del navegador a la vista sigue: el precio va también en el título de la pestaña.
      if (!caja.current) {
        saltada = true;
        return;
      }
      saltada = false;
      if (document.hidden) estuvoOculta = true;
      ultima = Date.now();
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
    // Al volver a la app o a la pestaña tras un rato: el precio que quedó ya no es el de ahora.
    const alVolver = () => {
      if (document.hidden) {
        estuvoOculta = true;
        return;
      }
      const vieja = saltada || Date.now() - ultima >= REFRESCO_MS + 2000;
      if (!vieja && !estuvoOculta) return;
      estuvoOculta = false;
      if (vieja) setRes(null);
      void pedir();
    };
    void pedir();
    document.addEventListener('visibilitychange', alVolver);
    const dejar = alCambiarPestanaVisible(() => window.setTimeout(alVolver, 0));
    const id = window.setInterval(() => void pedir(), REFRESCO_MS);
    return () => {
      window.clearInterval(id);
      document.removeEventListener('visibilitychange', alVolver);
      dejar();
      ctrl?.abort();
    };
  }, [activo, ticker, marco, version, caja]);

  if (!activo) return { vivo: null, aviso: '', fallo: false };
  if (fallo) return { vivo: null, aviso: 'No se pudo leer el precio en vivo; se reintenta solo.', fallo: true };
  if (!res || res.ticker !== ticker || res.marco !== marco) return { vivo: null, aviso: 'Leyendo el precio en vivo…', fallo: false };
  if (!res.disponible) return { vivo: null, aviso: res.motivo, fallo: false };
  if (!res.en_vivo) return { vivo: null, aviso: res.motivo || 'Yahoo aún no trae la vela en curso.', fallo: false };
  if ((res.antiguedad_seg ?? 0) > MAX_ANTIGUEDAD_S) return { vivo: null, aviso: 'Yahoo no responde: se ve la última vela cerrada.', fallo: true };
  return { vivo: res, aviso: '', fallo: false };
}
