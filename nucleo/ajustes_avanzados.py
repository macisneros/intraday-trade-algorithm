"""🔧 Ajustes Avanzados de un marco: validación, valores efectivos y guardado, sin Streamlit.

Los ajustes avanzados son propios de cada marco y se guardan en tres sitios, igual que la barra lateral:
- `config_por_marco[marco]`: lo que eligió el usuario (cada casilla tal cual, aunque su interruptor
  maestro esté apagado; el umbral es la posición del slider).
- `eval_por_marco[marco]`: lo que usa el motor para evaluar ese marco: valores efectivos (la casilla
  solo cuenta si su maestro está encendido), la elección «_guardado» y el estado de la ponderación y
  de la búsqueda en 1D (`estado_ui`), que el evaluador lee antes que los parámetros.
- Los valores de primer nivel, si el marco es el que se está viendo en la interfaz.

Este módulo NO importa streamlit ni ui/.
"""
from __future__ import annotations

import copy

MARCOS = ("5m", "15m", "1h", "4h", "1D", "1W")
UMBRAL_CONFLUENCIA_DEFAULT = 7.0  # mismo valor que ui/sidebar_riesgo_macro.py

# clave: (tipo, mínimo, máximo, paso) u opciones. Mismos límites que los controles de Streamlit.
CAMPOS: dict[str, tuple] = {
    # Umbral de Confluencia
    "usar_umbral_personalizado": ("bool",),
    "umbral_veredicto": ("float", 2.0, 10.0, 0.25),
    # Combustible y Ruptura (RVOL / ORB)
    "filtros_combustible_activos": ("bool",),
    "rvol_min_senal": ("float", 0.5, 3.0, 0.05),
    "rvol_min_ruptura": ("float", 0.8, 4.0, 0.05),
    "rango_orb_min_pct": ("float", 0.05, 1.5, 0.05),
    # Mercado lateral, anti-chasing y saltos
    "chasing_chop_activo": ("bool",),
    "filtro_regimen_chop": ("bool",),
    "filtro_anti_chasing": ("bool",),
    "max_ext_vwap_atr": ("float", 1.0, 5.0, 0.25),
    "etiqueta_neutral_lateral": ("bool",),
    "ignorar_saltos_indicadores": ("bool",),
    # Moduladores de Confluencia (y Sesgo)
    "moduladores_confluencia_activos": ("bool",),
    "mod_confluencia_regimen": ("bool",),
    "mod_confluencia_setup": ("bool",),
    "mod_confluencia_rvol": ("bool",),
    "mod_confluencia_ext_espacio": ("bool",),
    # Espacio a niveles clave y calidad de vela
    "espacio_niveles_activo": ("bool",),
    "filtro_espacio_niveles": ("bool",),
    "espacio_min_tp_pct": ("float", 20.0, 95.0, 5.0),
    "espacio_incluir_orb": ("bool",),
    "espacio_solo_con_veredicto": ("bool",),
    "filtro_calidad_vela": ("bool",),
    # Alineación Multi-Timeframe (MTF)
    "exigir_alineacion_mtf": ("bool",),
    "mtf_modo_seleccion": ("opcion", ("Automático", "Manual")),
    "marcos_consenso_mtf": ("marcos",),
    "consenso_mtf_estricto": ("bool",),
    # Ponderación de Confluencia
    "ponderacion_personalizada_activa": ("bool",),
    "peso_estrategias": ("float", 0.0, 1.0, 0.05),
    "peso_indicadores": ("float", 0.0, 1.0, 0.05),
    "peso_flujo": ("float", 0.0, 1.0, 0.05),
    # Búsqueda direccional en 1D
    "busqueda_direccional_1d": ("bool",),
    "modo_busqueda_1d": ("opcion", ("Solo compras", "Solo ventas", "A favor de 1D")),
    # Agotamiento de Tendencia (Salidas)
    "deteccion_agotamiento_activa": ("bool",),
    "deteccion_desaceleracion_activa": ("bool",),
    "sensibilidad_desaceleracion": ("opcion", ("Sensible", "Balanceada", "Alta precisión")),
    "absorcion_impulso_activa": ("bool",),
    "pausa_sana_impulso_activa": ("bool",),
    "desac_al_bajar_umbral": ("bool",),
    "desac_umbral_bajar": ("float", 2.0, 9.5, 0.25),
    "desac_salida_personalizada_activa": ("bool",),
    "desac_salida_por_confluencia": ("bool",),
    "desac_umbral_confluencia_salida": ("float", 0.0, 10.0, 0.25),
    "desac_salida_por_impulso": ("bool",),
    "desac_umbral_impulso_salida": ("float", 0.0, 100.0, 1.0),
    "deteccion_divergencia_activa": ("bool",),
    # Confirmación de señales (anti-parpadeo)
    "confirmacion_senales_activa": ("bool",),
    "confirmacion_entrada_activa": ("bool",),
    "confirmacion_entrada_velas": ("int", 2, 5, 1),
    "confirmacion_quiebre_activa": ("bool",),
    "confirmacion_quiebre_velas": ("int", 2, 5, 1),
    "histeresis_activa": ("bool",),
    "histeresis_umbral_mantener": ("float", 1.0, 9.5, 0.25),
}

