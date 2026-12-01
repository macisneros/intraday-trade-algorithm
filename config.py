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
UMBRAL_VEREDICTO = 5.60         # Puntaje mínimo ponderado ([-8.0, +8.0]) para COMPRA / VENTA

# Archivo local de persistencia de configuración
ARCHIVO_CONFIG_CSV = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "user_config.csv",
)