import { useCallback, useState } from 'react';

const claveDe = (tabla: string) => `warren.pagina.${tabla}`;

function leer(tabla: string): number {
  try {
    const n = Number(window.sessionStorage.getItem(claveDe(tabla)));
    return Number.isInteger(n) && n > 1 ? n : 1;
  } catch {
    return 1;
  }
}

/**
 * Página de una tabla. Se recuerda en esta pestaña del navegador: al recargar o actualizar los datos sigues donde
 * estabas, y al abrir la app en otra pestaña se empieza por la primera. Si ya no hay tantas páginas, quien la usa
 * enseña la última sin perder el número (mientras cargan los datos aún no se sabe cuántas hay).
 */
export function usePagina(tabla: string): [number, (pagina: number) => void] {
  const [pagina, setPagina] = useState(() => leer(tabla));
  const cambiar = useCallback(
    (n: number) => {
      setPagina(n);
      try {
        window.sessionStorage.setItem(claveDe(tabla), String(n));
      } catch {
        // Sin almacenamiento: solo se recuerda mientras la página siga abierta.
      }
    },
    [tabla],
  );
  return [pagina, cambiar];
}
