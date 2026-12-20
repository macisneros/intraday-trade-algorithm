"""Endpoints de salud, estado global y refresco manual: `/api/salud`, `/api/estado-global`, `/api/refrescar`."""
from __future__ import annotations

import copy
import time
import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd
from fastapi import APIRouter, Request

from api.esquemas import SaludMotorResponse
from api.lectura_segura import (
    deducir_marco_publicado,
    leer_con_reintento,
    leer_latido_seguro,
    leer_meta_datos_vivo_seguro,
    leer_paquete_datos_vivo_seguro,
)
from api.rutas.ajustes import _exigir_origen_local
from api.rutas.radar import _cuadros_de_marco, _params_de_marco, _silenciar_avisos_streamlit, _unir_marcos
from api.seguridad import sanear_json, sanear_respuesta
from nucleo import config_persistencia, motor_estado

TZ_NY = ZoneInfo("America/New_York")

router = APIRouter(prefix="/api", tags=["salud"])


@router.get("/salud", response_model=SaludMotorResponse)
def obtener_salud_motor() -> SaludMotorResponse:
    """Devuelve el estado del motor (activo, sano, motivo, último latido y metadatos de `datos_vivo`)."""
    ahora = time.time()
    latido = leer_latido_seguro()
    salud = motor_estado.salud_motor(ahora=ahora)
    meta_vivo = leer_meta_datos_vivo_seguro()
    marco_pub = deducir_marco_publicado(latido)

    ultimo_latido_ts: float | None = None
    edad_latido_seg: float | None = None
    pid: int | None = None
    ultimo_ciclo: dict | None = None

    if isinstance(latido, dict):
        if latido.get("pid") is not None:
            try:
                pid = int(latido["pid"])
            except (TypeError, ValueError):
                pid = None
        if latido.get("ts") is not None:
            try:
                ultimo_latido_ts = float(latido["ts"])
                edad_latido_seg = round(max(0.0, ahora - ultimo_latido_ts), 2)
            except (TypeError, ValueError):
                ultimo_latido_ts = None
        if isinstance(latido.get("ultimo_ciclo"), dict):
            ultimo_ciclo = sanear_respuesta(latido["ultimo_ciclo"])

    return SaludMotorResponse(
        activo=bool(salud.get("activo", False)),
        sano=bool(salud.get("sano", False)),
        motivo=str(salud.get("motivo", "") or ""),
        pid=pid,
        ultimo_latido_ts=ultimo_latido_ts,
        edad_latido_seg=edad_latido_seg,
        ultimo_ciclo=ultimo_ciclo,
        datos_vivo_disponibles=bool(isinstance(meta_vivo, dict) and meta_vivo.get("id")),
        datos_vivo_id=str(meta_vivo["id"]) if isinstance(meta_vivo, dict) and meta_vivo.get("id") else None,
        datos_vivo_descargado_en=(
            float(meta_vivo["descargado_en"])
            if isinstance(meta_vivo, dict) and meta_vivo.get("descargado_en") is not None
            else None
        ),
        marco_publicado=marco_pub,
    )


