import { useEffect, useState } from 'react';
import type { CondicionesCierre } from '../api/tipos';

const EVENTO_COND_VIVAS = 'warren:condiciones-vivas';

let estadoActual: CondicionesCierre | null = null;

/** Registra las condiciones de cierre vivas del último editor tocado en 6️⃣ Posiciones (para capturarlas en Chunckies). */
export function publicarCondicionesVivas(cond: CondicionesCierre): void {
  estadoActual = { ...cond, marco_eval: '' };
  window.dispatchEvent(new CustomEvent(EVENTO_COND_VIVAS));
}

/** Limpia el borrador vivo (al guardar plantilla o aplicar/deshacer un Chunckie). */
export function limpiarCondicionesVivas(): void {
  estadoActual = null;
  window.dispatchEvent(new CustomEvent(EVENTO_COND_VIVAS));
}

export function leerCondicionesVivas(): CondicionesCierre | null {
  return estadoActual ? { ...estadoActual } : null;
}

export function useCondicionesVivas(): CondicionesCierre | null {
  const [valor, setValor] = useState<CondicionesCierre | null>(() => leerCondicionesVivas());

  useEffect(() => {
    const onCambio = () => setValor(leerCondicionesVivas());
    window.addEventListener(EVENTO_COND_VIVAS, onCambio);
    return () => window.removeEventListener(EVENTO_COND_VIVAS, onCambio);
  }, []);

  return valor;
}
