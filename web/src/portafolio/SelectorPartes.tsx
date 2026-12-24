import { Select } from '@mantine/core';
import { cuantas, PARTES, type Partes } from './partes';

/** Columna «Partes» de la tabla del reparto: en cuántas compras se entra en cada activo (en los que tienen peso, `con`). */
export function columnaPartes(partes: Partes, con: string[], cambiar: (ticker: string, n: number) => void, ocupado = false) {
  return {
    titulo: 'Partes',
    ayuda: 'En cuántas compras iguales entras en este activo, para no depender del precio de un solo día. Puede ser distinto en cada uno y no cambia los pesos. Cuándo hacer cada compra lo decides tú.',
    celda: (t: string) =>
      con.includes(t) ? (
        <Select
          size="xs"
          w={104}
          allowDeselect={false}
          disabled={ocupado}
          aria-label={`Partes de ${t}`}
          data={PARTES}
          value={String(cuantas(partes, t))}
          onChange={(v) => v && cambiar(t, Number(v))}
        />
      ) : (
        '-'
      ),
  };
}
