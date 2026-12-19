"""Ajustes propios de cada marco temporal.

Los ajustes que cambian cómo se evalúa una señal o dónde va el stop se guardan por marco: al cambiar
de marco, la barra lateral carga los de ese marco. También son por marco los activos y el tipo de
señal de las notificaciones. Lo demás (capital, riesgo, activos del radar, canales de notificación,
macro, vistas...) es compartido.

Se apoya en la misma maquinaria que los presets (Chunckies): `PresetManager.extraer_datos_secciones`
captura los valores en el formato que espera `aplicar_parche_a_session_state` para devolverlos a la
barra lateral, así ningún ajuste se traduce mal.
"""

from __future__ import annotations

import copy

import streamlit as st

from ui.presets_manager import SECCIONES_PRESET, PresetManager

# Secciones de evaluación: completas, por marco.
SECCIONES_EVALUACION = (
    "umbral",
    "combustible",
    "chasing_chop",
    "moduladores",
    "vela_espacio",
    "mtf",
    "ponderacion",
    "busqueda_1d",
    "desaceleracion",
    "confirmacion",
)
# De la gestión de riesgo, solo el stop y el R:R son por marco (capital, % de riesgo, exposición y
# límites de pérdida son tuyos, no del marco).
CLAVES_STOP = (
    "ratio_rr",
    "metodo_sl",
    "mult_atr_sl",
    "piso_sl_pct",
    "piso_sl_valor",
    "tipo_piso_sl",
    "sl_pct_fijo",
    "lookback_estructura_sl",
    "mult_rango_sl",
    "delta_sl_pct",
    "delta_sl_valor",
    "tipo_delta_sl",
)
SECCIONES_APLICAR = (*SECCIONES_EVALUACION, "riesgo")
CLAVES_POR_MARCO = frozenset(
    [c for sec in SECCIONES_EVALUACION for c in SECCIONES_PRESET[sec]["claves"]] + list(CLAVES_STOP)
)

CLAVE_CFG = "config_por_marco"
# Parámetros de evaluación de cada marco tal como los usa el motor ({marco: {"params", "estado_ui"}}):
# con ellos evalúa los marcos vigilados que no se están viendo.
CLAVE_EVAL = "eval_por_marco"
_SS_EVAL = "_eval_por_marco"
_SS_ALMACEN = "_cfg_por_marco"
_SS_MARCO_ACTIVO = "_cfg_por_marco_activo"
_SS_ULTIMOS_PARAMS = "_cfg_por_marco_ultimos_params"
_SS_AVISO = "_cfg_por_marco_aviso"

# Activos y tipo de señal de las notificaciones de cada marco (señales, desaceleración y divergencia).
# Las posiciones, los favoritos, los canales y el topic son comunes.
CLAVES_NTFY_MARCO = (
    "ntfy_alcance",
    "ntfy_tipo_senal",
    "ntfy_tickers_especificos",
    "ntfy_reglas_tickers",
    "ntfy_desac_alcance",
    "ntfy_desac_tipo",
    "ntfy_desac_tickers",
    "ntfy_diverg_alcance",
    "ntfy_diverg_tipo",
    "ntfy_diverg_tickers",
    # Qué se avisa en cada marco vigilado: señales y/o movimientos fuertes (con su dirección y activos).
    "ntfy_alertar_senales",
    "ntfy_mov_activo",
    "ntfy_mov_direccion",
    "ntfy_mov_alcance",
    "ntfy_mov_tickers",
)
_CLAVES_DIRECTAS = (
    "ntfy_desac_",
    "ntfy_diverg_",
    "ntfy_alertar_senales",
    "ntfy_mov_activo",
    "ntfy_mov_direccion",
    "ntfy_mov_alcance",
    "ntfy_mov_tickers",
)
CLAVE_NTFY = "ntfy_por_marco"
_SS_NTFY = "_ntfy_por_marco"


