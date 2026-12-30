/** Del botón «🤖 Analizar con IA» de cualquier pantalla al panel «IA», que lo deja preparado: solo se paga al pulsar allí. */
export type TipoAnalisis = 'entrada' | 'posicion' | 'diario' | 'comparar';

export interface PeticionAnalisis {
  tipo: TipoAnalisis;
  ticker?: string;
  direccion?: 'LONG' | 'SHORT';
  posId?: string;
  /** Los que se comparan. */
  activos?: { ticker: string; direccion: 'LONG' | 'SHORT' }[];
  /** Activos para elegir, si no viene uno. */
  opciones?: string[];
}

export const EVENTO_PEDIR_ANALISIS = 'warren:pedir-analisis';

export function pedirAnalisis(p: PeticionAnalisis): void {
  window.dispatchEvent(new CustomEvent<PeticionAnalisis>(EVENTO_PEDIR_ANALISIS, { detail: p }));
}
