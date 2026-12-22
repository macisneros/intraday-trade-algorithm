import { useCargaMarco } from '../marco/cargaMarco';
import { useCargaReplay } from '../replay/cargaReplay';
import { useEsperandoVelas } from '../velas/cargaVelas';
import { useBloqueoUi } from './bloqueoUi';

/** true mientras se ve alguna capa de carga que bloquea la interfaz (marco, velas, Replay, escáner, veredictos, modo…). */
export function useHayCapaBloqueo(): boolean {
  const marco = useCargaMarco();
  const velas = useEsperandoVelas();
  const replay = useCargaReplay();
  const bloqueo = useBloqueoUi();
  return marco || velas || replay || Boolean(bloqueo);
}
