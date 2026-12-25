import { cuantas, type Partes } from './partes';
import { SelectorPartes, type Cambiar, type Opciones } from './SelectorPartes';

/** Columna «Partes» de la tabla del reparto: en cuántas compras se entra en cada activo (en los que tienen peso, `con`). */
export function columnaPartes(partes: Partes, con: string[], cambiar: Cambiar, opciones: Opciones, ocupado = false) {
  return {
    titulo: 'Partes',
    // Junto a «Qué hacer», que cambia con ellas.
    tras: 'Tienes',
    ayuda: 'En cuántas compras iguales pones lo que te falta de este activo, para no depender del precio de un solo día. Si ya compraste algo, al cambiarlas eliges si son compras desde ahora o contando las que ya hiciste. Puede ser distinto en cada uno y no cambia los pesos. Cuándo hacer cada compra lo decides tú.',
    celda: (t: string) => (con.includes(t) ? <SelectorPartes ticker={t} valor={cuantas(partes, t)} ocupado={ocupado} cambiar={cambiar} opciones={opciones} /> : '-'),
  };
}
