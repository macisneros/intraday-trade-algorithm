"""Tabla «Cuadro Detallado de Ejecución y Sizing» (pestaña 1️⃣ Radar y Decisión) sin Streamlit.

Código movido tal cual desde `ui/tab_decision_view.py` para que la interfaz Streamlit y la API
(`api/rutas/radar.py`) muestren exactamente los mismos valores. Este módulo NO importa streamlit ni ui/.
"""
from __future__ import annotations

import pandas as pd

from advisor.calibracion_probabilidad import (
    CalibradorProbabilidad,
    formatear_etiqueta_r,
    formatear_metodo_sl_corto,
    resolver_config_r_calibracion,
)
from nucleo import calendario_resultados as cr
from nucleo import entrada_escalonada as ee
from nucleo import salida_escalonada as se
from positions_manager import PositionManager
from sl_live_sync import (
    es_veredicto_accionable,
    obtener_parametros_sl_activos,
    recalcular_fila_ejecucion,
)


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
        "- Sin Gestión de Riesgo: **1R** = método configurado y **+R** = Objetivo (+R) de **Señales y Calibración**."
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
    "Entrada": ee.AYUDA_ENTRADA,
    "Salida": se.AYUDA_SALIDA,
    "Resultados": cr.AYUDA_RESULTADOS,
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
        "- Se activa al calibrar en **Señales y Calibración → Calibrar con velas actuales** (o al acumular ≥ 20 señales evaluadas)."
    ),
    "Veredicto": (
        "Decisión final combinando confluencia y filtros:\n"
        "- **COMPRA / VENTA**: confluencia suficiente y filtros en orden a favor de esa dirección.\n"
        "- **COMPRA DESACELERANDO / VENTA DESACELERANDO**: la tendencia sigue viva, pero perdiendo fuerza; mejor gestionar/proteger que entrar tarde.\n"
        "- **ESPERAR / NEUTRAL** (o bloqueos como EXTENDIDO, LATERAL, CERCA, RECHAZO): no hay ventaja clara o un filtro recomienda esperar mejor punto. "
        "**ESPERAR / NEUTRAL (LATERAL)** indica que no hay señal porque el mercado va de lado (opcional)."
    ),
}


COL_ESTRATEGIA_SETUP = {"PULLBACK": "E6_PB", "SQUEEZE": "E4_SQZ", "RUPTURA": "E1_ORB"}

def etiqueta_setup(fila: pd.Series) -> str:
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
        voto = str(fila.get(COL_ESTRATEGIA_SETUP.get(setup, ""), "") or "").upper()
        signo = 1.0 if voto == "LONG" else (-1.0 if voto == "SHORT" else 0.0)
    if signo > 0:
        return f"{nombre} ↑"
    if signo < 0:
        return f"{nombre} ↓"
    return nombre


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


# Fiabilidad según el número de señales (los mismos rangos que 5️⃣ Señales y Calibración).
RANGOS_FIABILIDAD = ((300, "🟢 muy alta"), (100, "🟢 alta"), (30, "🟡 media"), (15, "🟠 baja"), (0, "🔴 muy baja"))


def fiabilidad_por_n(n) -> str:
    """Rango de fiabilidad de una probabilidad según N (300+ muy alta · 100–299 alta · 30–99 media ·
    15–29 baja · <15 muy baja)."""
    try:
        n_val = int(n or 0)
    except (TypeError, ValueError):
        n_val = 0
    for minimo, texto in RANGOS_FIABILIDAD:
        if n_val >= minimo:
            return texto
    return RANGOS_FIABILIDAD[-1][1]


