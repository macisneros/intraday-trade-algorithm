import { useRef, useState } from 'react';
import { TextInput } from '@mantine/core';
import { renombrarPortafolio } from '../api/cliente';
import type { CapturaPortafolio } from '../api/tipos';
import { avisarPosicionesCambiadas } from '../basico/recargaSenales';

/** ✏️ El nombre de un portafolio guardado, mientras se cambia: Intro o salir del campo lo guarda y Escape lo deja como estaba.
 * `onListo` recibe el nuevo, o null si no cambió. Al guardarlo, el resto de pantallas que lo enseñan se ponen al día. */
export function NombrePortafolio({ c, onListo }: { c: Pick<CapturaPortafolio, 'id' | 'nombre' | 'nombre_defecto'>; onListo: (nombre: string | null) => void }) {
  const propio = c.nombre === c.nombre_defecto ? '' : c.nombre;
  const [valor, setValor] = useState(propio);
  const [error, setError] = useState<string | null>(null);
  // Guardando o ya cerrado: el campo pierde el foco al desaparecer y no debe guardar otra vez.
  const ocupado = useRef(false);

  const guardar = async () => {
    if (ocupado.current) return;
    ocupado.current = true;
    if (valor.trim() === propio) {
      onListo(null);
      return;
    }
    try {
      const r = await renombrarPortafolio(c.id, valor.trim());
      avisarPosicionesCambiadas(); // Sus posiciones dicen de qué portafolio son.
      if (r.filtros) window.dispatchEvent(new CustomEvent('warren:config-actualizada')); // Los filtros con su nombre.
      onListo(r.nombre);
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
          onListo(null);
        }
      }}
    />
  );
}