# Valores por defecto (los mismos que usa la barra lateral cuando aún no hay nada guardado).
DEFECTOS: dict = {
    "usar_umbral_personalizado": False,
    "umbral_veredicto": UMBRAL_CONFLUENCIA_DEFAULT,
    "filtros_combustible_activos": False,
    "rvol_min_senal": 1.10,
    "rvol_min_ruptura": 1.25,
    "rango_orb_min_pct": 0.25,
    "filtro_regimen_chop": True,
    "filtro_anti_chasing": True,
    "max_ext_vwap_atr": 2.5,
    "etiqueta_neutral_lateral": False,
    "ignorar_saltos_indicadores": False,
    "mod_confluencia_regimen": True,
    "mod_confluencia_setup": True,
    "mod_confluencia_rvol": True,
    "mod_confluencia_ext_espacio": True,
    "filtro_espacio_niveles": True,
    "espacio_min_tp_pct": 50.0,
    "espacio_min_atr": 1.5,
    "espacio_incluir_orb": True,
    "espacio_solo_con_veredicto": False,
    "filtro_calidad_vela": True,
    "exigir_alineacion_mtf": True,
    "mtf_modo_seleccion": "Automático",
    "marcos_consenso_mtf": ["5m", "15m", "1h"],
    "consenso_mtf_estricto": True,
    "ponderacion_personalizada_activa": False,
    "peso_estrategias": 0.5,
    "peso_indicadores": 0.3,
    "peso_flujo": 0.2,
    "busqueda_direccional_1d": False,
    "modo_busqueda_1d": "Solo compras",
    "deteccion_agotamiento_activa": True,
    "deteccion_desaceleracion_activa": True,
    "sensibilidad_desaceleracion": "Balanceada",
    "absorcion_impulso_activa": True,
    "pausa_sana_impulso_activa": True,
    "desac_al_bajar_umbral": False,
    "desac_umbral_bajar": 7.0,
    "desac_salida_personalizada_activa": False,
    "desac_salida_por_confluencia": True,
    "desac_umbral_confluencia_salida": 2.0,
    "desac_salida_por_impulso": True,
    "desac_umbral_impulso_salida": 20.0,
    "deteccion_divergencia_activa": True,
    "confirmacion_entrada_activa": False,
    "confirmacion_entrada_velas": 2,
    "confirmacion_quiebre_activa": False,
    "confirmacion_quiebre_velas": 2,
    "histeresis_activa": False,
    "histeresis_umbral_mantener": 4.0,
}

# Casillas con interruptor maestro: el motor usa «maestro y casilla»; se guarda también la casilla tal cual.
_CON_MAESTRO = {
    "filtro_regimen_chop": "chasing_chop_activo",
    "filtro_anti_chasing": "chasing_chop_activo",
    "etiqueta_neutral_lateral": "chasing_chop_activo",
    "ignorar_saltos_indicadores": "chasing_chop_activo",
    "mod_confluencia_regimen": "moduladores_confluencia_activos",
    "mod_confluencia_setup": "moduladores_confluencia_activos",
    "mod_confluencia_rvol": "moduladores_confluencia_activos",
    "mod_confluencia_ext_espacio": "moduladores_confluencia_activos",
    "filtro_espacio_niveles": "espacio_niveles_activo",
    "espacio_incluir_orb": "espacio_niveles_activo",
    "espacio_solo_con_veredicto": "espacio_niveles_activo",
    "filtro_calidad_vela": "espacio_niveles_activo",
    "deteccion_desaceleracion_activa": "deteccion_agotamiento_activa",
    "deteccion_divergencia_activa": "deteccion_agotamiento_activa",
    "confirmacion_entrada_activa": "confirmacion_senales_activa",
    "confirmacion_quiebre_activa": "confirmacion_senales_activa",
    "histeresis_activa": "confirmacion_senales_activa",
}


