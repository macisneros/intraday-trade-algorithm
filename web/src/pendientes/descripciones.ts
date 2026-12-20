export interface DescripcionPestana {
  titulo: string;
  resumen: string;
  contenido: string[];
}

export const PESTANAS_PENDIENTES: Record<'posiciones', DescripcionPestana> = {
  posiciones: {
    titulo: '6️⃣ Posiciones y Diario',
    resumen: 'Posiciones activas y diario de operaciones.',
    contenido: [
      '📌 Posiciones abiertas, reales y ficticias, con su seguimiento en vivo.',
      'Alta de posiciones y ⚙️ gestión: cerrar total o parcial, ajustar entrada, niveles o breakeven.',
      '📒 Diario de operaciones cerradas con ganancia neta, resumen por Setup y edición.',
    ],
  },
};
