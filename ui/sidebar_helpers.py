from datetime import datetime
import json
import math
from zoneinfo import ZoneInfo
import pandas as pd
import streamlit as st
from ui import alcances_avisos
from ui.ticker_cache import precargar_campo_cache, render_boton_cargar_cache


MARCOS_INTRADIA = ["5m", "15m", "1h"]
MARCOS_SWING = ["4h", "1D", "1W"]
OPCIONES_MARCO = MARCOS_INTRADIA + MARCOS_SWING
OPCIONES_FILTRO_FILAS = ["Todos los activos", "Solo favoritos", "Activos en específico"]
OPCIONES_ORDEN_HEATMAPS = (
    "Sin ordenamiento",
    "Mayor cantidad de métricas en verde",
    "Menor cantidad de métricas en verde",
    "Mayor cantidad de métricas en rojo",
    "Menor cantidad de métricas en rojo",
    "Mayor cantidad de métricas en gris",
    "Menor cantidad de métricas en gris",
)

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
    "hm_orden_metricas",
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


def _leer_mapa_expanders_qp() -> dict[str, bool]:
    """Lee el mapa compactado `exp` desde `st.query_params` (ej. `cfg:1,pm:1`)."""
    try:
        raw = st.query_params.get("exp")
    except Exception:
        return {}
    if isinstance(raw, list):
        raw = raw[0] if raw else ""
    txt = str(raw or "").strip()
    if not txt:
        return {}
    res: dict[str, bool] = {}
    for token in txt.split(","):
        token = token.strip()
        if ":" not in token:
            continue
        cid, val = token.split(":", 1)
        cid = cid.strip()
        val_l = val.strip().lower()
        if cid and val_l in ("1", "true", "yes"):
            res[cid] = True
        elif cid and val_l in ("0", "false", "no"):
            res[cid] = False
    return res


def _guardar_estado_expander_qp(
    short_id: str,
    abierto: bool,
    *,
    legacy_qp_key: str | None = None,
) -> None:
    """Guarda en `st.query_params` el estado de un expander para sobrevivir recargas F5."""
    try:
        mapa = _leer_mapa_expanders_qp()
        mapa[str(short_id)] = bool(abierto)
        st.query_params["exp"] = ",".join(
            f"{k}:{'1' if v else '0'}" for k, v in sorted(mapa.items())
        )
        if legacy_qp_key:
            st.query_params[legacy_qp_key] = "1" if abierto else "0"
    except Exception:
        pass


def expander_persistente(
    label: str,
    *,
    key: str,
    short_id: str,
    default_expanded: bool = False,
    sidebar: bool = False,
    forzar_abierto: bool = False,
    legacy_qp_key: str | None = None,
):
    """
    Crea un `st.expander` (o `st.sidebar.expander`) que conserva su estado abierto/cerrado
    tanto ante reruns/auto-refrescos de Streamlit como ante recargas completas del navegador (F5).
    """
    mem_key = f"_mem_{key}"

    def _sync_cb() -> None:
        val = bool(st.session_state.get(key, False))
        st.session_state[mem_key] = val
        _guardar_estado_expander_qp(short_id, val, legacy_qp_key=legacy_qp_key)

    if forzar_abierto:
        st.session_state[key] = True
        st.session_state[mem_key] = True
    elif key not in st.session_state:
        if mem_key in st.session_state:
            init_val = bool(st.session_state[mem_key])
        else:
            qp_val = _leer_mapa_expanders_qp().get(short_id)
            if qp_val is None and legacy_qp_key:
                try:
                    raw_leg = st.query_params.get(legacy_qp_key)
                    if isinstance(raw_leg, list):
                        raw_leg = raw_leg[0] if raw_leg else None
                    if raw_leg is not None:
                        txt_leg = str(raw_leg).strip().lower()
                        if txt_leg in ("1", "true", "yes"):
                            qp_val = True
                        elif txt_leg in ("0", "false", "no"):
                            qp_val = False
                except Exception:
                    qp_val = None
            init_val = qp_val if qp_val is not None else bool(default_expanded)
        st.session_state[key] = init_val
        st.session_state[mem_key] = init_val

    contenedor = st.sidebar if sidebar else st
    try:
        exp = contenedor.expander(
            label,
            key=key,
            on_change=_sync_cb,
        )
    except TypeError:
        exp = contenedor.expander(
            label,
            expanded=bool(st.session_state.get(key, default_expanded)),
        )
    st.session_state[mem_key] = bool(st.session_state.get(key, default_expanded))
    return exp


