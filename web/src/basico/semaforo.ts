import type { FilaRadar, PosicionBasico } from '../api/tipos';
import { clasePar, textoCantidadPar, textoPrecio } from '../util/pares';

/** Lectura en lenguaje sencillo de una fila del Radar para el modo básico. */

export type Luz = 'verde' | 'amarillo' | 'rojo';

export interface LecturaProb {
  pct: number | null;
  ev: number | null;
  fiabilidad: string | null;
  sinDatos: string | null;
}

const FIABILIDADES = ['muy alta', 'muy baja', 'alta', 'media', 'baja'] as const;
const FIABLES = new Set(['media', 'alta', 'muy alta']);

/** Desarma «42% (N=9 · 🔴 muy baja · -2: …) · EV +0.26R». */
export function leerProbExito(valor: unknown): LecturaProb {
  const txt = String(valor ?? '').trim();
  if (!txt || txt.startsWith('⚪') || txt.startsWith('⏳')) {
    return {
      pct: null,
      ev: null,
      fiabilidad: null,
      sinDatos: txt.startsWith('⏳')
        ? 'Aún no hay suficiente historia para este activo'
        : 'Todavía no hay probabilidad calculada',
    };
  }
  const pct = Number.parseFloat(txt.split('%')[0]);
  let ev: number | null = null;
  if (txt.includes('EV ')) {
    const partes = txt.split('EV ');
    const n = Number.parseFloat(partes[partes.length - 1].replace('R', '').trim());
    ev = Number.isFinite(n) ? n : null;
  }
  const bajo = txt.toLowerCase();
  const fiabilidad = FIABILIDADES.find((f) => bajo.includes(f)) ?? null;
  return { pct: Number.isFinite(pct) ? pct : null, ev, fiabilidad, sinDatos: null };
}

/**
 * 🟢 EV ≥ +0.10R con fiabilidad media o mejor · 🔴 EV ≤ −0.10R · 🟡 el resto
 * (EV cerca de 0, poca historia o sin probabilidad).
 */
export function luzDeSenal(p: LecturaProb): Luz {
  if (p.ev == null) return 'amarillo';
  if (p.ev <= -0.1) return 'rojo';
  if (p.ev >= 0.1 && p.fiabilidad != null && FIABLES.has(p.fiabilidad)) return 'verde';
  return 'amarillo';
}

export const TEXTO_LUZ: Record<Luz, string> = {
  verde: '🟢 Buena oportunidad',
  amarillo: '🟡 Dudosa',
  rojo: '🔴 Mejor no',
};

export function explicarLuz(p: LecturaProb, luz: Luz): string {
  if (p.sinDatos) return `${p.sinDatos}: decide con cuidado.`;
  if (luz === 'verde') return 'Históricamente, señales así ganan dinero a la larga.';
  if (luz === 'rojo') return 'Históricamente, señales así pierden dinero a la larga.';
  if (p.ev != null && p.ev > -0.1 && p.ev < 0.1) return 'A la larga, señales así casi ni ganan ni pierden.';
  return 'Gana a la larga, pero con pocas señales parecidas: puede ser casualidad.';
}

/** «Por cada $100 arriesgados…» a partir del EV en R. */
export function textoEv(ev: number | null): string | null {
  if (ev == null) return null;
  const usd = Math.round(Math.abs(ev) * 100);
  if (usd === 0) return 'Por cada $100 que arriesgas, a la larga ni ganas ni pierdes.';
  return ev > 0
    ? `Por cada $100 que arriesgas, a la larga ganas unos $${usd} de media.`
    : `Por cada $100 que arriesgas, a la larga pierdes unos $${usd} de media.`;
}

/** Fuerza de la señal según |Confluencia| (escala −10 a +10). */
export function fuerzaSenal(confluencia: unknown): string {
  const c = Math.abs(Number(confluencia));
  if (!Number.isFinite(c)) return '—';
  if (c >= 8.5) return 'muy alta';
  if (c >= 7) return 'alta';
  if (c >= 5) return 'media';
  return 'baja';
}

const ORDEN_LUZ: Record<Luz, number> = { verde: 0, amarillo: 1, rojo: 2 };

/** Las que desaceleran al final; después, por color y, en el mismo color, primero la señal más fuerte. */
export function ordenarSenales<T extends { fila: FilaRadar; desacelerando: boolean; luz: Luz }>(lista: T[]): T[] {
  const fuerza = (t: T) => Math.abs(Number(t.fila.Confluencia)) || 0;
  return [...lista].sort(
    (a, b) =>
      Number(a.desacelerando) - Number(b.desacelerando) || ORDEN_LUZ[a.luz] - ORDEN_LUZ[b.luz] || fuerza(b) - fuerza(a),
  );
}

export function direccionDe(fila: FilaRadar): 'COMPRA' | 'VENTA' | null {
  const v = String(fila.Veredicto ?? '').toUpperCase();
  if (v.startsWith('COMPRA')) return 'COMPRA';
  if (v.startsWith('VENTA')) return 'VENTA';
  return null;
}

export function esDesacelerando(fila: FilaRadar): boolean {
  return String(fila.Veredicto ?? '').toUpperCase().includes('DESACELERANDO');
}

/** Valor tal como lo da el Radar («-» = sin dato). */
export function texto(valor: unknown): string {
  const t = String(valor ?? '').trim();
  return !t || t === '-' || t === 'nan' ? '—' : t;
}

/** Dinero (o, con `ticker`, un precio suyo): el Radar ya lo da como «$1,234.56»; si llega un número se formatea. */
export function dinero(valor: unknown, ticker = ''): string {
  if (typeof valor === 'number' && Number.isFinite(valor)) {
    if (clasePar(ticker)) return textoPrecio(valor, ticker);
    return `$${valor.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  }
  const t = texto(valor);
  return t === '—' || t.startsWith('$') || (ticker && clasePar(ticker)) ? t : `$${t}`;
}

/** De dónde es una operación (o varias): «1D», «4h y 1D», «1D (de un portafolio guardado)». */
export function origenPosicion(lista: PosicionBasico[]): string {
  const marcos = [...new Set(lista.map((p) => p.marco).filter(Boolean))].join(' y ');
  return lista.some((p) => p.de_portafolio) ? `${marcos} (de un portafolio guardado)` : marcos;
}

/** «12 acciones», «0.10 lotes» o «0.0571 BTC». */
export const conAcciones = (n: number, ticker: string) => (clasePar(ticker) ? textoCantidadPar(n, ticker) : `${accionesTexto(n)} acciones`);

/** Acciones que pueden faltar para dar el plan por completo. La misma regla que `tolerancia` (nucleo/partes_entrada.py). */
export const toleranciaPlan = (total: number) => Math.min(0.01, 0.015 * total);

/** Acciones: enteras tal cual; fraccionadas con 2 decimales (4 si es menos de una). */
export function accionesTexto(n: number, ticker = ''): string {
  if (clasePar(ticker)) return textoCantidadPar(n, ticker);
  return Number.isInteger(n) ? String(n) : n.toFixed(n >= 1 ? 2 : 4);
}
