"""Endpoint `GET /api/posiciones`: listado en solo lectura desde `user_positions.json`."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from api.esquemas import PosicionesResponse
from api.lectura_segura import leer_con_reintento
from api.seguridad import sanear_respuesta
from positions_manager import PositionManager

router = APIRouter(prefix="/api", tags=["posiciones"])


@router.get("/posiciones", response_model=PosicionesResponse)
def listar_posiciones(
    estado: str | None = Query(default=None, description="Filtrar por estado: ABIERTA o CERRADA"),
    ticker: str | None = Query(default=None, description="Filtrar por ticker exacto"),
    incluir_ficticias: bool = Query(default=True),
) -> PosicionesResponse:
    """Devuelve las posiciones guardadas (solo lectura, sin escribir ni descargar precios)."""
    est_norm = str(estado or "").strip().upper()
    if est_norm and est_norm not in ("ABIERTA", "CERRADA"):
        raise HTTPException(
            status_code=422,
            detail="El parámetro 'estado' debe ser 'ABIERTA' o 'CERRADA'.",
        )
    tk_norm = str(ticker or "").strip().upper()

    todas = leer_con_reintento(PositionManager.cargar_posiciones, por_defecto=[])
    if not isinstance(todas, list):
        todas = []

    abiertas = sum(1 for p in todas if str(p.get("estado", "")).upper() == "ABIERTA")
    cerradas = sum(1 for p in todas if str(p.get("estado", "")).upper() == "CERRADA")

    filtradas = []
    for p in todas:
        if not isinstance(p, dict):
            continue
        if not incluir_ficticias and bool(p.get("ficticia", False)):
            continue
        if est_norm and str(p.get("estado", "")).upper() != est_norm:
            continue
        if tk_norm and str(p.get("ticker", "")).strip().upper() != tk_norm:
            continue
        filtradas.append(sanear_respuesta(p))

    return PosicionesResponse(
        total=len(todas),
        abiertas=abiertas,
        cerradas=cerradas,
        devueltas=len(filtradas),
        posiciones=filtradas,
    )


# ---------------------------------------------------------------------------
# Pestaña 6️⃣ Posiciones y Diario (vista de solo lectura)
# ---------------------------------------------------------------------------

PERIODOS_DIARIO = ["Todo el historial", "Hoy", "Últimos 2 días", "Últimos 7 días", "Últimos 30 días", "Rango personalizado"]
TIPOS_DIARIO = ["Todas", "Solo reales", "Solo ficticias"]


def _metrica(titulo: str, valor: str, delta: str | None = None, delta_mala: bool = False) -> dict:
    return {"titulo": titulo, "valor": valor, "delta": delta, "delta_mala": bool(delta_mala)}


def _evaluar_abiertas(todas: list[dict], params: dict, foto: dict) -> list[dict]:
    """Igual que la interfaz: precio, R, MFE/MAE, toques de SL/TP y condiciones del motor en el marco de cada posición."""
    from api.lectura_segura import leer_paquete_datos_vivo_seguro
    from api.rutas.radar import _params_de_marco, _silenciar_avisos_streamlit, _tableros_de_marco, _unir_marcos

    _silenciar_avisos_streamlit()
    if not any(str(p.get("estado", "")).upper() == "ABIERTA" for p in todas):
        return []
    meta, paquete = leer_paquete_datos_vivo_seguro()
    datos_mtf = {}
    if isinstance(meta, dict) and isinstance(paquete, dict):
        datos_mtf = _unir_marcos(paquete.get("tickers"), paquete.get("intra") or {}, paquete.get("diario") or {})
    marco = str(params.get("marco", "5m") or "5m")
    tickers = [str(t).strip().upper() for t in (params.get("tickers") or []) if str(t).strip()]
    advisor = cuadro_est = None
    motor_por = None
    if datos_mtf:
        sel = _params_de_marco({**params, "modo_replay": False}, foto, marco)
        if sel is not None:
            try:
                advisor, _, cuadro_est, _ = _tableros_de_marco(paquete, foto, sel[0], sel[1], datos_mtf, marco)
                if advisor is not None:
                    from nucleo.market_service import MarketDataService

                    motor_por = MarketDataService.evaluar_motor_para_posiciones(
                        advisor=advisor,
                        posiciones=todas,
                        datos_mtf_raw=datos_mtf,
                        cuadro_est_activo=cuadro_est,
                        marco_activo=marco,
                    )
            except Exception:
                motor_por = None
    return PositionManager.evaluar_posiciones_abiertas(
        todas, datos_mtf, cuadro_est=cuadro_est, motor_por_tk_marco=motor_por, tickers_radar=tickers
    )


def _rango_diario(periodo: str, desde: str | None, hasta: str | None, hoy):
    from datetime import date, timedelta

    dias = {"Hoy": 0, "Últimos 2 días": 1, "Últimos 7 días": 6, "Últimos 30 días": 29}
    if periodo in dias:
        return hoy - timedelta(days=dias[periodo]), hoy, False
    if periodo == "Rango personalizado":
        try:
            d = min(date.fromisoformat(str(desde)), hoy) if desde else None
            h = min(date.fromisoformat(str(hasta)), hoy) if hasta else None
        except ValueError:
            raise HTTPException(status_code=422, detail="Fechas no válidas (formato AAAA-MM-DD).")
        if d and h and d > h:
            return h, d, True
        return d, h, False
    return None, None, False


@router.get("/posiciones/vista")
def vista_posiciones(
    periodo: str = Query(default="Todo el historial"),
    desde: str | None = Query(default=None),
    hasta: str | None = Query(default=None),
    tickers: list[str] = Query(default=[]),
    motivos: list[str] = Query(default=[]),
    tipo: str = Query(default="Todas"),
    usar_favoritos: bool = Query(default=False),
) -> dict:
    """Alertas de salida, KPIs, posiciones abiertas y Diario de cerradas, con los mismos textos que Streamlit."""
    from datetime import datetime, time as dt_time

    import numpy as np

    from nucleo import motor_estado
    from nucleo.posiciones_logica import (
        _estilo_estado_col,
        _estilo_pnl_col,
        _estilo_tipo_col,
        _fmt_r,
        _fmt_signed_usd,
    )
    from nucleo.posiciones_vista import EVENTOS_ALERTA, alerta_salida, fila_abierta, fila_cerrada
    from positions_manager import TZ_NY

    if periodo not in PERIODOS_DIARIO:
        raise HTTPException(status_code=422, detail=f"Periodo no válido. Opciones: {', '.join(PERIODOS_DIARIO)}.")
    if tipo not in TIPOS_DIARIO:
        raise HTTPException(status_code=422, detail=f"Tipo no válido. Opciones: {', '.join(TIPOS_DIARIO)}.")
    foto = leer_con_reintento(motor_estado.leer_foto_config, por_defecto=None)
    foto = foto if isinstance(foto, dict) else {}
    params = dict(foto.get("params") or {})
    capital = float(params.get("capital", 25000.0))
    gestion = bool(params.get("gestion_riesgo_activa", True))
    marco = str(params.get("marco", "5m") or "5m")

    todas = leer_con_reintento(PositionManager.cargar_posiciones, por_defecto=[]) or []
    todas = [p for p in todas if isinstance(p, dict)]
    cerradas = [p for p in todas if str(p.get("estado", "")).upper() == "CERRADA"]
    evs = _evaluar_abiertas(todas, params, foto)
    resumen = PositionManager.resumir_portafolio(evs, cerradas, capital_cuenta=capital)

    # 1) Alertas
    criticas = [ev for ev in evs if ev.get("evento_critico") in EVENTOS_ALERTA]
    alertas = [dict(zip(("nivel", "texto"), alerta_salida(ev, marco)), id=ev["id"]) for ev in criticas]
    titulo_alertas = None
    if criticas:
        titulo_alertas = (
            "🚨 Alertas de salida detectadas (SL / TP / Condiciones del motor)"
            if any(ev.get("evento_critico") == "CONDICION_CIERRE" for ev in criticas)
            else "🚨 Toques de SL / TP detectados (barrido de velas post-entrada)"
        )

    # 2) KPIs (mismos textos que la interfaz)
    n_ab = int(resumen.get("n_abiertas", 0))
    n_fict = sum(1 for e in evs if bool(e.get("ficticia", False)))
    n_sltp = int(resumen.get("n_alertas_sl_tp", 0))
    n_cond = int(resumen.get("n_alertas_condicion", 0))
    n_tot = int(resumen.get("n_alertas_salida", n_sltp + n_cond))
    partes = []
    if n_tot > 0:
        if n_cond > 0 and n_sltp == 0:
            partes.append(f"⚡ {n_cond} alerta(s) condición")
        elif n_cond > 0:
            partes.append(f"⚠️ {n_tot} alerta(s) salida")
        else:
            partes.append(f"⚠️ {n_sltp} alerta(s) SL/TP")
    if n_fict > 0:
        partes.append(f"🧪 {n_fict} ficticia(s)")
    pnl_fl = float(resumen.get("pnl_flotante_usd", 0.0))
    riesgo = float(resumen.get("riesgo_abierto_usd", 0.0))
    riesgo_pct = float(resumen.get("riesgo_abierto_pct", 0.0))
    inv = float(resumen.get("inversion_total_usd", 0.0))
    cap_disp = float(resumen.get("capital_disponible_usd", max(0.0, capital - inv)))
    deficit = float(resumen.get("deficit_capital_usd", 0.0))
    kpis = [
        _metrica("Posiciones Abiertas", f"{n_ab}", " · ".join(partes) or None, n_tot > 0),
        _metrica("PnL Flotante", _fmt_signed_usd(pnl_fl) if n_ab > 0 else "$0.00"),
        _metrica("Riesgo Abierto Real", f"${riesgo:,.2f}", f"{riesgo_pct:.2f}% cuenta" if (n_ab > 0 and gestion) else None, riesgo_pct > 2.0),
        _metrica(
            "Capital Invertido",
            f"${inv:,.2f}",
            (f"Déficit: -${deficit:,.2f}" if deficit > 0.01 else f"Disponible: ${cap_disp:,.2f}") if gestion else None,
            deficit > 0.01 or (cap_disp <= 0.01 and n_ab > 0),
        ),
    ]

    # 3) Tabla de abiertas
    def _estilos(fila: dict, cols_pnl) -> dict:
        est = {c: _estilo_pnl_col(fila[c]) for c in cols_pnl if c in fila}
        est["Tipo"] = _estilo_tipo_col(fila.get("Tipo"))
        if "Estado" in fila:
            est["Estado"] = _estilo_estado_col(fila.get("Estado"))
        return {k: v for k, v in est.items() if v}

    abiertas = []
    for ev in evs:
        f = fila_abierta(ev)
        abiertas.append({"id": ev["id"], "fila": sanear_respuesta(f), "estilos": _estilos(f, ("PnL $", "PnL %", "R"))})
    ahora = datetime.now(TZ_NY)
    intradia = [ev for ev in evs if str(ev.get("marco", "5m") or "5m") in ("5m", "15m", "1h")]
    aviso_eod = None
    if ahora.weekday() < 5 and dt_time(15, 45) <= ahora.time() <= dt_time(16, 0) and intradia:
        aviso_eod = (
            f"⏰ Cerca del cierre de mercado NY (16:00): tienes **{len(intradia)}** posición(es) intradía abierta(s). "
            "El cierre masivo (Flat EOD) sigue en Streamlit por ahora."
        )

    # 4) Diario de cerradas
    hoy = ahora.date()
    fechas = [
        f
        for f in (PositionManager._normalizar_fecha_ny(p.get("salida_ts") or p.get("entrada_ts")) for p in cerradas)
        if f is not None
    ]
    f_min = min(min(fechas), hoy) if fechas else hoy
    f_max = min(max(fechas), hoy) if fechas else hoy
    d_desde, d_hasta, invertido = _rango_diario(periodo, desde, hasta, hoy)
    favoritos = [str(t).strip().upper() for t in (params.get("favoritos_ejecucion") or []) if str(t).strip()]
    tks = favoritos if usar_favoritos else [str(t).strip().upper() for t in tickers if str(t).strip()]
    filtradas = PositionManager.filtrar_cerradas(
        cerradas, fecha_desde=d_desde, fecha_hasta=d_hasta, tickers=tks, motivos=list(motivos), tipo_operacion=tipo
    )
    rd = PositionManager.resumir_portafolio([], filtradas, capital_cuenta=capital)
    if d_desde is not None and d_hasta is not None:
        rango_txt = d_desde.isoformat() if d_desde == d_hasta else f"{d_desde.isoformat()} → {d_hasta.isoformat()}"
    else:
        rango_txt = f"Todo ({f_min.isoformat()} → {f_max.isoformat()})"
    gan_b = float(rd.get("ganancia_bruta_usd", 0.0))
    per_b = float(rd.get("perdida_bruta_usd", 0.0))
    gan_n = float(rd.get("ganancia_neta_usd", 0.0))
    n_c = int(rd.get("n_cerradas", 0))
    n_g = int(rd.get("n_ganadoras", 0))
    n_p = int(rd.get("n_perdedoras", 0))
    wr = rd.get("win_rate_pct", np.nan)
    r_tot = rd.get("r_total", np.nan)
    r_prom = rd.get("r_promedio", np.nan)
    pf = rd.get("profit_factor", np.nan)
    metricas_diario = [
        _metrica("Ganancia Neta", _fmt_signed_usd(gan_n), f"{n_c} ops ({n_g}G / {n_p}P)"),
        _metrica("Ganancias", _fmt_signed_usd(gan_b) if gan_b > 0 else "$0.00", f"{n_g} ganadora(s)"),
        _metrica("Pérdidas", f"-${per_b:,.2f}" if per_b > 0 else "$0.00", f"{n_p} perdedora(s)"),
        _metrica("Win Rate", f"{wr:.1f}%" if np.isfinite(wr) else "-"),
        _metrica(
            "R Neto",
            _fmt_r(r_tot) if np.isfinite(r_tot) else "-",
            f"Prom: {_fmt_r(r_prom)}" if np.isfinite(r_prom) else (None if np.isfinite(r_tot) else "posiciones sin SL"),
        ),
        _metrica(
            "Profit Factor",
            "∞" if pf == float("inf") else (f"{pf:.2f}" if np.isfinite(pf) else "-"),
            "sin pérdidas aún" if pf == float("inf") else None,
        ),
    ]
    ordenadas = sorted(filtradas, key=lambda p: str(p.get("salida_ts") or p.get("entrada_ts") or ""), reverse=True)
    filas_cerr = []
    for p in ordenadas:
        f = fila_cerrada(p)
        filas_cerr.append({"id": p["id"], "fila": sanear_respuesta(f), "estilos": _estilos(f, ("PnL $", "PnL %", "R"))})
    # Curva de ganancia neta acumulada (mismo cálculo que la gráfica de Streamlit)
    curva = [{"etiqueta": "Inicio", "acumulado": 0.0, "detalle": "Inicio del periodo"}]
    acum = 0.0
    con_pnl = sorted(
        [p for p in filtradas if p.get("pnl_usd_realizado") is not None],
        key=lambda p: str(p.get("salida_ts") or p.get("entrada_ts") or ""),
    )
    for i, p in enumerate(con_pnl, start=1):
        pnl = float(p.get("pnl_usd_realizado") or 0.0)
        acum = round(acum + pnl, 2)
        ts = str(p.get("salida_ts") or p.get("entrada_ts") or "")
        ts_corto = ts[5:16].replace("T", " ") if len(ts) >= 16 else f"Op {i}"
        tk = str(p.get("ticker", "-")).upper()
        curva.append(
            {
                "etiqueta": f"#{i} {tk}",
                "acumulado": acum,
                "detalle": f"#{i} {tk} ({str(p.get('direccion', '')).upper()}){' (Parcial)' if p.get('es_parcial') else ''} · "
                f"Salida: {ts_corto} NY · Motivo: {p.get('motivo_cierre', '-')} · PnL: {_fmt_signed_usd(pnl)}",
            }
        )
    df_set = PositionManager.resumen_cerradas_por_setup(filtradas)
    setups = []
    if not df_set.empty:
        df_ui = df_set.copy()
        if "PnL $" in df_ui.columns:
            df_ui["PnL $"] = df_ui["PnL $"].apply(_fmt_signed_usd)
        cols_est = [c for c in ("R prom.", "R total", "PnL $") if c in df_ui.columns]
        for reg in df_ui.to_dict(orient="records"):
            setups.append(
                {
                    "fila": sanear_respuesta(reg),
                    "estilos": {c: e for c in cols_est if (e := _estilo_pnl_col(reg.get(c)))},
                }
            )
    return sanear_respuesta(
        {
            "marco": marco,
            "gestion_riesgo_activa": gestion,
            "titulo_alertas": titulo_alertas,
            "alertas": alertas,
            "kpis": kpis,
            "abiertas": abiertas,
            "aviso_eod": aviso_eod,
            "diario": {
                "total": len(cerradas),
                "n_filtradas": len(filtradas),
                "rango_txt": rango_txt,
                "rango_invertido": invertido,
                "fecha_min": f_min.isoformat(),
                "fecha_max": f_max.isoformat(),
                "ganancia_bruta": _fmt_signed_usd(gan_b),
                "perdida_bruta": f"${per_b:,.2f}",
                "ganancia_neta": _fmt_signed_usd(gan_n),
                "metricas": metricas_diario,
                "curva": curva,
                "filas": filas_cerr,
                "setups": setups,
                "opciones_tickers": sorted({str(p.get("ticker", "")).strip().upper() for p in cerradas if str(p.get("ticker", "")).strip()}),
                "opciones_motivos": sorted({str(p.get("motivo_cierre", "")).strip() for p in cerradas if str(p.get("motivo_cierre", "")).strip()}),
                "favoritos": favoritos,
            },
        }
    )


@router.get("/posiciones/diario.csv")
def diario_csv(
    periodo: str = Query(default="Todo el historial"),
    desde: str | None = Query(default=None),
    hasta: str | None = Query(default=None),
    tickers: list[str] = Query(default=[]),
    motivos: list[str] = Query(default=[]),
    tipo: str = Query(default="Todas"),
    usar_favoritos: bool = Query(default=False),
):
    """«⬇️ Exportar diario CSV» con los mismos filtros (y columnas) que Streamlit."""
    from datetime import datetime

    import pandas as pd
    from fastapi.responses import Response

    from positions_manager import TZ_NY

    if periodo not in PERIODOS_DIARIO or tipo not in TIPOS_DIARIO:
        raise HTTPException(status_code=422, detail="Periodo o tipo no válido.")
    todas = leer_con_reintento(PositionManager.cargar_posiciones, por_defecto=[]) or []
    cerradas = [p for p in todas if isinstance(p, dict) and str(p.get("estado", "")).upper() == "CERRADA"]
    d_desde, d_hasta, _ = _rango_diario(periodo, desde, hasta, datetime.now(TZ_NY).date())
    if usar_favoritos:
        from nucleo import motor_estado

        foto = leer_con_reintento(motor_estado.leer_foto_config, por_defecto=None)
        params = dict((foto or {}).get("params") or {}) if isinstance(foto, dict) else {}
        tickers = list(params.get("favoritos_ejecucion") or [])
    filtradas = PositionManager.filtrar_cerradas(
        cerradas,
        fecha_desde=d_desde,
        fecha_hasta=d_hasta,
        tickers=[str(t).strip().upper() for t in tickers if str(t).strip()],
        motivos=list(motivos),
        tipo_operacion=tipo,
    )
    ordenadas = sorted(filtradas, key=lambda p: str(p.get("salida_ts") or p.get("entrada_ts") or ""), reverse=True)
    filas = [{**p, "ficticia": bool(p.get("ficticia", False))} for p in ordenadas]
    return Response(
        content=pd.DataFrame(filas).to_csv(index=False).encode("utf-8"),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="diario_posiciones_cerradas.csv"'},
    )
