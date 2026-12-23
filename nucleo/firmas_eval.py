"""Reglas puras de firmas de evaluación, clasificación de marcos, barra de estado y recorte Replay.

Este módulo NO importa streamlit.
"""
from __future__ import annotations

from datetime import datetime
from nucleo import alcances_avisos
from replay_engine import recortar_datos_mtf_en_instante
from sync_scheduler import TZ_NY, formatear_cuenta_regresiva, proximo_cierre_epoch


MARCOS_SWING = {"4h", "1D", "1W"}

CLAVES_IGNORAR_EVAL = frozenset({
    "vistas",
    # Solo cambian lo que se muestra (columna y avisos de divergencia), no la evaluación.
    "deteccion_divergencia_activa",
    "deteccion_divergencia_activa_guardado",
    "ocultar_favoritos",
    "favoritos_ejecucion",
    "filtro_filas_modo",
    "filtro_filas_especificos",
    "hm_filtro_estados_activo",
    "hm_chk_long_alcista",
    "hm_chk_neutral",
    "hm_chk_short_bajista",
    "hm_subconjuntos_estados",
    "hm_orden_metricas",
    "tc_tab1_ejecucion",
    "tc_premarket_scan",
    "tc_tab2_vol_diag",
    "tc_hist_senales",
    "tc_pos_abiertas",
    "tc_pos_cerradas",
    "tc_pos_setups",
    "auto_refresh",
    "auto_guardar_config",
    "sync_buffer_seg",
    "grabar_senales",
    "grabar_vivo_alcance",
    "grabar_vivo_tickers",
    "grabar_retrospectiva",
    "grabar_retro_alcance",
    "grabar_retro_tickers",
    "grabar_direccion",
    "retro_fin_ts_iso",
    "replay_operaciones_ficticias",
    "ntfy_activo",
    "ntfy_movil_senales",
    "ntfy_movil_alertas",
    "browser_notif_senales",
    "browser_sonido_senales",
    "browser_notif_alertas",
    "browser_sonido_alertas",
    "ntfy_tema",
    "ntfy_alcance",
    "ntfy_tipo_senal",
    "ntfy_tickers_especificos",
    "ntfy_reglas_tickers",
    "ntfy_alertar_desaceleracion",
    "ntfy_alertar_posiciones",
    "ntfy_aviso_divergencia",
    "ntfy_alertar_senales",
    "ntfy_alertar_resumen",
    *alcances_avisos.CLAVES_CFG,
    "ntfy_mov_activo",
    "ntfy_mov_direccion",
    "ntfy_mov_marcos",
    "ntfy_mov_pct",
    # Ajustes guardados de cada marco y marcos vigilados: no cambian la evaluación del que se ve
    # (sus propios valores ya están en params).
    "config_por_marco",
    "eval_por_marco",
    "ntfy_por_marco",
    "ntfy_marcos_vigilados",
    # Solo dice de qué modo salen los filtros de cada marco; los filtros en sí ya cuentan.
    "basico_marcos_avanzado",
    "ntfy_mov_alcance",
    "ntfy_mov_tickers",
    "ntfy_alertas_precio",
    "alertas_precio_activas",
    "alertas_precio_disparadas",
    "condiciones_cierre_default",
    "limite_perdida_diaria_activo",
    "limite_perdida_diaria_tipo",
    "limite_perdida_diaria_valor",
    "limite_perdidas_seguidas",
    "limite_operaciones_dia",
    "pausa_perdidas_seguidas",
    "pausa_minutos",
    "escalonar_con_probabilidad",
    "pct_riesgo_correlacionado",
    "limite_perdida_incluir_flotante",
})


def es_marco_swing(marco: str) -> bool:
    return str(marco) in MARCOS_SWING


def estilo_de_marco(marco: str) -> str:
    return "Swing Trading" if es_marco_swing(marco) else "Day Trading"


