import { createContext, useContext } from 'react';

export interface ValorMarco {
  marco: string;
  autoRefresh: boolean;
  cambiar: (m: string) => void;
  guardando: boolean;
  error: string | null;
}

/** ⏱️ Marco Temporal Global (ver `MarcoGlobal.tsx`). Sin proveedor vale 5m. */
export const MarcoContext = createContext<ValorMarco>({
  marco: '5m',
  autoRefresh: true,
  cambiar: () => {},
  guardando: false,
  error: null,
});

export function useMarcoGlobal(): ValorMarco {
  return useContext(MarcoContext);
}
