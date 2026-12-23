"""Endpoints de salud, estado global y refresco manual: `/api/salud`, `/api/estado-global`, `/api/refrescar`."""
from __future__ import annotations

import copy
import os
import threading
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
from api.rutas.radar import (
    _cuadros_de_marco,
    _params_de_marco,
    _silenciar_avisos_streamlit,
    _unir_marcos,
    obtener_ranking_actividad_cacheado,
)
from api.seguridad import sanear_json, sanear_respuesta
from nucleo import config_persistencia, motor_estado

TZ_NY = ZoneInfo("America/New_York")

router = APIRouter(prefix="/api", tags=["salud"])

_ESTADO_GLOBAL_LOCK = threading.Lock()
_ESTADO_GLOBAL_CACHE: dict[str, object] = {"clave": None, "resp": None}


def _stat_sig(ruta) -> tuple[int, int, int] | None:
    try:
        st = os.stat(ruta)
        return (st.st_ino, st.st_mtime_ns, st.st_size)
    except OSError:
        return None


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


# Una sola construcción a la vez: la interfaz pide este estado desde varios sitios al mismo tiempo
# (cabecera y Ajustes); la segunda petición espera y sale de la caché en vez de recalcularlo todo.
_ESTADO_GLOBAL_CALCULO = threading.Lock()


@router.get("/estado-global")
def obtener_estado_global() -> dict:
    """Banners transversales (límite diario, alertas de posiciones, riesgo simultáneo), tickers sin datos y estado."""
    with _ESTADO_GLOBAL_CALCULO:
        return _construir_estado_global()


