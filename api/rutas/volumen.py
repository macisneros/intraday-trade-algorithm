"""`GET /api/volumen/{marco}`: pestaña 3️⃣ Volumen e Indicadores (solo lectura).

Escáner de volumen y flujo institucional (apertura y RVOL) unido por Ticker con el
Diagnóstico numérico del marco, igual que la interfaz Streamlit. Usa las velas
publicadas por el motor; no descarga nada.
"""
from __future__ import annotations

import pandas as pd
from fastapi import APIRouter, Request
from pydantic import BaseModel

from api.esquemas import ColumnaRadar, VolumenResponse
from api.lectura_segura import leer_con_reintento, leer_paquete_datos_vivo_seguro
from api.rutas.ajustes import _exigir_origen_local
from api.rutas.config import normalizar_marco_o_404
from api.rutas.radar import AVISO_RADAR_VACIO, _cuadros_de_marco, _params_de_marco, _silenciar_avisos_streamlit, _unir_marcos
from api.seguridad import sanear_json
from nucleo import config_persistencia, motor_estado, premarket_datos
from nucleo.cuadro_ejecucion import AYUDA_COLUMNAS_TABLA

router = APIRouter(prefix="/api", tags=["volumen"])

# (id, etiqueta, formato) en el mismo orden y con los mismos títulos que Streamlit.
COLUMNAS_ESCANER: list[tuple[str, str, str | None]] = [
    ("Ticker", "Ticker", None),
    ("Sesion", "Sesión", None),
    ("Precio", "Precio", "%.2f"),
    ("Var_Dia_%", "Var. día %", "%.2f"),
    ("RVOL_Apertura", "RVOL apertura", "%.2f"),
    ("RVOL_Actual", "RVOL actual", "%.2f"),
    ("Rango_ORB_%", "Rango ORB %", "%.2f"),
    ("Score_Actividad", "Score actividad", "%.2f"),
]
COLUMNAS_DIAGNOSTICO: list[tuple[str, str, str | None]] = [
    ("Ticker", "Ticker", None),
    ("Marco", "Marco", None),
    ("Hora_NY", "Hora NY", None),
    ("Regimen", "Régimen", None),
    ("Espacio", "Espacio", None),
    ("Precio", "Precio", "%.2f"),
    ("Volumen", "Volumen", "%d"),
    ("VWAP", "VWAP", "%.2f"),
    ("ATR", "ATR", "$%.2f"),
    ("Ext_ATR", "Dist. VWAP", "%+.2f ATR"),
    ("EMA_9", "EMA_9", "%.2f"),
    ("EMA_21", "EMA_21", "%.2f"),
    ("SuperTrend", "SuperTrend", None),
    ("BB_%B", "BB %B", "%.2f"),
    ("RSI_Val", "RSI", "%.2f"),
    ("ADX_Val", "ADX", "%.2f"),
    ("Plus_DI", "+DI", "%.1f"),
    ("Minus_DI", "-DI", "%.1f"),
    ("CHOP_14", "CHOP", "%.1f"),
    ("ER_10", "ER", "%.2f"),
    ("Cierre_Vela_%", "Cierre Vela %", "%.0f%%"),
    ("CMF_Val", "CMF", "%.2f"),
    ("Alpha_%", "Alpha %", "%.2f"),
    ("Ind_Neto", "Ind. neto", "%d"),
    ("Impulso", "Impulso", None),
]


def _etiqueta_espacio(params_m: dict) -> tuple[str, str]:
    """Título y ayuda de la columna Espacio (mismo texto que el Diagnóstico numérico de Streamlit)."""
    try:
        from advisor.calibracion_probabilidad import resolver_config_r_calibracion

        cfg = resolver_config_r_calibracion(params_m)
    except Exception:
        return "Espacio", AYUDA_COLUMNAS_TABLA.get("Espacio", "")
    etq = cfg["etiqueta_r"]
    if cfg["gestion_riesgo_activa"]:
        ayuda = (
            f"Camino libre en múltiplos de **R** hacia **{etq}** antes del próximo soporte/resistencia clave "
            f"(1R calculado con **{cfg['metodo_sl']}** · Ratio R:R de **💼 Gestión de Riesgo**)."
        )
    else:
        ayuda = (
            f"Camino libre en múltiplos de **R** hacia **{etq}** antes del próximo soporte/resistencia clave "
            f"(Gestión de Riesgo desactivada: **+R** tomado de **Objetivo (+R)** y **1R** con **{cfg['metodo_sl']}** en **Señales y Calibración**)."
        )
    return f"Espacio ({etq})", ayuda


