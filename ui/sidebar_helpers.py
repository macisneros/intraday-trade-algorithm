from datetime import datetime
from zoneinfo import ZoneInfo
import pandas as pd
import streamlit as st


MARCOS_INTRADIA = ["5m", "15m", "1h"]
MARCOS_SWING = ["4h", "1D", "1W"]
OPCIONES_MARCO = MARCOS_INTRADIA + MARCOS_SWING

ESCENAS_MACRO = {
    "Día normal": ("NORMAL", "NEUTRAL", False),
    "Mercado alcista (a favor de compras)": ("RIESGO_ON", "ALCISTA", False),
    "Mercado defensivo / cautela": ("RIESGO_OFF", "BAJISTA", False),
    "Pausa por noticia / dato": ("EVENTO_PROXIMO", "NEUTRAL", True),
    "Personalizado": (None, None, None),
}


def estilo_activo(marco: str) -> str:
    return "Swing Trading" if marco in MARCOS_SWING else "Day Trading"


def escena_desde_cfg(cfg: dict) -> str:
    escena_guardada = str(cfg.get("escena_macro", "")).strip()
    if escena_guardada in ESCENAS_MACRO:
        return escena_guardada

    modo = str(cfg.get("modo_macro", "NORMAL")).upper()
    sesgo = str(cfg.get("sesgo_macro", "NEUTRAL")).upper()
    bloqueo = bool(cfg.get("bloquear_evento_macro", False))

    if modo == "NORMAL" and sesgo == "NEUTRAL" and not bloqueo:
        return "Día normal"
    if modo == "RIESGO_ON" and sesgo == "ALCISTA" and not bloqueo:
        return "Mercado alcista (a favor de compras)"
    if modo == "RIESGO_OFF" and sesgo == "BAJISTA" and not bloqueo:
        return "Mercado defensivo / cautela"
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
    cols = ["hora_ny", "evento", "impacto", "activos", "todo_el_dia", "activo"]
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