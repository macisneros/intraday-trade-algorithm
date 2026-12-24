import type { FilaRadar, OptimizacionResponse, PortafolioResponse } from '../api/tipos';
import { datoCriterio } from './formato';
import { cuantas, lasMismas, tickersConPeso, type Partes } from './partes';

/** Lo que se enseña siempre como está ahora, aunque el portafolio sea de otro día. */
const DE_AHORA = ['Veredicto', 'Confluencia', 'Precio', 'Acciones', 'Inversión $', 'SL', 'TP', 'Riesgo $', 'Peso del riesgo'];
const COLS_OPTIMO = [
  'Ticker', 'Sector', 'Veredicto', 'Dirección', 'Peso óptimo', 'Monto $', 'Acciones', 'SL', 'TP', 'Riesgo $',
  'Aporte al riesgo', 'Rend. esperado', 'Rend. anual', 'Volatilidad',
];

const num = (v: unknown): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null);
const porTicker = (filas: FilaRadar[]) => new Map(filas.map((f) => [String(f.Ticker), f]));

/** De qué lado cuenta un activo. Las primeras capturas no llevan «Dirección»: la decía su veredicto. */
export const esVenta = (f: FilaRadar) => (f.Dirección ? f.Dirección === 'Venta' : String(f.Veredicto ?? '').startsWith('VENTA'));

/** Dinero que se reparte al construirlo: el capital de 💼 Gestión de Riesgo, que es el que se copia al guardarlo. 0 si está apagada. */
export function dineroPropuesto(p: PortafolioResponse): number {
  return p.gestion_riesgo_activa ? p.capital : 0;
}

/** Las filas de una captura con las señales y la gestión de ahora. Las que ya no están en el radar se quedan como se guardaron. */
export function filasDeAhora(filas: FilaRadar[], ahora: PortafolioResponse): FilaRadar[] {
  const de = porTicker(ahora.filas);
  return filas.map((f) => {
    const v = de.get(String(f.Ticker));
    const base = { ...f, Dirección: esVenta(f) ? 'Venta' : 'Compra', 'Precio al capturar': f.Precio };
    return v ? { ...base, ...Object.fromEntries(DE_AHORA.map((k) => [k, v[k] ?? null])) } : base;
  });
}

/** Dinero que hay que poner en cada activo por cada $ que se pierde si toca su Stop (null con la 💼 Gestión de Riesgo
 * apagada: no hay Stop). No depende del capital ni de redondear acciones. */
export function dineroPorRiesgo(p: PortafolioResponse): Map<string, number | null> {
  return new Map(
    p.filas.map((f) => {
      const [precio, sl] = [num(f.Precio), num(f.SL)];
      return [String(f.Ticker), precio && sl && precio !== sl ? precio / Math.abs(precio - sl) : null];
    }),
  );
}

/** Si «Mismo riesgo» ya daría otro reparto (más de 3 puntos en algún activo): cambió el Stop o se movió mucho el precio. */
export function stopHaCambiado(r: OptimizacionResponse, p: PortafolioResponse): boolean {
  const inv = dineroPorRiesgo(p);
  const usd = r.filas.map((f) => inv.get(String(f.Ticker)) ?? 0);
  const total = usd.reduce((s, v) => s + v, 0);
  return usd.every((v) => v > 0) && r.filas.some((f, i) => Math.abs((100 * usd[i]) / total - (num(f['Peso óptimo']) ?? 0)) > 3);
}

/** Si con esos pesos y los Stops de ahora un activo pierde bastante más (un 25 %) que otro: el reparto ya no es de «Mismo riesgo». */
export function riesgoDesigual(r: OptimizacionResponse, p: PortafolioResponse): boolean {
  if (!p.gestion_riesgo_activa) return false;
  const inv = dineroPorRiesgo(p);
  const pierde = r.filas.flatMap((f) => {
    const porRiesgo = inv.get(String(f.Ticker));
    return porRiesgo ? [(num(f['Peso óptimo']) ?? 0) / porRiesgo] : [];
  });
  return pierde.length > 1 && Math.max(...pierde) > 1.25 * Math.min(...pierde);
}

export interface RepartoDeAhora {
  columnas: string[];
  filas: FilaRadar[];
  /** Comprando esas acciones con `monto`. `riesgo` y `pct` (de la cuenta): lo que se pierde si todas tocan su SL. */
  total: { monto: number; inversion: number; riesgo: number | null; pct: number | null } | null;
  /** Dinero a repartir entre todas las partes. */
  monto: number;
  /** Entrando por partes: los que no llegan a una acción en cada una, y si a otros les sobra alguna para el final. */
  sinLlegar: string[];
  sobran: boolean;
}

/** Lo que se sabe de cada activo aparte del reparto: el dato de cada criterio con el que se eligió, su señal y su precio. */
export interface DatosActivos {
  filas: FilaRadar[];
  criterios: string[];
}
const DEL_ACTIVO = ['Confluencia', 'Precio', 'Precio al capturar'];

