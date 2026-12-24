import { useRef, useState } from 'react';
import { TextInput } from '@mantine/core';
import { renombrarPortafolio } from '../api/cliente';
import type { CapturaPortafolio } from '../api/tipos';

/** ✏️ El nombre de un portafolio guardado, mientras se cambia: Intro o salir del campo lo guarda y Escape lo deja como estaba. */
export function NombrePortafolio({ c, onListo }: { c: CapturaPortafolio; onListo: (cambiado: boolean) => void }) {
  const propio = c.nombre === c.nombre_defecto ? '' : c.nombre;
  const [valor, setValor] = useState(propio);
  const [error, setError] = useState<string | null>(null);
  // Guardando o ya cerrado: el campo pierde el foco al desaparecer y no debe guardar otra vez.
  const ocupado = useRef(false);

  const guardar = async () => {
    if (ocupado.current) return;
    ocupado.current = true;
    if (valor.trim() === propio) {
      onListo(false);
      return;
    }
    try {
      await renombrarPortafolio(c.id, valor.trim());
      onListo(true);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'No se pudo cambiar el nombre.');
      ocupado.current = false;
    }
  };

  return (
    <TextInput
      aria-label="Nombre del portafolio"
      placeholder={c.nombre_defecto}
      value={valor}
      error={error}
      maxLength={40}
      size="sm"
      p="xs"
      style={{ flex: 1 }}
      autoFocus
      onChange={(e) => {
        setError(null);
        setValor(e.currentTarget.value);
      }}
      onBlur={() => void guardar()}
      onKeyDown={(e) => {
        if (e.key === 'Enter') void guardar();
        if (e.key === 'Escape') {
          ocupado.current = true;
          onListo(false);
        }
      }}
    />
  );
}