@router.get("/estado-global")
def obtener_estado_global() -> dict:
    """Banners transversales (límite diario, alertas de posiciones, riesgo simultáneo), tickers sin datos y estado."""
    from nucleo.cuadro_ejecucion import calcular_kpis
    from positions_manager import PositionManager
    from scanner import IntradayScanner

    _silenciar_avisos_streamlit()
    ahora = time.time()
    salud = motor_estado.salud_motor(ahora=ahora)
    meta_vivo, paquete = leer_paquete_datos_vivo_seguro()
    cfg = leer_con_reintento(config_persistencia.cargar_configuracion, por_defecto={}) or {}
    foto = leer_con_reintento(motor_estado.leer_foto_config, por_defecto=None)
    params = dict((foto or {}).get("params") or cfg)
    marco = str(params.get("marco", cfg.get("marco", "5m")) or "5m")
    from api.rutas.replay import aplicar_replay_a_datos, leer_estado_replay_memoria

    modo_replay, replay_ts_iso, replay_fict_mem = leer_estado_replay_memoria(cfg)

    datos_mtf_raw: dict = {}
    if isinstance(paquete, dict):
        datos_mtf_raw = _unir_marcos(paquete.get("tickers"), paquete.get("intra") or {}, paquete.get("diario") or {})

    tickers_cfg = [str(t).strip().upper() for t in (cfg.get("tickers") or []) if str(t).strip()]
    tickers_sin_datos = [t for t in tickers_cfg if t not in datos_mtf_raw] if datos_mtf_raw else []

    datos_mtf, en_replay, replay_ts_eff, replay_fict = aplicar_replay_a_datos(datos_mtf_raw, marco, cfg=cfg)
    if en_replay and replay_ts_eff:
        replay_ts_iso = replay_ts_eff
    replay_fict_out = bool(replay_fict if en_replay else replay_fict_mem)

    # Posiciones abiertas / límite diario / alertas críticas
    posiciones_todas = leer_con_reintento(PositionManager.cargar_posiciones, por_defecto=[]) or []
    evaluaciones_pos: list[dict] = []
    if posiciones_todas and datos_mtf:
        try:
            evaluaciones_pos = PositionManager.evaluar_posiciones_abiertas(
                posiciones_todas, datos_mtf, tickers_radar=tickers_cfg
            )
        except Exception:
            evaluaciones_pos = []
    cerradas = [p for p in posiciones_todas if str(p.get("estado", "")).upper() == "CERRADA"]
    capital = float(params.get("capital", 25000.0) or 25000.0)
    gestion_activa = bool(params.get("gestion_riesgo_activa", True))
    resumen_port = PositionManager.resumir_portafolio(evaluaciones_pos, cerradas, capital_cuenta=capital)

    limite_diario = PositionManager.evaluar_limite_perdida_diaria(
        evaluaciones_pos,
        cerradas,
        capital_cuenta=capital,
        activo=bool(gestion_activa and params.get("limite_perdida_diaria_activo", False)),
        tipo_limite=str(params.get("limite_perdida_diaria_tipo", "%")),
        valor_limite=float(params.get("limite_perdida_diaria_valor", 2.0)),
        max_perdidas_seguidas=int(params.get("limite_perdidas_seguidas", 0)),
        incluir_flotante=bool(params.get("limite_perdida_incluir_flotante", True)),
    )

    alertas_pos: list[str] = []
    for ev in evaluaciones_pos:
        crit = ev.get("evento_critico")
        pref = "🧪 [Ficticia] " if ev.get("ficticia") else ""
        if crit == "SL_TOCADO":
            reb = " (rebotó después)" if ev.get("reboto_tras_sl") else ""
            alertas_pos.append(
                f"{pref}{ev['ticker']} ({ev['direccion']}) cruzó tu SL (${float(ev.get('sl') or 0):,.2f}) en {ev.get('sl_tocado_etq')}{reb}"
            )
        elif crit == "TP_TOCADO":
            ret = " (retrocedió después)" if ev.get("retrocedio_tras_tp") else ""
            alertas_pos.append(
                f"{pref}{ev['ticker']} ({ev['direccion']}) alcanzó tu TP (${float(ev.get('tp') or 0):,.2f}) en {ev.get('tp_tocado_etq')}{ret}"
            )
        elif crit == "SL_Y_TP_MISMA_VELA":
            alertas_pos.append(
                f"{pref}{ev['ticker']} ({ev['direccion']}) cruzó SL y TP en la misma vela ({ev.get('sl_tocado_etq')})"
            )
        elif crit == "CONDICION_CIERRE":
            mot_c = " · ".join(ev.get("condicion_motivos") or []) or str(ev.get("condicion_resumen", ""))
            alertas_pos.append(
                f"⚡ {pref}{ev['ticker']} ({ev['direccion']}) cumplió condición de salida ({ev.get('condicion_marco') or marco}): {mot_c}"
            )

    avisos_riesgo: list[str] = []
    if gestion_activa and isinstance(paquete, dict) and isinstance(foto, dict) and datos_mtf:
        try:
            sel = _params_de_marco(dict(params), foto, marco)
            if sel is not None:
                params_m, estado_ui = sel
                if en_replay and replay_ts_iso:
                    params_m = {**params_m, "modo_replay": True, "replay_ts_iso": replay_ts_iso}
                _, cuadro_est, _ = _cuadros_de_marco(paquete, foto, params_m, estado_ui, datos_mtf, marco)
                scanner_df = IntradayScanner.generar_ranking_actividad(
                    {tk: datos_mtf[tk] for tk in tickers_cfg if tk in datos_mtf}
                )
                kpis = calcular_kpis(
                    params=params_m,
                    marco_activo=marco,
                    cuadro_est=cuadro_est if isinstance(cuadro_est, pd.DataFrame) else pd.DataFrame(),
                    scanner_df=scanner_df if isinstance(scanner_df, pd.DataFrame) else pd.DataFrame(),
                    resumen_portafolio=resumen_port,
                    datos_mtf=datos_mtf,
                )
                n_act = int(kpis.get("n_activas", 0))
                r_tot = float(kpis.get("riesgo_total", 0.0))
                pct_cta = float(kpis.get("pct_cta", 0.0))
                if n_act >= 3 or pct_cta > 2.0:
                    if n_act == 1:
                        avisos_riesgo.append(
                            f"⚠️ Riesgo elevado: hay 1 señal activa por ${r_tot:,.2f} ({pct_cta:.2f}% de la cuenta)."
                        )
                    else:
                        avisos_riesgo.append(
                            f"⚠️ Riesgo simultáneo: hay {n_act} señales activas que suman ${r_tot:,.2f} ({pct_cta:.2f}% de la cuenta)."
                        )
        except Exception:
            pass

    if gestion_activa and isinstance(resumen_port, dict):
        r_ab = float(resumen_port.get("riesgo_abierto_usd", 0.0))
        r_ab_pct = float(resumen_port.get("riesgo_abierto_pct", 0.0))
        n_ab = int(resumen_port.get("n_abiertas", 0))
        if n_ab > 0 and r_ab_pct > 2.0:
            avisos_riesgo.append(
                f"💼 Riesgo abierto real elevado: tus {n_ab} posiciones activas comprometen ${r_ab:,.2f} ({r_ab_pct:.2f}% de la cuenta)."
            )

    return sanear_json(
        {
            "hora_ny": datetime.now(TZ_NY).strftime("%Y-%m-%d %H:%M:%S NY"),
            "marco": marco,
            "auto_refresh": bool(cfg.get("auto_refresh", True)),
            "sync_buffer_seg": int(cfg.get("sync_buffer_seg", 15) or 15),
            "modo_replay": modo_replay,
            "replay_ts_iso": replay_ts_iso,
            "replay_operaciones_ficticias": replay_fict_out,
            "motor": {
                "activo": bool(salud.get("activo", False)),
                "sano": bool(salud.get("sano", False)),
                "motivo": str(salud.get("motivo", "") or ""),
            },
            "descargado_en": (
                float(meta_vivo["descargado_en"])
                if isinstance(meta_vivo, dict) and meta_vivo.get("descargado_en") is not None
                else None
            ),
            "tickers_sin_datos": tickers_sin_datos,
            "limite_diario": limite_diario,
            "alertas_posiciones": alertas_pos,
            "avisos_riesgo": avisos_riesgo,
        }
    )


