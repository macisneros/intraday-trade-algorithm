from datetime import date as dt_date, datetime, time as dt_time
import html
import math
import re
import config
import pandas as pd
import streamlit as st
from advisor.calibracion_probabilidad import (
    CalibradorProbabilidad,
    formatear_etiqueta_r,
    formatear_metodo_sl_corto,
    resolver_config_r_calibracion,
)
from advisor.desaceleracion import QUIEBRES_VENTANA_VELAS
from advisor.niveles_htf import NIVELES_HTF_MARCOS, niveles_htf_cercanos
from advisor.perfil_volumen import perfil_volumen_sesion
from intraday_advisor import MultiTimeframeIntradayAdvisor
from scanner import IntradayScanner, UNIVERSO_PREMARKET_DEFAULT
from sync_scheduler import TZ_NY
from ui.charts_view import IntradayChartsView, inyectar_conservar_vista_velas
from ui.market_service import MarketDataService, cargar_datos_premarket_cacheado
from ui.sidebar_helpers import (
    _guardar_estado_ui_qp,
    _leer_mapa_ui_qp,
    expander_persistente,
    preparar_paginacion,
    radio_persistente,
    render_barra_paginacion,
)
from ui.tab_decision_view import AYUDA_COLUMNAS_TABLA, TabDecisionView
from ui.table_controls import (
    aplicar_orden_tabla,
    contenedor_sin_orden_cabecera,
    evaluar_filtros_tabla,
    render_controles_tabla,
)
from ui.ticker_cache import (
    cache_precargada_activa,
    cargar_lista_ui_desde_disco,
    cargar_divergencias_cerradas_disco,
    cargar_quiebres_cerrados_disco,
    guardar_divergencias_cerradas_disco,
    guardar_quiebres_cerrados_disco,
    cargar_preferencias_grafico_disco,
    cargar_desaceleraciones_cerradas_disco,
    guardar_desaceleraciones_cerradas_disco,
    guardar_preferencia_grafico_disco,
    guardar_lista_ui_en_disco,
    render_barra_guardar_cache_tabla,
    precargar_campo_cache,
    render_boton_cargar_cache,
)

_TAB_ESCANER_VELAS_REV = 15
# Paneles bajo el gráfico de velas: rueda = zoom en el tiempo y arrastrar = desplazar (sincronizado con las velas).
CONFIG_PANEL_INFERIOR = {"scrollZoom": True, "displaylogo": False}


def _marcar_autoescaneo_premarket() -> None:
    """Modo 'tickers precargados': al cargar la caché en el Pre-Market, escanear sin pulsar el botón."""
    if cache_precargada_activa():
        st.session_state["_premarket_autoscan_pendiente"] = True


