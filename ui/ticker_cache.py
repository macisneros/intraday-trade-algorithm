from __future__ import annotations

import pandas as pd
import streamlit as st

_TICKER_CACHE_REV = 1
KEY_TICKERS_CACHE = "tickers_memoria_cache"
KEY_TICKERS_CACHE_ORIGEN = "_tickers_memoria_cache_origen"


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
    return normalizar_lista_tickers(ss.get(KEY_TICKERS_CACHE, []))


def guardar_tickers_en_cache(
    tickers,
    *,
    origen: str = "",
    session_state=None,
) -> list[str]:
    ss = session_state if session_state is not None else st.session_state
    limpios = normalizar_lista_tickers(tickers)
    ss[KEY_TICKERS_CACHE] = limpios
    ss[KEY_TICKERS_CACHE_ORIGEN] = str(origen or "").strip()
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
    if not tks_vis and not tks_all:
        return

    k_modo = f"tc_cache_modo_{key}"
    k_num = f"tc_cache_n_{key}"
    opciones_modo = ["Visibles", "Primeros N"]
    if st.session_state.get(k_modo) not in opciones_modo:
        st.session_state[k_modo] = "Visibles"
    max_n = max(1, len(tks_all))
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
                help="Cantidad de primeros tickers de la tabla a cargar en caché.",
            )
        )
        tks_objetivo = tks_all[:n_sel]
    elif modo_sel == "Primeros N":
        n_sel = int(st.session_state.get(k_num, min(5, max_n)))
        tks_objetivo = tks_all[:n_sel]
    else:
        tks_objetivo = list(tks_vis)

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
