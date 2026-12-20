import type { CSSProperties } from 'react';
import type { FiltrosDiario } from '../api/tipos';

export const PERIODOS_DIARIO = ['Todo el historial', 'Hoy', 'Últimos 2 días', 'Últimos 7 días', 'Últimos 30 días', 'Rango personalizado'];
export const TIPOS_DIARIO = ['Todas', 'Solo reales', 'Solo ficticias'];
export const FILTROS_DIARIO_DEFECTO: FiltrosDiario = {
  periodo: 'Todo el historial',
  desde: '',
  hasta: '',
  tickers: [],
  motivos: [],
  tipo: 'Todas',
  usarFavoritos: false,
};

/** Convierte los estilos CSS de Streamlit ("color: #4caf50; font-weight: 700;") en un objeto de estilo de React. */
export function cssAObjeto(css: string | undefined): CSSProperties {
  const salida: Record<string, string> = {};
  for (const decl of String(css ?? '').split(';')) {
    const i = decl.indexOf(':');
    if (i < 0) continue;
    const prop = decl.slice(0, i).trim().replace(/-([a-z])/g, (_, l: string) => l.toUpperCase());
    const valor = decl.slice(i + 1).trim();
    if (prop && valor) salida[prop] = valor;
  }
  return salida as CSSProperties;
}

/** Quita los escapes de markdown de Streamlit (`\$`) antes de mostrar el texto. */
export function sinEscapes(texto: string): string {
  return texto.replace(/\\\$/g, '$');
}

/** Valor para ordenar celdas ya formateadas: número si se puede leer ("+$1,234.50", "-2.10%", "+1.33R"), si no, texto. */
export function valorOrden(v: unknown): number | string {
  const txt = String(v ?? '').trim();
  if (txt === '' || txt === '-') return '';
  const limpio = txt.replace(/[$,%R\s]/g, '').replace(/^\+/, '');
  const n = Number(limpio);
  return Number.isFinite(n) && /\d/.test(limpio) ? n : txt.toLowerCase();
}

export function ordenarPor<T extends { fila: Record<string, unknown> }>(filas: T[], col: string | null, dir: 'asc' | 'desc'): T[] {
  if (!col) return filas;
  const signo = dir === 'asc' ? 1 : -1;
  return [...filas].sort((a, b) => {
    const va = valorOrden(a.fila[col]);
    const vb = valorOrden(b.fila[col]);
    if (va === '' && vb !== '') return 1;
    if (vb === '' && va !== '') return -1;
    if (typeof va === 'number' && typeof vb === 'number') return (va - vb) * signo;
    return String(va).localeCompare(String(vb)) * signo;
  });
}

/** Ayudas de las columnas de «📌 Posiciones Abiertas» (las mismas de Streamlit). */
export const AYUDAS_ABIERTAS: Record<string, string> = {
  Ticker: 'Símbolo bursátil del activo de esta posición abierta.',
  Tipo: 'Origen de la operación:\n- **Real**: posición registrada en modo en vivo.\n- **🧪 Ficticia**: operación simulada de Backtesting en Modo Replay (no afecta tu límite diario real ni envía ntfy).',
  'Dir.': 'Dirección de la operación:\n- **LONG**: ganas si el precio sube.\n- **SHORT**: ganas si el precio baja.',
  'Entrada NY': 'Fecha y hora de apertura de la posición (huso horario de Nueva York).',
  Setup: 'Patrón o estrategia registrada al abrir la operación (ej. PULLBACK, RUPTURA, SQUEEZE).',
  'Cant.': 'Cantidad de acciones actualmente abiertas en esta posición.',
  Entrada: 'Precio promedio de entrada de la posición (en dólares).',
  Actual: 'Último precio de mercado disponible para el activo (en dólares).',
  SL: 'Nivel actual de Stop Loss configurado (- = sin Stop Loss definido).',
  TP: 'Nivel objetivo de Take Profit configurado (- = sin Take Profit definido).',
  'PnL $': 'Ganancia o pérdida flotante actual en dólares frente al precio de entrada:\n- **Verde (+)**: en ganancia · **Rojo (-)**: en pérdida.',
  'PnL %': 'Variación porcentual flotante actual respecto al precio de entrada.',
  R: 'Resultado en múltiplos de tu riesgo inicial (1R = distancia entre Entrada y Stop Loss):\n- **+1.00R**: ganas lo mismo que arriesgaste (relación 1:1).\n- **+2.00R**: ganas el doble de tu riesgo.\n- **-1.00R**: pérdida igual a tu Stop Loss inicial.',
  'Riesgo $': 'Pérdida máxima estimada en dólares si el precio toca tu Stop Loss actual ($0.00 si tu SL ya protege breakeven o ganancia).',
  'MFE / MAE': 'Recorrido máximo desde tu entrada en las velas barridas:\n- **MFE (Máximo a Favor)**: mayor % de ganancia que alcanzó la operación.\n- **MAE (Máximo en Contra)**: mayor % de retroceso en contra que sufrió.\n- **Reciente**: aún no hay velas posteriores cerradas.',
  Veredicto: 'Veredicto actual para este activo en su marco de seguimiento (COMPRA, VENTA, DESACELERANDO o NEUTRAL).',
  'Salida Cond.': 'Regla de cierre condicional por motor Warren activa para esta posición (- = sin cierre condicional).',
  Estado: 'Situación actual de la posición:\n- **Abierta**: en curso normal.\n- **🛡️ SL en ganancia / Breakeven**: tu Stop Loss ya protege ganancias o tu entrada.\n- **⚡ Condición / 🚨 SL / 🎯 TP**: alerta de salida o nivel alcanzado.',
};

export const AYUDAS_CERRADAS: Record<string, string> = {
  Tipo: 'Origen de la operación cerrada:\n- **Real**: operación registrada en vivo.\n- **🧪 Ficticia**: operación simulada de Backtesting en Modo Replay.',
};
