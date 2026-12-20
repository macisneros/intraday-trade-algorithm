export interface DescripcionPestana {
  titulo: string;
  resumen: string;
  contenido: string[];
}

export const PESTANAS_PENDIENTES: Record<'volumen' | 'senales' | 'posiciones', DescripcionPestana> = {
  volumen: {
    titulo: '3️⃣ Volumen e Indicadores',
    resumen: 'Escáner de actividad institucional y diagnóstico numérico de cada activo del radar.',
    contenido: [
      '📊 Escáner de volumen y flujo institucional: apertura, RVOL por franja horaria, ORB y Pre-Market.',
      '🔢 Diagnóstico numérico: estrategias, indicadores y espacio libre hacia el TP en múltiplos de R.',
    ],
  },
  senales: {
    titulo: '5️⃣ Señales y Calibración',
    resumen: 'Historial de señales grabadas, sus resultados y la calibración de la Prob. de Éxito.',
    contenido: [
      'Historial de señales con su resultado (+R / -1R), métricas y filtros.',
      'Resumen por Setup y detalle de la configuración grabada en cada señal.',
      '🎯 Probabilidad calibrada (Confluencia → +R antes de -1R) y grabación en vivo y retrospectiva.',
    ],
  },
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