def _leer_mapa_ui_qp() -> dict[str, int]:
    """Lee el mapa compactado `ui` desde `st.query_params` (ej. `pma:1,pmt:1,t1t:1`)."""
    try:
        raw = st.query_params.get("ui")
    except Exception:
        return {}
    if isinstance(raw, list):
        raw = raw[0] if raw else ""
    txt = str(raw or "").strip()
    if not txt:
        return {}
    res: dict[str, int] = {}
    for token in txt.split(","):
        token = token.strip()
        if ":" not in token:
            continue
        cid, val = token.split(":", 1)
        cid = cid.strip()
        try:
            idx = int(val.strip())
        except (TypeError, ValueError):
            continue
        if cid and idx >= 0:
            res[cid] = idx
    return res


def _guardar_estado_ui_qp(short_id: str, indice: int) -> None:
    """Guarda en `st.query_params['ui']` la selección de un control para sobrevivir recargas F5."""
    try:
        mapa = _leer_mapa_ui_qp()
        mapa[str(short_id)] = max(0, int(indice))
        st.query_params["ui"] = ",".join(
            f"{k}:{v}" for k, v in sorted(mapa.items())
        )
    except Exception:
        pass


def radio_persistente(
    label: str,
    options: list[str] | tuple[str, ...],
    *,
    key: str,
    short_id: str,
    horizontal: bool = True,
    default_index: int = 0,
    help: str | None = None,
) -> str:
    """
    Renderiza un `st.radio` que conserva su selección ante reruns, desmontajes temporales
    y recargas completas del navegador (F5) mediante `st.query_params['ui']`.
    """
    opts = list(options)
    if not opts:
        raise ValueError("radio_persistente requiere al menos una opción.")
    def_idx = max(0, min(int(default_index), len(opts) - 1))
    mem_key = f"_mem_{key}"

    def _sync_radio_cb() -> None:
        val = st.session_state.get(key)
        if val in opts:
            st.session_state[mem_key] = val
            _guardar_estado_ui_qp(short_id, opts.index(val))

    if key not in st.session_state or st.session_state.get(key) not in opts:
        if mem_key in st.session_state and st.session_state.get(mem_key) in opts:
            init_val = st.session_state[mem_key]
        else:
            qp_idx = _leer_mapa_ui_qp().get(short_id)
            if qp_idx is not None and 0 <= qp_idx < len(opts):
                init_val = opts[qp_idx]
            else:
                init_val = opts[def_idx]
        st.session_state[key] = init_val
        st.session_state[mem_key] = init_val
    else:
        # Reafirmar el valor en cada ejecución (igual que las casillas): tras reruns forzados
        # (p. ej. al aplicar un Chunckie) el navegador vuelve a recibir la selección vigente.
        st.session_state[key] = st.session_state[key]

    elegido = st.radio(
        label,
        options=opts,
        horizontal=horizontal,
        key=key,
        help=help,
        on_change=_sync_radio_cb,
    )
    if elegido in opts:
        st.session_state[mem_key] = elegido
    return str(elegido)


MAX_FILAS_PAGINACION = 10
OPCIONES_TAMANO_PAGINACION = (5, 10)
_PAG_MEM_MIRROR = True


def calcular_rango_paginacion(
    total_filas: int,
    *,
    pagina: int = 1,
    tamano_pagina: int = MAX_FILAS_PAGINACION,
    ver_todos: bool = False,
) -> tuple[int, int, int, int, int]:
    """
    Calcula `(inicio, fin, pagina_clamped, total_paginas, tam_efectivo)` para paginar
    una secuencia de `total_filas` respetando `MAX_FILAS_PAGINACION = 10`.
    """
    n = max(0, int(total_filas))
    tam = max(1, min(int(tamano_pagina or MAX_FILAS_PAGINACION), MAX_FILAS_PAGINACION))
    if n == 0:
        return 0, 0, 1, 1, tam
    if ver_todos:
        return 0, n, 1, 1, tam
    total_pags = max(1, int(math.ceil(n / float(tam))))
    pag = max(1, min(int(pagina or 1), total_pags))
    inicio = (pag - 1) * tam
    fin = min(n, inicio + tam)
    return inicio, fin, pag, total_pags, tam


