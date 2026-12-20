/**
 * Motor puro de filtros multicondición y ordenamiento multinivel para tablas,
 * equivalente a `nucleo/esquema_tablas.py` y `ui/table_controls.py`.
 */

export const OPS_NUMERICOS = ['>=', '<=', '>', '<', '=', '!='] as const;
export const OPS_CATEGORICOS = ['es', 'no es', 'contiene', 'no contiene'] as const;
export const OPS_TEXTO = ['contiene', 'no contiene', 'es', 'no es'] as const;

export interface ReglaOrden {
  col: string;
  asc: boolean;
}

export interface ReglaFiltro {
  col: string;
  op: string;
  val: number | string | string[];
}

export interface EstadoMenuTabla {
  ord: ReglaOrden[];
  flt: ReglaFiltro[];
}

export interface ColumnaMenu {
  id: string;
  etiqueta: string;
}

export type TipoColumna = 'numerico' | 'categorico' | 'texto';

const RE_NUM =
  /^\s*([+-]?)\s*\$?\s*([+-]?)\s*(\d+(?:,\d{3})*(?:\.\d+)?)\s*(?:%|R|ATR|x)?(?:\s*\([^)]*\))?(?:\s*·\s*EV\s*[+-]?\d+(?:\.\d+)?R)?\s*$/i;
const VACIOS = new Set(['', '-', '—', 'n/a', 'na', 'none', 'nan', 'sin calibrar', 'reciente']);

export function extraerValorNumerico(val: unknown): number | null {
  if (val === null || val === undefined || typeof val === 'boolean') return null;
  if (typeof val === 'number') return Number.isFinite(val) ? val : null;
  const txt = String(val).trim();
  if (!txt || VACIOS.has(txt.toLowerCase())) return null;
  const m = RE_NUM.exec(txt);
  if (!m) return null;
  const [, sig1, sig2, numTxt] = m;
  if (sig1 && sig2) return null;
  const signo = sig1 === '-' || sig2 === '-' ? -1 : 1;
  const f = signo * Number(numTxt.replace(/,/g, ''));
  return Number.isFinite(f) ? f : null;
}

export function detectarTipoColumna<T>(
  filas: readonly T[],
  obtenerValor: (fila: T, col: string) => unknown,
  col: string,
): TipoColumna {
  if (col.toLowerCase() === 'ticker') return 'categorico';
  let noVacios = 0;
  let numericos = 0;
  const unicos = new Set<string>();
  for (const fila of filas) {
    const v = obtenerValor(fila, col);
    if (v === null || v === undefined) continue;
    const s = String(v).trim();
    if (!s || VACIOS.has(s.toLowerCase())) continue;
    noVacios += 1;
    if (extraerValorNumerico(v) !== null) numericos += 1;
    unicos.add(s);
  }
  if (noVacios > 0 && numericos / noVacios >= 0.7) return 'numerico';
  if (unicos.size > 0 && unicos.size <= 35) return 'categorico';
  return 'texto';
}

export function valoresUnicosColumna<T>(
  filas: readonly T[],
  obtenerValor: (fila: T, col: string) => unknown,
  col: string,
): string[] {
  const set = new Set<string>();
  for (const fila of filas) {
    const v = obtenerValor(fila, col);
    if (v === null || v === undefined) continue;
    const s = String(v).trim();
    if (s) set.add(s);
  }
  return Array.from(set).sort((a, b) => a.localeCompare(b));
}

function cumpleRegla(valorCelda: unknown, regla: ReglaFiltro): boolean {
  const { op, val } = regla;
  if ((OPS_NUMERICOS as readonly string[]).includes(op)) {
    const numCelda = extraerValorNumerico(valorCelda);
    const numRef = typeof val === 'number' ? val : extraerValorNumerico(val);
    if (numCelda === null || numRef === null) return false;
    const eps = 1e-9;
    switch (op) {
      case '>=':
        return numCelda >= numRef - eps;
      case '<=':
        return numCelda <= numRef + eps;
      case '>':
        return numCelda > numRef + eps;
      case '<':
        return numCelda < numRef - eps;
      case '=':
        return Math.abs(numCelda - numRef) <= eps;
      case '!=':
        return Math.abs(numCelda - numRef) > eps;
      default:
        return true;
    }
  }

  const txt = String(valorCelda ?? '').trim().toLowerCase();
  const objetivos = Array.isArray(val)
    ? val.map((x) => String(x).trim().toLowerCase()).filter(Boolean)
    : [String(val ?? '').trim().toLowerCase()].filter(Boolean);
  if (objetivos.length === 0) return true;

  switch (op) {
    case 'es':
      return objetivos.some((o) => txt === o);
    case 'no es':
      return objetivos.every((o) => txt !== o);
    case 'contiene':
      return objetivos.some((o) => txt.includes(o));
    case 'no contiene':
      return objetivos.every((o) => !txt.includes(o));
    default:
      return true;
  }
}

export function aplicarFiltrosYOrden<T>(
  filas: readonly T[],
  estado: EstadoMenuTabla,
  obtenerValor: (fila: T, col: string) => unknown,
): T[] {
  const filtradas =
    estado.flt.length === 0
      ? [...filas]
      : filas.filter((fila) => estado.flt.every((r) => cumpleRegla(obtenerValor(fila, r.col), r)));

  if (estado.ord.length === 0) return filtradas;

  return [...filtradas].sort((a, b) => {
    for (const regla of estado.ord) {
      const va = obtenerValor(a, regla.col);
      const vb = obtenerValor(b, regla.col);
      const na = extraerValorNumerico(va);
      const nb = extraerValorNumerico(vb);
      let cmp = 0;
      if (na !== null && nb !== null) {
        cmp = na - nb;
      } else if (na !== null) {
        return -1;
      } else if (nb !== null) {
        return 1;
      } else {
        const sa = String(va ?? '').trim();
        const sb = String(vb ?? '').trim();
        if (!sa && !sb) cmp = 0;
        else if (!sa) return 1;
        else if (!sb) return -1;
        else cmp = sa.localeCompare(sb, undefined, { numeric: true, sensitivity: 'base' });
      }
      if (cmp !== 0) return regla.asc ? cmp : -cmp;
    }
    return 0;
  });
}

export function formatearReglaFiltro(regla: ReglaFiltro, etiquetaCol: string): string {
  const vTxt = Array.isArray(regla.val) ? regla.val.join(', ') : String(regla.val);
  return `${etiquetaCol} ${regla.op} ${vTxt}`;
}