def formatear_barra_estado(estado: dict, ahora_epoch: float) -> str:
    hora_descarga = str(estado.get("hora_descarga_ny", "-"))
    ultima_vela = str(estado.get("ultima_vela", "-"))
    auto_activo = bool(estado.get("auto_activo", True))
    modo_replay = bool(estado.get("modo_replay", False))
    etq_replay = str(estado.get("etq_replay", ""))
    grabar_activo = bool(estado.get("grabar_activo", False))
    grabar_retro_activo = bool(estado.get("grabar_retro_activo", False))
    macro_txt = str(estado.get("macro_txt", "Normal / Neutral"))
    intervalo_seg = int(estado.get("intervalo_seg", 300))
    buffer_seg = int(estado.get("buffer_seg", 15))
    prox_reint_ts = estado.get("proximo_reintento_ts")
    intento_sync = int(estado.get("intento_sync", 0))
    max_reintentos = int(estado.get("max_reintentos", 3))
    frescura = estado.get("frescura") or {}

    badge_sync = ""
    if modo_replay:
        estado_auto = "Pausado (Replay)"
    elif auto_activo:
        prox_ts = proximo_cierre_epoch(
            ahora_epoch, intervalo_seg=intervalo_seg, buffer_seg=buffer_seg
        )
        prox_hora_ny = datetime.fromtimestamp(prox_ts, tz=TZ_NY).strftime(
            "%H:%M:%S"
        )
        restante_txt = formatear_cuenta_regresiva(max(0.0, prox_ts - ahora_epoch))
        estado_auto = f"Alineado ({prox_hora_ny} NY · en {restante_txt})"
        if estado.get("descarga_fondo_pendiente"):
            badge_sync = " | **⏳ Descargando vela nueva en segundo plano…**"
        elif prox_reint_ts is not None:
            espera_reint = max(0, int(round(float(prox_reint_ts) - ahora_epoch)))
            intento_sig = min(max_reintentos, intento_sync + 1)
            badge_sync = (
                f" | **⏳ Reintento {intento_sig}/{max_reintentos} en {espera_reint}s "
                "(esperando vela nueva)**"
            )
        elif frescura.get("datos_retrasados"):
            desf = int(frescura.get("desfase_velas_5m", 0))
            etq_velas = "vela" if desf == 1 else "velas"
            badge_sync = f" | **⚠️ Desfase Yahoo ({desf} {etq_velas} 5m)**"
        elif not frescura.get("mercado_abierto", True):
            badge_sync = " | Mercado cerrado"
    else:
        estado_auto = "Pausado"

    if grabar_retro_activo:
        badge_grabacion = " | **📼 GRABANDO RETROSPECTIVA**"
    elif grabar_activo:
        badge_grabacion = " | **🔴 GRABANDO SEÑALES**"
    else:
        badge_grabacion = ""
    replay_fict = bool(estado.get("replay_ficticias", False))
    badge_fict = " · **🧪 BACKTESTING**" if (modo_replay and replay_fict) else ""
    badge_replay = (
        f" | **⏪ REPLAY: {etq_replay}**{badge_fict}"
        if (modo_replay and etq_replay)
        else ""
    )
    return (
        f"🕒 Descarga: **{hora_descarga}** | Última vela: **{ultima_vela}** | "
        f"Auto-refresco: **{estado_auto}**{badge_sync} | Macro: **{macro_txt}**"
        f"{badge_grabacion}{badge_replay}"
    )


def recortar_datos_replay_incremental(
    datos_mtf_raw: dict,
    replay_ts_iso: str,
    marco_activo: str,
    base_key_replay: tuple,
    cache_snap,
) -> dict:
    """Recorta incrementalmente solo tickers nuevos y descarta los removidos en Modo Replay."""
    if (
        isinstance(cache_snap, tuple)
        and len(cache_snap) == 2
        and cache_snap[0] == base_key_replay
        and isinstance(cache_snap[1], dict)
    ):
        snap_prev = cache_snap[1]
    else:
        snap_prev = {}

    faltantes = {
        tk: info for tk, info in datos_mtf_raw.items() if tk not in snap_prev
    }
    if faltantes:
        recortados_nuevos = recortar_datos_mtf_en_instante(
            faltantes, replay_ts_iso, marco_activo=marco_activo
        )
        snap_actualizado = dict(snap_prev)
        snap_actualizado.update(recortados_nuevos)
    else:
        snap_actualizado = snap_prev

    return {
        tk: snap_actualizado[tk]
        for tk in datos_mtf_raw.keys()
        if tk in snap_actualizado
    }

