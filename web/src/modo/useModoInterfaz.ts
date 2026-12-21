import { createContext, useContext } from 'react';

export type ModoInterfaz = 'Básico' | 'Avanzado';

export interface ValorModo {
  modo: ModoInterfaz;
  basico: boolean;
  cambiar: (m: ModoInterfaz) => void;
  error: string | null;
}

/** Modo de la interfaz (ver `ModoInterfaz.tsx`). Sin proveedor: avanzado. */
export const ModoContext = createContext<ValorModo>({
  modo: 'Avanzado',
  basico: false,
  cambiar: () => {},
  error: null,
});

export function useModoInterfaz(): ValorModo {
  return useContext(ModoContext);
}
