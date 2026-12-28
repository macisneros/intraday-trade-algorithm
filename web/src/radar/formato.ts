/**
 * Formato y colores de celdas de la pestaña «1️⃣ Radar y Decisión».
 * Copia fiel de los estilos de `ui/tab_decision_view.py` (`_estilizar_*`) y de los formatos
 * numéricos de `st.column_config` para que la tabla se vea igual que en Streamlit.
 */
import type { CSSProperties } from 'react';
import type { FilaRadar } from '../api/tipos';
import { clasePar, textoPrecio } from '../util/pares';

type Valor = FilaRadar[string];

const NEGRITA_800: CSSProperties = { fontWeight: 800 };

export function estiloVeredicto(valor: Valor): CSSProperties {
  const txt = String(valor ?? '').trim().toUpperCase();
  if (txt === 'COMPRA') return { backgroundColor: '#00c853', color: '#000000', ...NEGRITA_800 };
  if (txt === 'COMPRA DESACELERANDO') return { backgroundColor: '#f9a825', color: '#000000', ...NEGRITA_800 };
  if (txt === 'VENTA') return { backgroundColor: '#ff1744', color: '#ffffff', ...NEGRITA_800 };
  if (txt === 'VENTA DESACELERANDO') return { backgroundColor: '#ef6c00', color: '#ffffff', ...NEGRITA_800 };
  if (txt === 'ESPERAR / NEUTRAL (LATERAL)') return { backgroundColor: '#3b4060', color: '#dfe4ff', fontWeight: 600 };
  if (['EXTENDIDO', 'LATERAL', 'RECHAZO', 'CERCA', 'SIN CAPITAL'].some((k) => txt.includes(k))) {
    return { backgroundColor: '#f39c12', color: '#000000', fontWeight: 700 };
  }
  return { backgroundColor: '#2f3542', color: '#ced6e0', fontWeight: 500 };
}

/** Desde aquí la señal del 📏 Barrido es probable, y por debajo de la otra, poco probable. */
export const PROB_ALTA = 0.7;
export const PROB_BAJA = 0.3;

/** Color del veredicto con más o menos fuerza según su probabilidad 🎲: relleno, a medias o solo el borde. */
export function estiloPorProbabilidad(veredicto: string, prob: number | null): CSSProperties {
  const base = estiloVeredicto(veredicto);
  const color = String(base.backgroundColor);
  if (veredicto.startsWith('ESPERAR')) return { ...base, border: '1px solid transparent' };
  if (prob === null || prob >= PROB_ALTA) return { ...base, border: `1px solid ${color}` };
  if (prob >= PROB_BAJA) return { backgroundColor: `${color}59`, color: '#ffffff', fontWeight: 700, border: `1px solid ${color}` };
  return { backgroundColor: 'transparent', color, fontWeight: 600, border: `1px solid ${color}66` };
}

export function estiloDivergencia(valor: Valor): CSSProperties {
  return String(valor ?? '').includes('Giro') ? { color: '#c084fc', fontWeight: 700 } : {};
}

export function estiloRegimen(valor: Valor): CSSProperties {
  const txt = String(valor ?? '').trim().toUpperCase();
  return txt.includes('LATERAL') || txt.includes('CHOP') ? { color: '#f39c12', fontWeight: 700 } : {};
}

const AMBAR: CSSProperties = { color: '#f39c12', fontWeight: 700 };

export function estiloEspacio(valor: Valor, umbralPct = 50, umbralAtr = 1.5): CSSProperties {
  const txt = String(valor ?? '').trim().split(' - $', 1)[0].trim();
  if (txt === 'Libre') return { color: '#00c853', fontWeight: 600 };
  if (txt.startsWith('Cerca:')) return AMBAR;
  if (txt.includes(' ATR (')) {
    const num = Number.parseFloat(txt.split(' ATR (', 1)[0].replace('Cerca:', '').trim());
    if (Number.isFinite(num) && num < umbralAtr) return AMBAR;
  }
  if (txt.includes('Choca al ') && txt.includes('%')) {
    const num = Number.parseFloat(txt.split('Choca al ')[1].split('%')[0].trim());
    if (Number.isFinite(num) && num < umbralPct) return AMBAR;
  }
  return {};
}

export function estiloContexto(valor: Valor): CSSProperties {
  if (valor === null || valor === undefined || valor === '') return {};
  const num = Number(valor);
  if (!Number.isFinite(num)) return {};
  if (num > 1) return { color: '#2e7d32', fontWeight: 700 };
  if (num < 1) return { color: '#c62828', fontWeight: 700 };
  return {};
}

const VERDE_FUERTE: CSSProperties = { backgroundColor: 'rgba(0, 230, 118, 0.16)', color: '#00e676', fontWeight: 800 };
const ROJO_FUERTE: CSSProperties = { backgroundColor: 'rgba(255, 82, 82, 0.16)', color: '#ff5252', fontWeight: 800 };