def _normalizar_opciones_pag(
    opciones_tamano: tuple[int, ...] = OPCIONES_TAMANO_PAGINACION,
    default_tamano: int = MAX_FILAS_PAGINACION,
) -> tuple[list[int], int]:
    opts = sorted(
        {
            max(1, min(int(x), MAX_FILAS_PAGINACION))
            for x in (opciones_tamano or OPCIONES_TAMANO_PAGINACION)
        }
    )
    if not opts:
        opts = [5, MAX_FILAS_PAGINACION]
    def_t = max(1, min(int(default_tamano or MAX_FILAS_PAGINACION), MAX_FILAS_PAGINACION))
    if def_t not in opts:
        def_t = opts[-1]
    return opts, def_t


def preparar_paginacion(
    total_filas: int,
    *,
    key: str,
    permitir_todos: bool = False,
    default_tamano: int = MAX_FILAS_PAGINACION,
    opciones_tamano: tuple[int, ...] = OPCIONES_TAMANO_PAGINACION,
) -> dict:
    """
    Lee y normaliza el estado actual de paginación desde `st.session_state` ANTES de
    recortar y renderizar una tabla o gráfico. Compatible con colocar la barra arriba o abajo.
    """
    opts, def_t = _normalizar_opciones_pag(opciones_tamano, default_tamano)
    k_tam = f"pag_tam_{key}"
    k_pag = f"pag_num_{key}"
    k_all = f"pag_all_{key}"
    k_tam_mem = f"_mem_{k_tam}"
    k_all_mem = f"_mem_{k_all}"

    if k_tam not in st.session_state and k_tam_mem in st.session_state:
        st.session_state[k_tam] = st.session_state[k_tam_mem]
    tam_raw = st.session_state.get(k_tam, def_t)
    try:
        tam_val = int(tam_raw)
    except (TypeError, ValueError):
        tam_val = def_t
    if tam_val not in opts:
        tam_val = def_t
    st.session_state[k_tam] = tam_val
    st.session_state[k_tam_mem] = tam_val

    if permitir_todos:
        if k_all not in st.session_state and k_all_mem in st.session_state:
            st.session_state[k_all] = bool(st.session_state[k_all_mem])
        st.session_state.setdefault(k_all, False)
        ver_todos = bool(st.session_state.get(k_all, False))
        st.session_state[k_all_mem] = ver_todos
    else:
        ver_todos = False

    pag_raw = st.session_state.get(k_pag, 1)
    try:
        pag_val = int(pag_raw)
    except (TypeError, ValueError):
        pag_val = 1

    inicio, fin, pag_ok, total_pags, tam_ok = calcular_rango_paginacion(
        total_filas,
        pagina=pag_val,
        tamano_pagina=tam_val,
        ver_todos=ver_todos,
    )
    st.session_state[k_pag] = pag_ok
    return {
        "key": key,
        "total": max(0, int(total_filas)),
        "inicio": inicio,
        "fin": fin,
        "pagina": pag_ok,
        "total_paginas": total_pags,
        "tamano": tam_ok,
        "ver_todos": ver_todos,
        "opciones_tamano": opts,
        "permitir_todos": bool(permitir_todos),
    }


