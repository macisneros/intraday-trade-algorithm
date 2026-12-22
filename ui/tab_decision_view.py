import numpy as np
import pandas as pd
import streamlit as st
import config
from advisor.calibracion_probabilidad import (
    CalibradorProbabilidad,
    formatear_etiqueta_r,
    formatear_metodo_sl_corto,
    resolver_config_r_calibracion,
)
from positions_manager import PositionManager
from sl_live_sync import (
    es_veredicto_accionable,
    obtener_parametros_sl_activos,
    recalcular_fila_ejecucion,
)
from nucleo.cuadro_ejecucion import (
    AYUDA_COLUMNAS_TABLA as _AYUDA_COLUMNAS_TABLA,
    COL_ESTRATEGIA_SETUP,
    COLUMNAS_DECISION_PRIMERO,
    calcular_equilibrio_pct,
    calcular_expectativa_r,
    construir_tabla_ejecucion,
    etiquetas_prob_y_espacio,
    etiqueta_regimen,
    etiqueta_setup,
    formatear_prob_exito,
    obtener_columnas_visibles,
    priorizar_columnas_decision,
)
from ui.sidebar_helpers import (
    expander_persistente,
    filtrar_df_por_ticker,
    filtrar_heatmaps_conjuntos_por_estados,
    normalizar_subconjuntos_hm,
    ordenar_heatmaps_por_metricas,
    paginar_tabla,
    radio_persistente,
    render_barra_filtros_mapas_calor,
)
from ui.charts_view import IntradayChartsView
from ui.sidebar_general import render_aviso_sin_vistas
from ui.table_controls import (
    aplicar_orden_tabla,
    contenedor_sin_orden_cabecera,
    evaluar_filtros_tabla,
    render_controles_tabla,
)
from ui.ticker_cache import (
    render_barra_guardar_cache_tabla,
    precargar_campo_cache,
    render_boton_cargar_cache,
)
from ui.tab_posiciones_view import (
    extraer_plan_ticker_desde_tablero,
    render_campo_tamano_posicion,
)


_TAB_DECISION_REV = 4

# Textos de ayuda de columnas: viven en nucleo/ (los usa también la API); se re-exportan aquí.
AYUDA_COLUMNAS_TABLA = _AYUDA_COLUMNAS_TABLA


