import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots


class IntradayChartsView:
    """Genera visualizaciones interactivas con Plotly para Day Trading y Swing Trading."""

    MARCOS_SWING = {"4h", "1D", "1W"}

    @classmethod
    def _etiqueta_estilo(cls, marco: str) -> str:
        return "Swing Trading" if str(marco) in cls.MARCOS_SWING else "Day Trading"

    @classmethod
    def graficar_matriz_consenso(cls, df_est: pd.DataFrame, marco: str = "5m") -> go.Figure:
        """Mapa de calor visual de las estrategias no redundantes por activo."""
        candidatas_est = ["E1_ORB", "E2_VWAP", "E3_ST", "E4_SQZ", "E5_VOL"]
        cols_estrategias = [c for c in candidatas_est if c in df_est.columns]
        if not cols_estrategias:
            cols_estrategias = [
                c for c in df_est.columns
                if c.startswith("E") and len(c) > 1 and c[1].isdigit()
            ]

        mapa_valores = {"LONG": 1, "NEUTRAL": 0, "SHORT": -1}

        z_matrix = df_est[cols_estrategias].replace(mapa_valores).to_numpy()
        text_matrix = df_est[cols_estrategias].to_numpy()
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
                    [0.0, "#d9534f"],
                    [0.5, "#3a3f4b"],
                    [1.0, "#2ca02c"],
                ],
                zmin=-1,
                zmax=1,
                showscale=False,
                xgap=3,
                ygap=3,
            )
        )

        fig.update_layout(
            title=f"Matriz de Votos ({marco} · {estilo}) — {len(cols_estrategias)} Estrategias",
            height=max(320, len(df_est) * 42 + 100),
            margin=dict(l=20, r=20, t=50, b=20),
            xaxis_side="top",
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

        z_matrix = df_ind[cols_indicadores].replace(mapa_valores).to_numpy()
        text_matrix = df_ind[cols_indicadores].to_numpy()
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
                    [0.0, "#d9534f"],
                    [0.5, "#3a3f4b"],
                    [1.0, "#2ca02c"],
                ],
                zmin=-1,
                zmax=1,
                showscale=False,
                xgap=3,
                ygap=3,
            )
        )

        fig.update_layout(
            title=f"Matriz de Salud ({marco} · {estilo}) — {len(cols_indicadores)} Indicadores",
            height=max(320, len(df_ind) * 42 + 100),
            margin=dict(l=20, r=20, t=50, b=20),
            xaxis_side="top",
            template="plotly_dark",
        )
        return fig

    @classmethod
    def graficar_velas_mtf(
        cls,
        df: pd.DataFrame,
        ticker: str,
        marco: str,
        orb_high: float | None = None,
        orb_low: float | None = None,
    ) -> go.Figure:
        """Gráfico técnico completo con Velas, Referencia/VWAP, EMAs, SuperTrend, Volumen y Squeeze."""
        df_plot = df.tail(120).copy()
        es_swing = str(marco) in cls.MARCOS_SWING
        estilo = cls._etiqueta_estilo(marco)

        if marco in ("1D", "1W"):
            fechas_str = df_plot.index.strftime("%Y-%m-%d")
        else:
            fechas_str = df_plot.index.strftime("%m-%d %H:%M")

        fig = make_subplots(
            rows=3,
            cols=1,
            shared_xaxes=True,
            vertical_spacing=0.04,
            row_heights=[0.62, 0.18, 0.20],
            subplot_titles=(
                f"{ticker} ({marco} · {estilo}) — Acción del Precio, VWAP/Ref, SuperTrend",
                "Volumen & RVOL",
                "TTM Squeeze Momentum",
            ),
        )

        fig.add_trace(
            go.Candlestick(
                x=fechas_str,
                open=df_plot["Open"],
                high=df_plot["High"],
                low=df_plot["Low"],
                close=df_plot["Close"],
                name="Precio",
                increasing_line_color="#26a69a",
                decreasing_line_color="#ef5350",
            ),
            row=1,
            col=1,
        )

        nombre_vwap = "Ref Vol (20)" if es_swing else "VWAP"
        if "VWAP" in df_plot.columns:
            fig.add_trace(
                go.Scatter(x=fechas_str, y=df_plot["VWAP"], name=nombre_vwap, line=dict(color="#ff9800", width=2)),
                row=1,
                col=1,
            )
        if "EMA_9" in df_plot.columns:
            fig.add_trace(
                go.Scatter(x=fechas_str, y=df_plot["EMA_9"], name="EMA 9", line=dict(color="#29b6f6", width=1.2)),
                row=1,
                col=1,
            )
        if "EMA_21" in df_plot.columns:
            fig.add_trace(
                go.Scatter(x=fechas_str, y=df_plot["EMA_21"], name="EMA 21", line=dict(color="#ab47bc", width=1.2)),
                row=1,
                col=1,
            )

        if "SuperTrend" in df_plot.columns and "SuperTrend_Dir" in df_plot.columns:
            st_alcista = df_plot["SuperTrend"].where(df_plot["SuperTrend_Dir"] == 1)
            st_bajista = df_plot["SuperTrend"].where(df_plot["SuperTrend_Dir"] == -1)
            fig.add_trace(
                go.Scatter(x=fechas_str, y=st_alcista, name="SuperTrend (+)", line=dict(color="#00e676", width=1.5, dash="dot")),
                row=1,
                col=1,
            )
            fig.add_trace(
                go.Scatter(x=fechas_str, y=st_bajista, name="SuperTrend (-)", line=dict(color="#ff1744", width=1.5, dash="dot")),
                row=1,
                col=1,
            )

        if not es_swing and orb_high is not None and orb_low is not None:
            fig.add_hline(y=orb_high, line_dash="dash", line_color="#4caf50", annotation_text="ORB High", row=1, col=1)
            fig.add_hline(y=orb_low, line_dash="dash", line_color="#f44336", annotation_text="ORB Low", row=1, col=1)

        colores_vol = [
            "#26a69a" if c >= o else "#ef5350"
            for c, o in zip(df_plot["Close"], df_plot["Open"])
        ]
        fig.add_trace(
            go.Bar(x=fechas_str, y=df_plot["Volume"], name="Volumen", marker_color=colores_vol, showlegend=False),
            row=2,
            col=1,
        )

        if "Squeeze_Mom" in df_plot.columns:
            colores_sqz = ["#00e676" if v >= 0 else "#ff5252" for v in df_plot["Squeeze_Mom"]]
            fig.add_trace(
                go.Bar(x=fechas_str, y=df_plot["Squeeze_Mom"], name="Squeeze Mom", marker_color=colores_sqz),
                row=3,
                col=1,
            )

        fig.update_layout(
            height=760,
            xaxis_rangeslider_visible=False,
            template="plotly_dark",
            margin=dict(l=20, r=20, t=40, b=20),
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        )
        fig.update_xaxes(type="category", nticks=15)
        return fig