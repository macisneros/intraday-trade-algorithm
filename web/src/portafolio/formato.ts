import type { FilaRadar, ColumnaRadar, PortafolioResponse } from '../api/tipos';
import { formatearCelda } from '../radar/formato';

const FORMATOS: Record<string, string> = {
  Confluencia: '%+.2f',
  Precio: '$%,.2f',
  'Precio al capturar': '$%,.2f',
  'Inversión $': '$%,.2f',
  SL: '$%,.2f',
  TP: '$%,.2f',
  'Riesgo $': '$%,.2f',
  'Peso del riesgo': '%.0f %',
  'Peso óptimo': '%.1f %',
  Tienes: '%.1f %',
  'Monto $': '$%,.2f',
  'Aporte al riesgo': '%.1f %',
  'Rend. anual': '%+.1f %',
  Volatilidad: '%.1f %',
  'Puesto medio': '%.1f',
  'Parecido al resto': '%.2f',
  'Riesgo que añade': '%.2f',
  Tendencia: '%+.1f %',
  PER: '%.1f',
  Dividendo: '%.2f %',
  'Valor en bolsa': '$%.1f mil M',
  ROE: '%.1f %',
  Crecimiento: '%+.1f %',
  Sharpe: '%.2f',
  Sortino: '%.2f',
  Calmar: '%.2f',
  'Caída máx.': '%.1f %',
  CVaR: '%.2f %',
  Diversificación: '%.2f',
  'Rend. esperado': '%+.1f %',
  'Rend. no visto': '%+.1f %',
  'Sharpe no visto': '%.2f',
  Beta: '%.2f',
  'Si el SPY cae 10 %': '%+.1f %',
  'Movido por el mercado': '%.0f %',
  'Riesgo quitado': '%.0f %',
  'Apuestas distintas': '%.1f',
  'Altman Z': '%.2f',
  Correlación: '%.2f',
  'Correlación con el resto': '%.2f',
  'Cambio de volatilidad': '%+.2f',
  'Cambio de Sharpe': '%+.2f',
  'Rend. de más': '%+.0f %',
  'Margen de error': '±%.0f %',
  'Ganancia al año': '%+.1f %',
  'Ganancia total': '%+.0f %',
  'Rotación al año': '%.0f %',
  Comisiones: '%.2f %',
};