def formatear_prob_exito(modelo_calibracion: dict | None, score, factores: dict | None = None, ticker=None) -> str:
    """Devuelve la probabilidad calibrada o un estado claro cuando aún no hay muestra suficiente.

    Con `factores` (valores de contexto de la vela: VWAP, hora, régimen, RVOL, SPY) suma el ajuste por
    factores del activo y dirección, si el modelo lo trae y pasó la validación:
    p. ej. «58% (N=22 · 🟠 baja · +6: apertura, tendencia a favor) · EV +0.16R». La fiabilidad sale de N."""
    if isinstance(modelo_calibracion, dict) and modelo_calibracion.get("suficiente"):
        pred = CalibradorProbabilidad.predecir_probabilidad(modelo_calibracion, score)
        if pred.get("prob_pct") is not None:
            prob = float(pred["prob_pct"])
            etiqueta = str(pred["etiqueta"])
            ajuste = (
                CalibradorProbabilidad.ajuste_factores_para_senal(modelo_calibracion, ticker, score, prob, factores)
                if factores
                else None
            )
            n_bucket = int(pred.get("n_bucket", 0) or 0)
            partes = [f"N={n_bucket}", fiabilidad_por_n(n_bucket)]
            if ajuste:
                prob = round(max(1.0, min(99.0, prob + int(ajuste["puntos"]))), 0)
                motivos = ", ".join(ajuste.get("factores") or [])
                partes.append(f"{int(ajuste['puntos']):+d}{': ' + motivos if motivos else ''}")
            if pred.get("n_bucket") is not None:
                etiqueta = f"{float(prob):.0f}% ({' · '.join(partes)})"
            ev_r = calcular_expectativa_r(prob, modelo_calibracion.get("objetivo_r", 1.0))
            return f"{etiqueta} · EV {ev_r:+.2f}R"
        return "⚪ Sin datos"
    if isinstance(modelo_calibracion, dict):
        n_tot = int(modelo_calibracion.get("n_total", 0) or 0)
        min_m = int(modelo_calibracion.get("min_muestras", 20) or 20)
        if n_tot > 0 or modelo_calibracion.get("activo"):
            return f"⏳ Muestra baja ({n_tot}/{min_m})"
    return "⚪ Sin calibrar"

def _factores_vivo(datos_mtf, df_ejecucion: pd.DataFrame, marco: str, modelo_calibracion) -> dict:
    """Valores de los factores de contexto en la última vela de cada activo (mismo cálculo que el
    histórico). Solo se calculan si el modelo trae un ajuste por factores."""
    if not (isinstance(modelo_calibracion, dict) and modelo_calibracion.get("ajuste_factores")):
        return {}
    from advisor import factores_probabilidad as fp

    out: dict = {}
    buscador = fp._BuscadorVelas()
    for tk in df_ejecucion["Ticker"].astype(str):
        try:
            out[tk] = fp.valores_factores(datos_mtf, tk, str(marco), None, buscador=buscador)
        except Exception:
            continue
    return out


def calcular_equilibrio_pct(objetivo_r) -> float:
    """% de acierto mínimo para no perder dinero con objetivo +R y pérdida -1R: 1 / (1 + R)."""
    try:
        r_val = max(0.01, float(objetivo_r))
    except (TypeError, ValueError):
        r_val = 1.0
    return 100.0 / (1.0 + r_val)

def calcular_expectativa_r(prob_pct: float, objetivo_r) -> float:
    """Expectativa por operación en R: p × R − (1 − p) (sin comisiones ni deslizamiento)."""
    try:
        r_val = max(0.01, float(objetivo_r))
    except (TypeError, ValueError):
        r_val = 1.0
    p = max(0.0, min(1.0, float(prob_pct) / 100.0))
    return p * r_val - (1.0 - p)


def obtener_columnas_visibles(vistas: dict) -> list[str]:
    cols: list[str] = []
    if vistas.get("ticker", True):
        cols.append("Ticker")
    if vistas.get("metricas", True):
        cols.extend(["Est_Neto", "Ind_Neto", "Flujo_Inst", "Sesgo"])
    if vistas.get("mtf", True):
        cols.extend(["MTF_Corto", "MTF_Largo"])
    if vistas.get("contexto", True):
        cols.extend(["Contexto", "Resultados"])
    if vistas.get("volumen", True):
        cols.extend(["RVOL", "Rango_ORB_%", "ATR"])
    if vistas.get("estructura", True):
        cols.extend(
            ["Regimen", "Setup", "Divergencia", "Ext_ATR", "Espacio", "Objetivo_R", "Metodo_R", "Impulso"]
        )
    if vistas.get("gestion_riesgo", True):
        cols.extend(["Acciones", "Entrada", "Salida", "Inversion_$", "R", "SL", "TP", "Riesgo_$"])
    if vistas.get("veredicto", True):
        cols.extend(["Confluencia", "Confluencia_EMA", "Prob_1R", "Veredicto"])
    return cols

