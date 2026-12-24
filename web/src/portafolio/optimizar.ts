import type { Opinion, ParametrosOptimizar, PortafolioResponse } from '../api/tipos';

export const OBJETIVOS = [
  { value: 'sharpe', label: 'Máximo ratio de Sharpe', ayuda: 'El mayor rendimiento por cada punto de volatilidad, por encima de la tasa libre de riesgo. Es el más usado.' },
  { value: 'sortino', label: 'Máximo ratio de Sortino', ayuda: 'Como Sharpe, pero solo castiga los días malos: las subidas fuertes no cuentan como riesgo.' },
  { value: 'calmar', label: 'Máximo ratio de Calmar', ayuda: 'El mayor rendimiento anual por cada punto de la peor caída.' },
  { value: 'max_rendimiento', label: 'Máximo rendimiento con volatilidad límite', ayuda: 'El mayor rendimiento sin pasar de la volatilidad que elijas.' },
  { value: 'min_vol_rendimiento', label: 'Mínima volatilidad con rendimiento mínimo', ayuda: 'El reparto más tranquilo que, en el histórico, llegó al rendimiento que elijas.' },
  { value: 'min_volatilidad', label: 'Mínima volatilidad', ayuda: 'El reparto que menos se mueve. No mira el rendimiento, así que depende menos de lo que pasó.' },
  { value: 'min_cvar', label: 'Mínima pérdida en los peores días (CVaR)', ayuda: 'Reduce la pérdida media de los peores días.' },
  { value: 'min_caida', label: 'Mínima caída máxima', ayuda: 'Reduce la mayor caída desde un máximo.' },
  { value: 'paridad_riesgo', label: 'Paridad de riesgo', ayuda: 'Cada activo aporta el mismo riesgo: los más movidos pesan menos.' },
  { value: 'max_diversificacion', label: 'Máxima diversificación', ayuda: 'Da más peso a los activos que menos se mueven juntos.' },
  { value: 'black_litterman', label: 'Black-Litterman (tus opiniones)', ayuda: 'No usa el rendimiento pasado: parte de lo que cada activo debería rendir por su riesgo y lo cambia según lo que tú opinas.' },
  { value: 'iguales', label: 'Pesos iguales', ayuda: 'El mismo dinero en cada activo. No mira el histórico ni usa límites de peso.' },
  { value: 'mismo_riesgo', label: 'Mismo riesgo hasta el Stop', ayuda: 'Con cada activo pierdes lo mismo si toca su Stop, como en tu 💼 Gestión de Riesgo: cuanto más lejos está el Stop, menos dinero. No mira el histórico ni usa límites de peso.' },
];
/** No buscan el mejor reparto: los límites de peso no cuentan. */
export const esSimple = (objetivo: string) => ['iguales', 'mismo_riesgo'].includes(objetivo);
/** En los demás la tasa libre de riesgo no cambia el reparto, solo la cifra de Sharpe: no se pide. */
export const usaTasa = (objetivo: string) => ['sharpe', 'sortino', 'black_litterman'].includes(objetivo);
export const SIN_GESTION = 'Necesita 💼 Gestión de Riesgo activada';
/** «Mismo riesgo» sale del Stop de 💼 Gestión de Riesgo: apagada, no se puede elegir. */
export function gruposObjetivo(gestion: boolean) {
  const opciones = (simples: boolean) =>
    OBJETIVOS.filter((o) => esSimple(o.value) === simples).map(({ value, label }) => ({ value, label, disabled: value === 'mismo_riesgo' && !gestion }));
  return [
    { group: 'Buscar el mejor reparto', items: opciones(false) },
    { group: 'Repartos sencillos', items: opciones(true) },
  ];
}
/** Con lo que se calcula: apagada, «Mismo riesgo» pasa a «Pesos iguales». Lo elegido sigue guardado y vuelve al activarla. */
export const conGestion = (p: Required<ParametrosOptimizar>, gestion: boolean): Required<ParametrosOptimizar> =>
  p.objetivo === 'mismo_riesgo' && !gestion ? { ...p, objetivo: 'iguales' } : p;