def unir_escaner_diagnostico(scanner_df: pd.DataFrame, cuadro_ind: pd.DataFrame) -> tuple[pd.DataFrame, list[str], list[str]]:
    """Une escáner y diagnóstico por Ticker (misma lógica que `render_escaner_y_diagnostico`).

    Devuelve (tabla unida, columnas del escáner, columnas del diagnóstico) presentes.
    """
    ids_diag = [c for c, _, _ in COLUMNAS_DIAGNOSTICO]
    cols_scan = list(scanner_df.columns)
    cols_presentes = [c for c in ids_diag if c in cuadro_ind.columns]
    cols_extra = [c for c in cols_presentes if c not in cols_scan]
    if "Ticker" in scanner_df.columns and "Ticker" in cuadro_ind.columns:
        s = scanner_df.copy()
        s["_tk"] = s["Ticker"].astype(str).str.strip().str.upper()
        d = cuadro_ind[["Ticker"] + cols_extra].copy()
        d["_tk"] = d["Ticker"].astype(str).str.strip().str.upper()
        d = d.drop_duplicates(subset=["_tk"], keep="first")
        unida = s.merge(d.drop(columns=["Ticker"]), on="_tk", how="left", sort=False)
        solo_diag = cuadro_ind[~cuadro_ind["Ticker"].astype(str).str.strip().str.upper().isin(set(s["_tk"]))]
        if not solo_diag.empty:
            unida = pd.concat([unida, solo_diag[cols_presentes].copy()], ignore_index=True, sort=False)
        unida = unida.drop(columns=["_tk"], errors="ignore")
    else:
        unida = pd.concat(
            [scanner_df.reset_index(drop=True), cuadro_ind[cols_extra].reset_index(drop=True)], axis=1
        )
    return unida, cols_scan, cols_presentes


def _no_disponible(marco: str, motivo: str, **extra) -> VolumenResponse:
    return VolumenResponse(disponible=False, marco=marco, motivo=motivo, **extra)