def render_barra_paginacion(
    estado: dict,
    *,
    etiqueta_todos: str = "Ver todos",
    etiqueta_items: str = "filas",
) -> None:
    """Renderiza una barra compacta de paginación (máx. 10 filas/pág. y opción 'Ver todos' si aplica)."""
    total = int(estado.get("total", 0))
    if total <= 0:
        return

    key = str(estado["key"])
    k_tam = f"pag_tam_{key}"
    k_pag = f"pag_num_{key}"
    k_all = f"pag_all_{key}"
    opts = list(estado.get("opciones_tamano") or [5, MAX_FILAS_PAGINACION])
    permitir_todos = bool(estado.get("permitir_todos", False))
    ver_todos = bool(estado.get("ver_todos", False)) and permitir_todos
    pag = int(estado.get("pagina", 1))
    total_pags = int(estado.get("total_paginas", 1))
    inicio = int(estado.get("inicio", 0))
    fin = int(estado.get("fin", total))

    def _ir_pagina_cb(nueva_pag: int) -> None:
        st.session_state[k_pag] = max(1, int(nueva_pag))

    def _reset_pag_cb() -> None:
        st.session_state[k_pag] = 1
        if k_tam in st.session_state:
            st.session_state[f"_mem_{k_tam}"] = st.session_state[k_tam]
        if permitir_todos and k_all in st.session_state:
            st.session_state[f"_mem_{k_all}"] = bool(st.session_state[k_all])

    if ver_todos:
        resumen_txt = f"Mostrando <strong>{total}</strong> de <strong>{total}</strong> {etiqueta_items} (todos)"
    else:
        resumen_txt = (
            f"Mostrando <strong>{inicio + 1}–{fin}</strong> de <strong>{total}</strong> {etiqueta_items} · "
            f"Pág. <strong>{pag}/{total_pags}</strong>"
        )

    if permitir_todos:
        c_tam, c_all, c_prev, c_info, c_next = st.columns(
            [1.25, 1.35, 0.55, 1.85, 0.55], vertical_alignment="center"
        )
        c_tam.selectbox(
            "Filas por página",
            options=opts,
            format_func=lambda n: f"{n} {etiqueta_items} / pág.",
            key=k_tam,
            disabled=ver_todos,
            label_visibility="collapsed",
            on_change=_reset_pag_cb,
        )
        c_all.checkbox(
            etiqueta_todos,
            key=k_all,
            on_change=_reset_pag_cb,
        )
    else:
        c_tam, c_prev, c_info, c_next = st.columns(
            [1.4, 0.55, 2.2, 0.55], vertical_alignment="center"
        )
        c_tam.selectbox(
            "Filas por página",
            options=opts,
            format_func=lambda n: f"{n} {etiqueta_items} / pág.",
            key=k_tam,
            label_visibility="collapsed",
            on_change=_reset_pag_cb,
        )

    c_prev.button(
        "◀️",
        key=f"pag_prev_{key}",
        disabled=ver_todos or pag <= 1,
        use_container_width=True,
        help="Página anterior",
        on_click=_ir_pagina_cb,
        args=(pag - 1,),
    )
    c_info.markdown(
        f"<div style='text-align:center; font-size:0.86rem; opacity:0.85;'>{resumen_txt}</div>",
        unsafe_allow_html=True,
    )
    c_next.button(
        "▶️",
        key=f"pag_next_{key}",
        disabled=ver_todos or pag >= total_pags,
        use_container_width=True,
        help="Página siguiente",
        on_click=_ir_pagina_cb,
        args=(pag + 1,),
    )


def paginar_tabla(
    total_filas: int,
    *,
    key: str,
    permitir_todos: bool = False,
    etiqueta_todos: str = "Ver todos",
    default_tamano: int = MAX_FILAS_PAGINACION,
    opciones_tamano: tuple[int, ...] = OPCIONES_TAMANO_PAGINACION,
    etiqueta_items: str = "filas",
) -> dict:
    """Prepara la paginación y renderiza la barra de controles inmediatamente arriba del bloque."""
    estado = preparar_paginacion(
        total_filas,
        key=key,
        permitir_todos=permitir_todos,
        default_tamano=default_tamano,
        opciones_tamano=opciones_tamano,
    )
    render_barra_paginacion(
        estado,
        etiqueta_todos=etiqueta_todos,
        etiqueta_items=etiqueta_items,
    )
    return estado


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
                str(t).strip().upper()
                for clave in ("ntfy_mov_tickers", *alcances_avisos.CLAVES_TICKERS)
                for t in cfg.get(clave, [])
                if str(t).strip()
            ]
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
    cfg["filtro_filas_modo"] = modo
    if "filtro_filas_especificos" in st.session_state:
        especificos = [
            str(t).strip().upper()
            for t in st.session_state.get("filtro_filas_especificos", [])
            if str(t).strip()
        ]
        cfg["filtro_filas_especificos"] = list(dict.fromkeys(especificos))
    st.session_state["cfg_inicial"] = cfg


def _sincronizar_filtro_estados_hm_a_cfg() -> None:
    subconjuntos = normalizar_subconjuntos_hm(
        st.session_state.get("hm_subconjuntos_estados", [])
    )
    st.session_state["hm_subconjuntos_estados"] = subconjuntos

    orden_hm = str(
        st.session_state.get("hm_orden_metricas", "Sin ordenamiento") or "Sin ordenamiento"
    ).strip()
    if orden_hm not in OPCIONES_ORDEN_HEATMAPS:
        orden_hm = "Sin ordenamiento"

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
        "hm_orden_metricas": orden_hm,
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


