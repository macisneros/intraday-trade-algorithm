/** Con qué se elige si un sector tiene más activos de los que caben (`nucleo/criterios_portafolio.py`). */
export const CRITERIOS = [
  { value: 'parecidos', label: 'Menos parecidos', columna: 'Parecido al resto', yahoo: false, ayuda: 'los que menos se mueven igual que el resto (correlación).' },
  { value: 'volatilidad', label: 'Menos volátiles', columna: 'Volatilidad', yahoo: false, ayuda: 'los de precio más tranquilo.' },
  { value: 'conjunto', label: 'Menos riesgo en conjunto', columna: 'Riesgo que añade', yahoo: false, ayuda: 'correlación y volatilidad a la vez: los que menos riesgo añaden al portafolio.' },
  { value: 'tendencia', label: 'Mejor tendencia', columna: 'Tendencia', yahoo: false, ayuda: 'los que más subieron en el último año, sin contar el último mes.' },
  { value: 'sharpe', label: 'Mejor Sharpe', columna: 'Sharpe', yahoo: false, ayuda: 'los que más rindieron para lo que se movieron.' },
  { value: 'caida', label: 'Menor caída', columna: 'Caída máx.', yahoo: false, ayuda: 'los que menos cayeron desde su máximo.' },
  { value: 'solvencia', label: 'Más solventes (Altman Z)', columna: 'Altman Z', yahoo: true, ayuda: 'las empresas más lejos de no poder pagar sus deudas. No sirve para bancos ni ETF.' },
  { value: 'per', label: 'Más baratas (PER)', columna: 'PER', yahoo: true, ayuda: 'las que menos se pagan por cada dólar que ganan. Con pérdidas no hay PER.' },
  { value: 'dividendo', label: 'Más dividendo', columna: 'Dividendo', yahoo: true, ayuda: 'las que más reparten al año para lo que cuestan.' },
  { value: 'tamano', label: 'Más grandes', columna: 'Valor en bolsa', yahoo: true, ayuda: 'las de más valor en bolsa.' },
  { value: 'roe', label: 'Más calidad (ROE)', columna: 'ROE', yahoo: true, ayuda: 'las que más ganan con el dinero de sus accionistas.' },
  { value: 'crecimiento', label: 'Más crecimiento', columna: 'Crecimiento', yahoo: true, ayuda: 'las que más aumentan sus ventas en un año.' },
];

export const MAX_CRITERIOS = 3;

/**
 * Parejas que no convienen, medidas con los puestos de 96 empresas dentro de su sector (y tres años anteriores en los de
 * precio). Repiten: eligen casi lo mismo, o uno ya lleva dentro al otro. Chocan: lo mejor en uno suele ser lo peor en el otro.
 */
const NO_CONVIENEN: [string, string, 'repite' | 'choca'][] = [
  ['tendencia', 'sharpe', 'repite'],
  ['volatilidad', 'caida', 'repite'],
  ['conjunto', 'volatilidad', 'repite'],
  ['conjunto', 'parecidos', 'repite'],
  ['per', 'tamano', 'choca'],
  ['solvencia', 'dividendo', 'choca'],
  ['crecimiento', 'dividendo', 'choca'],
];

export const criterioDe = (id: unknown) => CRITERIOS.find((c) => c.value === id);

/** Por qué no se puede añadir ese criterio a los elegidos, o null si se puede. */
export function porQueNo(id: string, elegidos: string[]): string | null {
  if (elegidos.includes(id)) return null;
  for (const [a, b, como] of NO_CONVIENEN) {
    const otro = id === a ? b : id === b ? a : null;
    if (otro && elegidos.includes(otro)) return `${como === 'repite' ? 'Repite' : 'Choca con'} «${criterioDe(otro)?.label}»`;
  }
  return elegidos.length >= MAX_CRITERIOS ? `Máximo ${MAX_CRITERIOS}` : null;
}

/** «per,crecimiento» → ['per', 'crecimiento'], sin los que no existen o no convienen juntos. */
export function leerCriterios(texto: unknown): string[] {
  const salida: string[] = [];
  for (const id of String(texto ?? '').split(',')) {
    if (criterioDe(id) && !salida.includes(id) && !porQueNo(id, salida)) salida.push(id);
  }
  return salida;
}

/** Las columnas con los datos de esos criterios (`columnas_criterio` de la API). */
export function columnasCriterios(ids: string[]): string[] {
  const cols = ids.map((id) => criterioDe(id)?.columna ?? '').filter(Boolean);
  return cols.length > 1 ? ['Puesto medio', ...cols] : cols;
}

export function gruposCriterio(elegidos: string[]) {
  const opciones = (yahoo: boolean) =>
    CRITERIOS.filter((c) => c.yahoo === yahoo).map(({ value, label }) => ({ value, label, disabled: porQueNo(value, elegidos) !== null }));
  return [
    { group: 'Con sus precios', items: opciones(false) },
    { group: 'Con datos de la empresa', items: opciones(true) },
  ];
}

export const AYUDA_CRITERIO =
  'Quién entra si un sector tiene más activos de los que caben:\n\n' +
  CRITERIOS.map((c) => `- **${c.label}** · ${c.ayuda}`).join('\n') +
  `\n\nPuedes juntar hasta ${MAX_CRITERIOS}: en cada sector entran los de mejor puesto medio. Los que repiten o chocan con lo elegido se ` +
  'apagan.\n\nSolo se comparan activos del mismo sector. El que no tiene un dato va último; si no lo tiene ninguno del sector, ese ' +
  'criterio no cuenta. Si empatan, decide «Menos parecidos». Sin ningún criterio no sale ningún activo. Los de empresa se piden a Yahoo una vez por semana ' +
  'y no sirven para criptos, divisas ni ETF, que no son empresas: a esos los eligen los de precio.';