export function estiloProbExito(valor: Valor): CSSProperties {
  const txt = String(valor ?? '').trim();
  if (txt.startsWith('⚪')) return { color: '#90a4ae' };
  if (txt.startsWith('⏳')) return { color: '#ffd54f', fontWeight: 600 };
  if (txt.includes('EV ')) {
    const partes = txt.split('EV ');
    const ev = Number.parseFloat(partes[partes.length - 1].replace('R', '').trim());
    if (Number.isFinite(ev)) {
      if (ev >= 0.5) return VERDE_FUERTE;
      if (ev >= 0.1) return { color: '#69f0ae', fontWeight: 700 };
      if (ev > -0.1) return { color: '#cfd8dc', fontWeight: 600 };
      if (ev > -0.5) return { color: '#ffa726', fontWeight: 700 };
      return ROJO_FUERTE;
    }
  }
  const pct = Number.parseFloat(txt.split('%')[0].trim());
  if (!Number.isFinite(pct) || txt === '') return {};
  if (pct >= 80) return VERDE_FUERTE;
  if (pct >= 60) return { color: '#69f0ae', fontWeight: 700 };
  if (pct >= 45) return { color: '#cfd8dc', fontWeight: 600 };
  if (pct >= 25) return { color: '#ffa726', fontWeight: 700 };
  return ROJO_FUERTE;
}

/** 💾 Portafolios guardados: lo que pide comprar en verde, lo que pide quitar en ámbar y el resto, sin llamar la atención. */
function estiloQueHacer(valor: Valor): CSSProperties {
  const txt = String(valor ?? '');
  if (/^(Comprar|Vender|Recomprar|Sobra)/.test(txt)) return txt.startsWith('Comprar') ? { color: '#69f0ae', fontWeight: 700 } : AMBAR;
  return { color: '#90a4ae' };
}

export function estiloCelda(
  columna: string,
  valor: Valor,
  umbralPct = 50,
  umbralAtr = 1.5,
): CSSProperties {
  switch (columna) {
    case 'Veredicto':
      return estiloVeredicto(valor);
    case 'Divergencia':
      return estiloDivergencia(valor);
    case 'Regimen':
      return estiloRegimen(valor);
    case 'Espacio':
      return estiloEspacio(valor, umbralPct, umbralAtr);
    case 'Contexto':
      return estiloContexto(valor);
    case 'Prob_1R':
      return estiloProbExito(valor);
    case 'Qué hacer':
      return estiloQueHacer(valor);
    case 'Entrada':
    case 'Salida':
      // Texto largo con el plan completo: columna ancha y en varias líneas.
      return { minWidth: 340, maxWidth: 480, whiteSpace: 'normal', lineHeight: 1.35 };
    default:
      return {};
  }
}

const COLS_PRECIO = new Set(['Precio', 'Precio al capturar', 'SL', 'TP', 'ATR', 'VWAP', 'EMA_9', 'EMA_21']);

/** Una celda de una tabla de activos: los precios de criptos y divisas, con sus decimales. */
export function celdaDe(fila: FilaRadar, columna: string, formato: string | null | undefined): string {
  const [v, tk] = [fila[columna], String(fila.Ticker ?? '')];
  if (typeof v !== 'number' || !Number.isFinite(v) || !COLS_PRECIO.has(columna) || !clasePar(tk)) return formatearCelda(v, formato);
  // El ATR es una distancia: con los decimales del precio, si está.
  return textoPrecio(v, tk, typeof fila.Precio === 'number' ? fila.Precio : null).replace('$', formato?.startsWith('$') ? '$' : '');
}

/** Aplica los formatos tipo printf de `st.column_config` usados en la tabla ("%.2f", "$%.2f", "%+.2f ATR"). */
export function formatearCelda(valor: Valor, formato: string | null | undefined): string {
  if (valor === null || valor === undefined) return '';
  if (typeof valor === 'boolean') return valor ? 'Sí' : 'No';
  if (!formato || typeof valor !== 'number' || !Number.isFinite(valor)) return String(valor);
  if (formato === '%d') return String(Math.round(valor));
  const m = /^(.*?)%(\+?)(,?)\.(\d+)f(.*)$/.exec(formato);
  if (!m) return String(valor);
  const [, antes, signo, miles, decimales, despues] = m;
  const d = Number(decimales);
  const num = miles ? valor.toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d }) : valor.toFixed(d);
  const conSigno = signo && valor >= 0 ? `+${num}` : num;
  return `${antes}${conSigno}${despues.replace('%%', '%')}`;
}

export type DireccionOrden = 'asc' | 'desc';

export function ordenarFilas(filas: FilaRadar[], columna: string | null, dir: DireccionOrden): FilaRadar[] {
  if (!columna) return filas;
  const factor = dir === 'asc' ? 1 : -1;
  return [...filas].sort((a, b) => {
    const va = a[columna];
    const vb = b[columna];
    const vacioA = va === null || va === undefined || va === '';
    const vacioB = vb === null || vb === undefined || vb === '';
    if (vacioA && vacioB) return 0;
    if (vacioA) return 1; // los vacíos siempre al final
    if (vacioB) return -1;
    if (typeof va === 'number' && typeof vb === 'number') return (va - vb) * factor;
    return String(va).localeCompare(String(vb), 'es', { numeric: true }) * factor;
  });
}

export const FILTROS_VEREDICTO = ['Todos', 'Compras', 'Ventas', 'Esperar'] as const;
export type FiltroVeredicto = (typeof FILTROS_VEREDICTO)[number];

export function filtrarFilas(filas: FilaRadar[], busqueda: string, veredicto: FiltroVeredicto): FilaRadar[] {
  const q = busqueda.trim().toUpperCase();
  return filas.filter((f) => {
    if (q && !String(f.Ticker ?? '').toUpperCase().includes(q)) return false;
    const v = String(f.Veredicto ?? '').trim().toUpperCase();
    if (veredicto === 'Compras') return v.startsWith('COMPRA');
    if (veredicto === 'Ventas') return v.startsWith('VENTA');
    if (veredicto === 'Esperar') return !v.startsWith('COMPRA') && !v.startsWith('VENTA');
    return true;
  });
}