class ErrorAvanzados(ValueError):
    def __init__(self, errores: dict[str, str]):
        super().__init__("; ".join(f"{k}: {v}" for k, v in errores.items()))
        self.errores = errores


def _validar(spec: tuple, valor):
    tipo = spec[0]
    if tipo == "bool":
        if not isinstance(valor, bool):
            raise ValueError("debe ser verdadero o falso")
        return valor
    if tipo == "opcion":
        if valor not in spec[1]:
            raise ValueError(f"valores válidos: {', '.join(spec[1])}")
        return valor
    if tipo == "marcos":
        if not isinstance(valor, (list, tuple)) or any(m not in MARCOS for m in valor):
            raise ValueError(f"lista de marcos válidos: {', '.join(MARCOS)}")
        limpios = [m for m in MARCOS if m in valor]
        if not limpios:
            raise ValueError("elige al menos un marco para el consenso MTF")
        return limpios
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        raise ValueError("debe ser un número")
    num = float(valor)
    if num != num or num in (float("inf"), float("-inf")):
        raise ValueError("debe ser un número finito")
    _, minimo, maximo, paso = spec
    if num < minimo - 1e-9 or num > maximo + 1e-9:
        raise ValueError(f"debe estar entre {minimo:g} y {maximo:g}")
    pasos = (num - minimo) / paso
    if abs(pasos - round(pasos)) > 1e-6:
        raise ValueError(f"debe ir en pasos de {paso:g}")
    if tipo == "int":
        return int(round(num))
    return round(num, 6)


def validar(cambios: dict | None) -> dict:
    errores: dict[str, str] = {}
    ok: dict = {}
    for k, v in (cambios or {}).items():
        spec = CAMPOS.get(k)
        if spec is None:
            errores[k] = "este ajuste no es de 🔧 Ajustes Avanzados"
            continue
        try:
            ok[k] = _validar(spec, v)
        except ValueError as e:
            errores[k] = str(e)
    if errores:
        raise ErrorAvanzados(errores)
    return ok


def _maestros_por_defecto(v: dict) -> dict:
    """Interruptores maestros sin valor guardado: encendidos si alguna de sus casillas lo está (como Streamlit)."""
    v = dict(v)
    v.setdefault(
        "chasing_chop_activo",
        bool(v["filtro_anti_chasing"] or v["filtro_regimen_chop"] or v.get("ignorar_saltos_indicadores")),
    )
    v.setdefault(
        "moduladores_confluencia_activos",
        any(v[k] for k in ("mod_confluencia_regimen", "mod_confluencia_setup", "mod_confluencia_rvol", "mod_confluencia_ext_espacio")),
    )
    v.setdefault(
        "espacio_niveles_activo",
        bool(v["filtro_calidad_vela"] or v["filtro_espacio_niveles"] or v["espacio_solo_con_veredicto"]),
    )
    v.setdefault(
        "confirmacion_senales_activa", bool(v["confirmacion_entrada_activa"] or v["confirmacion_quiebre_activa"])
    )
    return v


def _sanear(clave: str, valor):
    """El valor guardado si sirve; si se sale de los límites, el límite; si no se entiende, None."""
    spec = CAMPOS[clave]
    tipo = spec[0]
    if tipo == "bool":
        return valor if isinstance(valor, bool) else (bool(valor) if isinstance(valor, int) and valor in (0, 1) else None)
    if tipo == "opcion":
        return valor if valor in spec[1] else None
    if tipo == "marcos":
        return [m for m in valor if m in MARCOS] if isinstance(valor, (list, tuple)) else None
    if isinstance(valor, bool):
        return None
    try:
        num = float(valor)
    except (TypeError, ValueError):
        return None
    if num != num:
        return None
    num = min(max(num, spec[1]), spec[2])
    return int(num) if tipo == "int" else num


