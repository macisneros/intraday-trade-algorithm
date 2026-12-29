from datetime import time
import os

# Universo líquido para Day Trading
WATCHLIST = ["NVDA", "TSLA", "AMD", "AAPL", "MSFT", "META", "AMZN", "QQQ", "SPY"]

# Descarga base en 5m (los marcos de 15m y 1h se construyen por resample)
INTERVALO_BASE = "5m"
PERIODO_HISTORIAL = "10d"

# Sincronización y caché de datos de mercado
SYNC_INTERVALO_SEG = 300            # Cadencia base intradía (5m = 300s) alineada al reloj de NY
SYNC_BUFFER_CIERRE_SEG = 15         # Margen post-cierre (seg) antes de consultar yfinance (ej. :00:15, :05:15)
SYNC_REINTENTO_SEG = 15             # Espera entre reintentos cortos si Yahoo aún no publicó la vela esperada
SYNC_MAX_REINTENTOS = 3             # Máximo de reintentos cortos por bloque de 5m
TTL_HISTORICO_DIARIO_SEG = 1800     # Caché separado (30m) para velas 1D y 1W
EVALUAR_SOLO_VELAS_CERRADAS = True  # True descarta la vela 5m aún abierta para evitar RVOL parcial y repintado

# Horario operativo Nueva York (EST/EDT)
FIN_OPENING_RANGE = time(9, 45)

# Gestión de Riesgo para cálculo de posición
GESTION_RIESGO_ACTIVA = True    # False desactiva cálculo de sizing/SL/TP y deja la mesa en análisis técnico puro
CAPITAL_CUENTA = 25000.0
RIESGO_POR_TRADE = 0.005        # 0.5% de riesgo máximo ($125)
RATIO_BENEFICIO_RIESGO = 2.0    # Objetivo 2R
EXPOSICION_MAX_TRADE_PCT = 50.0 # Máximo % del capital en efectivo asignable a una sola operación (10%-100%)
PERMITIR_ACCIONES_FRACCIONADAS = False # True permite calcular cantidades decimales de acciones
UMBRAL_VEREDICTO = 7.0          # Puntaje mínimo ponderado ([-10.0, +10.0]) para COMPRA / VENTA

# Fórmula unificada de distancia al Stop Loss (sin distinción intradía vs swing)
METODO_SL = "ATR + Piso mínimo" # Opciones: "ATR + Piso mínimo", "Porcentaje fijo del precio",
                                # "Estructura reciente", "Rango ORB",
                                # "Bandas de volatilidad", "Rango de velas / canal"
MULT_ATR_SL = 1.50              # Multiplicador de ATR cuando METODO_SL == "ATR + Piso mínimo"
PISO_SL_PCT = 0.20              # Piso mínimo del SL (% del precio o monto fijo $)
TIPO_PISO_SL = "%"              # Unidad del piso mínimo SL ("%" o "$")
SL_PCT_FIJO = 0.50              # Porcentaje fijo del precio (%) cuando METODO_SL == "Porcentaje fijo del precio"
LOOKBACK_ESTRUCTURA_SL = 20     # Velas para Swing High / Swing Low o rango de velas/canal
MULT_RANGO_SL = 1.00            # Multiplicador de ancho ORB o rango promedio de velas
DELTA_SL_PCT = 0.10             # Colchón adicional manual en % del precio sumado a stop_dist_base
TIPO_DELTA_SL = "%"             # Unidad del delta de seguridad SL ("%" o "$")

# Archivo local de persistencia de configuración e historial de señales
ARCHIVO_CONFIG_CSV = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "user_config.csv",
)
ARCHIVO_HISTORIAL_SENALES_CSV = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "senales_historial.csv",
)
GRABAR_SENALES = False          # Apagado por defecto para no ensuciar el historial al probar parámetros

INCLUIR_HORARIO_EXTENDIDO = False

# Filtros de combustible y confirmación de ruptura
RVOL_MIN_SENAL = 1.10            # Volumen relativo mínimo en la vela actual
RVOL_MIN_RUPTURA = 1.25          # Volumen relativo mínimo para validar rupturas (ORB / compresión)
RANGO_ORB_MIN_PCT = 0.25         # Rango ORB (%) mínimo para considerar apertura con movimiento real

# Filtro anti-chasing (extensión respecto a VWAP en múltiplos de ATR)
FILTRO_ANTI_CHASING = True       # Bloquea entradas demasiado extendidas lejos del VWAP
MAX_EXT_VWAP_ATR = 2.50          # Máxima distancia permitida |Close - VWAP| / ATR para accionar

# Filtros de Régimen de Mercado y Calidad de Vela (Fase 2)
FILTRO_REGIMEN_CHOP = True       # Bloquea rupturas en mercado lateral/chop (salvo liberación de Squeeze)
IGNORAR_SALTOS_INDICADORES = False  # En 5m/15m/1h, los indicadores no cuentan los saltos entre sesiones (el Stop sigue con su ATR)
FILTRO_CALIDAD_VELA = True       # Bloquea entradas contra velas con mecha de rechazo dominante

