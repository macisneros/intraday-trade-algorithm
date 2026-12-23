export const TAMANOS_PAGINA = ['10', '25', '50', 'Todos'];

export function clavePaginacion(etiqueta: string): string {
  return `warren.pag.${etiqueta.trim().toLowerCase()}`;
}

/** Filas por página guardadas de esa tabla (0 = todas). */
export function filasPorPagina(etiqueta: string): number {
  return Number(leerTamanoGuardado(etiqueta)) || 0;
}

export function leerTamanoGuardado(etiqueta: string): string {
  try {
    const v = window.localStorage.getItem(clavePaginacion(etiqueta));
    if (v && TAMANOS_PAGINA.includes(v)) return v;
  } catch {
    // Entornos sin almacenamiento local.
  }
  return '25';
}
