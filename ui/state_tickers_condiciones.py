"""Editores vivos de condiciones de cierre y callbacks del radar de tickers en `st.session_state`."""
from __future__ import annotations

import copy
import streamlit as st
from nucleo.config_persistencia import guardar_claves as _guardar_claves_persist
from nucleo.config_schema import _parsear_condiciones_cierre_default
from positions_manager import CONDICIONES_CIERRE_DEFAULT, normalizar_condiciones_cierre


def guardar_claves(cambios: dict) -> str:
    return _guardar_claves_persist(cambios, session_state=st.session_state)


def _leer_condiciones_desde_prefijo(pref: str, base: dict) -> dict | None:
    if not pref or f"{pref}_activa" not in st.session_state:
        return None
    activa_v = bool(st.session_state.get(f"{pref}_activa", base["activa"]))
    if not activa_v:
        res_off = dict(base)
        res_off["activa"] = False
        return normalizar_condiciones_cierre(res_off)
    log_raw = str(st.session_state.get(f"{pref}_logica", "") or "")
    log_v = (
        "Y"
        if log_raw.startswith("Y")
        else ("O" if log_raw else base["logica"])
    )
    return normalizar_condiciones_cierre(
        {
            "activa": True,
            "marco_eval": st.session_state.get(f"{pref}_marco", base["marco_eval"]),
            "accion": "confirmar",
            "logica": log_v,
            "en_desacelerando": bool(
                st.session_state.get(f"{pref}_desac", base["en_desacelerando"])
            ),
            "en_neutral": bool(
                st.session_state.get(f"{pref}_neutral", base["en_neutral"])
            ),
            "en_senal_contraria": bool(
                st.session_state.get(f"{pref}_contraria", base["en_senal_contraria"])
            ),
            "en_quiebre_brusco": bool(
                st.session_state.get(f"{pref}_quiebre", base["en_quiebre_brusco"])
            ),
            "usar_confluencia_min": bool(
                st.session_state.get(f"{pref}_use_conf", base["usar_confluencia_min"])
            ),
            "confluencia_min": float(
                st.session_state.get(f"{pref}_conf_min", base["confluencia_min"])
            ),
            "usar_impulso_min": bool(
                st.session_state.get(f"{pref}_use_imp", base["usar_impulso_min"])
            ),
            "impulso_min": float(
                st.session_state.get(f"{pref}_imp_min", base["impulso_min"])
            ),
            "solo_en_ganancia": bool(
                st.session_state.get(f"{pref}_solo_gan", base["solo_en_ganancia"])
            ),
        }
    )


def registrar_edicion_viva_condiciones(
    prefijo: str,
    cond: dict,
    tpl_ver: int,
    *,
    forzar_sync: bool = False,
) -> bool:
    """Registra el último editor de condiciones modificado (Nueva Posición o Posición Abierta)."""
    cond_norm = normalizar_condiciones_cierre(cond)
    k_prev = f"_cond_prev_{prefijo}"
    if forzar_sync or k_prev not in st.session_state:
        st.session_state[k_prev] = dict(cond_norm)
        return False
    if st.session_state.get(k_prev) != cond_norm:
        st.session_state[k_prev] = dict(cond_norm)
        st.session_state["_pos_cond_editor_activo_pref"] = str(prefijo)
        st.session_state["_pos_cond_editor_activo_val"] = dict(cond_norm)
        st.session_state["_pos_cond_editor_activo_ver"] = int(tpl_ver)
        return True
    return False


def leer_condiciones_cierre_vivas(
    cls,
    fallback: dict | None = None,
) -> dict:
    """
    Lee las condiciones de cierre vivas del último editor modificado en 6️⃣ Posiciones
    (Nueva Posición manual/radar o Gestionar Posición Abierta) si coincide con la versión
    vigente de plantilla; en caso contrario devuelve la plantilla guardada.
    """
    base = _parsear_condiciones_cierre_default(
        st.session_state.get("condiciones_cierre_default", fallback)
    )
    tpl_ver = int(st.session_state.get("_pos_cond_tpl_ver", 0))

    # 1) Prioridad al último editor modificado explícitamente por el usuario (incluye Gestionar Posición Abierta)
    if st.session_state.get("_pos_cond_editor_activo_ver") == tpl_ver:
        ed_pref = str(st.session_state.get("_pos_cond_editor_activo_pref") or "")
        if ed_pref:
            leido_ed = _leer_condiciones_desde_prefijo(ed_pref, base)
            if leido_ed is not None:
                return leido_ed
        ed_snap = st.session_state.get("_pos_cond_editor_activo_val")
        if isinstance(ed_snap, dict):
            return normalizar_condiciones_cierre(ed_snap)

    # 2) Respaldo directo en el editor de Nueva Posición (manual o radar) sincronizado
    modo_alta = str(st.session_state.get("pos_modo_alta_radio", "") or "")
    pref = None
    sincronizado = False
    if modo_alta == "Entrada manual (ticker y fecha/hora)" or (
        not modo_alta and "pos_man_cond_activa" in st.session_state
    ):
        if "pos_man_cond_activa" in st.session_state:
            pref = "pos_man_cond"
            sincronizado = st.session_state.get("_pos_man_tpl_ver") == tpl_ver
    else:
        tk_rad = str(st.session_state.get("pos_alta_radar_ticker", "") or "").strip().upper()
        if tk_rad and f"pos_rad_cond_{tk_rad}_activa" in st.session_state:
            pref = f"pos_rad_cond_{tk_rad}"
            sincronizado = st.session_state.get(f"_pos_rad_tpl_ver_{tk_rad}") == tpl_ver
        elif "pos_man_cond_activa" in st.session_state:
            pref = "pos_man_cond"
            sincronizado = st.session_state.get("_pos_man_tpl_ver") == tpl_ver

    if pref and sincronizado:
        leido = _leer_condiciones_desde_prefijo(pref, base)
        if leido is not None:
            return leido
    return base