def valores_de_marco(cfg: dict, marco: str) -> dict:
    """Lo elegido para `marco` (formato de config_por_marco), con lo de primer nivel y los valores por
    defecto como respaldo. La ponderación y la búsqueda en 1D se toman del estado del evaluador del marco
    si existe, porque es lo que el motor usa."""
    from nucleo import config_por_marco

    por_marco = config_por_marco.normalizar(cfg.get(config_por_marco.CLAVE_CFG)).get(str(marco)) or {}
    nivel_superior = {k: cfg[k] for k in (*CAMPOS, "espacio_min_atr", "umbral_confluencia_habilitado") if k in cfg}
    if "umbral_slider_guardado" in cfg:
        nivel_superior["umbral_veredicto"] = cfg["umbral_slider_guardado"]
    for k in _CON_MAESTRO:
        k_g = f"{k}_guardado"
        if k_g in cfg:
            nivel_superior[k] = cfg[k_g]
    guardado = {
        **nivel_superior,
        **por_marco,
    }
    base = {**DEFECTOS, **guardado}
    v = {k: copy.deepcopy(base[k]) for k in (*DEFECTOS, *[c for c in CAMPOS if c in base]) if k in base}
    if "usar_umbral_personalizado" not in guardado:
        v["usar_umbral_personalizado"] = bool(guardado.get("umbral_confluencia_habilitado", False))
    est = (config_por_marco.normalizar_eval(cfg.get(config_por_marco.CLAVE_EVAL)).get(str(marco)) or {}).get("estado_ui") or {}
    for clave_ui, clave in _ESTADO_UI.items():
        if clave_ui in est:
            v[clave] = copy.deepcopy(est[clave_ui])
    for k in CAMPOS:
        if k not in v:
            continue
        limpio = _sanear(k, v[k])
        if limpio is not None:
            v[k] = limpio
        elif k in DEFECTOS:
            v[k] = copy.deepcopy(DEFECTOS[k])
        else:
            del v[k]  # un interruptor maestro: se deduce de sus casillas
    v = _maestros_por_defecto(v)
    v["desac_umbral_impulso_salida"] = float(int(round(v["desac_umbral_impulso_salida"])))
    # Al menos uno: sin ninguno, exigir MTF en Manual bloquearía todas las señales. En Manual, además, en orden.
    lista = v["marcos_consenso_mtf"] or list(DEFECTOS["marcos_consenso_mtf"])
    v["marcos_consenso_mtf"] = [m for m in MARCOS if m in lista] if v["mtf_modo_seleccion"] == "Manual" else lista
    return {k: v[k] for k in CAMPOS}


# Claves del estado de la interfaz que el evaluador lee antes que los parámetros.
_ESTADO_UI = {
    "chk_ponderacion_score": "ponderacion_personalizada_activa",
    "slider_peso_est": "peso_estrategias",
    "slider_peso_ind": "peso_indicadores",
    "slider_peso_flujo": "peso_flujo",
    "busqueda_direccional_1d_cb": "busqueda_direccional_1d",
    "modo_busqueda_1d_radio": "modo_busqueda_1d",
}


def params_efectivos(v: dict, espacio_min_atr: float = 1.5) -> dict:
    """Parámetros tal como los entrega la barra lateral (`render_ajustes_avanzados`) a partir de lo elegido."""
    p: dict = {}
    usar = bool(v["usar_umbral_personalizado"])
    p["usar_umbral_personalizado"] = usar
    p["umbral_confluencia_habilitado"] = usar
    p["umbral_veredicto"] = float(v["umbral_veredicto"]) if usar else UMBRAL_CONFLUENCIA_DEFAULT
    p["umbral_slider_guardado"] = float(v["umbral_veredicto"])
    for k in ("filtros_combustible_activos", "rvol_min_senal", "rvol_min_ruptura", "rango_orb_min_pct"):
        p[k] = v[k]
    for maestro in ("chasing_chop_activo", "moduladores_confluencia_activos", "espacio_niveles_activo"):
        p[maestro] = bool(v[maestro])
    p["max_ext_vwap_atr"] = float(v["max_ext_vwap_atr"])
    for k, maestro in _CON_MAESTRO.items():
        p[k] = bool(v[maestro] and v[k])
        p[f"{k}_guardado"] = bool(v[k])
    p["mult_estructura_activo"] = bool(p["mod_confluencia_regimen"] or p["mod_confluencia_setup"])
    p["espacio_min_tp_pct"] = float(v["espacio_min_tp_pct"])
    p["espacio_min_atr"] = float(espacio_min_atr)
    for k in (
        "exigir_alineacion_mtf", "mtf_modo_seleccion", "consenso_mtf_estricto",
        "ponderacion_personalizada_activa", "peso_estrategias", "peso_indicadores", "peso_flujo",
        "busqueda_direccional_1d", "modo_busqueda_1d", "sensibilidad_desaceleracion", "desac_al_bajar_umbral",
        "pausa_sana_impulso_activa", "desac_salida_personalizada_activa", "desac_salida_por_confluencia",
        "desac_salida_por_impulso",
    ):
        p[k] = copy.deepcopy(v[k])
    p["marcos_consenso_mtf"] = list(v["marcos_consenso_mtf"])
    p["deteccion_agotamiento_activa"] = bool(v["deteccion_agotamiento_activa"])
    p["absorcion_impulso_activa"] = bool(v["absorcion_impulso_activa"])
    p["absorcion_en_ventas"] = bool(v["absorcion_impulso_activa"])
    p["desac_umbral_bajar"] = float(v["desac_umbral_bajar"])
    p["desac_umbral_confluencia_salida"] = float(v["desac_umbral_confluencia_salida"])
    p["desac_umbral_impulso_salida"] = float(v["desac_umbral_impulso_salida"])
    p["confirmacion_senales_activa"] = bool(v["confirmacion_senales_activa"])
    p["confirmacion_entrada_velas"] = int(v["confirmacion_entrada_velas"])
    p["confirmacion_quiebre_velas"] = int(v["confirmacion_quiebre_velas"])
    p["histeresis_umbral_mantener"] = float(v["histeresis_umbral_mantener"])
    return p