# Columnas para decidir, en este orden, justo después del Ticker (el contexto queda a la derecha).
COLUMNAS_DECISION_PRIMERO = (
    "Veredicto", "Prob_1R", "Confluencia", "Confluencia_EMA",
    "R", "Riesgo_$", "Inversion_$", "Acciones", "Entrada", "Salida", "SL", "TP",
)

def priorizar_columnas_decision(cols: list[str]) -> list[str]:
    """Reordena para ver primero lo que hace falta para decidir sin desplazarse a la derecha."""
    primero = [c for c in ("Ticker",) + COLUMNAS_DECISION_PRIMERO if c in cols]
    return primero + [c for c in cols if c not in primero]


def construir_tabla_ejecucion(
    params: dict,
    datos_mtf: dict,
    cuadro_est: pd.DataFrame,
    posiciones_abiertas: list[dict] | None = None,
    modelo_calibracion: dict | None = None,
    resultados_proximos: dict | None = None,
) -> dict:
    """Construye la tabla de ejecución a partir del Cuadro evaluado (mismo cálculo que la pestaña 1).

    `resultados_proximos` ({TICKER: {"cuando", "texto"}} de `calendario_resultados.proximos_resultados`) añade
    la columna «Resultados» y lo cuenta como motivo de cautela en la «Entrada»; None = sin dato.

    Devuelve `df_ejecucion` y los datos de capital/stop que la vista necesita para sus avisos.
    """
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

    # Sin activos en el Radar el Cuadro llega sin filas ni columnas.
    df_ejecucion = pd.DataFrame(columns=cols_base) if cuadro_est.empty else cuadro_est[cols_base].copy()
    if "Setup" in df_ejecucion.columns:
        df_ejecucion["Setup"] = cuadro_est.apply(etiqueta_setup, axis=1)
    if "Regimen" in df_ejecucion.columns:
        df_ejecucion["Regimen"] = cuadro_est.apply(etiqueta_regimen, axis=1)
    for col_mixta in ("Acciones", "SL", "TP"):
        if col_mixta in df_ejecucion.columns:
            df_ejecucion[col_mixta] = df_ejecucion[col_mixta].astype(object)

    riesgos_reales: dict = {}
    inversiones_reales: dict = {}
    r_reales: dict = {}
    veredictos_finales: dict = {}
    datos_entrada: dict = {}
    tp_entrada: dict = {}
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
    if cuadro_est.empty:
        return {
            "df_ejecucion": df_ejecucion,
            "gestion_riesgo_activa": gestion_riesgo_activa,
            "cap_info": cap_info_tab1,
            "sl_cfg_vivo": sl_cfg_vivo,
            "permitir_frac": permitir_frac,
        }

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
            datos_entrada[idx_fila] = {
                "precio": precio_fila,
                "sl": calc_vivo.get("sl"),
                "r": calc_vivo.get("stop_dist"),
                "acciones": acc_val,
                "atr": atr_fila,
                "vwap": ee.ultimo_valor(df_m_fila, "VWAP"),
                "ema9": ee.ultimo_valor(df_m_fila, "EMA_9"),
            }
            tp_entrada[idx_fila] = calc_vivo.get("tp")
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
    # (+ ajuste por factores de contexto de la última vela, si el modelo lo trae)
    factores_prob = _factores_vivo(datos_mtf, df_ejecucion, marco_activo, modelo_calibracion)
    df_ejecucion["Prob_1R"] = [
        formatear_prob_exito(
            CalibradorProbabilidad.modelo_para_senal(modelo_calibracion, tk_p, ver_p, sc),
            sc,
            factores_prob.get(str(tk_p)),
            tk_p,
        )
        for tk_p, sc, ver_p in zip(
            df_ejecucion["Ticker"], df_ejecucion["Confluencia"], df_ejecucion["Veredicto"]
        )
    ]
    # Entrada completa o escalonada (mismo plan en el Cuadro del modo avanzado y en las tarjetas del básico).
    planes_entrada: dict = {}
    # 🤖 Contexto Macro automático: volatilidad alta o señal contra el día cuenta como motivo de cautela.
    from nucleo import eventos_macro, macro_automatico

    regimen_auto = (
        macro_automatico.detectar(datos_mtf)
        if macro_automatico.es_automatica(params) and params.get("contexto_macro_activo", True)
        else None
    )
    for idx_fila, d_ent in datos_entrada.items():
        ver_e = str(veredictos_finales.get(idx_fila, "")).upper()
        direccion_e = "COMPRA" if ver_e.startswith("COMPRA") else ("VENTA" if ver_e.startswith("VENTA") else "")
        fila_c = cuadro_est.loc[idx_fila]
        try:
            planes_entrada[idx_fila] = ee.sugerir_entrada(
                direccion=direccion_e,
                fraccionadas=permitir_frac,
                veredicto=ver_e,
                ext_atr=fila_c.get("Ext_ATR"),
                espacio=str(fila_c.get("Espacio", "") or ""),
                regimen=str(fila_c.get("Regimen", "") or ""),
                impulso=str(fila_c.get("Impulso", "") or ""),
                prob_pct=ee.leer_prob_pct(df_ejecucion.at[idx_fila, "Prob_1R"]),
                contar_probabilidad=bool(params.get("escalonar_con_probabilidad", True)),
                mercado=macro_automatico.motivo_cautela(regimen_auto, direccion_e),
                evento=eventos_macro.motivo_cautela(params, str(fila_c.get("Ticker", ""))),
                resultados=str(
                    (resultados_proximos or {}).get(str(fila_c.get("Ticker", "")).strip().upper(), {}).get("cuando", "")
                ),
                **d_ent,
            )
        except Exception:
            planes_entrada[idx_fila] = None
        # Salida escalonada: siempre acompaña al plan de entrada.
        if planes_entrada.get(idx_fila):
            try:
                planes_entrada[idx_fila]["salida"] = se.sugerir_salida(
                    direccion=direccion_e,
                    precio=d_ent.get("precio"),
                    sl=d_ent.get("sl"),
                    acciones=d_ent.get("acciones"),
                    tp=tp_entrada.get(idx_fila),
                    fraccionadas=permitir_frac,
                )
            except Exception:
                planes_entrada[idx_fila]["salida"] = None
    df_ejecucion["Entrada"] = [
        (planes_entrada.get(idx_fila) or {}).get("resumen", "-") for idx_fila in cuadro_est.index
    ]
    df_ejecucion["Salida"] = [
        ((planes_entrada.get(idx_fila) or {}).get("salida") or {}).get("resumen", "-")
        for idx_fila in cuadro_est.index
    ]
    df_ejecucion["Entrada_Plan"] = [planes_entrada.get(idx_fila) for idx_fila in cuadro_est.index]
    df_ejecucion["Resultados"] = [
        (resultados_proximos or {}).get(str(tk).strip().upper(), {}).get("texto", "-")
        for tk in df_ejecucion["Ticker"]
    ]
    return {
        "df_ejecucion": df_ejecucion,
        "gestion_riesgo_activa": gestion_riesgo_activa,
        "cap_info": cap_info_tab1,
        "sl_cfg_vivo": sl_cfg_vivo,
        "permitir_frac": permitir_frac,
    }


