/**
 * Seguimiento de la señal del activo que se ve en el gráfico del modo básico: recuerda la última vela en que
 * tuvo señal para poder decir cuándo y por qué la perdió, cuánto se ha movido desde entonces y si vuelve.
 * Se guarda en el navegador (localStorage), por marco y activo.
 */
import type { FilaRadar } from '../api/tipos';
import { direccionDe, esDesacelerando } from './semaforo';

const CLAVE = 'warren.basico.seguimientoSenal';

export type Direccion = 'COMPRA' | 'VENTA';

export interface Seguimiento {
  /** Dirección de la última señal vista. */
  direccion: Direccion;
  /** Fuerza (confluencia, valor absoluto) en la última vela con señal. */
  confluencia: number | null;
  /** Si la última señal vista era «desacelerando» (se mantiene con poca fuerza y termina por sí sola). */
  desacelerando?: boolean;
  /** Hora de la última vela con señal (segundos, hora NY como UTC, igual que el gráfico). */
  vela: number;
  /** Cierre de esa vela. */
  precio: number;
  /** Primera vela vista sin señal, si la perdió. */
  perdida?: { vela: number; precio: number } | null;
  /** Vela en que la recuperó tras perderla (para avisar «vuelve a tener señal»). */
  volvio?: number | null;
  /** Si la señal cambió de dirección: la de antes y la vela del cambio. */
  giro?: { desde: Direccion; vela: number } | null;
  /** Cuándo se actualizó por última vez (ms), para descartar datos viejos. */
  guardado?: number;
}

/** Días de mercado tras los que un seguimiento ya no se usa (intradía: 1; 4h y 1D: 5; 1W: 15). */
const LIMITE_DIAS: Record<string, number> = { '5m': 1, '15m': 1, '1h': 1, '4h': 5, '1D': 5, '1W': 15 };

const fechaNY = (ms: number) => new Date(ms).toLocaleDateString('en-CA', { timeZone: 'America/New_York' });

/** Días de mercado (lunes a viernes, NY) entre dos instantes, sin contar el primero. */
export function diasMercado(desdeMs: number, hastaMs: number): number {
  const fin = fechaNY(hastaMs);
  let dia = fechaNY(desdeMs);
  let n = 0;
  for (let i = 0; i < 400 && dia < fin; i++) {
    const d = new Date(`${dia}T12:00:00Z`);
    d.setUTCDate(d.getUTCDate() + 1);
    dia = d.toISOString().slice(0, 10);
    const ds = d.getUTCDay();
    if (ds !== 0 && ds !== 6) n++;
  }
  return n;
}

export function esViejo(seg: Seguimiento, marco: string, ahora = Date.now()): boolean {
  // Los antiguos sin «guardado» usan la hora de la vela (NY como UTC), suficiente para contar días.
  const ms = seg.guardado ?? (seg.perdida?.vela ?? seg.vela) * 1000;
  return diasMercado(ms, ahora) > (LIMITE_DIAS[marco] ?? 1);
}

type Almacen = Record<string, Seguimiento>;

function leerTodo(): Almacen {
  try {
    const v = JSON.parse(window.localStorage.getItem(CLAVE) ?? '{}') as unknown;
    return v && typeof v === 'object' ? (v as Almacen) : {};
  } catch {
    return {};
  }
}

const claveDe = (marco: string, ticker: string) => `${marco}|${ticker}`;

/** Seguimiento del activo en el marco, o null si no hay o es viejo. */
export function leerSeguimiento(marco: string, ticker: string): Seguimiento | null {
  const s = leerTodo()[claveDe(marco, ticker)] ?? null;
  return s && !esViejo(s, marco) ? s : null;
}

/**
 * Otros marcos en los que el activo tenía señal la última vez que se vieron (no viejos), del más reciente al
 * más antiguo. Es lo recordado: hay que comprobar en el Radar que la siga teniendo antes de proponerlo.
 */
export function marcosConSenalRecordada(ticker: string, marcoActual: string): { marco: string; direccion: Direccion }[] {
  const lista: { marco: string; direccion: Direccion; t: number }[] = [];
  for (const [clave, s] of Object.entries(leerTodo())) {
    const [m, tk] = clave.split('|');
    if (tk !== ticker || m === marcoActual || !s || s.perdida || esViejo(s, m)) continue;
    lista.push({ marco: m, direccion: s.direccion, t: s.guardado ?? s.vela * 1000 });
  }
  return lista.sort((a, b) => b.t - a.t).map(({ marco, direccion }) => ({ marco, direccion }));
}

/** El más reciente de {@link marcosConSenalRecordada}, sin comprobar. */
export function senalEnOtroMarco(ticker: string, marcoActual: string): { marco: string; direccion: Direccion } | null {
  return marcosConSenalRecordada(ticker, marcoActual)[0] ?? null;
}

/** Marca como perdida la señal recordada de otro marco (comprobada en su Radar), para no volver a proponerla. */
export function olvidarSenalRecordada(marco: string, ticker: string): void {
  const prev = leerTodo()[claveDe(marco, ticker)];
  if (!prev || prev.perdida) return;
  guardar(marco, ticker, { ...prev, perdida: { vela: prev.vela, precio: prev.precio }, volvio: null });
}