def normalizar(raw) -> dict:
    """{marco: {clave: valor}} solo con claves por marco (descarta lo que no lo sea)."""
    if not isinstance(raw, dict):
        return {}
    limpio: dict = {}
    for marco, valores in raw.items():
        if isinstance(valores, dict):
            limpio[str(marco)] = {k: copy.deepcopy(v) for k, v in valores.items() if k in CLAVES_POR_MARCO}
    return limpio


def es_clave_eval(clave: str) -> bool:
    """Parámetro de evaluación propio del marco: los por marco y sus valores derivados (p. ej. el umbral
    o los filtros «guardados» mientras su interruptor maestro está apagado)."""
    clave = str(clave)
    if clave in CLAVES_POR_MARCO or clave == "umbral_slider_guardado":
        return True
    return clave.endswith("_guardado") and clave[: -len("_guardado")] in CLAVES_POR_MARCO


def normalizar_eval(raw) -> dict:
    if not isinstance(raw, dict):
        return {}
    limpio: dict = {}
    for marco, ent in raw.items():
        if isinstance(ent, dict) and isinstance(ent.get("params"), dict):
            limpio[str(marco)] = {
                "params": {k: copy.deepcopy(v) for k, v in ent["params"].items() if es_clave_eval(k)},
                "estado_ui": dict(ent.get("estado_ui") or {}),
            }
    return limpio


def _estado_ui_actual() -> dict:
    from ui import retro_background

    return {
        k: copy.deepcopy(st.session_state[k])
        for k in retro_background.CLAVES_ESTADO_EVALUADOR
        if k in st.session_state and not str(k).startswith("_")
    }


def _almacen_eval() -> dict:
    alm = st.session_state.get(_SS_EVAL)
    if not isinstance(alm, dict):
        alm = normalizar_eval((st.session_state.get("cfg_inicial") or {}).get(CLAVE_EVAL))
        st.session_state[_SS_EVAL] = alm
    return alm


def marcos_sin_ajustes_motor(marcos) -> list[str]:
    """Marcos sin parámetros de evaluación guardados (el motor no puede evaluarlos todavía)."""
    alm = _almacen_eval()
    actual = st.session_state.get("radio_marco_global")
    return [m for m in marcos if m not in alm and m != actual]


def normalizar_ntfy(raw) -> dict:
    if not isinstance(raw, dict):
        return {}
    return {
        str(m): {k: copy.deepcopy(v) for k, v in ent.items() if k in CLAVES_NTFY_MARCO}
        for m, ent in raw.items()
        if isinstance(ent, dict)
    }


def _almacen_ntfy() -> dict:
    alm = st.session_state.get(_SS_NTFY)
    if not isinstance(alm, dict):
        alm = normalizar_ntfy((st.session_state.get("cfg_inicial") or {}).get(CLAVE_NTFY))
        st.session_state[_SS_NTFY] = alm
    return alm


def _aplicar_ntfy(valores: dict) -> None:
    """Pone en 🔔 Notificaciones los activos y el tipo de señal de un marco."""
    ss = st.session_state
    alcance = str(valores.get("ntfy_alcance") or "General")
    reglas = valores.get("ntfy_reglas_tickers")
    reglas = dict(reglas) if isinstance(reglas, dict) else {}
    especificos = [str(t).strip().upper() for t in (valores.get("ntfy_tickers_especificos") or []) if str(t).strip()]
    for t in especificos:
        reglas.setdefault(t, "Ambas")
    ss["ntfy_alcance_radio"] = alcance
    ss["ntfy_tipo_senal_radio"] = str(valores.get("ntfy_tipo_senal") or "Ambas")
    ss["ntfy_reglas_tickers"] = reglas
    ss["ntfy_tickers_especificos"] = list(reglas)
    for estado, widget, legado, regla in (
        ("_ntfy_compra_sel", "ui_ntfy_solo_compra", "ntfy_solo_compra_tickers", "Solo COMPRA"),
        ("_ntfy_venta_sel", "ui_ntfy_solo_venta", "ntfy_solo_venta_tickers", "Solo VENTA"),
        ("_ntfy_ambas_sel", "ui_ntfy_ambas", "ntfy_ambas_tickers", "Ambas"),
    ):
        lista = [t for t, r in reglas.items() if r == regla]
        ss[estado] = list(lista)
        ss[widget] = list(lista)
        ss[legado] = list(lista)
    ss["ntfy_aviso_duplicado"] = ""
    for k in CLAVES_NTFY_MARCO:
        if k.startswith(_CLAVES_DIRECTAS) and k in valores:
            ss[k] = copy.deepcopy(valores[k])


