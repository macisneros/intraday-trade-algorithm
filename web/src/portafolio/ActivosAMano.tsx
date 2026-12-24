import { MultiSelect, Tooltip } from '@mantine/core';
import type { PortafolioResponse } from '../api/tipos';
import { radarDe } from './cantidades';

const AYUDA =
  'Entran además de los que elige la app, aunque su sector ya esté completo o a 0. No cambian a quién elige ella. Solo salen los activos de tu radar que no están ya en el portafolio.';

/** Los activos del radar que se meten en el portafolio sin que los elija ningún criterio. */
export function ActivosAMano({ datos, elegidos, cambiar }: { datos: PortafolioResponse | null; elegidos: string[]; cambiar: (tickers: string[]) => void }) {
  // Los que ya puso la app no se ofrecen; los de la lista siguen en ella aunque ahora también los elija.
  const aMano = new Set([...elegidos, ...(datos?.a_mano ?? [])]);
  const deLaApp = new Set((datos?.filas ?? []).map((f) => String(f.Ticker)).filter((t) => !aMano.has(t)));
  const radar = radarDe(datos);
  const opciones = radar.length ? radar.map((g) => ({ ...g, items: g.items.filter((t) => !deLaApp.has(t)) })).filter((g) => g.items.length) : elegidos;
  return (
    <Tooltip label={AYUDA} multiline w={320} withArrow openDelay={500}>
      <MultiSelect
        label="Añadir activos"
        miw={240}
        maw={560}
        searchable
        clearable
        hidePickedOptions
        maxDropdownHeight={360}
        placeholder={elegidos.length ? undefined : 'Elige activos…'}
        nothingFoundMessage="No queda ninguno por añadir"
        value={elegidos}
        onChange={cambiar}
        data={opciones}
      />
    </Tooltip>
  );
}

const AYUDA_EXCLUIR =
  'Se quitan del portafolio y no entra otro en su sitio: si quieres otro, ponlo en «Añadir activos». Abajo, en «🔄 Qué añadir o quitar», ves cuáles conviene quitar. Solo salen los que ahora están en el portafolio.';

/** Los que eligió la app y no se quieren. Los añadidos no salen: esos se quitan de su propia lista. */
export function ExcluirActivos({ datos, anadidos, elegidos, cambiar }: { datos: PortafolioResponse | null; anadidos: string[]; elegidos: string[]; cambiar: (tickers: string[]) => void }) {
  const dentro = (datos?.filas ?? []).map((f) => String(f.Ticker)).filter((t) => !anadidos.includes(t));
  return (
    <Tooltip label={AYUDA_EXCLUIR} multiline w={320} withArrow openDelay={500}>
      <MultiSelect
        label="Excluir activos"
        miw={240}
        maw={560}
        searchable
        clearable
        hidePickedOptions
        maxDropdownHeight={360}
        placeholder={elegidos.length ? undefined : 'Elige activos…'}
        nothingFoundMessage="No queda ninguno por excluir"
        value={elegidos}
        onChange={cambiar}
        data={[...new Set([...elegidos, ...dentro])]}
      />
    </Tooltip>
  );
}