class TabEscanerVelasView:
    """Renderiza las pestañas de Volumen e Indicadores y Gráfico y Estructura."""

    @staticmethod
    def _estilo_gap_pct(val) -> str:
        try:
            num = float(val)
        except (TypeError, ValueError):
            return ""
        if num >= 1.5:
            return "color: #00e676; font-weight: 700;"
        if num <= -1.5:
            return "color: #ff5252; font-weight: 700;"
        if num > 0.0:
            return "color: #69f0ae;"
        if num < 0.0:
            return "color: #ff8a80;"
        return ""

    @staticmethod
    def _estilo_lectura_pre(val) -> str:
        txt = str(val or "").strip()
        if txt.startswith("🔥") and "↑" in txt:
            return "background-color: rgba(0, 230, 118, 0.16); color: #00e676; font-weight: 700;"
        if txt.startswith("🔥"):
            return "background-color: rgba(255, 82, 82, 0.16); color: #ff6e6e; font-weight: 700;"
        if txt.startswith("🎯"):
            return "background-color: rgba(41, 182, 246, 0.16); color: #4fc3f7; font-weight: 700;"
        if txt.startswith("🔄"):
            return "background-color: rgba(255, 213, 79, 0.16); color: #ffd54f; font-weight: 700;"
        if txt.startswith("⚠️"):
            return "background-color: rgba(255, 145, 0, 0.18); color: #ffab40; font-weight: 700;"
        if txt.startswith("👀"):
            return "color: #cfd8dc;"
        if txt.startswith("⚪"):
            return "color: #78909c;"
        return ""

    @classmethod
    def render_escaner_premarket(
        cls,
        tickers_radar: list[str] | None = None,
        tickers_favoritos: list[str] | None = None,
        modo_replay: bool = False,
        replay_ts_iso: str | None = None,
        horario_extendido: bool = False,
    ) -> None:
        ahora_ny = datetime.now(TZ_NY)
        corte_replay_ts: pd.Timestamp | None = None
        if modo_replay and replay_ts_iso:
            try:
                t_rep = pd.Timestamp(replay_ts_iso)
                if not pd.isna(t_rep):
                    corte_replay_ts = (
                        t_rep.tz_localize("America/New_York")
                        if t_rep.tzinfo is None
                        else t_rep.tz_convert("America/New_York")
                    )
            except Exception:
                corte_replay_ts = None

        ref_reloj_ny = corte_replay_ts.to_pydatetime() if corte_replay_ts is not None else ahora_ny
        en_premarket = ref_reloj_ny.weekday() < 5 and dt_time(4, 0) <= ref_reloj_ny.time() < dt_time(9, 30)
        en_horario_mercado = (
            ref_reloj_ny.weekday() < 5
            and dt_time(9, 30) <= ref_reloj_ny.time() <= dt_time(16, 0)
        )
        tickers_rad_norm = list(
            dict.fromkeys(
                str(t).strip().upper()
                for t in (tickers_radar or [])
                if str(t).strip()
            )
        )
        favs_fuente = (
            tickers_favoritos
            if tickers_favoritos is not None
            else st.session_state.get(
                "multiselect_favoritos_ejecucion",
                st.session_state.get("favoritos_ejecucion", []),
            )
        )
        tickers_fav_norm = list(
            dict.fromkeys(
                str(t).strip().upper()
                for t in (favs_fuente or [])
                if str(t).strip()
            )
        )

        exp_pre = expander_persistente(
            "🌅 Escáner Pre-Market de Gappers (04:00–09:29 NY)",
            key="exp_premarket_gappers",
            short_id="pm",
            default_expanded=bool(en_premarket),
            legacy_qp_key="pm_open",
        )

        with exp_pre:
            if not horario_extendido:
                if en_horario_mercado:
                    hora_mkt_txt = ref_reloj_ny.strftime("%H:%M")
                    st.warning(
                        f"⏰ **Te encuentras en horario de mercado ({hora_mkt_txt} NY):** "
                        "te aconsejamos habilitar **🌙 Incluir Horario Extendido (Pre / Post)** en **⚙️ Configuración** "
                        "para incluir velas de pre y post-market y lograr un mejor análisis."
                    )
                else:
                    st.info(
                        "💡 **Consejo:** habilita **🌙 Incluir Horario Extendido (Pre / Post)** en **⚙️ Configuración** "
                        "para incluir velas de pre y post-market y lograr un mejor análisis."
                    )
            if corte_replay_ts is not None:
                st.caption(
                    f"⏪ **Modo Replay activo:** el escáner pre-market usa únicamente velas hasta "
                    f"**{corte_replay_ts.strftime('%Y-%m-%d %H:%M NY')}** (sin datos futuros)."
                )
            fb_pre = st.session_state.pop("_premarket_feedback", None)
            if isinstance(fb_pre, (tuple, list)) and len(fb_pre) == 2:
                lvl_p, msg_p = fb_pre
                if lvl_p == "success":
                    st.success(msg_p)
                elif lvl_p == "warning":
                    st.warning(msg_p)
                else:
                    st.info(msg_p)

            opciones_universo = [
                "Radar + Líderes líquidos (~35)",
                "Solo Radar actual",
                "Solo favoritos",
            ]
            if "premarket_universo_modo" not in st.session_state:
                uni_mem = str(
                    st.session_state.get(
                        "_mem_premarket_universo_modo", opciones_universo[0]
                    )
                )
                st.session_state["premarket_universo_modo"] = (
                    uni_mem if uni_mem in opciones_universo else opciones_universo[0]
                )
            elif st.session_state["premarket_universo_modo"] not in opciones_universo:
                st.session_state["premarket_universo_modo"] = opciones_universo[0]

            if "premarket_tickers_extra" not in st.session_state:
                st.session_state["premarket_tickers_extra"] = str(
                    st.session_state.get("_mem_premarket_tickers_extra", "") or ""
                )

            if precargar_campo_cache(
                "premarket_tickers_extra",
                modo="text_csv",
                mirror_keys=("_mem_premarket_tickers_extra",),
            ):
                _marcar_autoescaneo_premarket()
            cp_uni, cp_inp, cp_cache, cp_btn = st.columns(
                [1.55, 1.75, 0.36, 1.05], vertical_alignment="bottom"
            )
            universo_modo = cp_uni.selectbox(
                "Universo a escanear:",
                options=opciones_universo,
                key="premarket_universo_modo",
            )
            extras_txt = cp_inp.text_input(
                "Tickers adicionales (opcional):",
                placeholder="Ej: IONQ, RKLB, HOOD",
                key="premarket_tickers_extra",
            )
            render_boton_cargar_cache(
                cp_cache,
                key="btn_cache_load_premarket_extra",
                destino_widget_key="premarket_tickers_extra",
                modo="text_csv",
                mirror_keys=("_mem_premarket_tickers_extra",),
                callback_post=_marcar_autoescaneo_premarket,
            )
            escanear_click = cp_btn.button(
                "🔄 Escanear Pre-Market",
                key="btn_escanear_premarket",
                type="primary",
                use_container_width=True,
            )
            # Caché recién cargada en modo 'tickers precargados': escanea como si se pulsara el botón
            if st.session_state.pop("_premarket_autoscan_pendiente", False):
                escanear_click = True
            st.session_state["_mem_premarket_universo_modo"] = str(universo_modo)
            st.session_state["_mem_premarket_tickers_extra"] = str(extras_txt or "").strip()

            opciones_dir = ["Todos", "Gap Up (+)", "Gap Down (-)"]
            if "premarket_filtro_dir" not in st.session_state:
                dir_mem = str(st.session_state.get("_mem_premarket_filtro_dir", "Todos"))
                st.session_state["premarket_filtro_dir"] = (
                    dir_mem if dir_mem in opciones_dir else "Todos"
                )
            elif st.session_state["premarket_filtro_dir"] not in opciones_dir:
                st.session_state["premarket_filtro_dir"] = "Todos"

            if "premarket_filtro_gap_min" not in st.session_state:
                st.session_state["premarket_filtro_gap_min"] = float(
                    st.session_state.get("_mem_premarket_filtro_gap_min", 0.0)
                )
            if "premarket_filtro_vol_min" not in st.session_state:
                st.session_state["premarket_filtro_vol_min"] = int(
                    st.session_state.get("_mem_premarket_filtro_vol_min", 0)
                )
            if "premarket_solo_recomendados" not in st.session_state:
                st.session_state["premarket_solo_recomendados"] = bool(
                    st.session_state.get("_mem_premarket_solo_recomendados", False)
                )

            fp1, fp2, fp3, fp4 = st.columns(
                [1.2, 1.0, 1.0, 1.5], vertical_alignment="bottom"
            )
            dir_gap_f = fp1.selectbox(
                "Dirección del Gap:",
                options=opciones_dir,
                key="premarket_filtro_dir",
            )
            min_gap_f = fp2.number_input(
                "|Gap %| mínimo:",
                min_value=0.0,
                max_value=50.0,
                step=0.25,
                format="%.2f",
                key="premarket_filtro_gap_min",
            )
            min_vol_f = fp3.number_input(
                "Vol. Pre mínimo:",
                min_value=0,
                max_value=50_000_000,
                step=10_000,
                key="premarket_filtro_vol_min",
            )
            solo_rec_f = fp4.checkbox(
                "Solo recomendados (🔥 / 🎯 / 🔄)",
                key="premarket_solo_recomendados",
                help=(
                    "Filtra solo los candidatos más accionables: Continuación (🔥), "
                    "Nivel clave cerca de Máx./Mín. ayer (🎯) y Posible Gap-Fill (🔄)."
                ),
            )
            st.session_state["_mem_premarket_filtro_dir"] = str(dir_gap_f)
            st.session_state["_mem_premarket_filtro_gap_min"] = float(min_gap_f)
            st.session_state["_mem_premarket_filtro_vol_min"] = int(min_vol_f)
            st.session_state["_mem_premarket_solo_recomendados"] = bool(solo_rec_f)

            extras_list = list(
                dict.fromkeys(
                    tok.strip().upper()
                    for tok in re.split(r"[\s,;]+", str(extras_txt or ""))
                    if tok.strip()
                )
            )

            scan_activo = isinstance(
                st.session_state.get("_premarket_scan_df"), pd.DataFrame
            )
            universo_prev = st.session_state.get("_premarket_scan_universo")
            cambio_universo_con_scan = bool(
                scan_activo
                and universo_prev is not None
                and str(universo_prev) != str(universo_modo)
            )
            replay_sig_actual = (
                bool(modo_replay and corte_replay_ts is not None),
                corte_replay_ts.isoformat() if corte_replay_ts is not None else "",
            )
            cambio_replay_con_scan = bool(
                scan_activo
                and st.session_state.get("_premarket_scan_replay_sig") != replay_sig_actual
            )
            ejecutar_escaneo = bool(
                escanear_click or cambio_universo_con_scan or cambio_replay_con_scan
            )

            if universo_modo == "Solo favoritos" and not tickers_fav_norm and not ejecutar_escaneo:
                st.caption(
                    "ℹ️ Aún no tienes favoritos marcados en **1️⃣ Radar y Decisión**; "
                    "marca tus favoritos abajo o agrega tickers adicionales."
                )

            if universo_modo == "Solo favoritos":
                base_universo = list(tickers_fav_norm)
            elif universo_modo == "Solo Radar actual":
                base_universo = list(tickers_rad_norm)
            else:
                base_universo = list(
                    dict.fromkeys(tickers_rad_norm + list(UNIVERSO_PREMARKET_DEFAULT))
                )
            base_universo_set = set(base_universo)

            if ejecutar_escaneo:
                extras_ya_incluidos: list[str] = []
                extras_validos: list[str] = []
                extras_invalidos: list[str] = []
                for tk_ex in extras_list:
                    if tk_ex in base_universo_set:
                        extras_ya_incluidos.append(tk_ex)
                        continue
                    ok_tk, _motivo_tk = MarketDataService.validar_ticker(tk_ex)
                    if ok_tk:
                        extras_validos.append(tk_ex)
                    else:
                        extras_invalidos.append(tk_ex)
                st.session_state["_premarket_invalidos"] = list(extras_invalidos)
                st.session_state["_premarket_ya_incluidos"] = list(extras_ya_incluidos)
                st.session_state.pop("_premarket_sin_velas_extra", None)

                universo_tks = list(dict.fromkeys(base_universo + extras_validos))

                if not universo_tks:
                    st.session_state.pop("_premarket_scan_df", None)
                    st.session_state.pop("_premarket_scan_ts", None)
                    st.session_state.pop("_premarket_scan_universo", None)
                    st.session_state.pop("_premarket_scan_replay_sig", None)
                    st.session_state.pop("_premarket_datos_raw", None)
                    st.session_state.pop("_premarket_datos_sig", None)
                    if extras_invalidos:
                        st.warning(
                            "⚠️ Activo(s) adicional(es) no encontrado(s) o inválido(s): "
                            f"**{', '.join(extras_invalidos)}** (no existen o sin datos en Yahoo Finance)."
                        )
                    if universo_modo == "Solo favoritos" and not tickers_fav_norm:
                        st.warning(
                            "⚠️ Aún no tienes favoritos marcados para escanear (o agrega tickers adicionales)."
                        )
                    elif not extras_invalidos:
                        st.warning("⚠️ Agrega al menos un ticker para escanear.")
                    return

                periodo_5m_req = "5d"
                periodo_1d_req = "1mo"
                if corte_replay_ts is not None:
                    dias_atras = max(0, (ahora_ny.date() - corte_replay_ts.date()).days)
                    if dias_atras > 26:
                        periodo_5m_req = "60d"
                        periodo_1d_req = "6mo"
                    elif dias_atras > 8:
                        periodo_5m_req = "1mo"
                        periodo_1d_req = "3mo"
                    elif dias_atras > 3:
                        periodo_5m_req = "10d"
                        periodo_1d_req = "2mo"

                datos_sig_req = (tuple(universo_tks), periodo_5m_req, periodo_1d_req)
                reutilizar_raw = bool(
                    not escanear_click
                    and isinstance(st.session_state.get("_premarket_datos_raw"), dict)
                    and st.session_state.get("_premarket_datos_sig") == datos_sig_req
                )
                if reutilizar_raw:
                    datos_pre = st.session_state["_premarket_datos_raw"]
                else:
                    nonce = int(st.session_state.get("_premarket_scan_nonce", 0))
                    if escanear_click or nonce == 0:
                        nonce += 1
                        st.session_state["_premarket_scan_nonce"] = nonce
                    if periodo_5m_req == "5d" and periodo_1d_req == "1mo":
                        datos_pre = cargar_datos_premarket_cacheado(
                            tuple(universo_tks), nonce=nonce
                        )
                    else:
                        datos_pre = cargar_datos_premarket_cacheado(
                            tuple(universo_tks),
                            nonce=nonce,
                            periodo_5m=periodo_5m_req,
                            periodo_1d=periodo_1d_req,
                        )
                    st.session_state["_premarket_datos_raw"] = datos_pre
                    st.session_state["_premarket_datos_sig"] = datos_sig_req

                df_pre = IntradayScanner.generar_escaner_premarket(
                    datos_pre,
                    corte_ts=corte_replay_ts,
                )
                st.session_state["_premarket_scan_df"] = df_pre
                st.session_state["_premarket_scan_ts"] = (
                    corte_replay_ts.strftime("%Y-%m-%d %H:%M NY")
                    if corte_replay_ts is not None
                    else ahora_ny.strftime("%H:%M:%S NY")
                )
                st.session_state["_premarket_scan_universo"] = str(universo_modo)
                st.session_state["_premarket_scan_replay_sig"] = replay_sig_actual
                presentes_pre = (
                    set(df_pre["Ticker"].astype(str).str.upper().tolist())
                    if isinstance(df_pre, pd.DataFrame) and not df_pre.empty
                    else set()
                )
                sin_velas_ex = [tk for tk in extras_validos if tk not in presentes_pre]
                if sin_velas_ex:
                    st.session_state["_premarket_sin_velas_extra"] = sin_velas_ex

            invalidos_prev = [
                tk
                for tk in (st.session_state.get("_premarket_invalidos") or [])
                if tk in extras_list
            ]
            if not invalidos_prev and "_premarket_invalidos" in st.session_state:
                st.session_state.pop("_premarket_invalidos", None)
            if invalidos_prev:
                st.warning(
                    "⚠️ Activo(s) adicional(es) no encontrado(s) o inválido(s): "
                    f"**{', '.join(invalidos_prev)}** (no se incluyeron en el escaneo)."
                )
            ya_incluidos_prev = [
                tk
                for tk in (st.session_state.get("_premarket_ya_incluidos") or [])
                if tk in extras_list and tk in base_universo_set
            ]
            if not ya_incluidos_prev and "_premarket_ya_incluidos" in st.session_state:
                st.session_state.pop("_premarket_ya_incluidos", None)
            if ya_incluidos_prev:
                st.info(
                    f"ℹ️ Activo(s) adicional(es) ya incluido(s) en **{universo_modo}**: "
                    f"**{', '.join(ya_incluidos_prev)}** (ya forma parte de las filas escaneadas)."
                )
            sin_velas_prev = list(st.session_state.get("_premarket_sin_velas_extra") or [])
            if sin_velas_prev:
                st.caption(
                    "ℹ️ Sin velas pre-market (04:00–09:29 NY) en la última sesión para: "
                    f"**{', '.join(sin_velas_prev)}**."
                )

            df_pre_guardado = st.session_state.get("_premarket_scan_df")
            ts_pre = st.session_state.get("_premarket_scan_ts", "")
            if not isinstance(df_pre_guardado, pd.DataFrame):
                st.caption(
                    "Pulsa **🔄 Escanear Pre-Market** para rankear gaps (04:00–09:29 NY), "
                    "volumen pre-market y cercanía a Máx./Mín. de la sesión anterior, y mandar los mejores directo a tu Radar."
                )
                return

            if df_pre_guardado.empty:
                st.info(
                    "No se encontraron velas pre-market (04:00–09:29 NY) para el universo consultado."
                )
                return

            df_vis = df_pre_guardado.copy()
            if dir_gap_f == "Gap Up (+)":
                df_vis = df_vis[df_vis["Gap_%"] >= 0.0]
            elif dir_gap_f == "Gap Down (-)":
                df_vis = df_vis[df_vis["Gap_%"] < 0.0]
            df_vis = df_vis[
                (df_vis["Gap_%"].abs() >= float(min_gap_f))
                & (df_vis["Vol_Pre"] >= int(min_vol_f))
            ]
            if solo_rec_f and "Lectura_Pre" in df_vis.columns:
                df_vis = df_vis[
                    df_vis["Lectura_Pre"].apply(IntradayScanner.es_lectura_pre_recomendada)
                ]
            df_vis = df_vis.reset_index(drop=True)

            ses_txt = str(df_pre_guardado["Sesion"].iloc[0]) if "Sesion" in df_pre_guardado.columns else "-"
            hora_pre_ult = (
                str(df_pre_guardado["Hora_Pre"].iloc[0])
                if "Hora_Pre" in df_pre_guardado.columns
                and str(df_pre_guardado["Hora_Pre"].iloc[0] or "").strip()
                else ""
            )
            uni_esc_txt = str(
                st.session_state.get("_premarket_scan_universo", universo_modo)
            )
            rec_caption = ""
            if "Lectura_Pre" in df_pre_guardado.columns:
                n_rec = int(
                    df_pre_guardado["Lectura_Pre"]
                    .apply(IntradayScanner.es_lectura_pre_recomendada)
                    .sum()
                )
                rec_caption = f" · Recomendados (🔥/🎯/🔄): **{n_rec}**"
            etq_hora_scan = (
                f"Corte Replay: **{ts_pre}**"
                if corte_replay_ts is not None
                else f"Escaneado: **{ts_pre}**"
            )
            suf_hora_pre = f" (hasta **{hora_pre_ult}**)" if (corte_replay_ts is not None and hora_pre_ult) else ""
            st.caption(
                f"Universo: **{uni_esc_txt}** · Sesión pre-market: **{ses_txt}**{suf_hora_pre} · {etq_hora_scan} · "
                f"Mostrando **{len(df_vis)}** de {len(df_pre_guardado)} activos{rec_caption}"
            )
            if df_vis.empty:
                st.info(
                    "Ningún activo cumple los filtros actuales de Gap %, Volumen Pre-Market y Lectura Pre."
                )
                return
            if "Vol_Pre" in df_vis.columns and int(df_vis["Vol_Pre"].max()) == 0:
                st.caption(
                    "ℹ️ Yahoo Finance no reportó volumen en las velas pre-market de esta sesión (Vol. Pre = 0); "
                    "el ranking prioriza **Gap %** y cercanía/ruptura de **Máx./Mín. ayer**."
                )

            df_vis["En_Radar"] = df_vis["Ticker"].apply(
                lambda tk: "✅" if str(tk).upper() in tickers_rad_norm else ""
            )
            cols_ord = [
                "Ticker",
                "En_Radar",
                "Lectura_Pre",
                "Precio_Pre",
                "Cierre_Ayer",
                "Gap_%",
                "Vol_Pre",
                "Vol_Pre_%_1D",
                "Pos_Rango_Pre_%",
                "Cercania_Ayer",
                "Score_Gap",
            ]
            cols_ok = [c for c in cols_ord if c in df_vis.columns]
            etq_pre = {
                "En_Radar": "Radar",
                "Lectura_Pre": "Lectura Pre",
                "Precio_Pre": "Precio Pre",
                "Cierre_Ayer": "Cierre Ayer",
                "Gap_%": "Gap %",
                "Vol_Pre": "Vol. Pre",
                "Vol_Pre_%_1D": "Vol % 1D",
                "Pos_Rango_Pre_%": "Rango Pre %",
                "Cercania_Ayer": "Cercanía Máx/Mín Ayer",
                "Score_Gap": "Score Gap",
            }
            render_controles_tabla(
                df_vis,
                key="premarket_scan",
                columnas=cols_ok,
                etiquetas=etq_pre,
                key_pag="premarket_scan",
            )
            mask_pre = evaluar_filtros_tabla(
                df_vis, key="premarket_scan", columnas=cols_ok
            )
            df_vis_vista = aplicar_orden_tabla(
                df_vis.loc[mask_pre], key="premarket_scan", columnas=cols_ok
            )
            if df_vis_vista.empty:
                st.info("Ningún activo cumple el filtro de tabla actual en el Escáner Pre-Market.")
                pag_pre = None
            else:
                pag_pre = preparar_paginacion(
                    len(df_vis_vista),
                    key="premarket_scan",
                    permitir_todos=False,
                )
                df_vis_pag = df_vis_vista.iloc[pag_pre["inicio"] : pag_pre["fin"]]
                styler_pre = df_vis_pag[cols_ok].style.map(cls._estilo_gap_pct, subset=["Gap_%"])
                if "Lectura_Pre" in cols_ok:
                    styler_pre = styler_pre.map(cls._estilo_lectura_pre, subset=["Lectura_Pre"])
            cfg_pre = {
                "Ticker": st.column_config.TextColumn(
                    "Ticker",
                    help="Símbolo bursátil del activo escaneado en la sesión pre-market.",
                ),
                "En_Radar": st.column_config.TextColumn(
                    "Radar",
                    width="small",
                    help="Indica con ✅ si este activo ya está en tu Radar principal.",
                ),
                "Lectura_Pre": st.column_config.TextColumn(
                    "Lectura Pre",
                    width="medium",
                    help=(
                        "Semáforo objetivo para priorizar qué mandar al Radar:\n"
                        "- **🔥 Sigue subiendo ↑ / Sigue bajando ↓**: gap 1.5%–8%, ya rompió el Máx. (o Mín.) de ayer y sigue pegado a ese extremo del rango pre-market (sin devolver el movimiento). Candidato a continuar en esa dirección tras la apertura.\n"
                        "- **🎯 Nivel clave**: gap 1.0%–8%, aún sin romper y a ≤ 0.5% de Máx./Mín. ayer.\n"
                        "- **🔄 Posible Gap-Fill**: gap 1.5%–8% con fuerte retroceso/rebote en el rango pre-market.\n"
                        "- **⚠️ Muy extendido**: |Gap %| ≥ 8% (alto riesgo de latigazo en apertura).\n"
                        "- **👀 Observar**: gap intermedio (≥ 1%) o volumen pre-market alto (≥ 3% del diario).\n"
                        "- **⚪ Ruido**: movimiento pequeño (< 1%) sin volumen inusual."
                    ),
                ),
                "Precio_Pre": st.column_config.NumberColumn(
                    "Precio Pre",
                    format="$%.2f",
                    help="Último precio registrado durante el horario pre-market (04:00–09:29 NY).",
                ),
                "Cierre_Ayer": st.column_config.NumberColumn(
                    "Cierre Ayer",
                    format="$%.2f",
                    help="Precio de cierre oficial de la sesión regular anterior (base para calcular el Gap %).",
                ),
                "Gap_%": st.column_config.NumberColumn(
                    "Gap %",
                    format="%+.2f%%",
                    help=(
                        "Salto porcentual entre el Cierre Ayer y el Precio Pre:\n"
                        "- **Positivo (+)**: Gap Up (abre más arriba que ayer).\n"
                        "- **Negativo (-)**: Gap Down (abre más abajo que ayer).\n"
                        "- Gaps de **1.5% a 8%** suelen ofrecer las mejores jugadas de apertura."
                    ),
                ),
                "Vol_Pre": st.column_config.NumberColumn(
                    "Vol. Pre",
                    format="%d",
                    help=(
                        "Acciones negociadas acumuladas en pre-market (04:00–09:29 NY).\n"
                        "- Nota: Yahoo Finance a veces reporta 0 en velas pre-market; en ese caso el ranking prioriza Gap % y ruptura de niveles de ayer."
                    ),
                ),
                "Vol_Pre_%_1D": st.column_config.NumberColumn(
                    "Vol % 1D",
                    format="%.1f%%",
                    help=(
                        "Volumen pre-market expresado como % del volumen diario promedio (20 días):\n"
                        "- **≥ 3%**: interés institucional inusual antes de la apertura.\n"
                        "- **0.0%**: sin reporte de volumen pre-market desde Yahoo Finance."
                    ),
                ),
                "Pos_Rango_Pre_%": st.column_config.NumberColumn(
                    "Rango Pre %",
                    format="%.0f%%",
                    help=(
                        "Dónde está el precio dentro del rango Mín–Máx del pre-market (0% = mínimo, 100% = máximo):\n"
                        "- En **Gap Up**: ≥ 70% confirma fuerza compradora; ≤ 35% sugiere retroceso (Gap-Fill).\n"
                        "- En **Gap Down**: ≤ 30% confirma presión vendedora; ≥ 65% sugiere rebote (Gap-Fill)."
                    ),
                ),
                "Cercania_Ayer": st.column_config.TextColumn(
                    "Cercanía Máx/Mín Ayer",
                    width="medium",
                    help=(
                        "Posición del precio pre-market respecto al Máximo o Mínimo de la sesión anterior:\n"
                        "- **Sobre Máx. ayer / Bajo Mín. ayer**: ya rompió el rango previo (favorables para continuación).\n"
                        "- **≤ 0.50% de distancia**: pegado a un nivel clave listo para quiebre o rechazo a las 9:30."
                    ),
                ),
                "Score_Gap": st.column_config.NumberColumn(
                    "Score Gap",
                    format="%.2f",
                    help=(
                        "Puntaje de ordenamiento del escáner pre-market:\n"
                        "- Combina magnitud del **|Gap %|**, impulso por **Vol % 1D** y bono **1.25×** si ya rompió el Máx./Mín. de ayer."
                    ),
                ),
            }
            if pag_pre is not None:
                with contenedor_sin_orden_cabecera("premarket_scan"):
                    st.dataframe(
                        styler_pre,
                        column_config=cfg_pre,
                        width="stretch",
                        hide_index=True,
                    )
                render_barra_paginacion(pag_pre, etiqueta_items="activos")
                render_barra_guardar_cache_tabla(
                    df_vis_pag,
                    df_vis_vista,
                    key="premarket_scan",
                    etiqueta_origen="Escáner Pre-Market",
                )

            candidatos_enviar = [
                str(t).upper()
                for t in df_vis["Ticker"].tolist()
                if str(t).upper() not in tickers_rad_norm
            ]
            if candidatos_enviar:
                precargar_campo_cache(
                    "premarket_enviar_radar_sel",
                    opciones=candidatos_enviar,
                )
                cs1, cs_c, cs2 = st.columns([2.85, 0.36, 1.2], vertical_alignment="bottom")
                sel_enviar = cs1.multiselect(
                    "Enviar gappers al Radar:",
                    options=candidatos_enviar,
                    placeholder="Selecciona los tickers que deseas enviar al Radar...",
                    key="premarket_enviar_radar_sel",
                )
                render_boton_cargar_cache(
                    cs_c,
                    key="btn_cache_load_premarket_enviar",
                    destino_widget_key="premarket_enviar_radar_sel",
                    modo="multiselect",
                    opciones=candidatos_enviar,
                )
                if cs2.button(
                    f"➕ Enviar al Radar ({len(sel_enviar)})",
                    key="btn_premarket_enviar_radar",
                    disabled=not sel_enviar,
                    use_container_width=True,
                ):
                    st.session_state["_pending_cfg_action"] = {
                        "tipo": "agregar_tickers_radar",
                        "tickers": list(sel_enviar),
                    }
                    try:
                        st.rerun(scope="app")
                    except TypeError:
                        st.rerun()
            else:
                st.caption("Todos los gappers filtrados ya están en tu Radar.")

    @classmethod
    def render_escaner_y_diagnostico(
        cls,
        scanner_df: pd.DataFrame,
        cuadro_ind: pd.DataFrame,
        tickers_radar: list[str] | None = None,
        params: dict | None = None,
    ):
        cols_numericas = [
            "Ticker",
            "Marco",
            "Hora_NY",
            "Regimen",
            "Espacio",
            "Precio",
            "Volumen",
            "VWAP",
            "ATR",
            "Ext_ATR",
            "EMA_9",
            "EMA_21",
            "SuperTrend",
            "BB_%B",
            "RSI_Val",
            "ADX_Val",
            "Plus_DI",
            "Minus_DI",
            "CHOP_14",
            "ER_10",
            "Cierre_Vela_%",
            "CMF_Val",
            "Alpha_%",
            "Ind_Neto",
            "Impulso",
        ]
        cols_scan = list(scanner_df.columns)
        cols_presentes = [c for c in cols_numericas if c in cuadro_ind.columns]

        # Join interno por Ticker para que UN solo menú de filtros/ordenamientos
        # (colocado sobre el título '1. Escáner de Volúmenes...') afecte a ambas tablas
        # manteniendo el mismo conjunto de activos y el mismo orden en la UI.
        cols_extra_diag = [c for c in cols_presentes if c not in cols_scan]
        if "Ticker" in scanner_df.columns and "Ticker" in cuadro_ind.columns:
            df_s_tmp = scanner_df.copy()
            df_s_tmp["_tk_join"] = df_s_tmp["Ticker"].astype(str).str.strip().str.upper()
            df_d_tmp = cuadro_ind[["Ticker"] + cols_extra_diag].copy()
            df_d_tmp["_tk_join"] = df_d_tmp["Ticker"].astype(str).str.strip().str.upper()
            df_d_tmp = df_d_tmp.drop_duplicates(subset=["_tk_join"], keep="first")
            df_join = df_s_tmp.merge(
                df_d_tmp.drop(columns=["Ticker"]),
                on="_tk_join",
                how="left",
                sort=False,
            )
            # Incluir cualquier ticker presente solo en cuadro_ind (si existiera)
            tks_en_scan = set(df_s_tmp["_tk_join"].tolist())
            solo_diag = cuadro_ind[
                ~cuadro_ind["Ticker"].astype(str).str.strip().str.upper().isin(tks_en_scan)
            ]
            if not solo_diag.empty:
                df_extra = solo_diag[cols_presentes].copy()
                df_extra["_tk_join"] = df_extra["Ticker"].astype(str).str.strip().str.upper()
                df_join = pd.concat([df_join, df_extra], ignore_index=True, sort=False)
            df_join = df_join.drop(columns=["_tk_join"], errors="ignore")
        else:
            df_join = pd.concat(
                [
                    scanner_df.reset_index(drop=True),
                    cuadro_ind[cols_extra_diag].reset_index(drop=True),
                ],
                axis=1,
            )

        cols_join = [c for c in (cols_scan + cols_extra_diag) if c in df_join.columns]
        etq_join = {
            "Regimen": "Régimen",
            "Ext_ATR": "Dist. VWAP",
            "Plus_DI": "+DI",
            "Minus_DI": "-DI",
            "CHOP_14": "CHOP",
            "ER_10": "ER",
            "Cierre_Vela_%": "Cierre Vela %",
        }
        render_controles_tabla(
            df_join,
            key="tab2_vol_diag",
            columnas=cols_join,
            etiquetas=etq_join,
            key_pag="tab2_vol_diag",
        )
        mask_join = evaluar_filtros_tabla(
            df_join, key="tab2_vol_diag", columnas=cols_join
        )
        df_join_vista = aplicar_orden_tabla(
            df_join.loc[mask_join], key="tab2_vol_diag", columnas=cols_join
        )
        pag_tab2 = (
            preparar_paginacion(
                len(df_join_vista),
                key="tab2_vol_diag",
                permitir_todos=False,
            )
            if not df_join_vista.empty
            else None
        )
        df_join_pag = (
            df_join_vista.iloc[pag_tab2["inicio"] : pag_tab2["fin"]]
            if pag_tab2 is not None
            else df_join_vista
        )
        df_scan_pag = df_join_pag[[c for c in cols_scan if c in df_join_pag.columns]]
        df_diag_pag = df_join_pag[[c for c in cols_presentes if c in df_join_pag.columns]]

        st.subheader("📊 Escáner de volumen y flujo institucional (apertura y RVOL)")
        config_num_scanner = {
            "Ticker": st.column_config.TextColumn("Ticker", help=AYUDA_COLUMNAS_TABLA["Ticker"]),
            "Sesion": st.column_config.TextColumn("Sesión", help=AYUDA_COLUMNAS_TABLA["Sesion"]),
            "Precio": st.column_config.NumberColumn(
                "Precio", format="%.2f", help=AYUDA_COLUMNAS_TABLA["Precio"]
            ),
            "Var_Dia_%": st.column_config.NumberColumn(
                "Var. día %", format="%.2f", help=AYUDA_COLUMNAS_TABLA["Var_Dia_%"]
            ),
            "RVOL_Apertura": st.column_config.NumberColumn(
                "RVOL apertura", format="%.2f", help=AYUDA_COLUMNAS_TABLA["RVOL_Apertura"]
            ),
            "RVOL_Actual": st.column_config.NumberColumn(
                "RVOL actual", format="%.2f", help=AYUDA_COLUMNAS_TABLA["RVOL_Actual"]
            ),
            "Rango_ORB_%": st.column_config.NumberColumn(
                "Rango ORB %", format="%.2f", help=AYUDA_COLUMNAS_TABLA["Rango_ORB_%"]
            ),
            "Score_Actividad": st.column_config.NumberColumn(
                "Score actividad", format="%.2f", help=AYUDA_COLUMNAS_TABLA["Score_Actividad"]
            ),
        }
        if pag_tab2 is None:
            st.info("Ningún activo cumple los filtros actuales.")
        else:
            with contenedor_sin_orden_cabecera("tab2_scanner_vol"):
                st.dataframe(
                    df_scan_pag,
                    column_config=config_num_scanner,
                    width="stretch",
                    hide_index=True,
                )

        st.divider()

        st.subheader("🔢 Diagnóstico numérico")
        if isinstance(params, dict):
            _cfg_r_diag = resolver_config_r_calibracion(params)
            _etq_r_diag = _cfg_r_diag["etiqueta_r"]
            _lbl_esp_diag = f"Espacio ({_etq_r_diag})"
            _help_esp_diag = (
                f"Camino libre en múltiplos de **R** hacia **{_etq_r_diag}** antes del próximo soporte/resistencia clave "
                f"(1R calculado con **{_cfg_r_diag['metodo_sl']}** · Ratio R:R de **💼 Gestión de Riesgo**)."
                if _cfg_r_diag["gestion_riesgo_activa"]
                else (
                    f"Camino libre en múltiplos de **R** hacia **{_etq_r_diag}** antes del próximo soporte/resistencia clave "
                    f"(Gestión de Riesgo desactivada: **+R** tomado de **Objetivo (+R)** y **1R** con **{_cfg_r_diag['metodo_sl']}** en **4️⃣ Señales y Calibración**)."
                )
            )
        else:
            _lbl_esp_diag = "Espacio"
            _help_esp_diag = AYUDA_COLUMNAS_TABLA["Espacio"]
        config_num_diag = {
            "Ticker": st.column_config.TextColumn("Ticker", help=AYUDA_COLUMNAS_TABLA["Ticker"]),
            "Marco": st.column_config.TextColumn("Marco", help=AYUDA_COLUMNAS_TABLA["Marco"]),
            "Hora_NY": st.column_config.TextColumn("Hora NY", help=AYUDA_COLUMNAS_TABLA["Hora_NY"]),
            "Regimen": st.column_config.TextColumn("Régimen", help=AYUDA_COLUMNAS_TABLA["Regimen"]),
            "Espacio": st.column_config.TextColumn(
                _lbl_esp_diag, width="medium", help=_help_esp_diag
            ),
            "Precio": st.column_config.NumberColumn(
                "Precio", format="%.2f", help=AYUDA_COLUMNAS_TABLA["Precio"]
            ),
            "Volumen": st.column_config.NumberColumn(
                "Volumen", format="%d", help=AYUDA_COLUMNAS_TABLA["Volumen"]
            ),
            "VWAP": st.column_config.NumberColumn(
                "VWAP", format="%.2f", help=AYUDA_COLUMNAS_TABLA["VWAP"]
            ),
            "ATR": st.column_config.NumberColumn(
                "ATR", format="$%.2f", help=AYUDA_COLUMNAS_TABLA["ATR"]
            ),
            "Ext_ATR": st.column_config.NumberColumn(
                "Dist. VWAP", format="%+.2f ATR", help=AYUDA_COLUMNAS_TABLA["Ext_ATR"]
            ),
            "EMA_9": st.column_config.NumberColumn(
                "EMA_9", format="%.2f", help=AYUDA_COLUMNAS_TABLA["EMA_9"]
            ),
            "EMA_21": st.column_config.NumberColumn(
                "EMA_21", format="%.2f", help=AYUDA_COLUMNAS_TABLA["EMA_21"]
            ),
            "SuperTrend": st.column_config.TextColumn(
                "SuperTrend", help=AYUDA_COLUMNAS_TABLA["SuperTrend"]
            ),
            "BB_%B": st.column_config.NumberColumn(
                "BB %B", format="%.2f", help=AYUDA_COLUMNAS_TABLA["BB_%B"]
            ),
            "RSI_Val": st.column_config.NumberColumn(
                "RSI", format="%.2f", help=AYUDA_COLUMNAS_TABLA["RSI_Val"]
            ),
            "ADX_Val": st.column_config.NumberColumn(
                "ADX", format="%.2f", help=AYUDA_COLUMNAS_TABLA["ADX_Val"]
            ),
            "Plus_DI": st.column_config.NumberColumn(
                "+DI", format="%.1f", help=AYUDA_COLUMNAS_TABLA["Plus_DI"]
            ),
            "Minus_DI": st.column_config.NumberColumn(
                "-DI", format="%.1f", help=AYUDA_COLUMNAS_TABLA["Minus_DI"]
            ),
            "CHOP_14": st.column_config.NumberColumn(
                "CHOP", format="%.1f", help=AYUDA_COLUMNAS_TABLA["CHOP_14"]
            ),
            "ER_10": st.column_config.NumberColumn(
                "ER", format="%.2f", help=AYUDA_COLUMNAS_TABLA["ER_10"]
            ),
            "Cierre_Vela_%": st.column_config.NumberColumn(
                "Cierre Vela %", format="%.0f%%", help=AYUDA_COLUMNAS_TABLA["Cierre_Vela_%"]
            ),
            "CMF_Val": st.column_config.NumberColumn(
                "CMF", format="%.2f", help=AYUDA_COLUMNAS_TABLA["CMF_Val"]
            ),
            "Alpha_%": st.column_config.NumberColumn(
                "Alpha %", format="%.2f", help=AYUDA_COLUMNAS_TABLA["Alpha_%"]
            ),
            "Ind_Neto": st.column_config.NumberColumn(
                "Ind. neto", format="%d", help=AYUDA_COLUMNAS_TABLA["Ind_Neto"]
            ),
            "Impulso": st.column_config.TextColumn(
                "Impulso", width="medium", help=AYUDA_COLUMNAS_TABLA["Impulso"]
            ),
        }
        if pag_tab2 is None:
            st.info("Ningún activo cumple los filtros actuales.")
        else:
            with contenedor_sin_orden_cabecera("tab2_diag_num"):
                st.dataframe(
                    df_diag_pag,
                    column_config=config_num_diag,
                    width="stretch",
                    hide_index=True,
                )
            render_barra_paginacion(pag_tab2, etiqueta_items="activos")
            render_barra_guardar_cache_tabla(
                df_join_pag,
                df_join_vista,
                key="tab2_vol_diag",
                etiqueta_origen="Volúmenes y Diagnóstico",
            )

    COLUMNAS_RESUMEN_GRAFICO = [
        "Regimen",
        "Setup",
        "Divergencia",
        "Ext_ATR",
        "Espacio",
        "R_Espacio",
        "Impulso",
        "RVOL",
        "ATR",
        "Confluencia",
        "Prob_1R",
        "Veredicto",
    ]

    @classmethod
    def construir_fila_resumen_grafico(
        cls,
        cuadro_est: pd.DataFrame | None,
        ticker: str,
        modelo_calibracion: dict | None = None,
    ) -> pd.DataFrame:
        """Construye una tabla de una fila con estructura, volatilidad, confluencia y veredicto."""
        if (
            not isinstance(cuadro_est, pd.DataFrame)
            or cuadro_est.empty
            or "Ticker" not in cuadro_est.columns
        ):
            return pd.DataFrame()

        ticker_norm = str(ticker).strip().upper()
        mascara = (
            cuadro_est["Ticker"].astype(str).str.strip().str.upper() == ticker_norm
        )
        filas = cuadro_est.loc[mascara]
        if filas.empty:
            return pd.DataFrame()

        fila = filas.iloc[[0]].copy()
        if "Setup" in fila.columns:
            fila["Setup"] = fila.apply(TabDecisionView.etiqueta_setup, axis=1)
        if "Regimen" in fila.columns:
            fila["Regimen"] = fila.apply(TabDecisionView.etiqueta_regimen, axis=1)
        if "Confluencia" not in fila.columns and "Score_Total" in fila.columns:
            fila["Confluencia"] = fila["Score_Total"]
        if "Confluencia" in fila.columns:
            fila["Prob_1R"] = TabDecisionView.formatear_prob_exito(
                CalibradorProbabilidad.modelo_para_senal(
                    modelo_calibracion,
                    str(fila["Ticker"].iloc[0]) if "Ticker" in fila.columns else "",
                    fila["Veredicto"].iloc[0] if "Veredicto" in fila.columns else None,
                    fila["Confluencia"].iloc[0],
                ),
                fila["Confluencia"].iloc[0],
            )

        def _fmt_usd(valor) -> str:
            try:
                num = float(valor)
            except (TypeError, ValueError):
                return "-"
            if not math.isfinite(num) or num <= 0.0:
                return "-"
            return f"${num:,.2f}"

        # Cuadros antiguos (p. ej. publicados por el motor antes del cambio) no traen estas columnas.
        if "Espacio" in fila.columns:
            fila["R_Espacio"] = (
                fila["R_Espacio"].map(_fmt_usd) if "R_Espacio" in fila.columns else "-"
            )
            # Solo en esta pestaña: el Espacio lleva su equivalente en dólares ("0.3R (Máx. Pre) - $0.12").
            if "Espacio_USD" in fila.columns:
                # Espacio en R con 3 decimales (distancia exacta en $ ÷ 1R), para que cuadre con el monto.
                if "R_Espacio" in filas.columns:
                    textos_esp = []
                    for txt, dist, r_val in zip(
                        fila["Espacio"].astype(str),
                        pd.to_numeric(fila["Espacio_USD"], errors="coerce"),
                        pd.to_numeric(filas["R_Espacio"].iloc[[0]], errors="coerce"),
                    ):
                        if (
                            pd.notna(dist) and pd.notna(r_val) and float(r_val) > 0.0
                            and re.search(r"\d+(?:\.\d+)?R \(", txt)
                        ):
                            room_3 = float(dist) / float(r_val)
                            txt = re.sub(r"\d+(?:\.\d+)?R \(", f"{room_3:.3f}R (", txt, count=1)
                        textos_esp.append(txt)
                    fila["Espacio"] = textos_esp
                esp_usd = fila["Espacio_USD"].map(_fmt_usd)
                fila["Espacio"] = [
                    f"{txt} - {usd}" if (usd != "-" and str(txt).strip() not in ("", "-")) else txt
                    for txt, usd in zip(fila["Espacio"].astype(str), esp_usd)
                ]

        cols_presentes = [c for c in cls.COLUMNAS_RESUMEN_GRAFICO if c in fila.columns]
        if not cols_presentes:
            return pd.DataFrame()
        return fila[cols_presentes].reset_index(drop=True)

    @classmethod
    def _render_resumen_activo_grafico(
        cls,
        cuadro_est: pd.DataFrame | None,
        ticker: str,
        params: dict | None = None,
        modelo_calibracion: dict | None = None,
    ) -> None:
        df_resumen = cls.construir_fila_resumen_grafico(
            cuadro_est, ticker, modelo_calibracion=modelo_calibracion
        )
        if df_resumen.empty:
            return
        marco_res = str((params or {}).get("marco", ""))
        if "Divergencia" in df_resumen.columns and (
            marco_res not in tuple(getattr(config, "DIVERGENCIA_MARCOS_VISIBLES", ("5m",)))
            or not bool((params or {}).get("deteccion_divergencia_activa", True))
        ):
            df_resumen = df_resumen.drop(columns=["Divergencia"])

        cfg_params = params if isinstance(params, dict) else {}
        umbral_espacio_pct = float(cfg_params.get("espacio_min_tp_pct", 50.0))
        umbral_espacio_atr = float(cfg_params.get("espacio_min_atr", 1.50))

        estilo = df_resumen.style
        if "Regimen" in df_resumen.columns:
            estilo = estilo.map(TabDecisionView._estilizar_regimen, subset=["Regimen"])
        if "Divergencia" in df_resumen.columns:
            estilo = estilo.map(TabDecisionView._estilizar_divergencia, subset=["Divergencia"])
        if "Espacio" in df_resumen.columns:
            estilo = estilo.map(
                lambda v: TabDecisionView._estilizar_espacio(
                    str(v).split(" - $", 1)[0], umbral_espacio_pct, umbral_espacio_atr
                ),
                subset=["Espacio"],
            )
        if "Prob_1R" in df_resumen.columns:
            estilo = estilo.map(
                TabDecisionView._estilizar_prob_exito, subset=["Prob_1R"]
            )
        if "Veredicto" in df_resumen.columns:
            estilo = estilo.map(
                TabDecisionView._estilizar_veredicto, subset=["Veredicto"]
            )

        cfg_r_res = resolver_config_r_calibracion(cfg_params)
        etq_r_esp_res = cfg_r_res["etiqueta_r"]
        etq_r_res = (
            formatear_etiqueta_r(modelo_calibracion.get("objetivo_r"))
            if isinstance(modelo_calibracion, dict) and modelo_calibracion.get("objetivo_r") is not None
            else cfg_r_res["etiqueta_r"]
        )
        metodo_sl_res = (
            str(modelo_calibracion.get("metodo_sl"))
            if isinstance(modelo_calibracion, dict) and modelo_calibracion.get("metodo_sl")
            else cfg_r_res["metodo_sl"]
        )
        etq_metodo_res = formatear_metodo_sl_corto(metodo_sl_res)
        help_esp_res = (
            f"Camino libre en múltiplos de **R** hacia **{etq_r_esp_res}** antes del próximo soporte/resistencia clave "
            f"(1R calculado con **{cfg_r_res['metodo_sl']}** · Ratio R:R de **💼 Gestión de Riesgo**)."
            if cfg_r_res["gestion_riesgo_activa"]
            else (
                f"Camino libre en múltiplos de **R** hacia **{etq_r_esp_res}** antes del próximo soporte/resistencia clave "
                f"(Gestión de Riesgo desactivada: **+R** tomado de **Objetivo (+R)** y **1R** con **{cfg_r_res['metodo_sl']}** en **4️⃣ Señales y Calibración**)."
            )
        )
        help_esp_res += (
            " Tras el guion va el mismo espacio en **dólares por acción** (Espacio en R × R). "
            "Si es **Libre** sin ningún obstáculo delante, no se muestra monto. El ORB High/Low solo "
            "cuenta como obstáculo si está activada **Incluir ORB High/Low como obstáculos** en el sidebar."
        )
        help_prob_res = (
            f"Probabilidad calibrada de alcanzar **{etq_r_res}** antes de **-1R** "
            f"(1R calculado con **{cfg_r_res['metodo_sl']}** · Ratio R:R de **💼 Gestión de Riesgo**)."
            if cfg_r_res["gestion_riesgo_activa"]
            else (
                f"Probabilidad calibrada de alcanzar **{etq_r_res}** antes de **-1R** "
                f"(Gestión de Riesgo desactivada: **+R** tomado de **Objetivo (+R)** y **1R** con **{cfg_r_res['metodo_sl']}** en **4️⃣ Señales y Calibración**)."
            )
        )
        config_resumen = {
            "Regimen": st.column_config.TextColumn("Régimen", help=AYUDA_COLUMNAS_TABLA["Regimen"]),
            "Setup": st.column_config.TextColumn("Setup", help=AYUDA_COLUMNAS_TABLA["Setup"]),
            "Divergencia": st.column_config.TextColumn(
                "Divergencia", help=AYUDA_COLUMNAS_TABLA["Divergencia"]
            ),
            "Ext_ATR": st.column_config.NumberColumn(
                "Dist. VWAP", format="%+.2f ATR", help=AYUDA_COLUMNAS_TABLA["Ext_ATR"]
            ),
            "Espacio": st.column_config.TextColumn(
                f"Espacio ({etq_r_esp_res})", width="medium", help=help_esp_res
            ),
            "R_Espacio": st.column_config.TextColumn(
                "R",
                help=(
                    "1R: distancia en dólares por acción entre el precio y el Stop Loss "
                    f"(calculado con **{cfg_r_res['metodo_sl']}**). Es la unidad con la que se mide el **Espacio**."
                ),
            ),
            "Impulso": st.column_config.TextColumn(
                "Impulso", width="medium", help=AYUDA_COLUMNAS_TABLA["Impulso"]
            ),
            "RVOL": st.column_config.NumberColumn(
                "RVOL", format="%.2f", help=AYUDA_COLUMNAS_TABLA["RVOL"]
            ),
            "ATR": st.column_config.NumberColumn(
                "ATR", format="$%.2f", help=AYUDA_COLUMNAS_TABLA["ATR"]
            ),
            "Confluencia": st.column_config.NumberColumn(
                "Confluencia", format="%.2f", help=AYUDA_COLUMNAS_TABLA["Confluencia"]
            ),
            "Prob_1R": st.column_config.TextColumn(
                f"Prob. Éxito ({etq_r_res} · {etq_metodo_res})",
                help=help_prob_res,
            ),
            "Veredicto": st.column_config.TextColumn(
                "Veredicto", help=AYUDA_COLUMNAS_TABLA["Veredicto"]
            ),
        }

        with contenedor_sin_orden_cabecera("tab3_resumen_grafico"):
            st.dataframe(
                estilo,
                column_config=config_resumen,
                width="stretch",
                hide_index=True,
            )

    _DIAS_ES = ("lun", "mar", "mié", "jue", "vie", "sáb", "dom")

    @classmethod
    def _render_confluencia_ema(
        cls,
        advisor,
        ticker: str,
        marco: str,
        datos_mtf: dict,
        es_swing: bool,
        hora_desde,
        cuadro_est: pd.DataFrame | None,
        params: dict | None,
        rev_velas: str | None = None,
    ) -> None:
        """Gráfico inferior: Confluencia de cada vela y su EMA (periodo elegible)."""
        if advisor is None:
            st.caption("La Confluencia por vela estará disponible cuando termine la evaluación del tablero.")
            return
        # Periodo fijo (config.CONFLUENCIA_EMA_PERIODO = 9): igual que la columna Confluencia (EMA).
        periodo = max(2, int(getattr(config, "CONFLUENCIA_EMA_PERIODO", 9)))
        conf_actual = None
        if isinstance(cuadro_est, pd.DataFrame) and "Ticker" in cuadro_est.columns:
            col_c = "Confluencia" if "Confluencia" in cuadro_est.columns else "Score_Total"
            if col_c in cuadro_est.columns:
                fila = cuadro_est.loc[
                    cuadro_est["Ticker"].astype(str).str.strip().str.upper()
                    == str(ticker).strip().upper()
                ]
                if not fila.empty:
                    conf_actual = pd.to_numeric(fila[col_c].iloc[0], errors="coerce")
                    conf_actual = float(conf_actual) if pd.notna(conf_actual) else None
        try:
            datos_tk = datos_mtf.get(ticker) or {}
            df_marco = datos_tk.get(marco)
            if not isinstance(df_marco, pd.DataFrame) or df_marco.empty:
                st.caption("No hay velas suficientes para calcular la Confluencia.")
                return
            df_visibles = IntradayChartsView.recortar_velas_visibles(df_marco, es_swing, hora_desde, 120)
            # Caché por sesión: solo se recalcula si cambian las velas, el activo, el marco, la vista o el periodo.
            clave = (
                str(ticker), str(marco), len(df_marco), str(df_marco.index[-1]),
                str(df_visibles.index[0]), str(df_visibles.index[-1]), periodo, id(advisor), conf_actual,
            )
            cache = st.session_state.get("_tab3_cache_conf_ema")
            if isinstance(cache, tuple) and cache[0] == clave:
                df_conf = cache[1]
            else:
                spy = datos_mtf.get("SPY") or {}
                df_spy = spy.get(marco) if isinstance(spy, dict) else None
                df_conf = IntradayChartsView.confluencia_por_vela(
                    advisor, ticker, marco, datos_tk, df_spy, es_swing, df_visibles, periodo, conf_actual
                )
                st.session_state["_tab3_cache_conf_ema"] = (clave, df_conf)
            if df_conf.empty:
                st.caption("No hay velas suficientes para calcular la Confluencia.")
                return
            umbral = float((params or {}).get("umbral_veredicto", getattr(advisor, "umbral_veredicto", 7.0)))
            st.plotly_chart(
                IntradayChartsView.alinear_con_precio(
                    IntradayChartsView.graficar_confluencia_ema(df_conf, ticker, marco, periodo, umbral),
                    uirevision=rev_velas,
                ),
                width="stretch",
                config=CONFIG_PANEL_INFERIOR,
            )
            st.caption(
                "Línea fina: Confluencia de cada vela (mismo cálculo que el Impulso; la última coincide con la tabla). "
                "La EMA coincide con la columna Confluencia (EMA) de 1️⃣ Radar y Decisión. Línea gruesa: su EMA, verde por encima de 0 y roja por debajo. "
                "Líneas punteadas: umbral del veredicto."
            )
        except Exception as exc:
            st.caption(f"No se pudo calcular la Confluencia por vela: {exc}")

    @staticmethod
    def _fuera_horario_regular(av: dict) -> bool:
        """True si el aviso es de una vela intradía fuera de la sesión regular (09:30–16:00 NY)."""
        if av.get("swing"):
            return False
        try:
            ts = pd.Timestamp(av.get("ts"))
        except (TypeError, ValueError):
            return False
        if pd.isna(ts):
            return False
        ts = ts.tz_localize("America/New_York") if ts.tzinfo is None else ts.tz_convert("America/New_York")
        hm = ts.hour * 60 + ts.minute
        return ts.weekday() >= 5 or hm < 9 * 60 + 30 or hm >= 16 * 60

    @staticmethod
    def _velas_desde(df: pd.DataFrame | None, ts: pd.Timestamp) -> int | None:
        """Velas del DataFrame transcurridas desde `ts` (0 = la vela del quiebre es la última)."""
        if not isinstance(df, pd.DataFrame) or df.empty or not isinstance(df.index, pd.DatetimeIndex):
            return None
        idx = df.index
        ts_cmp = ts
        if idx.tz is not None and ts_cmp.tzinfo is None:
            ts_cmp = ts_cmp.tz_localize(idx.tz)
        elif idx.tz is None and ts_cmp.tzinfo is not None:
            ts_cmp = ts_cmp.tz_localize(None)
        pos = int(idx.searchsorted(ts_cmp, side="left"))
        if pos >= len(idx):
            return None
        return len(idx) - 1 - pos

    @staticmethod
    def _posterior_a_ultima_vela(df: pd.DataFrame | None, ts: pd.Timestamp) -> bool:
        """True si `ts` es posterior a la última vela del DataFrame (p. ej. un aviso visto en vivo
        cuando el Modo Replay está en un instante anterior): ese aviso aún no ha ocurrido."""
        if not isinstance(df, pd.DataFrame) or df.empty or not isinstance(df.index, pd.DatetimeIndex):
            return False
        try:
            ult = pd.Timestamp(df.index[-1])
            ts_cmp = pd.Timestamp(ts)
            if ult.tzinfo is not None and ts_cmp.tzinfo is None:
                ts_cmp = ts_cmp.tz_localize(ult.tzinfo)
            elif ult.tzinfo is None and ts_cmp.tzinfo is not None:
                ts_cmp = ts_cmp.tz_localize(None)
            return ts_cmp > ult
        except Exception:
            return False

    # Velas sin ver la divergencia tras las que una nueva aparición cuenta como otro aviso.
    _DIV_VELAS_CONTINUIDAD = 3
    _RE_DIVERGENCIA = re.compile(r"Giro\s*([↑↓])(?:\s*en\s*\$([\d,]+(?:\.\d+)?))?")

    @classmethod
    def _render_avisos_niveles_htf(
        cls,
        marco: str,
        datos_mtf: dict | None,
        activos_visibles=None,
    ) -> None:
        """Avisos informativos de máximo/mínimo del día, semana o mes anterior cerca del precio
        ("Resistencia 1D cerca en $X"). Se recalculan en cada actualización: aparecen mientras el nivel
        esté a ≤ 3 ATR (velas del marco activo) y desaparecen solos al alejarse. Con ✕ se ocultan
        hasta el día siguiente (en esta sesión). No indican dirección: el precio no rebota más en estos
        niveles que en otros sitios (simulado), solo avisan de que hay una referencia importante cerca."""
        if str(marco) not in NIVELES_HTF_MARCOS or not isinstance(datos_mtf, dict):
            return
        cerrados: set = st.session_state.setdefault("tab3_niveles_htf_cerrados", set())
        for tk in [str(t).strip().upper() for t in (activos_visibles or [])]:
            try:
                cercanos = niveles_htf_cercanos(datos_mtf.get(tk), marco)
            except Exception:
                continue
            for nv in cercanos:
                clave = f"{tk}|{'+'.join(nv['marcos'])}|{nv['nivel']:.4f}|{nv['fecha']}"
                if clave in cerrados:
                    continue
                es_res = nv["tipo"] == "Resistencia"
                color = "#ef5350" if es_res else "#26a69a"
                fondo = "rgba(239,83,80,0.12)" if es_res else "rgba(38,166,154,0.12)"
                marcos_txt = "·".join(nv["marcos"])
                nombres_txt = " / ".join(nv["nombres"])
                if nv["distancia_atr"] < 0.05:
                    dist_txt = "el precio está <b>en el nivel</b>"
                else:
                    arriba_abajo = "arriba" if es_res else "abajo"
                    dist_txt = (
                        f"a <b>${nv['distancia']:,.2f}</b> {arriba_abajo} "
                        f"({nv['distancia_pct']:.2f}% · {nv['distancia_atr']:.1f} ATR)"
                    )
                col_txt, col_x = st.columns([30, 1], vertical_alignment="center")
                with col_txt:
                    st.markdown(
                        "<div style='font-size:0.82rem;padding:3px 10px;border-radius:6px;"
                        f"border-left:4px solid {color};background:{fondo};'>"
                        f"🧱 <b>{html.escape(str(tk))}</b> ({html.escape(str(marco))}) · <b>{nv['tipo']} {marcos_txt}</b> cerca en "
                        f"<b>${nv['nivel']:,.2f}</b> ({nombres_txt}) · {dist_txt}</div>",
                        unsafe_allow_html=True,
                    )
                with col_x:
                    def _cerrar_nivel(clave=clave):
                        st.session_state.setdefault("tab3_niveles_htf_cerrados", set()).add(clave)

                    st.button(
                        "✕", key=f"cerrar_niv_{clave}", help="Ocultar este aviso hasta mañana",
                        on_click=_cerrar_nivel,
                    )

    @classmethod
    def _render_avisos_divergencia(
        cls,
        cuadro_est: pd.DataFrame | None,
        marco: str,
        datos_mtf: dict | None,
        es_swing: bool,
        activos_visibles=None,
        solo_horario_regular: bool = False,
        divergencia_activa: bool = True,
    ) -> None:
        """Avisos de posible divergencia (columna Divergencia), igual que los de quiebre brusco: uno por
        episodio y activo, acumulativos, del marco activo y de los activos del modo elegido. Una divergencia
        que sigue marcándose vela tras vela es el MISMO aviso (se actualiza su nivel); si desaparece más de
        3 velas y vuelve, es un aviso nuevo. Cada uno queda hasta que se cierra o pasan 30 velas desde
        la primera vez que se vio. Los cerrados se guardan en disco."""
        if not divergencia_activa:
            # Detección de divergencia apagada en Ajustes Avanzados: no se muestran y se descartan
            # los que quedaron guardados en la sesión.
            st.session_state.pop("tab3_avisos_divergencia", None)
            return
        if str(marco) not in tuple(getattr(config, "DIVERGENCIA_MARCOS_VISIBLES", ("5m",))):
            return
        avisos = st.session_state.setdefault("tab3_avisos_divergencia", {})
        if "tab3_divergencias_cerradas" not in st.session_state:
            st.session_state["tab3_divergencias_cerradas"] = cargar_divergencias_cerradas_disco()
        cerradas: dict = st.session_state["tab3_divergencias_cerradas"]

        def _df(tk: str, mc: str):
            if not isinstance(datos_mtf, dict):
                return None
            return (datos_mtf.get(tk) or {}).get(mc)

        # 1) Recoger las divergencias actuales del marco activo.
        cerradas_cambio = False
        if (
            isinstance(cuadro_est, pd.DataFrame)
            and not cuadro_est.empty
            and {"Ticker", "Divergencia"}.issubset(cuadro_est.columns)
        ):
            for tk, texto in zip(
                cuadro_est["Ticker"].astype(str).str.strip().str.upper(),
                cuadro_est["Divergencia"].astype(str),
            ):
                m = cls._RE_DIVERGENCIA.search(texto)
                if not m:
                    continue
                df_tk = _df(tk, marco)
                if not isinstance(df_tk, pd.DataFrame) or df_tk.empty:
                    continue
                ts_ahora = pd.Timestamp(df_tk.index[-1])
                ts_txt = ts_ahora.strftime("%Y-%m-%d %H:%M")
                direccion = m.group(1)
                nivel = float(m.group(2).replace(",", "")) if m.group(2) else None
                base = f"{tk}|{marco}|{direccion}"

                # ¿Sigue un episodio que el usuario ya cerró? Entonces no se vuelve a mostrar.
                ult_cerr = cerradas.get(base)
                if ult_cerr:
                    va = cls._velas_desde(df_tk, pd.Timestamp(ult_cerr))
                    if va is not None and va <= cls._DIV_VELAS_CONTINUIDAD:
                        if ult_cerr != ts_txt:
                            cerradas[base] = ts_txt
                            cerradas_cambio = True
                        continue

                # ¿Sigue un episodio abierto? Se actualiza en lugar de crear otro aviso.
                abierto = next(
                    (
                        k for k, av in avisos.items()
                        if k.startswith(base + "|")
                        and not cls._posterior_a_ultima_vela(df_tk, av["ts"])
                        and (cls._velas_desde(df_tk, av["ultimo"]) or 0) <= cls._DIV_VELAS_CONTINUIDAD
                    ),
                    None,
                )
                if abierto is not None:
                    avisos[abierto]["ultimo"] = ts_ahora
                    if nivel is not None:
                        avisos[abierto]["nivel"] = nivel
                    avisos[abierto]["texto"] = texto.strip()
                    continue
                avisos[f"{base}|{ts_txt}"] = {
                    "ticker": tk,
                    "marco": marco,
                    "dir": direccion,
                    "ts": ts_ahora,
                    "ultimo": ts_ahora,
                    "nivel": nivel,
                    "texto": texto.strip(),
                    "swing": bool(es_swing),
                }
        if cerradas_cambio:
            guardar_divergencias_cerradas_disco(cerradas)

        if not avisos:
            return

        # 2) Caducar (30 velas desde la primera aparición) y filtrar por marco y activos visibles.
        visibles = (
            {str(t).strip().upper() for t in activos_visibles}
            if activos_visibles is not None
            else None
        )
        filas = []
        for clave, av in list(avisos.items()):
            if solo_horario_regular and cls._fuera_horario_regular(av):
                continue
            df_av = _df(av["ticker"], av["marco"])
            velas_atras = cls._velas_desde(df_av, av["ts"])
            if velas_atras is not None and velas_atras >= QUIEBRES_VENTANA_VELAS:
                avisos.pop(clave, None)
                continue
            if cls._posterior_a_ultima_vela(df_av, av["ts"]):
                # Aviso de un instante posterior (se retrocedió en Modo Replay): aún no ha ocurrido.
                # Se descarta; si se vuelve a avanzar hasta su hora, se detecta de nuevo.
                avisos.pop(clave, None)
                continue
            if av["marco"] != marco:
                continue
            if visibles is not None and av["ticker"] not in visibles:
                continue
            activa = (cls._velas_desde(df_av, av["ultimo"]) or 0) == 0
            filas.append((av, velas_atras, activa, clave))
        if not filas:
            return

        filas.sort(key=lambda f: f[0]["ts"], reverse=True)
        for av, velas_atras, activa, clave in filas:
            ts = av["ts"]
            dia = cls._DIAS_ES[ts.weekday()]
            cuando = (
                f"{dia} {ts.strftime('%d/%m/%Y')}"
                if av["swing"]
                else f"{dia} {ts.strftime('%d/%m/%Y')} · {ts.strftime('%H:%M')}"
            )
            sentido = "a la baja" if av["dir"] == "↓" else "al alza"
            nivel_txt = f" en <b>${av['nivel']:,.2f}</b>" if av.get("nivel") is not None else ""
            m_niv = re.search(r"\(nivel ([^)]*)\)", str(av.get("texto", "")))
            if m_niv:
                nivel_txt += f" (nivel {m_niv.group(1)})"
            hace = (
                f" · hace {velas_atras} vela{'s' if velas_atras != 1 else ''}"
                if velas_atras is not None
                else ""
            )
            estado = " · <i>sigue activa</i>" if activa else " · <i>ya no se marca</i>"
            col_txt, col_x = st.columns([30, 1], vertical_alignment="center")
            with col_txt:
                st.markdown(
                    "<div style='font-size:0.82rem;padding:3px 10px;border-radius:6px;"
                    "border-left:4px solid #c084fc;background:rgba(192,132,252,0.12);'>"
                    f"🔀 <b>{html.escape(str(av['ticker']))}</b> ({html.escape(str(av['marco']))}) · Posible divergencia: giro {av['dir']} "
                    f"{sentido}{nivel_txt} · <b>{cuando}</b>{hace}{estado}</div>",
                    unsafe_allow_html=True,
                )
            with col_x:
                # Callback en vez de st.rerun(): se aplica antes de la siguiente ejecución, sin cortarla a
                # medias, así el resto de la pestaña (gráficos y selector inferior) no se reinicia.
                def _cerrar_div(clave=clave, ultimo=av["ultimo"]):
                    cerr = st.session_state.setdefault("tab3_divergencias_cerradas", {})
                    cerr[clave.rsplit("|", 1)[0]] = pd.Timestamp(ultimo).strftime("%Y-%m-%d %H:%M")
                    st.session_state.setdefault("tab3_avisos_divergencia", {}).pop(clave, None)
                    guardar_divergencias_cerradas_disco(cerr)

                st.button("✕", key=f"cerrar_div_{clave}", help="Cerrar este aviso", on_click=_cerrar_div)

    @classmethod
    def _render_avisos_quiebre_impulso(
        cls,
        cuadro_est: pd.DataFrame | None,
        marco: str,
        datos_mtf: dict | None,
        es_swing: bool,
        activos_visibles=None,
        solo_horario_regular: bool = False,
        desaceleracion_activa: bool = True,
    ) -> None:
        """Avisos pequeños sobre la gráfica, uno por cada quiebre brusco de Impulso de CUALQUIER activo
        del escáner (no solo el de la gráfica). Se guardan en la sesión, así que siguen visibles aunque se
        cambie de activo. Solo se muestran los del marco activo y los de `activos_visibles` (los activos del modo
        elegido: Favoritos, Lista personalizada o Todos), aunque se recogen los de todos. Cada uno queda hasta que el usuario lo cierra o hasta que pasan
        30 velas de su marco desde el quiebre."""
        if not desaceleracion_activa:
            # Sin el estado DESACELERANDO no hay máquina de estados que los genere: no se muestran
            # y se descartan los que quedaron guardados en la sesión de cuando estaba activo.
            st.session_state.pop("tab3_avisos_quiebre", None)
            return
        avisos = st.session_state.setdefault("tab3_avisos_quiebre", {})
        if "tab3_quiebres_cerrados" not in st.session_state:
            # Los cerrados se guardan en disco para que no reaparezcan al recargar la página.
            st.session_state["tab3_quiebres_cerrados"] = cargar_quiebres_cerrados_disco()
        cerrados = st.session_state["tab3_quiebres_cerrados"]

        # 1) Recoger quiebres nuevos de todos los activos del marco activo.
        if (
            isinstance(cuadro_est, pd.DataFrame)
            and not cuadro_est.empty
            and {"Ticker", "Quiebres_Impulso"}.issubset(cuadro_est.columns)
        ):
            for tk, texto in zip(
                cuadro_est["Ticker"].astype(str).str.strip().str.upper(),
                cuadro_est["Quiebres_Impulso"].astype(str),
            ):
                texto = texto.strip()
                if not texto or texto.lower() == "nan":
                    continue
                for parte in texto.split(";"):
                    if "|" not in parte:
                        continue
                    hora_txt, desde = parte.split("|", 1)
                    clave = f"{tk}|{marco}|{hora_txt}"
                    if clave in cerrados or clave in avisos:
                        continue
                    try:
                        ts = pd.Timestamp(hora_txt)
                    except (TypeError, ValueError):
                        continue
                    avisos[clave] = {
                        "ticker": tk,
                        "marco": marco,
                        "ts": ts,
                        "desde": desde.strip(),
                        "swing": bool(es_swing),
                    }

        if not avisos:
            return

        # 2) Calcular antigüedad en velas de su propio marco y descartar los que pasaron de 30.
        visibles = (
            {str(t).strip().upper() for t in activos_visibles}
            if activos_visibles is not None
            else None
        )
        filas = []
        for clave, av in list(avisos.items()):
            if solo_horario_regular and cls._fuera_horario_regular(av):
                continue
            df_av = None
            if isinstance(datos_mtf, dict):
                df_av = (datos_mtf.get(av["ticker"]) or {}).get(av["marco"])
            velas_atras = cls._velas_desde(df_av, av["ts"])
            if velas_atras is not None and velas_atras >= QUIEBRES_VENTANA_VELAS:
                avisos.pop(clave, None)
                continue
            if cls._posterior_a_ultima_vela(df_av, av["ts"]):
                # Aviso de un instante posterior (se retrocedió en Modo Replay): aún no ha ocurrido.
                # Se descarta; si se vuelve a avanzar hasta su hora, se detecta de nuevo.
                avisos.pop(clave, None)
                continue
            if visibles is not None and av["ticker"] not in visibles:
                continue
            # Solo los quiebres del marco temporal que se está viendo (los de otros marcos se guardan
            # y vuelven a mostrarse al regresar a su marco, si siguen dentro de sus 30 velas).
            if av["marco"] != marco:
                continue
            # Solo los quiebres del marco que se está viendo (los demás se guardan y vuelven al cambiar de marco).
            if av["marco"] != marco:
                continue
            filas.append((av, velas_atras, clave))
        if not filas:
            return

        filas.sort(key=lambda f: f[0]["ts"], reverse=True)
        for av, velas_atras, clave in filas:
            ts = av["ts"]
            dia = cls._DIAS_ES[ts.weekday()]
            cuando = (
                f"{dia} {ts.strftime('%d/%m/%Y')}"
                if av["swing"]
                else f"{dia} {ts.strftime('%d/%m/%Y')} · {ts.strftime('%H:%M')}"
            )
            flecha = "▲" if av["desde"] == "COMPRA" else "▼"
            hace = (
                f" · hace {velas_atras} vela{'s' if velas_atras != 1 else ''}"
                if velas_atras is not None
                else ""
            )
            col_txt, col_x = st.columns([30, 1], vertical_alignment="center")
            with col_txt:
                st.markdown(
                    "<div style='font-size:0.82rem;padding:3px 10px;border-radius:6px;"
                    "border-left:4px solid #f59e0b;background:rgba(245,158,11,0.12);'>"
                    f"⚡ <b>{html.escape(str(av['ticker']))}</b> ({html.escape(str(av['marco']))}) · Quiebre brusco de Impulso · "
                    f"{flecha} {av['desde']} → NEUTRAL · <b>{cuando}</b>{hace}</div>",
                    unsafe_allow_html=True,
                )
            with col_x:
                def _cerrar_quiebre(clave=clave):
                    cerr = st.session_state.setdefault("tab3_quiebres_cerrados", set())
                    cerr.add(clave)
                    st.session_state.setdefault("tab3_avisos_quiebre", {}).pop(clave, None)
                    guardar_quiebres_cerrados_disco(cerr)

                st.button("✕", key=f"cerrar_quiebre_{clave}", help="Cerrar este aviso", on_click=_cerrar_quiebre)

    @classmethod
    def _render_avisos_desaceleracion(
        cls,
        cuadro_est: pd.DataFrame | None,
        marco: str,
        datos_mtf: dict | None,
        es_swing: bool,
        activos_visibles=None,
        solo_horario_regular: bool = False,
        desaceleracion_activa: bool = True,
    ) -> None:
        """Avisos de COMPRA/VENTA DESACELERANDO (columna Impulso: "Frenando"), con el mismo comportamiento
        que los de divergencia: uno por tramo y activo, acumulativos, del marco activo y de los activos del
        modo elegido. Mientras el activo siga desacelerando es el MISMO aviso ("sigue activa"); si sale y
        vuelve a entrar, es uno nuevo. Cada uno queda hasta que se cierra o pasan 30 velas desde que empezó.
        Los cerrados se guardan en disco."""
        if not desaceleracion_activa:
            # Sin el estado DESACELERANDO no hay máquina de estados que los genere: no se muestran
            # y se descartan los que quedaron guardados en la sesión de cuando estaba activo.
            st.session_state.pop("tab3_avisos_desac", None)
            return
        avisos = st.session_state.setdefault("tab3_avisos_desac", {})
        if "tab3_desac_cerradas" not in st.session_state:
            st.session_state["tab3_desac_cerradas"] = cargar_desaceleraciones_cerradas_disco()
        cerradas = st.session_state["tab3_desac_cerradas"]

        # 1) Recoger / actualizar los tramos de todos los activos del marco activo.
        if (
            isinstance(cuadro_est, pd.DataFrame)
            and not cuadro_est.empty
            and {"Ticker", "Desac_Impulso"}.issubset(cuadro_est.columns)
        ):
            for tk, texto in zip(
                cuadro_est["Ticker"].astype(str).str.strip().str.upper(),
                cuadro_est["Desac_Impulso"].astype(str),
            ):
                texto = texto.strip()
                if not texto or texto.lower() == "nan":
                    continue
                for parte in texto.split(";"):
                    campos = parte.split("|")
                    if len(campos) < 5:
                        continue
                    ini_txt, fin_txt, estado, precio_txt, activa_txt = campos[:5]
                    clave = f"{tk}|{marco}|{estado.strip()}|{ini_txt}"
                    if clave in cerradas:
                        continue
                    try:
                        ts_ini = pd.Timestamp(ini_txt)
                        ts_fin = pd.Timestamp(fin_txt)
                        precio = float(precio_txt)
                    except (TypeError, ValueError):
                        continue
                    av = avisos.setdefault(
                        clave,
                        {
                            "ticker": tk,
                            "marco": marco,
                            "ts": ts_ini,
                            "estado": estado.strip(),
                            "precio": precio,
                            "swing": bool(es_swing),
                        },
                    )
                    av["fin"] = ts_fin
                    av["activa"] = activa_txt.strip() == "1"
                    # 6º campo (opcional): la estructura de la tendencia se rompió durante el tramo.
                    av["estructura"] = len(campos) >= 6 and campos[5].strip() == "1"

        if not avisos:
            return

        # 2) Antigüedad en velas de su marco; fuera los que pasaron de 30 velas desde que empezaron.
        visibles = (
            {str(t).strip().upper() for t in activos_visibles}
            if activos_visibles is not None
            else None
        )
        filas = []
        for clave, av in list(avisos.items()):
            if solo_horario_regular and cls._fuera_horario_regular(av):
                continue
            df_av = None
            if isinstance(datos_mtf, dict):
                df_av = (datos_mtf.get(av["ticker"]) or {}).get(av["marco"])
            velas_atras = cls._velas_desde(df_av, av["ts"])
            if velas_atras is not None and velas_atras >= QUIEBRES_VENTANA_VELAS:
                avisos.pop(clave, None)
                continue
            if cls._posterior_a_ultima_vela(df_av, av["ts"]):
                # Aviso de un instante posterior (se retrocedió en Modo Replay): aún no ha ocurrido.
                # Se descarta; si se vuelve a avanzar hasta su hora, se detecta de nuevo.
                avisos.pop(clave, None)
                continue
            if visibles is not None and av["ticker"] not in visibles:
                continue
            if av["marco"] != marco:
                continue
            # Sigue activa solo si el tramo llega hasta la última vela de su activo.
            if df_av is not None and len(df_av) and av.get("fin") is not None:
                try:
                    if pd.Timestamp(df_av.index[-1]).strftime("%Y-%m-%d %H:%M") != pd.Timestamp(av["fin"]).strftime("%Y-%m-%d %H:%M"):
                        av["activa"] = False
                except Exception:
                    pass
            filas.append((av, velas_atras, clave))
        if not filas:
            return

        filas.sort(key=lambda f: f[0]["ts"], reverse=True)
        for av, velas_atras, clave in filas:
            ts = av["ts"]
            dia = cls._DIAS_ES[ts.weekday()]
            cuando = (
                f"{dia} {ts.strftime('%d/%m/%Y')}"
                if av["swing"]
                else f"{dia} {ts.strftime('%d/%m/%Y')} · {ts.strftime('%H:%M')}"
            )
            es_compra = av["estado"].startswith("COMPRA")
            flecha = "▲" if es_compra else "▼"
            texto_estado = "Compra desacelerando" if es_compra else "Venta desacelerando"
            precio_txt = (
                f" en <b>${av['precio']:,.2f}</b>"
                if isinstance(av.get("precio"), float) and math.isfinite(av["precio"])
                else ""
            )
            hace = (
                f" · hace {velas_atras} vela{'s' if velas_atras != 1 else ''}"
                if velas_atras is not None
                else ""
            )
            estado_txt = " · <i>sigue activa</i>" if av.get("activa") else " · <i>ya no se marca</i>"
            # Con la estructura rota el aviso es más fiable (en 5m la tendencia siguió ~1 de cada 4 veces).
            estructura_txt = " · 🧱 <b>Estructura rota</b>" if av.get("estructura") else ""
            col_txt, col_x = st.columns([30, 1], vertical_alignment="center")
            with col_txt:
                st.markdown(
                    "<div style='font-size:0.82rem;padding:3px 10px;border-radius:6px;"
                    "border-left:4px solid #f97316;background:rgba(249,115,22,0.14);'>"
                    f"🐢 <b>{html.escape(str(av['ticker']))}</b> ({html.escape(str(av['marco']))}) · Impulso frenando: {flecha} {texto_estado}"
                    f"{precio_txt} · <b>{cuando}</b>{hace}{estructura_txt}{estado_txt}</div>",
                    unsafe_allow_html=True,
                )
            with col_x:
                def _cerrar_desac(clave=clave):
                    cerr = st.session_state.setdefault("tab3_desac_cerradas", set())
                    cerr.add(clave)
                    st.session_state.setdefault("tab3_avisos_desac", {}).pop(clave, None)
                    guardar_desaceleraciones_cerradas_disco(cerr)

                st.button("✕", key=f"cerrar_desac_{clave}", help="Cerrar este aviso", on_click=_cerrar_desac)

    @classmethod
    def _render_control_velas_visibles(
        cls, df_marco: pd.DataFrame, es_swing: bool, marco: str
    ) -> tuple | None:
        """Elige sesión y hora de inicio y de fin del gráfico, en pasos del propio marco.

        Solo cambia la vista: indicadores y señales se calculan con todo el histórico.
        Devuelve (fecha, "HH:MM") o (fecha, "HH:MM", fecha_fin, "HH:MM_fin"); None si es swing.
        """
        if es_swing:
            return None
        sesiones = IntradayChartsView.sesiones_velas(df_marco)
        if not sesiones:
            return None

        def _etq_sesion(i: int, fecha) -> str:
            base = f"{cls._DIAS_ES[fecha.weekday()]} {fecha.strftime('%d/%m')}"
            return f"Hoy · {base}" if i == 0 else base

        etq_sesiones = [_etq_sesion(i, f) for i, f in enumerate(sesiones)]
        opciones_ses = etq_sesiones
        ayuda_vista = (
            "Solo cambia la **vista**: VWAP, EMAs, SuperTrend, Squeeze, ATR y las señales "
            "se siguen calculando con todo el histórico del marco."
        )

        # Sesión: "Hoy" se recuerda como relativo (sigue siempre a la sesión más reciente);
        # cualquier otro día se recuerda por su FECHA exacta, para que al empezar un día nuevo
        # el gráfico no se corra una sesión y se pierda el primer día elegido.
        # En la URL (t3sd): 1 = Hoy; AAAAMMDD = fecha fija; 2..999 = formato antiguo (sesiones atrás).
        mem_ses = "_mem_tab3_sesion"
        sesion_mem = st.session_state.get(mem_ses)
        if sesion_mem is None:
            atras_viejo = st.session_state.get("_mem_tab3_sesion_atras")
            qp_val = _leer_mapa_ui_qp().get("t3sd")
            if atras_viejo is not None:
                sesion_mem = "hoy" if int(atras_viejo) == 0 else sesiones[min(int(atras_viejo), len(sesiones) - 1)]
            elif qp_val is not None and qp_val >= 19000101:
                try:
                    sesion_mem = dt_date(qp_val // 10000, (qp_val // 100) % 100, qp_val % 100)
                except ValueError:
                    sesion_mem = "hoy"
            elif qp_val is not None and qp_val >= 2:
                sesion_mem = sesiones[min(qp_val - 1, len(sesiones) - 1)]
            else:
                sesion_mem = "hoy"
            st.session_state[mem_ses] = sesion_mem

        if sesion_mem == "hoy":
            idx_ses = 0
        elif sesion_mem in sesiones:
            idx_ses = sesiones.index(sesion_mem)
        else:
            # La fecha ya no está en los datos: la sesión disponible más cercana posterior,
            # o la más antigua si todas son posteriores.
            posteriores = [f for f in sesiones if f >= sesion_mem]
            idx_ses = sesiones.index(min(posteriores)) if posteriores else 0

        col_ses, col_hora, col_ses_fin, col_hora_fin = st.columns(4)
        with col_ses:
            eleccion_ses = st.selectbox(
                "Mostrar desde la sesión:",
                options=opciones_ses,
                index=idx_ses,
                help="Día desde el que empieza el gráfico (sigue hasta la última vela). " + ayuda_vista,
            )
        idx_elegido = etq_sesiones.index(eleccion_ses)
        if idx_elegido != idx_ses:
            # El usuario cambió la sesión a mano.
            sesion_nueva = "hoy" if idx_elegido == 0 else sesiones[idx_elegido]
            st.session_state[mem_ses] = sesion_nueva
            _guardar_estado_ui_qp(
                "t3sd",
                1 if sesion_nueva == "hoy"
                else int(sesion_nueva.strftime("%Y%m%d")),
            )

        fecha_sel = sesiones[idx_elegido]
        horas = IntradayChartsView.horas_velas_sesion(df_marco, fecha_sel)
        if not horas:
            return None

        mem_key = "_mem_tab3_hora_desde"
        hora_mem = st.session_state.get(mem_key)
        if hora_mem is None:
            min_qp = _leer_mapa_ui_qp().get("t3hd")
            hora_mem = (
                f"{min_qp // 60:02d}:{min_qp % 60:02d}"
                if (min_qp is not None and min_qp < 24 * 60)
                else "09:30"
            )
        if hora_mem in horas:
            idx = horas.index(hora_mem)
        else:
            # Hora que no existe en este marco (p. ej. 09:35 en 15m): la vela anterior más cercana.
            previas = [h for h in horas if h <= str(hora_mem)]
            idx = horas.index(previas[-1]) if previas else 0

        with col_hora:
            eleccion = st.selectbox(
                f"Desde la hora ({marco}):",
                options=horas,
                index=idx,
                help=(
                    "Hora de la sesión elegida desde la que se dibuja, en pasos del marco activo "
                    "(5m → 09:30, 09:35, 09:40…). " + ayuda_vista
                ),
            )
        if eleccion != st.session_state.get(mem_key):
            st.session_state[mem_key] = eleccion
            hh, mm = eleccion.split(":")
            _guardar_estado_ui_qp("t3hd", int(hh) * 60 + int(mm))

        # ---- Fin de la vista: sesión y hora HASTA las que se dibuja ----
        # Solo sesiones iguales o posteriores a la de inicio. "Hoy" + "Última vela" es lo de
        # siempre (sigue la vela más reciente). En la URL: t3ss (1 = Hoy, AAAAMMDD = fecha fija)
        # y t3hh (9999 = última vela, si no minutos desde medianoche).
        sesiones_fin = sesiones[: idx_elegido + 1]
        etq_fin = etq_sesiones[: idx_elegido + 1]
        mem_ses_fin = "_mem_tab3_sesion_hasta"
        ses_fin_mem = st.session_state.get(mem_ses_fin)
        if ses_fin_mem is None:
            qp_val = _leer_mapa_ui_qp().get("t3ss")
            ses_fin_mem = "hoy"
            if qp_val is not None and qp_val >= 19000101:
                try:
                    ses_fin_mem = dt_date(qp_val // 10000, (qp_val // 100) % 100, qp_val % 100)
                except ValueError:
                    ses_fin_mem = "hoy"
            st.session_state[mem_ses_fin] = ses_fin_mem

        if ses_fin_mem == "hoy":
            idx_fin = 0
        elif ses_fin_mem in sesiones_fin:
            idx_fin = sesiones_fin.index(ses_fin_mem)
        elif ses_fin_mem < fecha_sel:
            idx_fin = len(sesiones_fin) - 1  # anterior al inicio: se ajusta a la sesión de inicio
        else:
            anteriores = [f for f in sesiones_fin if f <= ses_fin_mem]
            idx_fin = sesiones_fin.index(max(anteriores)) if anteriores else 0

        with col_ses_fin:
            eleccion_fin = st.selectbox(
                "Hasta la sesión:",
                options=etq_fin,
                index=idx_fin,
                help="Día en el que termina el gráfico. " + ayuda_vista,
            )
        idx_fin_elegido = etq_fin.index(eleccion_fin)
        if idx_fin_elegido != idx_fin:
            ses_fin_nueva = "hoy" if idx_fin_elegido == 0 else sesiones_fin[idx_fin_elegido]
            st.session_state[mem_ses_fin] = ses_fin_nueva
            _guardar_estado_ui_qp(
                "t3ss",
                1 if ses_fin_nueva == "hoy" else int(ses_fin_nueva.strftime("%Y%m%d")),
            )

        fecha_fin = sesiones_fin[idx_fin_elegido]
        horas_fin = IntradayChartsView.horas_velas_sesion(df_marco, fecha_fin)
        if fecha_fin == fecha_sel:
            horas_fin = [h for h in horas_fin if h >= eleccion]
        ULTIMA = "Última vela"
        opciones_hora_fin = [ULTIMA] + horas_fin

        mem_hora_fin = "_mem_tab3_hora_hasta"
        hora_fin_mem = st.session_state.get(mem_hora_fin)
        if hora_fin_mem is None:
            min_qp = _leer_mapa_ui_qp().get("t3hh")
            hora_fin_mem = (
                f"{min_qp // 60:02d}:{min_qp % 60:02d}"
                if (min_qp is not None and min_qp < 24 * 60)
                else ULTIMA
            )
        if hora_fin_mem in opciones_hora_fin:
            idx_hf = opciones_hora_fin.index(hora_fin_mem)
        else:
            # Hora inexistente en este marco: la vela anterior más cercana (o la primera válida).
            previas = [h for h in horas_fin if h <= str(hora_fin_mem)]
            idx_hf = opciones_hora_fin.index(previas[-1]) if previas else (1 if horas_fin else 0)

        with col_hora_fin:
            eleccion_hf = st.selectbox(
                f"Hasta la hora ({marco}):",
                options=opciones_hora_fin,
                index=idx_hf,
                help=(
                    "Última vela que se dibuja de la sesión final. «Última vela» sigue siempre "
                    "a la vela más reciente. " + ayuda_vista
                ),
            )
        if eleccion_hf != st.session_state.get(mem_hora_fin):
            st.session_state[mem_hora_fin] = eleccion_hf
            if eleccion_hf == ULTIMA:
                _guardar_estado_ui_qp("t3hh", 9999)
            else:
                hh, mm = eleccion_hf.split(":")
                _guardar_estado_ui_qp("t3hh", int(hh) * 60 + int(mm))

        if eleccion_hf == ULTIMA:
            if fecha_fin == sesiones[0]:
                return (fecha_sel, eleccion)
            return (fecha_sel, eleccion, fecha_fin, "23:59")
        return (fecha_sel, eleccion, fecha_fin, eleccion_hf)

    @staticmethod
    def _preparar_seleccion_estable(key: str, mem_key: str, opciones: list[str]):
        """Fija el activo del selector antes de dibujarlo, sin perder la elección del usuario.

        La elección se guarda aparte (`_pref_<key>`) y solo cambia cuando el usuario elige otro
        activo. Si en una recarga ese activo falta un momento en los datos (descarga parcial,
        cambio de marco…), se muestra el primero de la lista SIN olvidar la elección, y se
        vuelve a ella en cuanto reaparece. Devuelve el callback `on_change` del selector.
        """
        pref_key = f"_pref_{key}"
        # También se guarda en la URL (?g_tk=ORCL) para sobrevivir a F5 / refrescar la página.
        qp_name = {
            "ticker_grafico_activo": "g_tk",
            "ticker_grafico_fav_activo": "g_fav",
            "ticker_grafico_lista_activo": "g_lst",
        }.get(key, f"g_{key}")
        pref = st.session_state.get(pref_key)
        if pref is None:
            pref = st.session_state.get(key, st.session_state.get(mem_key))
            if pref is None:
                try:
                    pref = st.query_params.get(qp_name) or None
                except Exception:
                    pref = None
            if pref is None:
                # Al reiniciar la app se abre una pestaña nueva sin la URL: usar la última elección guardada.
                pref = cargar_preferencias_grafico_disco().get(key) or None
            if pref is not None:
                st.session_state[pref_key] = pref
        actual = st.session_state.get(key)
        if pref in opciones:
            if actual != pref:
                st.session_state[key] = pref
        elif actual not in opciones and opciones:
            st.session_state[key] = opciones[0]

        def _guardar_eleccion() -> None:
            val = st.session_state.get(key)
            st.session_state[pref_key] = val
            try:
                if val:
                    st.query_params[qp_name] = str(val)
            except Exception:
                pass
            guardar_preferencia_grafico_disco(key, val)

        return _guardar_eleccion

    @classmethod
    def render_grafico_velas(
        cls,
        datos_mtf: dict,
        marco_activo: str,
        es_swing: bool,
        posiciones_abiertas: list[dict] | None = None,
        cuadro_est: pd.DataFrame | None = None,
        params: dict | None = None,
        modelo_calibracion: dict | None = None,
        advisor=None,
    ):
        st.subheader("Inspección Visual de Estructura")
        opciones_grafico = [
            t
            for t in datos_mtf.keys()
            if marco_activo in datos_mtf[t] and not datos_mtf[t][marco_activo].empty
        ]
        if not opciones_grafico:
            st.info(
                f"No hay datos disponibles para graficar en el marco {marco_activo}."
            )
            return

        # El modo elegido también se guarda en disco (al reiniciar la app la URL nueva no lo trae).
        if "_mem_tab3_modo_sel_grafico" not in st.session_state and "tab3_modo_sel_grafico" not in st.session_state:
            modo_disco = cargar_preferencias_grafico_disco().get("tab3_modo_sel_grafico")
            if modo_disco in ("Todos los activos", "Favoritos", "Lista personalizada"):
                st.session_state["_mem_tab3_modo_sel_grafico"] = modo_disco
        modo_sel_grafico = radio_persistente(
            "Modo de selección de activo:",
            options=["Todos los activos", "Favoritos", "Lista personalizada"],
            key="tab3_modo_sel_grafico",
            short_id="t3m",
            horizontal=True,
            default_index=0,
        )

        if modo_sel_grafico == "Favoritos":
            cfg_p = params if isinstance(params, dict) else {}
            favs_raw = st.session_state.get(
                "multiselect_favoritos_ejecucion",
                st.session_state.get(
                    "favoritos_ejecucion",
                    cfg_p.get("favoritos_ejecucion", []),
                ),
            )
            favoritos_graf = [
                t
                for t in dict.fromkeys(
                    str(x).strip().upper() for x in (favs_raw or []) if str(x).strip()
                )
                if t in opciones_grafico
            ]
            if not favoritos_graf:
                st.info(
                    "No tienes activos en **⭐ Favoritos** disponibles en este marco temporal. "
                    "Puedes agregarlos en **1️⃣ Radar y Decisión**."
                )
                return
            activos_avisos = list(favoritos_graf)

            cb_fav = cls._preparar_seleccion_estable(
                "ticker_grafico_fav_activo", "_mem_ticker_grafico_fav_activo", favoritos_graf
            )

            if len(favoritos_graf) <= 12:
                ticker_chart = st.radio(
                    "Selecciona el Activo de Favoritos:",
                    options=favoritos_graf,
                    horizontal=True,
                    key="ticker_grafico_fav_activo",
                    on_change=cb_fav,
                )
            else:
                ticker_chart = st.selectbox(
                    "Selecciona el Activo de Favoritos:",
                    options=favoritos_graf,
                    key="ticker_grafico_fav_activo",
                    on_change=cb_fav,
                )
            st.session_state["_mem_ticker_grafico_fav_activo"] = ticker_chart
        elif modo_sel_grafico == "Lista personalizada":
            if "_mem_tab3_lista_grafico_sel" not in st.session_state:
                tks_disk_t3, act_disk_t3 = cargar_lista_ui_desde_disco("tab3_grafico")
                st.session_state["_mem_tab3_lista_grafico_sel"] = list(tks_disk_t3)
                if act_disk_t3:
                    st.session_state["_mem_ticker_grafico_lista_activo"] = act_disk_t3
                st.session_state["_disk_tab3_lista_sig"] = (tuple(tks_disk_t3), act_disk_t3)

            origen_lista = (
                st.session_state.get("tab3_lista_grafico_sel")
                if "tab3_lista_grafico_sel" in st.session_state
                else st.session_state.get("_mem_tab3_lista_grafico_sel", [])
            )
            prev_lista = [t for t in (origen_lista or []) if t in opciones_grafico]
            if (
                "tab3_lista_grafico_sel" not in st.session_state
                or prev_lista != list(st.session_state.get("tab3_lista_grafico_sel") or [])
            ):
                st.session_state["tab3_lista_grafico_sel"] = prev_lista

            def _persistir_lista_tab3_cb() -> None:
                tks_n = list(st.session_state.get("tab3_lista_grafico_sel") or [])
                act_n = str(st.session_state.get("_mem_ticker_grafico_lista_activo") or "")
                if act_n not in tks_n:
                    act_n = tks_n[0] if tks_n else ""
                st.session_state["_mem_tab3_lista_grafico_sel"] = tks_n
                st.session_state["_mem_ticker_grafico_lista_activo"] = act_n
                guardar_lista_ui_en_disco("tab3_grafico", tks_n, activo=act_n)
                st.session_state["_disk_tab3_lista_sig"] = (tuple(tks_n), act_n)

            precargar_campo_cache(
                "tab3_lista_grafico_sel",
                opciones=opciones_grafico,
                mirror_keys=("_mem_tab3_lista_grafico_sel",),
                callback_post=_persistir_lista_tab3_cb,
            )
            c_ml, c_mc = st.columns([5.2, 0.45], vertical_alignment="bottom")
            lista_sel = c_ml.multiselect(
                "Lista de activos para graficar:",
                options=opciones_grafico,
                key="tab3_lista_grafico_sel",
                placeholder="Elige activos o pulsa 📋 para cargar desde tu caché...",
            )
            st.session_state["_mem_tab3_lista_grafico_sel"] = list(lista_sel)
            render_boton_cargar_cache(
                c_mc,
                key="btn_cache_load_tab3_lista",
                destino_widget_key="tab3_lista_grafico_sel",
                modo="multiselect",
                opciones=opciones_grafico,
                mirror_keys=("_mem_tab3_lista_grafico_sel",),
                callback_post=_persistir_lista_tab3_cb,
            )

            if not lista_sel:
                sig_vacia = ((), "")
                if st.session_state.get("_disk_tab3_lista_sig") != sig_vacia:
                    guardar_lista_ui_en_disco("tab3_grafico", [], activo="")
                    st.session_state["_disk_tab3_lista_sig"] = sig_vacia
                st.info(
                    "Selecciona uno o más activos en la lista o pulsa **📋** para cargarlos desde tu memoria caché."
                )
                return
            activos_avisos = list(lista_sel)

            cb_lista = cls._preparar_seleccion_estable(
                "ticker_grafico_lista_activo", "_mem_ticker_grafico_lista_activo", lista_sel
            )

            if len(lista_sel) <= 12:
                ticker_chart = st.radio(
                    "Selecciona el Activo de la lista:",
                    options=lista_sel,
                    horizontal=True,
                    key="ticker_grafico_lista_activo",
                    on_change=cb_lista,
                )
            else:
                ticker_chart = st.selectbox(
                    "Selecciona el Activo de la lista:",
                    options=lista_sel,
                    key="ticker_grafico_lista_activo",
                    on_change=cb_lista,
                )
            st.session_state["_mem_ticker_grafico_lista_activo"] = ticker_chart
            sig_act = (tuple(lista_sel), str(ticker_chart or ""))
            if st.session_state.get("_disk_tab3_lista_sig") != sig_act:
                guardar_lista_ui_en_disco("tab3_grafico", lista_sel, activo=str(ticker_chart or ""))
                st.session_state["_disk_tab3_lista_sig"] = sig_act
        else:
            activos_avisos = list(opciones_grafico)
            cb_all = cls._preparar_seleccion_estable(
                "ticker_grafico_activo", "_mem_ticker_grafico_activo", opciones_grafico
            )
            ticker_chart = st.selectbox(
                "Selecciona el Activo:",
                options=opciones_grafico,
                key="ticker_grafico_activo",
                on_change=cb_all,
            )
            st.session_state["_mem_ticker_grafico_activo"] = ticker_chart

        # Guardar en disco el modo y el activo mirado (solo cuando cambian) para restaurarlos al reiniciar.
        clave_tk = {
            "Favoritos": "ticker_grafico_fav_activo",
            "Lista personalizada": "ticker_grafico_lista_activo",
        }.get(modo_sel_grafico, "ticker_grafico_activo")
        sig_pref = (str(modo_sel_grafico), clave_tk, str(ticker_chart or ""))
        if st.session_state.get("_disk_pref_grafico_sig") != sig_pref:
            guardar_preferencia_grafico_disco("tab3_modo_sel_grafico", modo_sel_grafico)
            # Si el activo preferido aún no está disponible (p. ej. al arrancar, antes de cargar todos los
            # datos) se muestra otro temporalmente: no sobrescribir la preferencia guardada con ese.
            pref_tk = st.session_state.get(f"_pref_{clave_tk}")
            if pref_tk in (None, "", ticker_chart):
                guardar_preferencia_grafico_disco(clave_tk, ticker_chart)
            st.session_state["_disk_pref_grafico_sig"] = sig_pref

        cls._render_resumen_activo_grafico(
            cuadro_est=cuadro_est,
            ticker=ticker_chart,
            params=params,
            modelo_calibracion=modelo_calibracion,
        )

        orb_h = None
        orb_l = None
        if (
            not es_swing
            and "5m" in datos_mtf[ticker_chart]
            and not datos_mtf[ticker_chart]["5m"].empty
        ):
            df_5m_hoy = datos_mtf[ticker_chart]["5m"]
            fechas_5m = (
                df_5m_hoy["Fecha"]
                if "Fecha" in df_5m_hoy.columns
                else pd.Series(df_5m_hoy.index.date, index=df_5m_hoy.index)
            )
            ultima_fecha = fechas_5m.max()
            orb_df = df_5m_hoy[fechas_5m == ultima_fecha].between_time("09:30", "09:44")
            if not orb_df.empty:
                orb_h = float(orb_df["High"].max())
                orb_l = float(orb_df["Low"].min())

        niveles_clave = MultiTimeframeIntradayAdvisor.extraer_niveles_clave(
            datos_mtf.get(ticker_chart),
            marco=marco_activo,
        )

        posiciones_ticker = [
            p
            for p in (posiciones_abiertas or [])
            if str(p.get("ticker", "")).strip().upper() == str(ticker_chart).strip().upper()
        ]
        hora_desde = cls._render_control_velas_visibles(
            datos_mtf[ticker_chart][marco_activo], es_swing, marco_activo
        )
        # Casilla "Avisar de máx./mín. 1D·1W·1M cerca" (persistente, activa por defecto).
        if "tab3_avisos_niveles_htf" not in st.session_state:
            st.session_state["tab3_avisos_niveles_htf"] = (
                cargar_preferencias_grafico_disco().get("tab3_avisos_niveles_htf", "1") == "1"
            )

        # Con la casilla 🧱 activa, los mismos niveles del aviso se dibujan también en la gráfica.
        niveles_htf_graf = []
        if str(marco_activo) in NIVELES_HTF_MARCOS and st.session_state.get("tab3_avisos_niveles_htf"):
            try:
                niveles_htf_graf = niveles_htf_cercanos(datos_mtf.get(ticker_chart), marco_activo)
            except Exception:
                niveles_htf_graf = []
        # Casilla "Perfil de volumen" (persistente, desactivada por defecto). Solo en marcos intradía.
        if "tab3_perfil_volumen" not in st.session_state:
            st.session_state["tab3_perfil_volumen"] = (
                cargar_preferencias_grafico_disco().get("tab3_perfil_volumen", "0") == "1"
            )
        perfil_graf = None
        if st.session_state.get("tab3_perfil_volumen"):
            # Perfil de las velas que se dibujan (mismo recorte que graficar_velas_mtf). Con velas de 5m en
            # horario normal si cubren ese rango (más preciso); si no (1D, 1W o 4h muy atrás), con las
            # velas del propio marco.
            try:
                df_marco = datos_mtf[ticker_chart][marco_activo]
                visibles = IntradayChartsView.recortar_velas_visibles(df_marco, es_swing, hora_desde)
                if not visibles.empty:
                    duracion = {
                        "5m": pd.Timedelta(minutes=5),
                        "15m": pd.Timedelta(minutes=15),
                        "1h": pd.Timedelta(hours=1),
                        "4h": pd.Timedelta(hours=4),
                        "1D": pd.Timedelta(days=1),
                        "1W": pd.Timedelta(days=7),
                    }.get(str(marco_activo), pd.Timedelta(minutes=5))
                    inicio_p = visibles.index[0]
                    fin_p = visibles.index[-1] + duracion - pd.Timedelta(minutes=1)
                    df_5m_p = (datos_mtf.get(ticker_chart) or {}).get("5m")
                    usa_5m = (
                        str(marco_activo) in ("5m", "15m", "1h", "4h")
                        and isinstance(df_5m_p, pd.DataFrame)
                        and not df_5m_p.empty
                        and df_5m_p.index[0] <= inicio_p
                    )
                    perfil_graf = perfil_volumen_sesion(
                        df_5m_p if usa_5m else df_marco,
                        inicio=inicio_p,
                        fin=fin_p,
                        horario_normal=usa_5m,
                    )
            except Exception:
                perfil_graf = None
        fig_velas = IntradayChartsView.graficar_velas_mtf(
            df=datos_mtf[ticker_chart][marco_activo],
            ticker=ticker_chart,
            marco=marco_activo,
            orb_high=orb_h,
            orb_low=orb_l,
            niveles_clave=niveles_clave,
            posiciones_ticker=posiciones_ticker,
            hora_desde=hora_desde,
            incluir_volumen=False,
            niveles_htf=niveles_htf_graf,
            perfil_volumen=perfil_graf,
        )
        # Los avisos van dentro de un contenedor fijo: al cerrar uno cambia lo de dentro, pero no la
        # posición de los gráficos de abajo, así Streamlit no los vuelve a crear (perdían zoom y estado).
        # Casilla "Permitir notificaciones del activo en vista" (persistente):
        #   marcada    -> solo los avisos del activo de la gráfica;
        #   desmarcada -> los avisos de todos los activos del grupo elegido (incluido el de la gráfica).
        if "tab3_avisos_solo_vista" not in st.session_state:
            st.session_state["tab3_avisos_solo_vista"] = (
                cargar_preferencias_grafico_disco().get("tab3_avisos_solo_vista", "0") == "1"
            )

        def _guardar_avisos_vista() -> None:
            guardar_preferencia_grafico_disco(
                "tab3_avisos_solo_vista",
                "1" if st.session_state.get("tab3_avisos_solo_vista") else "0",
            )

        # Las tres casillas en una misma fila.
        col_vista, col_niveles, col_perfil = st.columns(3)
        solo_vista = col_vista.checkbox(
            "Permitir notificaciones del activo en vista",
            key="tab3_avisos_solo_vista",
            on_change=_guardar_avisos_vista,
            help=(
                f"Marcada: solo ves los avisos de {ticker_chart} (el activo de la gráfica). "
                "Desmarcada: ves los avisos de todos los activos del grupo elegido, incluido el de la gráfica."
            ),
        )
        if solo_vista:
            activos_avisos = [str(ticker_chart).strip().upper()]

        def _guardar_avisos_niveles() -> None:
            guardar_preferencia_grafico_disco(
                "tab3_avisos_niveles_htf",
                "1" if st.session_state.get("tab3_avisos_niveles_htf") else "0",
            )

        avisos_niveles = False
        if str(marco_activo) in NIVELES_HTF_MARCOS:
            avisos_niveles = col_niveles.checkbox(
                "🧱 Avisar de máx./mín. 1D·1W·1M cerca",
                key="tab3_avisos_niveles_htf",
                on_change=_guardar_avisos_niveles,
                help=(
                    "Avisa cuando el precio está a 3 ATR o menos del máximo o mínimo del día anterior (1D), "
                    "de la semana anterior (1W) o del mes anterior (1M). Por encima del precio es Resistencia; "
                    "por debajo, Soporte. Es informativo: en las simulaciones el precio no rebota más en estos "
                    "niveles que en otros sitios, así que no indica hacia dónde irá."
                ),
            )

        def _guardar_perfil_volumen() -> None:
            guardar_preferencia_grafico_disco(
                "tab3_perfil_volumen",
                "1" if st.session_state.get("tab3_perfil_volumen") else "0",
            )

        col_perfil.checkbox(
            "📊 Perfil de volumen",
            key="tab3_perfil_volumen",
            on_change=_guardar_perfil_volumen,
            help=(
                "Muestra a la derecha de las velas cuánto volumen se negoció en cada precio en las velas que "
                "ves en la gráfica (en 5m–4h, solo horario normal 9:30–16:00, con velas de 5m). POC (amarillo) "
                "es el precio con más volumen; VAH–VAL (azul) es la zona donde se hizo el 70% del volumen. "
                "Con velas de 5m es aproximado: el volumen de cada vela se reparte entre su mínimo y su máximo."
            ),
        )

        # Los avisos van en su propio fragmento: al pulsar ✕ solo se vuelve a dibujar esta franja de
        # avisos, no todo el panel (descarga, tablas y gráficos), así el aviso se cierra al instante.
        @st.fragment
        def _franja_avisos():
            cls._render_avisos_quiebre_impulso(
                cuadro_est=cuadro_est,
                marco=marco_activo,
                datos_mtf=datos_mtf,
                es_swing=es_swing,
                activos_visibles=activos_avisos,
                solo_horario_regular=not bool((params or {}).get("horario_extendido", False)),
                desaceleracion_activa=bool((params or {}).get("deteccion_desaceleracion_activa", False)),
            )
            cls._render_avisos_divergencia(
                cuadro_est=cuadro_est,
                marco=marco_activo,
                datos_mtf=datos_mtf,
                es_swing=es_swing,
                activos_visibles=activos_avisos,
                solo_horario_regular=not bool((params or {}).get("horario_extendido", False)),
                divergencia_activa=bool((params or {}).get("deteccion_divergencia_activa", True)),
            )
            cls._render_avisos_desaceleracion(
                cuadro_est=cuadro_est,
                marco=marco_activo,
                datos_mtf=datos_mtf,
                es_swing=es_swing,
                activos_visibles=activos_avisos,
                solo_horario_regular=not bool((params or {}).get("horario_extendido", False)),
                desaceleracion_activa=bool((params or {}).get("deteccion_desaceleracion_activa", False)),
            )
            if avisos_niveles:
                cls._render_avisos_niveles_htf(
                    marco=marco_activo,
                    datos_mtf=datos_mtf,
                    activos_visibles=activos_avisos,
                )

        with st.container():
            _franja_avisos()
        st.plotly_chart(
            fig_velas,
            width="stretch",
            # Rueda del ratón = zoom y arrastrar = desplazar, como en TradingView.
            config={"scrollZoom": True, "displaylogo": False},
        )
        # Recuerda el zoom/desplazamiento del usuario al avanzar velas (⏭/⏮) o al refrescar datos.
        inyectar_conservar_vista_velas()
        # Los paneles de abajo comparten la `uirevision` de las velas para conservar el zoom al refrescar.
        rev_velas = getattr(fig_velas.layout, "uirevision", None)
        opciones_graf_inf = ["Volumen", "TTM Squeeze Momentum", "Votos por vela", "Confluencia (EMA)"]
        # Copia de la elección fuera del widget: si Streamlit descarta el estado del selector (p. ej. en
        # una recarga cortada), se restaura la última elección en vez de volver a "Volumen".
        if st.session_state.get("tab3_grafico_inferior") not in opciones_graf_inf:
            pref = st.session_state.get("_tab3_grafico_inferior_pref")
            st.session_state["tab3_grafico_inferior"] = pref if pref in opciones_graf_inf else "Volumen"
        grafico_inf = st.selectbox(
            "Gráfico inferior:",
            options=opciones_graf_inf,
            key="tab3_grafico_inferior",
        )
        st.session_state["_tab3_grafico_inferior_pref"] = grafico_inf

        if grafico_inf == "Volumen":
            st.plotly_chart(
                IntradayChartsView.alinear_con_precio(IntradayChartsView.graficar_volumen(
                    datos_mtf[ticker_chart][marco_activo],
                    ticker_chart,
                    marco_activo,
                    hora_desde=hora_desde,
                ), uirevision=rev_velas),
                width="stretch",
                config=CONFIG_PANEL_INFERIOR,
            )
            return
        if grafico_inf == "TTM Squeeze Momentum":
            st.plotly_chart(
                IntradayChartsView.alinear_con_precio(IntradayChartsView.graficar_squeeze(
                    datos_mtf[ticker_chart][marco_activo],
                    ticker_chart,
                    marco_activo,
                    hora_desde=hora_desde,
                ), uirevision=rev_velas),
                width="stretch",
                config=CONFIG_PANEL_INFERIOR,
            )
            return

        if grafico_inf == "Confluencia (EMA)":
            cls._render_confluencia_ema(
                advisor=advisor,
                ticker=ticker_chart,
                marco=marco_activo,
                datos_mtf=datos_mtf,
                es_swing=es_swing,
                hora_desde=hora_desde,
                cuadro_est=cuadro_est,
                params=params,
                rev_velas=rev_velas,
            )
            return

        # Votos por vela (mismos datos que los mapas de calor); solo se calculan si se eligen.
        try:
            p = params or {}
            kwargs_votos = dict(
                filtros_combustible_activos=p.get("filtros_combustible_activos", False),
                rvol_min_senal=p.get("rvol_min_senal", 1.10),
                rvol_min_ruptura=p.get("rvol_min_ruptura", 1.25),
                rango_orb_min_pct=p.get("rango_orb_min_pct", 0.25),
                filtro_calidad_vela=p.get("filtro_calidad_vela", True),
            )
            df_marco_votos = datos_mtf[ticker_chart][marco_activo]
            df_visibles_votos = IntradayChartsView.recortar_velas_visibles(
                df_marco_votos, es_swing, hora_desde, 120
            )
            df_5m_votos = datos_mtf[ticker_chart].get("5m")
            # Caché por sesión (como Confluencia (EMA)): solo se recalcula si cambian las velas, la vista
            # o los ajustes con los que se evalúa.
            clave_votos = (
                str(ticker_chart), str(marco_activo), es_swing,
                len(df_marco_votos), str(df_marco_votos.index[-1]) if len(df_marco_votos) else "",
                str(df_visibles_votos.index[0]) if len(df_visibles_votos) else "",
                str(df_visibles_votos.index[-1]) if len(df_visibles_votos) else "",
                len(df_5m_votos) if isinstance(df_5m_votos, pd.DataFrame) else 0,
                str(df_5m_votos.index[-1]) if isinstance(df_5m_votos, pd.DataFrame) and len(df_5m_votos) else "",
                repr(sorted(kwargs_votos.items())),
            )
            cache_votos = st.session_state.get("_tab3_cache_votos")
            if isinstance(cache_votos, tuple) and cache_votos[0] == clave_votos:
                df_votos = cache_votos[1]
            else:
                df_votos = IntradayChartsView.votos_por_vela(
                    MultiTimeframeIntradayAdvisor(**kwargs_votos),
                    df_marco_votos,
                    df_5m_votos,
                    es_swing,
                    df_visibles_votos,
                )
                st.session_state["_tab3_cache_votos"] = (clave_votos, df_votos)
            if not df_votos.empty:
                st.plotly_chart(
                    IntradayChartsView.alinear_con_precio(IntradayChartsView.graficar_barras_votos_tiempo(
                        df_votos, ticker_chart, marco_activo
                    ), uirevision=rev_velas),
                    width="stretch",
                    config=CONFIG_PANEL_INFERIOR,
                )
            else:
                st.caption("No hay velas suficientes para calcular los votos.")
        except Exception as exc:
            st.caption(f"No se pudo calcular el gráfico de votos por vela: {exc}")