@router.get("/volumen/{marco}", response_model=VolumenResponse)
def obtener_volumen(marco: str) -> VolumenResponse:
    """Escáner de volumen y Diagnóstico numérico del marco pedido."""
    from scanner import IntradayScanner

    marco_norm = normalizar_marco_o_404(marco)
    _silenciar_avisos_streamlit()
    foto = leer_con_reintento(motor_estado.leer_foto_config, por_defecto=None)
    if not isinstance(foto, dict) or not isinstance(foto.get("params"), dict):
        return _no_disponible(marco_norm, "Todavía no hay configuración compartida: abre la app una vez para que la guarde.")
    params = dict(foto["params"])
    params["modo_replay"] = False

    meta, paquete = leer_paquete_datos_vivo_seguro()
    if not isinstance(meta, dict) or not isinstance(paquete, dict):
        return _no_disponible(marco_norm, "El motor aún no ha publicado velas.")
    datos_id = str(meta.get("id")) if meta.get("id") else None

    sel = _params_de_marco(params, foto, marco_norm)
    if sel is None:
        return _no_disponible(
            marco_norm,
            f"El marco {marco_norm} aún no tiene ajustes guardados: ábrelo una vez en la app para guardarlos.",
            datos_id=datos_id,
        )
    params_m, estado_ui = sel
    datos_mtf = _unir_marcos(paquete.get("tickers"), paquete.get("intra") or {}, paquete.get("diario") or {})
    if not datos_mtf:
        return _no_disponible(marco_norm, "El paquete publicado por el motor no tiene velas.", datos_id=datos_id)
    from api.rutas.replay import aplicar_replay_a_datos

    datos_mtf, en_replay, replay_ts_iso, _ = aplicar_replay_a_datos(datos_mtf, marco_norm)
    if en_replay and replay_ts_iso:
        params_m = {**params_m, "modo_replay": True, "replay_ts_iso": replay_ts_iso}
    try:
        cuadro_ind, _, _ = _cuadros_de_marco(paquete, foto, params_m, estado_ui, datos_mtf, marco_norm)
    except Exception as exc:  # una evaluación fallida no debe dar un error 500
        return _no_disponible(marco_norm, f"No se pudo evaluar el marco {marco_norm}: {exc}", datos_id=datos_id)
    if not isinstance(cuadro_ind, pd.DataFrame):
        cuadro_ind = pd.DataFrame(columns=["Ticker"])

    tickers_vis = [str(t).strip().upper() for t in (params_m.get("tickers") or [])]
    scanner_df = IntradayScanner.generar_ranking_actividad({tk: datos_mtf[tk] for tk in tickers_vis if tk in datos_mtf})
    if not isinstance(scanner_df, pd.DataFrame):
        scanner_df = pd.DataFrame()
    if not tickers_vis:
        return _no_disponible(marco_norm, AVISO_RADAR_VACIO, datos_id=datos_id)
    if scanner_df.empty and cuadro_ind.empty:
        return _no_disponible(marco_norm, "No hay activos con velas para escanear.", datos_id=datos_id)

    unida, cols_scan, cols_diag = unir_escaner_diagnostico(scanner_df, cuadro_ind)
    lbl_esp, ayuda_esp = _etiqueta_espacio(params_m)

    def _columnas(defs, presentes) -> list[ColumnaRadar]:
        salida = []
        for cid, etiqueta, formato in defs:
            if cid not in presentes:
                continue
            ayuda = AYUDA_COLUMNAS_TABLA.get(cid, "")
            if cid == "Espacio":
                etiqueta, ayuda = lbl_esp, ayuda_esp
            salida.append(ColumnaRadar(id=cid, etiqueta=etiqueta, ayuda=ayuda, formato=formato))
        # Columnas del escáner que no estén en el catálogo (por si el escáner añade alguna) al final.
        conocidas = {c for c, _, _ in defs}
        for cid in presentes:
            if cid not in conocidas and defs is COLUMNAS_ESCANER:
                salida.append(ColumnaRadar(id=cid, etiqueta=cid, ayuda=AYUDA_COLUMNAS_TABLA.get(cid, "")))
        return salida

    columnas_escaner = _columnas(COLUMNAS_ESCANER, cols_scan)
    columnas_diag = _columnas(COLUMNAS_DIAGNOSTICO, cols_diag)
    ids = list(dict.fromkeys([c.id for c in columnas_escaner] + [c.id for c in columnas_diag]))
    unida = unida.reindex(columns=ids)
    filas = [sanear_json(f) for f in unida.to_dict(orient="records")]
    return VolumenResponse(
        disponible=True,
        marco=marco_norm,
        datos_id=datos_id,
        columnas_escaner=columnas_escaner,
        columnas_diagnostico=columnas_diag,
        filas=filas,
        umbral_espacio_pct=float(params_m.get("espacio_min_tp_pct", 50.0)),
        umbral_espacio_atr=float(params_m.get("espacio_min_atr", 1.50)),
    )


class PreMarketRequest(BaseModel):
    universo_modo: str = "Radar + Líderes líquidos (~35)"
    tickers_extra: str = ""


@router.post("/volumen/premarket")
def escanear_premarket(cuerpo: PreMarketRequest, request: Request) -> dict:
    """Ejecuta el Escáner Pre-Market de Gappers (04:00–09:29 NY) para el universo elegido."""
    _exigir_origen_local(request)
    _silenciar_avisos_streamlit()
    cfg = leer_con_reintento(config_persistencia.cargar_configuracion, por_defecto={}) or {}
    tickers_radar = list(cfg.get("tickers") or [])
    favoritos = list(cfg.get("favoritos_ejecucion") or [])
    horario_ext = bool(cfg.get("horario_extendido", False))

    from api.rutas.replay import leer_estado_replay_memoria

    en_replay, replay_ts_iso, _ = leer_estado_replay_memoria(cfg)
    corte_ts = None
    if en_replay and replay_ts_iso:
        try:
            corte_ts = pd.Timestamp(replay_ts_iso)
        except Exception:
            corte_ts = None

    res = premarket_datos.ejecutar_escaner_premarket(
        universo_modo=cuerpo.universo_modo,
        tickers_radar=tickers_radar,
        favoritos=favoritos,
        tickers_extra=cuerpo.tickers_extra,
        horario_extendido=horario_ext,
        corte_ts=corte_ts,
    )
    res["columnas"] = [
        {"id": cid, "etiqueta": etq, "ayuda": premarket_datos.AYUDAS_PREMARKET.get(cid, ""), "formato": fmt}
        for cid, etq, fmt in premarket_datos.COLUMNAS_PREMARKET
    ]
    return sanear_json(res)
