import type { FilaRadar, GraficoResponse, InferiorVela, PerfilVolumen, PuntoSerie, RecorridoDia, VelaGrafico } from '../api/tipos';
import { COLOR_OPERACION, colorOperacion, marcasOperacion, operacionVisible, pctEnCurso, puntosOperacion } from './operacion';
import { colorVale, puntosVale, sueltosVale, valeEnCurso } from './vale';
import { clasePar, decimalesPrecio, enDolares, pasoPrecio, textoPrecio } from '../util/pares';

/** Estilos de línea de lightweight-charts (LineStyle): 0 sólida, 1 punteada, 2 guiones, 3 guiones largos. */
export const ESTILO = { solida: 0, punteada: 1, guiones: 2, guionesLargos: 3 } as const;

/** Marcos cuya vela en curso ya viene publicada a medias: la de en vivo y la 👻 fantasma ocupan su sitio. */
export const esMarcoDias = (marco: string) => marco === '1D' || marco === '1W';

/** El gráfico sin las velas desde esa hora ni lo que se dibuja con ellas: ahí va la que aún no cierra. */
export function sinVelasDesde(d: GraficoResponse, desde: number): GraficoResponse {
  const antes = <T extends { time: number }>(xs: T[]) => xs.filter((x) => x.time < desde);
  return {
    ...d,
    velas: antes(d.velas),
    series: Object.fromEntries(Object.entries(d.series).map(([k, v]) => [k, v ? antes(v) : v])) as GraficoResponse['series'],
    squeeze_on: d.squeeze_on ? antes(d.squeeze_on) : d.squeeze_on,
    votos: d.votos ? antes(d.votos) : d.votos,
    confluencia: d.confluencia ? { ...d.confluencia, puntos: antes(d.confluencia.puntos ?? []) } : d.confluencia,
  };
}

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
  const usd = (v: number) => textoPrecio(v, d.ticker);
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
      const coincide = ya.some((v) => Math.abs(nv.nivel - v) <= Math.max(pasoPrecio(nv.nivel, d.ticker), nv.nivel * 0.0005));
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
      if (valido(v)) lineas.push({ precio: v, color, estilo, ancho: 1, titulo: `${nombre} ${textoPrecio(v, d.ticker).replace('$', '')}`, lineaVisible: true });
    }
  }
  return lineas.concat(lineasPosiciones(d));
}

