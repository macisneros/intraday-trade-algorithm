import { redondearPrecio } from '../util/pares';

/** ⚖️ Precio aproximado al que una operación con ×N pierde todo su margen (sin contar comisiones ni el margen de
 * mantenimiento del bróker, que lo adelantan un poco). */
export function liquidacion(precio: number, apalancamiento: number, direccion: 'LONG' | 'SHORT', ticker = ''): number | null {
  if (!(precio > 0) || !(apalancamiento > 1)) return null;
  const v = direccion === 'LONG' ? precio * (1 - 1 / apalancamiento) : precio * (1 + 1 / apalancamiento);
  return redondearPrecio(v, ticker);
}
