import type { AciertosIA, AnalisisIA, EstadoIA } from '../api/tipos';

export const CONCLUSION = {
  a_favor: { texto: 'A favor', color: 'green' },
  dudosa: { texto: 'Dudosa', color: 'yellow' },
  en_contra: { texto: 'En contra', color: 'red' },
} as const;

export const NOMBRE_TIPO = { entrada: 'Antes de entrar', posicion: 'Posición abierta', diario: 'Diario', comparar: 'Comparación' } as const;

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

/** «Con «A favor»: 3 de 5 llegaron al objetivo», una línea por conclusión que ya tenga resultados. */
export function resumenAciertos(x: AciertosIA): string[] {
  return (Object.keys(CONCLUSION) as (keyof typeof CONCLUSION)[])
    .map((c) => ({ c, n: x[c].objetivo + x[c].stop }))
    .filter((y) => y.n > 0)
    .map(({ c, n }) => `«${CONCLUSION[c].texto}»: ${x[c].objetivo} de ${n} ${n === 1 ? 'llegó' : 'llegaron'} al objetivo antes que al Stop`);
}