def render_barra_filtros_mapas_calor(
    activos_disponibles: list[str],
    cfg: dict | None = None,
    key_pag: str = "hm_tab1",
) -> dict:
    """
    Barra horizontal minimalista debajo del paginador de los mapas de calor:
    - Lista desplegable para 'Mostrar filas de:' (+ multiselect inline si es 'Activos en específico').
    - Selector horizontal de subgrupos de estados con botón ➕ y chips removibles (✕ / Limpiar),
      igual que los filtros de tablas: solo filtran los subgrupos agregados.
    """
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
            + [
                str(t).strip().upper()
                for t in st.session_state["filtro_filas_especificos"]
                if str(t).strip()
            ]
        )
    )
    set_disp = set(opciones_seguras)
    st.session_state["filtro_filas_especificos"] = [
        t for t in st.session_state["filtro_filas_especificos"] if t in set_disp
    ]

    if "hm_subconjuntos_estados" not in st.session_state:
        activo_cfg = bool(cfg_actual.get("hm_filtro_estados_activo", False))
        sub_cfg = normalizar_subconjuntos_hm(cfg_actual.get("hm_subconjuntos_estados", []))
        if not activo_cfg:
            sub_cfg = []
        elif not sub_cfg:
            sub_ini = normalizar_subconjunto_estados(
                long_alcista=bool(cfg_actual.get("hm_chk_long_alcista", True)),
                neutral=bool(cfg_actual.get("hm_chk_neutral", True)),
                short_bajista=bool(cfg_actual.get("hm_chk_short_bajista", True)),
            )
            if sub_ini:
                sub_cfg = [sub_ini]
        st.session_state["hm_subconjuntos_estados"] = sub_cfg
    else:
        st.session_state["hm_subconjuntos_estados"] = normalizar_subconjuntos_hm(
            st.session_state["hm_subconjuntos_estados"]
        )

    subconjuntos_actuales = list(st.session_state["hm_subconjuntos_estados"])
    st.session_state["hm_filtro_estados_activo"] = bool(subconjuntos_actuales)
    st.session_state.setdefault("hm_sub_borrador", [])

    orden_cfg = str(cfg_actual.get("hm_orden_metricas", "Sin ordenamiento") or "Sin ordenamiento").strip()
    if orden_cfg not in OPCIONES_ORDEN_HEATMAPS:
        orden_cfg = "Sin ordenamiento"
    if "hm_orden_metricas" not in st.session_state:
        st.session_state["hm_orden_metricas"] = orden_cfg
    elif st.session_state["hm_orden_metricas"] not in OPCIONES_ORDEN_HEATMAPS:
        st.session_state["hm_orden_metricas"] = orden_cfg

    def _on_cambio_filas() -> None:
        st.session_state[f"pag_num_{key_pag}"] = 1
        _sincronizar_filtro_filas_a_cfg()

    def _on_cambio_orden_hm() -> None:
        st.session_state[f"pag_num_{key_pag}"] = 1
        _sincronizar_filtro_estados_hm_a_cfg()

    def _agregar_subgrupo_cb() -> None:
        raw_sel = list(st.session_state.get("hm_sub_borrador", []) or [])
        sel_set = {str(e).strip().upper() for e in raw_sel}
        sub_n = normalizar_subconjunto_estados(
            long_alcista=("LONG_ALCISTA" in sel_set),
            neutral=("NEUTRAL" in sel_set),
            short_bajista=("SHORT_BAJISTA" in sel_set),
        )
        if not sub_n:
            return
        actuales = normalizar_subconjuntos_hm(
            st.session_state.get("hm_subconjuntos_estados", [])
        )
        if sub_n not in actuales:
            actuales.append(sub_n)
        st.session_state["hm_subconjuntos_estados"] = actuales
        st.session_state["hm_filtro_estados_activo"] = bool(actuales)
        st.session_state["hm_sub_borrador"] = []
        st.session_state[f"pag_num_{key_pag}"] = 1
        _sincronizar_filtro_estados_hm_a_cfg()

    modo_prev = str(st.session_state.get("filtro_filas_modo", modo_cfg)).strip()
    if modo_prev == "Activos en específico":
        c_mlbl, c_msel, c_esp, c_ecache, c_olbl, c_osel, c_slbl, c_ssel, c_sadd = st.columns(
            [0.80, 1.30, 1.38, 0.36, 0.52, 1.80, 0.66, 1.55, 0.36],
            vertical_alignment="center",
        )
    else:
        c_mlbl, c_msel, c_olbl, c_osel, c_slbl, c_ssel, c_sadd = st.columns(
            [0.85, 1.45, 0.55, 2.1, 0.72, 1.9, 0.38],
            vertical_alignment="center",
        )
        c_esp = None
        c_ecache = None

    c_mlbl.caption("Mostrar filas de:")
    modo = str(
        c_msel.selectbox(
            "Mostrar filas de:",
            options=list(OPCIONES_FILTRO_FILAS),
            key="filtro_filas_modo",
            label_visibility="collapsed",
            on_change=_on_cambio_filas,
        )
    )

    seleccionados: list[str] = []
    if c_esp is not None and modo == "Activos en específico":
        precargar_campo_cache(
            "filtro_filas_especificos",
            opciones=opciones_seguras,
            callback_post=_on_cambio_filas,
        )
        c_esp.multiselect(
            "Activos en específico",
            options=opciones_seguras,
            key="filtro_filas_especificos",
            placeholder="Elige activos...",
            label_visibility="collapsed",
            on_change=_on_cambio_filas,
        )
        if c_ecache is not None:
            render_boton_cargar_cache(
                c_ecache,
                key="btn_cache_load_hm_esp",
                destino_widget_key="filtro_filas_especificos",
                modo="multiselect",
                opciones=opciones_seguras,
                callback_post=_on_cambio_filas,
            )
        seleccionados = [
            t for t in st.session_state.get("filtro_filas_especificos", []) if t in set_disp
        ]
    elif modo == "Activos en específico":
        seleccionados = [
            t for t in st.session_state.get("filtro_filas_especificos", []) if t in set_disp
        ]

    c_olbl.caption("Orden:")
    orden_metricas = str(
        c_osel.selectbox(
            "Ordenar mapas de calor",
            options=list(OPCIONES_ORDEN_HEATMAPS),
            key="hm_orden_metricas",
            label_visibility="collapsed",
            on_change=_on_cambio_orden_hm,
        )
    )

    c_slbl.caption("Subgrupos:")
    borrador_sel = list(
        c_ssel.multiselect(
            "Subgrupo de estados",
            options=list(ORDEN_ESTADOS_HM),
            format_func=lambda e: ETIQUETAS_ESTADOS_HM.get(e, str(e)),
            key="hm_sub_borrador",
            placeholder="Elige estado(s) para subgrupo...",
            label_visibility="collapsed",
        )
    )
    c_sadd.button(
        "➕",
        key="btn_agregar_subconjunto_hm",
        disabled=not bool(borrador_sel),
        help="Agregar este subgrupo de estados al filtro de los mapas de calor.",
        use_container_width=True,
        on_click=_agregar_subgrupo_cb,
    )

    subconjuntos_actuales = normalizar_subconjuntos_hm(
        st.session_state.get("hm_subconjuntos_estados", [])
    )
    st.session_state["hm_filtro_estados_activo"] = bool(subconjuntos_actuales)

    if subconjuntos_actuales:
        def _quitar_subgrupo_cb(idx_rm: int) -> None:
            lst = normalizar_subconjuntos_hm(
                st.session_state.get("hm_subconjuntos_estados", [])
            )
            if 0 <= idx_rm < len(lst):
                lst.pop(idx_rm)
            st.session_state["hm_subconjuntos_estados"] = lst
            st.session_state["hm_filtro_estados_activo"] = bool(lst)
            st.session_state[f"pag_num_{key_pag}"] = 1
            _sincronizar_filtro_estados_hm_a_cfg()

        def _limpiar_subgrupos_cb() -> None:
            st.session_state["hm_subconjuntos_estados"] = []
            st.session_state["hm_filtro_estados_activo"] = False
            st.session_state["hm_sub_borrador"] = []
            st.session_state[f"pag_num_{key_pag}"] = 1
            _sincronizar_filtro_estados_hm_a_cfg()

        n_subs = len(subconjuntos_actuales)
        cols_chips = st.columns(
            [0.85] + [1.85] * n_subs + [0.85],
            vertical_alignment="center",
        )
        cols_chips[0].caption("Subgrupos:")
        for idx_s, sub in enumerate(subconjuntos_actuales):
            cols_chips[idx_s + 1].button(
                f"✕ {formatear_subconjunto_estados(sub)}",
                key=f"quitar_subconjunto_hm_{idx_s}",
                use_container_width=True,
                help="Quitar este subgrupo del filtro",
                on_click=_quitar_subgrupo_cb,
                args=(idx_s,),
            )
        cols_chips[-1].button(
            "Limpiar",
            key="btn_limpiar_subconjuntos_hm",
            use_container_width=True,
            help="Quitar todos los subgrupos de estados",
            on_click=_limpiar_subgrupos_cb,
        )

    _sincronizar_filtro_filas_a_cfg()
    _sincronizar_filtro_estados_hm_a_cfg()

    return {
        "filtro_filas_modo": modo,
        "filtro_filas_especificos": seleccionados,
        "filtro_filas": {"modo": modo, "tickers": seleccionados},
        "activo": bool(subconjuntos_actuales),
        "hm_filtro_estados_activo": bool(subconjuntos_actuales),
        "subconjuntos": list(subconjuntos_actuales),
        "hm_subconjuntos_estados": list(subconjuntos_actuales),
        "hm_orden_metricas": orden_metricas,
    }


