import { fmtDinero } from '../portafolio/formato';
import { clasePar, textoPrecio } from '../util/pares';

/** Lo que está mal en el Stop y el objetivo, con las mismas reglas que la app al guardar
 * (`PositionManager.validar_niveles_posicion`): en una compra, el Stop por debajo de la entrada (y del precio de ahora) y el
 * objetivo por encima; en una venta, al revés. 0 o vacío = sin él, que siempre vale.
 *
 * `apertura`: false al cambiarlos en una posición ya abierta, donde el Stop puede estar ya en ganancias (breakeven o
 * trailing): entonces solo cuenta frente al precio de ahora (`actual`). */
export function nivelesMal({
  venta,
  entrada,
  sl,
  tp,
  actual = null,
  apertura = true,
  ticker = '',
}: {
  venta: boolean;
  entrada: number;
  sl: number;
  tp: number;
  actual?: number | null;
  apertura?: boolean;
  ticker?: string;
}): { sl?: string; tp?: string } {
  if (!(entrada > 0)) return {};
  const t = (v: number) => (clasePar(ticker) ? textoPrecio(v, ticker) : fmtDinero(v));
  const [lado, otro] = venta ? ['por encima', 'por debajo'] : ['por debajo', 'por encima'];
  // Del lado del Stop: en una compra, menor; en una venta, mayor.
  const delLadoDelStop = (a: number, b: number) => (venta ? a > b : a < b);
  const mal: { sl?: string; tp?: string } = {};
  if (sl > 0) {
    if (apertura && !delLadoDelStop(sl, entrada)) mal.sl = `el Stop (${t(sl)}) tiene que quedar ${lado} de la entrada (${t(entrada)})`;
    else if (actual && actual > 0 && !delLadoDelStop(sl, actual)) mal.sl = `el Stop (${t(sl)}) tiene que quedar ${lado} del precio de ahora (${t(actual)}): ya lo ha pasado`;
  }
  if (tp > 0) {
    if (!delLadoDelStop(entrada, tp)) mal.tp = `el objetivo (${t(tp)}) tiene que quedar ${otro} de la entrada (${t(entrada)})`;
    else if (sl > 0 && !mal.sl && !delLadoDelStop(sl, tp)) mal.tp = `el objetivo (${t(tp)}) tiene que quedar ${otro} del Stop (${t(sl)})`;
  }
  return mal;
}

/** Los mensajes en una frase, para debajo del formulario. */
export const textoNiveles = (mal: { sl?: string; tp?: string }) =>
  [mal.sl, mal.tp]
    .filter(Boolean)
    .map((m) => `${(m as string).charAt(0).toUpperCase()}${(m as string).slice(1)}.`)
    .join(' ');

/** El Stop o el objetivo que propuso la app con su precio (`base`), llevado a otro precio de entrada: se mueve lo mismo, para
 * que quede a la misma distancia (si no, al escribir otro precio puede quedar al otro lado). 0 = sin él. Sin redondear. */
export const seguirAlPrecio = (nivel: number, base: number, precio: number) =>
  nivel > 0 && base > 0 && precio > 0 ? Math.max(0.01, nivel + precio - base) : nivel;
