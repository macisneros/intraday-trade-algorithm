import numpy as np
import pandas as pd
import streamlit as st
import config
from advisor.calibracion_probabilidad import (
    CalibradorProbabilidad,
    formatear_etiqueta_r,
    formatear_metodo_sl_corto,
    resolver_config_r_calibracion,
)
from positions_manager import PositionManager
from sl_live_sync import (
    es_veredicto_accionable,
    obtener_parametros_sl_activos,
    recalcular_fila_ejecucion,
)
from ui.sidebar_helpers import (
    expander_persistente,
    filtrar_df_por_ticker,
    filtrar_heatmaps_conjuntos_por_estados,
    normalizar_subconjuntos_hm,
    ordenar_heatmaps_por_metricas,
    paginar_tabla,
    radio_persistente,
    render_barra_filtros_mapas_calor,
)
from ui.charts_view import IntradayChartsView
from ui.sidebar_general import render_aviso_sin_vistas
from ui.table_controls import (
    aplicar_orden_tabla,
    contenedor_sin_orden_cabecera,
    evaluar_filtros_tabla,
    render_controles_tabla,
)
from ui.ticker_cache import (
    render_barra_guardar_cache_tabla,
    precargar_campo_cache,
    render_boton_cargar_cache,
)
from ui.tab_posiciones_view import (
    extraer_plan_ticker_desde_tablero,
    render_campo_tamano_posicion,
)


_TAB_DECISION_REV = 4

AYUDA_COLUMNAS_TABLA: dict[str, str] = {
    "Ticker": "Símbolo bursátil del activo analizado en tu Radar.",
    "Sesion": "Fecha de la última sesión intradía evaluada (hora de Nueva York).",
    "Marco": "Marco temporal de las velas con el que se calcularon estos valores (ej. 5m, 15m, 1h, 1D).",
    "Hora_NY": "Hora de la última vela evaluada en huso horario de Nueva York (ET).",
    "Precio": "Último precio de cierre disponible en el marco activo (en dólares).",
    "Volumen": "Volumen de acciones negociadas en la última vela del marco activo.",
    "Var_Dia_%": (
        "Variación porcentual acumulada desde la apertura regular (09:30 NY) hasta el precio actual:\n"
        "- **Positivo (+)**: sube en el día · **Negativo (-)**: cae en el día."
    ),
    "RVOL": (
        "Volumen relativo frente a su promedio en la misma franja:\n"
        "- **< 1.0x**: poco volumen / baja participación; movimientos más propensos a fallar.\n"
        "- **1.0x a 1.5x**: actividad normal a saludable.\n"
        "- **≥ 1.5x**: entrada fuerte de volumen institucional (ideal para confirmar rupturas)."
    ),
    "RVOL_Apertura": (
        "Volumen relativo promedio durante los primeros 15 minutos de sesión (09:30–09:44 NY):\n"
        "- **< 1.0x**: apertura floja.\n"
        "- **1.0x a 1.5x**: interés normal.\n"
        "- **≥ 1.5x**: fuerte actividad institucional desde el arranque."
    ),
    "RVOL_Actual": (
        "Volumen relativo de la vela más reciente frente al promedio histórico en esa misma franja:\n"
        "- Permite ver si el flujo institucional sigue activo ahora o ya se secó."
    ),
    "Rango_ORB_%": (
        "Amplitud porcentual del rango de apertura (primeros 15 min: 09:30–09:44 NY):\n"
        "- **< 0.50%**: apertura estrecha / poca energía.\n"
        "- **0.50% a 2.50%**: rango sano para buscar rupturas.\n"
        "- **Muy alto**: gran volatilidad inicial; exige un stop más holgado."
    ),
    "Score_Actividad": (
        "Puntaje compuesto de actividad intradía: `RVOL_Apertura × (1 + Rango_ORB_%)`.\n"
        "- Ordena arriba los activos que combinan mayor volumen de apertura con mayor expansión de precio."
    ),
    "Regimen": (
        "Cómo se está moviendo el mercado ahora:\n"
        "- **TENDENCIA**: movimiento limpio y con dirección clara. Ideal para operar a favor.\n"
        "- **TRANSICIÓN**: el precio está definiendo si arranca tendencia o se frena; conviene ser selectivo.\n"
        "- **LATERAL**: mercado en rango sin dirección clara (más señales falsas; mejor esperar ruptura o Squeeze).\n\n"
        "La flecha indica hacia dónde va el precio según el ADX (**↑** +DI > −DI, **↓** −DI > +DI). "
        "LATERAL se marca en naranja como aviso."
    ),
    "Divergencia": (
        "Dos tipos de aviso (si coinciden, primero el de nivel):\n\n"
        "**A) En nivel (5m)** — el precio llega a una **resistencia** (máx. de ayer, ORB High, VWAP+2σ, máximo "
        "de la sesión) con **≥ 3 indicadores bajistas** y ninguno alcista → *Posible Giro ↓ en $nivel*; o a un "
        "**soporte** (mín. de ayer, ORB Low, VWAP−2σ, mínimo de la sesión) con **≥ 3 indicadores alcistas** → "
        "*Posible Giro ↑*. Fuerza: **media** = otro nivel a ≤ 0.3 ATR (confluencia) o SPY con ≥ 3 indicadores en "
        "el mismo sentido; **fuerte** = ambas. Validación 5m: media 58% · fuerte 69% de rebote de 1 ATR antes "
        "de 1 ATR en contra (sin confluencia ni SPY no hubo ventaja y no se muestra).\n\n"
        "**B) Por agotamiento** — muchos votos de un lado pero velas de **cuerpo pequeño**, sin empuje.\n"
        "1. **Activación**: una vela con al menos **2 estrategias y 2 indicadores** del mismo lado.\n"
        "2. Desde la vela siguiente se mide el **tamaño del cuerpo** de las velas.\n"
        "3. Con 3 velas medidas: si los votos siguen de ese lado (neto medio ≥ 4) y el cuerpo medio "
        "es ≤ 0.30 ATR, se marca el giro.\n\n"
        "- **Posible Giro ↓ en $X**: activado alcista con velas pequeñas → posible giro a la baja. "
        "**$X** es el máximo de esas velas sin empuje: el techo donde el precio se atascó.\n"
        "- **Posible Giro ↑ en $X**: activado bajista con velas pequeñas → posible giro al alza. "
        "**$X** es el mínimo de esas velas: el piso donde el precio se atascó.\n"
        "- **-**: sin agotamiento.\n\n"
        "Entre paréntesis: neto medio de votos (−10 a +10) y cuerpo medio en ATR de las velas medidas. "
        "Umbrales ajustables en config.py (DIVERGENCIA_*). "
        "Es solo informativo: no cambia Confluencia, Sesgo ni Veredicto."
    ),
    "Setup": (
        "Patrón de entrada que detecta el motor:\n"
        "- **PULLBACK**: retroceso sano hacia soporte/resistencia (EMA/VWAP) para entrar a mejor precio.\n"
        "- **SQUEEZE**: compresión de volatilidad lista para disparar un movimiento fuerte.\n"
        "- **RUPTURA**: quiebre del rango inicial (ORB) con intención direccional.\n"
        "- **DIRECCIONAL**: las estrategias tienen sesgo hacia un lado, pero sin patrón de entrada concreto.\n"
        "- **-**: sin patrón claro en este momento.\n\n"
        "La flecha indica hacia dónde apunta el patrón (**↑** alcista, **↓** bajista) según las 6 estrategias. "
        "Puede no coincidir con el signo de la **Confluencia**, que además suma indicadores y flujo institucional."
    ),
    "VWAP": (
        "Precio promedio ponderado por volumen de la sesión (en Swing usa Ref. Vol 20):\n"
        "- Precio **sobre VWAP** = ventaja compradora · Precio **bajo VWAP** = ventaja vendedora."
    ),
    "ATR": (
        "Movimiento promedio por vela en dólares (ATR_14 Wilder en el marco activo):\n"
        "- Mide cuánta volatilidad tiene cada vela (ej. $0.57 por vela).\n"
        "- Sirve para dimensionar tu Stop Loss y evitar que el ruido normal te saque antes de tiempo."
    ),
    "Ext_ATR": (
        "Distancia del precio al VWAP en múltiplos de ATR (en Swing usa Ref. Vol 20):\n"
        "- **+** precio por encima del VWAP · **-** precio por debajo.\n"
        "- **0.0 a ±1.0 ATR**: zona saludable, cerca del valor justo (mejor relación riesgo/beneficio).\n"
        "- **±1.0 a ±2.0 ATR**: movimiento avanzado; evita perseguir si no hay pausa.\n"
        "- **> ±2.0 ATR**: muy extendido; alto riesgo de retroceso (espera pullback)."
    ),
    "Espacio": (
        "Camino libre en múltiplos de **R** antes del próximo soporte/resistencia clave:\n"
        "- **Libre**: recorrido despejado hasta tu objetivo **+R**.\n"
        "- **X.XR (...) / Cerca: X.XR (...)**: distancia en **R** al obstáculo más cercano.\n"
        "- Con **Gestión de Riesgo** activa: **1R** = tu Stop Loss y **+R** = tu Ratio R:R.\n"
        "- Sin Gestión de Riesgo: **1R** = método configurado y **+R** = Objetivo (+R) de **5️⃣ Señales y Calibración**."
    ),
    "Impulso": (
        "Fuerza actual de la tendencia:\n"
        "- **Acelerando**: movimiento con fuerza plena.\n"
        "- **X% · Estable / Enfriando**: tendencia vigente, pero bajando algo de ritmo.\n"
        "- **X% · Frenando (...)**: señales de agotamiento (SQZ↓, EMA9↓, Precio↓); ideal para proteger ganancias o esperar. Si incluye **Estructura rota** (el precio rompió el último mínimo más alto / máximo más bajo), el frenazo es más fiable.\n"
        "- **Quiebre brusco**: la señal se cortó de golpe y pasó a neutral (- = sin tendencia activa)."
    ),
    "EMA_9": (
        "Media móvil exponencial rápida de 9 periodos:\n"
        "- Mide el ritmo inmediato y suele actuar como soporte/resistencia dinámica en tendencias fuertes."
    ),
    "EMA_21": (
        "Media móvil exponencial intermedia de 21 periodos:\n"
        "- Referencia de tendencia de corto plazo; **EMA 9 > EMA 21** favorece sesgo alcista y viceversa."
    ),
    "SuperTrend": (
        "Indicador de tendencia basado en volatilidad (ATR):\n"
        "- **ALCISTA**: precio por encima de la banda de soporte dinámica.\n"
        "- **BAJISTA**: precio por debajo de la banda de resistencia dinámica."
    ),
    "BB_%B": (
        "Posición del precio dentro de las Bandas de Bollinger:\n"
        "- **0.00**: banda inferior · **0.50**: media central · **1.00**: banda superior.\n"
        "- **> 1.00** o **< 0.00**: ruptura o extensión fuera de las bandas."
    ),
    "RSI_Val": (
        "Índice de Fuerza Relativa (0 a 100):\n"
        "- **> 70**: sobrecompra · **50**: equilibrio · **< 30**: sobreventa.\n"
        "- En tendencias sanas suele sostenerse sobre 50 (alcista) o bajo 50 (bajista)."
    ),
    "ADX_Val": (
        "Fuerza de la tendencia (sin importar si sube o baja):\n"
        "- **< 20**: mercado débil o lateral.\n"
        "- **20 a 25**: tendencia en formación.\n"
        "- **> 25**: tendencia clara y consolidada."
    ),
    "Plus_DI": (
        "Fuerza direccional alcista (+DI):\n"
        "- Cuando **+DI > -DI** dominan los compradores; cuanto más separados estén, más limpia es la dirección."
    ),
    "Minus_DI": (
        "Fuerza direccional bajista (-DI):\n"
        "- Cuando **-DI > +DI** dominan los vendedores; cuanto más separados estén, más firme es la presión bajista."
    ),
    "CHOP_14": (
        "Choppiness Index de 14 periodos (mide si el mercado está lateral o en tendencia):\n"
        "- **> 61.8**: mercado muy lateral / ruidoso (chop).\n"
        "- **38.2 a 61.8**: zona de transición.\n"
        "- **< 38.2**: tendencia direccional fuerte."
    ),
    "ER_10": (
        "Efficiency Ratio de Kaufman (0.00 a 1.00): mide qué tan directo es el movimiento:\n"
        "- **Cercano a 0.00**: precio zigzagueando con ruido.\n"
        "- **> 0.40–0.50**: avance limpio y eficiente en una sola dirección."
    ),
    "Cierre_Vela_%": (
        "Dónde cerró la última vela dentro de su propio rango Mín–Máx (0% a 100%):\n"
        "- **Cercano a 100%**: cierre fuerte en máximos (presión compradora).\n"
        "- **Cercano a 0%**: cierre débil en mínimos (presión vendedora).\n"
        "- **~50%**: indecisión o mechas largas."
    ),
    "CMF_Val": (
        "Chaikin Money Flow (-1.00 a +1.00): mide acumulación o distribución con volumen:\n"
        "- **> 0**: entrada neta de dinero (acumulación).\n"
        "- **< 0**: salida neta de dinero (distribución)."
    ),
    "Alpha_%": (
        "Fuerza relativa (%) del activo frente al índice SPY en el periodo evaluado:\n"
        "- **Positivo (+)**: el activo rinde mejor que el mercado.\n"
        "- **Negativo (-)**: el activo está más débil que el mercado."
    ),
    "Est_Neto": (
        "Voto neto de las 6 estrategias (ORB, VWAP, SuperTrend, Squeeze, Volumen, Pullback) y su peso relativo:\n"
        "- **Positivo**: mayoría alcista · **Negativo**: mayoría bajista · **0**: empate o sin señal."
    ),
    "Ind_Neto": (
        "Voto neto de los indicadores técnicos (tendencia, momentum y volatilidad) y su aporte al puntaje:\n"
        "- **Positivo**: sesgo alcista · **Negativo**: sesgo bajista · **0**: equilibrio."
    ),
    "Flujo_Inst": (
        "Voto neto de flujo institucional (CMF + fuerza relativa Alpha vs SPY) y su peso en el puntaje:\n"
        "- **Positivo**: entrada de dinero / fortaleza relativa · **Negativo**: salida de dinero / debilidad."
    ),
    "Sesgo": (
        "Variación % total aplicada al puntaje base por los moduladores activos:\n"
        "- Combina MTF × Contexto Macro × Estructura (Régimen/Setup) × Entrada (RVOL/Extensión+Espacio).\n"
        "- **Positivo (+)**: refuerza la señal · **Negativo (-)**: la reduce por precaución."
    ),
    "MTF_Corto": (
        "Consenso en marcos temporales cortos (5m, 15m, 1h):\n"
        "- Ej. **3/3 LONG** o **3/3 SHORT**: alineación total intradía.\n"
        "- **MIXTO**: marcos en conflicto; conviene mayor cautela."
    ),
    "MTF_Largo": (
        "Consenso en marcos temporales mayores (4h, 1D, 1W):\n"
        "- Indica la tendencia de fondo del activo; operar a favor suele dar recorridos más limpios."
    ),
    "Contexto": (
        "Multiplicador de Contexto Macro y Eventos aplicado al puntaje:\n"
        "- **1.00**: entorno normal sin ajuste.\n"
        "- **> 1.00**: macro a favor de la dirección.\n"
        "- **< 1.00**: precaución por macro en contra, evento cercano o noticia activa."
    ),
    "Acciones": (
        "Cantidad sugerida de acciones según tu capital, % de riesgo por operación y distancia al Stop Loss "
        "(respetando el tope de exposición y capital libre)."
    ),
    "Inversion_$": "Capital total estimado que requiere la posición sugerida (Acciones × Precio actual).",
    "R": (
        "1R: distancia en dólares por acción entre el precio de entrada y el Stop Loss, según el método de "
        "💼 Gestión de Riesgo. Es la unidad de riesgo: el TP está a R × tu ratio R:R y Riesgo $ = Acciones × R."
    ),
    "SL": "Nivel sugerido de Stop Loss según el método configurado en 💼 Gestión de Riesgo (ATR, estructura o % fijo).",
    "TP": "Nivel objetivo de Take Profit calculado con tu Ratio Riesgo/Beneficio (R:R) a partir del precio actual y el SL.",
    "Riesgo_$": "Pérdida máxima estimada en dólares si se ejecuta el Stop Loss con las acciones sugeridas.",
    "Confluencia": (
        "Puntaje neto final combinando estrategias, indicadores, flujo institucional y moduladores:\n"
        "- **Positivo**: sesgo alcista · **Negativo**: sesgo bajista · **Mayor magnitud**: mayor convicción."
    ),
    "Confluencia_EMA": (
        "Confluencia suavizada: media móvil exponencial (EMA) de la Confluencia de las últimas velas del marco. "
        "Filtra los saltos de una vela a otra para ver la tendencia de la convicción.\n"
        "- Es más chata que la Confluencia, así que rara vez llega al umbral del veredicto.\n"
        "- Es solo informativa: el Veredicto sigue usando la Confluencia sin suavizar.\n"
        "- Se calcula aunque la detección de desaceleración (Impulso) esté apagada."
    ),
    "Prob_1R": (
        "Probabilidad histórica de que la operación gane al menos lo mismo que arriesgas (relación 1:1, es decir +1R) "
        "antes de tocar tu Stop Loss (-1R), estimada según tu nivel de |Confluencia|:\n"
        "- **1R** = distancia de riesgo entre tu entrada y tu Stop Loss (ej. si arriesgas $100, +1R = ganar $100).\n"
        "- Se activa al calibrar en **5️⃣ Señales y Calibración → Calibrar con velas actuales** (o al acumular ≥ 20 señales evaluadas)."
    ),
    "Veredicto": (
        "Decisión final combinando confluencia y filtros:\n"
        "- **COMPRA / VENTA**: confluencia suficiente y filtros en orden a favor de esa dirección.\n"
        "- **COMPRA DESACELERANDO / VENTA DESACELERANDO**: la tendencia sigue viva, pero perdiendo fuerza; mejor gestionar/proteger que entrar tarde.\n"
        "- **ESPERAR / NEUTRAL** (o bloqueos como EXTENDIDO, LATERAL, CERCA, RECHAZO): no hay ventaja clara o un filtro recomienda esperar mejor punto. "
        "**ESPERAR / NEUTRAL (LATERAL)** indica que no hay señal porque el mercado va de lado (opcional)."
    ),
}


