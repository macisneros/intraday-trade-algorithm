import { useCallback, useEffect, useRef, useState } from 'react';
import { obtenerBarridoActivos } from '../api/cliente';
import type { BarridoActivo } from '../api/tipos';

interface Guardado {
  a: BarridoActivo;
  marco: string;
  /** Ajustes e instante de Replay con los que se calculó. */
  clave: string;
  enReplay: boolean;
}

export interface ResultadoBarrido {
  a: BarridoActivo;
  /** Motivo por el que ya no vale; vacío si sigue al día. */
  caducado: string;
}

/** 📏 Barrido de los activos a la vista de una tabla. Cada tabla lleva el suyo. */
export function useBarridoTabla(marco: string, clave: string) {
  const [guardados, setGuardados] = useState<Record<string, Guardado>>({});
  const [cargando, setCargando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [info, setInfo] = useState<{ marco: string; texto: string } | null>(null);
  const [ahora, setAhora] = useState(() => Date.now());
  const ctrlRef = useRef<AbortController | null>(null);
  useEffect(() => () => ctrlRef.current?.abort(), []);
  // Al cambiar de marco, lo pedido para el anterior ya no interesa.
  useEffect(() => {
    ctrlRef.current?.abort();
    ctrlRef.current = null;
    setCargando(false);
    setError(null);
  }, [marco]);

  // Al cerrar la vela, sus resultados se atenúan solos.
  useEffect(() => {
    const proximos = Object.values(guardados)
      .filter((g) => !g.enReplay && g.a.cierra_en !== null && g.a.cierra_en * 1000 > Date.now())
      .map((g) => g.a.cierra_en! * 1000);
    if (!proximos.length) return;
    const id = window.setTimeout(() => setAhora(Date.now()), Math.min(...proximos) - Date.now() + 200);
    return () => window.clearTimeout(id);
  }, [guardados, ahora]);

  const barrer = useCallback(
    async (tickers: string[]) => {
      if (!tickers.length) return;
      ctrlRef.current?.abort();
      const ctrl = new AbortController();
      ctrlRef.current = ctrl;
      setCargando(true);
      setError(null);
      try {
        const r = await obtenerBarridoActivos(marco, tickers, ctrl.signal);
        if (ctrl.signal.aborted) return;
        setAhora(Date.now());
        if (!r.disponible) {
          setError(r.motivo || 'No se pudo calcular el barrido.');
          return;
        }
        // Los de otras páginas se conservan mientras valgan.
        setGuardados((prev) => ({ ...prev, ...Object.fromEntries(r.activos.map((a) => [a.ticker, { a, marco, clave, enReplay: r.en_replay }])) }));
        const hora = new Date().toLocaleTimeString('es', { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false });
        setInfo({ marco, texto: `Vela ${r.horario} · calculado a las ${hora}` });
      } catch (e) {
        if ((e as Error).name !== 'AbortError' && !ctrl.signal.aborted) setError(e instanceof Error ? e.message : 'No se pudo calcular el barrido.');
      } finally {
        if (ctrlRef.current === ctrl) setCargando(false);
      }
    },
    [marco, clave],
  );

  const de = useCallback(
    (ticker: string): ResultadoBarrido | null => {
      const g = guardados[ticker];
      if (!g || g.marco !== marco) return null;
      const caducado =
        g.clave !== clave
          ? 'Cambiaron los ajustes o el instante de Replay'
          : !g.enReplay && g.a.cierra_en !== null && g.a.cierra_en * 1000 <= ahora
            ? `La vela ${g.a.horario} ya cerró`
            : '';
      return { a: g.a, caducado };
    },
    [guardados, marco, clave, ahora],
  );
  const hay = Object.values(guardados).some((g) => g.marco === marco);
  return { barrer, cargando, error, info: info?.marco === marco ? info.texto : '', de, hay };
}
