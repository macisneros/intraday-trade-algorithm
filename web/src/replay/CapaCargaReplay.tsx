import { CapaBloqueo } from '../util/CapaBloqueo';
import { useCargaReplay } from './cargaReplay';

/**
 * Capa que bloquea las pestañas mientras el ⏪ Modo Replay carga la siguiente vela.
 * Cubre solo el contenido (pestañas y paneles): la cabecera, ⚙️ Ajustes y las notificaciones siguen usables.
 */
export function CapaCargaReplay() {
  const cargando = useCargaReplay();
  if (!cargando) return null;
  return (
    <CapaBloqueo
      etiqueta="Cargando la siguiente vela del Replay"
      texto="⏪ Cargando la siguiente vela…"
      color="rgba(132, 94, 247, 0.6)"
      colorLoader="violet"
    />
  );
}