def valores_guardados(v: dict, espacio_min_atr: float = 1.5) -> dict:
    """Formato de config_por_marco (y del primer nivel del archivo): lo elegido, con los derivados que
    Streamlit guarda junto (umbral habilitado, multiplicador de estructura y absorción en ventas)."""
    p = params_efectivos(v, espacio_min_atr)
    g = {k: copy.deepcopy(v[k]) for k in CAMPOS}
    g["umbral_confluencia_habilitado"] = bool(v["usar_umbral_personalizado"])
    g["mult_estructura_activo"] = p["mult_estructura_activo"]
    g["absorcion_en_ventas"] = p["absorcion_en_ventas"]
    g["espacio_min_atr"] = float(espacio_min_atr)
    return g


def estado_ui(v: dict) -> dict:
    return {clave_ui: copy.deepcopy(v[clave]) for clave_ui, clave in _ESTADO_UI.items()}


def fijar_otros_marcos(cfg: dict, marco_vigente: str) -> None:
    """Da su propia entrada a los marcos que aún no la tienen, con lo que se ve ahora en ellos.

    Hasta tenerla siguen los valores de primer nivel, que son los del marco a la vista: sin esto, cambiar algo en
    él lo cambiaría también en los demás (recién instalada la app o tras restablecer)."""
    from nucleo import config_por_marco

    alm = config_por_marco.normalizar(cfg.get(config_por_marco.CLAVE_CFG))
    ev = config_por_marco.normalizar_eval(cfg.get(config_por_marco.CLAVE_EVAL))
    for m in MARCOS:
        if m != marco_vigente and (m not in alm or m not in ev):
            aplicar_a_config(cfg, m, {}, marco_vigente=marco_vigente)


def aplicar_a_config(cfg: dict, marco: str, cambios: dict, *, marco_vigente: str, foto: bool = False) -> dict:
    """Aplica `cambios` (ya validados) al marco en `cfg` (archivo o params de la foto). Devuelve lo elegido."""
    from nucleo import config_por_marco

    if cambios and marco == marco_vigente:
        fijar_otros_marcos(cfg, marco_vigente)
    v = {**valores_de_marco(cfg, marco), **copy.deepcopy(cambios)}
    alm = config_por_marco.normalizar(cfg.get(config_por_marco.CLAVE_CFG))
    if marco not in alm:
        alm[marco] = {k: copy.deepcopy(cfg[k]) for k in config_por_marco.CLAVES_POR_MARCO if k in cfg}
    atr = float(alm[marco].get("espacio_min_atr", cfg.get("espacio_min_atr", 1.5)) or 1.5)
    guardados = {k: x for k, x in valores_guardados(v, atr).items() if k in config_por_marco.CLAVES_POR_MARCO}
    alm[marco].update(guardados)
    cfg[config_por_marco.CLAVE_CFG] = alm

    efectivos = params_efectivos(v, atr)
    ev = config_por_marco.normalizar_eval(cfg.get(config_por_marco.CLAVE_EVAL))
    ent = ev.get(marco) or {"params": {}, "estado_ui": {}}
    ent["params"].update(copy.deepcopy(efectivos))
    # Su Stop también: si falta, el motor evaluaría este marco con el del que está a la vista.
    for k in config_por_marco.CLAVES_STOP:
        if k in alm[marco]:
            ent["params"].setdefault(k, copy.deepcopy(alm[marco][k]))
    ent["estado_ui"] = {**(ent.get("estado_ui") or {}), **estado_ui(v)}
    ev[marco] = ent
    cfg[config_por_marco.CLAVE_EVAL] = ev
    if marco == marco_vigente:
        # El archivo guarda lo elegido; la foto del motor, lo que entrega la barra lateral.
        cfg.update(copy.deepcopy(efectivos if foto else guardados))
    return v