class TabDecisionView:
    """Renderiza Favoritos, mapas de calor y cuadro de ejecución y sizing."""

    @staticmethod
    def _estilizar_veredicto(val: str) -> str:
        txt = str(val).strip().upper()
        if txt == "COMPRA":
            return "background-color: #00c853; color: #000000; font-weight: 800;"
        if txt == "COMPRA DESACELERANDO":
            return "background-color: #f9a825; color: #000000; font-weight: 800;"
        if txt == "VENTA":
            return "background-color: #ff1744; color: #ffffff; font-weight: 800;"
        if txt == "VENTA DESACELERANDO":
            return "background-color: #ef6c00; color: #ffffff; font-weight: 800;"
        if txt == "ESPERAR / NEUTRAL (LATERAL)":
            # Neutral por mercado sin dirección: gris azulado, distinto de los bloqueos naranjas.
            return "background-color: #3b4060; color: #dfe4ff; font-weight: 600;"
        if any(k in txt for k in ("EXTENDIDO", "LATERAL", "RECHAZO", "CERCA", "SIN CAPITAL")):
            return "background-color: #f39c12; color: #000000; font-weight: 700;"
        return "background-color: #2f3542; color: #ced6e0; font-weight: 500;"

    @staticmethod
    def _estilizar_divergencia(val: str) -> str:
        txt = str(val)
        if "Giro" in txt:
            return "color: #c084fc; font-weight: 700;"
        return ""

    @staticmethod
    def _estilizar_regimen(val: str) -> str:
        txt = str(val).strip().upper()
        if "LATERAL" in txt or "CHOP" in txt:
            return "color: #f39c12; font-weight: 700;"
        return ""

    _COL_ESTRATEGIA_SETUP = COL_ESTRATEGIA_SETUP

    @classmethod
    def etiqueta_setup(cls, fila: pd.Series) -> str:
        """Texto del Setup para mostrar (ver nucleo.cuadro_ejecucion.etiqueta_setup)."""
        return etiqueta_setup(fila)

    @staticmethod
    def etiqueta_regimen(fila: pd.Series) -> str:
        """Régimen para mostrar (ver nucleo.cuadro_ejecucion.etiqueta_regimen)."""
        return etiqueta_regimen(fila)

    @staticmethod
    def _estilizar_espacio(
        val: str,
        umbral_pct: float = 50.0,
        umbral_atr: float = 1.5,
    ) -> str:
        txt = str(val).strip()
        if txt == "Libre":
            return "color: #00c853; font-weight: 600;"
        if txt.startswith("Cerca:"):
            return "color: #f39c12; font-weight: 700;"
        if " ATR (" in txt:
            try:
                parte = txt.split(" ATR (", 1)[0].replace("Cerca:", "").strip()
                if float(parte) < umbral_atr:
                    return "color: #f39c12; font-weight: 700;"
            except (TypeError, ValueError):
                pass
        if "Choca al " in txt and "%" in txt:
            try:
                parte = txt.split("Choca al ", 1)[1].split("%", 1)[0].strip()
                if float(parte) < umbral_pct:
                    return "color: #f39c12; font-weight: 700;"
            except (TypeError, ValueError):
                pass
        return ""

    @staticmethod
    def _estilizar_macro_mult(val) -> str:
        if pd.isna(val):
            return ""
        try:
            num = float(val)
        except (TypeError, ValueError):
            return ""
        if num > 1.00:
            return "color: #2e7d32; font-weight: 700;"
        if num < 1.00:
            return "color: #c62828; font-weight: 700;"
        return ""

    @staticmethod
    def formatear_prob_exito(modelo_calibracion: dict | None, score) -> str:
        """Devuelve la probabilidad calibrada o un estado claro cuando aún no hay muestra suficiente."""
        return formatear_prob_exito(modelo_calibracion, score)

    @staticmethod
    def calcular_equilibrio_pct(objetivo_r) -> float:
        """% de acierto mínimo para no perder dinero con objetivo +R y pérdida -1R: 1 / (1 + R)."""
        return calcular_equilibrio_pct(objetivo_r)

    @staticmethod
    def calcular_expectativa_r(prob_pct: float, objetivo_r) -> float:
        """Expectativa por operación en R: p × R − (1 − p) (sin comisiones ni deslizamiento)."""
        return calcular_expectativa_r(prob_pct, objetivo_r)

    @staticmethod
    def _estilizar_prob_exito(val) -> str:
        txt = str(val or "").strip()
        if txt.startswith("⚪"):
            return "color: #90a4ae;"
        if txt.startswith("⏳"):
            return "color: #ffd54f; font-weight: 600;"
        if "EV " in txt:
            # Colorear por expectativa en R (lo que de verdad indica si la estrategia gana).
            try:
                ev = float(txt.rsplit("EV ", 1)[1].replace("R", "").strip())
            except (TypeError, ValueError, IndexError):
                ev = None
            if ev is not None:
                if ev >= 0.50:
                    return "background-color: rgba(0, 230, 118, 0.16); color: #00e676; font-weight: 800;"
                if ev >= 0.10:
                    return "color: #69f0ae; font-weight: 700;"
                if ev > -0.10:
                    return "color: #cfd8dc; font-weight: 600;"
                if ev > -0.50:
                    return "color: #ffa726; font-weight: 700;"
                return "background-color: rgba(255, 82, 82, 0.16); color: #ff5252; font-weight: 800;"
        try:
            pct = float(txt.split("%", 1)[0].strip())
        except (TypeError, ValueError):
            return ""
        if pct >= 80.0:
            return "background-color: rgba(0, 230, 118, 0.16); color: #00e676; font-weight: 800;"
        if pct >= 60.0:
            return "color: #69f0ae; font-weight: 700;"
        if pct >= 45.0:
            return "color: #cfd8dc; font-weight: 600;"
        if pct >= 25.0:
            return "color: #ffa726; font-weight: 700;"
        return "background-color: rgba(255, 82, 82, 0.16); color: #ff5252; font-weight: 800;"

    @staticmethod
    def _obtener_columnas_visibles(vistas: dict) -> list[str]:
        return obtener_columnas_visibles(vistas)

    # Columnas para decidir, en este orden, justo después del Ticker (el contexto queda a la derecha).
    _COLUMNAS_DECISION_PRIMERO = COLUMNAS_DECISION_PRIMERO

    @classmethod
    def _priorizar_columnas_decision(cls, cols: list[str]) -> list[str]:
        """Reordena para ver primero lo que hace falta para decidir sin desplazarse a la derecha."""
        return priorizar_columnas_decision(cols)

    def _render_tabla_estilizada(
        self,
        df: pd.DataFrame,
        columnas_visibles: list[str],
        config_num: dict,
        umbral_espacio_pct: float = 50.0,
        umbral_espacio_atr: float = 1.5,
        sin_limite_altura: bool = False,
        key: str | None = None,
    ):
        cols_presentes = [c for c in columnas_visibles if c in df.columns]
        df_filtrado = df[cols_presentes].copy()
        estilo = df_filtrado.style
        if "Contexto" in df_filtrado.columns:
            estilo = estilo.map(self._estilizar_macro_mult, subset=["Contexto"])
        if "Regimen" in df_filtrado.columns:
            estilo = estilo.map(self._estilizar_regimen, subset=["Regimen"])
        if "Divergencia" in df_filtrado.columns:
            estilo = estilo.map(self._estilizar_divergencia, subset=["Divergencia"])
        if "Espacio" in df_filtrado.columns:
            estilo = estilo.map(
                lambda v: self._estilizar_espacio(
                    v, umbral_espacio_pct, umbral_espacio_atr
                ),
                subset=["Espacio"],
            )
        if "Prob_1R" in df_filtrado.columns:
            estilo = estilo.map(self._estilizar_prob_exito, subset=["Prob_1R"])
        if "Veredicto" in df_filtrado.columns:
            estilo = estilo.map(self._estilizar_veredicto, subset=["Veredicto"])

        kw_extra: dict = {}
        if sin_limite_altura:
            kw_extra["height"] = "content"
        if key:
            with contenedor_sin_orden_cabecera(key):
                st.dataframe(
                    estilo,
                    column_config=config_num,
                    width="stretch",
                    hide_index=True,
                    **kw_extra,
                )
        else:
            st.dataframe(
                estilo,
                column_config=config_num,
                width="stretch",
                hide_index=True,
                **kw_extra,
            )

    def render(
        self,
        params: dict,
        datos_mtf: dict,
        cuadro_ind: pd.DataFrame,
        cuadro_est: pd.DataFrame,
        posiciones_abiertas: list[dict] | None = None,
        datos_mtf_raw: dict | None = None,
        modelo_calibracion: dict | None = None,
        limite_diario: dict | None = None,
    ):
        marco_activo = params["marco"]
        # Cálculo de la tabla (acciones, SL, TP, inversión, riesgo, R, Prob. Éxito y veredicto final):
        # vive en nucleo/ para que la API muestre exactamente lo mismo.
        try:
            from nucleo import calendario_resultados

            resultados_prox = (
                None
                if bool(params.get("modo_replay", False)) or "Ticker" not in cuadro_est.columns
                else calendario_resultados.proximos_resultados(cuadro_est["Ticker"].tolist())
            )
        except Exception:
            resultados_prox = None
        tabla_ej = construir_tabla_ejecucion(
            params=params,
            datos_mtf=datos_mtf,
            cuadro_est=cuadro_est,
            posiciones_abiertas=posiciones_abiertas,
            modelo_calibracion=modelo_calibracion,
            resultados_proximos=resultados_prox,
        )
        df_ejecucion = tabla_ej["df_ejecucion"]
        gestion_riesgo_activa = tabla_ej["gestion_riesgo_activa"]
        cap_info_tab1 = tabla_ej["cap_info"]
        sl_cfg_vivo = tabla_ej["sl_cfg_vivo"]
        modo_replay_t1 = bool(params.get("modo_replay", False))
        replay_ficticias_t1 = bool(
            modo_replay_t1 and params.get("replay_operaciones_ficticias", False)
        )
        replay_ts_iso_t1 = str(params.get("replay_ts_iso", "") or "").strip() or None
        capital_disponible_tab1 = (
            float(cap_info_tab1["capital_disponible"])
            if isinstance(cap_info_tab1, dict)
            else None
        )

        etq_pe = etiquetas_prob_y_espacio(params, modelo_calibracion)
        cfg_r_col = etq_pe["cfg_r_col"]
        etq_r_esp = etq_pe["etq_r_esp"]
        etq_r_col = etq_pe["etq_r_col"]
        metodo_sl_col = etq_pe["metodo_sl_col"]
        etq_metodo_col = etq_pe["etq_metodo_col"]
        obj_r_col_num = etq_pe["obj_r_col_num"]
        equil_pct_col = etq_pe["equil_pct_col"]
        lbl_prob_col = etq_pe["lbl_prob_col"]
        lbl_espacio_col = etq_pe["lbl_espacio_col"]
        leyenda_prob_5 = etq_pe["leyenda_prob_5"]
        help_espacio_col = etq_pe["help_espacio_col"]
        help_prob_col = etq_pe["help_prob_col"]

        config_num_ejecucion = {
            "Ticker": st.column_config.TextColumn("Ticker", help=AYUDA_COLUMNAS_TABLA["Ticker"], pinned=True),
            "Est_Neto": st.column_config.TextColumn("Est_Neto", help=AYUDA_COLUMNAS_TABLA["Est_Neto"]),
            "Ind_Neto": st.column_config.TextColumn("Ind_Neto", help=AYUDA_COLUMNAS_TABLA["Ind_Neto"]),
            "Flujo_Inst": st.column_config.TextColumn("Flujo_Inst", help=AYUDA_COLUMNAS_TABLA["Flujo_Inst"]),
            "MTF_Corto": st.column_config.TextColumn("MTF Corto", help=AYUDA_COLUMNAS_TABLA["MTF_Corto"]),
            "MTF_Largo": st.column_config.TextColumn("MTF Largo", help=AYUDA_COLUMNAS_TABLA["MTF_Largo"]),
            "Contexto": st.column_config.NumberColumn(
                "Contexto", format="%.2f", help=AYUDA_COLUMNAS_TABLA["Contexto"]
            ),
            "Regimen": st.column_config.TextColumn("Régimen", help=AYUDA_COLUMNAS_TABLA["Regimen"]),
            "Setup": st.column_config.TextColumn("Setup", help=AYUDA_COLUMNAS_TABLA["Setup"]),
            "Divergencia": st.column_config.TextColumn(
                "Divergencia", help=AYUDA_COLUMNAS_TABLA["Divergencia"]
            ),
            "Espacio": st.column_config.TextColumn(
                lbl_espacio_col, width="medium", help=help_espacio_col
            ),
            "ATR": st.column_config.NumberColumn(
                "ATR", format="$%.2f", help=AYUDA_COLUMNAS_TABLA["ATR"]
            ),
            "Ext_ATR": st.column_config.NumberColumn(
                "Dist. VWAP", format="%+.2f ATR", help=AYUDA_COLUMNAS_TABLA["Ext_ATR"]
            ),
            "RVOL": st.column_config.NumberColumn(
                "RVOL", format="%.2f", help=AYUDA_COLUMNAS_TABLA["RVOL"]
            ),
            "Rango_ORB_%": st.column_config.NumberColumn(
                "Rango_ORB_%", format="%.2f", help=AYUDA_COLUMNAS_TABLA["Rango_ORB_%"]
            ),
            "Confluencia": st.column_config.NumberColumn(
                "Confluencia", format="%.2f", help=AYUDA_COLUMNAS_TABLA["Confluencia"]
            ),
            "Confluencia_EMA": st.column_config.NumberColumn(
                f"Confluencia (EMA {int(getattr(config, 'CONFLUENCIA_EMA_PERIODO', 9))})",
                format="%.2f",
                help=AYUDA_COLUMNAS_TABLA["Confluencia_EMA"],
            ),
            "Prob_1R": st.column_config.TextColumn(
                lbl_prob_col, help=help_prob_col
            ),
            "Impulso": st.column_config.TextColumn(
                "Impulso", width="medium", help=AYUDA_COLUMNAS_TABLA["Impulso"]
            ),
            "Acciones": st.column_config.TextColumn(
                "Acciones", help=AYUDA_COLUMNAS_TABLA["Acciones"]
            ),
            "Resultados": st.column_config.TextColumn(
                "Resultados", help=AYUDA_COLUMNAS_TABLA["Resultados"]
            ),
            "Entrada": st.column_config.TextColumn(
                "Entrada", width="large", help=AYUDA_COLUMNAS_TABLA["Entrada"]
            ),
            "Inversion_$": st.column_config.TextColumn(
                "Inversión $", help=AYUDA_COLUMNAS_TABLA["Inversion_$"]
            ),
            "R": st.column_config.TextColumn("R", help=AYUDA_COLUMNAS_TABLA["R"]),
            "SL": st.column_config.TextColumn("SL", help=AYUDA_COLUMNAS_TABLA["SL"]),
            "TP": st.column_config.TextColumn("TP", help=AYUDA_COLUMNAS_TABLA["TP"]),
            "Riesgo_$": st.column_config.TextColumn(
                "Riesgo $", help=AYUDA_COLUMNAS_TABLA["Riesgo_$"]
            ),
            "Sesgo": st.column_config.TextColumn("Sesgo", help=AYUDA_COLUMNAS_TABLA["Sesgo"]),
            "Veredicto": st.column_config.TextColumn(
                "Veredicto", help=AYUDA_COLUMNAS_TABLA["Veredicto"]
            ),
        }

        vistas_activas = params.get(
            "vistas",
            {
                "ticker": bool(st.session_state.get("vista_col_ticker", True)),
                "contexto": bool(st.session_state.get("vista_col_contexto", True)),
                "mtf": bool(st.session_state.get("vista_col_mtf", True)),
                "estructura": bool(st.session_state.get("vista_col_estructura", True)),
                "gestion_riesgo": bool(
                    st.session_state.get("vista_col_gestion_riesgo", True)
                ),
                "volumen": bool(st.session_state.get("vista_col_volumen", True)),
                "veredicto": bool(st.session_state.get("vista_col_veredicto", True)),
                "metricas": bool(st.session_state.get("vista_col_metricas", True)),
                "ocultar_cuadro_ejecucion": bool(
                    st.session_state.get("vista_ocultar_cuadro_ejecucion", False)
                ),
                "ocultar_favoritos": bool(
                    st.session_state.get("vista_ocultar_favoritos", False)
                ),
            },
        )
        vistas_efectivas = dict(vistas_activas)
        if not gestion_riesgo_activa:
            vistas_efectivas["gestion_riesgo"] = False
        if not bool(params.get("contexto_macro_activo", True)):
            vistas_efectivas["contexto"] = False
        columnas_visibles = self._priorizar_columnas_decision(
            self._obtener_columnas_visibles(vistas_efectivas)
        )
        if str(marco_activo) not in tuple(
            getattr(config, "DIVERGENCIA_MARCOS_VISIBLES", ("5m",))
        ) or not bool(params.get("deteccion_divergencia_activa", True)):
            columnas_visibles = [c for c in columnas_visibles if c != "Divergencia"]
        ocultar_ejecucion = bool(
            vistas_activas.get("ocultar_cuadro_ejecucion", False)
        )
        ocultar_favoritos = bool(
            st.session_state.get(
                "vista_ocultar_favoritos",
                vistas_activas.get("ocultar_favoritos", False),
            )
        )

        tickers_disponibles = df_ejecucion["Ticker"].tolist()

        if not ocultar_favoritos:
            if "favoritos_ejecucion" not in st.session_state:
                st.session_state["favoritos_ejecucion"] = []

            base_favs = st.session_state.get(
                "multiselect_favoritos_ejecucion",
                st.session_state["favoritos_ejecucion"],
            )
            favoritos_validos = list(
                dict.fromkeys(
                    str(t).strip().upper()
                    for t in base_favs
                    if str(t).strip().upper() in tickers_disponibles
                )
            )
            st.session_state["favoritos_ejecucion"] = favoritos_validos
            st.session_state["multiselect_favoritos_ejecucion"] = favoritos_validos

            st.markdown("#### ⭐ Favoritos")
            precargar_campo_cache(
                "multiselect_favoritos_ejecucion",
                opciones=tickers_disponibles,
                mirror_keys=("favoritos_ejecucion",),
            )
            cfav1, cfav2 = st.columns([5.2, 0.45], vertical_alignment="bottom")
            favoritos_sel = cfav1.multiselect(
                "Selecciona activos para fijar en Favoritos:",
                options=tickers_disponibles,
                key="multiselect_favoritos_ejecucion",
            )
            render_boton_cargar_cache(
                cfav2,
                key="btn_cache_load_favoritos",
                destino_widget_key="multiselect_favoritos_ejecucion",
                modo="multiselect",
                opciones=tickers_disponibles,
                mirror_keys=("favoritos_ejecucion",),
            )
            favoritos_sel = list(
                dict.fromkeys(str(t).strip().upper() for t in favoritos_sel)
            )
            st.session_state["favoritos_ejecucion"] = favoritos_sel
            favs_sig_actual = tuple(favoritos_sel)
            if "_prev_favoritos_sync_sidebar" not in st.session_state:
                st.session_state["_prev_favoritos_sync_sidebar"] = favs_sig_actual
            elif st.session_state["_prev_favoritos_sync_sidebar"] != favs_sig_actual:
                st.session_state["_prev_favoritos_sync_sidebar"] = favs_sig_actual
                try:
                    st.rerun(scope="app")
                except TypeError:
                    st.rerun()
        else:
            favoritos_sel = list(
                dict.fromkeys(
                    str(t).strip().upper()
                    for t in st.session_state.get("favoritos_ejecucion", [])
                    if str(t).strip().upper() in tickers_disponibles
                )
            )

        if not ocultar_favoritos:
            if not columnas_visibles:
                render_aviso_sin_vistas("btn_vistas_todas_fav")
            elif not favoritos_sel:
                st.info("Todavía no hay favoritos")
            else:
                df_favoritos = (
                    df_ejecucion[df_ejecucion["Ticker"].isin(favoritos_sel)]
                    .set_index("Ticker")
                    .loc[favoritos_sel]
                    .reset_index()
                )
                self._render_tabla_estilizada(
                    df=df_favoritos,
                    columnas_visibles=columnas_visibles,
                    config_num=config_num_ejecucion,
                    umbral_espacio_pct=float(params.get("espacio_min_tp_pct", 50.0)),
                    umbral_espacio_atr=float(params.get("espacio_min_atr", 1.50)),
                )
                render_barra_guardar_cache_tabla(
                    df_favoritos,
                    df_favoritos,
                    key="tab1_favoritos",
                    etiqueta_origen="Favoritos",
                )

        if not ocultar_ejecucion:
            st.markdown("#### Cuadro Detallado de Ejecución y Sizing")
            if (
                gestion_riesgo_activa
                and isinstance(cap_info_tab1, dict)
                and cap_info_tab1["n_abiertas"] > 0
            ):
                tope_op_cfg_t1 = float(cap_info_tab1["capital_cuenta"]) * (
                    float(sl_cfg_vivo.get("exposicion_max_pct", 50.0)) / 100.0
                )
                tope_ef_t1 = min(tope_op_cfg_t1, float(cap_info_tab1["capital_disponible"]))
                if float(cap_info_tab1["capital_disponible"]) <= 0.0:
                    st.warning(
                        f"⚠️ Sin capital disponible (**\\$0.00** libres · invertido: "
                        f"**\\${cap_info_tab1['capital_invertido']:,.2f}** en {cap_info_tab1['n_abiertas']} pos.): "
                        "las nuevas señales no tienen tamaño asignado hasta liberar capital."
                    )
                else:
                    st.caption(
                        f"💰 Sizing ajustado a capital disponible: **\\${cap_info_tab1['capital_disponible']:,.2f}** libres "
                        f"de \\${cap_info_tab1['capital_cuenta']:,.2f} "
                        f"(invertido: \\${cap_info_tab1['capital_invertido']:,.2f} en {cap_info_tab1['n_abiertas']} pos.) · "
                        f"Tope efectivo/op: **\\${tope_ef_t1:,.2f}**"
                    )
            if posiciones_abiertas:
                tks_en_tabla = set(df_ejecucion["Ticker"].astype(str).str.upper())
                en_radar = [
                    ev
                    for ev in posiciones_abiertas
                    if str(ev.get("ticker", "")).upper() in tks_en_tabla
                ]
                if en_radar:
                    chips = []
                    for ev in en_radar:
                        r_val = ev.get("r_actual")
                        if r_val is not None:
                            r_f = 0.0 if abs(float(r_val)) < 0.005 else float(r_val)
                            r_s = f" · {'0.00R' if r_f == 0.0 else f'{r_f:+.2f}R'}"
                        else:
                            r_s = ""
                        al_s = (
                            " · 🚨 SL"
                            if ev.get("evento_critico") == "SL_TOCADO"
                            else (" · 🎯 TP" if ev.get("evento_critico") == "TP_TOCADO" else "")
                        )
                        fict_s = " · 🧪 Ficticia" if ev.get("ficticia") else ""
                        chips.append(f"**{ev['ticker']}** ({ev['direccion']}{fict_s}{r_s}{al_s})")
                    st.caption(f"📌 Posiciones abiertas en este radar: {' · '.join(chips)}")
            if not columnas_visibles:
                render_aviso_sin_vistas("btn_vistas_todas_cuadro")
            else:
                cols_ej_ok = [c for c in columnas_visibles if c in df_ejecucion.columns]
                etq_ej = {
                    "MTF_Corto": "MTF Corto",
                    "MTF_Largo": "MTF Largo",
                    "Regimen": "Régimen",
                    "Ext_ATR": "Dist. VWAP",
                    "Espacio": lbl_espacio_col,
                    "Inversion_$": "Inversión $",
                    "Riesgo_$": "Riesgo $",
                    "Prob_1R": lbl_prob_col,
                }
                render_controles_tabla(
                    df_ejecucion,
                    key="tab1_ejecucion",
                    columnas=cols_ej_ok,
                    etiquetas=etq_ej,
                    key_pag="tab1_ejecucion",
                )
                mask_ej = evaluar_filtros_tabla(
                    df_ejecucion, key="tab1_ejecucion", columnas=cols_ej_ok
                )
                df_ej_vista = aplicar_orden_tabla(
                    df_ejecucion.loc[mask_ej],
                    key="tab1_ejecucion",
                    columnas=cols_ej_ok,
                )
                if df_ej_vista.empty:
                    st.info("Ningún activo cumple los filtros actuales en el cuadro de ejecución.")
                else:
                    pag_ej = paginar_tabla(
                        len(df_ej_vista),
                        key="tab1_ejecucion",
                        permitir_todos=True,
                        etiqueta_todos="Ver todos los activos",
                        etiqueta_items="activos",
                    )
                    df_ej_pag = df_ej_vista.iloc[pag_ej["inicio"] : pag_ej["fin"]]
                    self._render_tabla_estilizada(
                        df=df_ej_pag,
                        columnas_visibles=columnas_visibles,
                        config_num=config_num_ejecucion,
                        umbral_espacio_pct=float(params.get("espacio_min_tp_pct", 50.0)),
                        umbral_espacio_atr=float(params.get("espacio_min_atr", 1.50)),
                        sin_limite_altura=bool(pag_ej["ver_todos"]),
                        key="tbl_tab1_ejecucion",
                    )
                    render_barra_guardar_cache_tabla(
                        df_ej_pag,
                        df_ej_vista,
                        key="tab1_ejecucion",
                        etiqueta_origen="Cuadro Detallado",
                    )

        fb_tab1 = st.session_state.pop("_tab1_pos_feedback", None)
        exp_tab1 = expander_persistente(
            "📌 Registrar posición rápida desde el tablero",
            key="exp_tab1_pos_rapida",
            short_id="t1p",
            default_expanded=False,
            forzar_abierto=bool(fb_tab1),
        )
        with exp_tab1:
            if isinstance(fb_tab1, (tuple, list)) and len(fb_tab1) == 2:
                niv_t1, msg_t1 = fb_tab1
                if niv_t1 == "success":
                    st.success(msg_t1)
                elif niv_t1 == "warning":
                    st.warning(msg_t1)
                elif niv_t1 == "error":
                    st.error(msg_t1)
                else:
                    st.info(msg_t1)

            if modo_replay_t1 and not replay_ficticias_t1:
                st.caption(
                    "⏪ Modo Replay activo. Sal a **⏹️ Vivo** para abrir posiciones reales, "
                    "o activa **🧪 Habilitar operaciones ficticias (Backtesting)** en **📓 Historial y Replay** "
                    "para registrar operaciones simuladas en esta vela."
                )
            else:
                if replay_ficticias_t1:
                    etq_rep_t1 = replay_ts_iso_t1 or "vela actual"
                    try:
                        if replay_ts_iso_t1:
                            etq_rep_t1 = (
                                pd.Timestamp(replay_ts_iso_t1)
                                .tz_convert("America/New_York")
                                .strftime("%Y-%m-%d %H:%M NY")
                            )
                    except Exception:
                        pass
                    st.info(
                        f"🧪 **Modo Backtesting (Replay):** las operaciones que abras aquí se guardarán "
                        f"marcadas como **Ficticia** usando el precio y la hora del Replay (**{etq_rep_t1}**)."
                    )
                df_ord_p = cuadro_est.copy()
                df_ord_p["_prio"] = df_ord_p["Veredicto"].apply(
                    lambda v: 0 if es_veredicto_accionable(v) else 1
                )
                df_ord_p = df_ord_p.sort_values(["_prio", "Ticker"])
                tks_rap = [
                    str(t).strip().upper()
                    for t in df_ord_p["Ticker"].tolist()
                    if str(t).strip()
                ]
                ver_rap = {
                    str(f["Ticker"]).strip().upper(): str(f.get("Veredicto", "NEUTRAL")).strip()
                    for _, f in df_ord_p.iterrows()
                }
                if tks_rap:
                    def _sync_mem_tab1_tk() -> None:
                        val_tk = str(
                            st.session_state.get("tab1_pos_rapida_ticker", "") or ""
                        ).strip().upper()
                        if " — " in val_tk:
                            val_tk = val_tk.split(" — ", 1)[0].strip()
                        if val_tk:
                            st.session_state["_mem_tab1_pos_rapida_ticker"] = val_tk

                    mem_tk_q = str(
                        st.session_state.get("_mem_tab1_pos_rapida_ticker", "") or ""
                    ).strip().upper()
                    cur_tk_q = str(
                        st.session_state.get("tab1_pos_rapida_ticker", "") or ""
                    ).strip().upper()
                    if " — " in cur_tk_q:
                        cur_tk_q = cur_tk_q.split(" — ", 1)[0].strip()
                    target_tk_q = (
                        mem_tk_q
                        if mem_tk_q in tks_rap
                        else (cur_tk_q if cur_tk_q in tks_rap else tks_rap[0])
                    )
                    fmt_sig_q = tuple(
                        f"{t} — {ver_rap.get(t, 'NEUTRAL')}" for t in tks_rap
                    )
                    prev_sig_q = st.session_state.get("_sig_tab1_pos_rapida_ticker")
                    if (
                        "tab1_pos_rapida_ticker" not in st.session_state
                        or st.session_state.get("tab1_pos_rapida_ticker") != target_tk_q
                        or prev_sig_q != fmt_sig_q
                    ):
                        st.session_state["tab1_pos_rapida_ticker"] = target_tk_q
                    st.session_state["_sig_tab1_pos_rapida_ticker"] = fmt_sig_q

                    tk_q = st.selectbox(
                        "Activo a operar:",
                        options=tks_rap,
                        format_func=lambda t: f"{t} — {ver_rap.get(t, 'NEUTRAL')}",
                        key="tab1_pos_rapida_ticker",
                        on_change=_sync_mem_tab1_tk,
                    )
                    st.session_state["_mem_tab1_pos_rapida_ticker"] = (
                        str(tk_q).strip().upper()
                    )
                    datos_ref_q = (
                        datos_mtf
                        if replay_ficticias_t1
                        else (datos_mtf_raw if datos_mtf_raw is not None else datos_mtf)
                    )
                    pos_pool_q = [
                        ev
                        for ev in (posiciones_abiertas or [])
                        if bool(ev.get("ficticia", False)) == replay_ficticias_t1
                    ]
                    plan_base_q = extraer_plan_ticker_desde_tablero(
                        tk_q, cuadro_est, datos_ref_q, params
                    )
                    modo_tam_q = radio_persistente(
                        "Definir tamaño por:",
                        options=["Acciones", "Monto ($)"],
                        horizontal=True,
                        key="tab1_q_modo_tamano",
                        short_id="t1t",
                    )
                    q1, q2, q3, q4, q5 = st.columns(5)
                    dir_q = q1.selectbox(
                        "Dir.",
                        options=["LONG", "SHORT"],
                        index=0 if plan_base_q["direccion"] == "LONG" else 1,
                        key=f"tab1_q_dir_{tk_q}",
                    )
                    plan_q = extraer_plan_ticker_desde_tablero(
                        tk_q,
                        cuadro_est,
                        datos_ref_q,
                        params,
                        direccion_override=dir_q,
                        posiciones_abiertas=pos_pool_q,
                    )
                    entrada_ts_q = (
                        replay_ts_iso_t1
                        if (replay_ficticias_t1 and replay_ts_iso_t1)
                        else plan_q["entrada_ts"]
                    )
                    cap_sig_q = (
                        round(float(capital_disponible_tab1), 2)
                        if capital_disponible_tab1 is not None
                        else None
                    )
                    rep_sig_q = (replay_ficticias_t1, replay_ts_iso_t1 if replay_ficticias_t1 else "")
                    k_tab1_qty = f"tab1_q_qty_{tk_q}_{dir_q}"
                    k_tab1_monto = f"tab1_q_monto_{tk_q}_{dir_q}"
                    k_tab1_px = f"tab1_q_px_{tk_q}"
                    k_tab1_sl = f"tab1_q_sl_{tk_q}_{dir_q}"
                    k_tab1_tp = f"tab1_q_tp_{tk_q}_{dir_q}"
                    def_tab1_qty = max(0.01, float(plan_q["cantidad"]))
                    def_tab1_px = max(0.01, round(float(plan_q["precio_entrada"]), 2))
                    def_tab1_sl = max(0.0, round(float(plan_q["sl"]), 2))
                    def_tab1_tp = max(0.0, round(float(plan_q["tp"]), 2))
                    sync_monto_q = False
                    if st.session_state.get(f"_tab1_q_rep_sig_{tk_q}_{dir_q}") != rep_sig_q:
                        st.session_state[f"_tab1_q_rep_sig_{tk_q}_{dir_q}"] = rep_sig_q
                        st.session_state[k_tab1_px] = def_tab1_px
                        st.session_state[k_tab1_sl] = def_tab1_sl
                        st.session_state[k_tab1_tp] = def_tab1_tp
                        st.session_state[k_tab1_qty] = def_tab1_qty
                        st.session_state[f"_tab1_q_cap_sig_{tk_q}_{dir_q}"] = cap_sig_q
                        sync_monto_q = True
                    elif st.session_state.get(f"_tab1_q_cap_sig_{tk_q}_{dir_q}") != cap_sig_q:
                        st.session_state[f"_tab1_q_cap_sig_{tk_q}_{dir_q}"] = cap_sig_q
                        st.session_state[k_tab1_qty] = def_tab1_qty
                        sync_monto_q = True
                    else:
                        q_t1_cur = st.session_state.get(k_tab1_qty, def_tab1_qty)
                        st.session_state[k_tab1_qty] = max(
                            0.0001, float(def_tab1_qty if q_t1_cur is None else q_t1_cur)
                        )
                    st.session_state.setdefault(k_tab1_px, def_tab1_px)
                    st.session_state.setdefault(k_tab1_sl, def_tab1_sl)
                    st.session_state.setdefault(k_tab1_tp, def_tab1_tp)
                    px_q = q2.number_input(
                        "Entrada ($)",
                        min_value=0.01,
                        step=0.05,
                        format="%.2f",
                        key=k_tab1_px,
                    )
                    qty_q, err_monto_q, cap_conv_q = render_campo_tamano_posicion(
                        col_campo=q3,
                        modo_tamano=modo_tam_q,
                        key_modo="tab1_q_modo_tamano",
                        key_qty=k_tab1_qty,
                        key_monto=k_tab1_monto,
                        precio_entrada=float(px_q),
                        default_qty=def_tab1_qty,
                        label_qty="Acciones",
                        permitir_fraccionadas=bool(params.get("permitir_fraccionadas", False)),
                        gestion_riesgo_activa=bool(params.get("gestion_riesgo_activa", True)),
                        forzar_sync_monto=sync_monto_q,
                    )
                    sl_q = q4.number_input(
                        "SL ($ · 0=sin SL)",
                        min_value=0.0,
                        step=0.05,
                        format="%.2f",
                        key=k_tab1_sl,
                    )
                    tp_q = q5.number_input(
                        "TP ($ · 0=sin TP)",
                        min_value=0.0,
                        step=0.05,
                        format="%.2f",
                        key=k_tab1_tp,
                    )
                    if cap_conv_q:
                        st.caption(cap_conv_q)

                    px_mkt_q = float(plan_q["precio_entrada"])
                    errores_q = PositionManager.validar_niveles_posicion(
                        direccion=dir_q,
                        precio_entrada=float(px_q),
                        sl=(float(sl_q) if sl_q > 0.0 else None),
                        tp=(float(tp_q) if tp_q > 0.0 else None),
                        cantidad=float(qty_q),
                        es_apertura=True,
                        precio_actual_ref=px_mkt_q,
                    )
                    errs_riesgo_q, _ = PositionManager.validar_riesgo_y_capital_posicion(
                        direccion=dir_q,
                        precio_entrada=float(px_q),
                        cantidad=float(qty_q),
                        sl=(float(sl_q) if sl_q > 0.0 else None),
                        posiciones_abiertas=posiciones_abiertas,
                        gestion_riesgo_activa=bool(params.get("gestion_riesgo_activa", True)),
                        capital_cuenta=float(params.get("capital", 25000.0)),
                        riesgo_pct=float(params.get("riesgo_pct", 0.005)),
                        exposicion_max_pct=float(params.get("exposicion_max_pct", 50.0)),
                        permitir_fraccionadas=bool(params.get("permitir_fraccionadas", False)),
                        es_edicion=False,
                        solo_ficticias=replay_ficticias_t1,
                    )
                    if bool(params.get("gestion_riesgo_activa", True)):
                        cap_q = PositionManager.calcular_capital_disponible(
                            posiciones_abiertas,
                            capital_cuenta=float(params.get("capital", 25000.0)),
                            solo_ficticias=replay_ficticias_t1,
                        )
                        tope_q = float(params.get("capital", 25000.0)) * (
                            float(params.get("exposicion_max_pct", 50.0)) / 100.0
                        )
                        etq_cap_q = "Disponible (ficticio)" if replay_ficticias_t1 else "Disponible"
                        st.caption(
                            f"💵 Inversión: **\\${float(px_q) * float(qty_q):,.2f}** · "
                            f"{etq_cap_q}: **\\${cap_q['capital_disponible']:,.2f}** · "
                            f"Tope/op ({float(params.get('exposicion_max_pct', 50.0)):.0f}%): **\\${tope_q:,.2f}**"
                        )
                    errs_px_q, avisos_px_q = PositionManager.validar_coherencia_precio_mercado(
                        precio_entrada=float(px_q),
                        precio_ref=px_mkt_q,
                        ticker=tk_q,
                    )
                    errores_q.extend(errs_px_q)
                    if err_monto_q:
                        errores_q = [
                            e for e in errores_q if "cantidad de acciones" not in e.lower()
                        ]
                        errores_q.insert(0, err_monto_q)
                    for err_q in errores_q:
                        st.error(f"⚠️ {err_q.replace('$', '\\$')}")
                    for av_px_q in avisos_px_q:
                        st.warning(f"⚠️ {av_px_q.replace('$', '\\$')}")
                    forzar_riesgo_q = True
                    if errs_riesgo_q:
                        for err_rq in errs_riesgo_q:
                            st.warning(f"⚠️ {err_rq.replace('$', '\\$')}")
                        forzar_riesgo_q = st.checkbox(
                            "Forzar registro superando límites de Gestión de Riesgo / Capital (orden ya ejecutada en bróker)",
                            value=False,
                            key=f"tab1_forzar_riesgo_{tk_q}",
                        )

                    existentes_q = [
                        ev
                        for ev in pos_pool_q
                        if str(ev.get("ticker", "")).upper() == tk_q
                    ]
                    es_dup_exacta_q = PositionManager.es_duplicada_abierta(
                        posiciones_abiertas,
                        ticker=tk_q,
                        direccion=dir_q,
                        precio_entrada=float(px_q),
                        cantidad=float(qty_q),
                        sl=(float(sl_q) if sl_q > 0.0 else None),
                        tp=(float(tp_q) if tp_q > 0.0 else None),
                        entrada_ts=entrada_ts_q,
                        exigir_misma_hora=True,
                        ficticia=replay_ficticias_t1,
                    )
                    permitir_extra_q = True
                    if es_dup_exacta_q:
                        etq_dup_q = " ficticia" if replay_ficticias_t1 else ""
                        st.error(
                            f"⚠️ Ya existe una posición abierta{etq_dup_q} idéntica en **{tk_q} ({dir_q})** "
                            "con el mismo precio, cantidad y niveles."
                        )
                        permitir_extra_q = False
                    elif existentes_q:
                        opuestas_q = [
                            ev for ev in existentes_q if str(ev.get("direccion", "")).upper() != dir_q
                        ]
                        aviso_op_q = (
                            f" (incluye dirección opuesta: **{opuestas_q[0]['direccion']}**)"
                            if opuestas_q
                            else ""
                        )
                        etq_ex_q = " ficticia(s)" if replay_ficticias_t1 else ""
                        st.info(
                            f"📌 Ya tienes **{len(existentes_q)}** posición(es){etq_ex_q} abierta(s) en **{tk_q}**{aviso_op_q}."
                        )

                    ts_ref_mkt_q = (
                        replay_ts_iso_t1
                        if (replay_ficticias_t1 and replay_ts_iso_t1)
                        else PositionManager.ahora_ny()
                    )
                    estado_mkt_q = PositionManager.evaluar_horario_mercado_ny(ts_ref_mkt_q)
                    habilitar_fuera_mkt_q = True
                    if not estado_mkt_q["en_horario_regular"]:
                        st.warning(f"🕒 {estado_mkt_q['motivo']}")
                        habilitar_fuera_mkt_q = st.checkbox(
                            "🕒 Habilitar operación fuera de mercado",
                            value=False,
                            key=f"tab1_fuera_mercado_{tk_q}",
                            help="Permite registrar esta posición aunque el horario actual esté fuera de la sesión regular (L–V 09:30–16:00 NY).",
                        )

                    forzar_limite_diario_q = True
                    if (
                        not replay_ficticias_t1
                        and isinstance(limite_diario, dict)
                        and limite_diario.get("alcanzado")
                    ):
                        mot_ld_q = " · ".join(limite_diario.get("motivos") or []).replace("$", "\\$")
                        st.error(f"🛑 Límite diario alcanzado: {mot_ld_q}.")
                        forzar_limite_diario_q = st.checkbox(
                            f"Confirmo tomar posición en {tk_q} pese al límite de pérdida diaria",
                            value=False,
                            key=f"tab1_forzar_limite_diario_{tk_q}",
                        )

                    lbl_btn_t1 = (
                        f"🧪 Tomar posición FICTICIA en {tk_q} ({dir_q})"
                        if replay_ficticias_t1
                        else f"📌 Tomar posición en {tk_q} ({dir_q})"
                    )
                    if st.button(
                        lbl_btn_t1,
                        key="btn_tab1_tomar_posicion",
                        type="primary",
                        disabled=(
                            bool(errores_q)
                            or not permitir_extra_q
                            or not forzar_riesgo_q
                            or not forzar_limite_diario_q
                            or not habilitar_fuera_mkt_q
                        ),
                        use_container_width=True,
                    ):
                        try:
                            PositionManager.abrir_posicion(
                                ticker=tk_q,
                                direccion=dir_q,
                                precio_entrada=float(px_q),
                                cantidad=float(qty_q),
                                sl=(float(sl_q) if sl_q > 0.0 else None),
                                tp=(float(tp_q) if tp_q > 0.0 else None),
                                marco=plan_q["marco"],
                                setup=plan_q["setup"],
                                entrada_ts=entrada_ts_q,
                                params_riesgo=params,
                                ignorar_limites_riesgo=bool(errs_riesgo_q and forzar_riesgo_q),
                                permitir_duplicado=bool(existentes_q and permitir_extra_q),
                                horario_extendido=False,
                                permitir_fuera_mercado=bool(
                                    (not estado_mkt_q["en_horario_regular"]) and habilitar_fuera_mkt_q
                                ),
                                ficticia=replay_ficticias_t1,
                            )
                            if replay_ficticias_t1:
                                msg_ok = (
                                    f"🧪 Posición **FICTICIA** **{tk_q} ({dir_q})** registrada (@ \\${float(px_q):,.2f}). "
                                    "Puedes gestionarla paso a paso en **6️⃣ Posiciones y Diario**."
                                )
                            else:
                                msg_ok = (
                                    f"✅ Posición **{tk_q} ({dir_q})** registrada (@ \\${float(px_q):,.2f}). "
                                    "Puedes gestionarla en **6️⃣ Posiciones y Diario**."
                                )
                            st.session_state["_tab1_pos_feedback"] = ("success", msg_ok)
                            st.session_state["_posiciones_feedback"] = ("success", msg_ok)
                            try:
                                st.rerun(scope="app")
                            except TypeError:
                                st.rerun()
                        except ValueError as exc:
                            st.error(f"⚠️ {str(exc).replace('$', '\\$')}")

        # Mapas de calor al final: primero lo accionable (favoritos, cuadro de ejecución y registro rápido).
        contenedor_heatmaps = expander_persistente(
            "🗺️ Matriz de votos y salud (mapas de calor)",
            key="exp_tab1_mapas_calor",
            short_id="t1m",
            default_expanded=True,
        )
        with contenedor_heatmaps:
            slot_pag_hm = st.container()
            slot_filtro_hm = st.container()
            slot_graficos_hm = st.container()

        with slot_filtro_hm:
            hm_filtros_ui = render_barra_filtros_mapas_calor(
                activos_disponibles=tickers_disponibles,
                cfg=st.session_state.get("cfg_inicial"),
                key_pag="hm_tab1",
            )

        modo_filtro = str(hm_filtros_ui.get("filtro_filas_modo", "Todos los activos")).strip()
        tickers_filtro_esp = list(hm_filtros_ui.get("filtro_filas_especificos", []) or [])
        subconjuntos_activos = normalizar_subconjuntos_hm(
            hm_filtros_ui.get("subconjuntos", [])
        )
        habilitar_filtro_estados = bool(subconjuntos_activos)

        aviso_heatmap = ""
        if modo_filtro == "Solo favoritos" and not favoritos_sel:
            aviso_heatmap = (
                "Todavía no hay favoritos marcados para mostrar en los mapas de calor."
            )
        elif modo_filtro == "Activos en específico" and not tickers_filtro_esp:
            aviso_heatmap = (
                "Selecciona al menos un activo en el filtro de los mapas de calor."
            )

        cuadro_est_heatmap = filtrar_df_por_ticker(
            cuadro_est, modo_filtro, favoritos_sel, tickers_filtro_esp
        )
        cuadro_ind_heatmap = filtrar_df_por_ticker(
            cuadro_ind, modo_filtro, favoritos_sel, tickers_filtro_esp
        )

        est_hm_final, ind_hm_final = filtrar_heatmaps_conjuntos_por_estados(
            df_est=cuadro_est_heatmap,
            df_ind=cuadro_ind_heatmap,
            activo=habilitar_filtro_estados,
            subconjuntos=subconjuntos_activos,
        )
        est_hm_final, ind_hm_final = ordenar_heatmaps_por_metricas(
            est_hm_final,
            ind_hm_final,
            criterio=str(hm_filtros_ui.get("hm_orden_metricas", "Sin ordenamiento")),
        )

        if not aviso_heatmap and (est_hm_final.empty or ind_hm_final.empty):
            aviso_heatmap = (
                "No hay filas que coincidan con los filtros seleccionados en los mapas de calor."
            )

        if aviso_heatmap or est_hm_final.empty or ind_hm_final.empty:
            with slot_graficos_hm:
                st.info(
                    aviso_heatmap
                    or "Sin filas para mostrar en los mapas de calor con el filtro actual."
                )
        else:
            with slot_pag_hm:
                pag_hm = paginar_tabla(
                    len(est_hm_final),
                    key="hm_tab1",
                    permitir_todos=True,
                    etiqueta_todos="Ver todas las filas",
                    etiqueta_items="filas",
                )
            est_hm_pag = est_hm_final.iloc[pag_hm["inicio"] : pag_hm["fin"]]
            ind_hm_pag = ind_hm_final.iloc[pag_hm["inicio"] : pag_hm["fin"]]
            with slot_graficos_hm:
                col_hm1, col_hm2 = st.columns(2)
                with col_hm1:
                    fig_heatmap_est = IntradayChartsView.graficar_matriz_consenso(
                        est_hm_pag, marco=marco_activo
                    )
                    st.plotly_chart(fig_heatmap_est, width="stretch")
                with col_hm2:
                    fig_heatmap_ind = IntradayChartsView.graficar_matriz_indicadores(
                        ind_hm_pag, marco=marco_activo
                    )
                    st.plotly_chart(fig_heatmap_ind, width="stretch")
                render_barra_guardar_cache_tabla(
                    est_hm_pag,
                    est_hm_final,
                    key="hm_tab1",
                    etiqueta_origen="Mapas de calor",
                )
