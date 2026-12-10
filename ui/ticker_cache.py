from __future__ import annotations

import json
import os
import tempfile
import pandas as pd
import streamlit as st

_TICKER_CACHE_REV = 5
KEY_TICKERS_CACHE = "tickers_memoria_cache"
KEY_TICKERS_CACHE_ORIGEN = "_tickers_memoria_cache_origen"
_KEY_CACHE_CARGADA = "_tickers_memoria_cache_cargada_disco"
_ARCHIVO_CACHE_DEFAULT = ".ticker_cache.json"
KEY_TOGGLE_CACHE_PRECARGADA = "toggle_cache_precargada"
_KEY_FIRMAS_APLICADAS = "_cache_precarga_firmas"


def _ruta_archivo_cache() -> str:
    env_ruta = os.environ.get("TRADING_TICKER_CACHE_JSON", "").strip()
    if env_ruta:
        return os.path.abspath(env_ruta)
    base_dir = os.path.dirname(os.path.abspath(__file__))
    if os.path.basename(base_dir) == "ui":
        base_dir = os.path.dirname(base_dir)
    return os.path.abspath(os.path.join(base_dir, _ARCHIVO_CACHE_DEFAULT))


def _leer_payload_cache_disco(ruta: str | None = None) -> dict:
    path = os.path.abspath(ruta) if ruta else _ruta_archivo_cache()
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict):
            return data
        if isinstance(data, list):
            return {"tickers": normalizar_lista_tickers(data), "origen": ""}
    except Exception:
        pass
    return {}


def _escribir_payload_cache_disco(payload: dict, ruta: str | None = None) -> None:
    path = os.path.abspath(ruta) if ruta else _ruta_archivo_cache()
    dir_dest = os.path.dirname(path) or "."
    tmp_path = None
    try:
        os.makedirs(dir_dest, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=dir_dest,
            prefix=".ticker_cache_",
            suffix=".tmp",
            delete=False,
        ) as tf:
            json.dump(payload, tf, ensure_ascii=False)
            tmp_path = tf.name
        os.replace(tmp_path, path)
    except Exception:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except Exception:
                pass


def cargar_cache_desde_disco(ruta: str | None = None) -> tuple[list[str], str]:
    """Lee la caché persistida en disco; devuelve ([], '') si no existe o está vacía."""
    data = _leer_payload_cache_disco(ruta=ruta)
    return (
        normalizar_lista_tickers(data.get("tickers", [])),
        str(data.get("origen", "") or "").strip(),
    )


def guardar_cache_en_disco(
    tickers,
    *,
    origen: str = "",
    ruta: str | None = None,
) -> list[str]:
    """Guarda atómicamente la lista de tickers en disco para sobrevivir recargas F5 y reinicios."""
    limpios = normalizar_lista_tickers(tickers)
    origen_txt = str(origen or "").strip()
    payload = _leer_payload_cache_disco(ruta=ruta)
    payload["tickers"] = limpios
    payload["origen"] = origen_txt
    _escribir_payload_cache_disco(payload, ruta=ruta)
    return limpios


def cargar_lista_ui_desde_disco(
    nombre: str,
    *,
    ruta: str | None = None,
) -> tuple[list[str], str]:
    """Lee una lista UI persistida (ej. 'tab3_grafico') y su activo seleccionado."""
    data = _leer_payload_cache_disco(ruta=ruta)
    listas = data.get("listas_ui")
    if not isinstance(listas, dict):
        return [], ""
    item = listas.get(str(nombre))
    if not isinstance(item, dict):
        return [], ""
    return (
        normalizar_lista_tickers(item.get("tickers", [])),
        str(item.get("activo", "") or "").strip().upper(),
    )


def guardar_lista_ui_en_disco(
    nombre: str,
    tickers,
    *,
    activo: str = "",
    ruta: str | None = None,
) -> None:
    """Persiste una lista UI (ej. lista personalizada del gráfico) preservando la caché."""
    payload = _leer_payload_cache_disco(ruta=ruta)
    listas = payload.get("listas_ui")
    if not isinstance(listas, dict):
        listas = {}
    listas[str(nombre)] = {
        "tickers": normalizar_lista_tickers(tickers),
        "activo": str(activo or "").strip().upper(),
    }
    payload["listas_ui"] = listas
    _escribir_payload_cache_disco(payload, ruta=ruta)


_MAX_QUIEBRES_CERRADOS = 500


