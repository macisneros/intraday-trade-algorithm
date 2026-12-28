import { createContext, useCallback, useContext, useEffect, useRef } from 'react';

/**
 * Si la pestaña en la que está un componente es la que se ve. Las pestañas ya abiertas siguen montadas aunque
 * no se vean (`PanelPestana` en `App.tsx`); fuera de ellas (pruebas, cajones) cuenta como a la vista.
 */
export const PestanaActivaContext = createContext(true);

export function usePestanaActiva(): boolean {
  return useContext(PestanaActivaContext);
}

/**
 * Recargas automáticas (cada minuto, con cada vela nueva, al cambiar las posiciones) solo en la pestaña a la vista.
 * Las ocultas no piden nada: se apunta y, al volver a ellas, se recargan una vez con `alVolver`. Si recargaran
 * todas a la vez, el navegador (unas 6 conexiones con la API) y los cálculos pesados de la API, que van de uno en
 * uno, dejarían esperando a la que se está mirando.
 *
 * Devuelve la función que hace la recarga pedida si la pestaña se ve, o la deja para cuando se vea.
 */
export function useRecargaVisible(alVolver: () => void): (recargar: () => void) => void {
  const activa = usePestanaActiva();
  const activaRef = useRef(activa);
  activaRef.current = activa;
  const pendiente = useRef(false);
  const alVolverRef = useRef(alVolver);
  alVolverRef.current = alVolver;
  useEffect(() => {
    if (activa && pendiente.current) {
      pendiente.current = false;
      alVolverRef.current();
    }
  }, [activa]);
  return useCallback((recargar: () => void) => {
    if (activaRef.current) recargar();
    else pendiente.current = true;
  }, []);
}
