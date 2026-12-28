import type { ReactNode } from 'react';
import { Group } from '@mantine/core';
import { cuantas, type Partes } from './partes';
import { SelectorPartes, type Cambiar, type Opciones } from './SelectorPartes';

/** Columna «Partes» de la tabla del reparto: en cuántas compras se entra en cada activo (en los que tienen peso, `con`) y,
 * con `entrada`, ⏳ cuándo toca la siguiente en ese activo (solo en los que tiene, que son compras). */
export function columnaPartes(partes: Partes, con: string[], cambiar: Cambiar, opciones: Opciones, ocupado = false, entrada?: (ticker: string) => ReactNode) {
  const selector = (t: string) => <SelectorPartes ticker={t} valor={cuantas(partes, t)} ocupado={ocupado} cambiar={cambiar} opciones={opciones} />;
  return {
    titulo: entrada ? 'Partes y entrada' : 'Partes',
    // Junto a «Qué hacer», que cambia con ellas.
    tras: 'Tienes',
    ajustada: true,
    ayuda: `En cuántas compras iguales pones lo que te falta de este activo, para no depender del precio de un solo día. Si ya compraste algo, al cambiarlas eliges si son compras desde ahora o contando lo que ya pusiste, y en ese caso si la siguiente completa la parte que dejaste a medias o si lo que falta va en partes iguales. Puede ser distinto en cada uno y no cambia los pesos.${entrada ? ' Debajo, ⏳ cuándo se propone la siguiente parte de ese activo: la general del portafolio («General») o la suya, por ejemplo cada 7 días o si baja un 3 %.' : ' Cuándo hacer cada compra lo decides tú.'}`,
    celda: (t: string) => {
      if (!con.includes(t)) return '-';
      const cuando = entrada?.(t);
      return cuando ? (
        // En la misma línea: así cada fila queda a la altura de las demás columnas.
        <Group gap={4} wrap="nowrap">
          {selector(t)}
          {cuando}
        </Group>
      ) : (
        selector(t)
      );
    },
  };
}
