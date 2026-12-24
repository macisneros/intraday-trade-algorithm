/** Del título de una notificación, o de un activo de Portafolio, al Gráfico: ese activo, con «Todos los activos» en el selector. */
export const EVENTO_VER_ACTIVO = 'warren:ver-activo';
let pendiente: string | null = null;

export function verActivoEnGrafico(ticker: string): void {
  pendiente = ticker;
  window.dispatchEvent(new CustomEvent(EVENTO_VER_ACTIVO));
}

/** El activo pedido sin atender (el Gráfico puede no estar montado aún cuando se pide). */
export function tomarPeticionActivo(): string | null {
  const t = pendiente;
  pendiente = null;
  return t;
}