export const PERIODOS = [
  { value: '6m', label: '6 meses' },
  { value: '1a', label: '1 año' },
  { value: '2a', label: '2 años' },
];

const etiqueta = (lista: { value: string; label: string }[], v: string) => lista.find((o) => o.value === v)?.label ?? v;
export const nombreObjetivo = (v: string) => etiqueta(OBJETIVOS, v);

export const CONFIANZAS = [
  { value: '25', label: 'Baja' },
  { value: '50', label: 'Media' },
  { value: '75', label: 'Alta' },
  { value: '95', label: 'Muy alta' },
];

const CLAVE = 'warren.optimizar';
export const DEFECTO: Required<ParametrosOptimizar> = {
  objetivo: 'sharpe',
  periodo: '1a',
  tasa_libre: 4,
  peso_min: 0,
  peso_max: 40,
  max_sector: 100,
  volatilidad_max: 15,
  rendimiento_min: 15,
  confianza: 95,
  opiniones: [],
  prima_mercado: 5.5,
};

/** Mínimo y máximo de cada número: los mismos que acepta la API (`OptimizarBody`). */
export const LIMITES = {
  tasa_libre: [0, 50],
  peso_min: [0, 100],
  peso_max: [1, 100],
  max_sector: [1, 100],
  volatilidad_max: [1, 200],
  rendimiento_min: [0, 500],
  prima_mercado: [0, 50],
} as const;

const abajo = (v: number) => Math.floor(v * 100 + 1e-6) / 100;
const arriba = (v: number) => Math.ceil(v * 100 - 1e-6) / 100;

/**
 * Entre qué valores tienen sentido los límites de peso con los activos a la vista (sus sectores): con 18 activos, el mínimo de
 * cada uno no puede pasar de 5.55 %. Las mismas cuentas que `_Limites` en `nucleo/optimizar_portafolio.py`.
 */
export function rangosPeso(p: Pick<ParametrosOptimizar, 'peso_min' | 'peso_max'>, sectores: string[]) {
  const n = Math.max(sectores.length, 1);
  const [minimo, maximo] = [abajo(100 / n), arriba(100 / n)];
  // Los que no tienen sector no son un grupo: cada uno va por su cuenta.
  const cuantos = new Map<string, number>();
  sectores.forEach((s, i) => {
    const grupo = !s || s === 'Sin sector' ? `#${i}` : s;
    cuantos.set(grupo, (cuantos.get(grupo) ?? 0) + 1);
  });
  const grupos = [...cuantos.values()];
  const tope = Math.max(p.peso_max, maximo);
  let sector = Math.max(LIMITES.max_sector[0], arriba(Math.max(...grupos, 1) * Math.min(p.peso_min, minimo)));
  while (sector < 100 && grupos.reduce((s, c) => s + Math.min(sector, c * tope), 0) < 100 - 1e-6) sector = Math.floor(sector + 1e-6) + 1;
  return {
    peso_min: [LIMITES.peso_min[0], minimo],
    peso_max: [maximo, LIMITES.peso_max[1]],
    max_sector: [Math.min(sector, 100), LIMITES.max_sector[1]],
  } as const;
}

/** Con lo que se calcula y se ve: «Mismo riesgo» según `conGestion` y los límites de peso dentro de lo posible. Lo elegido sigue
 * guardado y vuelve si cambian los activos. */
export function prefsEfectivas(elegidas: Required<ParametrosOptimizar>, datos: Pick<PortafolioResponse, 'filas' | 'gestion_riesgo_activa'>): Required<ParametrosOptimizar> {
  const p = { ...conGestion(elegidas, datos.gestion_riesgo_activa) };
  const rangos = rangosPeso(p, datos.filas.map((f) => String(f.Sector ?? '')));
  for (const k of ['peso_min', 'peso_max', 'max_sector'] as const) p[k] = Math.min(rangos[k][1], Math.max(rangos[k][0], p[k]));
  return p;
}