def ordenar_heatmaps_por_metricas(
    df_est: pd.DataFrame | None,
    df_ind: pd.DataFrame | None,
    criterio: str = "Sin ordenamiento",
    col_ticker: str = "Ticker",
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """
    Ordena conjuntamente `df_est` y `df_ind` según la cantidad total de métricas en
    verde (LONG/ALCISTA), rojo (SHORT/BAJISTA) o gris (NEUTRAL) a través de ambos
    mapas de calor, manteniendo alineados ambos DataFrames fila a fila.
    """
    base_est = pd.DataFrame() if df_est is None else df_est.copy()
    base_ind = pd.DataFrame() if df_ind is None else df_ind.copy()

    crit = str(criterio or "Sin ordenamiento").strip()
    if (
        crit == "Sin ordenamiento"
        or crit not in OPCIONES_ORDEN_HEATMAPS
        or base_est.empty
        or base_ind.empty
        or col_ticker not in base_est.columns
        or col_ticker not in base_ind.columns
    ):
        return base_est, base_ind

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

    if "verde" in crit:
        objetivo_color = "verde"
    elif "rojo" in crit:
        objetivo_color = "rojo"
    else:
        objetivo_color = "gris"
    desc = crit.startswith("Mayor")

    def _contar_fila(fila: pd.Series, cols: list[str], verdes: set[str], rojos: set[str]) -> int:
        cnt = 0
        for c in cols:
            v = str(fila.get(c, "") or "").strip().upper()
            if objetivo_color == "verde":
                if v in verdes:
                    cnt += 1
            elif objetivo_color == "rojo":
                if v in rojos:
                    cnt += 1
            else:
                if v not in verdes and v not in rojos:
                    cnt += 1
        return cnt

    ind_por_tk: dict[str, pd.Series] = {}
    for _, row_i in base_ind.iterrows():
        tk = str(row_i[col_ticker]).strip().upper()
        if tk and tk not in ind_por_tk:
            ind_por_tk[tk] = row_i

    puntajes: list[tuple[int, int, str]] = []
    for idx_pos, (_, row_e) in enumerate(base_est.iterrows()):
        tk = str(row_e[col_ticker]).strip().upper()
        c_est = _contar_fila(row_e, cols_est, {"LONG"}, {"SHORT"})
        row_i = ind_por_tk.get(tk)
        c_ind = _contar_fila(row_i, cols_ind, {"ALCISTA"}, {"BAJISTA"}) if row_i is not None else 0
        puntajes.append((c_est + c_ind, idx_pos, tk))

    if desc:
        puntajes.sort(key=lambda t: (-t[0], t[1]))
    else:
        puntajes.sort(key=lambda t: (t[0], t[1]))

    orden_pos_est = [t[1] for t in puntajes]
    orden_tks = [t[2] for t in puntajes]

    est_ord = base_est.iloc[orden_pos_est].reset_index(drop=True)
    ind_pos_map: dict[str, int] = {}
    for idx_i, tk_raw in enumerate(base_ind[col_ticker].tolist()):
        tk_u = str(tk_raw).strip().upper()
        if tk_u and tk_u not in ind_pos_map:
            ind_pos_map[tk_u] = idx_i
    orden_pos_ind = [ind_pos_map[tk] for tk in orden_tks if tk in ind_pos_map]
    ind_ord = base_ind.iloc[orden_pos_ind].reset_index(drop=True)
    return est_ord, ind_ord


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