def calcular_kpis(
    params: dict,
    marco_activo: str,
    cuadro_est: pd.DataFrame,
    scanner_df: pd.DataFrame,
    resumen_portafolio: dict | None = None,
    datos_mtf: dict | None = None,
) -> dict:
    """Cifras de la fila de KPIs (Compras, Ventas, Líder RVOL, Riesgo / op.): mismo cálculo que la interfaz."""
    veredictos_norm = (
        cuadro_est["Veredicto"].astype(str).str.strip().str.upper()
        if "Veredicto" in cuadro_est.columns
        else pd.Series(dtype=str)
    )
    compras_accionables = cuadro_est[veredictos_norm.isin({"COMPRA", "LONG", "BUY"})]
    ventas_accionables = cuadro_est[veredictos_norm.isin({"VENTA", "SHORT", "SELL"})]
    compras_desac = cuadro_est[veredictos_norm == "COMPRA DESACELERANDO"]
    ventas_desac = cuadro_est[veredictos_norm == "VENTA DESACELERANDO"]
    accionables = cuadro_est[
        veredictos_norm.isin({"COMPRA", "LONG", "BUY", "VENTA", "SHORT", "SELL"})
    ]
    n_activas = int(len(accionables))

    lider_rvol = scanner_df.iloc[0]["Ticker"] if not scanner_df.empty else "-"
    rvol_top = scanner_df.iloc[0]["RVOL_Apertura"] if not scanner_df.empty else 0.0

    gestion_riesgo_activa = bool(params.get("gestion_riesgo_activa", True))
    capital = float(params.get("capital", 0.0) or 0.0)
    riesgo_por_op = capital * float(params.get("riesgo_pct", 0.0) or 0.0)
    cap_disp_kpi = (
        float(resumen_portafolio.get("capital_disponible_usd", capital))
        if (isinstance(resumen_portafolio, dict) and int(resumen_portafolio.get("n_abiertas", 0)) > 0)
        else None
    )

    riesgo_total = 0.0
    n_activas_con_cap = n_activas
    if gestion_riesgo_activa and n_activas > 0:
        if cap_disp_kpi is not None and isinstance(datos_mtf, dict):
            n_activas_con_cap = 0
            for _, fila_ac in accionables.iterrows():
                tk_ac = str(fila_ac.get("Ticker", "")).strip().upper()
                ver_ac = str(fila_ac.get("Veredicto", "")).strip()
                df_m_ac = datos_mtf.get(tk_ac, {}).get(marco_activo) if isinstance(datos_mtf.get(tk_ac), dict) else None
                px_ac, atr_ac = 0.0, 0.0
                if isinstance(df_m_ac, pd.DataFrame) and not df_m_ac.empty:
                    if "Close" in df_m_ac.columns:
                        s_c = pd.to_numeric(df_m_ac["Close"], errors="coerce").dropna()
                        if not s_c.empty:
                            px_ac = float(s_c.iloc[-1])
                    for col_a in ("ATR", "ATR_14"):
                        if col_a in df_m_ac.columns:
                            s_a = pd.to_numeric(df_m_ac[col_a], errors="coerce").dropna()
                            if not s_a.empty and float(s_a.iloc[-1]) > 0.0:
                                atr_ac = float(s_a.iloc[-1])
                                break
                orb_h_ac, orb_l_ac = None, None
                df_5m_ac = datos_mtf.get(tk_ac, {}).get("5m") if isinstance(datos_mtf.get(tk_ac), dict) else None
                if isinstance(df_5m_ac, pd.DataFrame) and not df_5m_ac.empty:
                    try:
                        fechas_5m_ac = (
                            df_5m_ac["Fecha"]
                            if "Fecha" in df_5m_ac.columns
                            else pd.Series(df_5m_ac.index.date, index=df_5m_ac.index)
                        )
                        orb_df_ac = df_5m_ac[
                            fechas_5m_ac == fechas_5m_ac.max()
                        ].between_time("09:30", "09:44")
                        if not orb_df_ac.empty:
                            orb_h_ac = float(orb_df_ac["High"].max())
                            orb_l_ac = float(orb_df_ac["Low"].min())
                    except Exception:
                        pass
                calc_ac = recalcular_fila_ejecucion(
                    precio=px_ac,
                    atr=atr_ac,
                    veredicto=ver_ac,
                    df_marco=df_m_ac,
                    orb_high=orb_h_ac,
                    orb_low=orb_l_ac,
                    params=params,
                    capital_disponible=cap_disp_kpi,
                )
                if calc_ac.get("accionable") and calc_ac.get("riesgo_usd") is not None:
                    riesgo_total += float(calc_ac["riesgo_usd"])
                    n_activas_con_cap += 1
        elif "Riesgo_USD" in accionables.columns:
            serie_r = pd.to_numeric(accionables["Riesgo_USD"], errors="coerce").dropna()
            riesgo_total = (
                float(serie_r.sum())
                if not serie_r.empty
                else float(n_activas * riesgo_por_op)
            )
        else:
            riesgo_total = float(n_activas * riesgo_por_op)
    pct_cta = (riesgo_total / capital) * 100.0 if (gestion_riesgo_activa and capital > 0.0) else 0.0
    return {
        "compras": int(len(compras_accionables)),
        "ventas": int(len(ventas_accionables)),
        "compras_desacelerando": int(len(compras_desac)),
        "ventas_desacelerando": int(len(ventas_desac)),
        "n_activas": n_activas,
        "n_activas_con_capital": int(n_activas_con_cap),
        "lider_rvol": lider_rvol,
        "rvol_top": rvol_top,
        "gestion_riesgo_activa": gestion_riesgo_activa,
        "riesgo_por_op": riesgo_por_op,
        "riesgo_total": riesgo_total,
        "pct_cta": pct_cta,
        "cap_disp_kpi": cap_disp_kpi,
    }