const esOpinion = (o: unknown): o is Opinion => {
  const v = o as Opinion | null;
  return (
    typeof v?.activo === 'string' && typeof v.contra === 'string' && Number.isFinite(v.rendimiento) && CONFIANZAS.some((c) => Number(c.value) === v.confianza)
  );
};

export function leerPrefs(): Required<ParametrosOptimizar> {
  try {
    const p = JSON.parse(window.localStorage.getItem(CLAVE) ?? '{}') as Record<string, unknown>;
    const r = { ...DEFECTO } as Record<string, unknown>;
    for (const [k, v] of Object.entries(DEFECTO)) if (typeof p[k] === typeof v) r[k] = p[k];
    const fin = r as unknown as Required<ParametrosOptimizar>;
    if (!OBJETIVOS.some((o) => o.value === fin.objetivo)) fin.objetivo = DEFECTO.objetivo;
    if (!PERIODOS.some((o) => o.value === fin.periodo)) fin.periodo = DEFECTO.periodo;
    if (![90, 95, 99].includes(fin.confianza)) fin.confianza = DEFECTO.confianza;
    for (const [k, [min, max]] of Object.entries(LIMITES)) {
      const campo = k as keyof typeof LIMITES;
      fin[campo] = Math.min(max, Math.max(min, fin[campo]));
    }
    fin.opiniones = Array.isArray(fin.opiniones) ? fin.opiniones.filter(esOpinion) : [];
    return fin;
  } catch {
    return DEFECTO;
  }
}

export function guardarPrefs(p: ParametrosOptimizar): void {
  try {
    window.localStorage.setItem(CLAVE, JSON.stringify(p));
  } catch {
    // Sin almacenamiento: solo se recuerda mientras la página siga abierta.
  }
}

/** Sin las opiniones cuando no cuentan: cambiarlas no deja viejo un resultado de otro método. */
export function sinOpiniones({ opiniones, prima_mercado, ...p }: ParametrosOptimizar): ParametrosOptimizar {
  return p.objetivo === 'black_litterman' ? { ...p, opiniones, prima_mercado } : p;
}

/** Nombre de un reparto en las tablas y gráficos: un método, «optimo», «actual» (mismo riesgo), «iguales» o «spy». */
export function nombreReparto(clave: string): string {
  const fijos: Record<string, string> = { optimo: '⚖️ Óptimo', actual: 'Mismo riesgo', iguales: 'Pesos iguales', spy: 'SPY' };
  return fijos[clave] ?? etiqueta(OBJETIVOS, clave);
}

const signo = (v: number) => `${v >= 0 ? '+' : ''}${v} %`;
export const textoOpinion = (o: Opinion) =>
  o.contra ? `${o.activo} rendirá ${signo(o.rendimiento)} más que ${o.contra}` : `${o.activo} rendirá ${signo(o.rendimiento)} al año`;

/** Lo que se eligió para optimizar, en una línea. */
export function textoParametros(p: ParametrosOptimizar): string {
  return [
    ...(p.objetivo === 'max_rendimiento' ? [`Volatilidad máxima ${p.volatilidad_max} %`] : []),
    ...(p.objetivo === 'min_vol_rendimiento' ? [`Rendimiento mínimo ${p.rendimiento_min} %`] : []),
    ...(p.objetivo === 'min_cvar' ? [`Confianza ${p.confianza} %`] : []),
    ...(p.objetivo === 'black_litterman'
      ? [...(p.opiniones ?? []).map((o) => `${textoOpinion(o)} (confianza ${o.confianza} %)`), `Prima del mercado ${p.prima_mercado} %`]
      : []),
    `Histórico de ${etiqueta(PERIODOS, p.periodo)}`,
    `Tasa libre de riesgo ${p.tasa_libre} %`,
    ...(esSimple(p.objetivo) ? [] : [`Peso por activo de ${p.peso_min} % a ${p.peso_max} %`, `Máx. por sector ${p.max_sector} %`]),
  ].join(' · ');
}
