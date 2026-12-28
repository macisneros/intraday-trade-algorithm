import { useState } from 'react';
import { ActionIcon, Tooltip } from '@mantine/core';
import { cambiarAvisosPortafolio } from '../api/cliente';
import type { CapturaPortafolio } from '../api/tipos';

/** 🔔 Si el motor avisa cuando toca la siguiente parte de los activos de este portafolio (`nucleo/aviso_partes.py`). Solo
 * en uno en marcha: al cerrarlo deja de salir. */
export function AvisosPortafolio({ c, onCambio }: { c: CapturaPortafolio; onCambio: () => void }) {
  const [enviando, setEnviando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const avisa = c.avisar !== false;
  const cambiar = async () => {
    setEnviando(true);
    setError(null);
    try {
      await cambiarAvisosPortafolio(c.id, !avisa);
      onCambio();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'No se pudo cambiar el aviso.');
    }
    setEnviando(false);
  };
  const texto = avisa
    ? 'Te avisa cuando toca comprar la siguiente parte de un activo, según su ⏳ estrategia de entrada (cada N días, si baja un %, con la señal a favor o tras esperar demasiado). Una sola vez por parte, por los mismos canales que los avisos de tus posiciones. Con «Cuando quieras» no avisa: la parte siempre toca. Pulsa para apagarlo.'
    : 'No te avisa cuando toca la siguiente parte de sus activos. Pulsa para encenderlo.';
  return (
    <Tooltip label={error ?? texto} color={error ? 'red' : undefined} opened={error ? true : undefined} multiline w={300} withArrow openDelay={300}>
      <ActionIcon
        variant="subtle"
        color={avisa ? 'yellow' : 'gray'}
        mx={6}
        loading={enviando}
        aria-label={avisa ? `Dejar de avisar cuando toca una parte de ${c.nombre}` : `Avisar cuando toca una parte de ${c.nombre}`}
        aria-pressed={avisa}
        onClick={() => void cambiar()}
      >
        {avisa ? '🔔' : '🔕'}
      </ActionIcon>
    </Tooltip>
  );
}
