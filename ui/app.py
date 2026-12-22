from datetime import datetime, time as dt_time
import importlib
import json
import os
from pathlib import Path
import sys
import threading
import time
from zoneinfo import ZoneInfo

_RELOAD_LOCK = getattr(sys, "_warren_import_reload_lock", None)
if _RELOAD_LOCK is None:
    _RELOAD_LOCK = threading.RLock()
    setattr(sys, "_warren_import_reload_lock", _RELOAD_LOCK)

_ROOT_DIR = str(Path(__file__).resolve().parent.parent)
# Saltos dentro de Replay con más velas que esto se graban en segundo plano
_MAX_VELAS_RETRO_EN_LINEA = 3
with _RELOAD_LOCK:
    if _ROOT_DIR not in sys.path:
        sys.path.insert(0, _ROOT_DIR)
    elif sys.path[0] != _ROOT_DIR:
        try:
            sys.path.remove(_ROOT_DIR)
        except ValueError:
            pass
        sys.path.insert(0, _ROOT_DIR)


    # Recarga automática de módulos: Streamlit solo vigila la carpeta de app.py (ui/), así que si
    # cambia en disco cualquier .py del proyecto ya cargado (p. ej. signal_history.py), se recargan
    # TODOS los módulos del proyecto en orden de dependencias. Antes esto se hacía a mano con
    # números _REV que había que acordarse de subir; ahora se detecta por la fecha del archivo.
    _ORDEN_RECARGA = (
        # Base (sin dependencias internas)
        "config",
        "sync_scheduler",
        "stop_loss_calculator",
        "market_data",
        "replay_engine",
        "advisor.contexto_evaluador",
        "advisor.desaceleracion",
        "advisor.indicadores_estrategias",
        "signal_history",
        "advisor.factores_probabilidad",
        "advisor.calibracion_probabilidad",
        "intraday_advisor",
        "scanner",
        "sl_live_sync",
        "positions_manager",
        "notifications",
        # Núcleo e interfaz
        "nucleo.alcances_avisos",
        "nucleo.movimientos_fuertes",
        "nucleo.historial_notificaciones",
        "nucleo.esquema_tablas",
        "nucleo.esquema_heatmaps_macro",
        "nucleo.presets_manager",
        "nucleo.config_por_marco",
        "nucleo.config_schema",
        "nucleo.config_persistencia",
        "nucleo.ntfy_transporte",
        "nucleo.ntfy_estado",
        "nucleo.ntfy_formato",
        "nucleo.ntfy_senales",
        "nucleo.ntfy_eventos",
        "nucleo.notificador_ntfy",
        "nucleo.posiciones_logica",
        "nucleo.posiciones_vista",
        "nucleo.calendario_resultados",
        "nucleo.entrada_escalonada",
        "nucleo.cuadro_ejecucion",
        "nucleo.ticker_cache_disco",
        "nucleo.portafolio_sectores",
        "nucleo.senales_detalle",
        "nucleo.firmas_eval",
        "nucleo.motor_estado",
        "nucleo.contexto_macro",
        "nucleo.ajustes_avanzados",
        "nucleo.ajustes_notificaciones",
        "nucleo.ajustes_alertas",
        "nucleo.perfiles_modo",
        "nucleo.diario_metricas",
        "nucleo.config_escritura",
        "nucleo.ajustes_presets",
        "nucleo.grafico_calculos",
        "nucleo.premarket_datos",
        "nucleo.cola_trabajos",
        "nucleo.market_service",
        "nucleo.retro_background",
        "ui.alcances_avisos",
        "ui.movimientos_fuertes",
        "ui.historial_notificaciones",
        "ui.market_service",
        "nucleo.ciclo_vivo",
        "nucleo.coordinacion_motor",
        "ui.tareas_fondo",
        "ui.retro_background",
        "ui.ticker_cache",
        "ui.autoajuste_tablas",
        "ui.sidebar_helpers",
        "ui.table_controls",
        "ui.presets_manager",
        "ui.state_sync",
        "ui.state_tickers_condiciones",
        "ui.state_manager",
        "ui.charts_view",
        "ui.browser_notifications",
        "ui.notifications_ntfy",
        "ui.sidebar_general",
        "ui.sidebar_riesgo_macro",
        "ui.sidebar_alertas_ntfy",
        "ui.sidebar_presets",
        "ui.sidebar_view",
        "ui.posiciones_widgets",
        "ui.posiciones_abiertas_view",
        "ui.posiciones_gestion_view",
        "ui.posiciones_alta_view",
        "ui.posiciones_diario_view",
        "ui.tab_posiciones_view",
        "ui.tab_decision_view",
        "ui.tab_escaner_velas_view",
        "ui.tab_historial_view",
        "ui.app_styles_js",
        "ui.app_kpis_banners",
        "ui.app_notificaciones",
        "ui.app_replay_retro",
    )

    def _modulos_del_proyecto() -> dict:
        """{nombre: fecha de modificación} de los módulos del proyecto ya cargados."""
        out = {}
        raiz = _ROOT_DIR + "/"
        for _nombre, _mod in list(sys.modules.items()):
            _arch = getattr(_mod, "__file__", None)
            if not _arch or _nombre == "__main__" or not str(_arch).startswith(raiz):
                continue
            if "/.venv/" in str(_arch) or "/tests/" in str(_arch) or str(_arch).endswith("ui/app.py"):
                continue
            try:
                out[_nombre] = os.stat(_arch).st_mtime_ns
            except OSError:
                continue
        return out

    _fechas_actuales = _modulos_del_proyecto()
    _fechas_cargadas = getattr(sys, "_warren_fechas_modulos", None)
    if not isinstance(_fechas_cargadas, dict):
        _fechas_cargadas = {}
        setattr(sys, "_warren_fechas_modulos", _fechas_cargadas)
    _cambiados = [
        n for n, f in _fechas_actuales.items() if n in _fechas_cargadas and _fechas_cargadas[n] != f
    ]
    if _cambiados:
        importlib.invalidate_caches()
        _resto = sorted(n for n in _fechas_actuales if n not in _ORDEN_RECARGA)
        for _mod_name in _resto + list(_ORDEN_RECARGA):
            _mod_obj = sys.modules.get(_mod_name)
            if _mod_obj is not None:
                try:
                    importlib.reload(_mod_obj)
                except KeyError:
                    importlib.invalidate_caches()
                    importlib.import_module(_mod_name)
                except Exception:
                    pass  # un módulo con error no debe tumbar la recarga del resto
        _fechas_actuales = _modulos_del_proyecto()
    _fechas_cargadas.clear()
    _fechas_cargadas.update(_fechas_actuales)

