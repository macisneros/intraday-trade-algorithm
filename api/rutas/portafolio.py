"""Endpoint `GET /api/portafolio`: pestaña «2️⃣ Portafolio» (portafolio diversificado por sectores).

Solo propone: no abre posiciones. Usa los ajustes en vivo (`config_interfaz.pkl`) y las velas publicadas por el
motor (`datos_vivo.pkl`); nunca descarga velas. El sector de los activos que aún no estén en la caché de
tickers se pide a Yahoo una vez y se guarda allí, igual que hace la pestaña de Streamlit.

Este módulo NO importa ui/ ni streamlit.
"""
from __future__ import annotations

import re

import pandas as pd
from fastapi import APIRouter, HTTPException, Query, Request

from api.esquemas import PortafolioResponse, SectoresResponse
from api.lectura_segura import leer_con_reintento, leer_paquete_datos_vivo_seguro
from api.rutas.radar import _cuadro_de_marco, _silenciar_avisos_streamlit, _unir_marcos
from api.seguridad import sanear_json
from nucleo import motor_estado
from nucleo import portafolio_sectores as ps

router = APIRouter(prefix="/api", tags=["portafolio"])

MARCOS = ("5m", "15m", "1h", "4h", "1D", "1W")
_RE_TICKER = re.compile(r"[A-Z0-9][A-Z0-9.^=-]{0,14}")
_MAX_SECTORES_EXTRA = 500


@router.get("/sectores", response_model=SectoresResponse)
def obtener_sectores_activos(
    request: Request,
    tickers: str = Query("", description="Otros activos, separados por comas (los de una tabla que ya no estén en el Radar)."),
) -> SectoresResponse:
    """🏷️ Para los selectores «Por sector» y los menús de las tablas. No espera a Yahoo: los que falten se piden en
    segundo plano (los de `tickers`, solo si los pide la propia app)."""
    from nucleo import config_persistencia, riesgo_correlacionado as rc
    from positions_manager import PositionManager

    cfg = leer_con_reintento(config_persistencia.cargar_configuracion, por_defecto={}) or {}
    try:
        abiertas = list(PositionManager.obtener_tickers_abiertos(PositionManager.cargar_posiciones()))
    except Exception:
        abiertas = []
    propios = [*(cfg.get("tickers") or []), *(cfg.get("favoritos_ejecucion") or []), *abiertas]
    extra = [t for t in dict.fromkeys(tickers.upper().split(",")) if _RE_TICKER.fullmatch(t)][:_MAX_SECTORES_EXTRA]
    todos = [*propios, *extra]
    rc.pedir_sectores_en_fondo(propios if request.headers.get("sec-fetch-site") == "cross-site" else todos)
    pendiente = rc.descargando(todos)  # antes de leer: si acaba entre medias, se vuelve a mirar
    return SectoresResponse(sectores=rc.sectores_conocidos(todos), descargando=pendiente)


GLOBAL = "global"
COLS_FILA = ("Ticker", "Sector", "Veredicto", "Confluencia", "Precio", "Acciones", "Inversión $", "SL", "TP",
             "Riesgo $", "Peso del riesgo")
COLS_SIN_GESTION = ("Acciones", "Inversión $", "SL", "TP", "Riesgo $", "Peso del riesgo")


def _precio(datos_mtf: dict, tk: str, marco: str) -> float | None:
    info = datos_mtf.get(tk) if isinstance(datos_mtf, dict) else None
    for m in (marco, "5m"):
        df = (info or {}).get(m)
        if isinstance(df, pd.DataFrame) and not df.empty and "Close" in df.columns:
            try:
                return float(df["Close"].iloc[-1])
            except (TypeError, ValueError):
                return None
    return None


def _radar_por_sector(tickers: list[str], sectores: dict[str, str]) -> tuple[list[dict], list[str], list[dict]]:
    grupos: dict[str, list[str]] = {}
    for tk in tickers:
        grupos.setdefault(sectores.get(tk, ps.SIN_SECTOR), []).append(tk)
    orden = [*ps.SECTORES, ps.INDICES, ps.SIN_SECTOR]
    filas = [{"Sector": s, "Activos": ", ".join(grupos[s]), "N": len(grupos[s])} for s in orden if s in grupos]
    filas += [{"Sector": s, "Activos": ", ".join(v), "N": len(v)} for s, v in grupos.items() if s not in orden]
    faltan = [s for s in ps.SECTORES if s not in grupos]
    sugeridos = ps.sugerencias_para_sectores(faltan, tickers)
    sugerencias = [{"ticker": tk, "sector": s} for s in faltan for tk in sugeridos.get(s, [])]
    return filas, faltan, sugerencias


def _registros(df: pd.DataFrame | None, columnas) -> list[dict]:
    if not isinstance(df, pd.DataFrame) or df.empty:
        return []
    cols = [c for c in columnas if c in df.columns]
    return [sanear_json(f) for f in df[cols].to_dict(orient="records")]


