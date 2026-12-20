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
        "nucleo.motor_estado",
        "nucleo.cola_trabajos",
        "ui.alcances_avisos",
        "ui.movimientos_fuertes",
        "ui.historial_notificaciones",
        "ui.market_service",
        "nucleo.ciclo_vivo",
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
            from ui.table_controls import inyectar_bloqueo_orden_cabeceras
            break
        except KeyError:
            if _intento_imp == 1:
                raise
            importlib.invalidate_caches()


class IntradayDashboardApp:
    """Orquestador principal de la interfaz web Streamlit para Day Trading y Swing Trading."""

    MARCOS_SWING = {"4h", "1D", "1W"}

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
        st.markdown(
            """
            <style>
            [data-testid="stDeployButton"],
            .stDeployButton,
            [data-testid="stToolbarActionButton"],
            [data-testid="stMainMenu"] {
                display: none !important;
                visibility: hidden !important;
            }
            /* Mostrar todas las etiquetas de Activos en Radar sin recorte de 4.5 filas */
            .st-key-radar_tickers_multiselect [data-testid="stMultiSelect"] :has(> [data-testid="stMultiSelectTagsContainer"]),
            .st-key-radar_tickers_multiselect [data-testid="stMultiSelectTagsContainer"],
            .st-key-radar_tickers_multiselect [data-baseweb="select"] > div {
                max-height: none !important;
                overflow-y: visible !important;
            }
            /* Campos de entrada libre de tickers: sin flecha desplegable ni popup "No results" */
            .st-key-pos_diario_filtro_tickers [data-baseweb="select"] svg[title="open"],
            .st-key-tc_flt_val_cat_hist_senales_ticker [data-baseweb="select"] svg[title="open"],
            .st-key-tc_flt_val_cat_hist_senales_Ticker [data-baseweb="select"] svg[title="open"],
            .st-key-tc_flt_val_cat_pos_abiertas_Ticker [data-baseweb="select"] svg[title="open"],
            .st-key-tc_flt_val_cat_pos_abiertas_ticker [data-baseweb="select"] svg[title="open"],
            .st-key-tc_flt_val_cat_premarket_scan_Ticker [data-baseweb="select"] svg[title="open"],
            .st-key-tc_flt_val_cat_premarket_scan_ticker [data-baseweb="select"] svg[title="open"] {
                display: none !important;
            }
            body:has(
                .st-key-pos_diario_filtro_tickers:focus-within,
                .st-key-pos_diario_filtro_tickers [aria-expanded="true"],
                .st-key-tc_flt_val_cat_hist_senales_ticker:focus-within,
                .st-key-tc_flt_val_cat_hist_senales_ticker [aria-expanded="true"],
                .st-key-tc_flt_val_cat_hist_senales_Ticker:focus-within,
                .st-key-tc_flt_val_cat_hist_senales_Ticker [aria-expanded="true"],
                .st-key-tc_flt_val_cat_pos_abiertas_Ticker:focus-within,
                .st-key-tc_flt_val_cat_pos_abiertas_Ticker [aria-expanded="true"],
                .st-key-tc_flt_val_cat_pos_abiertas_ticker:focus-within,
                .st-key-tc_flt_val_cat_pos_abiertas_ticker [aria-expanded="true"],
                .st-key-tc_flt_val_cat_premarket_scan_Ticker:focus-within,
                .st-key-tc_flt_val_cat_premarket_scan_Ticker [aria-expanded="true"],
                .st-key-tc_flt_val_cat_premarket_scan_ticker:focus-within,
                .st-key-tc_flt_val_cat_premarket_scan_ticker [aria-expanded="true"]
            ) div[data-baseweb="popover"]:has([data-testid="stSelectboxVirtualDropdownEmpty"]) {
                display: none !important;
            }
            </style>
            """,
            unsafe_allow_html=True,
        )
        IntradayStateManager.inicializar()
        self.sidebar = IntradaySidebarView()
        self.tab_decision = TabDecisionView()
        self.tab_escaner_velas = TabEscanerVelasView()
        self.tab_historial = TabHistorialView()
        self.tab_posiciones = TabPosicionesView()
        self.tab_portafolio = TabPortafolioView()

    @classmethod
    def _estilo_de_marco(cls, marco: str) -> str:
        return "Swing Trading" if str(marco) in cls.MARCOS_SWING else "Day Trading"

    @staticmethod
    def _resolver_tema_ntfy(params: dict) -> str:
        tema_secret = ""
        try:
            tema_secret = str(st.secrets.get("NTFY_TOPIC", ""))
        except Exception:
            tema_secret = ""
        return str(params.get("ntfy_tema") or tema_secret).strip()

    def _sincronizar_motor_segundo_plano(
        self,
        params: dict,
        tickers_perm_vivo,
        guardar_foto: bool = True,
        firma_eval: str | None = None,
        extra_tickers=None,
    ) -> bool:
        """Guarda la configuración para motor.py y devuelve si el motor está corriendo."""
        try:
            if guardar_foto:
                favoritos_ntfy = list(
                    dict.fromkeys(
                        str(t).strip().upper()
                        for t in st.session_state.get(
                            "multiselect_favoritos_ejecucion",
                            st.session_state.get("favoritos_ejecucion", []),
                        )
                        if str(t).strip()
                    )
                )
                suprimidas = st.session_state.get("_senales_suprimidas")
                motor_estado.guardar_foto_config(
                    {
                        "params": {
                            k: v for k, v in params.items()
                            if k not in ("forzar_recarga",) and not callable(v)
                        },
                        "estado_ui": {
                            k: st.session_state[k]
                            for k in retro_background.CLAVES_ESTADO_EVALUADOR
                            if k in st.session_state
                        },
                        "tickers_permitidos_vivo": (
                            None if tickers_perm_vivo is None else sorted(tickers_perm_vivo)
                        ),
                        "claves_suprimidas": (
                            set(suprimidas) if isinstance(suprimidas, (set, list, tuple, dict)) else None
                        ),
                        "ntfy_tema": self._resolver_tema_ntfy(params),
                        "favoritos_ntfy": favoritos_ntfy,
                        # Para que el motor descargue lo mismo y su Cuadro sea reutilizable aquí
                        "firma_eval": firma_eval,
                        "extra_tickers": [str(t).strip().upper() for t in (extra_tickers or []) if str(t).strip()],
                        # Alertas de precio: el motor no dispara las pausadas ni la que se está editando
                        "alertas_pausadas_ids": [str(a) for a in st.session_state.get("alertas_pausadas_ids", [])],
                        "alerta_editando_id": st.session_state.get("alerta_editando_id"),
                    }
                )
            salud = motor_estado.salud_motor()
        except Exception:
            salud = {"activo": False, "sano": False, "motivo": ""}
        # Solo se le cede la grabación y el ntfy de señales si el motor está encendido Y funciona.
        activo = bool(salud.get("sano"))
        # Siempre se reserva el hueco en el sidebar (vacío si el motor no corre): el auto-refresco
        # (fragmento) no puede escribir en el sidebar en un sitio que la última ejecución completa
        # no ocupó, p. ej. si el motor arrancó después de cargar la página.
        hueco_motor = st.sidebar.empty()
        if activo:
            hueco_motor.caption(
                "🛰️ **Motor en segundo plano activo:** él graba las señales en vivo y envía las "
                "notificaciones ntfy de señales y posiciones, aunque cierres esta ventana."
            )
        elif salud.get("activo"):
            hueco_motor.warning(
                f"⚠️ **El motor está encendido pero {salud.get('motivo') or 'no funciona bien'}.** "
                "Mientras tanto esta ventana graba las señales y envía los avisos. Revisa `.motor/motor.log`."
            )
        return activo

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
        ntfy_activo = bool(params.get("ntfy_activo", True))
        ntfy_alertas_precio = bool(params.get("ntfy_alertas_precio", True))
        st.session_state["_notif_espejo_movil"] = False
        if not ntfy_activo and not ntfy_alertas_precio:
            return

        tema_secret = ""
        try:
            tema_secret = str(st.secrets.get("NTFY_TOPIC", ""))
        except Exception:
            tema_secret = ""
        tema_ntfy = str(params.get("ntfy_tema") or tema_secret).strip()
        ntfy_alcance = str(params.get("ntfy_alcance", "General"))
        ntfy_tipo_senal = str(params.get("ntfy_tipo_senal", "Ambas"))
        ntfy_tickers_esp = params.get("ntfy_tickers_especificos", [])
        ntfy_reglas_tickers = params.get("ntfy_reglas_tickers", {})
        favoritos_actuales = list(
            dict.fromkeys(
                str(t).strip().upper()
                for t in st.session_state.get(
                    "multiselect_favoritos_ejecucion",
                    st.session_state.get("favoritos_ejecucion", []),
                )
                if str(t).strip()
            )
        )

        # Con el motor enviando al móvil, el navegador no decide por su cuenta: repite lo que llegó al móvil
        # (BrowserNotifier.espejar_movil), así los dos canales reciben los mismos avisos.
        espejo_movil = bool(motor_vivo and params.get("ntfy_movil_senales", True) and tema_ntfy)
        st.session_state["_notif_espejo_movil"] = bool(
            espejo_movil and ntfy_activo and params.get("browser_notif_senales", False)
        )

        # Al móvil envía la interfaz solo si el motor no está; entonces usa el registro que comparte con él.
        # Al salir de ese modo se olvida la copia en memoria, para releer lo que el motor vaya enviando.
        posiciones_al_movil = bool(params.get("ntfy_movil_senales", True)) and not motor_vivo
        if not posiciones_al_movil:
            st.session_state.pop("ntfy_posiciones_movil", None)

        notificador = NtfyNotifier(
            **(
                {"ruta_historial_posiciones": str(motor_estado.ruta_historial_posiciones_movil())}
                if posiciones_al_movil
                else {}
            ),
            tema=tema_ntfy,
            alcance=ntfy_alcance,
            favoritos=favoritos_actuales,
            tickers_especificos=ntfy_tickers_esp,
            tipo_senal=ntfy_tipo_senal,
            reglas_tickers=ntfy_reglas_tickers,
            alertar_senales=bool(params.get("ntfy_alertar_senales", True)),
            alcances_avisos=params,
            registrar_historial=True,
            alertar_desaceleracion=bool(
                params.get("ntfy_alertar_desaceleracion", True)
                and params.get("deteccion_desaceleracion_activa", True)
            ),
            alertar_posiciones=bool(
                params.get("ntfy_alertar_posiciones", True)
            ),
            aviso_divergencia=bool(
                params.get("ntfy_aviso_divergencia", False)
                and params.get("deteccion_divergencia_activa", True)
            ),
            modo_async=True,
            # Con el motor activo, él envía las señales por ntfy (la interfaz solo al navegador)
            ntfy_movil_senales=bool(params.get("ntfy_movil_senales", True)) and not motor_vivo,
            ntfy_movil_alertas=bool(params.get("ntfy_movil_alertas", True)),
            browser_senales=bool(params.get("browser_notif_senales", False)) and not espejo_movil,
            browser_sonido_senales=True,
            browser_alertas=bool(params.get("browser_notif_alertas", False)),
            browser_sonido_alertas=True,
        )

        if ntfy_alertas_precio:
            from nucleo.ciclo_vivo import motor_envia_alertas_precio

            alertas_disparadas_ahora = notificador.procesar_alertas_precio(
                marco=marco_activo,
                datos_mtf=datos_mtf,
                cuadro_ind=cuadro_ind,
                params_guardar=params,
                # Con el motor activo, él las dispara aunque esta ventana esté cerrada; aquí solo se
                # pasan a «disparadas» las que ya envió.
                solo_conciliar=bool(motor_vivo and motor_envia_alertas_precio(params, tema_ntfy)),
            )

            if alertas_disparadas_ahora > 0:
                try:
                    st.rerun(scope="app")
                except TypeError:
                    st.rerun()

        from nucleo.ciclo_vivo import marcos_vigilados as _marcos_vigilados

        if ntfy_activo:
            from sync_scheduler import es_mercado_abierto_ny

            mercado_abierto_ahora = es_mercado_abierto_ny(
                datetime.now(ZoneInfo("America/New_York")),
                incluir_extendido=bool(params.get("horario_extendido", False)),
            )
            # Fuera del horario que ves (regular o extendido) no se avisa de señales, desaceleraciones ni
            # movimientos: se evalúa y se anota en silencio, así al abrir no llegan avisos atrasados.
            notificador.silencioso = not mercado_abierto_ahora
            # Sin el motor solo se puede vigilar el marco que se está viendo (el único que se calcula aquí).
            if marco_activo in _marcos_vigilados(params):
                notificador.procesar_cuadro(
                    cuadro_est,
                    marco=marco_activo,
                    datos_mtf=datos_mtf,
                    firma_eval=firma_eval,
                    mercado_abierto=mercado_abierto_ahora,
                )
                # Resumen de señales vigentes: al cambiar ajustes, volver al marco, reactivar señales o abrir.
                notificador.enviar_resumen_si_toca(cuadro_est, marco_activo)
                # Avisos de la pestaña 4 (⚡ quiebre, 🔀 divergencia, 🐢 Impulso frenando) según sus casillas.
                try:
                    notificador.procesar_avisos_pestana3(
                        cuadro_est,
                        marco=marco_activo,
                        datos_mtf=datos_mtf,
                    )
                except Exception:
                    pass
            # ⚡ Subidas y caídas fuertes (con sus propios activos y marcos).
            try:
                from nucleo.ciclo_vivo import avisar_movimientos

                avisar_movimientos(notificador, params, datos_mtf)
            except Exception:
                pass
            notificador.silencioso = False
            # Al activar el navegador ya no se sueltan de golpe las señales vigentes: el móvil no las recibe.
            st.session_state.pop("_browser_notif_recien_activado", None)
            if evaluaciones_pos:
                notificador.procesar_posiciones_abiertas(
                    evaluaciones_pos,
                    marco=marco_activo,
                    estado_key=(
                        "ntfy_posiciones_movil" if posiciones_al_movil else "ntfy_posiciones_enviadas"
                    ),
                )
            if cierres_auto_pos:
                # Los cierres automáticos los hace esta ventana, no el motor: van al móvil desde aquí
                # (y el navegador los repite desde el historial, como el resto).
                if espejo_movil:
                    notificador.ntfy_movil_senales = True
                notificador.procesar_cierres_automaticos_posiciones(
                    cierres_auto_pos,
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
        veredictos_norm = (
            cuadro_est["Veredicto"].astype(str).str.strip().str.upper()
            if "Veredicto" in cuadro_est.columns
            else pd.Series(dtype=str)
        )
        compras_accionables = cuadro_est[veredictos_norm.isin({"COMPRA", "LONG", "BUY"})]
        ventas_accionables = cuadro_est[veredictos_norm.isin({"VENTA", "SHORT", "SELL"})]
        compras_desac = cuadro_est[veredictos_norm == "COMPRA DESACELERANDO"]
        ventas_desac = cuadro_est[veredictos_norm == "VENTA DESACELERANDO"]
        accionables = cuadro_est[
            veredictos_norm.isin({"COMPRA", "LONG", "BUY", "VENTA", "SHORT", "SELL"})
        ]
        n_activas = int(len(accionables))

        lider_rvol = scanner_df.iloc[0]["Ticker"] if not scanner_df.empty else "-"
        rvol_top = scanner_df.iloc[0]["RVOL_Apertura"] if not scanner_df.empty else 0.0

        gestion_riesgo_activa = bool(params.get("gestion_riesgo_activa", True))
        capital = float(params.get("capital", 0.0) or 0.0)
        riesgo_por_op = capital * float(params.get("riesgo_pct", 0.0) or 0.0)
        cap_disp_kpi = (
            float(resumen_portafolio.get("capital_disponible_usd", capital))
            if (isinstance(resumen_portafolio, dict) and int(resumen_portafolio.get("n_abiertas", 0)) > 0)
            else None
        )

        riesgo_total = 0.0
        n_activas_con_cap = n_activas
        if gestion_riesgo_activa and n_activas > 0:
            if cap_disp_kpi is not None and isinstance(datos_mtf, dict):
                n_activas_con_cap = 0
                for _, fila_ac in accionables.iterrows():
                    tk_ac = str(fila_ac.get("Ticker", "")).strip().upper()
                    ver_ac = str(fila_ac.get("Veredicto", "")).strip()
                    df_m_ac = datos_mtf.get(tk_ac, {}).get(marco_activo) if isinstance(datos_mtf.get(tk_ac), dict) else None
                    px_ac, atr_ac = 0.0, 0.0
                    if isinstance(df_m_ac, pd.DataFrame) and not df_m_ac.empty:
                        if "Close" in df_m_ac.columns:
                            s_c = pd.to_numeric(df_m_ac["Close"], errors="coerce").dropna()
                            if not s_c.empty:
                                px_ac = float(s_c.iloc[-1])
                        for col_a in ("ATR", "ATR_14"):
                            if col_a in df_m_ac.columns:
                                s_a = pd.to_numeric(df_m_ac[col_a], errors="coerce").dropna()
                                if not s_a.empty and float(s_a.iloc[-1]) > 0.0:
                                    atr_ac = float(s_a.iloc[-1])
                                    break
                    orb_h_ac, orb_l_ac = None, None
                    df_5m_ac = datos_mtf.get(tk_ac, {}).get("5m") if isinstance(datos_mtf.get(tk_ac), dict) else None
                    if isinstance(df_5m_ac, pd.DataFrame) and not df_5m_ac.empty:
                        try:
                            fechas_5m_ac = (
                                df_5m_ac["Fecha"]
                                if "Fecha" in df_5m_ac.columns
                                else pd.Series(df_5m_ac.index.date, index=df_5m_ac.index)
                            )
                            orb_df_ac = df_5m_ac[
                                fechas_5m_ac == fechas_5m_ac.max()
                            ].between_time("09:30", "09:44")
                            if not orb_df_ac.empty:
                                orb_h_ac = float(orb_df_ac["High"].max())
                                orb_l_ac = float(orb_df_ac["Low"].min())
                        except Exception:
                            pass
                    calc_ac = recalcular_fila_ejecucion(
                        precio=px_ac,
                        atr=atr_ac,
                        veredicto=ver_ac,
                        df_marco=df_m_ac,
                        orb_high=orb_h_ac,
                        orb_low=orb_l_ac,
                        params=params,
                        capital_disponible=cap_disp_kpi,
                    )
                    if calc_ac.get("accionable") and calc_ac.get("riesgo_usd") is not None:
                        riesgo_total += float(calc_ac["riesgo_usd"])
                        n_activas_con_cap += 1
            elif "Riesgo_USD" in accionables.columns:
                serie_r = pd.to_numeric(accionables["Riesgo_USD"], errors="coerce").dropna()
                riesgo_total = (
                    float(serie_r.sum())
                    if not serie_r.empty
                    else float(n_activas * riesgo_por_op)
                )
            else:
                riesgo_total = float(n_activas * riesgo_por_op)
        pct_cta = (riesgo_total / capital) * 100.0 if (gestion_riesgo_activa and capital > 0.0) else 0.0

        col1, col2, col3, col4, col5 = st.columns(5)
        col1.metric("Marco", marco_activo)
        if len(compras_desac) > 0:
            try:
                col2.metric(
                    "🟢 Compras",
                    f"{len(compras_accionables)}",
                    delta=f"{len(compras_desac)} desacelerando",
                    delta_color="off",
                    delta_arrow="off",
                )
            except TypeError:
                col2.metric(
                    "🟢 Compras",
                    f"{len(compras_accionables)}",
                    delta=f"{len(compras_desac)} desacelerando",
                    delta_color="off",
                )
        else:
            col2.metric("🟢 Compras", f"{len(compras_accionables)}")
        if len(ventas_desac) > 0:
            try:
                col3.metric(
                    "🔴 Ventas",
                    f"{len(ventas_accionables)}",
                    delta=f"{len(ventas_desac)} desacelerando",
                    delta_color="off",
                    delta_arrow="off",
                )
            except TypeError:
                col3.metric(
                    "🔴 Ventas",
                    f"{len(ventas_accionables)}",
                    delta=f"{len(ventas_desac)} desacelerando",
                    delta_color="off",
                )
        else:
            col3.metric("🔴 Ventas", f"{len(ventas_accionables)}")
        col4.metric("Líder RVOL", f"{lider_rvol} {rvol_top:.1f}x")
        if not gestion_riesgo_activa:
            col5.metric(
                "Riesgo / op.",
                "Off",
                help="La gestión de riesgo está desactivada: actívala en 💼 Gestión de Riesgo (barra lateral) "
                "para ver el riesgo y el tamaño de cada operación.",
            )
        elif n_activas > 0:
            if cap_disp_kpi is not None and n_activas_con_cap == 0:
                delta_txt = "Sin capital disponible"
            else:
                delta_txt = f"{n_activas_con_cap} act · ${riesgo_total:,.0f} ({pct_cta:.1f}%)"
            try:
                col5.metric(
                    "Riesgo / op.",
                    f"${riesgo_por_op:,.2f}",
                    delta=delta_txt,
                    delta_color="inverse" if pct_cta > 2.0 else "off",
                    delta_arrow="off",
                )
            except TypeError:
                col5.metric(
                    "Riesgo / op.",
                    f"${riesgo_por_op:,.2f}",
                    delta=delta_txt,
                    delta_color="inverse" if pct_cta > 2.0 else "off",
                )
        else:
            col5.metric(
                "Riesgo / op.",
                f"${riesgo_por_op:,.2f}",
            )

        slot_aviso_riesgo = st.empty()
        avisos_riesgo = []
        if gestion_riesgo_activa and (n_activas >= 3 or pct_cta > 2.0):
            if n_activas == 1:
                avisos_riesgo.append(
                    f"⚠️ Riesgo elevado: hay **1** señal activa por "
                    f"**\\${riesgo_total:,.2f}** (**{pct_cta:.2f}%** de la cuenta)."
                )
            else:
                avisos_riesgo.append(
                    f"⚠️ Riesgo simultáneo: hay **{n_activas}** señales activas que suman "
                    f"**\\${riesgo_total:,.2f}** (**{pct_cta:.2f}%** de la cuenta). "
                    "Si los activos se mueven juntos (mismo sector o índice), considera elegir solo los de mejor confluencia o reducir tamaño."
                )
        if isinstance(resumen_portafolio, dict) and gestion_riesgo_activa:
            r_ab = float(resumen_portafolio.get("riesgo_abierto_usd", 0.0))
            r_ab_pct = float(resumen_portafolio.get("riesgo_abierto_pct", 0.0))
            n_ab = int(resumen_portafolio.get("n_abiertas", 0))
            if n_ab > 0 and r_ab_pct > 2.0:
                avisos_riesgo.append(
                    f"💼 Riesgo abierto real elevado: tus **{n_ab}** posiciones activas comprometen "
                    f"**\\${r_ab:,.2f}** (**{r_ab_pct:.2f}%** de la cuenta)."
                )
        if avisos_riesgo:
            slot_aviso_riesgo.warning("  \n".join(avisos_riesgo))
        else:
            slot_aviso_riesgo.empty()

    @staticmethod
    def _formatear_barra_estado(estado: dict, ahora_epoch: float) -> str:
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

    @staticmethod
    def _obtener_datos_replay_cacheados(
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
        """Lanza el precálculo (recorte + Cuadro) de las 3 velas siguientes y las 3 anteriores del Replay."""
        try:
            iso_lista = [ts.isoformat() for ts in instantes_raw]
            if replay_ts_iso not in iso_lista:
                return
            i = iso_lista.index(replay_ts_iso)
            # 3 velas adelante y 3 atrás, de la más cercana a la más lejana (adelante primero).
            # Las que ya estén hechas se omiten, así que en cada paso solo se calcula la que falta.
            vecinos = [
                j for j in (i + 1, i + 2, i - 1, i + 3, i - 2, i - 3) if 0 <= j < len(iso_lista)
            ]
            if not vecinos:
                return
            estado_ui = {
                k: st.session_state[k]
                for k in retro_background.CLAVES_ESTADO_EVALUADOR
                if k in st.session_state
            }
            ver = int(st.session_state.get("_replay_cache_ver", 0))
            trabajos = []
            for j in vecinos:
                ts_j = iso_lista[j]
                clave_replay_j = (sig_raw, str(marco_activo), ts_j, ver)
                # La firma incluye el instante del Replay: se rehace para el vecino.
                clave_eval_j = (
                    cache_key_tableros[:2]
                    + (ts_j,)
                    + cache_key_tableros[3:5]
                    + (firma_eval_en_instante(ts_j),)
                    + cache_key_tableros[6:]
                )
                params_j = dict(params_eval)
                if "replay_ts_iso" in params_j:
                    params_j["replay_ts_iso"] = ts_j
                trabajos.append(
                    {
                        "clave_datos": (clave_replay_j, tuple(datos_mtf_raw.keys())),
                        "clave_eval": clave_eval_j,
                        "datos_raw": datos_mtf_raw,
                        "ts_iso": ts_j,
                        "marco": str(marco_activo),
                        "params": params_j,
                        "estado_ui": dict(estado_ui),
                    }
                )
            replay_prefetch.programar(trabajos)
        except Exception:
            pass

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
        claves_ignorar_eval = {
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
            "limite_perdida_incluir_flotante",
        }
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
            incluir_flotante=bool(params.get("limite_perdida_incluir_flotante", True)),
        )

        slot_alerta_limite_diario = st.empty()
        if not modo_replay and limite_diario.get("alcanzado"):
            mot_lim = " · ".join(limite_diario.get("motivos") or []).replace("$", "\\$")
            slot_alerta_limite_diario.error(
                f"🛑 **Límite de pérdida diaria alcanzado:** {mot_lim}. "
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

        # 1) Si se salió de Modo Replay con la grabación retrospectiva activa,
        #    completar el barrido desde la última vela adelantada (o la inicial)
        #    hasta el instante de fin indicado (o hasta el presente si no se indicó fin).
        #    El barrido se ejecuta en un hilo en segundo plano (ui/retro_background.py):
        #    la interfaz no se bloquea y el avance se muestra en el sidebar (sección Replay).
        retro_background.consumir_resultado_en_sesion(st.session_state)

        barrido_pend = (
            st.session_state.get("_retro_barrido_pendiente")
            if not modo_replay and not retro_background.hay_trabajo_en_curso()
            else None
        )
        if isinstance(barrido_pend, dict) and barrido_pend.get("max_ts_iso"):
            marco_bar = str(barrido_pend.get("marco") or marco_activo)
            inst_bar = obtener_instantes_disponibles(
                datos_mtf_raw, marco=marco_bar, tickers=params.get("tickers")
            )
            fin_bar_iso = str(barrido_pend.get("fin_ts_iso") or "").strip() or None
            tickers_perm_bar = SignalHistoryManager.resolver_tickers_permitidos_grabacion(
                barrido_pend.get("alcance_retro", params.get("grabar_retro_alcance", "Todos los activos")),
                tickers_especificos=barrido_pend.get("tickers_retro", params.get("grabar_retro_tickers", [])),
                favoritos=barrido_pend.get("favoritos_retro", favoritos_grabacion),
            )
            etq_dest = "el presente"
            if fin_bar_iso:
                ts_f_b = SignalHistoryManager._normalizar_ts_ny_seguro(fin_bar_iso)
                if ts_f_b is not None:
                    etq_dest = (
                        ts_f_b.strftime("%Y-%m-%d")
                        if marco_bar in ("1D", "1W")
                        else ts_f_b.strftime("%Y-%m-%d %H:%M NY")
                    )
            estado_ui_bg = {
                k: st.session_state[k]
                for k in retro_background.CLAVES_ESTADO_EVALUADOR
                if k in st.session_state
            }
            if retro_background.iniciar_trabajo(
                instantes=inst_bar,
                datos_mtf_raw=datos_mtf_raw,
                marco=marco_bar,
                params=params,
                desde_ts_iso=str(barrido_pend["max_ts_iso"]),
                hasta_ts_iso=fin_bar_iso,
                incluir_desde=not bool(barrido_pend.get("inicial_evaluada", False)),
                tickers_permitidos=tickers_perm_bar,
                estado_ui=estado_ui_bg,
                etiqueta_destino=etq_dest,
            ):
                st.session_state.pop("_retro_barrido_pendiente", None)
                st.session_state.pop("_retro_msg_sidebar", None)
                # Volver a dibujar para que el sidebar muestre la barra de avance (el hilo sigue corriendo)
                try:
                    st.rerun(scope="app")
                except TypeError:
                    st.rerun()

        # 2) Grabación retrospectiva en vivo paso a paso dentro de Modo Replay
        #    (solo hacia adelante en el tiempo; retroceder no graba nada ni baja max_ts).
        if modo_replay and grabar_retro_activo and replay_ts_iso:
            sesion_r = st.session_state.get("_retro_sesion")
            if not isinstance(sesion_r, dict) or not sesion_r.get("activa"):
                sesion_r = {
                    "activa": True,
                    "inicio_ts_iso": replay_ts_iso,
                    "max_ts_iso": replay_ts_iso,
                    "fin_ts_iso": str(params.get("retro_fin_ts_iso") or ""),
                    "inicial_evaluada": False,
                    "marco": str(marco_activo),
                }
                st.session_state["_retro_sesion"] = sesion_r
            ts_act_r = SignalHistoryManager._normalizar_ts_ny_seguro(replay_ts_iso)
            ts_max_r = SignalHistoryManager._normalizar_ts_ny_seguro(
                sesion_r.get("max_ts_iso") or sesion_r.get("inicio_ts_iso") or replay_ts_iso
            )
            fin_iso_r = str(
                params.get("retro_fin_ts_iso") or sesion_r.get("fin_ts_iso") or ""
            ).strip()
            ts_fin_r = (
                SignalHistoryManager._normalizar_ts_ny_seguro(fin_iso_r)
                if fin_iso_r
                else None
            )
            ts_ini_r = SignalHistoryManager._normalizar_ts_ny_seguro(
                sesion_r.get("inicio_ts_iso") or replay_ts_iso
            )
            nuevas_retro = 0
            # Si hay una grabación retrospectiva procesándose en segundo plano, no se graba nada en este
            # ciclo: al terminar, el siguiente paso cubre el hueco desde la última vela grabada.
            retro_bg_ocupado = retro_background.hay_trabajo_en_curso()

            def _barrido_retro_replay(desde_ts, hasta_ts, incluir: bool) -> tuple[int, str | None]:
                """Saltos cortos se graban al momento; saltos largos se procesan en segundo plano."""
                n_velas = len(
                    SignalHistoryManager.seleccionar_instantes_retrospectivos(
                        instantes_raw,
                        desde_ts_iso=desde_ts.isoformat(),
                        hasta_ts_iso=hasta_ts.isoformat(),
                        incluir_desde=incluir,
                    )
                )
                if n_velas > _MAX_VELAS_RETRO_EN_LINEA:
                    estado_ui_bg = {
                        k: st.session_state[k]
                        for k in retro_background.CLAVES_ESTADO_EVALUADOR
                        if k in st.session_state
                    }
                    if retro_background.iniciar_trabajo(
                        instantes=instantes_raw,
                        datos_mtf_raw=datos_mtf_raw,
                        marco=marco_activo,
                        params=params,
                        desde_ts_iso=desde_ts.isoformat(),
                        hasta_ts_iso=hasta_ts.isoformat(),
                        incluir_desde=incluir,
                        tickers_permitidos=tickers_perm_retro,
                        estado_ui=estado_ui_bg,
                        etiqueta_destino=hasta_ts.strftime("%Y-%m-%d %H:%M NY"),
                    ):
                        st.session_state["_retro_bg_recien_lanzada"] = True
                        st.session_state.pop("_retro_msg_sidebar", None)
                        return 0, hasta_ts.isoformat()
                    return 0, None
                res_l = SignalHistoryManager.ejecutar_barrido_retrospectivo(
                    instantes=instantes_raw,
                    datos_mtf_raw=datos_mtf_raw,
                    marco=marco_activo,
                    params=params,
                    desde_ts_iso=desde_ts.isoformat(),
                    hasta_ts_iso=hasta_ts.isoformat(),
                    incluir_desde=incluir,
                    recortador_fn=recortar_datos_mtf_en_instante,
                    evaluador_fn=MarketDataService.construir_advisor_y_tableros,
                    snapshot_actual=(replay_ts_iso, cuadro_est, cuadro_ind, datos_mtf),
                    tickers_permitidos=tickers_perm_retro,
                )
                return int(res_l["senales_nuevas"]), res_l.get("ultimo_ts_iso") or hasta_ts.isoformat()

            antes_del_inicio_r = (
                ts_act_r is not None and ts_ini_r is not None and ts_act_r < ts_ini_r
            )
            if antes_del_inicio_r:
                # Retroceder antes del instante en que se inició la grabación: no se graba nada.
                # La sesión queda lista para volver a grabar desde el inicio cuando el Replay lo alcance.
                sesion_r["max_ts_iso"] = ts_ini_r.isoformat()
                sesion_r["inicial_evaluada"] = False
                sesion_r["antes_del_inicio"] = True
                # El aviso se muestra en el sidebar, sección Modo Replay.
                ts_act_r = None  # omite la grabación en este ciclo
            elif retro_bg_ocupado:
                ts_act_r = None  # esperar a que termine la grabación en segundo plano
            elif sesion_r.pop("antes_del_inicio", False) and ts_act_r is not None and ts_ini_r is not None:
                # Volvió al rango de grabación: graba desde el inicio (inclusive) hasta la vela actual
                ts_tope_ini = min(ts_act_r, ts_fin_r) if ts_fin_r is not None else ts_act_r
                if ts_tope_ini >= ts_ini_r:
                    nuevas_retro, ult_ini = _barrido_retro_replay(ts_ini_r, ts_tope_ini, True)
                    sesion_r["max_ts_iso"] = ult_ini or ts_ini_r.isoformat()
                    sesion_r["inicial_evaluada"] = True
                    ts_act_r = None  # ya evaluado en este ciclo
            if (
                ts_act_r is not None
                and ts_max_r is not None
                and ts_act_r < ts_max_r
                and bool(sesion_r.get("inicial_evaluada", False))
            ):
                # Retroceder en el Replay rebobina la sesión: se vuelve a grabar desde esta vela al avanzar
                # (p. ej. tras borrar entradas). Los duplicados se evitan por ticker/día/marco/dirección.
                sesion_r["max_ts_iso"] = ts_act_r.isoformat()
                sesion_r["inicial_evaluada"] = False
                ts_max_r = ts_act_r
            if ts_act_r is not None and ts_max_r is not None:
                if not bool(sesion_r.get("inicial_evaluada", False)):
                    if ts_fin_r is None or ts_act_r <= ts_fin_r:
                        nuevas_retro = SignalHistoryManager.registrar_senales_desde_cuadro(
                            cuadro_est=cuadro_est,
                            marco=marco_activo,
                            datos_mtf=datos_mtf,
                            cuadro_ind=cuadro_ind,
                            grabar_activo=True,
                            params=params,
                            origen="Retrospectiva",
                            tickers_permitidos=tickers_perm_retro,
                        )
                        sesion_r["max_ts_iso"] = ts_act_r.isoformat()
                    sesion_r["inicial_evaluada"] = True
                elif ts_act_r > ts_max_r:
                    ts_tope_r = (
                        min(ts_act_r, ts_fin_r) if ts_fin_r is not None else ts_act_r
                    )
                    if ts_tope_r > ts_max_r:
                        nuevas_retro, ult_adv = _barrido_retro_replay(ts_max_r, ts_tope_r, False)
                        if ult_adv:
                            sesion_r["max_ts_iso"] = ult_adv
            if st.session_state.pop("_retro_bg_recien_lanzada", False):
                nuevas_retro = max(nuevas_retro, 1)  # redibujar para mostrar la barra de avance
            if nuevas_retro > 0:
                try:
                    st.rerun(scope="app")
                except TypeError:
                    st.rerun()

        if grabar_activo and not modo_replay and not motor_vivo:
            nuevas_grabadas = SignalHistoryManager.registrar_senales_desde_cuadro(
                cuadro_est=cuadro_est,
                marco=marco_activo,
                datos_mtf=datos_mtf,
                cuadro_ind=cuadro_ind,
                grabar_activo=True,
                claves_suprimidas=st.session_state.get("_senales_suprimidas"),
                params=params,
                origen="En vivo",
                tickers_permitidos=tickers_perm_vivo,
            )
            if nuevas_grabadas > 0:
                try:
                    st.rerun(scope="app")
                except TypeError:
                    st.rerun()

        slot_fb_retro = st.empty()
        fb_retro_top = st.session_state.pop("_retro_feedback", None)
        if isinstance(fb_retro_top, (tuple, list)) and len(fb_retro_top) == 2:
            if fb_retro_top[0] == "success":
                slot_fb_retro.success(fb_retro_top[1])
            elif fb_retro_top[0] == "error":
                slot_fb_retro.error(fb_retro_top[1])
            else:
                slot_fb_retro.info(fb_retro_top[1])
        else:
            slot_fb_retro.empty()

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
        # Sidebar en violeta oscuro mientras el Modo Replay está activo (no es mercado en vivo).
        # El elemento se dibuja SIEMPRE (vacío fuera de Replay): si solo existiera en Replay, al entrar o
        # salir todo lo de debajo cambiaría de posición, Streamlit reconstruiría la página entera y el
        # navegador volvería arriba del todo.
        css_replay = (
            """
                [data-testid="stSidebar"] > div:first-child,
                [data-testid="stSidebar"] {
                    background-color: #1e1533 !important;
                }
                [data-testid="stSidebar"] {
                    border-right: 3px solid #8b5cf6 !important;
                }
            """
            if params.get("modo_replay", False)
            else ""
        )
        st.markdown(f"<style>{css_replay}</style>", unsafe_allow_html=True)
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

    # La lógica se instala en la PÁGINA PRINCIPAL (no en el iframe): cuando Streamlit vuelve a
    # montar las pestañas (p. ej. al entrar/salir de Modo Replay) el iframe se recrea y todo lo
    # que viviera en él (listeners, temporizadores) deja de funcionar.
    _JS_MEMORIA_TAB_PRINCIPAL = """<html><body><script>
(function() {
  try {
    const hostWin = window.parent;
    const doc = hostWin.document;
    const VERSION = 3;
    if (hostWin.__warrenTabMemV === VERSION) { return; }
    hostWin.__warrenTabMemV = VERSION;

    const logica = function() {
      const hostWin = window;
      const doc = document;
      const LS_KEY = "warren_tab_principal_idx";
      // La pestaña se recuerda por su nombre: así sobrevive a que se añadan o reordenen pestañas.
      // LS_KEY guarda además su posición, para la URL cuando las pestañas aún no se han dibujado.
      const LS_NOMBRE = "warren_tab_principal_nombre";
      // Orden de las pestañas antes de existir 2️⃣ Portafolio: traduce una posición guardada por la versión anterior.
      const NOMBRES_ANTIGUOS = ["Radar y Decisión", "Volumen e Indicadores", "Gráfico y Estructura",
                                "Señales y Calibración", "Posiciones y Diario"];
      const QP = "tab";
      const MARCA = "Radar y Decisi";
      const SEL_TAB = '[data-testid="stTab"], [data-baseweb="tab"], button[role="tab"]';
      const SEL_CONT = '[data-testid="stTabs"], [data-baseweb="tab-list"]';

      const tabsPrincipales = function() {
        const contenedores = doc.querySelectorAll(SEL_CONT);
        for (const cont of contenedores) {
          const tabs = Array.from(cont.querySelectorAll(SEL_TAB)).filter(function(t) {
            return t.closest(SEL_CONT) === cont;
          });
          for (const t of tabs) {
            if ((t.innerText || "").indexOf(MARCA) !== -1) { return tabs; }
          }
        }
        return null;
      };
      const nombreDe = function(tab) {
        return (tab.innerText || "").replace(/^[^A-Za-zÁÉÍÓÚÑáéíóúñ]+/, "").trim();
      };
      const leerNombre = function() {
        try { return hostWin.localStorage.getItem(LS_NOMBRE) || ""; } catch (err) { return ""; }
      };
      const leerGuardada = function() {
        // Con las pestañas dibujadas, la posición sale del nombre (y se actualiza la guardada).
        const nombre = leerNombre();
        const tabs = nombre ? tabsPrincipales() : null;
        if (tabs) {
          const pos = tabs.findIndex(function(t) { return nombreDe(t) === nombre; });
          if (pos !== -1) {
            try { hostWin.localStorage.setItem(LS_KEY, String(pos + 1)); } catch (err) {}
            return pos + 1;
          }
        }
        try {
          const v = parseInt(hostWin.localStorage.getItem(LS_KEY) || "", 10);
          return (v >= 1 && v <= 9) ? v : null;
        } catch (err) { return null; }
      };
      try {
        if (!leerNombre()) {
          const v = parseInt(hostWin.localStorage.getItem(LS_KEY) || "", 10);
          if (v >= 1 && v <= NOMBRES_ANTIGUOS.length) {
            // Memoria de la versión anterior (solo posición): se traduce a nombre y a su posición nueva.
            hostWin.localStorage.setItem(LS_NOMBRE, NOMBRES_ANTIGUOS[v - 1]);
            hostWin.localStorage.setItem(LS_KEY, String(v === 1 ? 1 : v + 1));
          } else {
            // Si aún no hay nada guardado, se toma la pestaña de la URL (?tab=N).
            const u = parseInt(new hostWin.URL(hostWin.location.href).searchParams.get(QP) || "", 10);
            if (u >= 1 && u <= 9) { hostWin.localStorage.setItem(LS_KEY, String(u)); }
          }
        }
      } catch (err) {}

      // Mantener ?tab=N en la URL: Streamlit reescribe la URL al cambiar sus query params.
      const conTab = function(url) {
        const idx = leerGuardada();
        if (!idx) { return url; }
        try {
          const u = new hostWin.URL(url == null ? hostWin.location.href : String(url), hostWin.location.href);
          u.searchParams.set(QP, String(idx));
          return u.toString();
        } catch (err) { return url; }
      };
      const origReplace = hostWin.history.replaceState.bind(hostWin.history);
      const origPush = hostWin.history.pushState.bind(hostWin.history);
      hostWin.history.replaceState = function(state, title, url) { return origReplace(state, title, conTab(url)); };
      hostWin.history.pushState = function(state, title, url) { return origPush(state, title, conTab(url)); };
      const fijarUrl = function() { try { origReplace(hostWin.history.state, "", conTab(null)); } catch (err) {} };

      const guardar = function(pos) {
        try {
          hostWin.localStorage.setItem(LS_KEY, String(pos + 1));
          const tabs = tabsPrincipales();
          if (tabs && tabs[pos]) { hostWin.localStorage.setItem(LS_NOMBRE, nombreDe(tabs[pos])); }
        } catch (err) {}
        fijarUrl();
      };

      // Guardar la pestaña que elige el usuario (clic o teclado).
      doc.addEventListener("click", function(e) {
        if (!e.isTrusted) { return; }
        const tab = e.target && e.target.closest ? e.target.closest(SEL_TAB) : null;
        if (!tab) { return; }
        const tabs = tabsPrincipales();
        const pos = tabs ? tabs.indexOf(tab) : -1;
        if (pos !== -1) { guardar(pos); }
      }, true);
      doc.addEventListener("keyup", function(e) {
        if (!e.isTrusted) { return; }
        if (!e.target || !e.target.closest || !e.target.closest(SEL_TAB)) { return; }
        const tabs = tabsPrincipales();
        if (!tabs) { return; }
        const pos = tabs.findIndex(function(t) { return t.getAttribute("aria-selected") === "true"; });
        if (pos !== -1) { guardar(pos); }
      }, true);

      // Vigilante: si las pestañas se vuelven a montar (Replay, re-ejecuciones, F5) y Streamlit
      // abre otra pestaña sin que el usuario la haya elegido, se reabre la guardada.
      let pendiente = false;
      let pausaHasta = 0;
      doc.addEventListener("keydown", function(e) {
        if (e.isTrusted && e.target && e.target.closest && e.target.closest(SEL_TAB)) {
          pausaHasta = Date.now() + 800;
        }
      }, true);
      const restaurar = function() {
        pendiente = false;
        if (Date.now() < pausaHasta) { return; }
        const guardada = leerGuardada();
        if (!guardada) { return; }
        const tabs = tabsPrincipales();
        if (!tabs) { return; }
        const objetivo = tabs[guardada - 1];
        if (objetivo && objetivo.getAttribute("aria-selected") !== "true") {
          objetivo.click();
        }
      };
      const programar = function() {
        if (pendiente) { return; }
        pendiente = true;
        hostWin.requestAnimationFrame(restaurar);
      };
      try {
        new hostWin.MutationObserver(programar).observe(doc.body, {
          childList: true, subtree: true, attributes: true, attributeFilter: ["aria-selected"],
        });
      } catch (err) {}
      hostWin.setInterval(restaurar, 400);
      fijarUrl();
      restaurar();
    };

    const s = doc.createElement("script");
    s.textContent = "(" + logica.toString() + ")();";
    doc.head.appendChild(s);
  } catch (err) {}
})();
</script></body></html>"""

    @classmethod
    def _inyectar_memoria_tab_principal(cls) -> None:
        """Recuerda la pestaña principal activa (localStorage) y la reabre al recargar la página (F5)."""
        try:
            if hasattr(st, "iframe"):
                st.iframe(cls._JS_MEMORIA_TAB_PRINCIPAL, width=1, height=1)
            else:
                import streamlit.components.v1 as components

                components.html(cls._JS_MEMORIA_TAB_PRINCIPAL, height=0, width=0)
        except Exception:
            pass


if __name__ == "__main__":
    app = IntradayDashboardApp()
    app.run()