def _construir_estado_global() -> dict:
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
    from api.rutas.replay import (
        aplicar_replay_a_datos,
        leer_estado_replay_memoria,
        leer_grabar_retro_memoria,
    )

    modo_replay, replay_ts_iso, replay_fict_mem = leer_estado_replay_memoria(cfg)
    grabar_retro_activo_mem = bool(leer_grabar_retro_memoria()) if modo_replay else False
    trabajo_retro_en_curso = False
    try:
        from nucleo import retro_background

        trabajo_retro_en_curso = bool(retro_background.hay_trabajo_en_curso())
    except Exception:
        trabajo_retro_en_curso = False

    ahora_dt_ny = datetime.now(TZ_NY)
    clave_global = (
        str((meta_vivo or {}).get("id") or ""),
        bool(salud.get("activo", False)),
        bool(salud.get("sano", False)),
        str(salud.get("motivo", "") or ""),
        _stat_sig(motor_estado.ruta_foto_config()),
        _stat_sig(config_persistencia.ruta_csv()),
        _stat_sig(PositionManager.ruta_archivo()),
        bool(modo_replay),
        str(replay_ts_iso or ""),
        bool(replay_fict_mem),
        grabar_retro_activo_mem,
        trabajo_retro_en_curso,
        ahora_dt_ny.strftime("%Y-%m-%d %H:%M"),
    )
    with _ESTADO_GLOBAL_LOCK:
        if _ESTADO_GLOBAL_CACHE["clave"] == clave_global and isinstance(_ESTADO_GLOBAL_CACHE["resp"], dict):
            resp_c = dict(_ESTADO_GLOBAL_CACHE["resp"])
            resp_c["hora_ny"] = ahora_dt_ny.strftime("%Y-%m-%d %H:%M:%S NY")
            return resp_c

    datos_mtf_raw: dict = {}
    if isinstance(paquete, dict):
        datos_mtf_raw = _unir_marcos(paquete.get("tickers"), paquete.get("intra") or {}, paquete.get("diario") or {})

    tickers_cfg = [str(t).strip().upper() for t in (cfg.get("tickers") or []) if str(t).strip()]
    tickers_sin_datos = [t for t in tickers_cfg if not datos_mtf_raw.get(t)] if datos_mtf_raw else []

    datos_mtf, en_replay, replay_ts_eff, replay_fict = aplicar_replay_a_datos(datos_mtf_raw, marco, cfg=cfg)
    if en_replay and replay_ts_eff:
        replay_ts_iso = replay_ts_eff
    # Sin velas publicadas el recorte no se aplica, pero el Replay sigue activo con sus operaciones
    # ficticias: tomarlas de la memoria del Replay en vez de darlas por reales.
    if en_replay:
        replay_fict_out = bool(replay_fict)
    else:
        replay_fict_out = bool(replay_fict_mem) if modo_replay else False

    # 🤖 Contexto Macro automático: régimen detectado con las mismas velas (recortadas en Replay).
    aviso_macro_auto = ""
    try:
        from nucleo import macro_automatico

        if macro_automatico.es_automatica(params) and bool(params.get("contexto_macro_activo", True)):
            reg_auto = macro_automatico.detectar(datos_mtf)
            params = macro_automatico.aplicar(params, datos_mtf)
            aviso_macro_auto = (
                reg_auto["texto"]
                if reg_auto
                else "🤖 Contexto Macro automático: aún no hay velas suficientes de SPY; se evalúa como un día normal."
            )
    except Exception:
        aviso_macro_auto = ""

    # Banner transversal de Contexto Macro / Pausa por Noticias (igual que Streamlit)
    aviso_macro = ""
    try:
        from intraday_advisor import MultiTimeframeIntradayAdvisor

        from nucleo import eventos_macro

        params_ev = {**params, "modo_replay": bool(en_replay), "replay_ts_iso": replay_ts_iso}
        hora_ref_banner = datetime.now(TZ_NY).strftime("%H:%M")
        if en_replay and replay_ts_iso:
            try:
                hora_ref_banner = pd.Timestamp(replay_ts_iso).tz_convert("America/New_York").strftime("%H:%M")
            except Exception:
                pass
        aviso_macro = str(
            MultiTimeframeIntradayAdvisor.evaluar_aviso_macro_banner(
                contexto_macro_activo=bool(params.get("contexto_macro_activo", False)),
                pausa_inmediata_noticia=bool(params.get("pausa_inmediata_noticia", False)),
                alcance_pausa_noticia=str(params.get("alcance_pausa_noticia", "Todos los activos")),
                tickers_pausa_noticia=str(params.get("tickers_pausa_noticia", "")),
                eventos_macro=params.get("eventos_macro"),
                ventana_macro_min=int(params.get("ventana_macro_min", 15)),
                hora_ref_hhmm=hora_ref_banner,
                modo_macro=str(params.get("modo_macro", "NORMAL")),
                bloquear_evento_macro=bool(params.get("bloquear_evento_macro", False)),
                fecha_ref=eventos_macro.momento(params_ev).date().isoformat(),
            )
            or eventos_macro.aviso_del_dia(params_ev)
        )
    except Exception:
        aviso_macro = ""

    # Posiciones abiertas / límite diario / alertas críticas (aislando Reales vs Ficticias en Replay)
    posiciones_todas = leer_con_reintento(PositionManager.cargar_posiciones, por_defecto=[]) or []
    pos_abiertas_todas = [
        p for p in posiciones_todas if isinstance(p, dict) and str(p.get("estado", "")).upper() == "ABIERTA"
    ]
    pos_reales_abiertas = [p for p in pos_abiertas_todas if not bool(p.get("ficticia", False))]
    pos_ficticias_abiertas = [p for p in pos_abiertas_todas if bool(p.get("ficticia", False))]

    cuadro_est_global = None
    advisor_global = None
    params_m_global = None
    if isinstance(paquete, dict) and isinstance(foto, dict) and datos_mtf:
        try:
            from api.rutas.radar import _tableros_de_marco

            sel = _params_de_marco(dict(params), foto, marco)
            if sel is not None:
                params_m_global, estado_ui = sel
                if en_replay and replay_ts_iso:
                    params_m_global = {**params_m_global, "modo_replay": True, "replay_ts_iso": replay_ts_iso}
                advisor_global, _, cuadro_est_global, _ = _tableros_de_marco(
                    paquete, foto, params_m_global, estado_ui, datos_mtf, marco
                )
        except Exception:
            cuadro_est_global = None
            advisor_global = None

    evaluaciones_pos: list[dict] = []
    if pos_abiertas_todas and datos_mtf_raw:
        try:
            from nucleo.market_service import MarketDataService

            motor_por = None
            motor_por_fict = None
            if advisor_global is not None and isinstance(cuadro_est_global, pd.DataFrame):
                if en_replay:
                    if pos_ficticias_abiertas:
                        motor_por_fict = MarketDataService.evaluar_motor_para_posiciones(
                            advisor=advisor_global,
                            posiciones=pos_ficticias_abiertas,
                            datos_mtf_raw=datos_mtf,
                            cuadro_est_activo=cuadro_est_global,
                            marco_activo=marco,
                        )
                else:
                    motor_por = MarketDataService.evaluar_motor_para_posiciones(
                        advisor=advisor_global,
                        posiciones=posiciones_todas,
                        datos_mtf_raw=datos_mtf_raw,
                        cuadro_est_activo=cuadro_est_global,
                        marco_activo=marco,
                    )
            kwargs_eval: dict = {
                "cuadro_est": (None if en_replay else cuadro_est_global),
                "motor_por_tk_marco": motor_por,
                "tickers_radar": tickers_cfg,
            }
            if en_replay:
                kwargs_eval["datos_mtf_ficticias"] = datos_mtf
                kwargs_eval["cuadro_est_ficticias"] = cuadro_est_global
                kwargs_eval["motor_por_tk_marco_ficticias"] = motor_por_fict
            evaluaciones_pos = PositionManager.evaluar_posiciones_abiertas(
                posiciones_todas, datos_mtf_raw, **kwargs_eval
            )
        except Exception:
            evaluaciones_pos = []
    cerradas = [p for p in posiciones_todas if isinstance(p, dict) and str(p.get("estado", "")).upper() == "CERRADA"]
    capital = float(params.get("capital", 25000.0) or 25000.0)
    gestion_activa = bool(params.get("gestion_riesgo_activa", True))
    resumen_port = PositionManager.resumir_portafolio(
        [ev for ev in evaluaciones_pos if bool(ev.get("ficticia", False)) == replay_fict_out],
        [p for p in cerradas if bool(p.get("ficticia", False)) == replay_fict_out],
        capital_cuenta=capital,
    )

    limite_diario = PositionManager.evaluar_limite_perdida_diaria(
        evaluaciones_pos,
        cerradas,
        capital_cuenta=capital,
        activo=bool(gestion_activa and params.get("limite_perdida_diaria_activo", False)),
        tipo_limite=str(params.get("limite_perdida_diaria_tipo", "%")),
        valor_limite=float(params.get("limite_perdida_diaria_valor", 2.0)),
        max_perdidas_seguidas=int(params.get("limite_perdidas_seguidas", 0)),
        max_operaciones_dia=int(params.get("limite_operaciones_dia", 0) or 0),
        pausa_perdidas_seguidas=int(params.get("pausa_perdidas_seguidas", 0) or 0),
        pausa_minutos=int(params.get("pausa_minutos", 30) or 30),
        incluir_flotante=bool(params.get("limite_perdida_incluir_flotante", True)),
    )

    # En Modo Replay sin Backtesting se ocultan alertas; con Backtesting solo se muestran ficticias.
    if en_replay and not replay_fict_out:
        evs_para_alertas: list[dict] = []
    elif en_replay and replay_fict_out:
        evs_para_alertas = [ev for ev in evaluaciones_pos if bool(ev.get("ficticia", False))]
    else:
        evs_para_alertas = evaluaciones_pos

    alertas_pos: list[str] = []
    for ev in evs_para_alertas:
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
    if gestion_activa and params_m_global is not None and isinstance(cuadro_est_global, pd.DataFrame) and datos_mtf:
        try:
            scanner_df = obtener_ranking_actividad_cacheado(
                datos_mtf,
                tickers_cfg,
                str((meta_vivo or {}).get("id") or "") or None,
                replay_ts_iso if en_replay else "",
                marco if en_replay else "",
            )
            kpis = calcular_kpis(
                params=params_m_global,
                marco_activo=marco,
                cuadro_est=cuadro_est_global,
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
            etq_r = "ficticio" if replay_fict_out else "real"
            avisos_riesgo.append(
                f"💼 Riesgo abierto {etq_r} elevado: tus {n_ab} posiciones activas comprometen ${r_ab:,.2f} ({r_ab_pct:.2f}% de la cuenta)."
            )

    # 🔗 Riesgo concentrado en un sector y dirección (mismas posiciones que el resumen: reales, o ficticias en Replay).
    umbral_corr = float(params.get("pct_riesgo_correlacionado", 60) or 0)
    if gestion_activa and umbral_corr > 0 and not (en_replay and not replay_fict_out):
        try:
            from nucleo import riesgo_correlacionado

            evs_corr = [
                ev
                for ev in evaluaciones_pos
                if isinstance(ev, dict) and bool(ev.get("ficticia", False)) == replay_fict_out
            ]
            if len(evs_corr) >= 2:
                tks_corr = [str(ev.get("ticker", "")) for ev in evs_corr]
                riesgo_correlacionado.pedir_sectores_en_fondo(tks_corr)
                conc = riesgo_correlacionado.evaluar_concentracion(
                    evs_corr, riesgo_correlacionado.sectores_conocidos(tks_corr), umbral_corr
                )
                if conc:
                    avisos_riesgo.append(conc["texto"])
        except Exception:
            pass

    # Posiciones cuyo activo sigue sin velas intradía (el respaldo del motor ya caducó): nadie vigila su Stop.
    velas_intra = paquete.get("intra") if isinstance(paquete, dict) else None
    if velas_intra and not en_replay:
        sin_velas = sorted(
            # Solo los que se pidieron: uno recién registrado aún espera su primera descarga.
            ({str(p.get("ticker", "")).strip().upper() for p in pos_reales_abiertas} & set(paquete.get("tickers") or ()))
            - {str(t) for t, m in velas_intra.items() if m}
        )
        if sin_velas:
            avisos_riesgo.append(
                f"📡 Sin velas recientes de {', '.join(sin_velas)}: vigila su Stop en tu broker hasta que vuelvan."
            )

    grabar_activo = bool(params.get("grabar_senales", False)) and not modo_replay
    grabar_retro_activo = grabar_retro_activo_mem
    grabar_resumen = ""
    if grabar_activo:
        alc_v = str(params.get("grabar_vivo_alcance", "Todos los activos") or "Todos los activos")
        dir_v = str(params.get("grabar_direccion", "Ambos") or "Ambos")
        if alc_v == "Favoritos":
            favs = list(params.get("favoritos_ejecucion") or cfg.get("favoritos_ejecucion") or [])
            base_r = f"⭐ Favoritos ({len(favs)})"
        elif alc_v == "Activos específicos":
            tks_v = list(params.get("grabar_vivo_tickers") or cfg.get("grabar_vivo_tickers") or [])
            base_r = f"{len(tks_v)} activo(s)"
        elif alc_v == "Por sector":
            base_r = ", ".join(params.get("grabar_vivo_sectores") or []) or "Ningún sector"
        else:
            base_r = "Todos"
        dir_r = f" · {dir_v}" if dir_v in ("Compras", "Ventas") else ""
        grabar_resumen = f"{base_r}{dir_r}"

    # Metadatos ricos de la barra de estado (idénticos a Streamlit: última vela, frescura, macro, intervalo)
    import config as _cfg_mod
    from nucleo.esquema_heatmaps_macro import ETIQUETAS_MODO_MACRO, ETIQUETAS_SESGO_MACRO
    from sync_scheduler import evaluar_frescura_datos

    sync_intervalo_seg = int(getattr(_cfg_mod, "SYNC_INTERVALO_SEG", 300) or 300)
    sync_buffer_seg = int(cfg.get("sync_buffer_seg", 15) or 15)
    frescura_info = evaluar_frescura_datos(
        datos_mtf=datos_mtf,
        marco_activo=marco,
        ahora_ny=ahora_dt_ny,
        incluir_extendido=bool(params.get("horario_extendido", False)),
        buffer_seg=sync_buffer_seg,
    )
    ultima_vela_etq = str(frescura_info.get("etiqueta_ultima_vela") or "-")
    if en_replay and replay_ts_iso:
        try:
            ultima_vela_etq = pd.Timestamp(replay_ts_iso).tz_convert("America/New_York").strftime("%Y-%m-%d %H:%M NY")
        except Exception:
            ultima_vela_etq = str(replay_ts_iso).replace("T", " ")[:16] + " NY"

    if bool(params.get("contexto_macro_activo", True)):
        modo_m = str(params.get("modo_macro", "NORMAL") or "NORMAL").upper()
        sesgo_m = str(params.get("sesgo_macro", "NEUTRAL") or "NEUTRAL").upper()
        macro_txt = f"{ETIQUETAS_MODO_MACRO.get(modo_m, modo_m)} / {ETIQUETAS_SESGO_MACRO.get(sesgo_m, sesgo_m)}"
    else:
        macro_txt = "Desactivado"

    salida_global = sanear_json(
        {
            "hora_ny": ahora_dt_ny.strftime("%Y-%m-%d %H:%M:%S NY"),
            "marco": marco,
            "auto_refresh": bool(cfg.get("auto_refresh", True)),
            "sync_buffer_seg": sync_buffer_seg,
            "sync_intervalo_seg": sync_intervalo_seg,
            "ultima_vela": ultima_vela_etq,
            "mercado_abierto": bool(frescura_info.get("mercado_abierto", True)),
            "datos_retrasados": bool(frescura_info.get("datos_retrasados", False)),
            "desfase_velas_5m": int(frescura_info.get("desfase_velas_5m", 0) or 0),
            "macro_txt": macro_txt,
            "modo_replay": modo_replay,
            "replay_ts_iso": replay_ts_iso,
            "replay_operaciones_ficticias": replay_fict_out,
            "grabar_activo": grabar_activo,
            "grabar_retro_activo": grabar_retro_activo,
            "grabar_resumen": grabar_resumen,
            "trabajo_retro_en_curso": trabajo_retro_en_curso,
            "pos_reales_abiertas_n": len(pos_reales_abiertas),
            "pos_reales_abiertas_tickers": list(
                dict.fromkeys(str(p.get("ticker", "")).upper() for p in pos_reales_abiertas if p.get("ticker"))
            ),
            "pos_ficticias_abiertas_n": len(pos_ficticias_abiertas),
            "aviso_macro": aviso_macro,
            "aviso_macro_auto": aviso_macro_auto,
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
    with _ESTADO_GLOBAL_LOCK:
        _ESTADO_GLOBAL_CACHE["clave"] = clave_global
        _ESTADO_GLOBAL_CACHE["resp"] = salida_global
    return salida_global


@router.post("/refrescar")
def refrescar_datos_manual(request: Request) -> dict:
    """Fuerza una descarga de velas y publicación inmediata en `datos_vivo.pkl` (sin enviar ntfy)."""
    from nucleo import ciclo_vivo

    _exigir_origen_local(request, requiere_json=False)
    _silenciar_avisos_streamlit()
    cfg = leer_con_reintento(config_persistencia.cargar_configuracion, por_defecto={}) or {}
    foto = leer_con_reintento(motor_estado.leer_foto_config, por_defecto=None)
    params = copy.deepcopy(
        (foto or {}).get("params") if isinstance(foto, dict) and isinstance(foto.get("params"), dict) else cfg
    )
    res = ciclo_vivo.publicar_velas_silencioso(params, foto if isinstance(foto, dict) else None)
    if not res.get("ok"):
        return {"ok": False, "mensaje": "No se pudieron descargar velas en este momento."}
    return {
        "ok": True,
        "datos_id": res["datos_id"],
        "n_tickers": int(res["n_tickers"]),
        "mensaje": f"✅ Datos actualizados ({int(res['n_tickers'])} activos).",
    }