class TabDecisionView:
    """Renderiza Favoritos, mapas de calor y cuadro de ejecución y sizing."""

    @staticmethod
    def _estilizar_veredicto(val: str) -> str:
        txt = str(val).strip().upper()
        if txt == "COMPRA":
            return "background-color: #00c853; color: #000000; font-weight: 800;"
        if txt == "COMPRA DESACELERANDO":
            return "background-color: #f9a825; color: #000000; font-weight: 800;"
        if txt == "VENTA":
            return "background-color: #ff1744; color: #ffffff; font-weight: 800;"
        if txt == "VENTA DESACELERANDO":
            return "background-color: #ef6c00; color: #ffffff; font-weight: 800;"
        if txt == "ESPERAR / NEUTRAL (LATERAL)":
            # Neutral por mercado sin dirección: gris azulado, distinto de los bloqueos naranjas.
            return "background-color: #3b4060; color: #dfe4ff; font-weight: 600;"
        if any(k in txt for k in ("EXTENDIDO", "LATERAL", "RECHAZO", "CERCA", "SIN CAPITAL")):
            return "background-color: #f39c12; color: #000000; font-weight: 700;"
        return "background-color: #2f3542; color: #ced6e0; font-weight: 500;"

    @staticmethod
    def _estilizar_divergencia(val: str) -> str:
        txt = str(val)
        if "Giro" in txt:
            return "color: #c084fc; font-weight: 700;"
        return ""

    @staticmethod
    def _estilizar_regimen(val: str) -> str:
        txt = str(val).strip().upper()
        if "LATERAL" in txt or "CHOP" in txt:
            return "color: #f39c12; font-weight: 700;"
        return ""

    _COL_ESTRATEGIA_SETUP = {"PULLBACK": "E6_PB", "SQUEEZE": "E4_SQZ", "RUPTURA": "E1_ORB"}

    @classmethod
    def etiqueta_setup(cls, fila: pd.Series) -> str:
        """Texto del Setup para mostrar: TENDENCIA se muestra como DIRECCIONAL y se añade
        ↑/↓ según hacia dónde apunta el patrón (suma de estrategias). Solo es presentación:
        el valor interno del Cuadro sigue siendo el mismo."""
        setup = str(fila.get("Setup", "-") or "-").strip().upper()
        if setup in ("", "-", "NAN", "NONE"):
            return "-"
        nombre = "DIRECCIONAL" if setup == "TENDENCIA" else setup
        signo = 0.0
        try:
            signo = float(fila.get("Est_Neto", 0) or 0)
        except (TypeError, ValueError):
            signo = 0.0
        if signo == 0.0:
            # Suma neutra: la dirección es la del propio patrón.
            voto = str(fila.get(cls._COL_ESTRATEGIA_SETUP.get(setup, ""), "") or "").upper()
            signo = 1.0 if voto == "LONG" else (-1.0 if voto == "SHORT" else 0.0)
        if signo > 0:
            return f"{nombre} ↑"
        if signo < 0:
            return f"{nombre} ↓"
        return nombre

    @staticmethod
    def etiqueta_regimen(fila: pd.Series) -> str:
        """Régimen para mostrar: TENDENCIA / TRANSICIÓN llevan ↑/↓ según +DI vs −DI del ADX
        (hacia dónde va el precio). LATERAL no lleva flecha. Solo presentación."""
        reg = str(fila.get("Regimen", "") or "").strip()
        if not reg or reg.upper().startswith("LATERAL"):
            return reg
        try:
            d = float(fila.get("Dir_Tendencia", 0) or 0)
        except (TypeError, ValueError):
            d = 0.0
        if d > 0:
            return f"{reg} ↑"
        if d < 0:
            return f"{reg} ↓"
        return reg

    @staticmethod
    def _estilizar_espacio(
        val: str,
        umbral_pct: float = 50.0,
        umbral_atr: float = 1.5,
    ) -> str:
        txt = str(val).strip()
        if txt == "Libre":
            return "color: #00c853; font-weight: 600;"
        if txt.startswith("Cerca:"):
            return "color: #f39c12; font-weight: 700;"
        if " ATR (" in txt:
            try:
                parte = txt.split(" ATR (", 1)[0].replace("Cerca:", "").strip()
                if float(parte) < umbral_atr:
                    return "color: #f39c12; font-weight: 700;"
            except (TypeError, ValueError):
                pass
        if "Choca al " in txt and "%" in txt:
            try:
                parte = txt.split("Choca al ", 1)[1].split("%", 1)[0].strip()
                if float(parte) < umbral_pct:
                    return "color: #f39c12; font-weight: 700;"
            except (TypeError, ValueError):
                pass
        return ""

    @staticmethod
    def _estilizar_macro_mult(val) -> str:
        if pd.isna(val):
            return ""
        try:
            num = float(val)
        except (TypeError, ValueError):
            return ""
        if num > 1.00:
            return "color: #2e7d32; font-weight: 700;"
        if num < 1.00:
            return "color: #c62828; font-weight: 700;"
        return ""

    @staticmethod
    def formatear_prob_exito(modelo_calibracion: dict | None, score) -> str:
        """Devuelve la probabilidad calibrada o un estado claro cuando aún no hay muestra suficiente."""
        if isinstance(modelo_calibracion, dict) and modelo_calibracion.get("suficiente"):
            pred = CalibradorProbabilidad.predecir_probabilidad(modelo_calibracion, score)
            if pred.get("prob_pct") is not None:
                ev_r = TabDecisionView.calcular_expectativa_r(
                    float(pred["prob_pct"]), modelo_calibracion.get("objetivo_r", 1.0)
                )
                return f"{pred['etiqueta']} · EV {ev_r:+.2f}R"
            return "⚪ Sin datos"
        if isinstance(modelo_calibracion, dict):
            n_tot = int(modelo_calibracion.get("n_total", 0) or 0)
            min_m = int(modelo_calibracion.get("min_muestras", 20) or 20)
            if n_tot > 0 or modelo_calibracion.get("activo"):
                return f"⏳ Muestra baja ({n_tot}/{min_m})"
        return "⚪ Sin calibrar"

    @staticmethod
    def calcular_equilibrio_pct(objetivo_r) -> float:
        """% de acierto mínimo para no perder dinero con objetivo +R y pérdida -1R: 1 / (1 + R)."""
        try:
            r_val = max(0.01, float(objetivo_r))
        except (TypeError, ValueError):
            r_val = 1.0
        return 100.0 / (1.0 + r_val)

    @staticmethod
    def calcular_expectativa_r(prob_pct: float, objetivo_r) -> float:
        """Expectativa por operación en R: p × R − (1 − p) (sin comisiones ni deslizamiento)."""
        try:
            r_val = max(0.01, float(objetivo_r))
        except (TypeError, ValueError):
            r_val = 1.0
        p = max(0.0, min(1.0, float(prob_pct) / 100.0))
        return p * r_val - (1.0 - p)

    @staticmethod
    def _estilizar_prob_exito(val) -> str:
        txt = str(val or "").strip()
        if txt.startswith("⚪"):
            return "color: #90a4ae;"
        if txt.startswith("⏳"):
            return "color: #ffd54f; font-weight: 600;"
        if "EV " in txt:
            # Colorear por expectativa en R (lo que de verdad indica si la estrategia gana).
            try:
                ev = float(txt.rsplit("EV ", 1)[1].replace("R", "").strip())
            except (TypeError, ValueError, IndexError):
                ev = None
            if ev is not None:
                if ev >= 0.50:
                    return "background-color: rgba(0, 230, 118, 0.16); color: #00e676; font-weight: 800;"
                if ev >= 0.10:
                    return "color: #69f0ae; font-weight: 700;"
                if ev > -0.10:
                    return "color: #cfd8dc; font-weight: 600;"
                if ev > -0.50:
                    return "color: #ffa726; font-weight: 700;"
                return "background-color: rgba(255, 82, 82, 0.16); color: #ff5252; font-weight: 800;"
        try:
            pct = float(txt.split("%", 1)[0].strip())
        except (TypeError, ValueError):
            return ""
        if pct >= 80.0:
            return "background-color: rgba(0, 230, 118, 0.16); color: #00e676; font-weight: 800;"
        if pct >= 60.0:
            return "color: #69f0ae; font-weight: 700;"
        if pct >= 45.0:
            return "color: #cfd8dc; font-weight: 600;"
        if pct >= 25.0:
            return "color: #ffa726; font-weight: 700;"
        return "background-color: rgba(255, 82, 82, 0.16); color: #ff5252; font-weight: 800;"

    @staticmethod
    def _obtener_columnas_visibles(vistas: dict) -> list[str]:
        cols: list[str] = []
        if vistas.get("ticker", True):
            cols.append("Ticker")
        if vistas.get("metricas", True):
            cols.extend(["Est_Neto", "Ind_Neto", "Flujo_Inst", "Sesgo"])
        if vistas.get("mtf", True):
            cols.extend(["MTF_Corto", "MTF_Largo"])
        if vistas.get("contexto", True):
            cols.append("Contexto")
        if vistas.get("volumen", True):
            cols.extend(["RVOL", "Rango_ORB_%", "ATR"])
        if vistas.get("estructura", True):
            cols.extend(
                ["Regimen", "Setup", "Divergencia", "Ext_ATR", "Espacio", "Objetivo_R", "Metodo_R", "Impulso"]
            )
        if vistas.get("gestion_riesgo", True):
            cols.extend(["Acciones", "Inversion_$", "R", "SL", "TP", "Riesgo_$"])
        if vistas.get("veredicto", True):
            cols.extend(["Confluencia", "Confluencia_EMA", "Prob_1R", "Veredicto"])
        return cols

    # Columnas para decidir, en este orden, justo después del Ticker (el contexto queda a la derecha).
    _COLUMNAS_DECISION_PRIMERO = (
        "Veredicto", "Prob_1R", "Confluencia", "Confluencia_EMA",
        "R", "Riesgo_$", "Inversion_$", "Acciones", "SL", "TP",
    )

    @classmethod
    def _priorizar_columnas_decision(cls, cols: list[str]) -> list[str]:
        """Reordena para ver primero lo que hace falta para decidir sin desplazarse a la derecha."""
        primero = [c for c in ("Ticker",) + cls._COLUMNAS_DECISION_PRIMERO if c in cols]
        return primero + [c for c in cols if c not in primero]

    def _render_tabla_estilizada(
        self,
        df: pd.DataFrame,
        columnas_visibles: list[str],
        config_num: dict,
        umbral_espacio_pct: float = 50.0,
        umbral_espacio_atr: float = 1.5,
        sin_limite_altura: bool = False,
        key: str | None = None,
    ):
        cols_presentes = [c for c in columnas_visibles if c in df.columns]
        df_filtrado = df[cols_presentes].copy()
        estilo = df_filtrado.style
        if "Contexto" in df_filtrado.columns:
            estilo = estilo.map(self._estilizar_macro_mult, subset=["Contexto"])
        if "Regimen" in df_filtrado.columns:
            estilo = estilo.map(self._estilizar_regimen, subset=["Regimen"])
        if "Divergencia" in df_filtrado.columns:
            estilo = estilo.map(self._estilizar_divergencia, subset=["Divergencia"])
        if "Espacio" in df_filtrado.columns:
            estilo = estilo.map(
                lambda v: self._estilizar_espacio(
                    v, umbral_espacio_pct, umbral_espacio_atr
                ),
                subset=["Espacio"],
            )
        if "Prob_1R" in df_filtrado.columns:
            estilo = estilo.map(self._estilizar_prob_exito, subset=["Prob_1R"])
        if "Veredicto" in df_filtrado.columns:
            estilo = estilo.map(self._estilizar_veredicto, subset=["Veredicto"])

        kw_extra: dict = {}
        if sin_limite_altura:
            kw_extra["height"] = "content"
        if key:
            with contenedor_sin_orden_cabecera(key):
                st.dataframe(
                    estilo,
                    column_config=config_num,
                    width="stretch",
                    hide_index=True,
                    **kw_extra,
                )
        else:
            st.dataframe(
                estilo,
                column_config=config_num,
                width="stretch",
                hide_index=True,
                **kw_extra,
            )

    def render(
        self,
        params: dict,
        datos_mtf: dict,
        cuadro_ind: pd.DataFrame,
        cuadro_est: pd.DataFrame,
        posiciones_abiertas: list[dict] | None = None,
        datos_mtf_raw: dict | None = None,
        modelo_calibracion: dict | None = None,
        limite_diario: dict | None = None,
    ):
        marco_activo = params["marco"]
        cols_base = [
            "Ticker",
            "Est_Neto",
            "Ind_Neto",
            "Flujo_Inst",
            "MTF_Corto",
            "MTF_Largo",
            "RVOL",
            "Rango_ORB_%",
            "Score_Total",
            "Acciones",
            "SL",
            "TP",
        ]
        if "ATR" in cuadro_est.columns:
            cols_base.insert(8, "ATR")
        if "Ext_ATR" in cuadro_est.columns:
            cols_base.append("Ext_ATR")
        if "Regimen" in cuadro_est.columns:
            cols_base.append("Regimen")
        if "Setup" in cuadro_est.columns:
            cols_base.append("Setup")
        if "Divergencia" in cuadro_est.columns:
            cols_base.append("Divergencia")
        if "Espacio" in cuadro_est.columns:
            cols_base.append("Espacio")
        if "Confluencia_EMA" in cuadro_est.columns:
            cols_base.append("Confluencia_EMA")

        df_ejecucion = cuadro_est[cols_base].copy()
        if "Setup" in df_ejecucion.columns:
            df_ejecucion["Setup"] = cuadro_est.apply(self.etiqueta_setup, axis=1)
        if "Regimen" in df_ejecucion.columns:
            df_ejecucion["Regimen"] = cuadro_est.apply(self.etiqueta_regimen, axis=1)
        for col_mixta in ("Acciones", "SL", "TP"):
            if col_mixta in df_ejecucion.columns:
                df_ejecucion[col_mixta] = df_ejecucion[col_mixta].astype(object)

        riesgos_reales: dict = {}
        inversiones_reales: dict = {}
        r_reales: dict = {}
        veredictos_finales: dict = {}
        gestion_riesgo_activa = bool(params.get("gestion_riesgo_activa", True))
        modo_replay_t1 = bool(params.get("modo_replay", False))
        replay_ficticias_t1 = bool(
            modo_replay_t1 and params.get("replay_operaciones_ficticias", False)
        )
        replay_ts_iso_t1 = str(params.get("replay_ts_iso", "") or "").strip() or None
        sl_cfg_vivo = obtener_parametros_sl_activos(params)
        permitir_frac = bool(sl_cfg_vivo.get("permitir_fraccionadas", False))
        cap_info_tab1 = (
            PositionManager.calcular_capital_disponible(
                posiciones_abiertas,
                capital_cuenta=float(sl_cfg_vivo.get("capital", params.get("capital", 25000.0))),
                solo_ficticias=replay_ficticias_t1,
            )
            if (gestion_riesgo_activa and posiciones_abiertas is not None)
            else None
        )
        capital_disponible_tab1 = (
            float(cap_info_tab1["capital_disponible"])
            if isinstance(cap_info_tab1, dict)
            else None
        )

        for idx_fila, fila_est in cuadro_est.iterrows():
            tk_fila = str(fila_est.get("Ticker", "")).strip().upper()
            ver_fila = str(fila_est.get("Veredicto", "NEUTRAL")).strip()
            veredictos_finales[idx_fila] = ver_fila
            if not gestion_riesgo_activa or not es_veredicto_accionable(ver_fila):
                df_ejecucion.at[idx_fila, "Acciones"] = "-"
                df_ejecucion.at[idx_fila, "SL"] = "-"
                df_ejecucion.at[idx_fila, "TP"] = "-"
                inversiones_reales[idx_fila] = "-"
                riesgos_reales[idx_fila] = "-"
                continue

            df_m_fila = (
                datos_mtf.get(tk_fila, {}).get(marco_activo)
                if isinstance(datos_mtf, dict)
                else None
            )
            precio_fila = 0.0
            atr_fila = 0.0
            if isinstance(df_m_fila, pd.DataFrame) and not df_m_fila.empty:
                if "Close" in df_m_fila.columns:
                    s_close = pd.to_numeric(df_m_fila["Close"], errors="coerce").dropna()
                    if not s_close.empty:
                        precio_fila = float(s_close.iloc[-1])
                for col_atr in ("ATR", "ATR_14"):
                    if col_atr in df_m_fila.columns:
                        s_atr = pd.to_numeric(df_m_fila[col_atr], errors="coerce").dropna()
                        if not s_atr.empty and float(s_atr.iloc[-1]) > 0.0:
                            atr_fila = float(s_atr.iloc[-1])
                            break

            orb_h_fila, orb_l_fila = None, None
            df_5m_fila = (
                datos_mtf.get(tk_fila, {}).get("5m")
                if isinstance(datos_mtf, dict)
                else None
            )
            if isinstance(df_5m_fila, pd.DataFrame) and not df_5m_fila.empty:
                try:
                    fechas_5m = (
                        df_5m_fila["Fecha"]
                        if "Fecha" in df_5m_fila.columns
                        else pd.Series(df_5m_fila.index.date, index=df_5m_fila.index)
                    )
                    orb_df_f = df_5m_fila[
                        fechas_5m == fechas_5m.max()
                    ].between_time("09:30", "09:44")
                    if not orb_df_f.empty:
                        orb_h_fila = float(orb_df_f["High"].max())
                        orb_l_fila = float(orb_df_f["Low"].min())
                except Exception:
                    pass

            calc_vivo = recalcular_fila_ejecucion(
                precio=precio_fila,
                atr=atr_fila,
                veredicto=ver_fila,
                df_marco=df_m_fila,
                orb_high=orb_h_fila,
                orb_low=orb_l_fila,
                params=params,
                capital_disponible=capital_disponible_tab1,
            )
            if (
                calc_vivo["acciones"] is None
                or calc_vivo["sl"] is None
                or calc_vivo["tp"] is None
            ):
                df_ejecucion.at[idx_fila, "Acciones"] = "-"
                df_ejecucion.at[idx_fila, "SL"] = "-"
                df_ejecucion.at[idx_fila, "TP"] = "-"
                inversiones_reales[idx_fila] = "-"
                riesgos_reales[idx_fila] = "-"
                veredictos_finales[idx_fila] = (
                    f"{ver_fila} (SIN CAPITAL)"
                    if calc_vivo.get("sin_capital_disponible")
                    else "ESPERAR / NEUTRAL"
                )
                if (
                    params.get("espacio_solo_con_veredicto", False)
                    and "Espacio" in df_ejecucion.columns
                ):
                    df_ejecucion.at[idx_fila, "Espacio"] = "-"
            else:
                acc_val = calc_vivo["acciones"]
                df_ejecucion.at[idx_fila, "Acciones"] = (
                    float(acc_val) if permitir_frac else int(acc_val)
                )
                df_ejecucion.at[idx_fila, "SL"] = f"${float(calc_vivo['sl']):,.2f}"
                stop_dist_val = calc_vivo.get("stop_dist")
                r_reales[idx_fila] = (
                    f"${float(stop_dist_val):,.2f}"
                    if stop_dist_val is not None and float(stop_dist_val) > 0.0
                    else "-"
                )
                df_ejecucion.at[idx_fila, "TP"] = f"${float(calc_vivo['tp']):,.2f}"
                inv_val = calc_vivo.get("inversion_usd")
                inversiones_reales[idx_fila] = (
                    f"${float(inv_val):,.2f}" if inv_val is not None else "-"
                )
                riesgo_val = calc_vivo.get("riesgo_usd")
                riesgos_reales[idx_fila] = (
                    f"${float(riesgo_val):,.2f}"
                    if riesgo_val is not None
                    else f"${params['capital'] * params['riesgo_pct']:,.2f}"
                )

        pares_aporte = [
            ("Est_Neto", "Pct_Est", False),
            ("Ind_Neto", "Pct_Ind", False),
            ("Flujo_Inst", "Pct_Flujo", False),
        ]
        for col_val, col_pct, es_decimal in pares_aporte:
            pcts = (
                cuadro_est[col_pct]
                if col_pct in cuadro_est.columns
                else pd.Series(0.0, index=cuadro_est.index)
            )
            df_ejecucion[col_val] = [
                (
                    f"{float(val):.2f} ({float(pct):.1f}%)"
                    if es_decimal
                    else f"{int(round(float(val)))} ({float(pct):.1f}%)"
                )
                for val, pct in zip(df_ejecucion[col_val], pcts)
            ]

        idx_contexto = df_ejecucion.columns.get_loc("MTF_Corto")
        df_ejecucion.insert(idx_contexto, "Contexto", cuadro_est["Mult_Macro"].values)
        df_ejecucion = df_ejecucion.rename(columns={"Score_Total": "Confluencia"})

        for col in ("SL", "TP"):
            df_ejecucion[col] = df_ejecucion[col].apply(
                lambda v: (
                    "-"
                    if v == "-" or pd.isna(v)
                    else (f"${float(v):,.2f}" if not isinstance(v, str) else v)
                )
            )

        df_ejecucion["Inversion_$"] = [
            inversiones_reales.get(idx_fila, "-") for idx_fila in cuadro_est.index
        ]
        df_ejecucion["Riesgo_$"] = [
            riesgos_reales.get(idx_fila, "-") for idx_fila in cuadro_est.index
        ]
        df_ejecucion["R"] = [
            r_reales.get(idx_fila, "-") for idx_fila in cuadro_est.index
        ]
        def _fmt_acciones(v) -> str:
            if v == "-" or pd.isna(v):
                return "-"
            num = float(v)
            if permitir_frac:
                return f"{num:.2f}" if num >= 1.0 else f"{num:.4f}"
            return str(int(round(num)))

        df_ejecucion["Acciones"] = df_ejecucion["Acciones"].apply(_fmt_acciones)
        df_ejecucion["Veredicto"] = [
            veredictos_finales.get(idx_fila, "ESPERAR / NEUTRAL")
            for idx_fila in cuadro_est.index
        ]
        df_ejecucion["Sesgo"] = (
            cuadro_est["Sesgo"]
            if "Sesgo" in cuadro_est.columns
            else pd.Series("0.0%", index=cuadro_est.index)
        )
        df_ejecucion["Impulso"] = (
            cuadro_est["Impulso"]
            if "Impulso" in cuadro_est.columns
            else pd.Series("-", index=cuadro_est.index)
        )
        # Prob. Éxito según el activo y el signo de la Confluencia de cada fila (+ compras / − ventas)
        df_ejecucion["Prob_1R"] = [
            self.formatear_prob_exito(
                CalibradorProbabilidad.modelo_para_senal(modelo_calibracion, tk_p, ver_p, sc), sc
            )
            for tk_p, sc, ver_p in zip(
                df_ejecucion["Ticker"], df_ejecucion["Confluencia"], df_ejecucion["Veredicto"]
            )
        ]

        cfg_r_col = resolver_config_r_calibracion(params)
        etq_r_esp = cfg_r_col["etiqueta_r"]
        etq_r_col = (
            formatear_etiqueta_r(modelo_calibracion.get("objetivo_r"))
            if isinstance(modelo_calibracion, dict) and modelo_calibracion.get("objetivo_r") is not None
            else cfg_r_col["etiqueta_r"]
        )
        metodo_sl_col = (
            str(modelo_calibracion.get("metodo_sl"))
            if isinstance(modelo_calibracion, dict) and modelo_calibracion.get("metodo_sl")
            else cfg_r_col["metodo_sl"]
        )
        etq_metodo_col = formatear_metodo_sl_corto(metodo_sl_col)
        obj_r_col_num = (
            float(modelo_calibracion.get("objetivo_r"))
            if isinstance(modelo_calibracion, dict) and modelo_calibracion.get("objetivo_r") is not None
            else float(cfg_r_col.get("objetivo_r", 1.0) or 1.0)
        )
        equil_pct_col = self.calcular_equilibrio_pct(obj_r_col_num)
        lbl_prob_col = f"Prob. Éxito ({etq_r_col} · {etq_metodo_col} · Equil. {equil_pct_col:.1f}%)"
        lbl_espacio_col = f"Espacio ({etq_r_esp})"
        leyenda_prob_5 = (
            f"- **Equil. {equil_pct_col:.1f}%**: % de acierto mínimo para no perder con objetivo **{etq_r_col}** "
            f"y pérdida -1R (= 1 ÷ (1 + R)). Una probabilidad por encima del equilibrio es ganadora aunque parezca baja.\n"
            f"- **EV**: expectativa por operación en R = p × {obj_r_col_num:g} − (1 − p), sin comisiones ni deslizamiento. "
            "Ej.: EV +0.30R = ganas en promedio 0.30 veces lo que arriesgas por operación.\n"
            "- La probabilidad se busca **por activo y por dirección**: solo con señales del mismo ticker grabadas con el mismo "
            "**+R**, **método de 1R** y **Ajustes Avanzados**, y de la dirección que indica el **signo de la Confluencia** "
            "(mayor que +1.5 → compras, menor que -1.5 → ventas, entre -1.5 y +1.5 → ambas). Si no hay muestra suficiente, se muestra **Muestra baja (n/20)**.\n"
            "  - **EV > 0**: la estrategia gana dinero a largo plazo, aunque pierdas más veces de las que ganas.\n"
            f"  - **EV = 0**: a largo plazo ni ganas ni pierdes. Es lo que pasa justo en el % de equilibrio "
            f"({equil_pct_col:.1f}% con {etq_r_col}).\n"
            "  - **EV < 0**: a largo plazo pierdes, aunque a veces aciertes mucho.\n"
            "- Color según EV: **≥ +0.50R** verde destacado · **+0.10 a +0.49R** verde · **±0.10R** neutro · "
            "**−0.10 a −0.49R** naranja · **≤ −0.50R** rojo destacado.\n"
            "- **N** es el número de señales del rango de confluencia: con N pequeño el resultado es poco fiable."
        )
        if cfg_r_col["gestion_riesgo_activa"]:
            help_espacio_col = (
                f"Camino libre en múltiplos de **R** hacia tu objetivo **{etq_r_esp}** antes del próximo soporte/resistencia clave "
                f"(1R calculado según **{cfg_r_col['metodo_sl']}** · Ratio R:R de **💼 Gestión de Riesgo**):\n"
                f"- **Libre**: recorrido despejado hasta **{etq_r_esp}**.\n"
                "- **X.XR (...) / Cerca: X.XR (...)**: distancia en **R** al obstáculo más cercano."
            )
            help_prob_col = (
                f"Probabilidad calibrada de alcanzar **{etq_r_col}** antes de tocar tu Stop Loss (**-1R**), "
                f"con 1R calculado según **{cfg_r_col['metodo_sl']}** (Ratio R:R de **💼 Gestión de Riesgo**).\n"
                "- Muestra **XX% (N=...)** cuando el calibrador tiene suficientes señales resueltas.\n"
                f"{leyenda_prob_5}\n"
                "- Si desactivas **💼 Gestión de Riesgo**, el objetivo **+R** se toma de **Objetivo (+R)** en **5️⃣ Señales y Calibración** (con 1R = **ATR + Piso mínimo**)."
            )
        else:
            help_espacio_col = (
                f"Camino libre en múltiplos de **R** hacia **{etq_r_esp}** antes del próximo soporte/resistencia clave "
                f"(Gestión de Riesgo desactivada: **+R** tomado de **Objetivo (+R)** y **1R** con **{cfg_r_col['metodo_sl']}** en **5️⃣ Señales y Calibración**):\n"
                f"- **Libre**: recorrido despejado hasta **{etq_r_esp}**.\n"
                "- **X.XR (...) / Cerca: X.XR (...)**: distancia en **R** al obstáculo más cercano."
            )
            help_prob_col = (
                f"Probabilidad calibrada de alcanzar **{etq_r_col}** antes de **-1R**, "
                f"tomando **+R** desde **Objetivo (+R)** y **1R** con **{cfg_r_col['metodo_sl']}** en **5️⃣ Señales y Calibración** (Gestión de Riesgo desactivada).\n"
                "- Muestra **XX% (N=...)** cuando el calibrador tiene suficientes señales resueltas.\n"
                f"{leyenda_prob_5}"
            )
        config_num_ejecucion = {
            "Ticker": st.column_config.TextColumn("Ticker", help=AYUDA_COLUMNAS_TABLA["Ticker"], pinned=True),
            "Est_Neto": st.column_config.TextColumn("Est_Neto", help=AYUDA_COLUMNAS_TABLA["Est_Neto"]),
            "Ind_Neto": st.column_config.TextColumn("Ind_Neto", help=AYUDA_COLUMNAS_TABLA["Ind_Neto"]),
            "Flujo_Inst": st.column_config.TextColumn("Flujo_Inst", help=AYUDA_COLUMNAS_TABLA["Flujo_Inst"]),
            "MTF_Corto": st.column_config.TextColumn("MTF Corto", help=AYUDA_COLUMNAS_TABLA["MTF_Corto"]),
            "MTF_Largo": st.column_config.TextColumn("MTF Largo", help=AYUDA_COLUMNAS_TABLA["MTF_Largo"]),
            "Contexto": st.column_config.NumberColumn(
                "Contexto", format="%.2f", help=AYUDA_COLUMNAS_TABLA["Contexto"]
            ),
            "Regimen": st.column_config.TextColumn("Régimen", help=AYUDA_COLUMNAS_TABLA["Regimen"]),
            "Setup": st.column_config.TextColumn("Setup", help=AYUDA_COLUMNAS_TABLA["Setup"]),
            "Divergencia": st.column_config.TextColumn(
                "Divergencia", help=AYUDA_COLUMNAS_TABLA["Divergencia"]
            ),
            "Espacio": st.column_config.TextColumn(
                lbl_espacio_col, width="medium", help=help_espacio_col
            ),
            "ATR": st.column_config.NumberColumn(
                "ATR", format="$%.2f", help=AYUDA_COLUMNAS_TABLA["ATR"]
            ),
            "Ext_ATR": st.column_config.NumberColumn(
                "Dist. VWAP", format="%+.2f ATR", help=AYUDA_COLUMNAS_TABLA["Ext_ATR"]
            ),
            "RVOL": st.column_config.NumberColumn(
                "RVOL", format="%.2f", help=AYUDA_COLUMNAS_TABLA["RVOL"]
            ),
            "Rango_ORB_%": st.column_config.NumberColumn(
                "Rango_ORB_%", format="%.2f", help=AYUDA_COLUMNAS_TABLA["Rango_ORB_%"]
            ),
            "Confluencia": st.column_config.NumberColumn(
                "Confluencia", format="%.2f", help=AYUDA_COLUMNAS_TABLA["Confluencia"]
            ),
            "Confluencia_EMA": st.column_config.NumberColumn(
                f"Confluencia (EMA {int(getattr(config, 'CONFLUENCIA_EMA_PERIODO', 9))})",
                format="%.2f",
                help=AYUDA_COLUMNAS_TABLA["Confluencia_EMA"],
            ),
            "Prob_1R": st.column_config.TextColumn(
                lbl_prob_col, help=help_prob_col
            ),
            "Impulso": st.column_config.TextColumn(
                "Impulso", width="medium", help=AYUDA_COLUMNAS_TABLA["Impulso"]
            ),
            "Acciones": st.column_config.TextColumn(
                "Acciones", help=AYUDA_COLUMNAS_TABLA["Acciones"]
            ),
            "Inversion_$": st.column_config.TextColumn(
                "Inversión $", help=AYUDA_COLUMNAS_TABLA["Inversion_$"]
            ),
            "R": st.column_config.TextColumn("R", help=AYUDA_COLUMNAS_TABLA["R"]),
            "SL": st.column_config.TextColumn("SL", help=AYUDA_COLUMNAS_TABLA["SL"]),
            "TP": st.column_config.TextColumn("TP", help=AYUDA_COLUMNAS_TABLA["TP"]),
            "Riesgo_$": st.column_config.TextColumn(
                "Riesgo $", help=AYUDA_COLUMNAS_TABLA["Riesgo_$"]
            ),
            "Sesgo": st.column_config.TextColumn("Sesgo", help=AYUDA_COLUMNAS_TABLA["Sesgo"]),
            "Veredicto": st.column_config.TextColumn(
                "Veredicto", help=AYUDA_COLUMNAS_TABLA["Veredicto"]
            ),
        }

        vistas_activas = params.get(
            "vistas",
            {
                "ticker": bool(st.session_state.get("vista_col_ticker", True)),
                "contexto": bool(st.session_state.get("vista_col_contexto", True)),
                "mtf": bool(st.session_state.get("vista_col_mtf", True)),
                "estructura": bool(st.session_state.get("vista_col_estructura", True)),
                "gestion_riesgo": bool(
                    st.session_state.get("vista_col_gestion_riesgo", True)
                ),
                "volumen": bool(st.session_state.get("vista_col_volumen", True)),
                "veredicto": bool(st.session_state.get("vista_col_veredicto", True)),
                "metricas": bool(st.session_state.get("vista_col_metricas", True)),
                "ocultar_cuadro_ejecucion": bool(
                    st.session_state.get("vista_ocultar_cuadro_ejecucion", False)
                ),
                "ocultar_favoritos": bool(
                    st.session_state.get("vista_ocultar_favoritos", False)
                ),
            },
        )
        vistas_efectivas = dict(vistas_activas)
        if not gestion_riesgo_activa:
            vistas_efectivas["gestion_riesgo"] = False
        if not bool(params.get("contexto_macro_activo", True)):
            vistas_efectivas["contexto"] = False
        columnas_visibles = self._priorizar_columnas_decision(
            self._obtener_columnas_visibles(vistas_efectivas)
        )
        if str(marco_activo) not in tuple(
            getattr(config, "DIVERGENCIA_MARCOS_VISIBLES", ("5m",))
        ) or not bool(params.get("deteccion_divergencia_activa", True)):
            columnas_visibles = [c for c in columnas_visibles if c != "Divergencia"]
        ocultar_ejecucion = bool(
            vistas_activas.get("ocultar_cuadro_ejecucion", False)
        )
        ocultar_favoritos = bool(
            st.session_state.get(
                "vista_ocultar_favoritos",
                vistas_activas.get("ocultar_favoritos", False),
            )
        )

        tickers_disponibles = df_ejecucion["Ticker"].tolist()

        if not ocultar_favoritos:
            if "favoritos_ejecucion" not in st.session_state:
                st.session_state["favoritos_ejecucion"] = []

            base_favs = st.session_state.get(
                "multiselect_favoritos_ejecucion",
                st.session_state["favoritos_ejecucion"],
            )
            favoritos_validos = list(
                dict.fromkeys(
                    str(t).strip().upper()
                    for t in base_favs
                    if str(t).strip().upper() in tickers_disponibles
                )
            )
            st.session_state["favoritos_ejecucion"] = favoritos_validos
            st.session_state["multiselect_favoritos_ejecucion"] = favoritos_validos

            st.markdown("#### ⭐ Favoritos")
            precargar_campo_cache(
                "multiselect_favoritos_ejecucion",
                opciones=tickers_disponibles,
                mirror_keys=("favoritos_ejecucion",),
            )
            cfav1, cfav2 = st.columns([5.2, 0.45], vertical_alignment="bottom")
            favoritos_sel = cfav1.multiselect(
                "Selecciona activos para fijar en Favoritos:",
                options=tickers_disponibles,
                key="multiselect_favoritos_ejecucion",
            )
            render_boton_cargar_cache(
                cfav2,
                key="btn_cache_load_favoritos",
                destino_widget_key="multiselect_favoritos_ejecucion",
                modo="multiselect",
                opciones=tickers_disponibles,
                mirror_keys=("favoritos_ejecucion",),
            )
            favoritos_sel = list(
                dict.fromkeys(str(t).strip().upper() for t in favoritos_sel)
            )
            st.session_state["favoritos_ejecucion"] = favoritos_sel
            favs_sig_actual = tuple(favoritos_sel)
            if "_prev_favoritos_sync_sidebar" not in st.session_state:
                st.session_state["_prev_favoritos_sync_sidebar"] = favs_sig_actual
            elif st.session_state["_prev_favoritos_sync_sidebar"] != favs_sig_actual:
                st.session_state["_prev_favoritos_sync_sidebar"] = favs_sig_actual
                try:
                    st.rerun(scope="app")
                except TypeError:
                    st.rerun()
        else:
            favoritos_sel = list(
                dict.fromkeys(
                    str(t).strip().upper()
                    for t in st.session_state.get("favoritos_ejecucion", [])
                    if str(t).strip().upper() in tickers_disponibles
                )
            )

        if not ocultar_favoritos:
            if not columnas_visibles:
                render_aviso_sin_vistas("btn_vistas_todas_fav")
            elif not favoritos_sel:
                st.info("Todavía no hay favoritos")
            else:
                df_favoritos = (
                    df_ejecucion[df_ejecucion["Ticker"].isin(favoritos_sel)]
                    .set_index("Ticker")
                    .loc[favoritos_sel]
                    .reset_index()
                )
                self._render_tabla_estilizada(
                    df=df_favoritos,
                    columnas_visibles=columnas_visibles,
                    config_num=config_num_ejecucion,
                    umbral_espacio_pct=float(params.get("espacio_min_tp_pct", 50.0)),
                    umbral_espacio_atr=float(params.get("espacio_min_atr", 1.50)),
                )
                render_barra_guardar_cache_tabla(
                    df_favoritos,
                    df_favoritos,
                    key="tab1_favoritos",
                    etiqueta_origen="Favoritos",
                )

        if not ocultar_ejecucion:
            st.markdown("#### Cuadro Detallado de Ejecución y Sizing")
            if (
                gestion_riesgo_activa
                and isinstance(cap_info_tab1, dict)
                and cap_info_tab1["n_abiertas"] > 0
            ):
                tope_op_cfg_t1 = float(cap_info_tab1["capital_cuenta"]) * (
                    float(sl_cfg_vivo.get("exposicion_max_pct", 50.0)) / 100.0
                )
                tope_ef_t1 = min(tope_op_cfg_t1, float(cap_info_tab1["capital_disponible"]))
                if float(cap_info_tab1["capital_disponible"]) <= 0.0:
                    st.warning(
                        f"⚠️ Sin capital disponible (**\\$0.00** libres · invertido: "
                        f"**\\${cap_info_tab1['capital_invertido']:,.2f}** en {cap_info_tab1['n_abiertas']} pos.): "
                        "las nuevas señales no tienen tamaño asignado hasta liberar capital."
                    )
                else:
                    st.caption(
                        f"💰 Sizing ajustado a capital disponible: **\\${cap_info_tab1['capital_disponible']:,.2f}** libres "
                        f"de \\${cap_info_tab1['capital_cuenta']:,.2f} "
                        f"(invertido: \\${cap_info_tab1['capital_invertido']:,.2f} en {cap_info_tab1['n_abiertas']} pos.) · "
                        f"Tope efectivo/op: **\\${tope_ef_t1:,.2f}**"
                    )
            if posiciones_abiertas:
                tks_en_tabla = set(df_ejecucion["Ticker"].astype(str).str.upper())
                en_radar = [
                    ev
                    for ev in posiciones_abiertas
                    if str(ev.get("ticker", "")).upper() in tks_en_tabla
                ]
                if en_radar:
                    chips = []
                    for ev in en_radar:
                        r_val = ev.get("r_actual")
                        if r_val is not None:
                            r_f = 0.0 if abs(float(r_val)) < 0.005 else float(r_val)
                            r_s = f" · {'0.00R' if r_f == 0.0 else f'{r_f:+.2f}R'}"
                        else:
                            r_s = ""
                        al_s = (
                            " · 🚨 SL"
                            if ev.get("evento_critico") == "SL_TOCADO"
                            else (" · 🎯 TP" if ev.get("evento_critico") == "TP_TOCADO" else "")
                        )
                        fict_s = " · 🧪 Ficticia" if ev.get("ficticia") else ""
                        chips.append(f"**{ev['ticker']}** ({ev['direccion']}{fict_s}{r_s}{al_s})")
                    st.caption(f"📌 Posiciones abiertas en este radar: {' · '.join(chips)}")
            if not columnas_visibles:
                render_aviso_sin_vistas("btn_vistas_todas_cuadro")
            else:
                cols_ej_ok = [c for c in columnas_visibles if c in df_ejecucion.columns]
                etq_ej = {
                    "MTF_Corto": "MTF Corto",
                    "MTF_Largo": "MTF Largo",
                    "Regimen": "Régimen",
                    "Ext_ATR": "Dist. VWAP",
                    "Espacio": lbl_espacio_col,
                    "Inversion_$": "Inversión $",
                    "Riesgo_$": "Riesgo $",
                    "Prob_1R": lbl_prob_col,
                }
                render_controles_tabla(
                    df_ejecucion,
                    key="tab1_ejecucion",
                    columnas=cols_ej_ok,
                    etiquetas=etq_ej,
                    key_pag="tab1_ejecucion",
                )
                mask_ej = evaluar_filtros_tabla(
                    df_ejecucion, key="tab1_ejecucion", columnas=cols_ej_ok
                )
                df_ej_vista = aplicar_orden_tabla(
                    df_ejecucion.loc[mask_ej],
                    key="tab1_ejecucion",
                    columnas=cols_ej_ok,
                )
                if df_ej_vista.empty:
                    st.info("Ningún activo cumple los filtros actuales en el cuadro de ejecución.")
                else:
                    pag_ej = paginar_tabla(
                        len(df_ej_vista),
                        key="tab1_ejecucion",
                        permitir_todos=True,
                        etiqueta_todos="Ver todos los activos",
                        etiqueta_items="activos",
                    )
                    df_ej_pag = df_ej_vista.iloc[pag_ej["inicio"] : pag_ej["fin"]]
                    self._render_tabla_estilizada(
                        df=df_ej_pag,
                        columnas_visibles=columnas_visibles,
                        config_num=config_num_ejecucion,
                        umbral_espacio_pct=float(params.get("espacio_min_tp_pct", 50.0)),
                        umbral_espacio_atr=float(params.get("espacio_min_atr", 1.50)),
                        sin_limite_altura=bool(pag_ej["ver_todos"]),
                        key="tbl_tab1_ejecucion",
                    )
                    render_barra_guardar_cache_tabla(
                        df_ej_pag,
                        df_ej_vista,
                        key="tab1_ejecucion",
                        etiqueta_origen="Cuadro Detallado",
                    )

        fb_tab1 = st.session_state.pop("_tab1_pos_feedback", None)
        exp_tab1 = expander_persistente(
            "📌 Registrar posición rápida desde el tablero",
            key="exp_tab1_pos_rapida",
            short_id="t1p",
            default_expanded=False,
            forzar_abierto=bool(fb_tab1),
        )
        with exp_tab1:
            if isinstance(fb_tab1, (tuple, list)) and len(fb_tab1) == 2:
                niv_t1, msg_t1 = fb_tab1
                if niv_t1 == "success":
                    st.success(msg_t1)
                elif niv_t1 == "warning":
                    st.warning(msg_t1)
                elif niv_t1 == "error":
                    st.error(msg_t1)
                else:
                    st.info(msg_t1)

            if modo_replay_t1 and not replay_ficticias_t1:
                st.caption(
                    "⏪ Modo Replay activo. Sal a **⏹️ Vivo** para abrir posiciones reales, "
                    "o activa **🧪 Habilitar operaciones ficticias (Backtesting)** en **📓 Historial y Replay** "
                    "para registrar operaciones simuladas en esta vela."
                )
            else:
                if replay_ficticias_t1:
                    etq_rep_t1 = replay_ts_iso_t1 or "vela actual"
                    try:
                        if replay_ts_iso_t1:
                            etq_rep_t1 = (
                                pd.Timestamp(replay_ts_iso_t1)
                                .tz_convert("America/New_York")
                                .strftime("%Y-%m-%d %H:%M NY")
                            )
                    except Exception:
                        pass
                    st.info(
                        f"🧪 **Modo Backtesting (Replay):** las operaciones que abras aquí se guardarán "
                        f"marcadas como **Ficticia** usando el precio y la hora del Replay (**{etq_rep_t1}**)."
                    )
                df_ord_p = cuadro_est.copy()
                df_ord_p["_prio"] = df_ord_p["Veredicto"].apply(
                    lambda v: 0 if es_veredicto_accionable(v) else 1
                )
                df_ord_p = df_ord_p.sort_values(["_prio", "Ticker"])
                tks_rap = [
                    str(t).strip().upper()
                    for t in df_ord_p["Ticker"].tolist()
                    if str(t).strip()
                ]
                ver_rap = {
                    str(f["Ticker"]).strip().upper(): str(f.get("Veredicto", "NEUTRAL")).strip()
                    for _, f in df_ord_p.iterrows()
                }
                if tks_rap:
                    def _sync_mem_tab1_tk() -> None:
                        val_tk = str(
                            st.session_state.get("tab1_pos_rapida_ticker", "") or ""
                        ).strip().upper()
                        if " — " in val_tk:
                            val_tk = val_tk.split(" — ", 1)[0].strip()
                        if val_tk:
                            st.session_state["_mem_tab1_pos_rapida_ticker"] = val_tk

                    mem_tk_q = str(
                        st.session_state.get("_mem_tab1_pos_rapida_ticker", "") or ""
                    ).strip().upper()
                    cur_tk_q = str(
                        st.session_state.get("tab1_pos_rapida_ticker", "") or ""
                    ).strip().upper()
                    if " — " in cur_tk_q:
                        cur_tk_q = cur_tk_q.split(" — ", 1)[0].strip()
                    target_tk_q = (
                        mem_tk_q
                        if mem_tk_q in tks_rap
                        else (cur_tk_q if cur_tk_q in tks_rap else tks_rap[0])
                    )
                    fmt_sig_q = tuple(
                        f"{t} — {ver_rap.get(t, 'NEUTRAL')}" for t in tks_rap
                    )
                    prev_sig_q = st.session_state.get("_sig_tab1_pos_rapida_ticker")
                    if (
                        "tab1_pos_rapida_ticker" not in st.session_state
                        or st.session_state.get("tab1_pos_rapida_ticker") != target_tk_q
                        or prev_sig_q != fmt_sig_q
                    ):
                        st.session_state["tab1_pos_rapida_ticker"] = target_tk_q
                    st.session_state["_sig_tab1_pos_rapida_ticker"] = fmt_sig_q

                    tk_q = st.selectbox(
                        "Activo a operar:",
                        options=tks_rap,
                        format_func=lambda t: f"{t} — {ver_rap.get(t, 'NEUTRAL')}",
                        key="tab1_pos_rapida_ticker",
                        on_change=_sync_mem_tab1_tk,
                    )
                    st.session_state["_mem_tab1_pos_rapida_ticker"] = (
                        str(tk_q).strip().upper()
                    )
                    datos_ref_q = (
                        datos_mtf
                        if replay_ficticias_t1
                        else (datos_mtf_raw if datos_mtf_raw is not None else datos_mtf)
                    )
                    pos_pool_q = [
                        ev
                        for ev in (posiciones_abiertas or [])
                        if bool(ev.get("ficticia", False)) == replay_ficticias_t1
                    ]
                    plan_base_q = extraer_plan_ticker_desde_tablero(
                        tk_q, cuadro_est, datos_ref_q, params
                    )
                    modo_tam_q = radio_persistente(
                        "Definir tamaño por:",
                        options=["Acciones", "Monto ($)"],
                        horizontal=True,
                        key="tab1_q_modo_tamano",
                        short_id="t1t",
                    )
                    q1, q2, q3, q4, q5 = st.columns(5)
                    dir_q = q1.selectbox(
                        "Dir.",
                        options=["LONG", "SHORT"],
                        index=0 if plan_base_q["direccion"] == "LONG" else 1,
                        key=f"tab1_q_dir_{tk_q}",
                    )
                    plan_q = extraer_plan_ticker_desde_tablero(
                        tk_q,
                        cuadro_est,
                        datos_ref_q,
                        params,
                        direccion_override=dir_q,
                        posiciones_abiertas=pos_pool_q,
                    )
                    entrada_ts_q = (
                        replay_ts_iso_t1
                        if (replay_ficticias_t1 and replay_ts_iso_t1)
                        else plan_q["entrada_ts"]
                    )
                    cap_sig_q = (
                        round(float(capital_disponible_tab1), 2)
                        if capital_disponible_tab1 is not None
                        else None
                    )
                    rep_sig_q = (replay_ficticias_t1, replay_ts_iso_t1 if replay_ficticias_t1 else "")
                    k_tab1_qty = f"tab1_q_qty_{tk_q}_{dir_q}"
                    k_tab1_monto = f"tab1_q_monto_{tk_q}_{dir_q}"
                    k_tab1_px = f"tab1_q_px_{tk_q}"
                    k_tab1_sl = f"tab1_q_sl_{tk_q}_{dir_q}"
                    k_tab1_tp = f"tab1_q_tp_{tk_q}_{dir_q}"
                    def_tab1_qty = max(0.01, float(plan_q["cantidad"]))
                    def_tab1_px = max(0.01, round(float(plan_q["precio_entrada"]), 2))
                    def_tab1_sl = max(0.0, round(float(plan_q["sl"]), 2))
                    def_tab1_tp = max(0.0, round(float(plan_q["tp"]), 2))
                    sync_monto_q = False
                    if st.session_state.get(f"_tab1_q_rep_sig_{tk_q}_{dir_q}") != rep_sig_q:
                        st.session_state[f"_tab1_q_rep_sig_{tk_q}_{dir_q}"] = rep_sig_q
                        st.session_state[k_tab1_px] = def_tab1_px
                        st.session_state[k_tab1_sl] = def_tab1_sl
                        st.session_state[k_tab1_tp] = def_tab1_tp
                        st.session_state[k_tab1_qty] = def_tab1_qty
                        st.session_state[f"_tab1_q_cap_sig_{tk_q}_{dir_q}"] = cap_sig_q
                        sync_monto_q = True
                    elif st.session_state.get(f"_tab1_q_cap_sig_{tk_q}_{dir_q}") != cap_sig_q:
                        st.session_state[f"_tab1_q_cap_sig_{tk_q}_{dir_q}"] = cap_sig_q
                        st.session_state[k_tab1_qty] = def_tab1_qty
                        sync_monto_q = True
                    else:
                        q_t1_cur = st.session_state.get(k_tab1_qty, def_tab1_qty)
                        st.session_state[k_tab1_qty] = max(
                            0.0001, float(def_tab1_qty if q_t1_cur is None else q_t1_cur)
                        )
                    st.session_state.setdefault(k_tab1_px, def_tab1_px)
                    st.session_state.setdefault(k_tab1_sl, def_tab1_sl)
                    st.session_state.setdefault(k_tab1_tp, def_tab1_tp)
                    px_q = q2.number_input(
                        "Entrada ($)",
                        min_value=0.01,
                        step=0.05,
                        format="%.2f",
                        key=k_tab1_px,
                    )
                    qty_q, err_monto_q, cap_conv_q = render_campo_tamano_posicion(
                        col_campo=q3,
                        modo_tamano=modo_tam_q,
                        key_modo="tab1_q_modo_tamano",
                        key_qty=k_tab1_qty,
                        key_monto=k_tab1_monto,
                        precio_entrada=float(px_q),
                        default_qty=def_tab1_qty,
                        label_qty="Acciones",
                        permitir_fraccionadas=bool(params.get("permitir_fraccionadas", False)),
                        gestion_riesgo_activa=bool(params.get("gestion_riesgo_activa", True)),
                        forzar_sync_monto=sync_monto_q,
                    )
                    sl_q = q4.number_input(
                        "SL ($ · 0=sin SL)",
                        min_value=0.0,
                        step=0.05,
                        format="%.2f",
                        key=k_tab1_sl,
                    )
                    tp_q = q5.number_input(
                        "TP ($ · 0=sin TP)",
                        min_value=0.0,
                        step=0.05,
                        format="%.2f",
                        key=k_tab1_tp,
                    )
                    if cap_conv_q:
                        st.caption(cap_conv_q)

                    px_mkt_q = float(plan_q["precio_entrada"])
                    errores_q = PositionManager.validar_niveles_posicion(
                        direccion=dir_q,
                        precio_entrada=float(px_q),
                        sl=(float(sl_q) if sl_q > 0.0 else None),
                        tp=(float(tp_q) if tp_q > 0.0 else None),
                        cantidad=float(qty_q),
                        es_apertura=True,
                        precio_actual_ref=px_mkt_q,
                    )
                    errs_riesgo_q, _ = PositionManager.validar_riesgo_y_capital_posicion(
                        direccion=dir_q,
                        precio_entrada=float(px_q),
                        cantidad=float(qty_q),
                        sl=(float(sl_q) if sl_q > 0.0 else None),
                        posiciones_abiertas=posiciones_abiertas,
                        gestion_riesgo_activa=bool(params.get("gestion_riesgo_activa", True)),
                        capital_cuenta=float(params.get("capital", 25000.0)),
                        riesgo_pct=float(params.get("riesgo_pct", 0.005)),
                        exposicion_max_pct=float(params.get("exposicion_max_pct", 50.0)),
                        permitir_fraccionadas=bool(params.get("permitir_fraccionadas", False)),
                        es_edicion=False,
                        solo_ficticias=replay_ficticias_t1,
                    )
                    if bool(params.get("gestion_riesgo_activa", True)):
                        cap_q = PositionManager.calcular_capital_disponible(
                            posiciones_abiertas,
                            capital_cuenta=float(params.get("capital", 25000.0)),
                            solo_ficticias=replay_ficticias_t1,
                        )
                        tope_q = float(params.get("capital", 25000.0)) * (
                            float(params.get("exposicion_max_pct", 50.0)) / 100.0
                        )
                        etq_cap_q = "Disponible (ficticio)" if replay_ficticias_t1 else "Disponible"
                        st.caption(
                            f"💵 Inversión: **\\${float(px_q) * float(qty_q):,.2f}** · "
                            f"{etq_cap_q}: **\\${cap_q['capital_disponible']:,.2f}** · "
                            f"Tope/op ({float(params.get('exposicion_max_pct', 50.0)):.0f}%): **\\${tope_q:,.2f}**"
                        )
                    errs_px_q, avisos_px_q = PositionManager.validar_coherencia_precio_mercado(
                        precio_entrada=float(px_q),
                        precio_ref=px_mkt_q,
                        ticker=tk_q,
                    )
                    errores_q.extend(errs_px_q)
                    if err_monto_q:
                        errores_q = [
                            e for e in errores_q if "cantidad de acciones" not in e.lower()
                        ]
                        errores_q.insert(0, err_monto_q)
                    for err_q in errores_q:
                        st.error(f"⚠️ {err_q.replace('$', '\\$')}")
                    for av_px_q in avisos_px_q:
                        st.warning(f"⚠️ {av_px_q.replace('$', '\\$')}")
                    forzar_riesgo_q = True
                    if errs_riesgo_q:
                        for err_rq in errs_riesgo_q:
                            st.warning(f"⚠️ {err_rq.replace('$', '\\$')}")
                        forzar_riesgo_q = st.checkbox(
                            "Forzar registro superando límites de Gestión de Riesgo / Capital (orden ya ejecutada en bróker)",
                            value=False,
                            key=f"tab1_forzar_riesgo_{tk_q}",
                        )

                    existentes_q = [
                        ev
                        for ev in pos_pool_q
                        if str(ev.get("ticker", "")).upper() == tk_q
                    ]
                    es_dup_exacta_q = PositionManager.es_duplicada_abierta(
                        posiciones_abiertas,
                        ticker=tk_q,
                        direccion=dir_q,
                        precio_entrada=float(px_q),
                        cantidad=float(qty_q),
                        sl=(float(sl_q) if sl_q > 0.0 else None),
                        tp=(float(tp_q) if tp_q > 0.0 else None),
                        entrada_ts=entrada_ts_q,
                        exigir_misma_hora=True,
                        ficticia=replay_ficticias_t1,
                    )
                    permitir_extra_q = True
                    if es_dup_exacta_q:
                        etq_dup_q = " ficticia" if replay_ficticias_t1 else ""
                        st.error(
                            f"⚠️ Ya existe una posición abierta{etq_dup_q} idéntica en **{tk_q} ({dir_q})** "
                            "con el mismo precio, cantidad y niveles."
                        )
                        permitir_extra_q = False
                    elif existentes_q:
                        opuestas_q = [
                            ev for ev in existentes_q if str(ev.get("direccion", "")).upper() != dir_q
                        ]
                        aviso_op_q = (
                            f" (incluye dirección opuesta: **{opuestas_q[0]['direccion']}**)"
                            if opuestas_q
                            else ""
                        )
                        etq_ex_q = " ficticia(s)" if replay_ficticias_t1 else ""
                        st.info(
                            f"📌 Ya tienes **{len(existentes_q)}** posición(es){etq_ex_q} abierta(s) en **{tk_q}**{aviso_op_q}."
                        )

                    ts_ref_mkt_q = (
                        replay_ts_iso_t1
                        if (replay_ficticias_t1 and replay_ts_iso_t1)
                        else PositionManager.ahora_ny()
                    )
                    estado_mkt_q = PositionManager.evaluar_horario_mercado_ny(ts_ref_mkt_q)
                    habilitar_fuera_mkt_q = True
                    if not estado_mkt_q["en_horario_regular"]:
                        st.warning(f"🕒 {estado_mkt_q['motivo']}")
                        habilitar_fuera_mkt_q = st.checkbox(
                            "🕒 Habilitar operación fuera de mercado",
                            value=False,
                            key=f"tab1_fuera_mercado_{tk_q}",
                            help="Permite registrar esta posición aunque el horario actual esté fuera de la sesión regular (L–V 09:30–16:00 NY).",
                        )

                    forzar_limite_diario_q = True
                    if (
                        not replay_ficticias_t1
                        and isinstance(limite_diario, dict)
                        and limite_diario.get("alcanzado")
                    ):
                        mot_ld_q = " · ".join(limite_diario.get("motivos") or []).replace("$", "\\$")
                        st.error(f"🛑 Límite de pérdida diaria alcanzado: {mot_ld_q}.")
                        forzar_limite_diario_q = st.checkbox(
                            f"Confirmo tomar posición en {tk_q} pese al límite de pérdida diaria",
                            value=False,
                            key=f"tab1_forzar_limite_diario_{tk_q}",
                        )

                    lbl_btn_t1 = (
                        f"🧪 Tomar posición FICTICIA en {tk_q} ({dir_q})"
                        if replay_ficticias_t1
                        else f"📌 Tomar posición en {tk_q} ({dir_q})"
                    )
                    if st.button(
                        lbl_btn_t1,
                        key="btn_tab1_tomar_posicion",
                        type="primary",
                        disabled=(
                            bool(errores_q)
                            or not permitir_extra_q
                            or not forzar_riesgo_q
                            or not forzar_limite_diario_q
                            or not habilitar_fuera_mkt_q
                        ),
                        use_container_width=True,
                    ):
                        try:
                            PositionManager.abrir_posicion(
                                ticker=tk_q,
                                direccion=dir_q,
                                precio_entrada=float(px_q),
                                cantidad=float(qty_q),
                                sl=(float(sl_q) if sl_q > 0.0 else None),
                                tp=(float(tp_q) if tp_q > 0.0 else None),
                                marco=plan_q["marco"],
                                setup=plan_q["setup"],
                                entrada_ts=entrada_ts_q,
                                params_riesgo=params,
                                ignorar_limites_riesgo=bool(errs_riesgo_q and forzar_riesgo_q),
                                permitir_duplicado=bool(existentes_q and permitir_extra_q),
                                horario_extendido=False,
                                permitir_fuera_mercado=bool(
                                    (not estado_mkt_q["en_horario_regular"]) and habilitar_fuera_mkt_q
                                ),
                                ficticia=replay_ficticias_t1,
                            )
                            if replay_ficticias_t1:
                                msg_ok = (
                                    f"🧪 Posición **FICTICIA** **{tk_q} ({dir_q})** registrada (@ \\${float(px_q):,.2f}). "
                                    "Puedes gestionarla paso a paso en **6️⃣ Posiciones y Diario**."
                                )
                            else:
                                msg_ok = (
                                    f"✅ Posición **{tk_q} ({dir_q})** registrada (@ \\${float(px_q):,.2f}). "
                                    "Puedes gestionarla en **6️⃣ Posiciones y Diario**."
                                )
                            st.session_state["_tab1_pos_feedback"] = ("success", msg_ok)
                            st.session_state["_posiciones_feedback"] = ("success", msg_ok)
                            try:
                                st.rerun(scope="app")
                            except TypeError:
                                st.rerun()
                        except ValueError as exc:
                            st.error(f"⚠️ {str(exc).replace('$', '\\$')}")

        # Mapas de calor al final: primero lo accionable (favoritos, cuadro de ejecución y registro rápido).
        contenedor_heatmaps = expander_persistente(
            "🗺️ Matriz de votos y salud (mapas de calor)",
            key="exp_tab1_mapas_calor",
            short_id="t1m",
            default_expanded=True,
        )
        with contenedor_heatmaps:
            slot_pag_hm = st.container()
            slot_filtro_hm = st.container()
            slot_graficos_hm = st.container()

        with slot_filtro_hm:
            hm_filtros_ui = render_barra_filtros_mapas_calor(
                activos_disponibles=tickers_disponibles,
                cfg=st.session_state.get("cfg_inicial"),
                key_pag="hm_tab1",
            )

        modo_filtro = str(hm_filtros_ui.get("filtro_filas_modo", "Todos los activos")).strip()
        tickers_filtro_esp = list(hm_filtros_ui.get("filtro_filas_especificos", []) or [])
        subconjuntos_activos = normalizar_subconjuntos_hm(
            hm_filtros_ui.get("subconjuntos", [])
        )
        habilitar_filtro_estados = bool(subconjuntos_activos)

        aviso_heatmap = ""
        if modo_filtro == "Solo favoritos" and not favoritos_sel:
            aviso_heatmap = (
                "Todavía no hay favoritos marcados para mostrar en los mapas de calor."
            )
        elif modo_filtro == "Activos en específico" and not tickers_filtro_esp:
            aviso_heatmap = (
                "Selecciona al menos un activo en el filtro de los mapas de calor."
            )

        cuadro_est_heatmap = filtrar_df_por_ticker(
            cuadro_est, modo_filtro, favoritos_sel, tickers_filtro_esp
        )
        cuadro_ind_heatmap = filtrar_df_por_ticker(
            cuadro_ind, modo_filtro, favoritos_sel, tickers_filtro_esp
        )

        est_hm_final, ind_hm_final = filtrar_heatmaps_conjuntos_por_estados(
            df_est=cuadro_est_heatmap,
            df_ind=cuadro_ind_heatmap,
            activo=habilitar_filtro_estados,
            subconjuntos=subconjuntos_activos,
        )
        est_hm_final, ind_hm_final = ordenar_heatmaps_por_metricas(
            est_hm_final,
            ind_hm_final,
            criterio=str(hm_filtros_ui.get("hm_orden_metricas", "Sin ordenamiento")),
        )

        if not aviso_heatmap and (est_hm_final.empty or ind_hm_final.empty):
            aviso_heatmap = (
                "No hay filas que coincidan con los filtros seleccionados en los mapas de calor."
            )

        if aviso_heatmap or est_hm_final.empty or ind_hm_final.empty:
            with slot_graficos_hm:
                st.info(
                    aviso_heatmap
                    or "Sin filas para mostrar en los mapas de calor con el filtro actual."
                )
        else:
            with slot_pag_hm:
                pag_hm = paginar_tabla(
                    len(est_hm_final),
                    key="hm_tab1",
                    permitir_todos=True,
                    etiqueta_todos="Ver todas las filas",
                    etiqueta_items="filas",
                )
            est_hm_pag = est_hm_final.iloc[pag_hm["inicio"] : pag_hm["fin"]]
            ind_hm_pag = ind_hm_final.iloc[pag_hm["inicio"] : pag_hm["fin"]]
            with slot_graficos_hm:
                col_hm1, col_hm2 = st.columns(2)
                with col_hm1:
                    fig_heatmap_est = IntradayChartsView.graficar_matriz_consenso(
                        est_hm_pag, marco=marco_activo
                    )
                    st.plotly_chart(fig_heatmap_est, width="stretch")
                with col_hm2:
                    fig_heatmap_ind = IntradayChartsView.graficar_matriz_indicadores(
                        ind_hm_pag, marco=marco_activo
                    )
                    st.plotly_chart(fig_heatmap_ind, width="stretch")
                render_barra_guardar_cache_tabla(
                    est_hm_pag,
                    est_hm_final,
                    key="hm_tab1",
                    etiqueta_origen="Mapas de calor",
                )