def migrar_ntfy(cfg: dict, marco: str) -> None:
    """Una vez por sesión, antes de dibujar 🔔 Notificaciones: completa lo que le falte a cada marco
    para que lleguen los mismos avisos que antes. Las señales se avisan en los marcos que ya se vigilaban
    (si «Alertar señales» estaba encendido) y los movimientos fuertes en los marcos donde se medían; esos
    marcos pasan a estar vigilados."""
    from ui import alcances_avisos, movimientos_fuertes
    from ui.sidebar_helpers import OPCIONES_MARCO

    ss = st.session_state
    if ss.get("_ntfy_por_marco_migrado"):
        return
    ss["_ntfy_por_marco_migrado"] = True
    mov = movimientos_fuertes.normalizar_config(cfg)
    for k, v in mov.items():
        ss.setdefault(k, copy.deepcopy(v))
    alm = _almacen_ntfy()
    if alm and all("ntfy_mov_activo" in e and "ntfy_alertar_senales" in e for e in alm.values()):
        return
    base = {k: cfg.get(k) for k in ("ntfy_alcance", "ntfy_tipo_senal", "ntfy_tickers_especificos", "ntfy_reglas_tickers")}
    base.update(
        {k: v for k, v in alcances_avisos.normalizar_config(cfg).items() if k.startswith(("ntfy_desac_", "ntfy_diverg_"))}
    )
    vigilados = [m for m in (cfg.get("ntfy_marcos_vigilados") or []) if m in OPCIONES_MARCO] or [marco]
    senales = bool(cfg.get("ntfy_alertar_senales", True))
    marcos_mov = list(mov["ntfy_mov_marcos"]) if mov["ntfy_mov_activo"] else []
    for m in OPCIONES_MARCO:
        ent = alm.setdefault(m, {})
        for k, v in base.items():
            if v is not None:
                ent.setdefault(k, copy.deepcopy(v))
        ent.setdefault("ntfy_alertar_senales", senales and m in vigilados)
        ent.setdefault("ntfy_mov_activo", m in marcos_mov)
        for k in ("ntfy_mov_direccion", "ntfy_mov_alcance", "ntfy_mov_tickers"):
            ent.setdefault(k, copy.deepcopy(mov[k]))
    juntos = set(vigilados) | set(marcos_mov)
    ss["ntfy_marcos_vigilados"] = [m for m in OPCIONES_MARCO if m in juntos]
    _aplicar_ntfy(alm.get(marco) or {})


def valor_ntfy_de_marco(marco: str, clave: str, defecto=None):
    """Valor guardado de un ajuste de notificación de otro marco (el actual vive en la barra lateral)."""
    return (_almacen_ntfy().get(str(marco)) or {}).get(clave, defecto)


def _capturar(params: dict, secciones=SECCIONES_APLICAR) -> dict:
    """Valores actuales de las secciones (formato de presets), tomados de params y de la barra lateral."""
    return PresetManager.extraer_datos_secciones(
        params=params, secciones=list(secciones), session_state=st.session_state
    )


def _almacen(cfg: dict | None = None) -> dict:
    alm = st.session_state.get(_SS_ALMACEN)
    if not isinstance(alm, dict):
        alm = normalizar((cfg or st.session_state.get("cfg_inicial") or {}).get(CLAVE_CFG))
        st.session_state[_SS_ALMACEN] = alm
    return alm


