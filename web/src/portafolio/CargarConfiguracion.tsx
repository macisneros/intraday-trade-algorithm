import { useState } from 'react';
import { Loader, Select, Text } from '@mantine/core';
import { obtenerCapturasPortafolio } from '../api/cliente';
import type { CapturaPortafolio } from '../api/tipos';
import { nombreObjetivo } from './optimizar';

/** Todos los guardados, que llegan de 100 en 100. */
async function todos(): Promise<CapturaPortafolio[]> {
  // Por id: si se borra alguno entre medias, la última página puede repetir.
  const van = new Map<string, CapturaPortafolio>();
  for (;;) {
    const r = await obtenerCapturasPortafolio(100, van.size);
    const habia = van.size;
    r.capturas.forEach((c) => van.set(c.id, c));
    if (van.size === habia || van.size >= r.total) return [...van.values()];
  }
}

/** Lista de los portafolios guardados: elegir uno copia en 💼 Construir portafolio sus activos y lo que se eligió para repartirlos. */
export function CargarConfiguracion({ onCargar }: { onCargar: (c: CapturaPortafolio) => void }) {
  const [lista, setLista] = useState<CapturaPortafolio[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  // Al abrirla, por si se guardó, borró o renombró alguno.
  const leer = async () => {
    setError(null);
    try {
      setLista(await todos());
    } catch (e) {
      setError(e instanceof Error ? e.message : 'No se pudieron cargar.');
    }
  };
  const datosDe = (id: string) => lista?.find((c) => c.id === id);
  return (
    <Select
      aria-label="Cargar configuración de portafolio"
      placeholder="Cargar configuración de portafolio"
      w={310}
      maxDropdownHeight={400}
      value={null}
      data={(lista ?? []).map((c) => ({ value: c.id, label: c.nombre }))}
      nothingFoundMessage={error ?? (lista ? 'Todavía no hay ninguno.' : <Loader size="xs" />)}
      onDropdownOpen={() => void leer()}
      onChange={(id) => {
        const c = id ? datosDe(id) : undefined;
        if (c) onCargar(c);
      }}
      renderOption={({ option }) => {
        const c = datosDe(option.value);
        return (
          <div>
            <Text size="sm">{option.label}</Text>
            <Text size="xs" c="dimmed">
              {c?.optimizacion ? `${nombreObjetivo(c.optimizacion.params.objetivo)} · ` : ''}
              {c?.filas.map((f) => String(f.Ticker)).join(', ')}
            </Text>
          </div>
        );
      }}
    />
  );
}