def etiquetas_prob_y_espacio(params: dict, modelo_calibracion: dict | None = None) -> dict:
    """Títulos y ayudas de las columnas «Prob. Éxito» y «Espacio» según +R, método de 1R y calibración."""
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
    equil_pct_col = calcular_equilibrio_pct(obj_r_col_num)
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
        "- **N** es el número de señales del rango de confluencia: con N pequeño el resultado es poco fiable. "
        "Al lado se indica la **fiabilidad** según N: 🟢 muy alta (300 o más) · 🟢 alta (100–299) · "
        "🟡 media (30–99) · 🟠 baja (15–29) · 🔴 muy baja (menos de 15)."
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
            "- Muestra **XX% (N=... · fiabilidad)** cuando el calibrador tiene suficientes señales resueltas.\n"
            f"{leyenda_prob_5}\n"
            "- Si desactivas **💼 Gestión de Riesgo**, el objetivo **+R** se toma de **Objetivo (+R)** en **Señales y Calibración** (con 1R = **ATR + Piso mínimo**)."
        )
    else:
        help_espacio_col = (
            f"Camino libre en múltiplos de **R** hacia **{etq_r_esp}** antes del próximo soporte/resistencia clave "
            f"(Gestión de Riesgo desactivada: **+R** tomado de **Objetivo (+R)** y **1R** con **{cfg_r_col['metodo_sl']}** en **Señales y Calibración**):\n"
            f"- **Libre**: recorrido despejado hasta **{etq_r_esp}**.\n"
            "- **X.XR (...) / Cerca: X.XR (...)**: distancia en **R** al obstáculo más cercano."
        )
        help_prob_col = (
            f"Probabilidad calibrada de alcanzar **{etq_r_col}** antes de **-1R**, "
            f"tomando **+R** desde **Objetivo (+R)** y **1R** con **{cfg_r_col['metodo_sl']}** en **Señales y Calibración** (Gestión de Riesgo desactivada).\n"
            "- Muestra **XX% (N=... · fiabilidad)** cuando el calibrador tiene suficientes señales resueltas.\n"
            f"{leyenda_prob_5}"
        )
    return {
        "cfg_r_col": cfg_r_col,
        "etq_r_esp": etq_r_esp,
        "etq_r_col": etq_r_col,
        "metodo_sl_col": metodo_sl_col,
        "etq_metodo_col": etq_metodo_col,
        "obj_r_col_num": obj_r_col_num,
        "equil_pct_col": equil_pct_col,
        "lbl_prob_col": lbl_prob_col,
        "lbl_espacio_col": lbl_espacio_col,
        "leyenda_prob_5": leyenda_prob_5,
        "help_espacio_col": help_espacio_col,
        "help_prob_col": help_prob_col,
    }
