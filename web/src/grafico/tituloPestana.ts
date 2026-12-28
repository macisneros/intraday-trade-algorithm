import { useEffect } from 'react';
import type { PosicionGrafico } from '../api/tipos';
import { cambioUsd, textoPrecio } from '../util/pares';

export const TITULO_APP = 'Warren Strategy';

/** Desde qué confluencia la señal va doble: a medio camino entre el umbral del veredicto de ese marco y 10. */
export function umbralDoble(umbral: number): number {
  return umbral + (10 - umbral) / 2;
}

/** ▲ compra, ▼ venta (▲▲ ▼▼ con la confluencia a medio camino entre el umbral y 10), △ ▽ si va desacelerando y –
 * si es neutro (o aún no se sabe). */
export function flechaVeredicto(veredicto: unknown, confluencia?: unknown, umbral?: number | null): string {
  const v = String(veredicto ?? '').trim().toUpperCase();
  const frena = v.includes('DESACELERANDO');
  const c = typeof confluencia === 'number' ? confluencia : Number.parseFloat(String(confluencia ?? ''));
  const doble = !frena && typeof umbral === 'number' && Number.isFinite(umbral) && Number.isFinite(c) && Math.abs(c) >= umbralDoble(umbral);
  if (v.startsWith('COMPRA')) return frena ? '△' : doble && c > 0 ? '▲▲' : '▲';
  if (v.startsWith('VENTA')) return frena ? '▽' : doble && c < 0 ? '▼▼' : '▼';
  return '–';
}

/** 💵 Lo que van ganando (o perdiendo) en dólares las posiciones abiertas de ese activo con ese precio, sin comisiones;
 * `null` sin ninguna o sin precio. */
export function gananciaAbierta(posiciones: PosicionGrafico[], precio: number | null | undefined, ticker: string): number | null {
  if (typeof precio !== 'number' || !Number.isFinite(precio)) return null;
  let total = 0;
  let alguna = false;
  for (const p of posiciones) {
    if (typeof p.entrada !== 'number' || typeof p.cantidad !== 'number' || !(p.cantidad > 0)) continue;
    const signo = String(p.direccion).toUpperCase() === 'SHORT' ? -1 : 1;
    total += (precio - p.entrada) * p.cantidad * signo * cambioUsd(ticker, precio, p.cambio_usd);
    alguna = true;
  }
  return alguna ? total : null;
}

/** «+$42.30» / «−$15.00». */
export function textoGanancia(valor: number): string {
  const abs = Math.abs(valor).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  return `${valor < 0 ? '−' : '+'}$${abs}`;
}

/** «NAS100 5m 27,762.80 ▲», como el que pone TradingView en la pestaña del navegador; con una posición abierta,
 * detrás lo que va ganando: «ORCL 5m $115.77 ▲ · +$42.30». */
export function tituloDeActivo(
  ticker: string,
  marco: string,
  precio: number | null | undefined,
  veredicto: unknown,
  confluencia?: unknown,
  umbral?: number | null,
  ganancia?: number | null,
): string {
  if (!ticker) return TITULO_APP;
  const p = typeof precio === 'number' && Number.isFinite(precio) ? ` ${textoPrecio(precio, ticker)}` : '';
  const g = typeof ganancia === 'number' && Number.isFinite(ganancia) ? ` · ${textoGanancia(ganancia)}` : '';
  return `${ticker}${marco ? ` ${marco}` : ''}${p} ${flechaVeredicto(veredicto, confluencia, umbral)}${g}`;
}

// El título lo arman dos partes de la app: el gráfico (activo, marco, precio y flecha) y las notificaciones sin ver.
let base: string | null = null;
let avisos = 0;

function aplicar(): void {
  document.title = `${avisos > 0 ? `(${avisos}) ` : ''}${base || TITULO_APP}`;
}

/** 🔔 Cuántas notificaciones hay sin ver: van delante, como «(2) NAS100 5m 27,762.80 ▲». */
export function fijarAvisosTitulo(n: number): void {
  avisos = Number.isFinite(n) && n > 0 ? Math.floor(n) : 0;
  aplicar();
}

/** El título del navegador dice el activo de 4️⃣ Gráfico, su marco, su precio y hacia dónde apunta, también con otra
 * pestaña de la app a la vista (como TradingView con su gráfico). */
export function useTituloPestana(titulo: string | null): void {
  useEffect(() => {
    base = titulo;
    aplicar();
  }, [titulo]);
  useEffect(
    () => () => {
      base = null;
      aplicar();
    },
    [],
  );
}
