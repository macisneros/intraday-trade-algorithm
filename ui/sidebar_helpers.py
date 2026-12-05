from datetime import datetime
import json
from zoneinfo import ZoneInfo
import pandas as pd
import streamlit as st


MARCOS_INTRADIA = ["5m", "15m", "1h"]
MARCOS_SWING = ["4h", "1D", "1W"]
OPCIONES_MARCO = MARCOS_INTRADIA + MARCOS_SWING
OPCIONES_FILTRO_FILAS = ["Todos los activos", "Solo favoritos", "Activos en específico"]

ESTADOS_LONG_ALCISTA = {"LONG", "ALCISTA"}
ESTADOS_SHORT_BAJISTA = {"SHORT", "BAJISTA"}
ESTADOS_NEUTRAL = {"NEUTRAL"}
ESTADOS_VALIDOS_HM = {"LONG_ALCISTA", "SHORT_BAJISTA", "NEUTRAL"}
ORDEN_ESTADOS_HM = ("LONG_ALCISTA", "NEUTRAL", "SHORT_BAJISTA")
ETIQUETAS_ESTADOS_HM = {
    "LONG_ALCISTA": "LONG / ALCISTA",
    "NEUTRAL": "NEUTRAL",
    "SHORT_BAJISTA": "SHORT / BAJISTA",
}

CLAVES_FILTRO_ESTADOS_HM = (
    "hm_filtro_estados_activo",
    "hm_chk_long_alcista",
    "hm_chk_neutral",
    "hm_chk_short_bajista",
    "hm_subconjuntos_estados",
)

ESCENAS_MACRO = {
    "Día normal": ("NORMAL", "NEUTRAL", False),
    "Mercado alcista": ("RIESGO_ON", "ALCISTA", False),
    "Mercado defensivo": ("RIESGO_OFF", "BAJISTA", False),
    "Pausa por noticia / dato": ("EVENTO_PROXIMO", "NEUTRAL", True),
    "Personalizado": (None, None, None),
}

ALIAS_ESCENAS_MACRO = {
    "Mercado alcista (a favor de compras)": "Mercado alcista",
    "Mercado defensivo / cautela": "Mercado defensivo",
}

ETIQUETAS_MODO_MACRO = {
    "NORMAL": "Normal",
    "RIESGO_ON": "Apetito de riesgo",
    "RIESGO_OFF": "Cautela / Defensivo",
    "EVENTO_PROXIMO": "Evento próximo",
}

ETIQUETAS_SESGO_MACRO = {
    "NEUTRAL": "Neutral",
    "ALCISTA": "Alcista",
    "BAJISTA": "Bajista",
}


def estilo_activo(marco: str) -> str:
    return "Swing Trading" if marco in MARCOS_SWING else "Day Trading"


def escena_desde_cfg(cfg: dict) -> str:
    escena_guardada = str(cfg.get("escena_macro", "")).strip()
    escena_guardada = ALIAS_ESCENAS_MACRO.get(escena_guardada, escena_guardada)
    if escena_guardada in ESCENAS_MACRO:
        return escena_guardada

    modo = str(cfg.get("modo_macro", "NORMAL")).upper()
    sesgo = str(cfg.get("sesgo_macro", "NEUTRAL")).upper()
    bloqueo = bool(cfg.get("bloquear_evento_macro", False))

    if modo == "NORMAL" and sesgo == "NEUTRAL" and not bloqueo:
        return "Día normal"
    if modo == "RIESGO_ON" and sesgo == "ALCISTA" and not bloqueo:
        return "Mercado alcista"
    if modo == "RIESGO_OFF" and sesgo == "BAJISTA" and not bloqueo:
        return "Mercado defensivo"
    if modo == "EVENTO_PROXIMO" and bloqueo:
        return "Pausa por noticia / dato"
    return "Personalizado"


def limpiar_texto_celda(series: pd.Series, default_val: str) -> pd.Series:
    return (
        series.fillna(default_val)
        .astype(str)
        .str.strip()
        .replace(
            {
                "": default_val,
                "None": default_val,
                "NONE": default_val,
                "nan": default_val,
                "NaN": default_val,
            }
        )
    )


