import type { CSSProperties } from 'react';
import type { AvisoSalidaEscalonada, CondicionesCierre, FiltrosDiario } from '../api/tipos';
import { POR_SECTOR } from '../sectores/sectores';
import { COL_SECTOR } from '../sectores/useSectorEnMenu';
import { aplicarFiltrosYOrden, type EstadoMenuTabla } from '../tablas/motorFiltros';
import { clasePar, textoCantidadPar, textoPrecio } from '../util/pares';

export const PERIODOS_DIARIO = ['Todo el historial', 'Hoy', 'Últimos 2 días', 'Últimos 7 días', 'Últimos 30 días', 'Rango personalizado'];
export const TIPOS_DIARIO = ['Todas', 'Solo reales', 'Solo ficticias'];
export const MARCOS_CONDICION = ['5m', '15m', '1h', '4h', '1D', '1W'];
export const MOTIVOS_CIERRE_DEFECTO = ['TP', 'SL', 'Breakeven', 'Desaceleración', 'Condición', 'Cierre EOD', 'Manual'];
export const SETUPS_MANUALES = ['-', 'PULLBACK', 'SQUEEZE', 'RUPTURA', 'TENDENCIA'];

export const CONDICIONES_CIERRE_DEFECTO: CondicionesCierre = {
  activa: false,
  marco_eval: '',
  accion: 'confirmar',
  logica: 'O',
  en_desacelerando: false,
  en_neutral: false,
  en_senal_contraria: true,
  en_quiebre_brusco: false,
  usar_confluencia_min: false,
  confluencia_min: 4.0,
  usar_impulso_min: false,
  impulso_min: 40.0,
  solo_en_ganancia: false,
};

/** Resumen compacto de las reglas activas (igual que `resumir_condiciones_cierre` en Python). */
export function resumirCondicionesCierre(c: CondicionesCierre | null | undefined, marcoFallback = ''): string {
  if (!c || !c.activa) return '-';
  const partes: string[] = [];
  if (c.en_desacelerando) partes.push('Desac.');
  if (c.en_neutral) partes.push('Neutral');
  if (c.en_senal_contraria) partes.push('Contraria');
  if (c.en_quiebre_brusco) partes.push('Quiebre');
  if (c.usar_confluencia_min) partes.push(`Score<${Number(c.confluencia_min).toFixed(2).replace(/0$/, '')}`);
  if (c.usar_impulso_min) partes.push(`Imp<${Number(c.impulso_min).toFixed(0)}%`);
  if (!partes.length) return '-';
  const marco = c.marco_eval || marcoFallback.trim();
  const logica = String(c.logica).toUpperCase() === 'Y' ? 'Y' : 'O';
  return `${marco ? `${marco} · ` : ''}${partes.join(` ${logica} `)}${c.solo_en_ganancia ? ' (+PnL)' : ''}`;
}

/** Compara dos juegos de condiciones campo a campo (para «📥 Cargar plantilla»). */
export function mismasCondiciones(a: CondicionesCierre, b: CondicionesCierre): boolean {
  const claves = (Object.keys(CONDICIONES_CIERRE_DEFECTO) as (keyof CondicionesCierre)[]).filter((k) => k !== 'marco_eval');
  return claves.every((k) => (typeof a[k] === 'number' ? Math.abs(Number(a[k]) - Number(b[k])) < 1e-9 : a[k] === b[k]));
}

