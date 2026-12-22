/** Paneles del borde derecho (Notificaciones y Eventos): al abrir uno se cierra el otro. */
export const EVENTO_PANEL_DERECHO = 'warren:panel-derecho';

export function avisarPanelDerecho(panel: 'notificaciones' | 'eventos'): void {
  window.dispatchEvent(new CustomEvent<string>(EVENTO_PANEL_DERECHO, { detail: panel }));
}
