import numpy as np
import pandas as pd
import streamlit as st
from sl_live_sync import es_veredicto_accionable, recalcular_fila_ejecucion
from ui.sidebar_helpers import (
    filtrar_df_por_ticker,
    filtrar_heatmaps_conjuntos_por_estados,
    normalizar_subconjuntos_hm,
)
from ui.charts_view import IntradayChartsView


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
        if any(k in txt for k in ("EXTENDIDO", "LATERAL", "RECHAZO", "CERCA")):
            return "background-color: #f39c12; color: #000000; font-weight: 700;"
        return "background-color: #2f3542; color: #ced6e0; font-weight: 500;"

    @staticmethod
    def _estilizar_regimen(val: str) -> str:
        txt = str(val).strip().upper()
        if txt == "TENDENCIA":
            return "color: #00c853; font-weight: 700;"
        if "LATERAL" in txt or "CHOP" in txt:
            return "color: #f39c12; font-weight: 700;"
        return ""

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
    def _obtener_columnas_visibles(vistas: dict) -> list[str]:
        cols: list[str] = []
        if vistas.get("ticker", True):
            cols.append("Ticker")
        if vistas.get("metricas", True):
            cols.extend(["Est_Neto", "Ind_Neto", "Flujo_Inst", "Sesgo"])
        if vistas.get("mtf", True):
            cols.extend(["MTF_Corto", "MTF_Largo"])
        if vistas.get("contexto", True):
            cols.append("Contexto")
        if vistas.get("volumen", True):
            cols.extend(["RVOL", "Rango_ORB_%", "ATR"])
        if vistas.get("estructura", True):
            cols.extend(["Regimen", "Setup", "Ext_ATR", "Espacio", "Impulso"])
        if vistas.get("gestion_riesgo", True):
            cols.extend(["Acciones", "Inversion_$", "SL", "TP", "Riesgo_$"])
        if vistas.get("veredicto", True):
            cols.extend(["Confluencia", "Veredicto"])
        return cols

    def _render_tabla_estilizada(
        self,
        df: pd.DataFrame,
        columnas_visibles: list[str],
        config_num: dict,
        umbral_espacio_pct: float = 50.0,
        umbral_espacio_atr: float = 1.5,
    ):
        cols_presentes = [c for c in columnas_visibles if c in df.columns]
        df_filtrado = df[cols_presentes].copy()
        estilo = df_filtrado.style
        if "Contexto" in df_filtrado.columns:
            estilo = estilo.map(self._estilizar_macro_mult, subset=["Contexto"])
        if "Regimen" in df_filtrado.columns:
            estilo = estilo.map(self._estilizar_regimen, subset=["Regimen"])
        if "Espacio" in df_filtrado.columns:
            estilo = estilo.map(
                lambda v: self._estilizar_espacio(
                    v, umbral_espacio_pct, umbral_espacio_atr
                ),
                subset=["Espacio"],
            )
        if "Veredicto" in df_filtrado.columns:
            estilo = estilo.map(self._estilizar_veredicto, subset=["Veredicto"])

        st.dataframe(
            estilo,
            column_config=config_num,
            width="stretch",
            hide_index=True,
        )

    def render(
        self,
        params: dict,
        datos_mtf: dict,
        cuadro_ind: pd.DataFrame,
        cuadro_est: pd.DataFrame,
    ):
        marco_activo = params["marco"]
        cols_base = [
            "Ticker",
            "Est_Neto",
            "Ind_Neto",
            "Flujo_Inst",
            "MTF_Corto",
            "MTF_Largo",
            "RVOL",
            "Rango_ORB_%",
            "Score_Total",
            "Acciones",
            "SL",
            "TP",
        ]
        if "ATR" in cuadro_est.columns:
            cols_base.insert(8, "ATR")
        if "Ext_ATR" in cuadro_est.columns:
            cols_base.append("Ext_ATR")
        if "Regimen" in cuadro_est.columns:
            cols_base.append("Regimen")
        if "Setup" in cuadro_est.columns:
            cols_base.append("Setup")
        if "Espacio" in cuadro_est.columns:
            cols_base.append("Espacio")

        df_ejecucion = cuadro_est[cols_base].copy()
        for col_mixta in ("Acciones", "SL", "TP"):
            if col_mixta in df_ejecucion.columns:
                df_ejecucion[col_mixta] = df_ejecucion[col_mixta].astype(object)

        riesgos_reales: dict = {}
        inversiones_reales: dict = {}
        veredictos_finales: dict = {}
        gestion_riesgo_activa = bool(params.get("gestion_riesgo_activa", True))
        permitir_frac = bool(
            st.session_state.get(
                "chk_acciones_fraccionadas",
                params.get("permitir_fraccionadas", False),
            )
        )

        for idx_fila, fila_est in cuadro_est.iterrows():
            tk_fila = str(fila_est.get("Ticker", "")).strip().upper()
            ver_fila = str(fila_est.get("Veredicto", "NEUTRAL")).strip()
            veredictos_finales[idx_fila] = ver_fila
            if not gestion_riesgo_activa or not es_veredicto_accionable(ver_fila):
                df_ejecucion.at[idx_fila, "Acciones"] = "-"
                df_ejecucion.at[idx_fila, "SL"] = "-"
                df_ejecucion.at[idx_fila, "TP"] = "-"
                inversiones_reales[idx_fila] = "-"
                riesgos_reales[idx_fila] = "-"
                continue

            df_m_fila = (
                datos_mtf.get(tk_fila, {}).get(marco_activo)
                if isinstance(datos_mtf, dict)
                else None
            )
            precio_fila = 0.0
            atr_fila = 0.0
            if isinstance(df_m_fila, pd.DataFrame) and not df_m_fila.empty:
                if "Close" in df_m_fila.columns:
                    s_close = pd.to_numeric(df_m_fila["Close"], errors="coerce").dropna()
                    if not s_close.empty:
                        precio_fila = float(s_close.iloc[-1])
                for col_atr in ("ATR", "ATR_14"):
                    if col_atr in df_m_fila.columns:
                        s_atr = pd.to_numeric(df_m_fila[col_atr], errors="coerce").dropna()
                        if not s_atr.empty and float(s_atr.iloc[-1]) > 0.0:
                            atr_fila = float(s_atr.iloc[-1])
                            break

            orb_h_fila, orb_l_fila = None, None
            df_5m_fila = (
                datos_mtf.get(tk_fila, {}).get("5m")
                if isinstance(datos_mtf, dict)
                else None
            )
            if isinstance(df_5m_fila, pd.DataFrame) and not df_5m_fila.empty:
                try:
                    fechas_5m = (
                        df_5m_fila["Fecha"]
                        if "Fecha" in df_5m_fila.columns
                        else pd.Series(df_5m_fila.index.date, index=df_5m_fila.index)
                    )
                    orb_df_f = df_5m_fila[
                        fechas_5m == fechas_5m.max()
                    ].between_time("09:30", "09:44")
                    if not orb_df_f.empty:
                        orb_h_fila = float(orb_df_f["High"].max())
                        orb_l_fila = float(orb_df_f["Low"].min())
                except Exception:
                    pass

            calc_vivo = recalcular_fila_ejecucion(
                precio=precio_fila,
                atr=atr_fila,
                veredicto=ver_fila,
                df_marco=df_m_fila,
                orb_high=orb_h_fila,
                orb_low=orb_l_fila,
                params=params,
            )
            if (
                calc_vivo["acciones"] is None
                or calc_vivo["sl"] is None
                or calc_vivo["tp"] is None
            ):
                df_ejecucion.at[idx_fila, "Acciones"] = "-"
                df_ejecucion.at[idx_fila, "SL"] = "-"
                df_ejecucion.at[idx_fila, "TP"] = "-"
                inversiones_reales[idx_fila] = "-"
                riesgos_reales[idx_fila] = "-"
                veredictos_finales[idx_fila] = "ESPERAR / NEUTRAL"
                if (
                    params.get("espacio_solo_con_veredicto", False)
                    and "Espacio" in df_ejecucion.columns
                ):
                    df_ejecucion.at[idx_fila, "Espacio"] = "-"
            else:
                acc_val = calc_vivo["acciones"]
                df_ejecucion.at[idx_fila, "Acciones"] = (
                    float(acc_val) if permitir_frac else int(acc_val)
                )
                df_ejecucion.at[idx_fila, "SL"] = f"${float(calc_vivo['sl']):,.2f}"
                df_ejecucion.at[idx_fila, "TP"] = f"${float(calc_vivo['tp']):,.2f}"
                inv_val = calc_vivo.get("inversion_usd")
                inversiones_reales[idx_fila] = (
                    f"${float(inv_val):,.2f}" if inv_val is not None else "-"
                )
                riesgo_val = calc_vivo.get("riesgo_usd")
                riesgos_reales[idx_fila] = (
                    f"${float(riesgo_val):,.2f}"
                    if riesgo_val is not None
                    else f"${params['capital'] * params['riesgo_pct']:,.2f}"
                )

        pares_aporte = [
            ("Est_Neto", "Pct_Est", False),
            ("Ind_Neto", "Pct_Ind", False),
            ("Flujo_Inst", "Pct_Flujo", False),
        ]
        for col_val, col_pct, es_decimal in pares_aporte:
            pcts = (
                cuadro_est[col_pct]
                if col_pct in cuadro_est.columns
                else pd.Series(0.0, index=cuadro_est.index)
            )
            df_ejecucion[col_val] = [
                (
                    f"{float(val):.2f} ({float(pct):.1f}%)"
                    if es_decimal
                    else f"{int(round(float(val)))} ({float(pct):.1f}%)"
                )
                for val, pct in zip(df_ejecucion[col_val], pcts)
            ]

        idx_contexto = df_ejecucion.columns.get_loc("MTF_Corto")
        df_ejecucion.insert(idx_contexto, "Contexto", cuadro_est["Mult_Macro"].values)
        df_ejecucion = df_ejecucion.rename(columns={"Score_Total": "Confluencia"})

        for col in ("SL", "TP"):
            df_ejecucion[col] = df_ejecucion[col].apply(
                lambda v: (
                    "-"
                    if v == "-" or pd.isna(v)
                    else (f"${float(v):,.2f}" if not isinstance(v, str) else v)
                )
            )

        df_ejecucion["Inversion_$"] = [
            inversiones_reales.get(idx_fila, "-") for idx_fila in cuadro_est.index
        ]
        df_ejecucion["Riesgo_$"] = [
            riesgos_reales.get(idx_fila, "-") for idx_fila in cuadro_est.index
        ]
        def _fmt_acciones(v) -> str:
            if v == "-" or pd.isna(v):
                return "-"
            num = float(v)
            if permitir_frac:
                return f"{num:.2f}" if num >= 1.0 else f"{num:.4f}"
            return str(int(round(num)))

        df_ejecucion["Acciones"] = df_ejecucion["Acciones"].apply(_fmt_acciones)
        df_ejecucion["Veredicto"] = [
            veredictos_finales.get(idx_fila, "ESPERAR / NEUTRAL")
            for idx_fila in cuadro_est.index
        ]
        df_ejecucion["Sesgo"] = (
            cuadro_est["Sesgo"]
            if "Sesgo" in cuadro_est.columns
            else pd.Series("0.0%", index=cuadro_est.index)
        )
        df_ejecucion["Impulso"] = (
            cuadro_est["Impulso"]
            if "Impulso" in cuadro_est.columns
            else pd.Series("-", index=cuadro_est.index)
        )

        config_num_ejecucion = {
            "Est_Neto": st.column_config.TextColumn("Est_Neto"),
            "Ind_Neto": st.column_config.TextColumn("Ind_Neto"),
            "Flujo_Inst": st.column_config.TextColumn("Flujo_Inst"),
            "MTF_Corto": st.column_config.TextColumn("MTF Corto"),
            "MTF_Largo": st.column_config.TextColumn("MTF Largo"),
            "Contexto": st.column_config.NumberColumn(format="%.2f"),
            "Regimen": st.column_config.TextColumn("Régimen"),
            "Setup": st.column_config.TextColumn("Setup"),
            "Espacio": st.column_config.TextColumn("Espacio", width="medium"),
            "ATR": st.column_config.NumberColumn(
                "ATR",
                format="$%.2f",
                help="Volatilidad promedio por vela (ATR_14 Wilder) en el marco activo.",
            ),
            "Ext_ATR": st.column_config.NumberColumn(
                "Dist. VWAP",
                format="%+.2f ATR",
                help="Distancia entre el precio actual y el VWAP (o Ref Vol 20 en swing) medida en múltiplos de ATR_14.",
            ),
            "RVOL": st.column_config.NumberColumn(format="%.2f"),
            "Rango_ORB_%": st.column_config.NumberColumn(format="%.2f"),
            "Confluencia": st.column_config.NumberColumn(format="%.2f"),
            "Impulso": st.column_config.TextColumn("Impulso", width="medium"),
            "Acciones": st.column_config.TextColumn("Acciones"),
            "Inversion_$": st.column_config.TextColumn("Inversión $"),
            "Riesgo_$": st.column_config.TextColumn("Riesgo $"),
            "Sesgo": st.column_config.TextColumn(
                "Sesgo",
                help="Variación % total aplicada al puntaje base antes del recorte: MTF × Contexto Macro × Estructura (Régimen/Setup) × Entrada (RVOL/Extensión+Espacio).",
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
        columnas_visibles = self._obtener_columnas_visibles(vistas_efectivas)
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
        contenedor_heatmaps = st.container()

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
            favoritos_sel = st.multiselect(
                "Selecciona activos para fijar en Favoritos:",
                options=tickers_disponibles,
                key="multiselect_favoritos_ejecucion",
            )
            favoritos_sel = list(
                dict.fromkeys(str(t).strip().upper() for t in favoritos_sel)
            )
            st.session_state["favoritos_ejecucion"] = favoritos_sel
        else:
            favoritos_sel = list(
                dict.fromkeys(
                    str(t).strip().upper()
                    for t in st.session_state.get("favoritos_ejecucion", [])
                    if str(t).strip().upper() in tickers_disponibles
                )
            )

        modo_filtro = str(
            st.session_state.get(
                "filtro_filas_modo",
                params.get("filtro_filas", {}).get("modo", "Todos los activos"),
            )
        ).strip()
        tickers_filtro_esp = list(
            dict.fromkeys(
                str(t).strip().upper()
                for t in (
                    st.session_state.get("filtro_filas_especificos")
                    if "filtro_filas_especificos" in st.session_state
                    else params.get("filtro_filas", {}).get("tickers", [])
                )
                if str(t).strip()
            )
        )

        habilitar_filtro_estados = bool(
            st.session_state.get(
                "hm_filtro_estados_activo",
                params.get("hm_filtro_estados_activo", False),
            )
        )
        chk_long_alcista = bool(
            st.session_state.get(
                "hm_chk_long_alcista",
                params.get("hm_chk_long_alcista", True),
            )
        )
        chk_short_bajista = bool(
            st.session_state.get(
                "hm_chk_short_bajista",
                params.get("hm_chk_short_bajista", True),
            )
        )
        chk_neutral = bool(
            st.session_state.get(
                "hm_chk_neutral",
                params.get("hm_chk_neutral", True),
            )
        )
        subconjuntos_activos = normalizar_subconjuntos_hm(
            st.session_state.get(
                "hm_subconjuntos_estados",
                params.get("hm_subconjuntos_estados", []),
            )
        )

        aviso_heatmap = ""
        if modo_filtro == "Solo favoritos" and not favoritos_sel:
            aviso_heatmap = (
                "Todavia no hay favoritos marcados para mostrar en los mapas de calor."
            )
        elif modo_filtro == "Activos en específico" and not tickers_filtro_esp:
            aviso_heatmap = (
                "Selecciona al menos un activo en 'Ajustes Avanzados -> Filtrar filas de tablas' para los mapas de calor."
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
            long_alcista=chk_long_alcista,
            short_bajista=chk_short_bajista,
            neutral=chk_neutral,
            subconjuntos=subconjuntos_activos,
        )

        if not aviso_heatmap and (est_hm_final.empty or ind_hm_final.empty):
            if habilitar_filtro_estados and not subconjuntos_activos:
                aviso_heatmap = (
                    "Agrega al menos un subconjunto de estados en el sidebar para mostrar filas."
                )
            else:
                aviso_heatmap = (
                    "No hay filas que coincidan con los filtros seleccionados en los mapas de calor."
                )

        with contenedor_heatmaps:
            if aviso_heatmap or est_hm_final.empty or ind_hm_final.empty:
                st.info(
                    aviso_heatmap
                    or "Sin filas para mostrar en los mapas de calor con el filtro actual."
                )
            else:
                col_hm1, col_hm2 = st.columns(2)
                with col_hm1:
                    fig_heatmap_est = IntradayChartsView.graficar_matriz_consenso(
                        est_hm_final, marco=marco_activo
                    )
                    st.plotly_chart(fig_heatmap_est, width="stretch")
                with col_hm2:
                    fig_heatmap_ind = IntradayChartsView.graficar_matriz_indicadores(
                        ind_hm_final, marco=marco_activo
                    )
                    st.plotly_chart(fig_heatmap_ind, width="stretch")

        if not ocultar_favoritos:
            if not columnas_visibles:
                st.info("Todavía no se han añadido vistas")
            elif not favoritos_sel:
                st.info("Todavia no hay favoritos")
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

        if not ocultar_ejecucion:
            st.markdown("#### Cuadro Detallado de Ejecución y Sizing")
            if not columnas_visibles:
                st.info("Todavía no se han añadido vistas")
            else:
                self._render_tabla_estilizada(
                    df=df_ejecucion,
                    columnas_visibles=columnas_visibles,
                    config_num=config_num_ejecucion,
                    umbral_espacio_pct=float(params.get("espacio_min_tp_pct", 50.0)),
                    umbral_espacio_atr=float(params.get("espacio_min_atr", 1.50)),
                )