# Moduladores seleccionables de Confluencia y Sesgo (además de MTF y Contexto Macro)
MODULADORES_CONFLUENCIA_ACTIVOS = True  # Interruptor maestro para habilitar/deshabilitar los 4 moduladores
MOD_CONFLUENCIA_REGIMEN = True       # Modula según Régimen (TENDENCIA / TRANSICIÓN / LATERAL)
MOD_CONFLUENCIA_SETUP = True         # Modula según Setup (PULLBACK / SQUEEZE / RUPTURA / TENDENCIA)
MOD_CONFLUENCIA_RVOL = True          # Modula según RVOL por franja horaria (sin castigar velas abiertas 1D/1W)
MOD_CONFLUENCIA_EXT_ESPACIO = True   # Penalización progresiva por Ext_ATR y Espacio (% TP con riesgo ON / ATR con riesgo OFF)
MULT_ESTRUCTURA_ACTIVO = True        # Compatibilidad heredada (True cuando Régimen o Setup están activos)

# Niveles clave de precio y espacio libre al objetivo (Fase 3)
FILTRO_ESPACIO_NIVELES = True    # Bloquea entradas con resistencia/soporte mayor demasiado cerca
ESPACIO_MIN_TP_PCT = 50.0        # Porcentaje mínimo del camino al TP que debe estar libre (50% = mitad del recorrido)
ESPACIO_MIN_ATR = 1.50           # Distancia mínima libre en múltiplos de ATR cuando Gestión de Riesgo está desactivada
ESPACIO_INCLUIR_ORB = True       # True = ORB High/Low cuentan como obstáculos en el Espacio (intradía)
DIVERGENCIA_VELAS = 3             # Velas que se miran para la columna Divergencia (agotamiento)
DIVERGENCIA_MIN_VOTOS = 4.0       # Neto medio de votos (alcistas − bajistas, de 10) para considerar un lado dominante
DIVERGENCIA_CUERPO_MAX_ATR = 0.30 # Cuerpo medio de las velas (|Close − Open| / ATR) por debajo del cual se consideran "pequeñas"
DIVERGENCIA_MIN_EST = 2           # Activación: mínimo de estrategias del mismo lado en una vela
DIVERGENCIA_MIN_IND = 2           # Activación: mínimo de indicadores del mismo lado en esa misma vela
DIVERGENCIA_LOOKBACK = 12         # Velas hacia atrás en las que se busca la activación
ESPACIO_SOLO_CON_VEREDICTO = False  # True = solo calcula Espacio cuando hay señal/aviso específico (oculta en ESPERAR / NEUTRAL)

# Alineación Multi-Timeframe (5m / 15m / 1h / 4h / 1D / 1W)
EXIGIR_ALINEACION_MTF = True                 # Bloquea señales que no cumplen el consenso elegido
MTF_MODO_SELECCION = "Automático"            # "Automático" (marcos superiores al marco activo) o "Manual"
MARCOS_CONSENSO_MTF = ["5m", "15m", "1h"]    # Subconjunto libre de marcos cuando MTF_MODO_SELECCION == "Manual"
CONSENSO_MTF_ESTRICTO = True                 # True = 100% de los marcos elegidos alineados; False = mayoría (>50%)

# Ponderación del Score (cuando está desactivado, se usan 0.50 / 0.30 / 0.20)
PONDERACION_PERSONALIZADA_ACTIVA = False
PESO_ESTRATEGIAS = 0.50
PESO_INDICADORES = 0.30
PESO_FLUJO = 0.20

# Búsqueda direccional en 1D
BUSQUEDA_DIRECCIONAL_1D = False
MODO_BUSQUEDA_1D = "Solo compras"  # "Solo compras", "Solo ventas" o "A favor de 1D"

# Contexto Macro y Eventos Económicos
CONTEXTO_MACRO_ACTIVO = True     # False desactiva ajustes/bloqueos macro y oculta la columna Contexto
MODO_MACRO = "NORMAL"            # "NORMAL", "EVENTO_PROXIMO", "RIESGO_ON", "RIESGO_OFF"
SESGO_MACRO = "NEUTRAL"          # "NEUTRAL", "ALCISTA", "BAJISTA"
BLOQUEAR_EVENTO_MACRO = False    # Si True, marca ESPERAR en ventanas de evento de alto impacto
VENTANA_MACRO_MIN = 15           # Minutos antes/después del evento para considerar ventana crítica
MULT_EVENTO_MACRO = 0.65         # Multiplicador cuando hay evento próximo o dentro de ventana crítica