export const AYUDAS: Record<string, string> = {
  Ticker: 'Símbolo del activo.',
  Sector: 'Sector de la empresa según Yahoo.',
  Veredicto: 'Señal de ahora del activo, que va cambiando con el mercado.',
  Dirección: 'Si cuenta como compra o como venta en el portafolio.',
  Confluencia: 'Fuerza de la señal, de -10 (venta) a +10 (compra). No decide qué activos entran.',
  Precio: 'Último precio del activo.',
  'Precio al capturar': 'Precio que tenía cuando guardaste el portafolio.',
  Acciones: 'Cuántas acciones comprar o vender.',
  'Inversión $': 'Lo que cuesta abrir la posición: acciones × precio.',
  SL: 'Stop Loss: el precio en el que cerrarías con pérdida.',
  TP: 'Take Profit: el precio objetivo en el que cerrarías con ganancia.',
  'Riesgo $': 'Lo que perderías si el precio toca el SL.',
  'Peso del riesgo':
    'Parte del riesgo total del portafolio que aporta cada activo. Con 💼 Gestión de Riesgo apagada se calcula con lo ' +
    'que tienes guardado en ella (capital, riesgo por operación y Stop).',
  'Peso óptimo': 'Parte del dinero que toca al activo según el objetivo elegido.',
  Tienes:
    'Parte del portafolio que ya tienes en este activo, a su precio de ahora y contando el dinero que queda por poner; delante, lo que pagaste por ello, para compararlo con «Monto $», y el % entre paréntesis. Solo cuentan las posiciones de este portafolio: las que apuntas con «📝 Registrar compras» y las que le enlazas.',
  'Qué hacer':
    'Qué comprar o vender, al precio de ahora, para tener el peso que guardaste del capital del portafolio. Con acciones fraccionadas solo dice el dinero: pasa el ratón por encima para ver cuántas son. Las compras se ajustan al dinero que de verdad queda por invertir: si no llega para todas, suben al vender lo que sobra; **No alcanza todavía** es que a ese activo no le toca nada hasta entonces. Solo avisa si te alejas más de 5 puntos (o de una cuarta parte del peso, si es pequeño): ajustar por menos cuesta más de lo que aporta. **Vendiste** (o **Recompraste**): saliste de esas acciones, por el Stop o por tu cuenta, y no te pide volver a entrar; con «Volver a comprar», o al cambiar sus partes, lo propone otra vez. **Sobra** es una posición suya de un activo al que el reparto no le da dinero. No abre ni cierra nada.',
  'Monto $': 'Dinero que le toca, según su peso, del capital del portafolio.',
  'Aporte al riesgo': 'Parte de los vaivenes del portafolio óptimo que viene de este activo. En negativo, los reduce.',
  'Rend. anual': 'Rendimiento medio al año en el histórico, sin comisiones. En una VENTA es positivo si el activo bajó.',
  Volatilidad: 'Cuánto se mueve en un año: más alta, más riesgo.',
  'Puesto medio': 'Media de sus puestos dentro del sector en los criterios elegidos: 1 es el mejor en todos. Sin dato en un criterio, va último en él.',
  'Parecido al resto': 'Cuánto se mueve igual que el resto del portafolio (media de su correlación con cada activo por separado, en un año): 1 es igual y 0, nada que ver. Más bajo reparte mejor el riesgo.',
  'Riesgo que añade': 'Une su volatilidad y su correlación con el resto: 1 añade lo mismo que la media del portafolio y menos de 1, menos riesgo.',
  Tendencia: 'Lo que subió en el último año, sin contar el último mes.',
  PER: 'Lo que se paga por cada dólar que gana la empresa al año. Más bajo, más barata; sin dato si tiene pérdidas.',
  Dividendo: 'Lo que reparte al año, en % de su precio.',
  'Valor en bolsa': 'Lo que vale la empresa entera, en miles de millones de dólares.',
  ROE: 'Lo que ganó en el último año por cada 100 $ de sus accionistas. Más alto es mejor, aunque mucha deuda también lo infla.',
  Crecimiento: 'Cuánto cambiaron sus ventas en el último trimestre frente al mismo del año anterior.',
  Reparto:
    '**⚖️ Óptimo** es el calculado, **Mismo riesgo** pierde lo mismo con cada activo si toca su Stop y **Pesos iguales** pone el mismo dinero en cada uno.',
  Sharpe: 'Rendimiento por encima de la tasa libre de riesgo por cada punto de volatilidad. Más alto es mejor.',
  Sortino: 'Como Sharpe, pero solo cuenta la volatilidad de los días malos. Más alto es mejor.',
  Calmar: 'Rendimiento anual por cada punto de la peor caída. Más alto es mejor.',
  'Caída máx.': 'La mayor caída desde un máximo en ese histórico.',
  CVaR: 'Lo que perdió de media en un día en los peores días (el 5 % peor, si no eliges otra confianza).',
  Diversificación: 'Cuánto se compensan los activos entre sí: 1 es nada, y más alto es mejor.',
  'Rend. esperado': 'Lo que Black-Litterman espera que rinda al año, después de tener en cuenta tus opiniones. Con esto se calcula el reparto.',
  'Nº': 'El número con el que sale en el mapa.',
  Método: 'Forma de repartir el dinero. Todos usan los mismos activos y los límites que tienes en ⚖️ Optimizar.',
  'Rend. no visto':
    'Lo que ganó en la última parte del histórico, con los pesos calculados solo con la parte anterior. Es más fiable que las demás columnas, que ya conocían el resultado.',
  'Sharpe no visto': 'Sharpe en esos mismos días que no vio. Más alto es mejor.',
  Beta: 'Cuánto se mueve cuando el SPY se mueve un 1 %: con 1 se mueve igual, con 2 el doble y en negativo, al revés. Una VENTA cuenta al revés.',
  'Si el SPY cae 10 %': 'Lo que suele moverse con una caída así, según su beta. Lo suyo propio (noticias, resultados) va aparte.',
  'Movido por el mercado': 'Qué parte de sus vaivenes viene del mercado entero. El resto es propio y se puede diversificar.',
  'Riesgo quitado': 'Cuánta volatilidad desaparece por combinar los activos, porque no suben y bajan a la vez.',
  'Apuestas distintas': 'A cuántas apuestas independientes equivale. 8 activos que se mueven igual son casi una sola.',
  'Altman Z':
    'Salud financiera según su último balance anual: más de **2.99** es segura, de **1.81** a **2.99** dudosa y menos de **1.81** indica riesgo de no poder pagar sus deudas. Pensado para empresas industriales: en tecnología suele salir muy alto por su valor en bolsa. No sirve para bancos ni ETF.',
  Solvencia: 'Lo que dice el Altman Z. En una VENTA, un riesgo alto no va en tu contra.',
  Balance: 'Cierre del año fiscal con el que se calculó.',
  'Qué aporta': 'Qué cambiaría en tu portafolio al poner un 10 % en este activo, quitándolo de todos los demás.',
  'Al quitarlo': 'Qué cambiaría en tu portafolio sin este activo, con su dinero repartido entre los demás.',
  'Correlación con el resto': 'Cuánto se mueve a la vez que los demás activos de tu portafolio: 1 es igual, 0 nada que ver y -1 al revés. Cuanto más alta, menos se nota si lo quitas.',
  Correlación: 'Cuánto se mueve a la vez que tu portafolio entero, con el histórico elegido en ⚖️ Optimizar: 1 es igual, 0 nada que ver y -1 al revés. Cuanto más baja, más diversifica.',
  'Cambio de volatilidad': 'Puntos de volatilidad anual que suma o quita. En negativo, el portafolio se mueve menos.',
  'Cambio de Sharpe': 'Cuánto cambia el Sharpe del portafolio en el histórico.',
  'Rend. de más':
    'Lo que rindió al año por encima de lo que le tocaba según cómo se mueve con tu portafolio. Si es menor que el margen de error, puede ser azar.',
  'Margen de error': 'Con el histórico que hay, el dato de «Rend. de más» puede fallar en tanto como esto (95 % de confianza).',
  'Por qué no está': 'Por qué este activo de tu radar no está en el portafolio.',
  'Ganancia al año': 'Lo que habría crecido cada año, con las comisiones descontadas.',
  'Ganancia total': 'Lo que habría crecido en todo el periodo, con las comisiones descontadas.',
  'Rotación al año': 'Cuánto se compra y se vende al año. 100 % es mover una vez todo el dinero.',
  Comisiones: 'Lo que se pagó por comprar y vender en todo el periodo.',
};

