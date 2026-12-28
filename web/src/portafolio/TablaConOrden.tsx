import { useMemo, type ComponentProps } from 'react';
import { Stack } from '@mantine/core';
import type { FilaRadar } from '../api/tipos';
import { TablaRadar } from '../radar/TablaRadar';
import { MenuTabla } from '../tablas/MenuTabla';
import { aplicarFiltrosYOrden } from '../tablas/motorFiltros';
import { useEstadoMenuTabla } from '../tablas/useEstadoMenuTabla';

const valor = (f: FilaRadar, col: string) => f[col];

/** Una tabla de Portafolio que se ordena con su menú, como en el resto de la app, y no con la cabecera. Sin orden puesto, el
 * que traen las filas. Se recuerda en el navegador; con `de`, aparte para cada uno. */
export function TablaConOrden({ tablaKey, de, ...tabla }: { tablaKey: string; de?: string } & Omit<ComponentProps<typeof TablaRadar>, 'umbralEspacioPct' | 'umbralEspacioAtr' | 'deshabilitarOrdenCabecera'>) {
  const [menu, setMenu] = useEstadoMenuTabla(de ? `${tablaKey}.${de}` : tablaKey);
  const { columnas, filas } = tabla;
  const vista = useMemo(() => aplicarFiltrosYOrden(filas, { ord: menu.ord, flt: [] }, valor), [filas, menu]);
  return (
    <Stack gap="xs">
      {filas.length > 1 ? <MenuTabla tablaKey={tablaKey} columnas={columnas} filas={filas} obtenerValor={valor} estado={menu} onChange={setMenu} /> : null}
      <TablaRadar {...tabla} filas={vista} umbralEspacioPct={50} umbralEspacioAtr={1.5} deshabilitarOrdenCabecera />
    </Stack>
  );
}