def guardar_plantilla_condiciones_cierre(
    cls,
    condiciones: dict,
    params_base: dict | None = None,
) -> dict:
    """Guarda las condiciones de cierre por defecto en sesión y en el archivo CSV de configuración."""
    cond_norm = normalizar_condiciones_cierre(condiciones)
    st.session_state["condiciones_cierre_default"] = dict(cond_norm)
    st.session_state["_pos_cond_tpl_ver"] = (
        int(st.session_state.get("_pos_cond_tpl_ver", 0)) + 1
    )
    for _k_ed in (
        "_pos_cond_editor_activo_pref",
        "_pos_cond_editor_activo_val",
        "_pos_cond_editor_activo_ver",
    ):
        st.session_state.pop(_k_ed, None)
    # Solo esta clave: no escribe ajustes de la sesión que aún no se guardaron (`params_base` ya no se usa).
    guardar_claves({"condiciones_cierre_default": dict(cond_norm)})
    return cond_norm


def procesar_enter_ticker(validador=None) -> None:
    texto_entrada = str(st.session_state.get("input_nuevo_ticker", "") or "")
    if not texto_entrada.strip():
        return

    if validador is None:
        from ui.market_service import MarketDataService

        validador = MarketDataService.validar_ticker

    tokens_raw = (
        texto_entrada.replace(";", ",").replace("\n", ",").replace(" ", ",").split(",")
    )
    nuevos = list(dict.fromkeys(t.strip().upper() for t in tokens_raw if t.strip()))

    agregados: list[str] = []
    duplicados: list[str] = []
    invalidos: list[str] = []
    convertidos: list[tuple[str, str]] = []

    actuales_act = list(st.session_state.get("tickers_intradia", []))
    actuales_opc = list(st.session_state.get("opciones_tickers", []))

    for t in nuevos:
        if t in actuales_act:
            duplicados.append(t)
            continue
        ok, _ = validador(t)
        if not ok and "." in t:
            # Acciones de clase: Yahoo las escribe con guion (BRK.B → BRK-B). El punto se prueba
            # primero porque Yahoo lo usa para la bolsa de origen (SHOP.TO, VOD.L).
            alt = t.replace(".", "-")
            if alt in actuales_act:
                duplicados.append(alt)
                continue
            ok, _ = validador(alt)
            if ok:
                convertidos.append((t, alt))
                t = alt
        if not ok:
            invalidos.append(t)
            continue
        if t not in actuales_opc:
            actuales_opc.append(t)
        if t not in actuales_act:
            actuales_act.append(t)
        agregados.append(t)

    if agregados:
        st.session_state["opciones_tickers"] = actuales_opc
        st.session_state["tickers_intradia"] = actuales_act
        st.session_state["radar_tickers_multiselect"] = list(actuales_act)
        sin_datos = [
            x for x in st.session_state.get("tickers_sin_datos", []) if x not in agregados
        ]
        st.session_state["tickers_sin_datos"] = sin_datos
        for cache_key in ("_mtf_intradia_cache", "_mtf_diario_cache"):
            cache_obj = st.session_state.get(cache_key)
            if isinstance(cache_obj, dict) and isinstance(cache_obj.get("fallidos"), set):
                cache_obj["fallidos"].difference_update(agregados)
        pila_prev = list(st.session_state.get("historial_borrados_tickers", []))
        pila_limpia = []
        for lote in pila_prev:
            lote_f = [(tk, idx) for tk, idx in lote if tk not in agregados]
            if lote_f:
                pila_limpia.append(lote_f)
        st.session_state["historial_borrados_tickers"] = pila_limpia
        top_tks = [tk for tk, _ in pila_limpia[-1]] if pila_limpia else []
        st.session_state["ultimos_tickers_borrados"] = top_tks
        st.session_state["ultimo_ticker_borrado"] = top_tks[-1] if top_tks else ""

    partes_msg: list[str] = []
    if agregados:
        partes_msg.append(f"✅ Agregado: **{', '.join(agregados)}**")
    if convertidos:
        partes_msg.append(
            "ℹ️ En Yahoo Finance se escribe con guion: "
            + ", ".join(f"{a} → **{b}**" for a, b in convertidos)
        )
    if duplicados:
        partes_msg.append(f"ℹ️ Ya en radar: **{', '.join(duplicados)}**")
    if invalidos:
        suf = " (no se agregó)" if len(invalidos) == 1 else " (no se agregaron)"
        partes_msg.append(f"⚠️ Sin datos o inválido: **{', '.join(invalidos)}**{suf}")

    if partes_msg:
        nivel = "warning" if invalidos else ("success" if agregados else "info")
        st.session_state["ticker_feedback"] = (nivel, " · ".join(partes_msg))

    st.session_state["input_nuevo_ticker"] = ""


