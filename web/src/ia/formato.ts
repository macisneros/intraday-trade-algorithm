import type { AciertosIA, AnalisisIA, EstadoIA } from '../api/tipos';
import type { TipoAnalisis } from './pedirAnalisis';

/** Las listas se abren por encima del panel (`.notif-sidebar-derecho`, 410); si no, quedan detrás y no se ven. */
export const Z_LISTAS = 450;

export const CONCLUSION = {
  a_favor: { texto: 'A favor', color: 'green' },
  dudosa: { texto: 'Dudosa', color: 'yellow' },
  en_contra: { texto: 'En contra', color: 'red' },
} as const;

export const NOMBRE_TIPO = { entrada: 'Antes de entrar', posicion: 'Posición abierta', diario: 'Diario', comparar: 'Comparación' } as const;

/** Los filtros del historial; vacío, sin filtrar. `fecha`: hoy, ayer, 7d, 30d o `rango`,
 * que va de `desde` a `hasta` («2026-12-30T09:30», hora de Nueva York, los dos incluidos). */
export interface FiltrosIA {
  tipo: TipoAnalisis | '';
  ticker: string;
  conclusion: keyof typeof CONCLUSION | '';
  direccion: 'LONG' | 'SHORT' | '';
  marco: string;
  fecha: string;
  desde: string;
  hasta: string;
}
export const SIN_FILTROS: FiltrosIA = { tipo: '', ticker: '', conclusion: '', direccion: '', marco: '', fecha: '', desde: '', hasta: '' };
export const hayFiltros = (f: FiltrosIA) => Object.values(f).some(Boolean);

/** Encendida y con una cuenta de la que gastar. */
export const estaLista = (e: EstadoIA | null) => Boolean(e?.activada && (e.cuenta === 'propia' || e.cuenta === 'equipo'));

/** Lo que suele costar, según cuántos activos: con más de 10 se envía un resumen más corto de cada uno. */
export const costeDe = (n: number) => `$${(n < 2 ? 0.03 : n <= 10 ? 0.02 + 0.006 * n : 0.05 + 0.0025 * n).toFixed(2)}`;

export const pct = (v: number) => `${v > 0 ? '+' : ''}${v.toFixed(2)} %`;

/** «$0.018», «menos de $0.01» no: aquí cada décima de centavo cuenta. */
export const dolares = (v: number) => `$${v.toFixed(v < 1 ? 3 : 2)}`;

export function cuando(segundos: number): string {
  const f = new Intl.DateTimeFormat('es-ES', { timeZone: 'America/New_York', day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false });
  return `${f.format(new Date(segundos * 1000))} NY`;
}

/** Cómo acabó: lo que hizo el precio en esa dirección y, si la hubo, tu operación. */
export function comoAcabo(a: AnalisisIA): string[] {
  const s = a.seguimiento;
  const lineas: string[] = [];
  const lado = a.direccion === 'SHORT' ? 'la venta' : 'la compra';
  if (s.resultado === 'objetivo') lineas.push(`Después, ${lado} llegó a su objetivo (${pct(s.pct ?? 0)}).`);
  else if (s.resultado === 'stop') lineas.push(`Después, ${lado} tocó su Stop (${pct(s.pct ?? 0)}).`);
  else if (s.resultado === 'abierto' && s.pct != null) lineas.push(`Desde entonces, ${lado} va ${pct(s.pct)}.`);
  if (a.tu_operacion?.estado === 'cerrada' && a.tu_operacion.pct != null) lineas.push(`Tu operación acabó en ${pct(a.tu_operacion.pct)}.`);
  else if (a.tu_operacion?.estado === 'abierta' && a.tipo === 'entrada') lineas.push('Entraste, y sigue abierta.');
  return lineas;
}

/** «Cuando dijo «A favor», el precio llegó al objetivo antes que al Stop 3 de 5 veces», una línea por conclusión que ya tenga resultados. */
export function resumenAciertos(x: AciertosIA): string[] {
  return (Object.keys(CONCLUSION) as (keyof typeof CONCLUSION)[])
    .map((c) => ({ c, n: x[c].objetivo + x[c].stop }))
    .filter((y) => y.n > 0)
    .map(({ c, n }) => `Cuando dijo «${CONCLUSION[c].texto}», el precio llegó al objetivo antes que al Stop ${x[c].objetivo} de ${n} ${n === 1 ? 'vez' : 'veces'}.`);
}
