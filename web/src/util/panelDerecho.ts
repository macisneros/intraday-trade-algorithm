/** Paneles del borde derecho (Notificaciones, Eventos e IA): al abrir uno se cierran los otros. */
export const EVENTO_PANEL_DERECHO = 'warren:panel-derecho';

export function avisarPanelDerecho(panel: 'notificaciones' | 'eventos' | 'ia'): void {
  window.dispatchEvent(new CustomEvent<string>(EVENTO_PANEL_DERECHO, { detail: panel }));
}