def normalizar_df_eventos(raw_eventos) -> pd.DataFrame:
    cols = ["activo", "hora_ny", "evento", "impacto", "activos", "todo_el_dia"]
    if isinstance(raw_eventos, pd.DataFrame):
        df = raw_eventos.copy()
    elif isinstance(raw_eventos, list):
        df = pd.DataFrame(raw_eventos)
    else:
        df = pd.DataFrame()

    fila_base = {
        "hora_ny": "08:30",
        "evento": "Dato Macro",
        "impacto": "ALTO",
        "activos": "TODOS",
        "todo_el_dia": False,
        "activo": False,
    }

    if df.empty:
        return pd.DataFrame([fila_base], columns=cols)

    if "activos" not in df.columns:
        if "mercado" in df.columns:
            df["activos"] = df["mercado"].apply(
                lambda v: "TODOS"
                if str(v).strip().upper()
                in ("", "NONE", "NAN", "ALL", "USD", "SPY", "QQQ", "EQUITIES", "MACRO")
                else str(v).strip().upper()
            )
        else:
            df["activos"] = "TODOS"

    for col, default_val in [
        ("hora_ny", "08:30"),
        ("evento", "Evento Macro"),
        ("impacto", "ALTO"),
        ("activos", "TODOS"),
        ("todo_el_dia", False),
        ("activo", False),
    ]:
        if col not in df.columns:
            df[col] = default_val

    hora_raw = limpiar_texto_celda(df["hora_ny"], "")
    evento_raw = limpiar_texto_celda(df["evento"], "")
    activos_raw = limpiar_texto_celda(df["activos"], "")
    es_fila_vacia = (hora_raw == "") & (evento_raw == "") & (activos_raw == "")
    df = df[~es_fila_vacia].copy()

    if df.empty:
        return pd.DataFrame([fila_base], columns=cols)

    df["hora_ny"] = limpiar_texto_celda(df["hora_ny"], "08:30")
    df["evento"] = limpiar_texto_celda(df["evento"], "Evento Macro")
    df["impacto"] = (
        limpiar_texto_celda(df["impacto"], "ALTO")
        .str.upper()
        .where(lambda s: s.isin(["ALTO", "MEDIO", "BAJO"]), "ALTO")
    )
    df["activos"] = limpiar_texto_celda(df["activos"], "TODOS").str.upper()
    df["todo_el_dia"] = df["todo_el_dia"].fillna(False).astype(bool)
    df["activo"] = df["activo"].fillna(False).astype(bool)
    return df[cols].reset_index(drop=True)


def ahora_ny_str() -> str:
    return datetime.now(ZoneInfo("America/New_York")).strftime("%Y-%m-%d %H:%M NY")


def restablecer_estado_macro_normal() -> None:
    cfg = st.session_state.setdefault("cfg_inicial", {})
    cfg.update(
        {
            "escena_macro": "Día normal",
            "modo_macro": "NORMAL",
            "sesgo_macro": "NEUTRAL",
            "pausa_inmediata_noticia": False,
            "bloquear_evento_macro": False,
        }
    )
    st.session_state["cfg_inicial"] = cfg

    st.session_state["macro_escena_select"] = "Día normal"
    st.session_state["macro_modo_select"] = "NORMAL"
    st.session_state["macro_sesgo_select"] = "NEUTRAL"
    st.session_state["macro_pausa_chk"] = False
    st.session_state["macro_bloqueo_chk"] = False


def recolectar_activos_disponibles(tickers_sel: list[str], cfg: dict) -> list[str]:
    return list(
        dict.fromkeys(
            [str(t).strip().upper() for t in st.session_state.get("opciones_tickers", []) if str(t).strip()]
            + [str(t).strip().upper() for t in tickers_sel if str(t).strip()]
            + [str(t).strip().upper() for t in st.session_state.get("favoritos_ejecucion", []) if str(t).strip()]
            + [str(t).strip().upper() for t in st.session_state.get("filtro_filas_especificos", []) if str(t).strip()]
            + [str(t).strip().upper() for t in cfg.get("filtro_filas_especificos", []) if str(t).strip()]
            + [str(t).strip().upper() for t in cfg.get("ntfy_tickers_especificos", []) if str(t).strip()]
            + [str(t).strip().upper() for t in cfg.get("ntfy_reglas_tickers", {}).keys() if str(t).strip()]
            + [
                str(a.get("ticker", "")).strip().upper()
                for a in st.session_state.get("alertas_precio_activas", [])
                if str(a.get("ticker", "")).strip()
            ]
            + [
                str(d.get("ticker", "")).strip().upper()
                for d in st.session_state.get("alertas_precio_disparadas", [])
                if str(d.get("ticker", "")).strip()
            ]
        )
    )