/** Entrada, SL y TP de tus posiciones abiertas en este activo. */
function lineasPosiciones(d: GraficoResponse): LineaPrecio[] {
  const usd = (v: number) => textoPrecio(v, d.ticker);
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

export type GraficoInferior = 'volumen' | 'squeeze' | 'votos' | 'confluencia' | 'atr' | 'rvol' | 'fuerza' | 'operacion' | 'vale';

/** RVOL de cada vela: gris con menos volumen de lo normal a esa hora, azul normal y ámbar desde 1.5x. No dice la dirección. */
export const colorRvol = (v: number) => (v >= 1.5 ? '#f59e0b' : v >= 1 ? '#3b82f6' : '#64748b');

export const colorFuerza = (v: number) => (v >= 0 ? COLORES.volAlcista : COLORES.volBajista);

export const textoRvol = (v: number) => `${v.toFixed(2)}x`;

export const textoFuerza = (v: number) => `${v > 0 ? '+' : ''}${v.toFixed(2)}%`;

/** El SPY no se compara consigo mismo, y criptos, divisas, índices y materias primas van por su cuenta, como en `Alpha %`. */
export const sinCompararConSpy = (ticker: string) => ticker.trim().toUpperCase() === 'SPY' || Boolean(clasePar(ticker));

export const COLOR_ATR = '#f23645';

/** Decimales del ATR: uno más que el precio, porque en 5m suele ser de unos centavos. */
export const decimalesAtr = (precio: number, ticker: string) => decimalesPrecio(precio, ticker) + 1;

/** ATR de una vela y qué parte del precio es: «$0.091 (0.34%)». */
export function textoAtr(atr: number, precio: number, ticker: string): string {
  const pct = precio > 0 ? ` (${((atr / precio) * 100).toFixed(2)}%)` : '';
  return `${enDolares(ticker) ? '$' : ''}${atr.toFixed(decimalesAtr(precio, ticker))}${pct}`;
}

/** «Recorrido de hoy: $0.88, el 73% de lo que suele moverse en un día ($1.21)», contando también la vela en curso si es de esa sesión. */
export function textoRecorrido(
  r: RecorridoDia | null | undefined,
  ticker: string,
  marco: string,
  vivo: Pick<VelaSupuesta, 'time' | 'high' | 'low'> | null,
): { texto: string; pct: number } | null {
  if (!r || !(r.atr_diario > 0)) return null;
  // En 1D y 1W la vela en curso lleva otra hora, y la de la semana no es solo de hoy.
  const enSesion = vivo && !esMarcoDias(marco) && vivo.time >= r.desde && vivo.time < r.hasta;
  const maximo = enSesion ? Math.max(r.maximo, vivo.high) : r.maximo;
  const minimo = enSesion ? Math.min(r.minimo, vivo.low) : r.minimo;
  const pct = Math.round(((maximo - minimo) / r.atr_diario) * 100);
  // Ya se mueve la sesión siguiente, pero aún no ha cerrado ninguna vela suya.
  const otraSesion = vivo && !esMarcoDias(marco) && vivo.time >= r.hasta && Math.floor(vivo.time / 86400) !== Math.floor(r.desde / 86400);
  const [, mes, dia] = r.dia.split('-');
  const cuando = r.es_hoy && !otraSesion ? 'Recorrido de hoy' : `Recorrido del ${dia}/${mes}`;
  const usd = (v: number) => textoPrecio(v, ticker, maximo);
  return { pct, texto: `${cuando}: ${usd(maximo - minimo)}, el ${pct}% de lo que suele moverse en un día (${usd(r.atr_diario)})` };
}

/** Vela que aún no cierra: la de «Precio en vivo» o la 👻 fantasma. */
export interface VelaSupuesta {
  time: number;
  open: number;
  high: number;
  low: number;
  close: number;
  abajo?: InferiorVela | null;
}

/** Capa del gráfico inferior con lo que aportan las velas que aún no cierran. */
export interface CapaExtra {
  clave: string;
  tipo: 'barra' | 'linea' | 'punto';
  color: string;
  guiones?: boolean;
  puntos: { time: number; value: number; color?: string }[];
}

const VIOLETA = 'rgba(167,139,250,0.55)';

/** Probabilidad en porcentaje entero, sin afirmar nunca 0 % ni 100 %. */
export function pctProb(p: number): string {
  if (p < 0.01) return '<1%';
  return p > 0.99 ? '>99%' : `${Math.round(p * 100)}%`;
}

/**
 * 🎲 Probabilidad total de cada veredicto del 📏 barrido, sumando sus tramos (la misma señal puede salir en zonas
 * de precio separadas). Solo si alguno sale en más de un tramo: si no, repetiría lo que ya dice cada uno. De más a menos.
 */
export function totalesPorVeredicto(tramos: { veredicto: string; prob: number | null }[]): { veredicto: string; prob: number }[] {
  const suma = new Map<string, number>();
  const veces = new Map<string, number>();
  for (const t of tramos) {
    if (typeof t.prob !== 'number') continue;
    suma.set(t.veredicto, (suma.get(t.veredicto) ?? 0) + t.prob);
    veces.set(t.veredicto, (veces.get(t.veredicto) ?? 0) + 1);
  }
  if (![...veces.values()].some((n) => n > 1)) return [];
  return [...suma.entries()].map(([veredicto, prob]) => ({ veredicto, prob })).sort((a, b) => b.prob - a.prob);
}

/** Fila del resumen con el Espacio en dólares por acción y la columna «R» (1R en $). */
export function filaConEspacio(fila: FilaRadar, espUsd: number | null | undefined, rEsp: number | null | undefined, precio?: number | null): FilaRadar {
  const f = { ...fila };
  const usd = (v: number) => textoPrecio(v, String(fila.Ticker ?? ''), precio);
  if (typeof espUsd === 'number' && espUsd > 0 && typeof f.Espacio === 'string' && f.Espacio.trim() && f.Espacio !== '-') {
    let txt = f.Espacio;
    if (typeof rEsp === 'number' && rEsp > 0 && /\d+(?:\.\d+)?R \(/.test(txt)) {
      txt = txt.replace(/\d+(?:\.\d+)?R \(/, `${(espUsd / rEsp).toFixed(3)}R (`);
    }
    f.Espacio = `${txt} - ${usd(espUsd)}`;
  }
  f.R_Espacio = typeof rEsp === 'number' && rEsp > 0 ? usd(rEsp) : '-';
  return f;
}

/** Confluencia y su EMA en esa vela, continuando la EMA de la última vela cerrada. */
export function confluenciaExtra(datos: GraficoResponse, x: VelaSupuesta | null) {
  const c = x?.abajo?.conf;
  if (!x || typeof c !== 'number') return null;
  const previa = (datos.confluencia?.puntos ?? []).filter((p) => p.time < x.time).at(-1) ?? null;
  const alfa = 2 / ((datos.confluencia?.periodo_ema ?? 9) + 1);
  return { time: x.time, conf: c, ema: previa ? alfa * c + (1 - alfa) * previa.ema : c, previa };
}

/** Siempre las mismas capas para cada gráfico inferior (vacías si no hay vela): solo cambian sus puntos. */
export function capasExtra(inferior: GraficoInferior, datos: GraficoResponse, vivo: VelaSupuesta | null, fantasma: VelaSupuesta | null): CapaExtra[] {
  const barra = (clave: string, x: VelaSupuesta | null, valor: number | null | undefined, color: string): CapaExtra => ({
    clave,
    tipo: 'barra',
    color,
    puntos: x && typeof valor === 'number' ? [{ time: x.time, value: valor, color }] : [],
  });
  const v = vivo?.abajo;
  const f = fantasma?.abajo;
  if (inferior === 'volumen') {
    return [
      // Detrás, clara: el volumen estimado al cierre. Delante: lo negociado hasta ahora.
      barra('xEstimado', fantasma ?? vivo, (f ?? v)?.volumen_estimado, fantasma ? VIOLETA : 'rgba(148,163,184,0.35)'),
      barra('xVolumen', vivo, v?.volumen, vivo && vivo.close < vivo.open ? COLORES.volBajista : COLORES.volAlcista),
    ];
  }
  if (inferior === 'squeeze') {
    const mom = datos.series.squeeze_mom ?? [];
    const conColor =
      vivo && typeof v?.squeeze === 'number'
        ? barrasSqueeze([...mom.filter((p) => p.time < vivo.time).slice(-1), { time: vivo.time, value: v.squeeze }]).at(-1)
        : undefined;
    const x = vivo ?? fantasma;
    const on = (vivo ? v : f)?.squeeze_on;
    return [
      barra('xSqueeze', vivo, v?.squeeze, conColor?.color ?? '#00e676'),
      barra('xSqueezeF', fantasma, f?.squeeze, VIOLETA),
      { clave: 'xSqueezeOn', tipo: 'punto', color: '#00e676', puntos: x && typeof on === 'boolean' ? puntosSqueeze([{ time: x.time, on }]) : [] },
    ];
  }
  if (inferior === 'votos') {
    return [
      barra('xAlcistas', vivo, v?.votos?.alcistas, '#2ca02c'),
      barra('xEstLong', vivo, v?.votos?.est_long, '#3b82f6'),
      barra('xBajistas', vivo, v?.votos ? -v.votos.bajistas : null, '#d9534f'),
      barra('xEstShort', vivo, v?.votos ? -v.votos.est_short : null, '#3b82f6'),
      barra('xAlcistasF', fantasma, f?.votos?.alcistas, VIOLETA),
      barra('xBajistasF', fantasma, f?.votos ? -f.votos.bajistas : null, VIOLETA),
    ];
  }
  if (inferior === 'rvol') {
    return [barra('xRvol', vivo, v?.rvol, colorRvol(v?.rvol ?? 0)), barra('xRvolF', fantasma, f?.rvol, VIOLETA)];
  }
  if (inferior === 'fuerza') {
    return [barra('xFuerza', vivo, v?.fuerza, colorFuerza(v?.fuerza ?? 0)), barra('xFuerzaF', fantasma, f?.fuerza, VIOLETA)];
  }
  if (inferior === 'operacion') {
    const p = operacionVisible(datos);
    const previa = puntosOperacion(datos).slice(-1);
    const valor = (x: VelaSupuesta | null) => (p && x ? pctEnCurso(p, x) : null);
    const linea = (clave: string, x: VelaSupuesta | null, color: string, guiones: boolean): CapaExtra => {
      const v = valor(x);
      return { clave, tipo: 'linea', color, guiones, puntos: x && v !== null ? [...previa.filter((a) => a.time < x.time), { time: x.time, value: v }] : [] };
    };
    const marcas = marcasOperacion(datos, vivo);
    const punto = (clave: string, color: string, puntos: { time: number; value: number }[]): CapaExtra => ({ clave, tipo: 'punto', color, puntos: puntos.map((a) => ({ ...a, color })) });
    return [
      linea('xOper', vivo, colorOperacion(valor(vivo) ?? 0), false),
      linea('xOperF', p?.cerrada_ts != null ? null : fantasma, '#a78bfa', true),
      punto('xOperMax', COLOR_OPERACION.maximo, marcas.maximo),
      punto('xOperVentas', COLOR_OPERACION.venta, marcas.ventas),
    ];
  }
  if (inferior === 'vale') {
    const previa = puntosVale(datos).slice(-1);
    const linea = (clave: string, x: VelaSupuesta | null, color: string | null, guiones: boolean): CapaExtra => {
      const v = x ? valeEnCurso(datos, x.close) : null;
      const antes = previa.flatMap((a) => (x && a.time < x.time && a.value !== null ? [{ time: a.time, value: a.value }] : []));
      return { clave, tipo: 'linea', color: color ?? colorVale(v ?? 1), guiones, puntos: x && v !== null ? [...antes, { time: x.time, value: v }] : [] };
    };
    return [
      linea('xVale', vivo, null, false),
      linea('xValeF', fantasma, '#a78bfa', true),
      { clave: 'xValeSueltos', tipo: 'punto', color: COLOR_OPERACION.gana, puntos: sueltosVale(datos).map((a) => ({ ...a, color: colorVale(a.value) })) },
    ];
  }
  if (inferior === 'atr') {
    const linea = (clave: string, x: VelaSupuesta | null, color: string, guiones: boolean): CapaExtra => {
      const valor = x?.abajo?.atr;
      const previa = x ? (datos.series.atr ?? []).filter((p) => p.time < x.time).slice(-1) : [];
      return { clave, tipo: 'linea', color, guiones, puntos: x && typeof valor === 'number' ? [...previa, { time: x.time, value: valor }] : [] };
    };
    return [linea('xAtr', vivo, COLOR_ATR, false), linea('xAtrF', fantasma, '#a78bfa', true)];
  }
  const tramo = (sufijo: string, x: VelaSupuesta | null, violeta: boolean): CapaExtra[] => {
    const c = confluenciaExtra(datos, x);
    const linea = (clave: string, campo: 'conf' | 'ema', color: string): CapaExtra => ({
      clave: clave + sufijo,
      tipo: 'linea',
      color,
      guiones: violeta,
      puntos: c ? [...(c.previa ? [{ time: c.previa.time, value: c.previa[campo] }] : []), { time: c.time, value: c[campo] }] : [],
    });
    return [
      linea('xConf', 'conf', violeta ? VIOLETA : 'rgba(148,163,184,0.65)'),
      linea('xEma', 'ema', violeta ? '#a78bfa' : (c?.ema ?? 0) >= 0 ? '#22c55e' : '#ef4444'),
    ];
  };
  return [...tramo('', vivo, false), ...tramo('F', fantasma, true)];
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

/** Hora de la vela que contiene `hora` en este marco; sin ninguna anterior, ''. Sin horas cargadas, la misma. */
export function horaDeVela(hora: string, horas: readonly string[]): string {
  if (!hora || !horas.length || horas.includes(hora)) return hora;
  return horas.filter((h) => h < hora).at(-1) ?? '';
}

/** Las sesiones del selector más la elegida, si en este marco aún no tiene velas. */
export function conFecha(sesiones: readonly string[], elegida: string): string[] {
  return !elegida || sesiones.includes(elegida) ? [...sesiones] : [elegida, ...sesiones];
}
