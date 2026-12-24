import { Alert } from '@mantine/core';
import { useEffect } from 'react';
import { useEventosWs } from '../api/useEventosWs';
import { CapaBloqueo } from '../util/CapaBloqueo';
import { alTerminarEsperaVelas, descartarSinRespuesta, terminarEsperaVelas, useEsperandoVelas, useVelasSinRespuesta } from './cargaVelas';

/**
 * Capa que bloquea las pestañas mientras se descargan velas tras activar o desactivar el horario extendido
 * (u otro ajuste de descarga). Igual que la del ⏪ Replay: cubre solo el contenido; la cabecera (con el
 * selector de modo desactivado), ⚙️ Ajustes y las notificaciones siguen a la vista.
 * `onTerminado`: recargar las pantallas con las velas nuevas.
 */
export function CapaCargaVelas({ onTerminado }: { onTerminado?: () => void }) {
  const esperando = useEsperandoVelas();
  const sinRespuesta = useVelasSinRespuesta();
  useEventosWs({ habilitado: esperando || sinRespuesta, onCuadroActualizado: () => terminarEsperaVelas() });
  useEffect(() => (onTerminado ? alTerminarEsperaVelas(onTerminado) : undefined), [onTerminado]);
  if (sinRespuesta)
    return (
      <Alert color="orange" variant="light" mb="sm" withCloseButton closeButtonLabel="Cerrar aviso" onClose={descartarSinRespuesta}>
        No han llegado velas nuevas: Yahoo no responde o el motor está parado. Sigues viendo las anteriores; la pantalla se
        actualizará sola cuando lleguen.
      </Alert>
    );
  if (!esperando) return null;
  return (
    <CapaBloqueo
      etiqueta="Descargando velas"
      texto="⏳ Descargando velas por el cambio de horario…"
      detalle="Las pantallas se actualizan solas al terminar."
    />
  );
}
