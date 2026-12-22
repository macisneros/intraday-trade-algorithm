/** Del Radar a 4️⃣ Gráfico: abrir la vela fantasma de un activo con su 📏 Barrido. */
export const EVENTO_VER_BARRIDO = 'warren:ver-barrido';
let pendiente: string | null = null;

export function verBarridoEnGrafico(ticker: string): void {
  pendiente = ticker;
  window.dispatchEvent(new CustomEvent(EVENTO_VER_BARRIDO));
}

/** El activo pedido sin atender (el Gráfico puede no estar montado aún cuando se pide). */
export function tomarPeticionBarrido(): string | null {
  const t = pendiente;
  pendiente = null;
  return t;
}
