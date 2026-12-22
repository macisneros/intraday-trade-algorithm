import type { GraficoResponse, PerfilVolumen, PuntoSerie, VelaGrafico } from '../api/tipos';

/** Estilos de línea de lightweight-charts (LineStyle): 0 sólida, 1 punteada, 2 guiones, 3 guiones largos. */
export const ESTILO = { solida: 0, punteada: 1, guiones: 2, guionesLargos: 3 } as const;

export const COLORES = {
  alcista: '#089981',
  bajista: '#f23645',
  volAlcista: '#26a69a',
  volBajista: '#ef5350',
  vwap: '#ff9800',
  vwapBanda: 'rgba(255, 152, 0, 0.45)',
  ema9: '#29b6f6',
  ema21: '#ab47bc',
  stAlcista: '#00e676',
  stBajista: '#ff1744',
  fondo: '#0f0f10',
} as const;

export interface LineaPrecio {
  precio: number;
  color: string;
  estilo: number;
  ancho: number;
  titulo: string;
  /** false: solo la etiqueta (el nivel coincide con otra línea ya dibujada). */
  lineaVisible: boolean;
}

// Mismos colores y trazos que la gráfica de Streamlit (ui/charts_view.py).
const ESTILOS_NIVELES: Record<string, [string, number]> = {
  'Máx. ayer': ['#ff8a65', ESTILO.punteada],
  'Mín. ayer': ['#4db6ac', ESTILO.punteada],
  'Cierre ayer': ['#90a4ae', ESTILO.guiones],
  'Máx. Pre': ['#f48fb1', ESTILO.punteada],
  'Mín. Pre': ['#80deea', ESTILO.punteada],
  'Máx. semana': ['#ff8a65', ESTILO.punteada],
  'Mín. semana': ['#4db6ac', ESTILO.punteada],
  'Máx. 12 sem.': ['#ff8a65', ESTILO.punteada],
  'Mín. 12 sem.': ['#4db6ac', ESTILO.punteada],
};

