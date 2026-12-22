import { useEffect } from 'react';
import { useEventosWs } from '../api/useEventosWs';
import { CapaBloqueo } from '../util/CapaBloqueo';
import { alTerminarEsperaVelas, terminarEsperaVelas, useEsperandoVelas } from './cargaVelas';

/**
 * Capa que bloquea las pestañas mientras se descargan velas tras activar o desactivar el horario extendido
 * (u otro ajuste de descarga). Igual que la del ⏪ Replay: cubre solo el contenido; la cabecera (con el
 * selector de modo desactivado), ⚙️ Ajustes y las notificaciones siguen a la vista.
 * `onTerminado`: recargar las pantallas con las velas nuevas.
 */
export function CapaCargaVelas({ onTerminado }: { onTerminado?: () => void }) {
  const esperando = useEsperandoVelas();
  useEventosWs({ habilitado: esperando, onCuadroActualizado: () => terminarEsperaVelas() });
  useEffect(() => (onTerminado ? alTerminarEsperaVelas(onTerminado) : undefined), [onTerminado]);
  if (!esperando) return null;
  return (
    <CapaBloqueo
      etiqueta="Descargando velas"
      texto="⏳ Descargando velas por el cambio de horario…"
      detalle="Las pantallas se actualizan solas al terminar."
    />
  );
}
