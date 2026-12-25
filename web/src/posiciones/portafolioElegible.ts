import type { PortafolioElegible } from '../api/tipos';
import { MARCOS_INTRADIA, MARCOS_PORTAFOLIO } from '../portafolio/marcos';

/** Los portafolios guardados que llevan ese activo en esa dirección. */
export const portafoliosCon = (portafolios: PortafolioElegible[], ticker: string, direccion: 'LONG' | 'SHORT') =>
  portafolios.filter((p) => p.activos.some((a) => a.ticker === ticker && a.venta === (direccion === 'SHORT')));

/** Un portafolio es a varios días: una posición de un marco intradía pasa a vigilarse en el suyo (como hace la API). */
export const marcoEn = (p: PortafolioElegible | undefined, marco: string) =>
  p && MARCOS_INTRADIA.includes(marco) && MARCOS_PORTAFOLIO.includes(p.marco) ? p.marco : marco;

/** Si una posición de ese dinero no cabe en lo que le queda (con un 1 % de margen, como en la API). */
export const noCabeEn = (p: PortafolioElegible | undefined, coste: number) => p?.libre != null && coste > p.libre * 1.01 + 0.01;
