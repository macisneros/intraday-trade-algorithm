import { CapaBloqueo } from '../util/CapaBloqueo';
import { useCargaMarco } from './cargaMarco';
import { useMarcoGlobal } from './useMarcoGlobal';

/** Capa que bloquea las pestañas mientras cargan los datos del marco recién elegido. */
export function CapaCargaMarco() {
  const cargando = useCargaMarco();
  const { marco } = useMarcoGlobal();
  if (!cargando) return null;
  return <CapaBloqueo etiqueta="Cargando el marco temporal" texto={`⏱️ Cargando las velas del marco ${marco}…`} />;
}
