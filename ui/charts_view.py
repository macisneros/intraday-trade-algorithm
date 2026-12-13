import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
from advisor.calibracion_probabilidad import formatear_etiqueta_r

_CHARTS_SOLO_PRECIO_DEFECTO = True
_CHARTS_CAL_R_REV = 2


class IntradayChartsView:
    """Genera visualizaciones interactivas con Plotly para Day Trading y Swing Trading."""

    MARCOS_SWING = {"4h", "1D", "1W"}

    # Márgenes del gráfico de velas (eje de precios a la derecha). Los paneles de abajo usan los
    # mismos para que cada vela quede justo encima de su barra, como en TradingView.
    MARGEN_IZQ_PRECIO = 10
    MARGEN_DER_PRECIO = 70

    @classmethod
    def alinear_con_precio(cls, fig: go.Figure, uirevision: str | None = None) -> go.Figure:
        """Prepara un panel inferior (Volumen, Squeeze, Votos, Confluencia) para ir alineado bajo el
        gráfico de velas: mismos márgenes laterales, eje Y a la derecha, desplazar arrastrando y una
        marca (`meta`) para que el script de la página sincronice su zoom con el de las velas."""
        margen = fig.layout.margin
        fig.update_layout(
            margin=dict(
                l=cls.MARGEN_IZQ_PRECIO,
                r=cls.MARGEN_DER_PRECIO,
                t=margen.t if margen.t is not None else 60,
                b=margen.b if margen.b is not None else 20,
            ),
            dragmode="pan",
            hovermode="x",
            meta={"warren_panel": "inferior"},
            # Misma `uirevision` que las velas: al refrescar datos (p. ej. ⏭) conserva el zoom actual.
            uirevision=uirevision,
        )
        fig.update_xaxes(
            nticks=15,
            automargin="height",
            showspikes=True,
            spikemode="across",
            spikesnap="cursor",
            spikedash="dash",
            spikecolor="#9598a1",
            spikethickness=1,
        )
        # Eje Y fijo: la rueda y el arrastre solo mueven el tiempo (el zoom lo marca el gráfico de velas).
        fig.update_yaxes(side="right", automargin=False, fixedrange=True)
        return fig

    @classmethod
    def _etiqueta_estilo(cls, marco: str) -> str:
        return "Swing Trading" if str(marco) in cls.MARCOS_SWING else "Day Trading"

    @classmethod
    def graficar_matriz_consenso(cls, df_est: pd.DataFrame, marco: str = "5m") -> go.Figure:
        """Mapa de calor visual de las estrategias no redundantes por activo."""
        candidatas_est = ["E1_ORB", "E2_VWAP", "E3_ST", "E4_SQZ", "E5_VOL", "E6_PB"]
        cols_estrategias = [c for c in candidatas_est if c in df_est.columns]
        if not cols_estrategias:
            cols_estrategias = [
                c for c in df_est.columns
                if c.startswith("E") and len(c) > 1 and c[1].isdigit()
            ]

        mapa_valores = {"LONG": 1, "NEUTRAL": 0, "SHORT": -1}

        z_matrix = (
            df_est[cols_estrategias]
            .apply(lambda col: col.map(mapa_valores).fillna(0))
            .to_numpy(dtype=float)
        )
        text_matrix = df_est[cols_estrategias].replace({"LONG": "▲ LONG", "SHORT": "▼ SHORT"}).to_numpy()
        estilo = cls._etiqueta_estilo(marco)

        fig = go.Figure(
            data=go.Heatmap(
                z=z_matrix,
                x=cols_estrategias,
                y=df_est["Ticker"],
                text=text_matrix,
                texttemplate="%{text}",
                textfont={"size": 12, "color": "white"},
                colorscale=[
                    [0.0, "#b3312c"],
                    [0.5, "#3a3f4b"],
                    [1.0, "#1b7a2a"],
                ],
                zmin=-1,
                zmax=1,
                showscale=False,
                xgap=3,
                ygap=3,
            )
        )

        fig.update_layout(
            title=f"Matriz de Votos de Estrategias",
            height=max(320, len(df_est) * 42 + 120),
            margin=dict(l=20, r=20, t=80, b=20),
            xaxis_side="top",
            yaxis=dict(autorange="reversed"),
            template="plotly_dark",
        )
        return fig

    @classmethod
    def graficar_matriz_indicadores(cls, df_ind: pd.DataFrame, marco: str = "5m") -> go.Figure:
        """Mapa de calor visual de los indicadores técnicos ortogonales."""
        candidatas_ind = ["I1_EMA", "I2_ADX", "I3_RSI", "I4_BB"]
        cols_indicadores = [c for c in candidatas_ind if c in df_ind.columns]
        if not cols_indicadores:
            cols_indicadores = [
                c for c in df_ind.columns
                if c.startswith("I") and len(c) > 1 and c[1].isdigit()
            ]

        mapa_valores = {"ALCISTA": 1, "NEUTRAL": 0, "BAJISTA": -1}

        z_matrix = (
            df_ind[cols_indicadores]
            .apply(lambda col: col.map(mapa_valores).fillna(0))
            .to_numpy(dtype=float)
        )
        text_matrix = df_ind[cols_indicadores].replace({"ALCISTA": "▲ ALCISTA", "BAJISTA": "▼ BAJISTA"}).to_numpy()
        estilo = cls._etiqueta_estilo(marco)

        fig = go.Figure(
            data=go.Heatmap(
                z=z_matrix,
                x=cols_indicadores,
                y=df_ind["Ticker"],
                text=text_matrix,
                texttemplate="%{text}",
                textfont={"size": 11, "color": "white"},
                colorscale=[
                    [0.0, "#b3312c"],
                    [0.5, "#3a3f4b"],
                    [1.0, "#1b7a2a"],
                ],
                zmin=-1,
                zmax=1,
                showscale=False,
                xgap=3,
                ygap=3,
            )
        )

        fig.update_layout(
            title=f"Matriz de Salud de Indicadores",
            height=max(320, len(df_ind) * 42 + 120),
            margin=dict(l=20, r=20, t=80, b=20),
            xaxis_side="top",
            yaxis=dict(autorange="reversed"),
            template="plotly_dark",
        )
        return fig

    @staticmethod
    def votos_por_vela(
        advisor,
        df_marco: pd.DataFrame,
        df_5m: pd.DataFrame | None,
        es_swing: bool,
        df_visibles: pd.DataFrame,
    ) -> pd.DataFrame:
        """Recalcula, vela a vela, los mismos votos de los mapas de calor (6 estrategias + 4
        indicadores) usando solo los datos disponibles hasta el cierre de cada vela.
        Solo para las velas visibles; no toca ningún cálculo del tablero."""
        cols_est = ["E1_ORB", "E2_VWAP", "E3_ST", "E4_SQZ", "E5_VOL", "E6_PB"]
        cols_ind = ["I1_EMA", "I2_ADX", "I3_RSI", "I4_BB"]
        if (
            df_marco is None or df_marco.empty or df_visibles is None or df_visibles.empty
            or not isinstance(df_marco.index, pd.DatetimeIndex)
        ):
            return pd.DataFrame()

        df_m = advisor._asegurar_indicadores(df_marco)
        df_5 = (
            advisor._asegurar_indicadores(df_5m)
            if isinstance(df_5m, pd.DataFrame) and not df_5m.empty
            else None
        )
        idx = df_m.index
        filas = []
        for ts in df_visibles.index:
            pos = idx.searchsorted(ts, side="right")  # velas hasta ts incluida
            if pos <= 0:
                continue
            sub_m = df_m.iloc[:pos]
            sub_5 = None
            orb_h, orb_l, rango_orb = None, None, 0.0
            if df_5 is not None:
                corte = idx[pos] if pos < len(idx) else None  # inicio de la vela siguiente
                sub_5 = df_5[df_5.index < corte] if corte is not None else df_5
                if not es_swing and not sub_5.empty:
                    orb_h, orb_l, rango_orb = advisor._metricas_orb_5m(sub_5)
            try:
                ind = advisor._evaluar_indicadores(sub_m, es_swing=es_swing) or {}
                est = advisor._evaluar_estrategias(
                    sub_m, sub_5, orb_h, orb_l, rango_orb, es_swing=es_swing
                ) or {}
            except Exception:
                continue
            e_long = [c for c in cols_est if est.get(c) == "LONG"]
            e_short = [c for c in cols_est if est.get(c) == "SHORT"]
            i_alc = [c for c in cols_ind if ind.get(c) == "ALCISTA"]
            i_baj = [c for c in cols_ind if ind.get(c) == "BAJISTA"]
            filas.append({
                "ts": ts,
                "Alcistas": len(e_long) + len(i_alc),
                "Bajistas": len(e_short) + len(i_baj),
                "Est_Long": len(e_long),
                "Est_Short": len(e_short),
                "Ind_Alc": len(i_alc),
                "Ind_Baj": len(i_baj),
                "Lst_Est_Long": ", ".join(e_long) or "—",
                "Lst_Est_Short": ", ".join(e_short) or "—",
                "Lst_Ind_Alc": ", ".join(i_alc) or "—",
                "Lst_Ind_Baj": ", ".join(i_baj) or "—",
                "Det_Alc": f"Estrategias LONG: {', '.join(e_long) or '—'}<br>Indicadores ALCISTA: {', '.join(i_alc) or '—'}",
                "Det_Baj": f"Estrategias SHORT: {', '.join(e_short) or '—'}<br>Indicadores BAJISTA: {', '.join(i_baj) or '—'}",
            })
        return pd.DataFrame(filas)

    @classmethod
    def graficar_barras_votos_tiempo(
        cls, df_votos: pd.DataFrame, ticker: str, marco: str
    ) -> go.Figure:
        """Barras verticales por vela: arriba = votos alcistas, abajo = bajistas.
        Estrategias en azul (ambos lados); indicadores en verde (alcistas) y rojo (bajistas)."""
        if marco in ("1D", "1W"):
            etiquetas = pd.DatetimeIndex(df_votos["ts"]).strftime("%Y-%m-%d")
        else:
            etiquetas = pd.DatetimeIndex(df_votos["ts"]).strftime("%d/%m %H:%M")
        etiquetas = list(etiquetas)
        maximo = 10
        azul = "#3b82f6"

        fig = go.Figure()
        # Estrategias (azul) pegadas al 0, indicadores encima/debajo en verde/rojo.
        fig.add_trace(go.Bar(
            x=etiquetas, y=df_votos["Est_Long"].astype(int).tolist(),
            name="Estrategias", legendgroup="est", marker_color=azul,
            customdata=df_votos["Lst_Est_Long"].tolist(),
            hovertemplate="<b>%{x}</b> · %{y} estrategias LONG: %{customdata}<extra></extra>",
        ))
        fig.add_trace(go.Bar(
            x=etiquetas, y=df_votos["Ind_Alc"].astype(int).tolist(),
            name="Indicadores alcistas", marker_color="#2ca02c",
            customdata=df_votos["Lst_Ind_Alc"].tolist(),
            hovertemplate="<b>%{x}</b> · %{y} indicadores ALCISTA: %{customdata}<extra></extra>",
        ))
        fig.add_trace(go.Bar(
            x=etiquetas, y=[-int(v) for v in df_votos["Est_Short"].tolist()],
            name="Estrategias", legendgroup="est", showlegend=False, marker_color=azul,
            customdata=list(zip(df_votos["Est_Short"].astype(int), df_votos["Lst_Est_Short"])),
            hovertemplate="<b>%{x}</b> · %{customdata[0]} estrategias SHORT: %{customdata[1]}<extra></extra>",
        ))
        fig.add_trace(go.Bar(
            x=etiquetas, y=[-int(v) for v in df_votos["Ind_Baj"].tolist()],
            name="Indicadores bajistas", marker_color="#d9534f",
            customdata=list(zip(df_votos["Ind_Baj"].astype(int), df_votos["Lst_Ind_Baj"])),
            hovertemplate="<b>%{x}</b> · %{customdata[0]} indicadores BAJISTA: %{customdata[1]}<extra></extra>",
        ))
        fig.update_layout(
            title=f"{ticker} ({marco}) — Votos por vela (estrategias + indicadores)",
            barmode="relative",
            bargap=0.15,
            height=380,
            margin=dict(l=20, r=20, t=60, b=20),
            template="plotly_dark",
            xaxis=dict(type="category", nticks=20),
            yaxis=dict(
                range=[-maximo - 0.5, maximo + 0.5], zeroline=True,
                zerolinecolor="#facc15", zerolinewidth=2,
                tickvals=list(range(-maximo, maximo + 1, 2)),
                ticktext=[str(abs(v)) for v in range(-maximo, maximo + 1, 2)],
            ),
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        )
        # Línea de referencia (0) en ámbar, por encima de las barras para que resalte junto al azul.
        fig.add_hline(y=0, line_color="#facc15", line_width=2, layer="above")
        return fig

    @staticmethod
    def confluencia_por_vela(
        advisor,
        ticker: str,
        marco: str,
        datos_ticker: dict,
        df_spy: pd.DataFrame | None,
        es_swing: bool,
        df_visibles: pd.DataFrame,
        periodo_ema: int,
        confluencia_actual: float | None = None,
    ) -> pd.DataFrame:
        """Confluencia (Score_Total) de cada vela y su EMA, con el mismo cálculo que usa el Impulso y la
        columna "Confluencia (EMA)". La última vela se iguala a la Confluencia de la tabla. Devuelve columnas ts, conf, ema solo para las velas visibles."""
        from advisor.desaceleracion import _construir_series_historicas

        df_raw = datos_ticker.get(marco) if isinstance(datos_ticker, dict) else None
        if (
            advisor is None
            or not isinstance(df_raw, pd.DataFrame)
            or df_raw.empty
            or not isinstance(df_visibles, pd.DataFrame)
            or df_visibles.empty
        ):
            return pd.DataFrame()

        asegurar = getattr(advisor, "_asegurar_indicadores", None)
        df_m = asegurar(df_raw) if callable(asegurar) else df_raw
        dfs_prep: dict = {}
        for m_k, df_k in datos_ticker.items():
            if isinstance(df_k, pd.DataFrame) and not df_k.empty:
                dfs_prep[m_k] = asegurar(df_k) if callable(asegurar) else df_k
            else:
                dfs_prep[m_k] = None
        dfs_prep[marco] = df_m

        # Velas desde la primera visible hasta la última, más calentamiento para la EMA.
        try:
            pos_ini = int(df_m.index.get_indexer([df_visibles.index[0]])[0])
        except Exception:
            pos_ini = -1
        if pos_ini < 0:
            pos_ini = max(0, len(df_m) - len(df_visibles))
        calentamiento = max(30, 3 * int(periodo_ema))
        max_velas = min(len(df_m), (len(df_m) - pos_ini) + calentamiento)

        series = _construir_series_historicas(
            advisor=advisor,
            ticker=str(ticker),
            marco=str(marco),
            df_m=df_m,
            dfs_prep=dfs_prep,
            df_spy=df_spy,
            es_swing=es_swing,
            max_velas=max_velas,
        )
        scores = series.get("score_total")
        if scores is None or len(scores) == 0:
            return pd.DataFrame()
        n = len(scores)
        conf = pd.Series(np.asarray(scores, dtype=float), index=df_m.index[-n:])
        if confluencia_actual is not None and np.isfinite(confluencia_actual):
            conf.iloc[-1] = float(confluencia_actual)
        ema = conf.ewm(span=max(2, int(periodo_ema)), adjust=False).mean()
        df_out = pd.DataFrame({"ts": conf.index, "conf": conf.to_numpy(), "ema": ema.to_numpy()})
        df_out = df_out[df_out["ts"].isin(df_visibles.index)]
        return df_out.reset_index(drop=True)

    @classmethod
    def graficar_confluencia_ema(
        cls,
        df_conf: pd.DataFrame,
        ticker: str,
        marco: str,
        periodo_ema: int,
        umbral: float | None = None,
    ) -> go.Figure:
        """Línea de la Confluencia por vela (fina) y su EMA (gruesa), con el umbral del veredicto."""
        if marco in ("1D", "1W"):
            etiquetas = list(pd.DatetimeIndex(df_conf["ts"]).strftime("%Y-%m-%d"))
        else:
            etiquetas = list(pd.DatetimeIndex(df_conf["ts"]).strftime("%d/%m %H:%M"))
        ema = df_conf["ema"].astype(float)
        fig = go.Figure()
        fig.add_trace(go.Scatter(
            x=etiquetas, y=df_conf["conf"].astype(float).round(2).tolist(),
            name="Confluencia", mode="lines",
            line=dict(color="rgba(148,163,184,0.55)", width=1),
            hovertemplate="<b>%{x}</b> · Confluencia %{y:.2f}<extra></extra>",
        ))
        # EMA en dos tramos de color: verde por encima de 0, rojo por debajo.
        fig.add_trace(go.Scatter(
            x=etiquetas, y=[round(v, 2) if v >= 0 else None for v in ema],
            name=f"EMA {int(periodo_ema)} (alcista)", mode="lines", connectgaps=False,
            line=dict(color="#22c55e", width=3),
            hovertemplate="<b>%{x}</b> · EMA %{y:.2f}<extra></extra>",
        ))
        fig.add_trace(go.Scatter(
            x=etiquetas, y=[round(v, 2) if v < 0 else None for v in ema],
            name=f"EMA {int(periodo_ema)} (bajista)", mode="lines", connectgaps=False,
            line=dict(color="#ef4444", width=3),
            hovertemplate="<b>%{x}</b> · EMA %{y:.2f}<extra></extra>",
        ))
        fig.add_hline(y=0, line_color="#facc15", line_width=2, layer="above")
        if umbral is not None and umbral > 0:
            for y_u in (umbral, -umbral):
                fig.add_hline(
                    y=y_u, line_color="#94a3b8", line_width=1, line_dash="dash",
                    annotation_text=f"Umbral {y_u:+g}", annotation_position="top left",
                    annotation_font_color="#94a3b8",
                )
        fig.update_layout(
            title=f"{ticker} ({marco}) — Confluencia y su EMA {int(periodo_ema)}",
            height=380,
            margin=dict(l=20, r=20, t=60, b=20),
            template="plotly_dark",
            xaxis=dict(type="category", nticks=20),
            yaxis=dict(range=[-10.5, 10.5], tickvals=list(range(-10, 11, 2))),
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        )
        return fig

    @staticmethod
    def sesiones_velas(df: pd.DataFrame) -> list:
        """Fechas (sesiones) presentes en el marco, de la más reciente a la más antigua."""
        if not isinstance(df, pd.DataFrame) or df.empty or not isinstance(df.index, pd.DatetimeIndex):
            return []
        return sorted(set(df.index.date), reverse=True)

    @staticmethod
    def horas_velas_sesion(df: pd.DataFrame, fecha) -> list[str]:
        """Horas (HH:MM) de las velas de una sesión, en el paso del propio marco."""
        if not isinstance(df, pd.DataFrame) or df.empty or not isinstance(df.index, pd.DatetimeIndex):
            return []
        idx_ses = df.index[df.index.date == fecha]
        return list(dict.fromkeys(ts.strftime("%H:%M") for ts in idx_ses))

    @staticmethod
    def recortar_velas_visibles(
        df: pd.DataFrame,
        es_swing: bool,
        hora_desde: tuple | None = None,
        n_velas: int = 120,
    ) -> pd.DataFrame:
        """Velas a dibujar: desde (sesión, HH:MM) hasta la última vela, o las últimas N si no hay inicio.

        `hora_desde` puede traer además un fin: (fecha_ini, HH:MM_ini, fecha_fin, HH:MM_fin).
        """
        n = max(5, int(n_velas or 120))
        if (
            es_swing
            or not hora_desde
            or not isinstance(df.index, pd.DatetimeIndex)
            or df.empty
        ):
            return df.tail(n)
        fecha_ini, hhmm_ini = hora_desde[0], hora_desde[1]
        fechas = df.index.date
        horas = df.index.strftime("%H:%M")
        mascara = (fechas > fecha_ini) | ((fechas == fecha_ini) & (horas >= str(hhmm_ini)))
        if len(hora_desde) >= 4 and hora_desde[2] is not None:
            fecha_fin, hhmm_fin = hora_desde[2], hora_desde[3]
            mascara &= (fechas < fecha_fin) | ((fechas == fecha_fin) & (horas <= str(hhmm_fin)))
        sel = df[mascara]
        return sel if not sel.empty else df.tail(n)

    @staticmethod
    def _dibujar_perfil_volumen(fig: go.Figure, perfil: dict) -> None:
        """Perfil de volumen (de `advisor.perfil_volumen.perfil_volumen_sesion`) en barras horizontales
        semitransparentes pegadas al borde derecho de las velas, con POC y zona de valor (VAH/VAL)."""
        try:
            vol = np.asarray(perfil["volumen"], dtype=float)
            centros = np.asarray(perfil["centros"], dtype=float)
            bordes = np.asarray(perfil["bordes"], dtype=float)
            i_poc, i_val, i_vah = int(perfil["i_poc"]), int(perfil["i_val"]), int(perfil["i_vah"])
        except (KeyError, TypeError, ValueError):
            return
        if len(vol) == 0 or not np.isfinite(vol).all() or vol.max() <= 0:
            return
        colores = [
            "rgba(255,193,7,0.55)" if i == i_poc
            else ("rgba(41,98,255,0.28)" if i_val <= i <= i_vah else "rgba(120,123,134,0.22)")
            for i in range(len(vol))
        ]
        fig.add_trace(
            go.Bar(
                x=vol,
                y=centros,
                orientation="h",
                xaxis="x9",
                yaxis="y",
                width=float(bordes[1] - bordes[0]) * 0.9,
                marker=dict(color=colores, line=dict(width=0)),
                name="Perfil de volumen",
                hoverinfo="skip",
                showlegend=False,
            )
        )
        # Eje propio (oculto y fijo) con el rango invertido: las barras nacen en el borde derecho y la
        # más larga ocupa ~1/4 del ancho. No se mueve al desplazar ni al hacer zoom en el tiempo.
        # (x9 para no chocar con los ejes de los subgráficos; su tipo se fija al final de graficar_velas_mtf.)
        fig.update_layout(
            xaxis9=dict(overlaying="x", range=[float(vol.max()) * 4.0, 0.0], visible=False, fixedrange=True)
        )
        for clave, nombre, color, dash in (
            ("poc", "POC", "#ffc107", "solid"),
            ("vah", "VAH", "#5c8dff", "dot"),
            ("val", "VAL", "#5c8dff", "dot"),
        ):
            valor = perfil.get(clave)
            if valor is None or not np.isfinite(valor):
                continue
            fig.add_hline(y=float(valor), line_color=color, line_dash=dash, line_width=1.1, row=1, col=1)
            # Etiqueta en el eje de precios (como la del último precio), sin tapar velas.
            fig.add_annotation(
                x=1,
                xref="x domain",
                xanchor="left",
                y=float(valor),
                yref="y",
                text=f"{nombre} {float(valor):,.2f}",
                showarrow=False,
                font=dict(color="#0f0f10" if clave == "poc" else "white", size=9),
                bgcolor=color,
                borderpad=2,
            )

    @classmethod
    def graficar_velas_mtf(
        cls,
        df: pd.DataFrame,
        ticker: str,
        marco: str,
        orb_high: float | None = None,
        orb_low: float | None = None,
        niveles_clave: dict[str, float] | None = None,
        posiciones_ticker: list[dict] | None = None,
        hora_desde: tuple | None = None,
        n_velas: int = 120,
        incluir_volumen: bool = True,
        niveles_htf: list[dict] | None = None,
        perfil_volumen: dict | None = None,
    ) -> go.Figure:
        """Gráfico técnico completo con Velas, Referencia/VWAP, EMAs, SuperTrend, Volumen y Squeeze.

        `hora_desde` / `n_velas` solo recortan lo que se DIBUJA: los indicadores ya vienen
        calculados sobre el histórico completo, así que no cambia ningún cálculo.
        """
        es_swing = str(marco) in cls.MARCOS_SWING
        df_plot = cls.recortar_velas_visibles(df, es_swing, hora_desde, n_velas).copy()
        estilo = cls._etiqueta_estilo(marco)

        if marco in ("1D", "1W"):
            fechas_str = df_plot.index.strftime("%Y-%m-%d")
        else:
            fechas_str = df_plot.index.strftime("%d/%m %H:%M")

        titulo_precio = f"{ticker} ({marco} · {estilo}) — Acción del Precio, VWAP/Ref, SuperTrend"
        if incluir_volumen:
            fig = make_subplots(
                rows=3,
                cols=1,
                shared_xaxes=True,
                vertical_spacing=0.04,
                row_heights=[0.62, 0.18, 0.20],
                subplot_titles=(titulo_precio, "Volumen & RVOL", "TTM Squeeze Momentum"),
            )
            fila_sqz = 3
        else:
            # Volumen y Squeeze se dibujan aparte (graficar_volumen / graficar_squeeze),
            # elegibles desde la lista "Gráfico inferior".
            fig = make_subplots(rows=1, cols=1, subplot_titles=(titulo_precio,))
            fila_sqz = None

        fig.add_trace(
            go.Candlestick(
                x=fechas_str,
                open=df_plot["Open"],
                high=df_plot["High"],
                low=df_plot["Low"],
                close=df_plot["Close"],
                name="Precio",
                # Estilo tipo TradingView: cuerpos rellenos y mechas finas.
                increasing=dict(line=dict(color="#089981", width=1), fillcolor="#089981"),
                decreasing=dict(line=dict(color="#f23645", width=1), fillcolor="#f23645"),
                whiskerwidth=0,
                # Sin cuadro flotante (tapaba las velas): apertura, máx., mín., cierre y volumen se
                # muestran en una línea fija arriba a la izquierda (`inyectar_conservar_vista_velas`).
                hoverinfo="x",  # solo la fecha en el eje X
                customdata=(
                    pd.to_numeric(df_plot["Volume"], errors="coerce").fillna(0).values
                    if "Volume" in df_plot.columns
                    else None
                ),
            ),
            row=1,
            col=1,
        )

        nombre_vwap = "Ref Vol (20)" if es_swing else "VWAP"
        if "VWAP" in df_plot.columns:
            fig.add_trace(
                go.Scatter(
                    x=fechas_str,
                    y=df_plot["VWAP"],
                    name=nombre_vwap,
                    line=dict(color="#ff9800", width=2),
                    visible="legendonly",
                ),
                row=1,
                col=1,
            )
        if not es_swing and "VWAP_Upper_2" in df_plot.columns and "VWAP_Lower_2" in df_plot.columns:
            fig.add_trace(
                go.Scatter(
                    x=fechas_str,
                    y=df_plot["VWAP_Upper_2"],
                    name="VWAP +2σ",
                    line=dict(color="rgba(255, 152, 0, 0.45)", width=1, dash="dash"),
                    visible="legendonly",
                ),
                row=1,
                col=1,
            )
            fig.add_trace(
                go.Scatter(
                    x=fechas_str,
                    y=df_plot["VWAP_Lower_2"],
                    name="VWAP -2σ",
                    line=dict(color="rgba(255, 152, 0, 0.45)", width=1, dash="dash"),
                    visible="legendonly",
                ),
                row=1,
                col=1,
            )
        if "EMA_9" in df_plot.columns:
            fig.add_trace(
                go.Scatter(
                    x=fechas_str,
                    y=df_plot["EMA_9"],
                    name="EMA 9",
                    line=dict(color="#29b6f6", width=1.2),
                    visible="legendonly",
                ),
                row=1,
                col=1,
            )
        if "EMA_21" in df_plot.columns:
            fig.add_trace(
                go.Scatter(
                    x=fechas_str,
                    y=df_plot["EMA_21"],
                    name="EMA 21",
                    line=dict(color="#ab47bc", width=1.2),
                    visible="legendonly",
                ),
                row=1,
                col=1,
            )

        if "SuperTrend" in df_plot.columns and "SuperTrend_Dir" in df_plot.columns:
            st_alcista = df_plot["SuperTrend"].where(df_plot["SuperTrend_Dir"] == 1)
            st_bajista = df_plot["SuperTrend"].where(df_plot["SuperTrend_Dir"] == -1)
            fig.add_trace(
                go.Scatter(
                    x=fechas_str,
                    y=st_alcista,
                    name="SuperTrend (+)",
                    line=dict(color="#00e676", width=1.5, dash="dot"),
                    visible="legendonly",
                ),
                row=1,
                col=1,
            )
            fig.add_trace(
                go.Scatter(
                    x=fechas_str,
                    y=st_bajista,
                    name="SuperTrend (-)",
                    line=dict(color="#ff1744", width=1.5, dash="dot"),
                    visible="legendonly",
                ),
                row=1,
                col=1,
            )

        if not es_swing and orb_high is not None and orb_low is not None:
            fig.add_hline(
                y=orb_high,
                line_dash="dash",
                line_color="#4caf50",
                annotation_text="ORB High",
                annotation_position="top left",
                row=1,
                col=1,
            )
            fig.add_hline(
                y=orb_low,
                line_dash="dash",
                line_color="#f44336",
                annotation_text="ORB Low",
                annotation_position="bottom left",
                row=1,
                col=1,
            )

        if isinstance(niveles_clave, dict) and niveles_clave:
            estilos_niveles = {
                "Máx. ayer": ("#ff8a65", "dot", "top right"),
                "Mín. ayer": ("#4db6ac", "dot", "bottom right"),
                "Cierre ayer": ("#90a4ae", "dashdot", "top right"),
                "Máx. Pre": ("#f48fb1", "dot", "top right"),
                "Mín. Pre": ("#80deea", "dot", "bottom right"),
                "Máx. semana": ("#ff8a65", "dot", "top right"),
                "Mín. semana": ("#4db6ac", "dot", "bottom right"),
                "Máx. 12 sem.": ("#ff8a65", "dot", "top right"),
                "Mín. 12 sem.": ("#4db6ac", "dot", "bottom right"),
            }
            niveles_validos = [
                (nombre_niv, float(val_niv))
                for nombre_niv, val_niv in niveles_clave.items()
                if val_niv is not None and pd.notna(val_niv) and float(val_niv) > 0.0
            ]
            # Detectar niveles muy cercanos entre sí para evitar que sus etiquetas se encimen
            precios_visibles = list(
                pd.to_numeric(df_plot["High"], errors="coerce").dropna().tolist()
            ) + list(pd.to_numeric(df_plot["Low"], errors="coerce").dropna().tolist()) + [
                v for _, v in niveles_validos
            ]
            rango_y = (
                max(precios_visibles) - min(precios_visibles)
                if len(precios_visibles) >= 2
                else 1.0
            )
            umbral_solape = max(0.01, rango_y * 0.045)
            niveles_ordenados = sorted(niveles_validos, key=lambda x: x[1])
            ultimo_y_der: float | None = None

            for nombre_niv, val_f in niveles_ordenados:
                color_n, dash_n, pos_n = estilos_niveles.get(
                    nombre_niv, ("#b0bec5", "dot", "top right")
                )
                yshift_n = 0
                if ultimo_y_der is not None and abs(val_f - ultimo_y_der) < umbral_solape:
                    if nombre_niv == "Cierre ayer":
                        pos_n = "top left"
                    else:
                        pos_n = "top right"
                        yshift_n = 11
                if pos_n.endswith("right"):
                    ultimo_y_der = val_f
                fig.add_hline(
                    y=val_f,
                    line_dash=dash_n,
                    line_color=color_n,
                    line_width=1.2,
                    annotation_text=f"{nombre_niv} ${val_f:,.2f}",
                    annotation_position=pos_n,
                    annotation_font_size=10,
                    annotation_font_color=color_n,
                    annotation_yshift=yshift_n,
                    row=1,
                    col=1,
                )

        # Máx./mín. del día, semana o mes anterior cerca del precio (los mismos del aviso 🧱). Si coincide
        # con una línea que ya está (p. ej. "Mín. ayer" = mínimo 1D) solo se añade la etiqueta.
        if not es_swing and isinstance(niveles_htf, list) and niveles_htf:
            ya_dibujados = [
                float(v) for v in (niveles_clave or {}).values() if v is not None and pd.notna(v)
            ]
            for nv in niveles_htf:
                try:
                    val_h = float(nv["nivel"])
                except (KeyError, TypeError, ValueError):
                    continue
                es_res = str(nv.get("tipo")) == "Resistencia"
                color_h = "#ef5350" if es_res else "#26a69a"
                coincide = any(abs(val_h - v) <= max(0.01, val_h * 0.0005) for v in ya_dibujados)
                fig.add_hline(
                    y=val_h,
                    line_dash="longdash",
                    line_color=("rgba(0,0,0,0)" if coincide else color_h),
                    line_width=1.3,
                    annotation_text=(
                        f"🧱 {'Resistencia' if es_res else 'Soporte'} "
                        f"{'·'.join(nv.get('marcos') or [])} ${val_h:,.2f}"
                    ),
                    annotation_position=("top left" if es_res else "bottom left"),
                    annotation_font_size=10,
                    annotation_font_color=color_h,
                    row=1,
                    col=1,
                )

        if isinstance(perfil_volumen, dict):
            cls._dibujar_perfil_volumen(fig, perfil_volumen)

        if isinstance(posiciones_ticker, list) and posiciones_ticker:
            for pos in posiciones_ticker:
                if not isinstance(pos, dict):
                    continue
                dir_p = str(pos.get("direccion", "LONG")).upper()
                es_fict = bool(pos.get("ficticia", False))
                p_ent = pos.get("precio_entrada")
                p_sl = pos.get("sl")
                p_tp = pos.get("tp")
                if p_ent is not None and pd.notna(p_ent) and float(p_ent) > 0.0:
                    v_ent = float(p_ent)
                    fig.add_hline(
                        y=v_ent,
                        line_dash=("dot" if es_fict else "solid"),
                        line_color=("#ba68c8" if es_fict else "#2979ff"),
                        line_width=2.0,
                        annotation_text=(
                            f"🧪 Entrada {dir_p} (Ficticia) ${v_ent:,.2f}"
                            if es_fict
                            else f"📌 Entrada {dir_p} ${v_ent:,.2f}"
                        ),
                        annotation_position="top left",
                        annotation_font_size=10,
                        annotation_font_color=("#e1bee7" if es_fict else "#82b1ff"),
                        row=1,
                        col=1,
                    )
                if p_sl is not None and pd.notna(p_sl) and float(p_sl) > 0.0:
                    v_sl = float(p_sl)
                    fig.add_hline(
                        y=v_sl,
                        line_dash=("dot" if es_fict else "dash"),
                        line_color="#ff5252",
                        line_width=1.8,
                        annotation_text=(
                            f"🛑 SL Ficticia ${v_sl:,.2f}"
                            if es_fict
                            else f"🛑 SL Pos. ${v_sl:,.2f}"
                        ),
                        annotation_position="bottom left",
                        annotation_font_size=10,
                        annotation_font_color="#ff8a80",
                        row=1,
                        col=1,
                    )
                if p_tp is not None and pd.notna(p_tp) and float(p_tp) > 0.0:
                    v_tp = float(p_tp)
                    fig.add_hline(
                        y=v_tp,
                        line_dash=("dot" if es_fict else "dash"),
                        line_color="#00e676",
                        line_width=1.8,
                        annotation_text=(
                            f"🎯 TP Ficticia ${v_tp:,.2f}"
                            if es_fict
                            else f"🎯 TP Pos. ${v_tp:,.2f}"
                        ),
                        annotation_position="top left",
                        annotation_font_size=10,
                        annotation_font_color="#69f0ae",
                        row=1,
                        col=1,
                    )

        colores_vol = [
            "#26a69a" if c >= o else "#ef5350"
            for c, o in zip(df_plot["Close"], df_plot["Open"])
        ]
        if incluir_volumen:
            fig.add_trace(
                go.Bar(x=fechas_str, y=df_plot["Volume"], name="Volumen", marker_color=colores_vol, showlegend=False),
                row=2,
                col=1,
            )

        if fila_sqz is not None:
            for traza in cls._trazas_squeeze(df_plot, fechas_str, visible="legendonly"):
                fig.add_trace(traza, row=fila_sqz, col=1)

        # Último precio: línea punteada y etiqueta en el eje derecho (verde/rojo según la última vela).
        if not df_plot.empty:
            ult_c = float(df_plot["Close"].iloc[-1])
            ult_o = float(df_plot["Open"].iloc[-1])
            color_ult = "#089981" if ult_c >= ult_o else "#f23645"
            fig.add_hline(
                y=ult_c,
                line_dash="dot",
                line_width=1,
                line_color=color_ult,
                row=1,
                col=1,
            )
            fig.add_annotation(
                x=1,
                xref="x domain",
                xanchor="left",
                y=ult_c,
                yref="y",
                text=f"<b>{ult_c:,.2f}</b>",
                showarrow=False,
                font=dict(color="white", size=11),
                bgcolor=color_ult,
                borderpad=3,
            )
            # Datos para la cuenta atrás del cierre de la vela bajo la etiqueta del precio (la dibuja
            # `inyectar_conservar_vista_velas`; se oculta sola si la vela ya cerró, p. ej. en Replay).
            periodo_seg = {"5m": 300, "15m": 900, "1h": 3600, "4h": 14400}.get(str(marco))
            if periodo_seg:
                ini_ult = pd.Timestamp(df_plot.index[-1])
                if ini_ult.tzinfo is None:
                    ini_ult = ini_ult.tz_localize("America/New_York")
                fig.update_layout(meta={"warren_velas": {
                    "periodo": periodo_seg,
                    "inicio_ms": int(ini_ult.timestamp() * 1000),
                    "precio": ult_c,
                    "color": color_ult,
                }})

        fondo = "#0f0f10"
        fig.update_layout(
            height=780 if incluir_volumen else 600,
            xaxis_rangeslider_visible=False,
            template="plotly_dark",
            paper_bgcolor=fondo,
            plot_bgcolor=fondo,
            margin=dict(l=cls.MARGEN_IZQ_PRECIO, r=cls.MARGEN_DER_PRECIO, t=95, b=20),
            legend=dict(orientation="h", yanchor="bottom", y=1.06, xanchor="center", x=0.5),
            hovermode="x",
            dragmode="pan",
            hoverlabel=dict(bgcolor="#1e222d", bordercolor="#434651", font_size=11),
            # Conserva el zoom/desplazamiento del usuario al actualizarse el gráfico (p. ej. ⏭ en
            # Replay). Cambia (y se reinicia la vista) solo al cambiar de activo, marco o inicio visible.
            uirevision=f"{ticker}|{marco}|{tuple(hora_desde[:2]) if hora_desde else ''}",
        )
        # Rejilla punteada tenue, eje de precios a la derecha y cruz que sigue al ratón (como TradingView).
        fig.update_xaxes(
            type="category",
            nticks=15,
            # Las fechas inclinadas solo pueden agrandar el margen de abajo, nunca los laterales: así el
            # área del gráfico mide lo mismo que la de los paneles de abajo (alineación vela a vela).
            automargin="height",
            showgrid=True,
            gridcolor="rgba(255,255,255,0.06)",
            griddash="dot",
            showspikes=True,
            spikemode="across",
            spikesnap="cursor",
            spikedash="dash",
            spikecolor="#9598a1",
            spikethickness=1,
        )
        fig.update_yaxes(
            side="right",
            showgrid=True,
            gridcolor="rgba(255,255,255,0.06)",
            griddash="dot",
            zeroline=False,
            # La línea horizontal del cursor y su precio en el eje los dibuja `inyectar_conservar_vista_velas`.
            showspikes=False,
            tickformat=",.2f",
            # Margen derecho fijo (MARGEN_DER_PRECIO) para que coincida con los paneles de abajo.
            automargin=False,
        )
        # El eje del perfil de volumen es numérico (update_xaxes de arriba lo habría puesto por categorías).
        if "xaxis9" in fig.layout and fig.layout.xaxis9.overlaying == "x":
            fig.update_layout(xaxis9=dict(type="linear", showspikes=False, showgrid=False, automargin=False))
        return fig

    @staticmethod
    def _trazas_squeeze(df_plot: pd.DataFrame, fechas_str, visible=True) -> list:
        """Barras de TTM Squeeze Momentum + puntos Squeeze On/Off (rojo = comprimido)."""
        trazas = []
        if "Squeeze_Mom" not in df_plot.columns:
            return trazas
        sqz_vals = df_plot["Squeeze_Mom"].fillna(0.0).to_numpy(dtype=float)
        colores_sqz = []
        for idx_s, val_s in enumerate(sqz_vals):
            prev_s = sqz_vals[idx_s - 1] if idx_s > 0 else val_s
            if val_s >= 0:
                colores_sqz.append("#00e676" if val_s >= prev_s else "#2e7d32")
            else:
                colores_sqz.append("#ff1744" if val_s <= prev_s else "#8e2438")
        trazas.append(go.Bar(
            x=list(fechas_str),
            y=df_plot["Squeeze_Mom"],
            name="Squeeze Mom",
            marker_color=colores_sqz,
            visible=visible,
        ))
        if "Squeeze_On" in df_plot.columns:
            colores_dots = [
                "#ff1744" if bool(on) else "#00e676" for on in df_plot["Squeeze_On"]
            ]
            trazas.append(go.Scatter(
                x=list(fechas_str),
                y=[0.0] * len(df_plot),
                mode="markers",
                name="Squeeze On/Off",
                marker=dict(color=colores_dots, size=5, symbol="circle"),
                visible=visible,
            ))
        return trazas

    @classmethod
    def graficar_squeeze(
        cls,
        df: pd.DataFrame,
        ticker: str,
        marco: str,
        hora_desde: tuple | None = None,
        n_velas: int = 120,
    ) -> go.Figure:
        """TTM Squeeze Momentum como gráfico independiente (mismas velas visibles)."""
        es_swing = str(marco) in cls.MARCOS_SWING
        df_plot = cls.recortar_velas_visibles(df, es_swing, hora_desde, n_velas)
        if marco in ("1D", "1W"):
            fechas_str = list(df_plot.index.strftime("%Y-%m-%d"))
        else:
            fechas_str = list(df_plot.index.strftime("%d/%m %H:%M"))
        fig = go.Figure()
        for traza in cls._trazas_squeeze(df_plot, fechas_str, visible=True):
            fig.add_trace(traza)
        fig.update_layout(
            title=f"{ticker} ({marco}) — TTM Squeeze Momentum",
            height=380,
            margin=dict(l=20, r=20, t=60, b=20),
            template="plotly_dark",
            xaxis=dict(type="category", nticks=20),
            bargap=0.15,
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        )
        return fig

    @classmethod
    def graficar_volumen(
        cls,
        df: pd.DataFrame,
        ticker: str,
        marco: str,
        hora_desde: tuple | None = None,
        n_velas: int = 120,
    ) -> go.Figure:
        """Volumen por vela (verde si cerró arriba, rojo si cerró abajo), mismas velas visibles
        que el gráfico de precio. Gráfico independiente para ponerlo junto a los votos."""
        es_swing = str(marco) in cls.MARCOS_SWING
        df_plot = cls.recortar_velas_visibles(df, es_swing, hora_desde, n_velas)
        if marco in ("1D", "1W"):
            fechas_str = list(df_plot.index.strftime("%Y-%m-%d"))
        else:
            fechas_str = list(df_plot.index.strftime("%d/%m %H:%M"))
        colores_vol = [
            "#26a69a" if c >= o else "#ef5350"
            for c, o in zip(df_plot["Close"], df_plot["Open"])
        ]
        fig = go.Figure(go.Bar(
            x=fechas_str, y=df_plot["Volume"], name="Volumen", marker_color=colores_vol,
            hovertemplate="<b>%{x}</b><br>Volumen: %{y:,.0f}<extra></extra>",
        ))
        fig.update_layout(
            title=f"{ticker} ({marco}) — Volumen",
            height=380,
            margin=dict(l=20, r=20, t=60, b=20),
            template="plotly_dark",
            xaxis=dict(type="category", nticks=20),
            showlegend=False,
            bargap=0.15,
        )
        return fig

    @staticmethod
    def graficar_curva_ganancia_diario(posiciones_cerradas: list[dict]) -> go.Figure | None:
        """Genera una curva compacta de ganancia neta acumulada (Equity Curve) cronológica."""
        if not posiciones_cerradas:
            return None

        cerradas_ord = sorted(
            [
                p
                for p in posiciones_cerradas
                if isinstance(p, dict) and p.get("pnl_usd_realizado") is not None
            ],
            key=lambda p: str(p.get("salida_ts") or p.get("entrada_ts") or ""),
        )
        if not cerradas_ord:
            return None

        etiquetas = ["Inicio"]
        acumulados = [0.0]
        hovers = ["Inicio del periodo<br>Ganancia acumulada: $0.00"]
        acum = 0.0
        for idx_op, p in enumerate(cerradas_ord, start=1):
            pnl = float(p.get("pnl_usd_realizado") or 0.0)
            acum = round(acum + pnl, 2)
            ts_raw = str(p.get("salida_ts") or p.get("entrada_ts") or "")
            ts_corto = ts_raw[5:16].replace("T", " ") if len(ts_raw) >= 16 else f"Op {idx_op}"
            tk = str(p.get("ticker", "-")).upper()
            dir_p = str(p.get("direccion", "")).upper()
            mot = str(p.get("motivo_cierre", "-"))
            parcial_tag = " (Parcial)" if p.get("es_parcial") else ""
            etiquetas.append(f"#{idx_op} {tk}")
            acumulados.append(acum)
            signo_pnl = "+" if pnl >= 0 else "-"
            signo_ac = "+" if acum >= 0 else "-"
            hovers.append(
                f"<b>#{idx_op} {tk} ({dir_p})</b>{parcial_tag}<br>"
                f"Salida: {ts_corto} NY · Motivo: {mot}<br>"
                f"PnL operación: {signo_pnl}${abs(pnl):,.2f}<br>"
                f"<b>Acumulado: {signo_ac}${abs(acum):,.2f}</b>"
            )

        es_positivo = acum >= 0.0
        color_linea = "#00c853" if es_positivo else "#ff1744"
        color_fill = "rgba(0, 200, 83, 0.14)" if es_positivo else "rgba(255, 23, 68, 0.14)"

        fig = go.Figure()
        fig.add_hline(y=0.0, line_dash="dot", line_color="rgba(160, 170, 185, 0.5)", line_width=1)
        fig.add_trace(
            go.Scatter(
                x=etiquetas,
                y=acumulados,
                mode="lines+markers",
                name="Ganancia Neta Acumulada",
                line=dict(color=color_linea, width=2.4),
                marker=dict(size=6, color=color_linea),
                fill="tozeroy",
                fillcolor=color_fill,
                hoverinfo="text",
                hovertext=hovers,
            )
        )
        fig.update_layout(
            height=230,
            margin=dict(l=12, r=12, t=28, b=12),
            title=dict(text="📈 Curva de Ganancia Acumulada (Equity Curve)", font=dict(size=13)),
            showlegend=False,
            yaxis=dict(tickprefix="$", separatethousands=True, zeroline=False),
            xaxis=dict(type="category", tickangle=-25 if len(etiquetas) > 8 else 0),
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(0,0,0,0)",
        )
        return fig

    @staticmethod
    def graficar_curva_calibracion(modelo: dict | None) -> go.Figure | None:
        """Gráfico dual: probabilidad calibrada (+1R) y empírica vs |Confluencia| + barras de muestra N."""
        if not isinstance(modelo, dict):
            return None
        bins = modelo.get("bins") or []
        if not bins:
            return None

        rangos = [str(b["rango"]) for b in bins]
        ns = [int(b["n"]) for b in bins]
        p_emp = [float(b["prob_emp_pct"]) for b in bins]
        p_cal = [float(b["prob_calibrada_pct"]) for b in bins]
        err_sup = [max(0.0, float(b["ic_sup_pct"]) - float(b["prob_emp_pct"])) for b in bins]
        err_inf = [max(0.0, float(b["prob_emp_pct"]) - float(b["ic_inf_pct"])) for b in bins]
        etq_r = formatear_etiqueta_r(modelo.get("objetivo_r", 1.0))

        fig = make_subplots(specs=[[{"secondary_y": True}]])
        fig.add_trace(
            go.Bar(
                x=rangos,
                y=ns,
                name="Muestra (N)",
                marker_color="rgba(100, 149, 237, 0.28)",
                hovertemplate="Rango %{x}<br>Señales resueltas: %{y}<extra></extra>",
            ),
            secondary_y=True,
        )
        fig.add_trace(
            go.Scatter(
                x=rangos,
                y=p_emp,
                mode="markers",
                name=f"Empírica ({etq_r})",
                marker=dict(size=8, color="#90caf9", symbol="circle-open"),
                error_y=dict(
                    type="data",
                    symmetric=False,
                    array=err_sup,
                    arrayminus=err_inf,
                    color="rgba(144, 202, 249, 0.45)",
                    thickness=1.2,
                ),
                hovertemplate="Rango %{x}<br>Empírica: %{y:.1f}%<extra></extra>",
            ),
            secondary_y=False,
        )
        fig.add_trace(
            go.Scatter(
                x=rangos,
                y=p_cal,
                mode="lines+markers+text",
                name="Calibrada (PAVA)",
                line=dict(color="#00e676", width=2.5),
                marker=dict(size=8, color="#00e676"),
                text=[f"{v:.0f}%" for v in p_cal],
                textposition="top center",
                hovertemplate=f"Rango %{{x}}<br><b>Prob. calibrada {etq_r}: %{{y:.1f}}%</b><extra></extra>",
            ),
            secondary_y=False,
        )
        fig.add_hline(
            y=50.0,
            line_dash="dot",
            line_color="rgba(255, 255, 255, 0.35)",
            secondary_y=False,
        )
        fig.update_yaxes(
            title_text=f"Prob. alcanzar {etq_r} (%)",
            range=[0, 105],
            ticksuffix="%",
            secondary_y=False,
        )
        fig.update_yaxes(
            title_text="Muestra (N)",
            showgrid=False,
            rangemode="tozero",
            secondary_y=True,
        )
        fig.update_layout(
            height=300,
            margin=dict(l=16, r=16, t=42, b=16),
            title=dict(
                text=f"🎯 Curva de Calibración: |Confluencia| → Probabilidad real de {etq_r} ({modelo.get('marco', 'Todos')})",
                font=dict(size=13),
            ),
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1.0),
            template="plotly_dark",
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(0,0,0,0)",
        )
        return fig