import pandas as pd
import streamlit as st
with _RELOAD_LOCK:
    from ui.autoajuste_tablas import instalar_autoajuste_tablas

    instalar_autoajuste_tablas()
    for _intento_imp in range(2):
        try:
            from advisor.calibracion_probabilidad import (
                CalibradorProbabilidad,
                normalizar_multiplo_r,
                normalizar_sl_cfg_calibracion,
                resolver_config_r_calibracion,
            )
            from intraday_advisor import MultiTimeframeIntradayAdvisor
            from positions_manager import PositionManager
            from scanner import IntradayScanner
            from replay_engine import (
                obtener_instantes_disponibles,
                recortar_datos_mtf_en_instante,
            )
            from signal_history import SignalHistoryManager
            from sl_live_sync import recalcular_fila_ejecucion
            from sync_scheduler import (
                TZ_NY,
                calcular_slot_sincronizacion,
                formatear_cuenta_regresiva,
                proximo_cierre_epoch,
            )
            from ui.browser_notifications import ESPEJO_DESDE_KEY, SEGUNDOS_RECIENTES, BrowserNotifier
            from ui import historial_notificaciones
            from ui import alcances_avisos
            from ui import retro_background
            from ui import replay_prefetch
            from nucleo import motor_estado
            from ui.notifications_ntfy import NtfyNotifier
            from ui.panel_notificaciones import render_panel_notificaciones
            from ui.sidebar_helpers import ETIQUETAS_MODO_MACRO, ETIQUETAS_SESGO_MACRO
            from ui.state_manager import IntradayStateManager
            from ui.sidebar_view import IntradaySidebarView
            from ui.market_service import (
                MarketDataService,
                cuadros_motor_si_coinciden,
                estado_descarga_intradia_fondo,
            )
            from ui.tab_decision_view import TabDecisionView
            from ui.tab_escaner_velas_view import TabEscanerVelasView
            from ui.tab_historial_view import TabHistorialView
            from ui.tab_portafolio_view import TabPortafolioView
            from ui.tab_posiciones_view import TabPosicionesView
            from nucleo.firmas_eval import (
                CLAVES_IGNORAR_EVAL,
                MARCOS_SWING,
                estilo_de_marco,
                formatear_barra_estado,
                recortar_datos_replay_incremental,
            )
            from ui.app_kpis_banners import render_kpis
            from ui.app_notificaciones import (
                procesar_notificaciones,
                resolver_tema_ntfy,
                sincronizar_motor_segundo_plano,
            )
            from ui.app_replay_retro import (
                ejecutar_grabacion_vivo_y_retro,
                programar_precalculo_replay,
            )
            from ui.app_styles_js import (
                _JS_MEMORIA_TAB_PRINCIPAL,
                inyectar_css_global,
                inyectar_css_replay,
                inyectar_memoria_tab_principal,
            )
            from ui.table_controls import inyectar_bloqueo_orden_cabeceras
            break
        except KeyError:
            if _intento_imp == 1:
                raise
            importlib.invalidate_caches()