function usd(v: number): string {
  return `$${v.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

function valido(v: number | null | undefined): v is number {
  return typeof v === 'number' && Number.isFinite(v) && v > 0;
}

/** Líneas horizontales sobre las velas: ORB, niveles clave, 🧱 niveles 1D·1W·1M, perfil y posiciones. */
/** Stop y objetivo de la señal actual (modo básico). */
export interface SenalGrafico {
  direccion: 'COMPRA' | 'VENTA';
  sl: number | null;
  tp: number | null;
}

export function lineasDePrecio(
  d: GraficoResponse,
  opciones: { nivelesHtf: boolean; perfil: boolean; basico?: boolean; senal?: SenalGrafico | null },
): LineaPrecio[] {
  const lineas: LineaPrecio[] = [];
  // Modo básico: solo tus operaciones y el plan de la señal actual (sin ORB ni niveles técnicos).
  // Con una o más posiciones abiertas en el activo mandan sus líneas: el plan de la señal no se dibuja.
  if (opciones.basico) {
    const sn = d.posiciones.length > 0 ? null : opciones.senal;
    if (sn && valido(sn.sl)) {
      const quien = sn.direccion === 'COMPRA' ? 'compras' : 'vendes';
      lineas.push({ precio: sn.sl, color: '#ff8a80', estilo: ESTILO.punteada, ancho: 1, titulo: `Stop si ${quien} ${usd(sn.sl)}`, lineaVisible: true });
    }
    if (sn && valido(sn.tp)) {
      lineas.push({ precio: sn.tp, color: '#b9f6ca', estilo: ESTILO.punteada, ancho: 1, titulo: `Objetivo ${usd(sn.tp)}`, lineaVisible: true });
    }
    return lineas.concat(lineasPosiciones(d));
  }
  if (!d.es_swing && valido(d.orb_high) && valido(d.orb_low)) {
    lineas.push({ precio: d.orb_high, color: '#4caf50', estilo: ESTILO.guiones, ancho: 1, titulo: 'ORB High', lineaVisible: true });
    lineas.push({ precio: d.orb_low, color: '#f44336', estilo: ESTILO.guiones, ancho: 1, titulo: 'ORB Low', lineaVisible: true });
  }
  for (const n of d.niveles_clave) {
    if (!valido(n.valor)) continue;
    const [color, estilo] = ESTILOS_NIVELES[n.nombre] ?? ['#b0bec5', ESTILO.punteada];
    lineas.push({ precio: n.valor, color, estilo, ancho: 1, titulo: `${n.nombre} ${usd(n.valor)}`, lineaVisible: true });
  }
  if (opciones.nivelesHtf && !d.es_swing) {
    const ya = d.niveles_clave.map((n) => n.valor).filter(valido);
    for (const nv of d.niveles_htf) {
      if (!valido(nv.nivel)) continue;
      const esRes = nv.tipo === 'Resistencia';
      const coincide = ya.some((v) => Math.abs(nv.nivel - v) <= Math.max(0.01, nv.nivel * 0.0005));
      lineas.push({
        precio: nv.nivel,
        color: esRes ? '#ef5350' : '#26a69a',
        estilo: ESTILO.guionesLargos,
        ancho: 1,
        titulo: `🧱 ${esRes ? 'Resistencia' : 'Soporte'} ${nv.marcos.join('·')} ${usd(nv.nivel)}`,
        lineaVisible: !coincide,
      });
    }
  }
  if (opciones.perfil && d.perfil) {
    const p = d.perfil;
    const niveles: [number | null, string, string, number][] = [
      [p.poc, 'POC', '#ffc107', ESTILO.solida],
      [p.vah, 'VAH', '#5c8dff', ESTILO.punteada],
      [p.val, 'VAL', '#5c8dff', ESTILO.punteada],
    ];
    for (const [v, nombre, color, estilo] of niveles) {
      if (valido(v)) lineas.push({ precio: v, color, estilo, ancho: 1, titulo: `${nombre} ${v.toFixed(2)}`, lineaVisible: true });
    }
  }
  return lineas.concat(lineasPosiciones(d));
}

/** Entrada, SL y TP de tus posiciones abiertas en este activo. */
function lineasPosiciones(d: GraficoResponse): LineaPrecio[] {
  const lineas: LineaPrecio[] = [];
  for (const pos of d.posiciones) {
    const f = pos.ficticia;
    if (valido(pos.entrada)) {
      lineas.push({
        precio: pos.entrada,
        color: f ? '#ba68c8' : '#2979ff',
        estilo: f ? ESTILO.punteada : ESTILO.solida,
        ancho: 2,
        titulo: f ? `🧪 Entrada ${pos.direccion} (Ficticia) ${usd(pos.entrada)}` : `📌 Entrada ${pos.direccion} ${usd(pos.entrada)}`,
        lineaVisible: true,
      });
    }
    if (valido(pos.sl)) {
      lineas.push({
        precio: pos.sl,
        color: '#ff5252',
        estilo: f ? ESTILO.punteada : ESTILO.guiones,
        ancho: 2,
        titulo: f ? `🛑 SL Ficticia ${usd(pos.sl)}` : `🛑 SL Pos. ${usd(pos.sl)}`,
        lineaVisible: true,
      });
    }
    if (valido(pos.tp)) {
      lineas.push({
        precio: pos.tp,
        color: '#00e676',
        estilo: f ? ESTILO.punteada : ESTILO.guiones,
        ancho: 2,
        titulo: f ? `🎯 TP Ficticia ${usd(pos.tp)}` : `🎯 TP Pos. ${usd(pos.tp)}`,
        lineaVisible: true,
      });
    }
  }
  return lineas;
}

/** Volumen por vela: verde si cerró arriba, rojo si cerró abajo. */
export function barrasVolumen(velas: VelaGrafico[]): { time: number; value: number; color: string }[] {
  return velas.map((v) => ({ time: v.time, value: v.volume, color: v.close >= v.open ? COLORES.volAlcista : COLORES.volBajista }));
}

/** TTM Squeeze Momentum: verde claro/oscuro si sube/baja sobre 0, rojo claro/oscuro si baja/sube bajo 0. */
export function barrasSqueeze(mom: PuntoSerie[]): { time: number; value: number; color: string }[] {
  return mom.map((p, i) => {
    const prev = i > 0 ? mom[i - 1].value : p.value;
    const color = p.value >= 0 ? (p.value >= prev ? '#00e676' : '#2e7d32') : p.value <= prev ? '#ff1744' : '#8e2438';
    return { time: p.time, value: p.value, color };
  });
}

/** Puntos de Squeeze On/Off sobre el 0 (rojo = comprimido). */
export function puntosSqueeze(on: { time: number; on: boolean }[]): { time: number; value: number; color: string }[] {
  return on.map((p) => ({ time: p.time, value: 0, color: p.on ? '#ff1744' : '#00e676' }));
}

/** Color de cada nivel del perfil de volumen (POC amarillo, zona de valor azul, resto gris). */
export function coloresPerfil(p: PerfilVolumen): string[] {
  return p.volumen.map((_, i) =>
    i === p.i_poc ? 'rgba(255,193,7,0.55)' : i >= p.i_val && i <= p.i_vah ? 'rgba(41,98,255,0.28)' : 'rgba(120,123,134,0.22)',
  );
}

/** «Cierra en mm:ss» para la vela en curso; null si ya cerró o el marco no la tiene (1D, 1W). */
export function cuentaAtras(cierreMs: number | null, ahoraMs: number): string | null {
  if (!cierreMs) return null;
  const resta = Math.floor((cierreMs - ahoraMs) / 1000);
  if (resta <= 0) return null;
  const h = Math.floor(resta / 3600);
  const m = Math.floor((resta % 3600) / 60);
  const s = resta % 60;
  const mmss = `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
  return h ? `${h}:${mmss}` : mmss;
}