def normalizar_subconjunto_estados(
    long_alcista: bool = False,
    neutral: bool = False,
    short_bajista: bool = False,
) -> list[str]:
    """Devuelve el subconjunto ordenado de estados marcados."""
    estados: list[str] = []
    if long_alcista:
        estados.append("LONG_ALCISTA")
    if neutral:
        estados.append("NEUTRAL")
    if short_bajista:
        estados.append("SHORT_BAJISTA")
    return estados


def normalizar_subconjuntos_hm(raw_subconjuntos) -> list[list[str]]:
    """Normaliza una lista de subconjuntos evitando duplicados exactos y respetando el orden canónico."""
    datos = raw_subconjuntos
    if isinstance(datos, str) and datos.strip():
        try:
            datos = json.loads(datos.strip())
        except Exception:
            datos = []

    if not isinstance(datos, (list, tuple)):
        return []

    resultado: list[list[str]] = []
    vistos: set[tuple[str, ...]] = set()

    for item in datos:
        if isinstance(item, dict):
            candidatos = [
                k
                for k, v in item.items()
                if str(k).strip().upper() in ESTADOS_VALIDOS_HM and bool(v)
            ]
        elif isinstance(item, (list, tuple, set)):
            candidatos = [str(x).strip().upper() for x in item if str(x).strip()]
        else:
            candidatos = []

        set_est = {c for c in candidatos if c in ESTADOS_VALIDOS_HM}
        if not set_est:
            continue

        ordenado = [est for est in ORDEN_ESTADOS_HM if est in set_est]
        clave = tuple(ordenado)
        if clave not in vistos:
            vistos.add(clave)
            resultado.append(ordenado)

    return resultado


def formatear_subconjunto_estados(estados: list[str] | set[str] | tuple[str, ...]) -> str:
    set_est = {str(e).strip().upper() for e in (estados or []) if str(e).strip()}
    partes = [
        ETIQUETAS_ESTADOS_HM[est]
        for est in ORDEN_ESTADOS_HM
        if est in set_est
    ]
    return " + ".join(partes)


def _sincronizar_filtro_filas_a_cfg() -> None:
    cfg = st.session_state.setdefault("cfg_inicial", {})
    modo = str(st.session_state.get("filtro_filas_modo", "Todos los activos")).strip()
    if modo not in OPCIONES_FILTRO_FILAS:
        modo = "Todos los activos"
    especificos = [
        str(t).strip().upper()
        for t in st.session_state.get("filtro_filas_especificos", [])
        if str(t).strip()
    ]
    cfg["filtro_filas_modo"] = modo
    cfg["filtro_filas_especificos"] = list(dict.fromkeys(especificos))
    st.session_state["cfg_inicial"] = cfg


def _sincronizar_filtro_estados_hm_a_cfg() -> None:
    subconjuntos = normalizar_subconjuntos_hm(
        st.session_state.get("hm_subconjuntos_estados", [])
    )
    st.session_state["hm_subconjuntos_estados"] = subconjuntos

    estado_actual = {
        "hm_filtro_estados_activo": bool(
            st.session_state.get("hm_filtro_estados_activo", False)
        ),
        "hm_chk_long_alcista": bool(
            st.session_state.get("hm_chk_long_alcista", True)
        ),
        "hm_chk_neutral": bool(
            st.session_state.get("hm_chk_neutral", True)
        ),
        "hm_chk_short_bajista": bool(
            st.session_state.get("hm_chk_short_bajista", True)
        ),
        "hm_subconjuntos_estados": [list(s) for s in subconjuntos],
    }
    st.session_state["_hm_filtro_estados_cache"] = dict(estado_actual)

    cfg = st.session_state.setdefault("cfg_inicial", {})
    cfg.update(estado_actual)
    st.session_state["cfg_inicial"] = cfg


