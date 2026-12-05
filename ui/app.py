from datetime import datetime
from pathlib import Path
import sys
import time
from zoneinfo import ZoneInfo

_ROOT_DIR = str(Path(__file__).resolve().parent.parent)
if _ROOT_DIR not in sys.path:
    sys.path.insert(0, _ROOT_DIR)
elif sys.path[0] != _ROOT_DIR:
    sys.path.remove(_ROOT_DIR)
    sys.path.insert(0, _ROOT_DIR)

import pandas as pd
import streamlit as st
from intraday_advisor import MultiTimeframeIntradayAdvisor
from scanner import IntradayScanner
from replay_engine import (
    obtener_instantes_disponibles,
    recortar_datos_mtf_en_instante,
)
from signal_history import SignalHistoryManager
from sync_scheduler import (
    TZ_NY,
    calcular_slot_sincronizacion,
    formatear_cuenta_regresiva,
    proximo_cierre_epoch,
)
from ui.notifications_ntfy import NtfyNotifier
from ui.sidebar_helpers import ETIQUETAS_MODO_MACRO, ETIQUETAS_SESGO_MACRO
from ui.state_manager import IntradayStateManager
from ui.sidebar_view import IntradaySidebarView
from ui.market_service import MarketDataService
from ui.tab_decision_view import TabDecisionView
from ui.tab_escaner_velas_view import TabEscanerVelasView
from ui.tab_historial_view import TabHistorialView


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
            </style>
            """,
            unsafe_allow_html=True,
        )
        IntradayStateManager.inicializar()
        self.sidebar = IntradaySidebarView()
        self.tab_decision = TabDecisionView()
        self.tab_escaner_velas = TabEscanerVelasView()
        self.tab_historial = TabHistorialView()

    @classmethod
    def _estilo_de_marco(cls, marco: str) -> str:
        return "Swing Trading" if str(marco) in cls.MARCOS_SWING else "Day Trading"

    def _procesar_notificaciones(
        self,
        params: dict,
        marco_activo: str,
        datos_mtf: dict,
        cuadro_ind: pd.DataFrame,
        cuadro_est: pd.DataFrame,
    ) -> None:
        ntfy_activo = bool(params.get("ntfy_activo", True))
        ntfy_alertas_precio = bool(params.get("ntfy_alertas_precio", True))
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

        notificador = NtfyNotifier(
            tema=tema_ntfy,
            alcance=ntfy_alcance,
            favoritos=favoritos_actuales,
            tickers_especificos=ntfy_tickers_esp,
            tipo_senal=ntfy_tipo_senal,
            reglas_tickers=ntfy_reglas_tickers,
            alertar_desaceleracion=bool(
                params.get("ntfy_alertar_desaceleracion", True)
            ),
        )

        if ntfy_alertas_precio:
            alertas_disparadas_ahora = notificador.procesar_alertas_precio(
                marco=marco_activo,
                datos_mtf=datos_mtf,
                cuadro_ind=cuadro_ind,
                params_guardar=params,
            )

            if alertas_disparadas_ahora > 0:
                try:
                    st.rerun(scope="app")
                except TypeError:
                    st.rerun()

        if ntfy_activo:
            notificador.procesar_cuadro(
                cuadro_est,
                marco=marco_activo,
                datos_mtf=datos_mtf,
            )

    @staticmethod
    def _render_kpis(
        params: dict,
        marco_activo: str,
        cuadro_est: pd.DataFrame,
        scanner_df: pd.DataFrame,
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

        riesgo_total = 0.0
        if gestion_riesgo_activa and n_activas > 0:
            if "Riesgo_USD" in accionables.columns:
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
        col1.metric("Marco Temporal", marco_activo)
        if len(compras_desac) > 0:
            try:
                col2.metric(
                    "Compras Accionables",
                    f"{len(compras_accionables)}",
                    delta=f"{len(compras_desac)} desacelerando",
                    delta_color="off",
                    delta_arrow="off",
                )
            except TypeError:
                col2.metric(
                    "Compras Accionables",
                    f"{len(compras_accionables)}",
                    delta=f"{len(compras_desac)} desacelerando",
                    delta_color="off",
                )
        else:
            col2.metric("Compras Accionables", f"{len(compras_accionables)}")
        if len(ventas_desac) > 0:
            try:
                col3.metric(
                    "Ventas Accionables",
                    f"{len(ventas_accionables)}",
                    delta=f"{len(ventas_desac)} desacelerando",
                    delta_color="off",
                    delta_arrow="off",
                )
            except TypeError:
                col3.metric(
                    "Ventas Accionables",
                    f"{len(ventas_accionables)}",
                    delta=f"{len(ventas_desac)} desacelerando",
                    delta_color="off",
                )
        else:
            col3.metric("Ventas Accionables", f"{len(ventas_accionables)}")
        col4.metric("Líder Actividad (RVOL)", f"{lider_rvol} {rvol_top:.1f}x")
        if not gestion_riesgo_activa:
            col5.metric("Riesgo por Operación", "-")
        elif n_activas > 0:
            delta_txt = f"{n_activas} act · ${riesgo_total:,.0f} ({pct_cta:.1f}%)"
            try:
                col5.metric(
                    "Riesgo por Operación",
                    f"${riesgo_por_op:,.2f}",
                    delta=delta_txt,
                    delta_color="inverse" if pct_cta > 2.0 else "off",
                    delta_arrow="off",
                )
            except TypeError:
                col5.metric(
                    "Riesgo por Operación",
                    f"${riesgo_por_op:,.2f}",
                    delta=delta_txt,
                    delta_color="inverse" if pct_cta > 2.0 else "off",
                )
        else:
            col5.metric(
                "Riesgo por Operación",
                f"${riesgo_por_op:,.2f}",
            )

        slot_aviso_riesgo = st.empty()
        if gestion_riesgo_activa and (n_activas >= 3 or pct_cta > 2.0):
            if n_activas == 1:
                slot_aviso_riesgo.warning(
                    f"⚠️ Riesgo elevado: hay **1** señal activa por "
                    f"**\\${riesgo_total:,.2f}** (**{pct_cta:.2f}%** de la cuenta)."
                )
            else:
                slot_aviso_riesgo.warning(
                    f"⚠️ Riesgo simultáneo: hay **{n_activas}** señales activas que suman "
                    f"**\\${riesgo_total:,.2f}** (**{pct_cta:.2f}%** de la cuenta). "
                    "Si los activos se mueven juntos (mismo sector o índice), considera elegir solo los de mejor confluencia o reducir tamaño."
                )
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
            if prox_reint_ts is not None:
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

        badge_grabacion = " | **🔴 GRABANDO SEÑALES**" if grabar_activo else ""
        badge_replay = (
            f" | **⏪ REPLAY: {etq_replay}**" if (modo_replay and etq_replay) else ""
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

    def _render_contenido_datos(self, params: dict):
        marco_activo = params["marco"]
        estilo_activo = self._estilo_de_marco(marco_activo)
        es_swing = estilo_activo == "Swing Trading"
        auto_activo = bool(params.get("auto_refresh", True))
        modo_replay = bool(params.get("modo_replay", False))
        replay_ts_iso = params.get("replay_ts_iso")

        datos_mtf_raw, sync_meta = MarketDataService.obtener_datos_mtf_con_meta(params)
        descargado_en_epoch = float(sync_meta.get("descargado_en_epoch", time.time()))
        hora_descarga_ny = datetime.fromtimestamp(
            descargado_en_epoch, tz=TZ_NY
        ).strftime("%H:%M:%S %Z")
        ultima_vela_spy = str(sync_meta.get("ultima_vela_spy", "-"))

        grabar_activo = bool(params.get("grabar_senales", False)) and not modo_replay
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
            "etq_replay": "",
            "grabar_activo": grabar_activo,
            "macro_txt": macro_txt,
            "slot_sync": int(sync_meta.get("slot_sync", 0)),
            "intervalo_seg": int(sync_meta.get("intervalo_seg", 300)),
            "buffer_seg": int(sync_meta.get("buffer_seg", 15)),
            "intento_sync": int(sync_meta.get("intento_sync", 0)),
            "max_reintentos": int(sync_meta.get("max_reintentos", 3)),
            "proximo_reintento_ts": sync_meta.get("proximo_reintento_ts"),
            "frescura": sync_meta.get("frescura", {}),
            "solo_velas_cerradas": bool(sync_meta.get("solo_velas_cerradas", True)),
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
            try:
                st.rerun(scope="app")
            except TypeError:
                st.rerun()

        etq_replay = ""
        if modo_replay and replay_ts_iso:
            cache_key_replay = (
                sig_raw,
                str(marco_activo),
                str(replay_ts_iso),
                int(st.session_state.get("_replay_cache_ver", 0)),
            )
            datos_mtf = self._obtener_datos_replay_cacheados(
                datos_mtf_raw=datos_mtf_raw,
                replay_ts_iso=replay_ts_iso,
                marco_activo=marco_activo,
                base_key_replay=cache_key_replay,
                cache_snap=st.session_state.get("_replay_snapshot_cache"),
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
            slot_banner_replay.info(
                f"⏪ **Modo Replay activo ({etq_replay})** — Todos los marcos están recortados a ese instante exacto sin datos futuros. "
                "Notificaciones `ntfy` y grabación de señales en pausa."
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
        scanner_df = IntradayScanner.generar_ranking_actividad(datos_mtf_visibles)
        _, cuadro_ind, cuadro_est = MarketDataService.construir_advisor_y_tableros(
            params=params,
            datos_mtf=datos_mtf,
        )

        st.session_state["ultimo_datos_mtf"] = datos_mtf
        st.session_state["ultimo_cuadro_ind"] = cuadro_ind

        if cuadro_est.empty:
            st.warning(
                "No hay suficientes velas para evaluar los activos seleccionados en este marco temporal."
            )
            return

        if grabar_activo and not modo_replay:
            nuevas_grabadas = SignalHistoryManager.registrar_senales_desde_cuadro(
                cuadro_est=cuadro_est,
                marco=marco_activo,
                datos_mtf=datos_mtf,
                cuadro_ind=cuadro_ind,
                grabar_activo=True,
                claves_suprimidas=st.session_state.get("_senales_suprimidas"),
                params=params,
            )
            if nuevas_grabadas > 0:
                try:
                    st.rerun(scope="app")
                except TypeError:
                    st.rerun()

        if not modo_replay:
            self._procesar_notificaciones(
                params=params,
                marco_activo=marco_activo,
                datos_mtf=datos_mtf,
                cuadro_ind=cuadro_ind,
                cuadro_est=cuadro_est,
            )

        self._render_kpis(
            params=params,
            marco_activo=marco_activo,
            cuadro_est=cuadro_est,
            scanner_df=scanner_df,
        )

        tab1, tab2, tab3, tab4 = st.tabs([
            "1️⃣ Tablero de Decisión",
            "2️⃣ Escáner RVOL & Diagnóstico",
            "3️⃣ Gráfico de Velas",
            "4️⃣ Historial de Señales",
        ])

        with tab1:
            self.tab_decision.render(
                params=params,
                datos_mtf=datos_mtf,
                cuadro_ind=cuadro_ind,
                cuadro_est=cuadro_est,
            )

        with tab2:
            self.tab_escaner_velas.render_escaner_y_diagnostico(
                scanner_df=scanner_df,
                cuadro_ind=cuadro_ind,
            )

        with tab3:
            self.tab_escaner_velas.render_grafico_velas(
                datos_mtf=datos_mtf_visibles,
                marco_activo=marco_activo,
                es_swing=es_swing,
            )

        with tab4:
            self.tab_historial.render(
                datos_mtf=datos_mtf_raw,
                grabar_activo=grabar_activo,
            )

    def run(self):
        params = self.sidebar.render()
        st.title("⚡ Mesa de Análisis")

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
            estado = st.session_state.get("_sync_estado_ui")
            if not isinstance(estado, dict):
                return

            ahora_epoch = time.time()
            intervalo_seg = int(estado.get("intervalo_seg", 300))
            buffer_seg = int(estado.get("buffer_seg", 15))
            slot_cargado = int(estado.get("slot_sync", 0))
            prox_reint_ts = estado.get("proximo_reintento_ts")

            if auto_watch:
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


if __name__ == "__main__":
    app = IntradayDashboardApp()
    app.run()