def _aplicar(valores_marco: dict) -> None:
    """Pone en la barra lateral los ajustes de un marco. Lo compartido de esas secciones (p. ej. el
    capital, en la sección de riesgo) se toma de los valores actuales, para no revertirlo."""
    ultimos = st.session_state.get(_SS_ULTIMOS_PARAMS)
    if not isinstance(ultimos, dict) or not valores_marco:
        return
    parche = _capturar(ultimos)
    parche.update({k: copy.deepcopy(v) for k, v in valores_marco.items() if k in CLAVES_POR_MARCO})
    from ui.state_manager import IntradayStateManager

    IntradayStateManager.aplicar_parche_a_session_state(parche, secciones=list(SECCIONES_APLICAR))


def _restablecer_guardado(*marcos: str) -> None:
    """Sin guardado automático, cambiar de marco descarta lo no guardado: estos marcos vuelven a los
    ajustes del archivo (evaluación, stop, notificaciones y % de movimiento fuerte). Un marco que aún no
    tiene ajustes guardados conserva los de la sesión."""
    from ui import movimientos_fuertes
    from ui.state_manager import IntradayStateManager

    try:
        guardado = IntradayStateManager.cargar_configuracion()
    except Exception:
        return
    for almacen, clave, normalizador in (
        (_almacen(), CLAVE_CFG, normalizar),
        (_almacen_eval(), CLAVE_EVAL, normalizar_eval),
        (_almacen_ntfy(), CLAVE_NTFY, normalizar_ntfy),
    ):
        de_archivo = normalizador(guardado.get(clave))
        for m in marcos:
            if m in de_archivo:
                almacen[m] = copy.deepcopy(de_archivo[m])
    pct_sesion = st.session_state.get("ntfy_mov_pct")
    if isinstance(pct_sesion, dict):
        pct_archivo = movimientos_fuertes.normalizar_pct(guardado.get("ntfy_mov_pct"))
        st.session_state["ntfy_mov_pct"] = {
            **pct_sesion,
            **{m: pct_archivo[m] for m in marcos if m in pct_archivo},
        }


def olvidar_sesion() -> None:
    """Descarta los ajustes por marco de la sesión: se vuelven a leer de la configuración guardada."""
    for clave in (_SS_ALMACEN, _SS_EVAL, _SS_NTFY, _SS_MARCO_ACTIVO):
        st.session_state.pop(clave, None)


def al_iniciar_render() -> None:
    """Al principio de la barra lateral, antes de dibujar los controles: si cambió el marco, carga sus
    ajustes. Va antes de los presets, así un preset que cambia el marco gana sobre lo guardado."""
    marco = st.session_state.get("radio_marco_global")
    previo = st.session_state.get(_SS_MARCO_ACTIVO)
    if not marco or not previo or marco == previo:
        return
    if not bool(st.session_state.get("toggle_auto_guardar_config", False)):
        _restablecer_guardado(str(previo), str(marco))
    valores = _almacen().get(str(marco))
    if valores:
        _aplicar(valores)
    ent_eval = _almacen_eval().get(str(marco))
    if ent_eval:
        for k, v in (ent_eval.get("estado_ui") or {}).items():
            st.session_state[k] = copy.deepcopy(v)
    valores_ntfy = _almacen_ntfy().get(str(marco))
    if valores_ntfy:
        _aplicar_ntfy(valores_ntfy)
    st.session_state[_SS_MARCO_ACTIVO] = marco