def render_controles_filtro_filas_tablas(
    activos_disponibles: list[str],
    cfg: dict | None = None,
) -> dict:
    cfg_actual = cfg if isinstance(cfg, dict) else st.session_state.get("cfg_inicial", {})

    modo_cfg = str(cfg_actual.get("filtro_filas_modo", "Todos los activos")).strip()
    if modo_cfg not in OPCIONES_FILTRO_FILAS:
        modo_cfg = "Todos los activos"

    esp_cfg = [
        str(t).strip().upper()
        for t in cfg_actual.get("filtro_filas_especificos", [])
        if str(t).strip()
    ]

    if "filtro_filas_modo" not in st.session_state:
        st.session_state["filtro_filas_modo"] = modo_cfg
    elif st.session_state["filtro_filas_modo"] not in OPCIONES_FILTRO_FILAS:
        st.session_state["filtro_filas_modo"] = modo_cfg

    if "filtro_filas_especificos" not in st.session_state:
        st.session_state["filtro_filas_especificos"] = list(dict.fromkeys(esp_cfg))

    opciones_seguras = list(
        dict.fromkeys(
            [str(t).strip().upper() for t in activos_disponibles if str(t).strip()]
            + [str(t).strip().upper() for t in st.session_state["filtro_filas_especificos"] if str(t).strip()]
        )
    )
    set_disp = set(opciones_seguras)
    st.session_state["filtro_filas_especificos"] = [
        t for t in st.session_state["filtro_filas_especificos"] if t in set_disp
    ]

    st.markdown("**Filtrar mapas de calor:**")
    modo = st.radio(
        "Mostrar filas de:",
        options=OPCIONES_FILTRO_FILAS,
        key="filtro_filas_modo",
        on_change=_sincronizar_filtro_filas_a_cfg,
    )
    seleccionados: list[str] = []
    if modo == "Activos en específico":
        st.multiselect(
            "Elige los activos a mostrar:",
            options=opciones_seguras,
            key="filtro_filas_especificos",
            on_change=_sincronizar_filtro_filas_a_cfg,
        )
        seleccionados = [
            t for t in st.session_state.get("filtro_filas_especificos", []) if t in set_disp
        ]

    _sincronizar_filtro_filas_a_cfg()
    return {
        "filtro_filas_modo": modo,
        "filtro_filas_especificos": seleccionados,
        "filtro_filas": {"modo": modo, "tickers": seleccionados},
    }


