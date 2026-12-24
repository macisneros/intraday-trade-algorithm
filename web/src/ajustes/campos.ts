/**
 * Ajustes editables desde la barra lateral de React (⚙️ Configuración, 📡 Activos en Radar y
 * 💼 Gestión de Riesgo). Mismos nombres, límites y valores por defecto que la barra lateral de Streamlit
 * y que la validación de la API (`nucleo/config_escritura.py`).
 */

export const MARCOS = ['5m', '15m', '1h', '4h', '1D', '1W'] as const;

export const PERIODOS = ['5d', '10d', '1mo', '60d'] as const;

export const METODOS_SL = [
  'ATR + Piso mínimo',
  'Porcentaje fijo del precio',
  'Estructura reciente',
  'Rango ORB',
  'Bandas de volatilidad',
  'Rango de velas / canal',
] as const;

export type Valores = Record<string, unknown>;

/** Valores por defecto de 👁️ Vistas. */
export const DEFECTOS_VISTAS: Record<string, boolean> = {
  ticker: true,
  contexto: true,
  mtf: true,
  estructura: true,
  gestion_riesgo: true,
  volumen: true,
  veredicto: true,
  metricas: true,
  ocultar_cuadro_ejecucion: false,
  ocultar_favoritos: false,
};

/** Ajustes tuyos (no del marco), con su valor por defecto si el archivo no lo tiene. */
export const DEFECTOS_COMPARTIDOS: Valores = {
  auto_refresh: true,
  auto_guardar_config: false,
  solo_velas_cerradas: true,
  sync_buffer_seg: 15,
  horario_extendido: false,
  cache_precargada: false,
  periodo: '10d',
  tickers: [],
  vistas: { ...DEFECTOS_VISTAS },
  gestion_riesgo_activa: true,
  capital: 25000,
  riesgo_pct: 0.5,
  exposicion_max_pct: 50,
  permitir_fraccionadas: false,
  limite_perdida_diaria_activo: false,
  limite_perdida_diaria_tipo: '%',
  limite_perdida_diaria_valor: 2,
  limite_perdidas_seguidas: 0,
  limite_operaciones_dia: 0,
  pausa_perdidas_seguidas: 0,
  pausa_minutos: 30,
  escalonar_con_probabilidad: true,
  pct_riesgo_correlacionado: 60,
  limite_perdida_incluir_flotante: true,
  ntfy_alertas_precio: true,
  ntfy_movil_alertas: true,
  browser_notif_alertas: false,
  browser_sonido_alertas: true,
  grabar_senales: false,
  grabar_vivo_alcance: 'Todos los activos',
  grabar_vivo_tickers: [],
  grabar_vivo_sectores: [],
  grabar_direccion: 'Ambos',
};

/** Stop Loss y R:R: propios de cada marco. */
export const DEFECTOS_STOP: Valores = {
  ratio_rr: 2,
  metodo_sl: 'ATR + Piso mínimo',
  mult_atr_sl: 1.5,
  piso_sl_pct: 0.2,
  tipo_piso_sl: '%',
  sl_pct_fijo: 0.5,
  lookback_estructura_sl: 20,
  mult_rango_sl: 1,
  delta_sl_valor: 0.1,
  tipo_delta_sl: '%',
};

/** Máximo del piso y del delta del Stop cuando van en % (igual en `nucleo/config_escritura.py`). */
export const MAX_PCT_STOP = 50;

export function leerCompartidos(config: Valores): Valores {
  const salida: Valores = {};
  for (const [k, def] of Object.entries(DEFECTOS_COMPARTIDOS)) {
    const v = config[k];
    if (k === 'vistas') {
      const raw = v && typeof v === 'object' ? (v as Record<string, unknown>) : {};
      const merged: Record<string, boolean> = {};
      for (const [vk, vdef] of Object.entries(DEFECTOS_VISTAS)) {
        merged[vk] = typeof raw[vk] === 'boolean' ? (raw[vk] as boolean) : vdef;
      }
      salida.vistas = merged;
    } else {
      salida[k] = v === undefined || v === null ? def : v;
    }
  }
  if (!Array.isArray(salida.tickers)) salida.tickers = [];
  if (!Array.isArray(salida.grabar_vivo_tickers)) salida.grabar_vivo_tickers = [];
  if (!Array.isArray(salida.grabar_vivo_sectores)) salida.grabar_vivo_sectores = [];
  return salida;
}