def cargar_quiebres_cerrados_disco(*, ruta: str | None = None) -> set[str]:
    """Claves de avisos de quiebre de Impulso que el usuario cerró (pestaña 3), para que no
    reaparezcan al recargar la página."""
    data = _leer_payload_cache_disco(ruta=ruta)
    claves = data.get("quiebres_cerrados")
    if not isinstance(claves, list):
        return set()
    return {str(c) for c in claves if str(c).strip()}


def guardar_quiebres_cerrados_disco(claves, *, ruta: str | None = None) -> None:
    """Persiste los avisos cerrados (solo los más recientes, para que el archivo no crezca sin fin)."""
    # La clave es "TICKER|MARCO|AAAA-MM-DD HH:MM": ordenar por la fecha y quedarse con las últimas.
    ordenadas = sorted(
        {str(c) for c in (claves or []) if str(c).strip()},
        key=lambda c: c.rsplit("|", 1)[-1],
    )[-_MAX_QUIEBRES_CERRADOS:]
    payload = _leer_payload_cache_disco(ruta=ruta)
    payload["quiebres_cerrados"] = ordenadas
    _escribir_payload_cache_disco(payload, ruta=ruta)


def cargar_divergencias_cerradas_disco(*, ruta: str | None = None) -> dict[str, str]:
    """Avisos de divergencia cerrados (pestaña 3): {"TICKER|MARCO|DIR": "AAAA-MM-DD HH:MM" última vela
    en que se vio}. Mientras la divergencia siga apareciendo, el aviso cerrado no vuelve."""
    data = _leer_payload_cache_disco(ruta=ruta)
    cerr = data.get("divergencias_cerradas")
    if not isinstance(cerr, dict):
        return {}
    return {str(k): str(v) for k, v in cerr.items() if str(k).strip()}


def guardar_divergencias_cerradas_disco(cerradas: dict, *, ruta: str | None = None) -> None:
    ordenadas = sorted(
        ((str(k), str(v)) for k, v in (cerradas or {}).items() if str(k).strip()),
        key=lambda kv: kv[1],
    )[-_MAX_QUIEBRES_CERRADOS:]
    payload = _leer_payload_cache_disco(ruta=ruta)
    payload["divergencias_cerradas"] = dict(ordenadas)
    _escribir_payload_cache_disco(payload, ruta=ruta)


def cargar_desaceleraciones_cerradas_disco(*, ruta: str | None = None) -> set[str]:
    """Avisos de COMPRA/VENTA DESACELERANDO cerrados (pestaña 3): "TICKER|MARCO|ESTADO|AAAA-MM-DD HH:MM"."""
    data = _leer_payload_cache_disco(ruta=ruta)
    claves = data.get("desaceleraciones_cerradas")
    if not isinstance(claves, list):
        return set()
    return {str(c) for c in claves if str(c).strip()}


def guardar_desaceleraciones_cerradas_disco(claves, *, ruta: str | None = None) -> None:
    ordenadas = sorted(
        {str(c) for c in (claves or []) if str(c).strip()},
        key=lambda c: c.rsplit("|", 1)[-1],
    )[-_MAX_QUIEBRES_CERRADOS:]
    payload = _leer_payload_cache_disco(ruta=ruta)
    payload["desaceleraciones_cerradas"] = ordenadas
    _escribir_payload_cache_disco(payload, ruta=ruta)


def cargar_preferencias_grafico_disco(*, ruta: str | None = None) -> dict[str, str]:
    """Elecciones del gráfico de la pestaña 3 (modo de selección y activo mirado en cada modo), para
    que sobrevivan a reiniciar la app, que abre una pestaña nueva sin los parámetros de la URL."""
    data = _leer_payload_cache_disco(ruta=ruta)
    pref = data.get("preferencias_grafico")
    if not isinstance(pref, dict):
        return {}
    return {str(k): str(v) for k, v in pref.items() if str(k).strip() and str(v).strip()}


def guardar_preferencia_grafico_disco(clave: str, valor, *, ruta: str | None = None) -> None:
    if not str(clave).strip() or not str(valor or "").strip():
        return
    payload = _leer_payload_cache_disco(ruta=ruta)
    pref = payload.get("preferencias_grafico")
    if not isinstance(pref, dict):
        pref = {}
    if pref.get(str(clave)) == str(valor):
        return
    pref[str(clave)] = str(valor)
    payload["preferencias_grafico"] = pref
    _escribir_payload_cache_disco(payload, ruta=ruta)