/** `ticker`: solo en los precios, para que los de criptos y divisas lleven sus decimales. */
export function fmtPrecio(val: number | null | undefined, ticker = ''): string {
  if (val === null || val === undefined || !Number.isFinite(val)) return '-';
  if (clasePar(ticker)) return textoPrecio(val, ticker);
  return `$${val.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

export function fmtSignedUsd(val: number | null | undefined): string {
  if (val === null || val === undefined || !Number.isFinite(val)) return '-';
  if (Math.abs(val) < 0.005) return '$0.00';
  const abs = Math.abs(val).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  return val > 0 ? `+$${abs}` : `-$${abs}`;
}

/** «12 acc», «0.10 lotes» o «0.0571 BTC». */
export const fmtCuantas = (val: number, ticker: string) => (clasePar(ticker) ? textoCantidadPar(val, ticker) : `${fmtQty(val)} acc`);

export function fmtQty(val: number | null | undefined, ticker = ''): string {
  if (val === null || val === undefined || !Number.isFinite(val)) return '-';
  if (clasePar(ticker)) return textoCantidadPar(val, ticker);
  if (Math.abs(val - Math.round(val)) < 1e-6) return String(Math.round(val));
  return val < 1 ? val.toFixed(4) : val.toFixed(2);
}

/** Validación en vivo equivalente a `PositionManager.validar_condiciones_cierre`. */
export function validarCondicionesCierre(cond: CondicionesCierre): string[] {
  if (!cond.activa) return [];
  const errores: string[] = [];
  const alguna =
    cond.en_desacelerando ||
    cond.en_neutral ||
    cond.en_senal_contraria ||
    cond.en_quiebre_brusco ||
    cond.usar_confluencia_min ||
    cond.usar_impulso_min;
  if (!alguna) {
    errores.push(
      'Activa al menos una condición del motor Warren (Veredicto, Confluencia, Impulso o Quiebre brusco) o desactiva el cierre condicional.',
    );
    return errores;
  }
  if (cond.usar_impulso_min && cond.impulso_min <= 0) {
    errores.push("El umbral de Impulso % debe ser mayor a 0% (el mínimo posible es 0%, por lo que '< 0%' nunca se cumpliría).");
  }
  if (cond.usar_confluencia_min && cond.confluencia_min <= -10) {
    errores.push(
      "El umbral de Confluencia debe ser mayor a -10 (la confluencia nunca baja de -10, por lo que '< -10' nunca se cumpliría).",
    );
  }
  if (cond.logica === 'Y') {
    const estados: string[] = [];
    if (cond.en_desacelerando) estados.push('DESACELERANDO');
    if (cond.en_neutral) estados.push('NEUTRAL');
    if (cond.en_senal_contraria) estados.push('Señal contraria');
    if (estados.length >= 2) {
      errores.push(
        `Con lógica 'Y (todas a la vez)' no pueden cumplirse varios veredictos a la vez (${estados.join(', ')} son excluyentes entre sí). Cambia a lógica 'O' o deja marcado solo uno de ellos.`,
      );
    }
    if (cond.en_quiebre_brusco && (cond.en_desacelerando || cond.en_senal_contraria)) {
      const conf: string[] = [];
      if (cond.en_desacelerando) conf.push('DESACELERANDO');
      if (cond.en_senal_contraria) conf.push('Señal contraria');
      errores.push(
        `Con lógica 'Y (todas a la vez)' no puedes combinar 'Quiebre brusco' con ${conf.join(' ni ')} (un quiebre brusco siempre pasa directo a NEUTRAL). Cambia a lógica 'O' o desmarca una de las dos.`,
      );
    }
  }
  return errores;
}

/** Advertencias de redundancia equivalentes a `PositionManager.advertencias_condiciones_cierre`. */
export function advertenciasCondicionesCierre(cond: CondicionesCierre): string[] {
  if (!cond.activa || validarCondicionesCierre(cond).length > 0) return [];
  const avisos: string[] = [];
  if (cond.en_quiebre_brusco && cond.en_neutral) {
    if (cond.logica === 'O') {
      avisos.push("Con lógica 'O', 'Veredicto NEUTRAL' ya se dispara en todo 'Quiebre brusco' (puedes desmarcar 'Quiebre brusco' si ya cubres NEUTRAL).");
    } else {
      avisos.push("Con lógica 'Y', 'Quiebre brusco' ya implica 'Veredicto NEUTRAL' (la regla se comporta igual dejando solo 'Quiebre brusco').");
    }
  }
  if (cond.usar_impulso_min) {
    const cero: string[] = [];
    if (cond.en_neutral) cero.push('NEUTRAL');
    if (cond.en_senal_contraria) cero.push('Señal contraria');
    if (cond.en_quiebre_brusco) cero.push('Quiebre brusco');
    if (cero.length) {
      const lista = cero.join(', ');
      if (cond.logica === 'O') {
        avisos.push(`Con lógica 'O', 'Impulso % < ${Math.round(cond.impulso_min)}%' ya cubre ${lista} (en esos estados el impulso a favor cae a 0%).`);
      } else {
        avisos.push(`Con lógica 'Y', cuando se cumple ${lista} el impulso a favor ya es 0%, por lo que 'Impulso % < ${Math.round(cond.impulso_min)}%' es redundante.`);
      }
    }
  }
  return avisos;
}
/** Qué activos enseña el Diario: uno a la vez, como en los mapas de calor y las notificaciones. */
export const ALCANCES_DIARIO = ['Todos los activos', 'Solo favoritos', POR_SECTOR, 'Activos específicos'] as const;

/** Alcance recordado; de cuando Favoritos, Ticker y Sector eran filtros aparte, el que estuviera puesto. */
export function alcanceGuardado(p: Partial<FiltrosDiario> & { usarFavoritos?: boolean }): string {
  if ((ALCANCES_DIARIO as readonly string[]).includes(String(p.alcance))) return String(p.alcance);
  if (p.usarFavoritos) return 'Solo favoritos';
  if (p.tickers?.length) return 'Activos específicos';
  return p.sectores?.length ? POR_SECTOR : 'Todos los activos';
}

export const FILTROS_DIARIO_DEFECTO: FiltrosDiario = {
  periodo: 'Todo el historial',
  desde: '',
  hasta: '',
  alcance: 'Todos los activos',
  tickers: [],
  sectores: [],
  motivos: [],
  portafolio: '',
  tipo: 'Todas',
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
  Plan: 'Entrada y salida por partes de la posición:\n- **🪜 X de Y**: acciones que llevas de las que sugería la señal (**completa** o **terminada** si ya no se proponen más; **⏸️** con el motivo si la siguiente parte está en pausa).\n- **🏁**: siguiente paso de la salida: cerrar una parte en +1R o a mitad de camino del objetivo, subir el Stop, o dejar el resto en el objetivo.\n- **-**: sin Stop inicial u objetivo con los que calcularlo.\n\nEs una sugerencia: se adapta a lo que compres y cierres.',
  'PnL $': 'Ganancia o pérdida flotante actual en dólares frente al precio de entrada:\n- **Verde (+)**: en ganancia · **Rojo (-)**: en pérdida.',
  'PnL %': 'Ganancia o pérdida flotante sobre el dinero que pusiste, sin comisiones. Sin apalancar es lo que se ha movido el precio desde tu entrada; con ×20, veinte veces eso.',
  R: 'Resultado en múltiplos de tu riesgo inicial (1R = distancia entre Entrada y Stop Loss):\n- **+1.00R**: ganas lo mismo que arriesgaste (relación 1:1).\n- **+2.00R**: ganas el doble de tu riesgo.\n- **-1.00R**: pérdida igual a tu Stop Loss inicial.',
  'Riesgo $': 'Pérdida máxima estimada en dólares si el precio toca tu Stop Loss actual ($0.00 si tu SL ya protege breakeven o ganancia).',
  'MFE / MAE': 'Recorrido máximo desde tu entrada en las velas barridas:\n- **MFE (Máximo a Favor)**: mayor % de ganancia que alcanzó la operación.\n- **MAE (Máximo en Contra)**: mayor % de retroceso en contra que sufrió.\n- Como «PnL %», sobre el dinero que pusiste: con apalancamiento se multiplican por él.\n- **Reciente**: aún no hay velas posteriores cerradas.',
  Veredicto: 'Veredicto actual para este activo en su marco de seguimiento (COMPRA, VENTA, DESACELERANDO o NEUTRAL).',
  'Salida Cond.': 'Regla de cierre condicional por motor Warren activa para esta posición (- = sin cierre condicional).',
  Estado: 'Situación actual de la posición:\n- **Abierta**: en curso normal.\n- **🛡️ SL en ganancia / Breakeven**: tu Stop Loss ya protege ganancias o tu entrada.\n- **⚡ Condición / 🚨 SL / 🎯 TP**: alerta de salida o nivel alcanzado.',
};

/** Ayudas de las columnas de «📒 Diario de Operaciones Cerradas». */
export const AYUDAS_CERRADAS: Record<string, string> = {
  'Salida NY': 'Día/mes y hora en que cerraste (huso horario de Nueva York).',
  Ticker: 'Símbolo bursátil del activo de esta operación.',
  Tipo: 'Origen de la operación cerrada:\n- **Real**: operación registrada en vivo.\n- **🧪 Ficticia**: operación simulada de Backtesting en Modo Replay.',
  'Dir.': 'Dirección de la operación:\n- **LONG**: ganas si el precio sube.\n- **SHORT**: ganas si el precio baja.',
  Setup: 'Patrón o estrategia con la que registraste la operación (ej. PULLBACK, RUPTURA, SQUEEZE). **-** = sin setup.',
  Marco: 'Marco temporal con el que registraste la operación (5m, 15m, 1h…).',
  Entrada: 'Precio promedio de entrada (en dólares).',
  Salida: 'Precio al que cerraste (en dólares). Si te equivocaste, corrígelo abajo en «Editar o limpiar operaciones cerradas».',
  'Cant.': 'Acciones que cerraste en esta fila. Si vendiste por partes, cada venta tiene su propia fila.',
  'Monto $': 'Dinero que pusiste en esas acciones al entrar: precio de entrada por cantidad, en dólares. Si iba apalancada, el margen que retuvo de tu capital.',
  Motivo: 'Por qué se cerró: TP (objetivo), SL (stop), Breakeven, Condición, Manual…\n- **✂️** = venta de una parte de la posición.',
  'PnL $': 'Ganancia o pérdida de este cierre en dólares, ya descontadas las comisiones de apertura y cierre que apuntaste:\n- **Verde (+)**: ganancia · **Rojo (-)**: pérdida.',
  'PnL %': 'Ganancia o pérdida de este cierre sobre el dinero que pusiste («Monto $»), sin contar las comisiones. Sin apalancar es lo que se movió el precio; con ×20, veinte veces eso. No es lo que creció tu cuenta.',
  R: 'Resultado en múltiplos de tu riesgo inicial (1R = distancia entre Entrada y Stop Loss inicial):\n- **+2.00R**: ganaste el doble de lo que arriesgabas.\n- **-1.00R**: perdiste lo que arriesgabas.\n- **-**: operación sin Stop.',
  Nota: 'Tu nota de la operación. Se edita abajo, en «Editar o limpiar operaciones cerradas».',
};

/** Ayudas de las columnas de «Resumen por Setup» del Diario. */
export const AYUDAS_SETUPS: Record<string, string> = {
  Setup: 'Patrón o estrategia con la que registraste las operaciones. **-** = sin setup. Sirve para comparar cuáles te funcionan mejor.',
  Ops: 'Operaciones cerradas con ese setup. Una posición vendida por partes cuenta como una sola.',
  'Win Rate': '% de operaciones ganadoras entre las que ganaron o perdieron (las que salieron en cero no cuentan).',
  'R prom.': 'Resultado medio por operación en múltiplos de tu riesgo inicial (1R = distancia entre Entrada y Stop Loss). **-** = ninguna tenía Stop.',
  'R total': 'Suma de los resultados en R de ese setup. **-** = ninguna operación tenía Stop.',
  'Profit Factor': 'Dólares ganados ÷ dólares perdidos con ese setup:\n- **Más de 1**: ganas más de lo que pierdes.\n- **Menos de 1**: pierdes más de lo que ganas.\n- **∞**: aún no tiene pérdidas.',
  'PnL $': 'Ganancia o pérdida total en dólares de las operaciones de ese setup.',
};

type FilaDiario = { fila: Record<string, unknown>; detalle?: { salida_ts?: string; entrada_ts?: string } };

/** Valor para ordenar: la salida y la entrada van por su fecha completa (lo que se ve, «22/12», no lleva el año). */
function valorOrdenDiario(f: FilaDiario, col: string): unknown {
  const fecha = col === 'Salida NY' ? f.detalle?.salida_ts : col === 'Entrada NY' ? f.detalle?.entrada_ts : null;
  return fecha || f.fila[col];
}

/** Filtros y orden del menú «🎛️ Filtros y orden» en las posiciones abiertas y en las operaciones cerradas del Diario. */
export function vistaDiario<T extends FilaDiario>(
  filas: readonly T[],
  menu: EstadoMenuTabla,
  sectorDeTicker: (ticker: unknown) => string = () => '',
): T[] {
  const conSector = (valor: (f: T, col: string) => unknown) => (f: T, col: string) =>
    col === COL_SECTOR ? sectorDeTicker(f.fila.Ticker) : valor(f, col);
  return aplicarFiltrosYOrden(
    aplicarFiltrosYOrden(filas, { flt: menu.flt, ord: [] }, conSector((f, col) => f.fila[col])),
    { flt: [], ord: menu.ord },
    conSector(valorOrdenDiario),
  );
}

/** Nivel del aviso de salida: «+1R», o el de la segunda venta («+2R» con objetivo +3R, «+5.5R» con +10R). */
export const nivelAviso = (a: AvisoSalidaEscalonada) => (a.nivel === '2R' ? `+${a.r_aviso ?? 2}R` : '+1R');

/** Nota del cierre parcial hecho desde el aviso (la API reconoce por ella qué parte cerraste). */
export const notaSalida = (a: AvisoSalidaEscalonada) =>
  `Salida escalonada: parte ${a.nivel === '2R' ? 2 : 1} en ${nivelAviso(a)}`;
