import { CapaBloqueo } from './CapaBloqueo';
import { useBloqueoUi } from './bloqueoUi';

/** Capa con spinner sobre las pestañas mientras una tarea larga bloquea la interfaz (ver `bloqueoUi`). */
export function CapaBloqueoUi() {
  const texto = useBloqueoUi();
  if (!texto) return null;
  return <CapaBloqueo etiqueta={texto} texto={texto} />;
}