def validar_tickers_manuales_multiselect(
    seleccionados,
    conocidos=(),
    *,
    session_state=None,
) -> tuple[list[str], list[str]]:
    """
    Normaliza tickers escritos manualmente en un multiselect con `accept_new_options=True`
    y valida que existan en mercado los que no estén en `conocidos` ni en la caché de
    validados de la sesión. Devuelve `(validos_norm, invalidos)`.
    """
    ss = session_state if session_state is not None else st.session_state
    conocidos_set = {
        str(t).strip().upper() for t in (conocidos or ()) if str(t).strip()
    }
    val_ok = ss.get("_tickers_validados_ok")
    if not isinstance(val_ok, set):
        val_ok = set()
    val_bad = ss.get("_tickers_validados_bad")
    if not isinstance(val_bad, set):
        val_bad = set()

    validos: list[str] = []
    invalidos: list[str] = []
    vistos: set[str] = set()
    validador = None

    for raw in seleccionados or ():
        tk = str(raw or "").strip().upper()
        if not tk or tk in vistos:
            continue
        vistos.add(tk)
        if tk in conocidos_set or tk in val_ok:
            validos.append(tk)
            continue
        if tk in val_bad:
            invalidos.append(tk)
            continue
        if validador is None:
            from ui.market_service import MarketDataService

            validador = MarketDataService.validar_ticker
        ok, _ = validador(tk)
        if ok:
            val_ok.add(tk)
            validos.append(tk)
        else:
            val_bad.add(tk)
            invalidos.append(tk)

    if hasattr(ss, "__setitem__"):
        ss["_tickers_validados_ok"] = val_ok
        ss["_tickers_validados_bad"] = val_bad
    return validos, invalidos


def normalizar_lista_tickers(valores) -> list[str]:
    """Normaliza una colección de tickers a mayúsculas sin vacíos ni duplicados preservando orden."""
    if not valores:
        return []
    salida: list[str] = []
    vistos: set[str] = set()
    for v in valores:
        tk = str(v or "").strip().upper()
        if tk and tk not in vistos:
            vistos.add(tk)
            salida.append(tk)
    return salida


def extraer_tickers_tabla(
    df: pd.DataFrame | None,
    *,
    col_ticker: str | None = None,
    limite_n: int | None = None,
) -> list[str]:
    """Extrae tickers únicos en orden de aparición desde un DataFrame de tabla."""
    if not isinstance(df, pd.DataFrame) or df.empty:
        return []
    col = col_ticker
    if col is None or col not in df.columns:
        for cand in ("Ticker", "ticker", "TICKER"):
            if cand in df.columns:
                col = cand
                break
    if not col or col not in df.columns:
        return []
    tks = normalizar_lista_tickers(df[col].tolist())
    if limite_n is not None and int(limite_n) > 0:
        return tks[: int(limite_n)]
    return tks


def obtener_tickers_cache(session_state=None) -> list[str]:
    ss = session_state if session_state is not None else st.session_state
    if not hasattr(ss, "get"):
        return []
    if (
        session_state is None
        and KEY_TICKERS_CACHE not in ss
        and not ss.get(_KEY_CACHE_CARGADA, False)
    ):
        tks_disk, orig_disk = cargar_cache_desde_disco()
        ss[KEY_TICKERS_CACHE] = tks_disk
        ss[KEY_TICKERS_CACHE_ORIGEN] = orig_disk
        ss[_KEY_CACHE_CARGADA] = True
        return tks_disk
    return normalizar_lista_tickers(ss.get(KEY_TICKERS_CACHE, []))


def guardar_tickers_en_cache(
    tickers,
    *,
    origen: str = "",
    session_state=None,
    persistir: bool | None = None,
) -> list[str]:
    ss = session_state if session_state is not None else st.session_state
    limpios = normalizar_lista_tickers(tickers)
    origen_txt = str(origen or "").strip()
    ss[KEY_TICKERS_CACHE] = limpios
    ss[KEY_TICKERS_CACHE_ORIGEN] = origen_txt
    ss[_KEY_CACHE_CARGADA] = True
    debe_persistir = (session_state is None) if persistir is None else bool(persistir)
    if debe_persistir:
        guardar_cache_en_disco(limpios, origen=origen_txt)
    return limpios