/** El reparto (sus pesos no cambian) con el veredicto, el Stop y el precio de ahora. Sin `ahora`, como se calculó.
 * `capital`: el del portafolio guardado, que no depende de la 💼 Gestión de Riesgo; null mientras se construye.
 * Con varias `partes`, el dinero, las acciones y el riesgo son los de cada una (la suma, los de la primera de cada activo). */
export function repartoDeAhora(
  r: OptimizacionResponse,
  ahora: PortafolioResponse | null,
  capital: number | null,
  activos?: DatosActivos,
  enPartes: Partes = 1,
): RepartoDeAhora {
  // Las capturas de antes traen además el peso que llevaba con la gestión de riesgo: ahora es un reparto más del menú.
  if (!ahora) {
    const guardado = r.filas.reduce((s, f) => s + (num(f['Monto $']) ?? 0), 0);
    // Si su capital ya no es el de entonces, aquellas acciones no valen.
    const otro = capital !== null && Math.abs(capital - guardado) > Math.max(1, capital / 500);
    return {
      columnas: COLS_OPTIMO.filter((k) => (otro && k === 'Monto $') || (r.columnas.includes(k) && !(otro && k === 'Acciones'))),
      filas: otro ? r.filas.map((f) => ({ ...f, 'Monto $': (capital * (num(f['Peso óptimo']) ?? 0)) / 100 })) : r.filas,
      total: null, monto: 0, sinLlegar: [], sobran: false,
    };
  }
  const de = porTicker([...ahora.descartados, ...ahora.filas]);
  const gestion = ahora.gestion_riesgo_activa;
  const monto = capital ?? dineroPropuesto(ahora);
  const deActivo = porTicker(activos?.filas ?? []);
  const hay = (k: string) => (activos?.filas ?? []).some((f) => k in f);
  const [criterios, delActivo] = [(activos?.criterios ?? []).filter(hay), DEL_ACTIVO.filter(hay)];
  let [inversion, riesgo, enUna, sobran] = [0, 0, 0, false];
  const sinLlegar: string[] = [];
  const filas = r.filas.map((f) => {
    const v = de.get(String(f.Ticker));
    const partes = cuantas(enPartes, String(f.Ticker));
    const usd = (monto * (num(f['Peso óptimo']) ?? 0)) / 100 / partes;
    const [precio, sl] = [num(v?.Precio), num(v?.SL)];
    const paso = ahora.fraccionadas ? 10_000 : 1;
    const acciones = precio ? Math.floor((usd / precio) * paso + 1e-9) / paso : null;
    if (partes > 1 && precio && !ahora.fraccionadas) {
      const todas = Math.floor((usd * partes) / precio + 1e-9);
      if (!acciones && todas) sinLlegar.push(String(f.Ticker));
      else if (acciones && todas > acciones * partes) sobran = true;
    }
    const enRiesgo = acciones !== null && precio && sl ? acciones * Math.abs(precio - sl) : null;
    enUna += usd;
    inversion += (acciones ?? 0) * (precio ?? 0);
    riesgo += enRiesgo ?? 0;
    const suyo = deActivo.get(String(f.Ticker));
    // Con su propio nombre: la «Volatilidad» del criterio es del último año, y la del reparto, del histórico elegido.
    const datos = Object.fromEntries([...criterios.map((k) => [datoCriterio(k), suyo?.[k] ?? null]), ...delActivo.map((k) => [k, suyo?.[k] ?? null])]);
    return { ...f, ...datos, ...(v ? { Veredicto: v.Veredicto } : {}), 'Monto $': monto > 0 ? usd : null, Acciones: acciones, SL: sl, TP: num(v?.TP), 'Riesgo $': enRiesgo };
  });
  const conStop = gestion && filas.some((f) => f.SL !== null);
  const se: Record<string, boolean> = { 'Monto $': monto > 0, Acciones: monto > 0, SL: conStop, TP: conStop, 'Riesgo $': conStop && monto > 0 };
  const columnas = COLS_OPTIMO.filter((k) => se[k] ?? r.columnas.includes(k)).flatMap((k) =>
    k === 'Veredicto' ? [...criterios.map(datoCriterio), k] : k === 'Peso óptimo' ? [...delActivo, k] : [k],
  );
  const mismas = lasMismas(enPartes, tickersConPeso(r.filas));
  return {
    columnas,
    filas,
    total:
      monto > 0 && inversion > 0
        ? { monto: mismas ? monto / mismas : enUna, inversion, riesgo: conStop ? riesgo : null, pct: conStop && ahora.capital > 0 ? (100 * riesgo) / ahora.capital : null }
        : null,
    monto,
    sinLlegar,
    sobran,
  };
}

/** El reparto con el dinero, las acciones y el veredicto de ahora, para guardarlo en una captura. Sus pesos no cambian. */
export function conDineroDeAhora(r: OptimizacionResponse, ahora: PortafolioResponse): OptimizacionResponse {
  if (!r.columnas.includes('Monto $') || !dineroPropuesto(ahora)) return r;
  const { filas } = repartoDeAhora(r, ahora, null);
  return { ...r, filas: r.filas.map((f, i) => ({ ...f, Veredicto: filas[i].Veredicto, 'Monto $': filas[i]['Monto $'], Acciones: filas[i].Acciones })) };
}
