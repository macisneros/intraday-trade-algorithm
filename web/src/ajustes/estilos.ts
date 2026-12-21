/**
 * «Estilo» del modo básico: un juego conocido de 🔧 Ajustes Avanzados del marco (umbral y filtros).
 * Solo se tocan estas claves; el resto de ajustes avanzados queda como esté.
 */

export type Estilo = 'Prudente' | 'Equilibrado' | 'Agresivo';

export const ESTILOS: Record<Estilo, Record<string, unknown>> = {
  // Menos señales y más filtradas: umbral alto, todos los filtros y confirmación de 2 velas.
  Prudente: {
    usar_umbral_personalizado: true,
    umbral_veredicto: 8,
    chasing_chop_activo: true,
    filtro_regimen_chop: true,
    filtro_anti_chasing: true,
    espacio_niveles_activo: true,
    filtro_espacio_niveles: true,
    filtro_calidad_vela: true,
    exigir_alineacion_mtf: true,
    confirmacion_senales_activa: true,
    confirmacion_entrada_activa: true,
    confirmacion_entrada_velas: 2,
  },
  // Los valores recomendados de la app.
  Equilibrado: {
    usar_umbral_personalizado: false,
    umbral_veredicto: 7,
    chasing_chop_activo: true,
    filtro_regimen_chop: true,
    filtro_anti_chasing: true,
    espacio_niveles_activo: true,
    filtro_espacio_niveles: true,
    filtro_calidad_vela: true,
    exigir_alineacion_mtf: true,
    confirmacion_senales_activa: false,
    confirmacion_entrada_activa: false,
    confirmacion_entrada_velas: 2,
  },
  // Más señales: umbral más bajo, sin exigir alineación de marcos ni filtro de mercado lateral o de espacio.
  // Mantiene el anti-chasing: no entra tarde con el precio ya disparado.
  Agresivo: {
    usar_umbral_personalizado: true,
    umbral_veredicto: 6,
    chasing_chop_activo: true,
    filtro_regimen_chop: false,
    filtro_anti_chasing: true,
    espacio_niveles_activo: true,
    filtro_espacio_niveles: false,
    filtro_calidad_vela: true,
    exigir_alineacion_mtf: false,
    confirmacion_senales_activa: false,
    confirmacion_entrada_activa: false,
    confirmacion_entrada_velas: 2,
  },
};

export const DESCRIPCION_ESTILO: Record<Estilo, string> = {
  Prudente: 'Menos señales, más filtradas y confirmadas. Para ir con calma.',
  Equilibrado: 'Los ajustes recomendados de la app.',
  Agresivo: 'Más señales, con menos filtros. Más oportunidades, pero más ruido.',
};

function igual(a: unknown, b: unknown): boolean {
  if (typeof a === 'number' || typeof b === 'number') return Math.abs(Number(a) - Number(b)) < 1e-9;
  return a === b;
}

/** Estilo que coincide con los ajustes guardados, o «Personalizado» si se tocaron en avanzado. */
export function detectarEstilo(valores: Record<string, unknown> | null | undefined): Estilo | 'Personalizado' {
  if (!valores) return 'Personalizado';
  for (const [nombre, claves] of Object.entries(ESTILOS) as [Estilo, Record<string, unknown>][]) {
    const coincide = Object.entries(claves).every(([k, v]) => {
      // Sin umbral personalizado el valor del umbral no se usa (vale el recomendado).
      if (k === 'umbral_veredicto' && claves.usar_umbral_personalizado === false) return true;
      // Sin confirmación de entrada, el número de velas no importa.
      if (k === 'confirmacion_entrada_velas' && claves.confirmacion_entrada_activa === false) return true;
      return igual(valores[k], v);
    });
    if (coincide) return nombre;
  }
  return 'Personalizado';
}