/** Dinero de cada activo: solo en las capturas y con 💼 Gestión de Riesgo activada. En la pestaña, el dinero está en ⚖️ Optimizar. */
export const COLS_GESTION = ['Acciones', 'Inversión $', 'SL', 'TP', 'Riesgo $'];

export const SIN_CAPTURA_REPLAY = 'No disponible en ⏪ Replay: mezclaría portafolios simulados con los reales.';

export const COLS_COMPARACION = [
  'Rend. anual', 'Volatilidad', 'Sharpe', 'Caída máx.', 'Sortino', 'Calmar', 'CVaR', 'Diversificación',
];

/** Una de esas medidas, ya escrita («-» si no se pudo medir). */
export function medida(fila: Record<string, unknown>, id: string): string {
  return typeof fila[id] === 'number' ? formatearCelda(fila[id], FORMATOS[id]) : '-';
}

/** Sin la columna «Dirección» si todos son compras: no dice nada. Las capturas antiguas pueden llevar ventas. */
export function sinDireccionUnica(ids: string[], filas: object[]): string[] {
  return filas.some((f) => (f as { Dirección?: string }).Dirección === 'Venta') ? ids : ids.filter((c) => c !== 'Dirección');
}

const ETIQUETAS: Record<string, string> = { 'Peso óptimo': 'Peso', 'Precio al capturar': 'Precio al guardar', Correlación: 'Correlación con el portafolio' };