@router.get("/portafolio", response_model=PortafolioResponse)
def obtener_portafolio(
    direccion: str = Query("Solo compras"),
    marco: str = Query(GLOBAL),
    max_por_sector: int = Query(1, ge=1, le=5),
    incluir_indices: bool = Query(False),
) -> PortafolioResponse:
    if direccion not in ps.DIRECCIONES:
        raise HTTPException(status_code=422, detail=f"Dirección no válida: {direccion}")
    if marco != GLOBAL and marco not in MARCOS:
        raise HTTPException(status_code=404, detail=f"Marco no válido: {marco}")
    _silenciar_avisos_streamlit()

    base: dict = {"direccion": direccion, "max_por_sector": max_por_sector, "incluir_indices": incluir_indices}
    foto = leer_con_reintento(motor_estado.leer_foto_config, por_defecto=None)
    if not isinstance(foto, dict) or not isinstance(foto.get("params"), dict):
        return PortafolioResponse(
            disponible=False, marco=marco, motivo="Todavía no hay configuración compartida.", **base
        )
    params = dict(foto["params"])
    params["modo_replay"] = False
    marco_ui = str(params.get("marco", "5m"))
    marco_ef = marco_ui if marco == GLOBAL else marco
    base.update(marco_interfaz=marco_ui, marco=marco_ef)

    tickers = [str(t).strip().upper() for t in (params.get("tickers") or []) if str(t).strip()]
    if not tickers:
        return PortafolioResponse(
            disponible=False, motivo="Agrega activos a 📡 Activos en Radar para armar un portafolio.", **base
        )

    meta, paquete = leer_paquete_datos_vivo_seguro()
    if not isinstance(meta, dict) or not isinstance(paquete, dict):
        return PortafolioResponse(disponible=False, motivo="El motor aún no ha publicado velas.", **base)
    datos_mtf = _unir_marcos(paquete.get("tickers"), paquete.get("intra") or {}, paquete.get("diario") or {})
    if not datos_mtf:
        return PortafolioResponse(disponible=False, motivo="El paquete publicado no tiene velas.", **base)

    from api.rutas.replay import aplicar_replay_a_datos

    # Igual que Streamlit: el instante de Replay se recorta con el marco global (marco_ui),
    # no con el selector propio de Portafolio, para mantener un único punto en el tiempo.
    datos_mtf, en_replay, replay_ts_iso, _ = aplicar_replay_a_datos(datos_mtf, marco_ui)

    # Como en Streamlit: otro marco se evalúa con tu misma configuración, solo cambiando el marco.
    params_m = {**params, "marco": marco_ef}
    if en_replay and replay_ts_iso:
        params_m["modo_replay"] = True
        params_m["replay_ts_iso"] = replay_ts_iso
    try:
        cuadro, _ = _cuadro_de_marco(
            paquete, foto, params_m, dict(foto.get("estado_ui") or {}), datos_mtf, marco_ef
        )
    except Exception as exc:  # una evaluación fallida no debe dar un error 500
        return PortafolioResponse(
            disponible=False, motivo=f"No se pudieron evaluar los veredictos en {marco_ef}: {exc}", **base
        )

    sectores = ps.obtener_sectores(tickers)
    res = ps.armar_portafolio(
        cuadro,
        sectores,
        direccion=direccion,
        max_por_sector=max_por_sector,
        incluir_indices=incluir_indices,
        precios={tk: _precio(datos_mtf, tk, marco_ef) for tk in tickers},
        capital=params.get("capital"),
    )
    r = res["resumen"]
    gestion = bool(params.get("gestion_riesgo_activa", True))

    df = res["filas"]
    if isinstance(df, pd.DataFrame) and not df.empty:
        df = df.drop(columns=["Dirección"], errors="ignore").copy()
        if gestion and r["riesgo_total"]:
            df["Peso del riesgo"] = df["Riesgo $"] / r["riesgo_total"] * 100
    cols = [c for c in COLS_FILA if gestion or c not in COLS_SIN_GESTION]
    radar_sector, faltan, sugerencias = _radar_por_sector(tickers, sectores)

    return PortafolioResponse(
        disponible=True,
        gestion_riesgo_activa=gestion,
        capital=float(params.get("capital") or 0.0),
        n_sectores_total=len(ps.SECTORES),
        resumen=sanear_json(dict(r)),
        columnas=[c for c in cols if isinstance(df, pd.DataFrame) and c in df.columns],
        filas=_registros(df, cols),
        descartados=_registros(res["descartados"], ("Ticker", "Sector", "Veredicto", "Confluencia", "Motivo")),
        radar_por_sector=radar_sector,
        sectores_faltantes=faltan,
        sugerencias=sugerencias,
        modo_replay=bool(en_replay),
        replay_ts_iso=str(replay_ts_iso or ""),
        **base,
    )