def render_barra_guardar_cache_tabla(
    df_visibles: pd.DataFrame | None,
    df_completo: pd.DataFrame | None = None,
    *,
    key: str,
    col_ticker: str | None = None,
    etiqueta_origen: str = "",
) -> None:
    """
    Renderiza un control compacto para cargar a memoria caché los tickers visibles
    de una tabla o los primeros N tickers de la tabla filtrada/ordenada.
    """
    tks_vis = extraer_tickers_tabla(df_visibles, col_ticker=col_ticker)
    tks_all = extraer_tickers_tabla(
        df_completo if isinstance(df_completo, pd.DataFrame) else df_visibles,
        col_ticker=col_ticker,
    )
    tks_base = list(tks_vis) if tks_vis else list(tks_all)
    if not tks_base:
        return

    k_modo = f"tc_cache_modo_{key}"
    k_num = f"tc_cache_n_{key}"
    opciones_modo = ["Visibles", "Primeros N"]
    if st.session_state.get(k_modo) not in opciones_modo:
        st.session_state[k_modo] = "Visibles"
    max_n = max(1, len(tks_base))
    if k_num not in st.session_state:
        st.session_state[k_num] = min(5, max_n)
    else:
        try:
            cur_n = int(st.session_state[k_num])
        except (TypeError, ValueError):
            cur_n = min(5, max_n)
        st.session_state[k_num] = max(1, min(max_n, cur_n))

    modo_prev = str(st.session_state.get(k_modo, "Visibles"))
    if modo_prev == "Primeros N":
        c_info, c_modo, c_n, c_btn = st.columns(
            [3.2, 1.05, 0.75, 0.55], vertical_alignment="center"
        )
    else:
        c_info, c_modo, c_btn = st.columns(
            [3.95, 1.05, 0.55], vertical_alignment="center"
        )
        c_n = None

    modo_sel = str(
        c_modo.selectbox(
            "Modo caché",
            options=opciones_modo,
            key=k_modo,
            label_visibility="collapsed",
        )
    )
    if c_n is not None and modo_sel == "Primeros N":
        n_sel = int(
            c_n.number_input(
                "N",
                min_value=1,
                max_value=max_n,
                step=1,
                key=k_num,
                label_visibility="collapsed",
                help=f"Cantidad de primeros tickers visibles de esta tabla a cargar en caché (máx. {max_n}).",
            )
        )
        n_sel = max(1, min(max_n, n_sel))
        tks_objetivo = tks_base[:n_sel]
    elif modo_sel == "Primeros N":
        n_sel = max(1, min(max_n, int(st.session_state.get(k_num, min(5, max_n)))))
        tks_objetivo = tks_base[:n_sel]
    else:
        tks_objetivo = list(tks_base)

    def _guardar_cache_cb(_tks=list(tks_objetivo), _orig=etiqueta_origen) -> None:
        guardar_tickers_en_cache(_tks, origen=_orig)

    c_btn.button(
        "💾",
        key=f"btn_cache_save_{key}",
        help="Cargar tickers a memoria caché",
        disabled=not bool(tks_objetivo),
        use_container_width=True,
        on_click=_guardar_cache_cb,
    )

    cache_act = obtener_tickers_cache()
    if cache_act:
        muestra = ", ".join(cache_act[:8]) + (
            f" (+{len(cache_act) - 8})" if len(cache_act) > 8 else ""
        )
        c_info.caption(f"💾 Memoria caché ({len(cache_act)}): **{muestra}**")
    else:
        c_info.caption(
            f"💾 Caché vacía · Listo para cargar **{len(tks_objetivo)}** ticker(s)."
        )


def cache_precargada_activa(session_state=None) -> bool:
    ss = session_state if session_state is not None else st.session_state
    return bool(ss.get(KEY_TOGGLE_CACHE_PRECARGADA, False))


def _valor_cache_para_destino(cache_tks: list[str], info: dict):
    modo = str(info.get("modo", "multiselect"))
    opciones = info.get("opciones")
    if modo == "multiselect" and opciones is not None:
        set_opc = {str(o).strip().upper() for o in opciones if str(o).strip()}
        tks = [t for t in cache_tks if t in set_opc]
    else:
        tks = list(cache_tks)
    if not tks:
        return None
    if modo == "text_csv":
        return ", ".join(tks)
    if modo == "text_single":
        return str(tks[0])
    return list(tks)