/** Stop de un marco: su entrada propia y, si falta algo, los valores de primer nivel. */
export function leerStop(config: Valores, marco: string): Valores {
  const porMarco = (config.config_por_marco ?? {}) as Record<string, Valores>;
  const propio = porMarco[marco] ?? {};
  const salida: Valores = {};
  for (const [k, def] of Object.entries(DEFECTOS_STOP)) {
    let v = propio[k] ?? config[k];
    if ((v === undefined || v === null) && k === 'piso_sl_pct') {
      v = propio.piso_sl_valor ?? config.piso_sl_valor;
    } else if ((v === undefined || v === null) && k === 'delta_sl_valor') {
      v = propio.delta_sl_pct ?? config.delta_sl_pct;
    }
    salida[k] = v === undefined || v === null ? def : v;
  }
  return salida;
}

function iguales(a: unknown, b: unknown): boolean {
  if (typeof a === 'number' && typeof b === 'number') return Math.abs(a - b) < 1e-9;
  return JSON.stringify(a) === JSON.stringify(b);
}

/** Solo las claves cuyo valor cambió respecto a lo guardado. */
export function diferencias(original: Valores, editado: Valores): Valores {
  const cambios: Valores = {};
  for (const [k, v] of Object.entries(editado)) {
    if (!iguales(original[k], v)) cambios[k] = v;
  }
  return cambios;
}

/** Qué controles del stop se ven con cada método (igual que en Streamlit). */
export function camposDeMetodo(metodo: string): {
  multAtr: boolean;
  pctFijo: boolean;
  lookback: boolean;
  multRango: boolean;
  piso: boolean;
  etiquetaMultRango: string;
} {
  return {
    multAtr: metodo === 'ATR + Piso mínimo',
    pctFijo: metodo === 'Porcentaje fijo del precio',
    lookback: metodo === 'Estructura reciente' || metodo === 'Rango de velas / canal',
    multRango: metodo === 'Rango de velas / canal' || metodo === 'Rango ORB',
    piso: metodo !== 'Porcentaje fijo del precio',
    etiquetaMultRango: metodo === 'Rango ORB' ? 'Multiplicador Rango ORB' : 'Multiplicador de Rango',
  };
}

const REGEX_TICKER = /^[A-Z0-9][A-Z0-9.\-=^]{0,14}$/;

/** Separa el texto escrito («COIN, PLTR smci») en tickers en mayúsculas, sin repetidos. */
export function separarTickers(texto: string): { validos: string[]; invalidos: string[] } {
  const validos: string[] = [];
  const invalidos: string[] = [];
  for (const crudo of texto.split(/[\s,;]+/)) {
    const tk = crudo.trim().toUpperCase();
    if (!tk) continue;
    if (!REGEX_TICKER.test(tk)) {
      if (!invalidos.includes(tk)) invalidos.push(tk);
    } else if (!validos.includes(tk)) {
      validos.push(tk);
    }
  }
  return { validos, invalidos };
}

export function formatoUsd(valor: number, decimales = 2): string {
  return `$${valor.toLocaleString('en-US', { minimumFractionDigits: decimales, maximumFractionDigits: decimales })}`;
}

/** Al elegir una escena fija entorno, dirección y bloqueo, sin tocar la pausa manual por noticia. */
export function cambiosDeEscena(escena: string, escenas: Record<string, [string | null, string | null, boolean | null]>): Valores {
  const def = escenas[escena];
  if (!def || escena === 'Personalizado') return { escena_macro: escena };
  const [modo, sesgo, bloqueo] = def;
  return {
    escena_macro: escena,
    modo_macro: modo,
    sesgo_macro: sesgo,
    bloquear_evento_macro: Boolean(bloqueo),
  };
}
