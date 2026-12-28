/** Para qué sirve cada columna en «🎛️ Filtros y orden»: las dos cosas, solo filtrar o solo ordenar. */
type Uso = 'ambos' | 'filtro' | 'orden';

/** Los datos de «Elegir por» de Portafolio. */
const CRITERIOS = [
  'Puesto medio', 'Parecido al resto', 'Volatilidad (1 año)', 'Riesgo que añade', 'Tendencia', 'Sharpe (1 año)', 'Caída máx. (1 año)',
  'Altman Z', 'PER', 'Dividendo', 'Valor en bolsa', 'ROE', 'Crecimiento',
];
const soloOrden = (cols: string[]): Record<string, Uso> => Object.fromEntries(cols.map((c) => [c, 'orden' as const]));

/** Qué ofrece el menú de cada tabla. Fuera queda lo que no ayuda a elegir filas: precios sueltos, textos largos, valores
 * iguales en todas y piezas de otra columna que sí está. De los textos sin un orden útil (régimen, setup…) solo hay filtro, y
 * solo orden de lo que ya se filtra encima de la tabla. Lo quitado se sigue viendo en la tabla, y una regla ya guardada con
 * ello sigue funcionando hasta que se quite. Una columna nueva no sale en el menú mientras no se añada aquí. */
const UTILES: Record<string, Record<string, Uso>> = {
  // Radar: Cuadro Detallado (también las que no se ven, 👁️ Columnas).
  tab1_ejecucion: {
    Ticker: 'ambos',
    Sector: 'ambos',
    Veredicto: 'ambos',
    Prob_1R: 'ambos',
    Confluencia: 'ambos',
    'Inversion_$': 'ambos',
    Regimen: 'filtro',
    Setup: 'filtro',
    Divergencia: 'filtro',
    Ext_ATR: 'ambos',
    Espacio: 'ambos',
    RVOL: 'ambos',
    Impulso: 'filtro',
    MTF_Corto: 'filtro',
    MTF_Largo: 'filtro',
    Resultados: 'filtro',
  },
  // Mapas de calor: los colores se cuentan para ordenar o pedir un mínimo, y cada columna se filtra por su estado.
  mapas_calor: {
    Ticker: 'ambos',
    Sector: 'ambos',
    Favorito: 'filtro',
    Veredicto: 'filtro',
    Confluencia: 'ambos',
    Verde: 'ambos',
    Gris: 'ambos',
    Rojo: 'ambos',
    Combinacion: 'filtro',
    ...Object.fromEntries(
      ['E1_ORB', 'E2_VWAP', 'E3_ST', 'E4_SQZ', 'E5_VOL', 'E6_PB', 'I1_EMA', 'I2_ADX', 'I3_RSI', 'I4_BB'].map((c) => [c, 'filtro' as const]),
    ),
  },
  // El gap y el volumen mínimos se eligen encima.
  premarket_scan: {
    Ticker: 'ambos',
    Sector: 'ambos',
    En_Radar: 'filtro',
    Lectura_Pre: 'filtro',
    'Gap_%': 'orden',
    'Vol_Pre_%_1D': 'ambos',
    'Pos_Rango_Pre_%': 'ambos',
    Score_Gap: 'orden',
  },
  tab2_vol_diag: {
    Ticker: 'ambos',
    Sector: 'ambos',
    'Var_Dia_%': 'ambos',
    RVOL_Apertura: 'ambos',
    RVOL_Actual: 'ambos',
    'Rango_ORB_%': 'ambos',
    Score_Actividad: 'ambos',
    Regimen: 'filtro',
    Espacio: 'ambos',
    Ext_ATR: 'ambos',
    SuperTrend: 'filtro',
    RSI_Val: 'ambos',
    ADX_Val: 'ambos',
    CMF_Val: 'ambos',
    'Alpha_%': 'ambos',
    Impulso: 'filtro',
  },
  // Lo que se filtra aquí cambia también las tarjetas y el Resumen por Setup: por eso siguen la escena y los ajustes.
  hist_senales: {
    fecha_ny: 'ambos',
    hora_ny: 'orden',
    ticker: 'ambos',
    Sector: 'ambos',
    marco: 'filtro',
    veredicto: 'filtro',
    origen: 'filtro',
    var_pct: 'ambos',
    max_favor_pct: 'ambos',
    max_contra_pct: 'ambos',
    estado: 'filtro',
    confluencia: 'ambos',
    setup: 'filtro',
    regimen: 'filtro',
    espacio: 'ambos',
    objetivo_r: 'filtro',
    metodo_r: 'filtro',
    rvol: 'ambos',
    contexto_macro: 'filtro',
    ajustes_avanzados: 'filtro',
    operada: 'filtro',
    nota: 'filtro',
  },
  pos_abiertas: {
    Ticker: 'ambos',
    Sector: 'ambos',
    Tipo: 'filtro',
    'Dir.': 'filtro',
    'Entrada NY': 'orden',
    Setup: 'filtro',
    'PnL $': 'ambos',
    'PnL %': 'ambos',
    R: 'ambos',
    'Riesgo $': 'ambos',
    Veredicto: 'filtro',
    Estado: 'filtro',
  },
  // El periodo, los activos, el tipo y el motivo se eligen encima, donde cambian también las tarjetas, la curva y el CSV.
  pos_cerradas: {
    'Salida NY': 'orden',
    Ticker: 'orden',
    Sector: 'orden',
    'Dir.': 'filtro',
    Setup: 'filtro',
    Marco: 'filtro',
    'Monto $': 'ambos',
    'PnL $': 'ambos',
    'PnL %': 'ambos',
    R: 'ambos',
    Nota: 'filtro',
  },
  // «Por qué no está» casi repite el sector, y «Rend. de más» y su margen ya se resumen en «Qué aporta». En medio, los criterios.
  portafolio_fuera: {
    Ticker: 'ambos',
    Sector: 'ambos',
    'Qué aporta': 'filtro',
    'Cambio de volatilidad': 'ambos',
    Correlación: 'ambos',
    'Cambio de Sharpe': 'ambos',
    ...Object.fromEntries(CRITERIOS.map((c) => [c, 'ambos' as const])),
  },
  // Estas tres se ven enteras: un filtro escondería activos del reparto. El dinero va como el peso.
  portafolio_reparto: soloOrden(['Peso óptimo', 'Tienes', 'Aporte al riesgo', 'Rend. anual', 'Volatilidad', ...CRITERIOS, 'Ticker', 'Sector']),
  portafolio_metodos: soloOrden(['Rend. no visto', 'Sharpe no visto', 'Rend. anual', 'Volatilidad', 'Sharpe', 'Caída máx.', 'Diversificación']),
  portafolio_riesgo: soloOrden(['Beta', 'Movido por el mercado', 'Volatilidad', 'Altman Z', 'Ticker', 'Sector']),
  // Un filtro por nombre se quedaría con el antiguo si lo reabres y se lo cambias.
  portafolios_cerrados: { nombre: 'orden', hasta: 'orden', dias: 'ambos', ganancia: 'ambos', pct: 'ambos', ventaja: 'ambos' },
};

/** Las columnas que se pueden filtrar u ordenar en esa tabla; todas si no está arriba. */
export function columnasUtiles<C extends { id: string }>(tablaKey: string, columnas: readonly C[], para: 'filtro' | 'orden'): readonly C[] {
  const utiles = UTILES[tablaKey];
  return utiles ? columnas.filter((c) => utiles[c.id] === 'ambos' || utiles[c.id] === para) : columnas;
}
