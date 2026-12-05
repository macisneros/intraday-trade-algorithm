from datetime import time
import os

# Universo líquido para Day Trading
WATCHLIST = ["NVDA", "TSLA", "AMD", "AAPL", "MSFT", "META", "AMZN", "QQQ", "SPY"]

# Descarga base en 5m (los marcos de 15m y 1h se construyen por resample)
INTERVALO_BASE = "5m"
PERIODO_HISTORIAL = "10d"

# Horario operativo Nueva York (EST/EDT)
FIN_OPENING_RANGE = time(9, 45)

# Gestión de Riesgo para cálculo de posición
CAPITAL_CUENTA = 25000.0
RIESGO_POR_TRADE = 0.005        # 0.5% de riesgo máximo ($125)
RATIO_BENEFICIO_RIESGO = 2.0    # Objetivo 2R
UMBRAL_VEREDICTO = 7.0          # Puntaje mínimo ponderado ([-10.0, +10.0]) para COMPRA / VENTA

# Fórmula unificada de distancia al Stop Loss (sin distinción intradía vs swing)
METODO_SL = "ATR + Piso %"      # Opciones: "ATR + Piso %", "Porcentaje fijo del precio",
                                # "Estructura reciente", "Rango ORB",
                                # "Bandas de volatilidad", "Rango de velas / canal"
MULT_ATR_SL = 1.50              # Multiplicador de ATR cuando METODO_SL == "ATR + Piso %"
PISO_SL_PCT = 0.20              # Piso porcentual mínimo del precio (%) cuando METODO_SL == "ATR + Piso %"
SL_PCT_FIJO = 0.50              # Porcentaje fijo del precio (%) cuando METODO_SL == "Porcentaje fijo del precio"
LOOKBACK_ESTRUCTURA_SL = 20     # Velas para Swing High / Swing Low o rango de velas/canal
MULT_RANGO_SL = 1.00            # Multiplicador de ancho ORB o rango promedio de velas
DELTA_SL_PCT = 0.10             # Colchón adicional manual en % del precio sumado a stop_dist_base

# Archivo local de persistencia de configuración
ARCHIVO_CONFIG_CSV = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "user_config.csv",
)

INCLUIR_HORARIO_EXTENDIDO = False

# Filtros de combustible y confirmación de ruptura
RVOL_MIN_SENAL = 1.10            # Volumen relativo mínimo en la vela actual
RVOL_MIN_RUPTURA = 1.25          # Volumen relativo mínimo para validar rupturas (ORB / compresión)
RANGO_ORB_MIN_PCT = 0.25         # Rango ORB (%) mínimo para considerar apertura con movimiento real

# Alineación Multi-Timeframe (5m / 15m / 1h)
EXIGIR_ALINEACION_MTF = True                 # Bloquea señales que no cumplen el consenso elegido
MARCOS_CONSENSO_MTF = ["5m", "15m", "1h"]    # Subconjunto libre de marcos para evaluar consenso
CONSENSO_MTF_ESTRICTO = True                 # True = 100% de los marcos elegidos alineados; False = mayoría (>50%)

# Ponderación del Score (cuando está desactivado, se usan 0.50 / 0.30 / 0.20)
PONDERACION_PERSONALIZADA_ACTIVA = False
PESO_ESTRATEGIAS = 0.50
PESO_INDICADORES = 0.30
PESO_FLUJO = 0.20

# Búsqueda direccional en 1D
BUSQUEDA_DIRECCIONAL_1D = False
MODO_BUSQUEDA_1D = "Solo compras"

# Contexto Macro y Eventos Económicos
MODO_MACRO = "NORMAL"            # "NORMAL", "EVENTO_PROXIMO", "RIESGO_ON", "RIESGO_OFF"
SESGO_MACRO = "NEUTRAL"          # "NEUTRAL", "ALCISTA", "BAJISTA"
BLOQUEAR_EVENTO_MACRO = False    # Si True, marca ESPERAR en ventanas de evento de alto impacto
VENTANA_MACRO_MIN = 15           # Minutos antes/después del evento para considerar ventana crítica
MULT_EVENTO_MACRO = 0.65         # Multiplicador cuando hay evento próximo o dentro de ventana crítica