def sincronizar_borrado_etiquetas() -> None:
    seleccionados = list(st.session_state.get("radar_tickers_multiselect", []))
    actuales = list(st.session_state.get("opciones_tickers", []))
    eliminados_con_pos = [
        (t, idx) for idx, t in enumerate(actuales) if t not in seleccionados
    ]
    eliminados = [t for t, _ in eliminados_con_pos]

    st.session_state["tickers_intradia"] = seleccionados
    st.session_state["opciones_tickers"] = list(seleccionados)
    if eliminados:
        pila = list(st.session_state.get("historial_borrados_tickers", []))
        pila.append(eliminados_con_pos)
        st.session_state["historial_borrados_tickers"] = pila[-20:]
        st.session_state["ultimos_tickers_borrados"] = list(eliminados)
        st.session_state["ultimo_ticker_borrado"] = eliminados[-1]
        st.session_state["ticker_feedback"] = (
            "info",
            f"Quitado: **{', '.join(eliminados)}**",
        )
        sin_datos = [
            x for x in st.session_state.get("tickers_sin_datos", []) if x in seleccionados
        ]
        st.session_state["tickers_sin_datos"] = sin_datos


def ordenar_tickers_alfabeticamente() -> None:
    actuales = sorted(
        dict.fromkeys(
            str(t).strip().upper()
            for t in st.session_state.get("tickers_intradia", [])
            if str(t).strip()
        )
    )
    st.session_state["tickers_intradia"] = actuales
    st.session_state["opciones_tickers"] = list(actuales)
    st.session_state["radar_tickers_multiselect"] = list(actuales)
    st.session_state["ticker_feedback"] = ("info", "🔤 Lista ordenada de A a Z.")


def deshacer_ultimo_borrado_ticker() -> None:
    pila = list(st.session_state.get("historial_borrados_tickers", []))
    if not pila:
        borrados_leg = [
            str(t).strip().upper()
            for t in st.session_state.get("ultimos_tickers_borrados", [])
            if str(t).strip()
        ]
        if not borrados_leg:
            tk_leg = str(st.session_state.get("ultimo_ticker_borrado", "") or "").strip().upper()
            if tk_leg:
                borrados_leg = [tk_leg]
        if not borrados_leg:
            return
        lote = [(tk, 9999) for tk in borrados_leg]
    else:
        lote = pila.pop()
        st.session_state["historial_borrados_tickers"] = pila

    actuales = list(st.session_state.get("tickers_intradia", []))
    estaba_ordenado_az = len(actuales) >= 2 and actuales == sorted(actuales)
    restaurados: list[str] = []

    for tk, idx_orig in lote:
        tk_u = str(tk).strip().upper()
        if not tk_u or tk_u in actuales:
            continue
        pos = max(0, min(int(idx_orig), len(actuales)))
        actuales.insert(pos, tk_u)
        restaurados.append(tk_u)

    if estaba_ordenado_az and restaurados:
        actuales = sorted(actuales)

    st.session_state["tickers_intradia"] = actuales
    st.session_state["opciones_tickers"] = list(actuales)
    st.session_state["radar_tickers_multiselect"] = list(actuales)
    top_tks = [tk for tk, _ in pila[-1]] if pila else []
    st.session_state["ultimos_tickers_borrados"] = top_tks
    st.session_state["ultimo_ticker_borrado"] = top_tks[-1] if top_tks else ""
    if restaurados:
        for cache_key in ("_mtf_intradia_cache", "_mtf_diario_cache"):
            cache_obj = st.session_state.get(cache_key)
            if isinstance(cache_obj, dict) and isinstance(cache_obj.get("fallidos"), set):
                cache_obj["fallidos"].difference_update(restaurados)
        st.session_state["ticker_feedback"] = (
            "success",
            f"↩️ Restaurado: **{', '.join(restaurados)}**",
        )


def quitar_tickers_sin_datos() -> None:
    sin_datos = list(st.session_state.get("tickers_sin_datos", []))
    if not sin_datos:
        return
    sin_set = set(sin_datos)
    nuevos_act = [t for t in st.session_state.get("tickers_intradia", []) if t not in sin_set]
    st.session_state["tickers_intradia"] = nuevos_act
    st.session_state["opciones_tickers"] = list(nuevos_act)
    st.session_state["radar_tickers_multiselect"] = list(nuevos_act)
    st.session_state["tickers_sin_datos"] = []
    st.session_state["ticker_feedback"] = (
        "info",
        f"🧹 Quitados sin datos: **{', '.join(sin_datos)}**",
    )