def render_controles_filtro_estados_heatmaps(cfg: dict) -> dict:
    if "_hm_ultima_seleccion_estados" not in st.session_state:
        st.session_state["_hm_ultima_seleccion_estados"] = {
            "long_alcista": bool(cfg.get("hm_chk_long_alcista", True)),
            "neutral": bool(cfg.get("hm_chk_neutral", True)),
            "short_bajista": bool(cfg.get("hm_chk_short_bajista", True)),
        }

    if "hm_filtro_estados_activo" not in st.session_state:
        st.session_state["hm_filtro_estados_activo"] = bool(
            cfg.get("hm_filtro_estados_activo", False)
        )

    if "hm_subconjuntos_estados" not in st.session_state:
        sub_cfg = normalizar_subconjuntos_hm(cfg.get("hm_subconjuntos_estados", []))
        if not sub_cfg and bool(cfg.get("hm_filtro_estados_activo", False)):
            sub_ini = normalizar_subconjunto_estados(
                long_alcista=bool(cfg.get("hm_chk_long_alcista", True)),
                neutral=bool(cfg.get("hm_chk_neutral", True)),
                short_bajista=bool(cfg.get("hm_chk_short_bajista", True)),
            )
            if sub_ini:
                sub_cfg = [sub_ini]
        st.session_state["hm_subconjuntos_estados"] = sub_cfg
    else:
        st.session_state["hm_subconjuntos_estados"] = normalizar_subconjuntos_hm(
            st.session_state["hm_subconjuntos_estados"]
        )

    st.session_state.setdefault("hm_aviso_subconjunto", "")

    ultima = st.session_state["_hm_ultima_seleccion_estados"]
    for k_widget, k_sel in (
        ("hm_chk_long_alcista", "long_alcista"),
        ("hm_chk_neutral", "neutral"),
        ("hm_chk_short_bajista", "short_bajista"),
    ):
        if k_widget not in st.session_state:
            st.session_state[k_widget] = bool(ultima.get(k_sel, True))

    def _sincronizar_ultima_seleccion() -> None:
        st.session_state["_hm_ultima_seleccion_estados"] = {
            "long_alcista": bool(st.session_state.get("hm_chk_long_alcista", False)),
            "neutral": bool(st.session_state.get("hm_chk_neutral", False)),
            "short_bajista": bool(st.session_state.get("hm_chk_short_bajista", False)),
        }
        st.session_state["hm_aviso_subconjunto"] = ""
        _sincronizar_filtro_estados_hm_a_cfg()

    def _al_cambiar_filtro_principal() -> None:
        if bool(st.session_state.get("hm_filtro_estados_activo", False)):
            sel = st.session_state.get("_hm_ultima_seleccion_estados", {})
            st.session_state["hm_chk_long_alcista"] = bool(sel.get("long_alcista", True))
            st.session_state["hm_chk_neutral"] = bool(sel.get("neutral", True))
            st.session_state["hm_chk_short_bajista"] = bool(sel.get("short_bajista", True))
        st.session_state["hm_aviso_subconjunto"] = ""
        _sincronizar_filtro_estados_hm_a_cfg()

    activo = bool(
        st.checkbox(
            "Filtrar por estado / dirección",
            key="hm_filtro_estados_activo",
            on_change=_al_cambiar_filtro_principal,
        )
    )

    subconjuntos_actuales = normalizar_subconjuntos_hm(
        st.session_state.get("hm_subconjuntos_estados", [])
    )

    if not activo:
        return {
            "activo": False,
            "long_alcista": bool(st.session_state["_hm_ultima_seleccion_estados"]["long_alcista"]),
            "neutral": bool(st.session_state["_hm_ultima_seleccion_estados"]["neutral"]),
            "short_bajista": bool(st.session_state["_hm_ultima_seleccion_estados"]["short_bajista"]),
            "subconjuntos": subconjuntos_actuales,
        }

    _, col_sub = st.columns([0.12, 0.88])
    with col_sub:
        long_alcista = bool(
            st.checkbox(
                "LONG / ALCISTA",
                key="hm_chk_long_alcista",
                on_change=_sincronizar_ultima_seleccion,
            )
        )
        neutral = bool(
            st.checkbox(
                "NEUTRAL",
                key="hm_chk_neutral",
                on_change=_sincronizar_ultima_seleccion,
            )
        )
        short_bajista = bool(
            st.checkbox(
                "SHORT / BAJISTA",
                key="hm_chk_short_bajista",
                on_change=_sincronizar_ultima_seleccion,
            )
        )

        sub_seleccionado = normalizar_subconjunto_estados(
            long_alcista=long_alcista,
            neutral=neutral,
            short_bajista=short_bajista,
        )
        texto_seleccion = formatear_subconjunto_estados(sub_seleccionado) or "Ninguno"
        st.caption(f"Subconjunto seleccionado: **{texto_seleccion}**")

        if st.button(
            "➕ Agregar subconjunto",
            key="btn_agregar_subconjunto_hm",
            use_container_width=True,
        ):
            if not sub_seleccionado:
                st.session_state["hm_aviso_subconjunto"] = (
                    "⚠️ Marca al menos un estado antes de agregar el subconjunto."
                )
            elif sub_seleccionado in subconjuntos_actuales:
                st.session_state["hm_aviso_subconjunto"] = (
                    f"ℹ️ El subconjunto **{texto_seleccion}** ya está cargado."
                )
            else:
                subconjuntos_actuales.append(sub_seleccionado)
                st.session_state["hm_subconjuntos_estados"] = subconjuntos_actuales
                st.session_state["hm_aviso_subconjunto"] = ""
                _sincronizar_filtro_estados_hm_a_cfg()
            st.rerun()

        aviso_sub = str(st.session_state.get("hm_aviso_subconjunto", "")).strip()
        if aviso_sub:
            st.warning(aviso_sub)

        st.markdown("**Subconjuntos cargados:**")
        if not subconjuntos_actuales:
            st.caption("Sin subconjuntos cargados (no se mostrarán filas hasta agregar al menos uno).")
        else:
            for idx, sub in enumerate(list(subconjuntos_actuales)):
                c_lbl, c_rem = st.columns([4.2, 0.8])
                c_lbl.markdown(f"• **{formatear_subconjunto_estados(sub)}**")
                if c_rem.button("✖", key=f"quitar_subconjunto_hm_{idx}", help="Quitar subconjunto"):
                    actualizados = [
                        s for i, s in enumerate(subconjuntos_actuales) if i != idx
                    ]
                    st.session_state["hm_subconjuntos_estados"] = actualizados
                    st.session_state["hm_aviso_subconjunto"] = ""
                    _sincronizar_filtro_estados_hm_a_cfg()
                    st.rerun()

            if st.button(
                "🗑️ Limpiar subconjuntos",
                key="btn_limpiar_subconjuntos_hm",
                use_container_width=True,
            ):
                st.session_state["hm_subconjuntos_estados"] = []
                st.session_state["hm_aviso_subconjunto"] = ""
                _sincronizar_filtro_estados_hm_a_cfg()
                st.rerun()

    st.session_state["_hm_ultima_seleccion_estados"] = {
        "long_alcista": long_alcista,
        "neutral": neutral,
        "short_bajista": short_bajista,
    }

    return {
        "activo": True,
        "long_alcista": long_alcista,
        "neutral": neutral,
        "short_bajista": short_bajista,
        "subconjuntos": normalizar_subconjuntos_hm(
            st.session_state.get("hm_subconjuntos_estados", [])
        ),
    }