/** Los datos de los criterios que se llaman igual que otros del reparto, que salen del «Histórico» elegido. */
const DEL_ANO = ['Volatilidad', 'Sharpe', 'Caída máx.'];
const UN_ANO = ' (1 año)';
export const datoCriterio = (id: string) => (DEL_ANO.includes(id) ? id + UN_ANO : id);
const AYUDA_ANO = ' Del último año: es con lo que se eligen los activos, y no cambia con el «Histórico» de ⚖️ Optimizar.';

export function columnasPortafolio(ids: string[]): ColumnaRadar[] {
  return ids.map((id) => {
    const base = id.replace(UN_ANO, '');
    return { id, etiqueta: ETIQUETAS[id] ?? id, ayuda: (AYUDAS[base] ?? '') + (base === id ? '' : AYUDA_ANO), formato: FORMATOS[base] ?? null };
  });
}

export function fmtDinero(v: number | null | undefined): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return '-';
  return `$${v.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

/** Los mismos avisos que la pestaña de Streamlit, con su texto (en mini-markdown). */
export function avisosPortafolio(datos: PortafolioResponse): string[] {
  const r = datos.resumen;
  if (!r || !(r.n_activos ?? 0)) return [];
  const avisos: string[] = [];
  const grupos = r.sectores_cubiertos ?? [];
  const nSec = grupos.length;
  // El oro o las criptos también reparten, pero no son un sector.
  const conOtros = grupos.some((g) => OTROS_TIPOS.includes(g));
  if (nSec < 3) {
    avisos.push(
      nSec
        ? conOtros
          ? `Solo ${grupos.join(' y ')}: la diversificación es baja.`
          : `Solo ${nSec} ${nSec === 1 ? 'sector' : 'sectores'}: la diversificación es baja.`
        : 'Ningún sector: los activos elegidos son índices o no tienen sector.',
    );
  }
  for (const s of r.concentrados ?? []) {
    avisos.push(`**${s}** concentra el ${Math.round((r.pct_por_sector ?? {})[s] ?? 0)}% del riesgo si arriesgas lo mismo en cada activo.`);
  }
  return avisos;
}

/** Lo que no son acciones de empresas: cada uno es un tipo de activo y no un sector (los nombres, como en `portafolio_sectores.py`). */
const OTROS_TIPOS = ['Índices', 'Materias primas', 'Bonos', 'Cripto'];
export const N_TIPOS = OTROS_TIPOS.length + 1;

/** Sectores de empresas y tipos de activo de esas filas, sin repetir. Lo que aún no tiene sector conocido no cuenta. */
export function sectoresYTipos(filas: FilaRadar[]): { sectores: string[]; tipos: string[] } {
  const todos = [...new Set(filas.map((f) => String(f.Sector ?? '')))].filter((s) => s && s !== 'Sin sector').sort((a, b) => a.localeCompare(b, 'es'));
  const sectores = todos.filter((s) => !OTROS_TIPOS.includes(s));
  return { sectores, tipos: [...(sectores.length ? ['Acciones'] : []), ...OTROS_TIPOS.filter((s) => todos.includes(s))] };
}