def consumir_precarga_pendiente(id_destino: str) -> list[str] | None:
    """
    Si el modo 'tickers precargados' está activo y la caché actual aún no se aplicó a
    `id_destino`, la marca como aplicada y devuelve sus tickers; si no, devuelve None.
    """
    if not cache_precargada_activa():
        return None
    cache_tks = obtener_tickers_cache()
    if not cache_tks:
        return None
    ss = st.session_state
    firma = tuple(cache_tks)
    firmas = ss.get(_KEY_FIRMAS_APLICADAS)
    if not isinstance(firmas, dict):
        firmas = {}
    if firmas.get(id_destino) == firma:
        return None
    firmas[id_destino] = firma
    ss[_KEY_FIRMAS_APLICADAS] = firmas
    return list(cache_tks)


def precargar_campo_cache(
    destino_widget_key: str,
    *,
    modo: str = "multiselect",
    opciones: list[str] | None = None,
    mirror_keys: tuple[str, ...] = (),
    callback_post=None,
    callback_args: tuple = (),
    disabled: bool = False,
) -> bool:
    """
    Modo 'tickers precargados': llamar JUSTO ANTES de crear el widget `destino_widget_key`.
    Escribe la caché en el campo la primera vez que se dibuja (o cuando cambia la caché o se
    reactiva el modo) y luego respeta las ediciones del usuario. Funciona también dentro de
    @st.fragment, porque no depende de una recarga completa de la app.
    """
    if disabled or not cache_precargada_activa():
        return False
    cache_tks = obtener_tickers_cache()
    if not cache_tks:
        return False
    ss = st.session_state
    firma = tuple(cache_tks)
    firmas = ss.get(_KEY_FIRMAS_APLICADAS)
    if not isinstance(firmas, dict):
        firmas = {}
    if firmas.get(destino_widget_key) == firma:
        return False
    val = _valor_cache_para_destino(cache_tks, {"modo": modo, "opciones": opciones})
    if val is None:
        # Aún no hay opciones compatibles (p. ej. tickers sin cargar): se reintenta en el próximo render.
        return False
    firmas[destino_widget_key] = firma
    ss[_KEY_FIRMAS_APLICADAS] = firmas
    try:
        ss[destino_widget_key] = val
        for mk in mirror_keys:
            ss[mk] = list(val) if isinstance(val, list) else val
        if callable(callback_post):
            callback_post(*tuple(callback_args))
    except Exception:
        firmas.pop(destino_widget_key, None)
        return False
    return True


def reiniciar_precarga_cache() -> None:
    """Olvida qué campos ya recibieron la caché para volver a precargarlos todos."""
    st.session_state[_KEY_FIRMAS_APLICADAS] = {}


def render_boton_cargar_cache(
    contenedor,
    *,
    key: str,
    destino_widget_key: str,
    modo: str = "multiselect",
    opciones: list[str] | None = None,
    disabled: bool = False,
    callback_post=None,
    callback_args: tuple = (),
    mirror_keys: tuple[str, ...] = (),
) -> None:
    """
    Renderiza el botón con icono 📋 y tooltip 'Cargar tickers desde caché' junto a
    cualquier caja de texto o multiselect de tickers específicos.
    - modo='multiselect': carga los tickers de caché (filtrados a `opciones` si se pasan).
    - modo='text_csv': escribe los tickers separados por coma en el text_input.
    - modo='text_single': escribe el primer ticker de la caché en el text_input.
    """
    cache_act = obtener_tickers_cache()
    if modo == "multiselect" and opciones is not None:
        opc_norm = [str(o).strip().upper() for o in opciones if str(o).strip()]
        set_opc = set(opc_norm)
        tks_aplicables = [t for t in cache_act if t in set_opc]
    else:
        tks_aplicables = list(cache_act)

    def _cargar_cache_cb(
        _tks=list(tks_aplicables),
        _dest=destino_widget_key,
        _modo=modo,
        _cb=callback_post,
        _args=tuple(callback_args),
        _mirrors=tuple(mirror_keys),
    ) -> None:
        if not _tks:
            return
        if _modo == "text_csv":
            val_nuevo = ", ".join(_tks)
        elif _modo == "text_single":
            val_nuevo = str(_tks[0])
        else:
            val_nuevo = list(_tks)
        st.session_state[_dest] = val_nuevo
        for mk in _mirrors:
            st.session_state[mk] = (
                list(val_nuevo) if isinstance(val_nuevo, list) else val_nuevo
            )
        if callable(_cb):
            _cb(*_args)

    contenedor.button(
        "📋",
        key=key,
        help="Cargar tickers desde caché",
        disabled=(bool(disabled) or not bool(tks_aplicables)),
        use_container_width=True,
        on_click=_cargar_cache_cb,
    )
