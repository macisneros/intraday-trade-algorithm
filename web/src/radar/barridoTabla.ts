import type { BarridoActivo, TramoBarrido } from '../api/tipos';
import { clasePar, textoPrecio } from '../util/pares';

export const esSenal = (t: TramoBarrido) => !t.veredicto.startsWith('ESPERAR');

/** La señal más probable del activo; null si no hay ninguna que llegue al 1 %. */
export function senalMasProbable(a: BarridoActivo): TramoBarrido | null {
  let mejor: TramoBarrido | null = null;
  for (const t of a.tramos) {
    if (!esSenal(t) || (t.prob !== null && t.prob < 0.01)) continue;
    if (!mejor || (t.prob ?? 0) > (mejor.prob ?? 0)) mejor = t;
  }
  return mejor;
}

/** «$117.06 o menos», «$184.20 o más» o «$10.00 a $10.40». */
export function textoTramo(a: BarridoActivo, t: TramoBarrido): string {
  const usd = (n: number) => (clasePar(a.ticker) ? textoPrecio(n, a.ticker) : `$${n.toFixed(2)}`);
  const abajo = t === a.tramos[0];
  const arriba = t === a.tramos[a.tramos.length - 1];
  if (abajo && arriba) return 'cualquier precio';
  if (abajo) return `${usd(t.hasta)} o menos`;
  if (arriba) return `${usd(t.desde)} o más`;
  return t.desde === t.hasta ? usd(t.desde) : `${usd(t.desde)} a ${usd(t.hasta)}`;
}