# Detección de desaceleración de tendencia (máquina de estados para gestión de salidas)
DETECCION_DESACELERACION_ACTIVA = True       # Habilita estados COMPRA/VENTA DESACELERANDO
SENSIBILIDAD_DESACELERACION = "Balanceada"   # "Sensible", "Balanceada" o "Alta precisión"
ABSORCION_IMPULSO_ACTIVA = True              # Absorción por volumen (velas pequeñas + RVOL alto + votos a favor) acelera DESACELERANDO en 5m
PAUSA_SANA_IMPULSO_ACTIVA = True             # Retroceso con volumen bajo y 4 indicadores a favor: no pasa a DESACELERANDO (5m, compras)
ABSORCION_EN_VENTAS = True                   # La absorción aplica a COMPRA y VENTA (una sola casilla en la UI)
# Divergencia en nivel: el precio toca una resistencia (o soporte) con >=3 indicadores en contra del movimiento.
# Validación 5m (16-sep a 09-dic, 15 activos): base 49% (sin ventaja, no se muestra); con confluencia de niveles
# o SPY 58% (297); con ambas 69% (85).
DIV_NIVEL_ACTIVA = True
DIV_NIVEL_MARCOS = ("5m",)          # Probada en todos los marcos: solo 5m tuvo ventaja
DIVERGENCIA_MARCOS_VISIBLES = ("5m",)  # Marcos donde se muestra la columna Divergencia y sus avisos (pestañas 1 y 4)
DIV_NIVEL_TOQUE_ATR = 0.15          # El máximo (mínimo) llega a menos de 0.15 ATR del nivel
DIV_NIVEL_CIERRE_ATR = 0.10         # y la vela cierra a menos de 0.10 ATR por encima (debajo) de él
DIV_NIVEL_LLEGADA_VELAS = 3         # 3 velas antes el cierre estaba claramente del otro lado (llega al nivel)
DIV_NIVEL_MIN_IND = 3               # Indicadores en contra del movimiento (y ninguno a favor)
DIV_NIVEL_CONFLUENCIA_ATR = 0.30    # Otro nivel a menos de 0.30 ATR = confluencia de niveles
DIV_NIVEL_MIN_FUERZA = 1            # 0 = mostrar también "base"; 1 = solo "media" y "fuerte"; 2 = solo "fuerte"
CONFLUENCIA_EMA_PERIODO = 9                  # Velas de la EMA de la Confluencia (columna "Confluencia (EMA)" y gráfico de la pestaña 4)
DESAC_AL_BAJAR_UMBRAL = False                # Si True, al bajar |Confluencia| del umbral pasa directo a DESACELERANDO
DESAC_UMBRAL_BAJAR = 7.0                     # Nivel de Confluencia por debajo del cual pasa a DESACELERANDO (2.0 a 9.5)
CONFIRMACION_SENALES_ACTIVA = False          # Casilla general del bloque "Confirmación de señales"
CONFIRMACION_ENTRADA_ACTIVA = False          # Si True, solo pasa a COMPRA/VENTA tras N velas cerradas seguidas con señal
CONFIRMACION_ENTRADA_VELAS = 2               # N velas para confirmar la entrada (2 a 5)
CONFIRMACION_QUIEBRE_ACTIVA = False          # Si True, el cruce EMA9/21 o giro de SuperTrend debe mantenerse N velas para ir a NEUTRAL
CONFIRMACION_QUIEBRE_VELAS = 2               # N velas para confirmar el quiebre (2 a 5)
HISTERESIS_ACTIVA = False                    # Sin DESACELERANDO: mantener COMPRA/VENTA mientras la Confluencia a favor >= umbral
HISTERESIS_UMBRAL_MANTENER = 4.0             # Nivel de Confluencia para mantener la señal (1.0 a 9.5; nunca mayor que el de entrada)
ETIQUETA_NEUTRAL_LATERAL = False             # Si True, muestra "ESPERAR / NEUTRAL (LATERAL)" cuando el régimen es lateral
DESAC_SALIDA_PERSONALIZADA_ACTIVA = False    # Extensión opcional: cierra DESACELERANDO por Confluencia y/o % Impulso
DESAC_SALIDA_POR_CONFLUENCIA = True          # Condición 1: cierra si |Confluencia| a favor <= umbral
DESAC_UMBRAL_CONFLUENCIA_SALIDA = 2.0        # Nivel de Confluencia a favor para cerrar DESACELERANDO (0.0 a 10.0)
DESAC_SALIDA_POR_IMPULSO = True              # Condición 2: cierra si Impulso restante (%) <= umbral
DESAC_UMBRAL_IMPULSO_SALIDA = 20.0           # Porcentaje de impulso restante para cerrar DESACELERANDO (0 a 100%)
NTFY_ALERTAR_DESACELERACION = True           # Enviar alertas ntfy de desaceleración y quiebre brusco