def al_terminar_render(params_completos: dict) -> None:
    """Al final de la barra lateral: guarda los ajustes del marco actual en su lugar y los deja en
    `params_completos` para que se guarden con el resto de la configuración. La primera vez (sin
    ajustes por marco guardados) copia los actuales a todos los marcos, para que nada cambie."""
    from ui.sidebar_helpers import OPCIONES_MARCO

    marco = str(params_completos.get("marco") or st.session_state.get("radio_marco_global") or "5m")
    alm = _almacen()
    actuales = {k: v for k, v in _capturar(params_completos).items() if k in CLAVES_POR_MARCO}
    for m in OPCIONES_MARCO:
        if m not in alm:
            alm[m] = copy.deepcopy(actuales)
    alm[marco] = actuales
    params_completos[CLAVE_CFG] = copy.deepcopy(alm)

    # Lo mismo en el formato del motor. Un marco sin foto propia toma la del actual solo si sus ajustes
    # son iguales (p. ej. recién copiados); si no, la tendrá cuando se visite.
    alm_eval = _almacen_eval()
    eval_actual = {
        "params": {k: copy.deepcopy(v) for k, v in params_completos.items() if es_clave_eval(k)},
        "estado_ui": _estado_ui_actual(),
    }
    for m in OPCIONES_MARCO:
        if m not in alm_eval and alm.get(m) == actuales:
            alm_eval[m] = copy.deepcopy(eval_actual)
    alm_eval[marco] = eval_actual
    params_completos[CLAVE_EVAL] = copy.deepcopy(alm_eval)

    # Activos de las notificaciones: los de ahora son los de este marco. La primera vez, todos los marcos
    # empiezan con una copia de los actuales.
    alm_ntfy = _almacen_ntfy()
    ntfy_actual = {k: copy.deepcopy(params_completos[k]) for k in CLAVES_NTFY_MARCO if k in params_completos}
    for m in OPCIONES_MARCO:
        if m not in alm_ntfy:
            alm_ntfy[m] = copy.deepcopy(ntfy_actual)
    alm_ntfy[marco] = ntfy_actual
    params_completos[CLAVE_NTFY] = copy.deepcopy(alm_ntfy)
    st.session_state[_SS_ULTIMOS_PARAMS] = dict(params_completos)
    st.session_state[_SS_MARCO_ACTIVO] = marco


def _copiar_de(origen_key: str) -> None:
    origen = st.session_state.get(origen_key)
    destino = st.session_state.get("radio_marco_global")
    valores = _almacen().get(str(origen))
    if not valores or not destino or origen == destino:
        return
    _aplicar(valores)
    origen_eval = _almacen_eval().get(str(origen))
    if origen_eval:
        # Ponderación y búsqueda en 1D viven en la barra lateral: se copian también.
        for k, v in (origen_eval.get("estado_ui") or {}).items():
            st.session_state[k] = copy.deepcopy(v)
    st.session_state[_SS_AVISO] = f"✅ Se copiaron a {destino} los ajustes de {origen}."


def render_indicador(marco: str) -> None:
    """Debajo del selector de marco: de qué marco son los ajustes y cómo copiarlos de otro."""
    from ui.sidebar_helpers import OPCIONES_MARCO

    st.caption(
        f"🧩 Los ajustes de evaluación y de stop son propios de **{marco}**. "
        "Al cambiar de marco se cargan los de ese marco."
    )
    otros = [m for m in OPCIONES_MARCO if m != marco]
    c_sel, c_btn = st.columns([3, 2], gap="small")
    c_sel.selectbox(
        "Copiar ajustes de:",
        options=otros,
        key="cfg_por_marco_origen",
        label_visibility="collapsed",
    )
    c_btn.button(
        "📋 Copiar",
        key="btn_cfg_por_marco_copiar",
        use_container_width=True,
        on_click=_copiar_de,
        args=("cfg_por_marco_origen",),
        help=f"Reemplaza los ajustes de evaluación y de stop de {marco} por los del marco elegido.",
    )
    aviso = st.session_state.pop(_SS_AVISO, None)
    if aviso:
        st.success(aviso)


# Comparación de valores de la sesión y del archivo (la usa ui/cambios_pendientes.py).

def _igual(a, b) -> bool:
    """Compara valores de la sesión y del archivo sin dar por distintos 2 y 2.0, o una tupla y una lista."""
    if isinstance(a, bool) or isinstance(b, bool):
        return bool(a) == bool(b) if isinstance(a, bool) and isinstance(b, bool) else a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(float(a) - float(b)) < 1e-9
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(_igual(x, y) for x, y in zip(a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return set(a) == set(b) and all(_igual(a[k], b[k]) for k in a)
    return a == b