@router.post("/refrescar")
def refrescar_datos_manual(request: Request) -> dict:
    """Fuerza una descarga de velas y publicación inmediata en `datos_vivo.pkl` (sin enviar ntfy)."""
    from nucleo import ciclo_vivo
    from nucleo.market_service import MarketDataService

    _exigir_origen_local(request, requiere_json=False)
    _silenciar_avisos_streamlit()
    cfg = leer_con_reintento(config_persistencia.cargar_configuracion, por_defecto={}) or {}
    foto = leer_con_reintento(motor_estado.leer_foto_config, por_defecto=None)
    params = copy.deepcopy((foto or {}).get("params") if isinstance(foto, dict) and isinstance(foto.get("params"), dict) else cfg)
    requeridos = ciclo_vivo.tickers_requeridos(params, foto if isinstance(foto, dict) else None)
    desc = ciclo_vivo.descargar_datos(params, {}, requeridos=requeridos, slot=None)
    datos_mtf = _unir_marcos(requeridos, desc.get("intra") or {}, desc.get("diario") or {})
    if not datos_mtf:
        return {"ok": False, "mensaje": "No se pudieron descargar velas en este momento."}
    estado_ui = copy.deepcopy((foto or {}).get("estado_ui") or {}) if isinstance(foto, dict) else {}
    cuadros = MarketDataService.construir_advisor_y_tableros(params=params, datos_mtf=datos_mtf, estado_ui=estado_ui)
    nuevo_id = uuid.uuid4().hex
    paquete = {
        "id": nuevo_id,
        "descargado_en": time.time(),
        "tickers": requeridos,
        "intra": desc.get("intra") or {},
        "diario": desc.get("diario") or {},
        "cuadros": cuadros,
        "firma_eval": (foto or {}).get("firma_eval") if isinstance(foto, dict) else None,
        "estado_ui": estado_ui,
        "config_desc": ciclo_vivo._config_descarga(params),
    }
    motor_estado.guardar_datos_vivo(paquete)
    return {
        "ok": True,
        "datos_id": nuevo_id,
        "n_tickers": len(datos_mtf),
        "mensaje": f"✅ Datos actualizados ({len(datos_mtf)} activos).",
    }