def inyectar_conservar_vista_velas() -> None:
    """Conserva el zoom/desplazamiento del gráfico de velas cuando se actualiza (p. ej. ⏭/⏮ en Replay).

    Streamlit vuelve a crear el gráfico cada vez que cambian sus datos, así que Plotly pierde la vista
    que el usuario eligió. Este script (en la página, una sola vez) recuerda el rango X/Y que el usuario
    deja al mover o hacer zoom y lo vuelve a aplicar al gráfico nuevo. Se identifica por su `uirevision`
    (activo | marco | inicio visible): al cambiar cualquiera de esos, la vista vuelve a la normal.
    Doble clic en el gráfico (autoescala) olvida la vista guardada.
    """
    html = """<!doctype html>
<html><body><script>
function instalarVistaVelas() {
  try {
    const hostWin = window.parent || window;
    const doc = hostWin.document;
    const REV = 8;
    // Este script vive en un iframe de Streamlit. Si Streamlit lo vuelve a crear (p. ej. al cambiar de
    // marco temporal), el navegador deja de ejecutar los avisos que registró el iframe anterior, así
    // que se reinstala cuando el anterior ya no está en la página. INST distingue esta instancia.
    const marcoPrevio = hostWin.__warrenVistaVelasFrame;
    const previoVivo = marcoPrevio && marcoPrevio !== window.frameElement && marcoPrevio.isConnected;
    if (!doc) return;
    if (hostWin.__warrenVistaVelasRev === REV && previoVivo) {
      // Ya hay otra instancia viva: esta queda de reserva y toma el relevo si aquella desaparece.
      const vigilar = window.setInterval(function() {
        const actual = hostWin.__warrenVistaVelasFrame;
        if (actual === window.frameElement) { window.clearInterval(vigilar); return; }
        if (!actual || !actual.isConnected) { window.clearInterval(vigilar); instalarVistaVelas(); }
      }, 1000);
      return;
    }
    hostWin.__warrenVistaVelasRev = REV;
    hostWin.__warrenVistaVelasFrame = window.frameElement;
    const INST = String(Date.now()) + Math.random();
    const vistas = hostWin.__warrenVistasVelas = hostWin.__warrenVistasVelas || {};

    function esVelas(gd) {
      return gd && gd.layout && gd.layout.uirevision &&
        (gd.data || []).some(function(t) { return t && t.type === "candlestick"; });
    }
    function guardar(gd, ev) {
      if (!ev || gd.__warrenAplicando) return;
      const firma = String(gd.layout.uirevision);
      if (ev["xaxis.autorange"] || ev["yaxis.autorange"] || ev.autosize) {
        delete vistas[firma];
        return;
      }
      const cambiaX = Object.keys(ev).some(function(k) { return k.indexOf("xaxis.range") === 0; });
      const cambiaY = Object.keys(ev).some(function(k) { return k.indexOf("yaxis.range") === 0; });
      if (!cambiaX && !cambiaY) return;
      const fl = gd._fullLayout || {};
      const v = vistas[firma] || {};
      if (cambiaX && fl.xaxis) v.x = fl.xaxis.range.slice();
      if (cambiaY && fl.yaxis) v.y = fl.yaxis.range.slice();
      vistas[firma] = v;
    }
    // Ejes como en TradingView: arrastrar en cualquier punto del eje de precios (arriba/abajo) o del
    // eje del tiempo (izquierda/derecha), o usar la rueda encima de ellos, estira o encoge solo ese eje.
    // Plotly solo lo hace desde los extremos de cada eje.
    function enEjePrecio(t) {
      return t && t.closest && t.closest(".draglayer .xy") &&
        (t.closest(".nsdrag") || t.closest(".ndrag") || t.closest(".sdrag"));
    }
    function enEjeTiempo(t) {
      // Eje del tiempo de cualquier panel (precio, volumen, osciladores): comparten el mismo eje X.
      return t && t.closest && t.closest(".draglayer") &&
        (t.closest(".ewdrag") || t.closest(".wdrag") || t.closest(".edrag"));
    }
    function escalar(gd, eje, rango, factor) {
      const P = hostWin.Plotly;
      if (!P || typeof P.relayout !== "function" || !rango) return;
      const cambio = {};
      if (eje === "y") {
        // Precio: estira/encoge alrededor del centro.
        const c = (rango[0] + rango[1]) / 2;
        const m = Math.max((rango[1] - rango[0]) / 2 * factor, 1e-9);
        cambio["yaxis.range"] = [c - m, c + m];
      } else {
        // Tiempo: estira/encoge dejando fija la vela de la derecha (la más reciente visible).
        const ancho = Math.max((rango[1] - rango[0]) * factor, 3);
        cambio["xaxis.range"] = [rango[1] - ancho, rango[1]];
      }
      P.relayout(gd, cambio);
    }
    function prepararEjes(gd) {
      if (gd.__warrenEjes === INST) return;
      gd.__warrenEjes = INST;
      gd.addEventListener("mousedown", function(e) {
        if (e.button !== 0) return;
        const eje = enEjePrecio(e.target) ? "y" : (enEjeTiempo(e.target) ? "x" : null);
        const fl = gd._fullLayout || {};
        const ax = eje && fl[eje + "axis"];
        if (!ax || !ax.range) return;
        e.preventDefault();
        e.stopPropagation();
        const x0 = e.clientX, y0 = e.clientY;
        const base = ax.range.slice();
        let ev = null, pend = false;
        function mover(evm) {
          ev = evm;
          if (pend) return;
          pend = true;
          hostWin.requestAnimationFrame(function() {
            pend = false;
            // Precio: arriba estira, abajo encoge. Tiempo: derecha estira (menos velas), izquierda encoge.
            const f = eje === "y" ? Math.exp((ev.clientY - y0) * 0.006) : Math.exp(-(ev.clientX - x0) * 0.006);
            escalar(gd, eje, base, f);
          });
        }
        function soltar() {
          doc.removeEventListener("mousemove", mover, true);
          doc.removeEventListener("mouseup", soltar, true);
        }
        doc.addEventListener("mousemove", mover, true);
        doc.addEventListener("mouseup", soltar, true);
      }, true);
      gd.addEventListener("wheel", function(e) {
        const eje = enEjePrecio(e.target) ? "y" : (enEjeTiempo(e.target) ? "x" : null);
        const fl = gd._fullLayout || {};
        const ax = eje && fl[eje + "axis"];
        if (!ax || !ax.range) return;
        e.preventDefault();
        e.stopPropagation();
        const d = Math.abs(e.deltaY) >= Math.abs(e.deltaX) ? e.deltaY : e.deltaX;
        escalar(gd, eje, ax.range.slice(), Math.exp(d * 0.002));
      }, {capture: true, passive: false});
    }
    // Paneles de abajo (Volumen, Squeeze, Votos, Confluencia) alineados con las velas, como en
    // TradingView: mover o hacer zoom en uno mueve el otro. El eje X es por categorías (una por vela),
    // así que el rango se traslada por la etiqueta de la vela por si un panel empieza más tarde.
    function esPanel(gd) {
      return gd && gd.layout && gd.layout.meta && gd.layout.meta.warren_panel === "inferior";
    }
    function categorias(gd) {
      const ax = (gd._fullLayout || {}).xaxis;
      if (ax && ax._categories && ax._categories.length) return ax._categories;
      const t = (gd.data || [])[0];
      return (t && t.x) ? Array.prototype.slice.call(t.x).map(String) : [];
    }
    function desfase(origen, destino) {
      // Índice en `origen` de la primera vela de `destino` (o negativo si es al revés).
      const co = categorias(origen), cd = categorias(destino);
      if (!co.length || !cd.length) return null;
      const i = co.indexOf(String(cd[0]));
      if (i >= 0) return i;
      const j = cd.indexOf(String(co[0]));
      return j >= 0 ? -j : null;
    }
    function velasDe(panel) {
      // Gráfico de velas más cercano por encima del panel.
      let elegido = null;
      doc.querySelectorAll(".js-plotly-plot").forEach(function(gd) {
        if (esVelas(gd) && (gd.compareDocumentPosition(panel) & 4)) elegido = gd;
      });
      return elegido;
    }
    function panelesDe(velas) {
      const res = [];
      doc.querySelectorAll(".js-plotly-plot").forEach(function(gd) {
        if (esPanel(gd) && velasDe(gd) === velas) res.push(gd);
      });
      return res;
    }
    function copiarX(origen, destino) {
      const P = hostWin.Plotly;
      const ax = (origen._fullLayout || {}).xaxis;
      if (!P || typeof P.relayout !== "function" || !ax || !ax.range || destino.__warrenSync) return;
      const k = desfase(origen, destino);
      if (k === null) return;
      const r = [ax.range[0] - k, ax.range[1] - k];
      const actual = ((destino._fullLayout || {}).xaxis || {}).range;
      if (actual && Math.abs(actual[0] - r[0]) < 1e-6 && Math.abs(actual[1] - r[1]) < 1e-6) return;
      destino.__warrenSync = true;
      Promise.resolve(P.relayout(destino, {"xaxis.range": r})).catch(function() {}).then(function() {
        destino.__warrenSync = false;
      });
    }
    function tocaX(ev) {
      return ev && (ev["xaxis.autorange"] || ev.autosize ||
        Object.keys(ev).some(function(k) { return k.indexOf("xaxis.range") === 0; }));
    }
    function prepararPanel(gd) {
      if (gd.__warrenPanelListo !== INST) {
        gd.__warrenPanelListo = INST;
        if (typeof gd.on === "function") gd.on("plotly_relayout", function(ev) {
          if (gd.__warrenSync || !tocaX(ev)) return;
          const v = velasDe(gd);
          if (v) copiarX(gd, v);
        });
      }
      const v = velasDe(gd);
      if (v) copiarX(v, gd);
    }
    function sincronizarPaneles(velas) {
      panelesDe(velas).forEach(function(p) { copiarX(velas, p); });
    }
    function preparar(gd) {
      prepararEjes(gd);
      if (gd.__warrenSyncListo !== INST && typeof gd.on === "function") {
        gd.__warrenSyncListo = INST;
        gd.on("plotly_relayout", function(ev) {
          if (!gd.__warrenSync && tocaX(ev)) sincronizarPaneles(gd);
        });
      }
      if (gd.__warrenVistaLista === INST) return;
      gd.__warrenVistaLista = INST;
      if (typeof gd.on === "function") gd.on("plotly_relayout", function(ev) { guardar(gd, ev); });
      const v = vistas[String(gd.layout.uirevision)];
      const P = hostWin.Plotly;
      if (!v || !P || typeof P.relayout !== "function") { sincronizarPaneles(gd); return; }
      const cambio = {};
      if (v.x) cambio["xaxis.range"] = v.x.slice();
      if (v.y) cambio["yaxis.range"] = v.y.slice();
      if (!Object.keys(cambio).length) { sincronizarPaneles(gd); return; }
      gd.__warrenAplicando = true;
      Promise.resolve(P.relayout(gd, cambio)).catch(function() {}).then(function() {
        gd.__warrenAplicando = false;
        sincronizarPaneles(gd);
      });
    }
    function revisar() {
      doc.querySelectorAll(".js-plotly-plot").forEach(function(gd) {
        try { if (esVelas(gd)) preparar(gd); } catch (e) {}
      });
      // Paneles: los nuevos se preparan; los que ya estaban se vuelven a alinear con las velas si un
      // refresco los dejó desfasados (salvo mientras el usuario arrastra o usa la rueda).
      const interactuando = raton || (Date.now() - ultimaRueda < 600);
      doc.querySelectorAll(".js-plotly-plot").forEach(function(gd) {
        try {
          if (!esPanel(gd)) return;
          if (gd.__warrenPanelListo !== INST) { prepararPanel(gd); return; }
          const v = velasDe(gd);
          if (v && !interactuando && !v.__warrenAplicando) copiarX(v, gd);
        } catch (e) {}
      });
    }
    // Línea vertical del cursor compartida (como en TradingView): al pasar el ratón por las velas o por un
    // panel de abajo, se dibuja la misma línea en los demás gráficos del grupo, en la misma X de pantalla
    // (los ejes ya están alineados y sincronizados).
    function lineaDe(gd) {
      let l = gd.__warrenLinea;
      if (!l || !l.isConnected) {
        if (hostWin.getComputedStyle(gd).position === "static") gd.style.position = "relative";
        l = doc.createElement("div");
        l.style.cssText = "position:absolute;width:0;border-left:1px dashed #9598a1;" +
          "pointer-events:none;z-index:5;display:none;";
        gd.appendChild(l);
        gd.__warrenLinea = l;
      }
      return l;
    }
    let lineasVisibles = [];
    function ocultarLineas() {
      lineasVisibles.forEach(function(l) { l.style.display = "none"; });
      lineasVisibles = [];
      ocultarCruzH();
      if (ohlcRaton) { const g = ohlcRaton; ohlcRaton = null; try { mostrarOHLC(g, null); } catch (e) {} }
    }
    // Línea horizontal del cursor con su precio (o valor) en el eje derecho, como en TradingView. Solo en
    // el gráfico donde está el ratón.
    let cruzH = null;
    function cruzDe(gd) {
      let c = gd.__warrenCruzH;
      if (!c || !c.linea.isConnected || !c.etiqueta.isConnected) {
        if (hostWin.getComputedStyle(gd).position === "static") gd.style.position = "relative";
        const linea = doc.createElement("div");
        linea.style.cssText = "position:absolute;height:0;border-top:1px dashed #9598a1;" +
          "pointer-events:none;z-index:5;display:none;";
        const etiqueta = doc.createElement("div");
        etiqueta.style.cssText = "position:absolute;transform:translateY(-50%);background:#363a45;" +
          "color:#ffffff;font:11px Arial,sans-serif;padding:2px 5px;border-radius:2px;white-space:nowrap;" +
          "pointer-events:none;z-index:6;display:none;";
        gd.appendChild(linea);
        gd.appendChild(etiqueta);
        c = gd.__warrenCruzH = { linea: linea, etiqueta: etiqueta };
      }
      return c;
    }
    function ocultarCruzH() {
      if (!cruzH) return;
      cruzH.linea.style.display = "none";
      cruzH.etiqueta.style.display = "none";
      cruzH = null;
    }
    function ejeYEn(gd, py) {
      const fl = gd._fullLayout || {};
      const claves = Object.keys(fl).filter(function(k) { return /^yaxis[0-9]*$/.test(k); });
      for (let i = 0; i < claves.length; i++) {
        const ax = fl[claves[i]];
        if (!ax || ax.overlaying || typeof ax.p2d !== "function") continue;
        if (py >= ax._offset && py <= ax._offset + ax._length) return ax;
      }
      return null;
    }
    function formatoValor(v, esPrecio) {
      if (!isFinite(v)) return "";
      if (esPrecio) return v.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
      const a = Math.abs(v);
      if (a >= 1e9) return (v / 1e9).toFixed(2) + "B";
      if (a >= 1e6) return (v / 1e6).toFixed(2) + "M";
      if (a >= 1e3) return (v / 1e3).toFixed(1) + "K";
      return v.toFixed(2);
    }
    function moverCruzH(gd, e, a) {
      const py = e.clientY - a.r.top;
      const ax = ejeYEn(gd, py);
      if (!ax) { ocultarCruzH(); return; }
      const v = Number(ax.p2d(py - ax._offset));
      const c = cruzDe(gd);
      if (cruzH && cruzH !== c) ocultarCruzH();
      c.linea.style.left = a.sz.l + "px";
      c.linea.style.width = a.sz.w + "px";
      c.linea.style.top = py + "px";
      c.linea.style.display = "block";
      c.etiqueta.textContent = formatoValor(v, esVelas(gd));
      c.etiqueta.style.left = (a.sz.l + a.sz.w + 2) + "px";
      c.etiqueta.style.top = py + "px";
      c.etiqueta.style.display = "block";
      cruzH = c;
    }
    function areaDibujo(gd) {
      const sz = (gd._fullLayout || {})._size;
      if (!sz) return null;
      const r = gd.getBoundingClientRect();
      return { x0: r.left + sz.l, x1: r.left + sz.l + sz.w, y0: r.top + sz.t, y1: r.top + sz.t + sz.h, r: r, sz: sz };
    }
    let ultimoMov = null, movPend = false;
    function moverLinea() {
      movPend = false;
      const e = ultimoMov;
      const gd = e && e.target && e.target.closest && e.target.closest(".js-plotly-plot");
      let velas = null;
      if (gd && esVelas(gd)) velas = gd;
      else if (gd && esPanel(gd)) velas = velasDe(gd);
      const a = gd && areaDibujo(gd);
      if (!velas || !a || e.clientX < a.x0 || e.clientX > a.x1 || e.clientY < a.y0 || e.clientY > a.y1) {
        ocultarLineas();
        return;
      }
      moverCruzH(gd, e, a);
      ohlcEnRaton(velas, e);
      const grupo = [velas].concat(panelesDe(velas));
      const nuevas = [];
      grupo.forEach(function(otro) {
        if (otro === gd || otro.offsetParent === null) return;
        const b = areaDibujo(otro);
        if (!b || e.clientX < b.x0 || e.clientX > b.x1) return;
        const l = lineaDe(otro);
        l.style.left = (e.clientX - b.r.left) + "px";
        l.style.top = b.sz.t + "px";
        l.style.height = b.sz.h + "px";
        l.style.display = "block";
        nuevas.push(l);
      });
      lineasVisibles.forEach(function(l) { if (nuevas.indexOf(l) < 0) l.style.display = "none"; });
      lineasVisibles = nuevas;
    }
    // Línea fija arriba a la izquierda con apertura, máx., mín., cierre, cambio y volumen de la vela bajo
    // el ratón (o de la última si el ratón no está en el gráfico), como en TradingView.
    function datosVelas(gd) {
      const fd = gd._fullData || [];
      const t = fd.find(function(x) { return x && x.type === "candlestick"; });
      if (!t || !t.x) return null;
      if (gd.__warrenDatosFuente !== t) {
        const mapa = {};
        for (let i = 0; i < t.x.length; i++) mapa[String(t.x[i])] = i;
        gd.__warrenDatosFuente = t;
        gd.__warrenDatos = { t: t, mapa: mapa };
      }
      return gd.__warrenDatos;
    }
    function leyendaOHLCDe(gd) {
      let l = gd.__warrenOHLC;
      if (!l || !l.isConnected) {
        if (hostWin.getComputedStyle(gd).position === "static") gd.style.position = "relative";
        l = doc.createElement("div");
        l.style.cssText = "position:absolute;pointer-events:none;z-index:6;font:12px Arial,sans-serif;" +
          "color:#b2b5be;background:rgba(15,15,16,0.65);padding:1px 4px;border-radius:2px;white-space:nowrap;";
        gd.appendChild(l);
        gd.__warrenOHLC = l;
      }
      return l;
    }
    function fmtNum(v) {
      return Number(v).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    }
    function mostrarOHLC(gd, i) {
      const d = datosVelas(gd);
      const sz = (gd._fullLayout || {})._size;
      if (!d || !sz) return;
      const t = d.t;
      const n = t.x.length;
      if (!n) return;
      if (i === null || i === undefined || i < 0 || i >= n) i = n - 1;
      const o = Number(t.open[i]), h = Number(t.high[i]), lo = Number(t.low[i]), c = Number(t.close[i]);
      if (!isFinite(c)) return;
      const previo = i > 0 ? Number(t.close[i - 1]) : o;
      const cambio = c - previo;
      const pct = previo ? cambio / previo * 100 : 0;
      const color = c >= o ? "#089981" : "#f23645";
      const val = function(v) { return '<span style="color:' + color + '">' + fmtNum(v) + "</span>"; };
      let txt = "A " + val(o) + "&nbsp; Máx " + val(h) + "&nbsp; Mín " + val(lo) + "&nbsp; C " + val(c) +
        '&nbsp; <span style="color:' + (cambio >= 0 ? "#089981" : "#f23645") + '">' +
        (cambio >= 0 ? "+" : "") + fmtNum(cambio) + " (" + (cambio >= 0 ? "+" : "") + pct.toFixed(2) + "%)</span>";
      const cd = t.customdata;
      if (cd && cd.length > i && isFinite(Number(cd[i]))) {
        const vol = Number(cd[i]);
        txt += "&nbsp; Vol " + '<span style="color:' + color + '">' +
          (Math.abs(vol) < 1000 ? String(Math.round(vol)) : formatoValor(vol, false)) + "</span>";
      }
      const l = leyendaOHLCDe(gd);
      if (l.__warrenTxt !== txt) { l.innerHTML = txt; l.__warrenTxt = txt; }
      l.style.left = (sz.l + 4) + "px";
      l.style.top = (sz.t + 4) + "px";
      l.style.display = "block";
    }
    let ohlcRaton = null;
    function ohlcEnRaton(velas, e) {
      const ax = (velas._fullLayout || {}).xaxis;
      const d = datosVelas(velas);
      if (!ax || !d || typeof ax.p2c !== "function") { mostrarOHLC(velas, null); return; }
      const px = e.clientX - velas.getBoundingClientRect().left - ax._offset;
      const k = Math.round(ax.p2c(px));
      const cat = (ax._categories || [])[k];
      const i = cat === undefined ? null : d.mapa[String(cat)];
      mostrarOHLC(velas, i === undefined ? null : i);
      ohlcRaton = velas;
    }
    // Cuenta atrás del cierre de la vela actual, bajo la etiqueta del último precio.
    function contadorDe(gd) {
      let c = gd.__warrenContador;
      if (!c || !c.isConnected) {
        if (hostWin.getComputedStyle(gd).position === "static") gd.style.position = "relative";
        c = doc.createElement("div");
        c.style.cssText = "position:absolute;pointer-events:none;z-index:4;font:10px Arial,sans-serif;" +
          "color:#ffffff;padding:1px 4px;border-radius:2px;white-space:nowrap;opacity:0.85;display:none;";
        gd.appendChild(c);
        gd.__warrenContador = c;
      }
      return c;
    }
    function actualizarContador(gd) {
      const m = ((gd.layout || {}).meta || {}).warren_velas;
      const c = gd.__warrenContador;
      const fl = gd._fullLayout || {};
      const ya = fl.yaxis, sz = fl._size;
      if (!m || !ya || !sz || typeof ya.l2p !== "function") { if (c) c.style.display = "none"; return; }
      const resto = m.inicio_ms + m.periodo * 1000 - Date.now();
      const py = ya.l2p(m.precio) + ya._offset;
      if (!(resto > 0 && resto <= m.periodo * 1000) || py < sz.t || py > sz.t + sz.h) {
        if (c) c.style.display = "none";
        return;
      }
      const seg = Math.ceil(resto / 1000);
      const hh = Math.floor(seg / 3600), mm = Math.floor((seg % 3600) / 60), ss = seg % 60;
      const dos = function(v) { return (v < 10 ? "0" : "") + v; };
      const el = contadorDe(gd);
      el.textContent = (hh > 0 ? hh + ":" + dos(mm) : dos(mm)) + ":" + dos(ss);
      el.style.background = m.color || "#363a45";
      el.style.left = (sz.l + sz.w + 2) + "px";
      el.style.top = (py + 11) + "px";
      el.style.display = "block";
    }
    function graficosVelas() {
      return Array.prototype.filter.call(doc.querySelectorAll(".js-plotly-plot"), function(gd) {
        return gd.offsetParent !== null && esVelas(gd);
      });
    }
    function refrescarVelas() {
      graficosVelas().forEach(function(gd) {
        try {
          actualizarContador(gd);
          if (gd !== ohlcRaton) mostrarOHLC(gd, null);
        } catch (e) {}
      });
    }
    const relojVelas = hostWin.setInterval(function() {
      if (hostWin.__warrenVistaVelasFrame !== window.frameElement) { hostWin.clearInterval(relojVelas); return; }
      refrescarVelas();
    }, 1000);
    doc.addEventListener("mousemove", function(e) {
      ultimoMov = e;
      if (movPend) return;
      movPend = true;
      hostWin.requestAnimationFrame(moverLinea);
    }, {capture: true, passive: true});
    doc.addEventListener("mouseleave", ocultarLineas, true);
    let raton = false, ultimaRueda = 0;
    doc.addEventListener("mousedown", function() { raton = true; }, true);
    doc.addEventListener("mouseup", function() { raton = false; hostWin.setTimeout(revisar, 50); }, true);
    doc.addEventListener("wheel", function() { ultimaRueda = Date.now(); }, {capture: true, passive: true});
    let pendiente = false;
    new hostWin.MutationObserver(function() {
      if (pendiente) return;
      pendiente = true;
      hostWin.requestAnimationFrame(function() { pendiente = false; revisar(); });
    }).observe(doc.body, { childList: true, subtree: true });
    revisar();
    refrescarVelas();
  } catch (err) {}
}
instalarVistaVelas();
</script></body></html>"""
    import streamlit as st

    if hasattr(st, "iframe"):
        st.iframe(html, width=1, height=1)
    else:
        import streamlit.components.v1 as components

        components.html(html, height=0, width=0)