function guardar(marco: string, ticker: string, s: Seguimiento) {
  try {
    const todo = leerTodo();
    todo[claveDe(marco, ticker)] = { ...s, guardado: Date.now() };
    // Solo los 40 más recientes.
    const claves = Object.keys(todo);
    if (claves.length > 40) {
      claves
        .sort((a, b) => (todo[a].perdida?.vela ?? todo[a].vela) - (todo[b].perdida?.vela ?? todo[b].vela))
        .slice(0, claves.length - 40)
        .forEach((k) => delete todo[k]);
    }
    window.localStorage.setItem(CLAVE, JSON.stringify(todo));
  } catch {
    // Ignorado.
  }
}

export function fuerza(fila: FilaRadar | null | undefined): number | null {
  const n = Number(fila?.Confluencia);
  return Number.isFinite(n) ? Math.abs(n) : null;
}

/** Actualiza el seguimiento con la vela actual; devuelve el estado nuevo (o el anterior si no cambia). */
export function actualizarSeguimiento(
  marco: string,
  ticker: string,
  fila: FilaRadar | null | undefined,
  vela: number,
  precio: number,
): Seguimiento | null {
  const prev = leerSeguimiento(marco, ticker);
  const dir = fila ? direccionDe(fila) : null;
  let nuevo: Seguimiento | null = prev;
  if (dir) {
    if (prev && prev.vela > vela) return prev; // datos más viejos que lo guardado
    nuevo = {
      direccion: dir,
      confluencia: fuerza(fila),
      desacelerando: fila ? esDesacelerando(fila) : false,
      vela,
      precio,
      perdida: null,
      volvio: prev?.perdida && prev.perdida.vela <= vela ? vela : prev?.volvio && prev.volvio === vela ? vela : null,
      giro:
        prev && prev.direccion !== dir
          ? { desde: prev.direccion, vela }
          : prev?.giro && prev.giro.vela === vela
            ? prev.giro
            : null,
    };
  } else if (prev && (!prev.perdida || prev.perdida.vela <= prev.vela) && vela > prev.vela) {
    // Sin pérdida aún, o marcada desde otro marco sin su vela (olvidarSenalRecordada): se apunta la real.
    nuevo = { ...prev, perdida: { vela, precio }, volvio: null };
  }
  if (nuevo && nuevo !== prev) guardar(marco, ticker, nuevo);
  return nuevo;
}

/** Explicación en lenguaje llano del veredicto actual (por qué ya no hay señal). */
export function motivoSinSenal(fila: FilaRadar | null | undefined, antes: Seguimiento | null): { texto: string; tipo: Tipo } {
  const v = String(fila?.Veredicto ?? '').toUpperCase();
  const f = fuerza(fila);
  const fTxt = (n: number | null) => (n == null ? '—' : n.toFixed(1).replace('.', ','));
  if (!fila) return { texto: 'El activo ya no aparece en el Radar de este marco.', tipo: 'debil' };
  if (v.includes('EXTENDIDO'))
    return { texto: 'El precio se alejó demasiado de su media: entrar ahora sería perseguirlo (filtro anti-chasing).', tipo: 'extendido' };
  if (v.includes('CONTRA MTF')) return { texto: 'Ahora va en contra de la tendencia del marco temporal mayor.', tipo: 'debil' };
  if (v.includes('FILTRO 1D')) return { texto: 'Ahora va en contra de la tendencia del gráfico diario.', tipo: 'debil' };
  if (v.includes('LATERAL')) return { texto: 'El mercado se ha puesto de lado, sin tendencia clara.', tipo: 'debil' };
  if (v.includes('RECHAZO VELA')) return { texto: 'La última vela muestra rechazo (mecha grande) contra la dirección.', tipo: 'debil' };
  if (v.includes('SIN RVOL') || v.includes('ORB')) return { texto: 'Falta volumen o ruptura del rango de apertura que la confirme.', tipo: 'debil' };
  if (v.includes('EVENTO MACRO')) return { texto: 'Hay un evento económico importante cerca: se evita operar.', tipo: 'debil' };
  if (v.includes('CERCA')) {
    const obs = /CERCA\s+([^)]+)/.exec(v)?.[1]?.trim();
    return { texto: `Hay un obstáculo de precio${obs ? ` (${obs})` : ''} demasiado cerca del objetivo.`, tipo: 'debil' };
  }
  if (antes?.desacelerando)
    return {
      texto: `La señal se estaba frenando (desaceleración) y ese tramo terminó; la fuerza ahora (${fTxt(f)}) no llega al mínimo para avisar.`,
      tipo: 'debil',
    };
  if (antes?.confluencia != null && f != null && f < antes.confluencia - 0.05)
    return { texto: `La fuerza de la señal bajó de ${fTxt(antes.confluencia)} a ${fTxt(f)}, por debajo del mínimo para avisar.`, tipo: 'debil' };
  if (f == null) return { texto: 'La señal no llega al mínimo para avisar.', tipo: 'debil' };
  return {
    texto: `La fuerza de la señal (${fTxt(f)}) ${antes ? 'sigue' : 'está'} por debajo del mínimo para avisar.`,
    tipo: 'debil',
  };
}

export type Tipo = 'extendido' | 'debil';

/** «15/12 10:35» a partir de la hora de vela del gráfico (NY como UTC). */
export function horaVela(vela: number, swing: boolean): string {
  const d = new Date(vela * 1000);
  const dd = String(d.getUTCDate()).padStart(2, '0');
  const mm = String(d.getUTCMonth() + 1).padStart(2, '0');
  if (swing) return `${dd}/${mm}`;
  return `${dd}/${mm} ${String(d.getUTCHours()).padStart(2, '0')}:${String(d.getUTCMinutes()).padStart(2, '0')}`;
}