def filtrar_df_por_ticker(
    df: pd.DataFrame | None,
    modo: str,
    favoritos: list[str] | None = None,
    especificos: list[str] | None = None,
    col_ticker: str = "Ticker",
) -> pd.DataFrame:
    if df is None or df.empty or col_ticker not in df.columns:
        return pd.DataFrame() if df is None else df.iloc[0:0].copy()

    modo_limpio = str(modo or "Todos los activos").strip()
    if modo_limpio == "Solo favoritos":
        objetivos = list(
            dict.fromkeys(
                str(t).strip().upper() for t in (favoritos or []) if str(t).strip()
            )
        )
    elif modo_limpio == "Activos en específico":
        objetivos = list(
            dict.fromkeys(
                str(t).strip().upper() for t in (especificos or []) if str(t).strip()
            )
        )
    else:
        return df.copy()

    if not objetivos:
        return df.iloc[0:0].copy()

    df_work = df.copy()
    df_work["_tk_norm"] = df_work[col_ticker].astype(str).str.strip().str.upper()
    objetivos_presentes = [t for t in objetivos if t in set(df_work["_tk_norm"])]
    if not objetivos_presentes:
        return df.iloc[0:0].copy()

    filtrado = df_work[df_work["_tk_norm"].isin(set(objetivos_presentes))].copy()
    orden_map = {tk: idx for idx, tk in enumerate(objetivos_presentes)}
    filtrado["_orden_filtro"] = filtrado["_tk_norm"].map(orden_map)
    filtrado = (
        filtrado.sort_values("_orden_filtro")
        .drop(columns=["_tk_norm", "_orden_filtro"])
        .reset_index(drop=True)
    )
    return filtrado


