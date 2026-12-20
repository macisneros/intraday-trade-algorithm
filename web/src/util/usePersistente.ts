import { useCallback, useState } from 'react';

/**
 * Estado que se recuerda en el navegador (`localStorage`), como `expander_persistente` en Streamlit:
 * las secciones que abres o cierras siguen igual al recargar la página o volver a abrir el panel.
 * `validar` descarta lo guardado si ya no tiene la forma esperada.
 */
export function usePersistente<T>(clave: string, inicial: T, validar: (v: unknown) => v is T): [T, (v: T) => void] {
  const [valor, setValor] = useState<T>(() => {
    try {
      const raw = window.localStorage.getItem(clave);
      if (raw !== null) {
        const v: unknown = JSON.parse(raw);
        if (validar(v)) return v;
      }
    } catch {
      // Valor dañado o almacenamiento no disponible: se usa el inicial.
    }
    return inicial;
  });
  const guardar = useCallback(
    (v: T) => {
      setValor(v);
      try {
        window.localStorage.setItem(clave, JSON.stringify(v));
      } catch {
        // Sin almacenamiento (modo privado): solo se recuerda mientras la página siga abierta.
      }
    },
    [clave],
  );
  return [valor, guardar];
}

export const esListaTextos = (v: unknown): v is string[] => Array.isArray(v) && v.every((x) => typeof x === 'string');
export const esTextoONulo = (v: unknown): v is string | null => v === null || typeof v === 'string';