class IntradayDashboardApp:
    """Orquestador principal de la interfaz web Streamlit para Day Trading y Swing Trading."""

    MARCOS_SWING = MARCOS_SWING
    _JS_MEMORIA_TAB_PRINCIPAL = _JS_MEMORIA_TAB_PRINCIPAL

    def __init__(self):
        st.set_page_config(
            page_title="Warren Strategy",
            page_icon="📈",
            layout="wide",
            initial_sidebar_state="expanded",
            menu_items={
                "Get Help": None,
                "Report a bug": None,
                "About": None,
            },
        )
        inyectar_css_global()
        IntradayStateManager.inicializar()
        self.sidebar = IntradaySidebarView()
        self.tab_decision = TabDecisionView()
        self.tab_escaner_velas = TabEscanerVelasView()
        self.tab_historial = TabHistorialView()
        self.tab_posiciones = TabPosicionesView()
        self.tab_portafolio = TabPortafolioView()

    @classmethod
    def _estilo_de_marco(cls, marco: str) -> str:
        return estilo_de_marco(marco)

    @staticmethod
    def _resolver_tema_ntfy(params: dict) -> str:
        return resolver_tema_ntfy(params)

    def _sincronizar_motor_segundo_plano(
        self,
        params: dict,
        tickers_perm_vivo,
        guardar_foto: bool = True,
        firma_eval: str | None = None,
        extra_tickers=None,
    ) -> bool:
        return sincronizar_motor_segundo_plano(
            params,
            tickers_perm_vivo,
            guardar_foto=guardar_foto,
            firma_eval=firma_eval,
            extra_tickers=extra_tickers,
        )

    def _procesar_notificaciones(
        self,
        params: dict,
        marco_activo: str,
        datos_mtf: dict,
        cuadro_ind: pd.DataFrame,
        cuadro_est: pd.DataFrame,
        evaluaciones_pos: list[dict] | None = None,
        cierres_auto_pos: list[dict] | None = None,
        motor_vivo: bool = False,
        firma_eval: str | None = None,
    ) -> None:
        procesar_notificaciones(
            params=params,
            marco_activo=marco_activo,
            datos_mtf=datos_mtf,
            cuadro_ind=cuadro_ind,
            cuadro_est=cuadro_est,
            evaluaciones_pos=evaluaciones_pos,
            cierres_auto_pos=cierres_auto_pos,
            motor_vivo=motor_vivo,
            firma_eval=firma_eval,
        )

    @staticmethod
    def _render_kpis(
        params: dict,
        marco_activo: str,
        cuadro_est: pd.DataFrame,
        scanner_df: pd.DataFrame,
        resumen_portafolio: dict | None = None,
        datos_mtf: dict | None = None,
    ) -> None:
        render_kpis(
            params=params,
            marco_activo=marco_activo,
            cuadro_est=cuadro_est,
            scanner_df=scanner_df,
            resumen_portafolio=resumen_portafolio,
            datos_mtf=datos_mtf,
        )

    @staticmethod
    def _formatear_barra_estado(estado: dict, ahora_epoch: float) -> str:
        return formatear_barra_estado(estado, ahora_epoch)

    @staticmethod
    def _obtener_datos_replay_cacheados(
        datos_mtf_raw: dict,
        replay_ts_iso: str,
        marco_activo: str,
        base_key_replay: tuple,
        cache_snap,
    ) -> dict:
        return recortar_datos_replay_incremental(
            datos_mtf_raw,
            replay_ts_iso,
            marco_activo,
            base_key_replay,
            cache_snap,
        )

    @staticmethod
    def _programar_precalculo_replay(
        *,
        instantes_raw,
        replay_ts_iso: str,
        sig_raw: tuple,
        marco_activo: str,
        datos_mtf_raw: dict,
        cache_key_tableros: tuple,
        params_eval: dict,
        firma_eval_en_instante,
    ) -> None:
        programar_precalculo_replay(
            instantes_raw=instantes_raw,
            replay_ts_iso=replay_ts_iso,
            sig_raw=sig_raw,
            marco_activo=marco_activo,
            datos_mtf_raw=datos_mtf_raw,
            cache_key_tableros=cache_key_tableros,
            params_eval=params_eval,
            firma_eval_en_instante=firma_eval_en_instante,
        )

    def _render_contenido_datos(self, params: dict):
        # Mientras se dibuja, el precálculo del Replay en segundo plano se pausa (no compite).
        token_dibujo = replay_prefetch.interfaz_dibujando()
        try:
            return self._render_contenido_datos_impl(params)
        finally:
            replay_prefetch.interfaz_lista(token_dibujo)

    def _render_contenido_datos_impl(self, params: dict):
        marco_activo = params["marco"]
        estilo_activo = self._estilo_de_marco(marco_activo)
        es_swing = estilo_activo == "Swing Trading"
        auto_activo = bool(params.get("auto_refresh", True))
        modo_replay = bool(params.get("modo_replay", False))
        replay_ts_iso = params.get("replay_ts_iso")
        replay_ficticias = bool(
            modo_replay and params.get("replay_operaciones_ficticias", False)
        )

        posiciones_todas = PositionManager.cargar_posiciones()
        tickers_pos_abiertas = PositionManager.obtener_tickers_abiertos(posiciones_todas)
        datos_mtf_raw, sync_meta = MarketDataService.obtener_datos_mtf_con_meta(
            params, extra_tickers=tickers_pos_abiertas
        )
        descargado_en_epoch = float(sync_meta.get("descargado_en_epoch", time.time()))
        hora_descarga_ny = datetime.fromtimestamp(
            descargado_en_epoch, tz=TZ_NY
        ).strftime("%H:%M:%S NY")
        ultima_vela_spy = str(sync_meta.get("ultima_vela_spy", "-"))

        grabar_activo = bool(params.get("grabar_senales", False)) and not modo_replay
        grabar_retro_activo = bool(params.get("grabar_retrospectiva", False)) and modo_replay
        contexto_macro_activo = bool(params.get("contexto_macro_activo", True))
        if contexto_macro_activo:
            modo_etq = ETIQUETAS_MODO_MACRO.get(
                str(params.get("modo_macro", "NORMAL")).upper(),
                str(params.get("modo_macro", "NORMAL")),
            )
            sesgo_etq = ETIQUETAS_SESGO_MACRO.get(
                str(params.get("sesgo_macro", "NEUTRAL")).upper(),
                str(params.get("sesgo_macro", "NEUTRAL")),
            )
            macro_txt = f"{modo_etq} / {sesgo_etq}"
        else:
            macro_txt = "Desactivado"

        st.session_state["_sync_estado_ui"] = {
            "hora_descarga_ny": hora_descarga_ny,
            "ultima_vela": ultima_vela_spy,
            "auto_activo": auto_activo,
            "modo_replay": modo_replay,
            "replay_ficticias": replay_ficticias,
            "etq_replay": "",
            "grabar_activo": grabar_activo,
            "grabar_retro_activo": grabar_retro_activo,
            "macro_txt": macro_txt,
            "slot_sync": int(sync_meta.get("slot_sync", 0)),
            "intervalo_seg": int(sync_meta.get("intervalo_seg", 300)),
            "buffer_seg": int(sync_meta.get("buffer_seg", 15)),
            "intento_sync": int(sync_meta.get("intento_sync", 0)),
            "max_reintentos": int(sync_meta.get("max_reintentos", 3)),
            "proximo_reintento_ts": sync_meta.get("proximo_reintento_ts"),
            "frescura": sync_meta.get("frescura", {}),
            "solo_velas_cerradas": bool(sync_meta.get("solo_velas_cerradas", True)),
            "descarga_fondo_pendiente": bool(sync_meta.get("descarga_fondo_pendiente", False)),
        }

        if not datos_mtf_raw:
            st.error("No se pudieron descargar datos. Intenta nuevamente en unos segundos.")
            return

        st.session_state["ultimo_datos_mtf_raw"] = datos_mtf_raw

        tickers_sin_datos = [
            str(t).strip().upper()
            for t in (params.get("tickers") or [])
            if str(t).strip().upper() not in datos_mtf_raw
            or not datos_mtf_raw.get(str(t).strip().upper())
        ]
        prev_sin_datos = list(st.session_state.get("tickers_sin_datos", []))
        st.session_state["tickers_sin_datos"] = tickers_sin_datos
        if tickers_sin_datos != prev_sin_datos:
            if (
                "_preset_feedback" not in st.session_state
                and st.session_state.get("_preset_feedback_ultimo_ciclo")
            ):
                st.session_state["_preset_feedback"] = st.session_state.pop(
                    "_preset_feedback_ultimo_ciclo"
                )
            try:
                st.rerun(scope="app")
            except TypeError:
                st.rerun()

        instantes_raw = obtener_instantes_disponibles(
            datos_mtf_raw, marco=marco_activo, tickers=params.get("tickers")
        )
        sig_raw = (
            str(marco_activo),
            bool(params.get("horario_extendido", False)),
            bool(params.get("solo_velas_cerradas", True)),
            str(params.get("periodo", "")),
            len(instantes_raw),
            instantes_raw[0].isoformat() if instantes_raw else "",
            instantes_raw[-1].isoformat() if instantes_raw else "",
        )
        prev_sig_raw = st.session_state.get("_replay_raw_sig")
        st.session_state["_replay_raw_sig"] = sig_raw

        sidebar_replay_pendiente = bool(
            st.session_state.pop("_replay_sidebar_pendiente", False)
        )
        if modo_replay and (
            sidebar_replay_pendiente
            or not replay_ts_iso
            or (prev_sig_raw is not None and prev_sig_raw != sig_raw)
        ):
            if (
                "_preset_feedback" not in st.session_state
                and st.session_state.get("_preset_feedback_ultimo_ciclo")
            ):
                st.session_state["_preset_feedback"] = st.session_state.pop(
                    "_preset_feedback_ultimo_ciclo"
                )
            try:
                st.rerun(scope="app")
            except TypeError:
                st.rerun()

        etq_replay = ""
        precalculo_replay = None
        if modo_replay and replay_ts_iso:
            cache_key_replay = (
                sig_raw,
                str(marco_activo),
                str(replay_ts_iso),
                int(st.session_state.get("_replay_cache_ver", 0)),
            )
            # ¿Esta vela ya la dejó preparada el precálculo en segundo plano (⏭/⏮)?
            snap_prev_replay = st.session_state.get("_replay_snapshot_cache")
            if not (isinstance(snap_prev_replay, tuple) and snap_prev_replay and snap_prev_replay[0] == cache_key_replay):
                try:
                    precalculo_replay = replay_prefetch.tomar(
                        (cache_key_replay, tuple(datos_mtf_raw.keys()))
                    )
                except Exception:
                    precalculo_replay = None
            if precalculo_replay is not None:
                datos_mtf = precalculo_replay["datos"]
            else:
                datos_mtf = self._obtener_datos_replay_cacheados(
                    datos_mtf_raw=datos_mtf_raw,
                    replay_ts_iso=replay_ts_iso,
                    marco_activo=marco_activo,
                    base_key_replay=cache_key_replay,
                    cache_snap=snap_prev_replay,
                )
            st.session_state["_replay_snapshot_cache"] = (cache_key_replay, datos_mtf)
            try:
                ts_rep = pd.Timestamp(replay_ts_iso).tz_convert("America/New_York")
                etq_replay = (
                    ts_rep.strftime("%Y-%m-%d")
                    if marco_activo in ("1D", "1W")
                    else ts_rep.strftime("%Y-%m-%d %H:%M NY")
                )
                ultima_vela_spy = etq_replay
            except Exception:
                etq_replay = str(replay_ts_iso)
        else:
            datos_mtf = datos_mtf_raw

        ahora_ny_dt = datetime.now(ZoneInfo("America/New_York"))
        hora_ref_banner = ahora_ny_dt.strftime("%H:%M")
        if modo_replay and replay_ts_iso:
            try:
                hora_ref_banner = (
                    pd.Timestamp(replay_ts_iso)
                    .tz_convert("America/New_York")
                    .strftime("%H:%M")
                )
            except Exception:
                pass

        st.session_state["_sync_estado_ui"].update(
            {
                "ultima_vela": ultima_vela_spy,
                "etq_replay": etq_replay,
            }
        )

        slot_banner_replay = st.empty()
        if modo_replay and etq_replay:
            aviso_pos_replay = ""
            abiertas_reales_rep = [
                p
                for p in posiciones_todas
                if str(p.get("estado", "")).upper() == "ABIERTA"
                and not bool(p.get("ficticia", False))
            ]
            abiertas_fict_rep = [
                p
                for p in posiciones_todas
                if str(p.get("estado", "")).upper() == "ABIERTA"
                and bool(p.get("ficticia", False))
            ]
            if abiertas_reales_rep:
                tks_rep_txt = ", ".join(
                    dict.fromkeys(str(p.get("ticker", "")).upper() for p in abiertas_reales_rep)
                )
                aviso_pos_replay += (
                    f"  \n⚠️ Tienes **{len(abiertas_reales_rep)}** posición(es) abierta(s) reales (**{tks_rep_txt}**): "
                    "su monitoreo en vivo de SL/TP está pausado durante Replay; al volver a **⏹️ Vivo** "
                    "se barrerán todas las velas posteriores a la entrada."
                )
            if replay_ficticias:
                extra_fict = (
                    f" ({len(abiertas_fict_rep)} ficticia(s) abierta(s) en evaluación paso a paso)"
                    if abiertas_fict_rep
                    else ""
                )
                aviso_pos_replay += (
                    f"  \n🧪 **Backtesting con operaciones ficticias activo{extra_fict}:** "
                    "puedes abrir, gestionar y cerrar posiciones marcadas como **Ficticia** usando las velas de este Replay."
                )
            estado_grab_rep = (
                "Notificaciones `ntfy` en pausa · **📼 Grabación retrospectiva activa**."
                if grabar_retro_activo
                else "Notificaciones `ntfy` y grabación en vivo en pausa."
            )
            slot_banner_replay.info(
                f"⏪ **Modo Replay activo ({etq_replay})** — Todos los marcos están recortados a ese instante exacto sin datos futuros. "
                f"{estado_grab_rep}{aviso_pos_replay}"
            )
        else:
            slot_banner_replay.empty()

        slot_aviso_macro = st.empty()
        aviso_macro_txt = MultiTimeframeIntradayAdvisor.evaluar_aviso_macro_banner(
            contexto_macro_activo=contexto_macro_activo,
            pausa_inmediata_noticia=bool(params.get("pausa_inmediata_noticia", False)),
            alcance_pausa_noticia=str(params.get("alcance_pausa_noticia", "Todos los activos")),
            tickers_pausa_noticia=str(params.get("tickers_pausa_noticia", "")),
            eventos_macro=params.get("eventos_macro"),
            ventana_macro_min=int(params.get("ventana_macro_min", 15)),
            hora_ref_hhmm=hora_ref_banner,
            modo_macro=str(params.get("modo_macro", "NORMAL")),
            bloquear_evento_macro=bool(params.get("bloquear_evento_macro", False)),
        )
        if aviso_macro_txt:
            slot_aviso_macro.warning(aviso_macro_txt)
        else:
            slot_aviso_macro.empty()

        tickers_visibles = list(
            dict.fromkeys(
                str(t).strip().upper()
                for t in (params.get("tickers") or [])
                if str(t).strip()
            )
        )
        datos_mtf_visibles = {
            tk: datos_mtf[tk] for tk in tickers_visibles if tk in datos_mtf
        }
        claves_ignorar_eval = CLAVES_IGNORAR_EVAL
        if not bool(params.get("gestion_riesgo_activa", True)):
            _sig_rr_off = (False, 1.0)
            _mem_r_off = normalizar_multiplo_r(
                st.session_state.get(
                    "mem_calibracion_objetivo_r",
                    params.get("objetivo_r_calibracion", 1.0),
                ),
                default=1.0,
            )
            if (
                "calibracion_objetivo_r" not in st.session_state
                or st.session_state.get("_cal_sync_rr_base_sig") != _sig_rr_off
            ):
                st.session_state["calibracion_objetivo_r"] = float(_mem_r_off)
                st.session_state["_cal_sync_rr_base_sig"] = _sig_rr_off
            _obj_r_eff = normalizar_multiplo_r(
                st.session_state.get("calibracion_objetivo_r"),
                default=_mem_r_off,
            )
            st.session_state["mem_calibracion_objetivo_r"] = float(_obj_r_eff)
            _mem_sl_cal = normalizar_sl_cfg_calibracion(
                st.session_state.get(
                    "mem_sl_cfg_calibracion",
                    params.get("sl_cfg_calibracion"),
                )
            )
            _sl_cal_live = dict(_mem_sl_cal)
            if "cal_metodo_sl_select" in st.session_state:
                _sl_cal_live["metodo_sl"] = st.session_state["cal_metodo_sl_select"]
            if "cal_slider_mult_atr_sl" in st.session_state:
                _sl_cal_live["mult_atr_sl"] = st.session_state["cal_slider_mult_atr_sl"]
            if "cal_piso_sl_valor" in st.session_state:
                _sl_cal_live["piso_sl_pct"] = st.session_state["cal_piso_sl_valor"]
            if "cal_tipo_piso_sl" in st.session_state:
                _sl_cal_live["tipo_piso_sl"] = st.session_state["cal_tipo_piso_sl"]
            if "cal_slider_sl_pct_fijo" in st.session_state:
                _sl_cal_live["sl_pct_fijo"] = st.session_state["cal_slider_sl_pct_fijo"]
            if "cal_slider_lookback_estructura_sl" in st.session_state:
                _sl_cal_live["lookback_estructura_sl"] = st.session_state[
                    "cal_slider_lookback_estructura_sl"
                ]
            if "cal_slider_mult_rango_sl" in st.session_state:
                _sl_cal_live["mult_rango_sl"] = st.session_state["cal_slider_mult_rango_sl"]
            if "cal_delta_sl_valor" in st.session_state:
                _sl_cal_live["delta_sl_valor"] = st.session_state["cal_delta_sl_valor"]
            if "cal_tipo_delta_sl" in st.session_state:
                _sl_cal_live["tipo_delta_sl"] = st.session_state["cal_tipo_delta_sl"]
            _sl_cal_eff = normalizar_sl_cfg_calibracion(_sl_cal_live)
            st.session_state["mem_sl_cfg_calibracion"] = dict(_sl_cal_eff)
            params = {
                **params,
                "objetivo_r_calibracion": float(_obj_r_eff),
                "sl_cfg_calibracion": _sl_cal_eff,
            }

        params_eval_snap = {
            k: v for k, v in params.items() if k not in claves_ignorar_eval
        }
        for _k_ss in (
            "chk_umbral_confluencia",
            "slider_umbral_confluencia",
            "chk_ponderacion_score",
            "slider_peso_est",
            "slider_peso_ind",
            "slider_peso_flujo",
            "busqueda_direccional_1d_cb",
            "modo_busqueda_1d_radio",
        ):
            if _k_ss in st.session_state:
                params_eval_snap[f"_ss_{_k_ss}"] = st.session_state[_k_ss]
        firma_params_eval = json.dumps(params_eval_snap, sort_keys=True, default=str)

        def _firma_eval_en_instante(ts_iso_j: str) -> str:
            """Firma de evaluación igual a la actual pero en otro instante del Replay."""
            snap_j = dict(params_eval_snap)
            if "replay_ts_iso" in snap_j:
                snap_j["replay_ts_iso"] = ts_iso_j
            return json.dumps(snap_j, sort_keys=True, default=str)
        cache_key_tableros = (
            sig_raw,
            bool(modo_replay),
            str(replay_ts_iso or ""),
            tuple(tickers_visibles),
            str(marco_activo),
            firma_params_eval,
        )
        snap_tableros = st.session_state.get("_tableros_eval_cache")
        if (
            isinstance(snap_tableros, tuple)
            and len(snap_tableros) == 5
            and snap_tableros[0] == cache_key_tableros
        ):
            _, scanner_df, advisor_activo, cuadro_ind, cuadro_est = snap_tableros
        else:
            scanner_df = IntradayScanner.generar_ranking_actividad(datos_mtf_visibles)
            # Si el motor ya evaluó exactamente estas velas con esta misma configuración, se usa su Cuadro.
            reuso_motor = None
            if not modo_replay:
                try:
                    reuso_motor = cuadros_motor_si_coinciden(
                        sync_meta.get("motor_datos_id"),
                        firma_params_eval,
                        {
                            k: st.session_state[k]
                            for k in retro_background.CLAVES_ESTADO_EVALUADOR
                            if k in st.session_state
                        },
                    )
                except Exception:
                    reuso_motor = None
            if reuso_motor is not None:
                advisor_activo, cuadro_ind, cuadro_est = reuso_motor
            elif (
                precalculo_replay is not None
                and precalculo_replay.get("clave_eval") == cache_key_tableros
            ):
                advisor_activo, cuadro_ind, cuadro_est = precalculo_replay["evaluacion"]
            else:
                advisor_activo, cuadro_ind, cuadro_est = MarketDataService.construir_advisor_y_tableros(
                    params=params,
                    datos_mtf=datos_mtf,
                )
            st.session_state["_tableros_eval_cache"] = (
                cache_key_tableros,
                scanner_df,
                advisor_activo,
                cuadro_ind,
                cuadro_est,
            )

        st.session_state["ultimo_datos_mtf"] = datos_mtf
        st.session_state["ultimo_cuadro_ind"] = cuadro_ind

        motor_por_tk_marco_fict = None
        if modo_replay:
            motor_por_tk_marco = None
            pos_fict_abiertas = [
                p
                for p in posiciones_todas
                if str(p.get("estado", "")).upper() == "ABIERTA"
                and bool(p.get("ficticia", False))
            ]
            if pos_fict_abiertas:
                pares_fict_sig = tuple(
                    sorted(
                        {
                            (
                                str(p.get("ticker", "")).strip().upper(),
                                str(p.get("marco", "5m") or "5m").strip(),
                                str(
                                    (p.get("condiciones_cierre") or {}).get("marco_eval", "")
                                    if isinstance(p.get("condiciones_cierre"), dict)
                                    and (p.get("condiciones_cierre") or {}).get("activa")
                                    else ""
                                ).strip(),
                            )
                            for p in pos_fict_abiertas
                        }
                    )
                )
                cache_key_motor_fict = (cache_key_tableros, "fict", pares_fict_sig)
                snap_motor_fict = st.session_state.get("_motor_pos_fict_eval_cache")
                if (
                    isinstance(snap_motor_fict, tuple)
                    and len(snap_motor_fict) == 2
                    and snap_motor_fict[0] == cache_key_motor_fict
                ):
                    motor_por_tk_marco_fict = snap_motor_fict[1]
                else:
                    motor_por_tk_marco_fict = MarketDataService.evaluar_motor_para_posiciones(
                        advisor=advisor_activo,
                        posiciones=pos_fict_abiertas,
                        datos_mtf_raw=datos_mtf,
                        cuadro_est_activo=cuadro_est,
                        marco_activo=marco_activo,
                    )
                    st.session_state["_motor_pos_fict_eval_cache"] = (
                        cache_key_motor_fict,
                        motor_por_tk_marco_fict,
                    )
        else:
            pares_pos_sig = tuple(
                sorted(
                    {
                        (
                            str(p.get("ticker", "")).strip().upper(),
                            str(p.get("marco", "5m") or "5m").strip(),
                            str(
                                (p.get("condiciones_cierre") or {}).get("marco_eval", "")
                                if isinstance(p.get("condiciones_cierre"), dict)
                                and (p.get("condiciones_cierre") or {}).get("activa")
                                else ""
                            ).strip(),
                        )
                        for p in posiciones_todas
                        if str(p.get("estado", "")).upper() == "ABIERTA"
                    }
                )
            )
            cache_key_motor_pos = (cache_key_tableros, pares_pos_sig)
            snap_motor_pos = st.session_state.get("_motor_pos_eval_cache")
            if (
                isinstance(snap_motor_pos, tuple)
                and len(snap_motor_pos) == 2
                and snap_motor_pos[0] == cache_key_motor_pos
            ):
                motor_por_tk_marco = snap_motor_pos[1]
            else:
                motor_por_tk_marco = MarketDataService.evaluar_motor_para_posiciones(
                    advisor=advisor_activo,
                    posiciones=posiciones_todas,
                    datos_mtf_raw=datos_mtf_raw,
                    cuadro_est_activo=cuadro_est,
                    marco_activo=marco_activo,
                )
                st.session_state["_motor_pos_eval_cache"] = (
                    cache_key_motor_pos,
                    motor_por_tk_marco,
                )
        kwargs_eval_pos: dict = {
            "cuadro_est": (None if modo_replay else cuadro_est),
            "motor_por_tk_marco": motor_por_tk_marco,
            "tickers_radar": tickers_visibles,
        }
        if modo_replay:
            kwargs_eval_pos["datos_mtf_ficticias"] = datos_mtf
            kwargs_eval_pos["cuadro_est_ficticias"] = cuadro_est
            kwargs_eval_pos["motor_por_tk_marco_ficticias"] = motor_por_tk_marco_fict
        evaluaciones_pos = PositionManager.evaluar_posiciones_abiertas(
            posiciones_todas,
            datos_mtf_raw,
            **kwargs_eval_pos,
        )
        posiciones_cerradas = [
            p for p in posiciones_todas if str(p.get("estado", "")).upper() == "CERRADA"
        ]
        resumen_portafolio = PositionManager.resumir_portafolio(
            evaluaciones_pos,
            posiciones_cerradas,
            capital_cuenta=float(params.get("capital", 25000.0)),
        )
        resumen_portafolio_kpi = PositionManager.resumir_portafolio(
            [
                ev
                for ev in evaluaciones_pos
                if bool(ev.get("ficticia", False)) == bool(replay_ficticias)
            ],
            [
                p
                for p in posiciones_cerradas
                if bool(p.get("ficticia", False)) == bool(replay_ficticias)
            ],
            capital_cuenta=float(params.get("capital", 25000.0)),
        )
        limite_diario = PositionManager.evaluar_limite_perdida_diaria(
            evaluaciones_pos,
            posiciones_cerradas,
            capital_cuenta=float(params.get("capital", 25000.0)),
            activo=bool(
                params.get("gestion_riesgo_activa", True)
                and params.get("limite_perdida_diaria_activo", False)
            ),
            tipo_limite=str(params.get("limite_perdida_diaria_tipo", "%")),
            valor_limite=float(params.get("limite_perdida_diaria_valor", 2.0)),
            max_perdidas_seguidas=int(params.get("limite_perdidas_seguidas", 0)),
            max_operaciones_dia=int(params.get("limite_operaciones_dia", 0) or 0),
            pausa_perdidas_seguidas=int(params.get("pausa_perdidas_seguidas", 0) or 0),
            pausa_minutos=int(params.get("pausa_minutos", 30) or 30),
            incluir_flotante=bool(params.get("limite_perdida_incluir_flotante", True)),
        )

        slot_alerta_limite_diario = st.empty()
        if not modo_replay and limite_diario.get("alcanzado"):
            mot_lim = " · ".join(limite_diario.get("motivos") or []).replace("$", "\\$")
            slot_alerta_limite_diario.error(
                f"🛑 **Límite diario alcanzado:** {mot_lim}. "
                "Las nuevas entradas requieren confirmación explícita en **6️⃣ Posiciones y Diario**."
            )
        elif not modo_replay and limite_diario.get("alerta_preventiva"):
            slot_alerta_limite_diario.warning(
                f"⚠️ **Cerca del límite diario de pérdida ({limite_diario['pct_consumido']:.0f}% consumido):** "
                f"llevas **-\\${limite_diario['perdida_hoy_usd']:,.2f}** hoy · "
                f"margen restante: **\\${limite_diario['restante_usd']:,.2f}**."
            )
        else:
            slot_alerta_limite_diario.empty()

        slot_alerta_posiciones = st.empty()
        evs_alerta_banner = (
            [ev for ev in evaluaciones_pos if bool(ev.get("ficticia", False))]
            if (modo_replay and replay_ficticias)
            else ([] if modo_replay else evaluaciones_pos)
        )
        if evs_alerta_banner:
            resumenes_al = []
            for ev in evs_alerta_banner:
                crit = ev.get("evento_critico")
                pref_f = "🧪 [Ficticia] " if ev.get("ficticia") else ""
                if crit == "SL_TOCADO":
                    reb = " (rebotó después)" if ev.get("reboto_tras_sl") else ""
                    resumenes_al.append(
                        f"{pref_f}**{ev['ticker']} ({ev['direccion']})** cruzó tu **SL (\\${float(ev.get('sl') or 0):,.2f})** "
                        f"en **{ev.get('sl_tocado_etq')}**{reb}"
                    )
                elif crit == "TP_TOCADO":
                    ret = " (retrocedió después)" if ev.get("retrocedio_tras_tp") else ""
                    resumenes_al.append(
                        f"{pref_f}**{ev['ticker']} ({ev['direccion']})** alcanzó tu **TP (\\${float(ev.get('tp') or 0):,.2f})** "
                        f"en **{ev.get('tp_tocado_etq')}**{ret}"
                    )
                elif crit == "SL_Y_TP_MISMA_VELA":
                    resumenes_al.append(
                        f"{pref_f}**{ev['ticker']} ({ev['direccion']})** cruzó **SL y TP** en la misma vela (**{ev.get('sl_tocado_etq')}**)"
                    )
                elif crit == "CONDICION_CIERRE":
                    mot_c = " · ".join(ev.get("condicion_motivos") or []) or ev.get("condicion_resumen", "")
                    m_cond_al = ev.get("condicion_marco") or ev.get("marco", marco_activo)
                    resumenes_al.append(
                        f"⚡ {pref_f}**{ev['ticker']} ({ev['direccion']})** cumplió tu condición de salida ({m_cond_al}): {mot_c}"
                    )
            if resumenes_al:
                encabezado_al = (
                    "🧪 **Alerta en posición ficticia (Replay):** "
                    if (modo_replay and replay_ficticias)
                    else "🚨 **Alerta de posición abierta:** "
                )
                slot_alerta_posiciones.error(
                    encabezado_al
                    + " · ".join(resumenes_al)
                    + ". Ve a la pestaña **6️⃣ Posiciones y Diario** para confirmar cierre o mantener abierta."
                )
            else:
                slot_alerta_posiciones.empty()
        else:
            slot_alerta_posiciones.empty()

        if cuadro_est.empty:
            st.warning(
                "No hay suficientes velas para evaluar los activos seleccionados en este marco temporal."
            )
            return

        favoritos_grabacion = list(
            dict.fromkeys(
                str(t).strip().upper()
                for t in st.session_state.get(
                    "multiselect_favoritos_ejecucion",
                    st.session_state.get(
                        "favoritos_ejecucion",
                        params.get("favoritos_ejecucion", []),
                    ),
                )
                if str(t).strip()
            )
        )
        tickers_perm_vivo = SignalHistoryManager.resolver_tickers_permitidos_grabacion(
            params.get("grabar_vivo_alcance", "Todos los activos"),
            tickers_especificos=params.get("grabar_vivo_tickers", []),
            favoritos=favoritos_grabacion,
        )
        # Motor en segundo plano (motor.py): la interfaz le deja su configuración vigente y,
        # mientras esté activo, le cede la grabación en vivo y el envío ntfy de señales.
        motor_vivo = self._sincronizar_motor_segundo_plano(
            params,
            tickers_perm_vivo,
            guardar_foto=not modo_replay,
            firma_eval=firma_params_eval,
            extra_tickers=tickers_pos_abiertas,
        )
        tickers_perm_retro = SignalHistoryManager.resolver_tickers_permitidos_grabacion(
            params.get("grabar_retro_alcance", "Todos los activos"),
            tickers_especificos=params.get("grabar_retro_tickers", []),
            favoritos=favoritos_grabacion,
        )

        ejecutar_grabacion_vivo_y_retro(
            params=params,
            marco_activo=marco_activo,
            modo_replay=modo_replay,
            motor_vivo=motor_vivo,
            grabar_activo=grabar_activo,
            grabar_retro_activo=grabar_retro_activo,
            replay_ts_iso=replay_ts_iso,
            instantes_raw=instantes_raw,
            datos_mtf_raw=datos_mtf_raw,
            datos_mtf=datos_mtf,
            cuadro_ind=cuadro_ind,
            cuadro_est=cuadro_est,
            favoritos_grabacion=favoritos_grabacion,
            tickers_perm_vivo=tickers_perm_vivo,
            tickers_perm_retro=tickers_perm_retro,
        )

        if not modo_replay:
            self._procesar_notificaciones(
                params=params,
                marco_activo=marco_activo,
                datos_mtf=datos_mtf,
                cuadro_ind=cuadro_ind,
                cuadro_est=cuadro_est,
                evaluaciones_pos=evaluaciones_pos,
                motor_vivo=motor_vivo,
                firma_eval=firma_params_eval,
            )

        self._render_kpis(
            params=params,
            marco_activo=marco_activo,
            cuadro_est=cuadro_est,
            scanner_df=scanner_df,
            resumen_portafolio=resumen_portafolio_kpi,
            datos_mtf=datos_mtf,
        )

        # La Prob. Éxito se busca por 3 criterios: +R, método de cálculo de 1R y Ajustes Avanzados.
        cfg_r_tablero = resolver_config_r_calibracion(params)
        firma_r_tablero = cfg_r_tablero["firma"]
        firma_ajustes_tab = str(
            SignalHistoryManager.construir_snapshot_config(params, marco=marco_activo)[1] or ""
        ).strip()
        clave_modelo_tab = (str(marco_activo), firma_r_tablero, firma_ajustes_tab)
        modelos_map_ss = st.session_state.get("_modelos_calibracion_por_firma")
        cal_cache_ss = st.session_state.get("_modelo_calibracion_activo")
        modelo_calibracion = None
        if (
            isinstance(modelos_map_ss, dict)
            and isinstance(modelos_map_ss.get(clave_modelo_tab), dict)
            and modelos_map_ss[clave_modelo_tab].get("suficiente")
        ):
            modelo_calibracion = modelos_map_ss[clave_modelo_tab]
        elif (
            isinstance(cal_cache_ss, dict)
            and cal_cache_ss.get("marco") == marco_activo
            and cal_cache_ss.get("firma_r") == firma_r_tablero
            and cal_cache_ss.get("firma_av") == firma_ajustes_tab
            and isinstance(cal_cache_ss.get("modelo"), dict)
            and cal_cache_ss["modelo"].get("suficiente")
        ):
            modelo_calibracion = cal_cache_ss["modelo"]
        else:
            velas_map_ss = st.session_state.get("_cal_velas_por_firma")
            df_velas_tab = (
                velas_map_ss.get(clave_modelo_tab)
                if isinstance(velas_map_ss, dict)
                else None
            )
            usar_velas_tab = str(
                st.session_state.get(
                    "calibracion_fuente_sel",
                    "Historial grabado + velas actuales (recomendado)",
                )
            ).startswith("Historial grabado + velas")
            df_hist_cal = SignalHistoryManager.cargar_historial()
            if not df_hist_cal.empty or (
                usar_velas_tab and isinstance(df_velas_tab, pd.DataFrame) and not df_velas_tab.empty
            ):
                n_vel_tab = (
                    int(len(df_velas_tab))
                    if (usar_velas_tab and isinstance(df_velas_tab, pd.DataFrame))
                    else 0
                )
                hist_cal_sig = (
                    str(marco_activo),
                    firma_r_tablero,
                    firma_ajustes_tab,
                    int(len(df_hist_cal)),
                    str(df_hist_cal["id"].iloc[-1]) if (not df_hist_cal.empty and "id" in df_hist_cal.columns) else "",
                    n_vel_tab,
                    5,
                    bool(params.get("prob_ajuste_factores", True)),
                )
                snap_cal_hist = st.session_state.get("_modelo_cal_hist_tablero_cache")
                if (
                    isinstance(snap_cal_hist, tuple)
                    and len(snap_cal_hist) == 2
                    and snap_cal_hist[0] == hist_cal_sig
                ):
                    m_hist = snap_cal_hist[1]
                else:
                    partes_tab: list[pd.DataFrame] = []
                    if not df_hist_cal.empty:
                        df_hist_r_tab = SignalHistoryManager.evaluar_historial_para_objetivo_r(
                            df_hist_cal,
                            datos_mtf_raw,
                            objetivo_r=cfg_r_tablero["objetivo_r"],
                            sl_cfg=cfg_r_tablero["sl_cfg"],
                            params_ajustes=params,
                        )
                        partes_tab.append(df_hist_r_tab)
                    if n_vel_tab > 0:
                        partes_tab.append(df_velas_tab)
                    df_comb_tab = pd.concat(partes_tab, ignore_index=True) if partes_tab else pd.DataFrame()
                    m_hist = CalibradorProbabilidad.entrenar_desde_df(
                        df_comb_tab,
                        marco=marco_activo,
                        fuente="Historial + Velas" if n_vel_tab > 0 else "Historial grabado",
                        objetivo_r=cfg_r_tablero["objetivo_r"],
                        metodo_sl=cfg_r_tablero["metodo_sl"],
                        por_activo=True,
                        ajuste_factores=bool(params.get("prob_ajuste_factores", True)),
                    )
                    st.session_state["_modelo_cal_hist_tablero_cache"] = (hist_cal_sig, m_hist)
                if m_hist.get("suficiente") or int(m_hist.get("n_total", 0) or 0) > 0:
                    modelo_calibracion = m_hist

        etiquetas_tabs = [
            "1️⃣ Radar y Decisión",
            "2️⃣ Portafolio",
            "3️⃣ Volumen e Indicadores",
            "4️⃣ Gráfico y Estructura",
            "5️⃣ Señales y Calibración",
            "6️⃣ Posiciones y Diario",
        ]
        # Pestaña inicial desde la URL (?tab=N), que el script de memoria mantiene al día al cambiar de pestaña:
        # así, al recargar (F5), la app abre directamente la última pestaña sin pasar por la 1.
        tab_default = None
        try:
            raw_tab = st.query_params.get("tab")
            if isinstance(raw_tab, list):
                raw_tab = raw_tab[0] if raw_tab else None
            idx_tab = int(str(raw_tab).strip()) if raw_tab is not None else 0
            if 1 <= idx_tab <= len(etiquetas_tabs):
                tab_default = etiquetas_tabs[idx_tab - 1]
        except (TypeError, ValueError):
            tab_default = None
        try:
            tab1, tab_port, tab2, tab3, tab4, tab5 = st.tabs(etiquetas_tabs, default=tab_default)
        except TypeError:
            tab1, tab_port, tab2, tab3, tab4, tab5 = st.tabs(etiquetas_tabs)
        self._inyectar_memoria_tab_principal()

        favoritos_premarket = list(
            dict.fromkeys(
                str(t).strip().upper()
                for t in st.session_state.get(
                    "multiselect_favoritos_ejecucion",
                    st.session_state.get(
                        "favoritos_ejecucion",
                        params.get("favoritos_ejecucion", []),
                    ),
                )
                if str(t).strip()
            )
        )

        def _render_premarket_tab1() -> None:
            self.tab_escaner_velas.render_escaner_premarket(
                tickers_radar=tickers_visibles,
                tickers_favoritos=favoritos_premarket,
                modo_replay=modo_replay,
                replay_ts_iso=replay_ts_iso,
                horario_extendido=bool(params.get("horario_extendido", False)),
            )

        # El escáner Pre-Market va arriba solo en pre-market (04:00–09:29 NY, lunes a viernes);
        # el resto del día va al final, para que lo primero sea el cuadro de decisión.
        _ahora_ny_t1 = datetime.now(ZoneInfo("America/New_York"))
        premarket_arriba = (not modo_replay) and _ahora_ny_t1.weekday() < 5 and (
            dt_time(4, 0) <= _ahora_ny_t1.time() < dt_time(9, 30)
        )

        with tab1:
            if premarket_arriba:
                _render_premarket_tab1()
            self.tab_decision.render(
                params=params,
                datos_mtf=datos_mtf,
                cuadro_ind=cuadro_ind,
                cuadro_est=cuadro_est,
                posiciones_abiertas=evaluaciones_pos,
                datos_mtf_raw=datos_mtf_raw,
                modelo_calibracion=modelo_calibracion,
                limite_diario=limite_diario,
            )
            if not premarket_arriba:
                _render_premarket_tab1()

        with tab_port:
            self.tab_portafolio.render(
                params=params,
                datos_mtf=datos_mtf,
                cuadro_est=cuadro_est,
                advisor_activo=advisor_activo,
                cache_key_tableros=cache_key_tableros,
                tickers_radar=tickers_visibles,
                modo_replay=modo_replay,
            )

        with tab2:
            self.tab_escaner_velas.render_escaner_y_diagnostico(
                scanner_df=scanner_df,
                cuadro_ind=cuadro_ind,
                tickers_radar=tickers_visibles,
                params=params,
            )

        with tab3:
            self.tab_escaner_velas.render_grafico_velas(
                datos_mtf=datos_mtf_visibles,
                marco_activo=marco_activo,
                es_swing=es_swing,
                posiciones_abiertas=evaluaciones_pos,
                cuadro_est=cuadro_est,
                params=params,
                modelo_calibracion=modelo_calibracion,
                advisor=advisor_activo,
            )

        with tab4:
            self.tab_historial.render(
                datos_mtf=datos_mtf_raw,
                grabar_activo=grabar_activo,
                grabar_retro_activo=grabar_retro_activo,
                marco_activo=marco_activo,
                advisor_activo=advisor_activo,
                params=params,
            )

        with tab5:
            self.tab_posiciones.render(
                params=params,
                datos_mtf_raw=datos_mtf_raw,
                cuadro_est=cuadro_est,
                evaluaciones_abiertas=evaluaciones_pos,
                posiciones_cerradas=posiciones_cerradas,
                resumen_portafolio=resumen_portafolio,
                modo_replay=modo_replay,
                motor_por_tk_marco=(
                    motor_por_tk_marco_fict if (modo_replay and replay_ficticias) else motor_por_tk_marco
                ),
                advisor_activo=advisor_activo,
                limite_diario=limite_diario,
                datos_mtf=datos_mtf,
                replay_ts_iso=replay_ts_iso,
            )

        # Replay: preparar en segundo plano la vela siguiente y la anterior para que ⏭/⏮ sean rápidos.
        if modo_replay and replay_ts_iso:
            self._programar_precalculo_replay(
                instantes_raw=instantes_raw,
                replay_ts_iso=str(replay_ts_iso),
                sig_raw=sig_raw,
                marco_activo=marco_activo,
                datos_mtf_raw=datos_mtf_raw,
                cache_key_tableros=cache_key_tableros,
                params_eval=params,
                firma_eval_en_instante=_firma_eval_en_instante,
            )

        if not modo_replay and params.get("ntfy_activo", True) and params.get("browser_notif_senales", False):
            # Sin sonido en la primera carga: tras un F5 serían avisos que quizá ya sonaron.
            sonido_hist = bool(st.session_state.get("_notif_primera_carga_hecha", False))
            BrowserNotifier.recuperar_perdidos(
                historial_notificaciones.recientes(SEGUNDOS_RECIENTES),
                sonido=sonido_hist,
            )
            if st.session_state.get("_notif_espejo_movil"):
                # Todas las llegadas desde la última vez (no solo las 20 últimas): en una ráfaga no se pierde ninguna.
                desde_espejo = st.session_state.get(ESPEJO_DESDE_KEY)
                BrowserNotifier.espejar_movil(
                    historial_notificaciones.listar(20)
                    if desde_espejo is None
                    else historial_notificaciones.listar_desde(int(desde_espejo)),
                    sonido=sonido_hist,
                )
            else:
                st.session_state.pop(ESPEJO_DESDE_KEY, None)
            st.session_state["_notif_primera_carga_hecha"] = True
        else:
            st.session_state.pop(ESPEJO_DESDE_KEY, None)
        slot_browser_notif = st.empty()
        BrowserNotifier.render_pendientes(
            habilitado_en_ui=bool(
                not modo_replay
                and (
                    (params.get("ntfy_activo", True) and params.get("browser_notif_senales", False))
                    or (params.get("ntfy_alertas_precio", True) and params.get("browser_notif_alertas", False))
                )
            ),
            contenedor=slot_browser_notif,
        )


    def run(self):
        params = self.sidebar.render()
        render_panel_notificaciones()
        inyectar_css_replay(bool(params.get("modo_replay", False)))
        st.title("🤖 Warren Strategy")
        inyectar_bloqueo_orden_cabeceras()

        if not params["tickers"]:
            st.warning(
                "⚠️ Selecciona al menos un activo en la barra lateral para iniciar el análisis."
            )
            st.stop()

        slot_barra_estado = st.container()

        @st.fragment
        def panel_en_vivo():
            if st.session_state.pop("_historial_requiere_rerun_app", False):
                try:
                    st.rerun(scope="app")
                except TypeError:
                    st.rerun()
            self._render_contenido_datos(params)

        panel_en_vivo()

        auto_watch = bool(
            params.get("auto_refresh", True) and not params.get("modo_replay", False)
        )
        intervalo_reloj = 5 if auto_watch else None

        @st.fragment(run_every=intervalo_reloj)
        def barra_sincronizacion():
            # Ajustes guardados desde la app React: recargar para que la barra lateral los muestre.
            from ui.sidebar_presets import cambio_externo_sin_aplicar

            if cambio_externo_sin_aplicar() and not st.session_state.get("_recarga_cfg_externa_pedida"):
                st.session_state["_recarga_cfg_externa_pedida"] = True
                try:
                    st.rerun(scope="app")
                except TypeError:
                    st.rerun()
            st.session_state.pop("_recarga_cfg_externa_pedida", None)
            # Con el motor enviando al móvil: si registró un aviso que este navegador aún no repitió,
            # refrescar para mostrarlo casi a la vez que llega al móvil.
            desde_espejo = st.session_state.get(ESPEJO_DESDE_KEY)
            ultimo_espejo = (
                historial_notificaciones.ultimo_id()
                if st.session_state.get("_notif_espejo_movil") and desde_espejo is not None
                else 0
            )
            # Una sola recarga por aviso nuevo, aunque esa recarga no llegue a mostrarlo.
            if ultimo_espejo > int(desde_espejo or 0) and st.session_state.get("_espejo_recarga_id") != ultimo_espejo:
                st.session_state["_espejo_recarga_id"] = ultimo_espejo
                try:
                    st.rerun(scope="app")
                except TypeError:
                    st.rerun()
            # El contador de «Notificaciones» se dibuja al empezar la recarga: si el motor siguió
            # registrando avisos mientras tanto (los envía uno tras otro), refrescar para contarlos.
            visto_panel = st.session_state.get("_notif_panel_ultimo_id")
            if visto_panel is not None:
                ultimo_hist = ultimo_espejo or historial_notificaciones.ultimo_id()
                if ultimo_hist > int(visto_panel) and st.session_state.get("_panel_recarga_id") != ultimo_hist:
                    st.session_state["_panel_recarga_id"] = ultimo_hist
                    try:
                        st.rerun(scope="app")
                    except TypeError:
                        st.rerun()
            estado = st.session_state.get("_sync_estado_ui")
            if not isinstance(estado, dict):
                return

            ahora_epoch = time.time()
            intervalo_seg = int(estado.get("intervalo_seg", 300))
            buffer_seg = int(estado.get("buffer_seg", 15))
            slot_cargado = int(estado.get("slot_sync", 0))
            prox_reint_ts = estado.get("proximo_reintento_ts")

            if auto_watch:
                # Descarga de la vela nueva en segundo plano terminada: refrescar con datos nuevos
                clave_fondo = st.session_state.get("_descarga_fondo_clave")
                if clave_fondo is not None and estado_descarga_intradia_fondo(clave_fondo) != "en_curso":
                    try:
                        st.rerun(scope="app")
                    except TypeError:
                        st.rerun()
                slot_ahora = calcular_slot_sincronizacion(
                    ahora_epoch, intervalo_seg=intervalo_seg, buffer_seg=buffer_seg
                )
                if slot_ahora != slot_cargado:
                    try:
                        st.rerun(scope="app")
                    except TypeError:
                        st.rerun()
                if prox_reint_ts is not None and ahora_epoch >= float(prox_reint_ts):
                    st.session_state["_sync_forzar_reintento"] = True
                    try:
                        st.rerun(scope="app")
                    except TypeError:
                        st.rerun()

            st.caption(self._formatear_barra_estado(estado, ahora_epoch))

        with slot_barra_estado:
            barra_sincronizacion()

        # La ejecución completa terminó sin st.rerun(): el aviso de Chunckies ya quedó visible.
        # Si una ejecución se interrumpe con st.rerun(), el aviso se conserva y se vuelve a mostrar.
        st.session_state.pop("_preset_feedback_ultimo_ciclo", None)


    @classmethod
    def _inyectar_memoria_tab_principal(cls) -> None:
        inyectar_memoria_tab_principal()


if __name__ == "__main__":
    from nucleo import calendario_resultados as _calendario_resultados

    _calendario_resultados.habilitar_descarga()
    app = IntradayDashboardApp()
    app.run()