def filtrar_df_por_estados_fila(
    df: pd.DataFrame | None,
    activo: bool,
    long_alcista: bool = False,
    short_bajista: bool = False,
    neutral: bool = False,
    subconjuntos: list[set[str] | list[str] | tuple[str, ...]] | None = None,
    excluir_cols: set[str] | None = None,
) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame() if df is None else df.iloc[0:0].copy()

    if not activo:
        return df.copy()

    subconjuntos_objetivo: list[set[str]] = []
    if subconjuntos is not None:
        for sub in normalizar_subconjuntos_hm(subconjuntos):
            set_sub = set(sub)
            if set_sub and set_sub not in subconjuntos_objetivo:
                subconjuntos_objetivo.append(set_sub)
    else:
        sub_actual: set[str] = set()
        if long_alcista:
            sub_actual.add("LONG_ALCISTA")
        if short_bajista:
            sub_actual.add("SHORT_BAJISTA")
        if neutral:
            sub_actual.add("NEUTRAL")
        if sub_actual:
            subconjuntos_objetivo.append(sub_actual)

    if not subconjuntos_objetivo:
        return df.iloc[0:0].copy()

    ignorar = {
        str(c).strip().upper()
        for c in (excluir_cols or {"TICKER", "MARCO", "HORA_NY"})
    }
    cols_evaluar = [
        c for c in df.columns if str(c).strip().upper() not in ignorar
    ]
    if not cols_evaluar:
        return df.iloc[0:0].copy()

    def _categorizar_valor(valor) -> list[str]:
        if valor is None or (isinstance(valor, float) and pd.isna(valor)):
            return []
        txt = str(valor).strip().upper()
        if not txt or txt in ("-", "N/A", "NONE", "NAN"):
            return []
        tokens = [
            tok.strip()
            for tok in txt.replace(",", "/").replace("|", "/").split("/")
            if tok.strip()
        ]
        cats: list[str] = []
        for tok in tokens:
            if tok in ESTADOS_LONG_ALCISTA:
                cats.append("LONG_ALCISTA")
            elif tok in ESTADOS_SHORT_BAJISTA:
                cats.append("SHORT_BAJISTA")
            elif tok in ESTADOS_NEUTRAL:
                cats.append("NEUTRAL")
        return cats

    def _fila_cumple(row: pd.Series) -> bool:
        cats_fila: set[str] = set()
        for col in cols_evaluar:
            cats_fila.update(_categorizar_valor(row[col]))
        if not cats_fila:
            return False
        return any(cats_fila == sub_exacto for sub_exacto in subconjuntos_objetivo)

    mascara = df.apply(_fila_cumple, axis=1)
    return df[mascara].copy().reset_index(drop=True)


def filtrar_heatmaps_conjuntos_por_estados(
    df_est: pd.DataFrame | None,
    df_ind: pd.DataFrame | None,
    activo: bool,
    long_alcista: bool = False,
    short_bajista: bool = False,
    neutral: bool = False,
    subconjuntos: list[set[str] | list[str] | tuple[str, ...]] | None = None,
    col_ticker: str = "Ticker",
    excluir_cols: set[str] | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    base_est = pd.DataFrame() if df_est is None else df_est.copy()
    base_ind = pd.DataFrame() if df_ind is None else df_ind.copy()

    if not activo:
        return base_est, base_ind

    if base_est.empty or base_ind.empty or col_ticker not in base_est.columns or col_ticker not in base_ind.columns:
        return base_est.iloc[0:0].copy(), base_ind.iloc[0:0].copy()

    cols_est = [
        c for c in base_est.columns
        if c in ("E1_ORB", "E2_VWAP", "E3_ST", "E4_SQZ", "E5_VOL", "E6_PB")
        or (str(c).startswith("E") and len(str(c)) > 1 and str(c)[1].isdigit())
    ]
    cols_ind = [
        c for c in base_ind.columns
        if c in ("I1_EMA", "I2_ADX", "I3_RSI", "I4_BB")
        or (str(c).startswith("I") and len(str(c)) > 1 and str(c)[1].isdigit())
    ]

    est_work = base_est[[col_ticker] + cols_est].copy()
    ind_work = base_ind[[col_ticker] + cols_ind].copy()
    est_work["_tk_join"] = est_work[col_ticker].astype(str).str.strip().str.upper()
    ind_work["_tk_join"] = ind_work[col_ticker].astype(str).str.strip().str.upper()

    df_combinado = pd.merge(
        est_work[["_tk_join"] + cols_est],
        ind_work[["_tk_join"] + cols_ind],
        on="_tk_join",
        how="inner",
    )

    cumple_df = filtrar_df_por_estados_fila(
        df_combinado,
        activo=activo,
        long_alcista=long_alcista,
        short_bajista=short_bajista,
        neutral=neutral,
        subconjuntos=subconjuntos,
        excluir_cols={"_tk_join"},
    )

    tickers_validos = set(cumple_df["_tk_join"].tolist()) if not cumple_df.empty else set()
    est_filtrado = (
        base_est[base_est[col_ticker].astype(str).str.strip().str.upper().isin(tickers_validos)]
        .copy()
        .reset_index(drop=True)
    )
    ind_filtrado = (
        base_ind[base_ind[col_ticker].astype(str).str.strip().str.upper().isin(tickers_validos)]
        .copy()
        .reset_index(drop=True)
    )
    return est_filtrado, ind_filtrado
