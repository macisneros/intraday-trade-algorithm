import pandas as pd

from nucleo import pares


UNIVERSO_PREMARKET_DEFAULT: tuple[str, ...] = (
    "SPY",
    "QQQ",
    "IWM",
    "NVDA",
    "AAPL",
    "MSFT",
    "AMZN",
    "META",
    "GOOGL",
    "TSLA",
    "AMD",
    "AVGO",
    "NFLX",
    "PLTR",
    "COIN",
    "SMCI",
    "MU",
    "ARM",
    "MSTR",
    "SOFI",
    "MARA",
    "RIOT",
    "BABA",
    "NIO",
    "SHOP",
    "UBER",
    "SNOW",
    "CRWD",
    "PANW",
    "ORCL",
    "JPM",
    "GS",
    "XOM",
    "GLD",
    "SLV",
)


class IntradayScanner:
    PREFIJOS_LECTURA_PRE_RECOMENDADA: tuple[str, ...] = ("🔥", "🎯", "🔄")

    @staticmethod
    def clasificar_lectura_premarket(
        gap_pct: float,
        pos_rango_pre: float,
        en_ruptura: bool,
        dist_nivel_pct: float | None,
        vol_pre_pct_1d: float = 0.0,
    ) -> str:
        """Clasifica cada gapper pre-market en un semáforo objetivo de seguimiento."""
        abs_gap = abs(float(gap_pct))
        pos = float(pos_rango_pre)
        vol_pct = float(vol_pre_pct_1d or 0.0)

        if abs_gap >= 8.0:
            return "⚠️ Muy extendido"

        if abs_gap >= 1.5 and (
            (gap_pct >= 0.0 and pos <= 35.0) or (gap_pct < 0.0 and pos >= 65.0)
        ):
            return "🔄 Posible Gap-Fill"

        if (
            abs_gap >= 1.5
            and bool(en_ruptura)
            and ((gap_pct >= 0.0 and pos >= 70.0) or (gap_pct < 0.0 and pos <= 30.0))
        ):
            return "🔥 Sigue subiendo ↑ (rompió Máx. ayer)" if gap_pct >= 0.0 else "🔥 Sigue bajando ↓ (rompió Mín. ayer)"

        if (
            abs_gap >= 1.0
            and not bool(en_ruptura)
            and dist_nivel_pct is not None
            and abs(float(dist_nivel_pct)) <= 0.5
        ):
            return "🎯 Nivel clave"

        if abs_gap >= 1.0 or vol_pct >= 3.0:
            return "👀 Observar"

        return "⚪ Ruido"

    @classmethod
    def es_lectura_pre_recomendada(cls, lectura: str) -> bool:
        return str(lectura or "").strip().startswith(cls.PREFIJOS_LECTURA_PRE_RECOMENDADA)

    @staticmethod
    def generar_escaner_premarket(
        datos_pre: dict[str, dict[str, pd.DataFrame]],
        corte_ts: pd.Timestamp | str | None = None,
    ) -> pd.DataFrame:
        """
        Construye el ranking de gappers pre-market (04:00–09:29 NY) con:
        Gap % vs cierre previo, volumen pre-market (absoluto y % vs volumen promedio 1D),
        posición en rango pre-market y cercanía a Máx./Mín. de la sesión anterior.
        Si `corte_ts` se indica (Modo Replay), recorta estrictamente las velas <= corte_ts sin lookahead.
        """
        filas: list[dict] = []

        ts_corte_ny: pd.Timestamp | None = None
        if corte_ts is not None and str(corte_ts).strip():
            try:
                t_tmp = pd.Timestamp(corte_ts)
                if not pd.isna(t_tmp):
                    ts_corte_ny = (
                        t_tmp.tz_localize("America/New_York")
                        if t_tmp.tzinfo is None
                        else t_tmp.tz_convert("America/New_York")
                    )
            except Exception:
                ts_corte_ny = None

        for ticker, marcos in (datos_pre or {}).items():
            if not isinstance(marcos, dict):
                continue
            df_5m = marcos.get("5m")
            if not isinstance(df_5m, pd.DataFrame) or df_5m.empty:
                continue
            df_1d = marcos.get("1D")

            if ts_corte_ny is not None and isinstance(df_5m.index, pd.DatetimeIndex):
                idx_5m_ny = (
                    df_5m.index.tz_convert("America/New_York")
                    if df_5m.index.tz is not None
                    else df_5m.index.tz_localize("America/New_York")
                )
                df_5m = df_5m[idx_5m_ny <= ts_corte_ny]
                if df_5m.empty:
                    continue

            fechas = (
                df_5m["Fecha"]
                if "Fecha" in df_5m.columns
                else pd.Series(df_5m.index.date, index=df_5m.index)
            )
            ultima_fecha = fechas.max()
            df_hoy = df_5m[fechas == ultima_fecha]
            if df_hoy.empty:
                continue

            try:
                df_pre = df_hoy.between_time("04:00", "09:29")
            except Exception:
                df_pre = pd.DataFrame()
            if df_pre.empty:
                continue

            closes_pre = pd.to_numeric(df_pre["Close"], errors="coerce").dropna()
            if closes_pre.empty:
                continue
            precio_pre = float(closes_pre.iloc[-1])
            if precio_pre <= 0.0:
                continue

            highs_pre = pd.to_numeric(df_pre["High"], errors="coerce").dropna()
            lows_pre = pd.to_numeric(df_pre["Low"], errors="coerce").dropna()
            max_pre = float(highs_pre.max()) if not highs_pre.empty else precio_pre
            min_pre = float(lows_pre.min()) if not lows_pre.empty else precio_pre
            vol_pre = (
                float(pd.to_numeric(df_pre["Volume"], errors="coerce").fillna(0.0).sum())
                if "Volume" in df_pre.columns
                else 0.0
            )

            # Extraer cierre, máximo, mínimo y volumen promedio de la sesión regular previa
            cierre_ayer = None
            max_ayer = None
            min_ayer = None
            vol_prom_1d = 0.0

            if isinstance(df_1d, pd.DataFrame) and not df_1d.empty:
                fechas_1d = (
                    df_1d["Fecha"]
                    if "Fecha" in df_1d.columns
                    else pd.Series(df_1d.index.date, index=df_1d.index)
                )
                df_1d_prev = df_1d[fechas_1d < ultima_fecha]
                if not df_1d_prev.empty:
                    ult_1d = df_1d_prev.iloc[-1]
                    c_v = pd.to_numeric(ult_1d.get("Close"), errors="coerce")
                    h_v = pd.to_numeric(ult_1d.get("High"), errors="coerce")
                    l_v = pd.to_numeric(ult_1d.get("Low"), errors="coerce")
                    if pd.notna(c_v) and float(c_v) > 0.0:
                        cierre_ayer = float(c_v)
                    if pd.notna(h_v) and float(h_v) > 0.0:
                        max_ayer = float(h_v)
                    if pd.notna(l_v) and float(l_v) > 0.0:
                        min_ayer = float(l_v)
                    if "Volume" in df_1d_prev.columns:
                        vols_1d = pd.to_numeric(
                            df_1d_prev["Volume"].tail(20), errors="coerce"
                        ).dropna()
                        vols_1d = vols_1d[vols_1d > 0.0]
                        if not vols_1d.empty:
                            vol_prom_1d = float(vols_1d.mean())

            if cierre_ayer is None:
                df_prev_5m = df_5m[fechas < ultima_fecha]
                if not df_prev_5m.empty:
                    fecha_prev = (
                        df_prev_5m["Fecha"].max()
                        if "Fecha" in df_prev_5m.columns
                        else pd.Series(df_prev_5m.index.date).max()
                    )
                    mask_prev = (
                        df_prev_5m["Fecha"] == fecha_prev
                        if "Fecha" in df_prev_5m.columns
                        else pd.Series(df_prev_5m.index.date, index=df_prev_5m.index) == fecha_prev
                    )
                    df_ayer_5m = df_prev_5m[mask_prev]
                    try:
                        df_ayer_reg = df_ayer_5m.between_time("09:30", "15:59")
                        if not df_ayer_reg.empty:
                            df_ayer_5m = df_ayer_reg
                    except Exception:
                        pass
                    if not df_ayer_5m.empty:
                        c_s = pd.to_numeric(df_ayer_5m["Close"], errors="coerce").dropna()
                        h_s = pd.to_numeric(df_ayer_5m["High"], errors="coerce").dropna()
                        l_s = pd.to_numeric(df_ayer_5m["Low"], errors="coerce").dropna()
                        if not c_s.empty and float(c_s.iloc[-1]) > 0.0:
                            cierre_ayer = float(c_s.iloc[-1])
                        if max_ayer is None and not h_s.empty:
                            max_ayer = float(h_s.max())
                        if min_ayer is None and not l_s.empty:
                            min_ayer = float(l_s.min())

            if cierre_ayer is None or cierre_ayer <= 0.0:
                continue

            gap_pct = ((precio_pre / cierre_ayer) - 1.0) * 100.0
            vol_pre_pct_1d = (vol_pre / vol_prom_1d) * 100.0 if vol_prom_1d > 0.0 else 0.0
            pos_rango_pre = (
                ((precio_pre - min_pre) / (max_pre - min_pre)) * 100.0
                if (max_pre - min_pre) > 1e-9
                else 50.0
            )

            en_ruptura = False
            dist_nivel_pct: float | None = None
            cercania_txt = "-"
            if gap_pct >= 0.0 and max_ayer is not None and max_ayer > 0.0:
                dist_pct = ((precio_pre - max_ayer) / max_ayer) * 100.0
                dist_nivel_pct = dist_pct
                if dist_pct >= 0.0:
                    en_ruptura = True
                    cercania_txt = f"Sobre Máx. ayer (+{dist_pct:.2f}%)"
                else:
                    cercania_txt = f"{abs(dist_pct):.2f}% bajo Máx. ayer"
            elif gap_pct < 0.0 and min_ayer is not None and min_ayer > 0.0:
                dist_pct = ((min_ayer - precio_pre) / min_ayer) * 100.0
                dist_nivel_pct = dist_pct
                if dist_pct >= 0.0:
                    en_ruptura = True
                    cercania_txt = f"Bajo Mín. ayer (-{dist_pct:.2f}%)"
                else:
                    cercania_txt = f"{abs(dist_pct):.2f}% sobre Mín. ayer"

            lectura_pre = IntradayScanner.clasificar_lectura_premarket(
                gap_pct=gap_pct,
                pos_rango_pre=pos_rango_pre,
                en_ruptura=en_ruptura,
                dist_nivel_pct=dist_nivel_pct,
                vol_pre_pct_1d=vol_pre_pct_1d,
            )

            factor_vol = 1.0 + min(3.0, vol_pre_pct_1d / 5.0)
            factor_rup = 1.25 if en_ruptura else 1.0
            score_gap = round(abs(gap_pct) * factor_vol * factor_rup, 2)

            hora_pre_txt = ""
            try:
                ult_idx_pre = df_pre.index[-1]
                if isinstance(ult_idx_pre, pd.Timestamp):
                    ult_ny_pre = (
                        ult_idx_pre.tz_convert("America/New_York")
                        if ult_idx_pre.tzinfo is not None
                        else ult_idx_pre
                    )
                    hora_pre_txt = ult_ny_pre.strftime("%H:%M NY")
            except Exception:
                hora_pre_txt = ""

            filas.append(
                {
                    "Ticker": str(ticker).strip().upper(),
                    "Sesion": str(ultima_fecha),
                    "Hora_Pre": hora_pre_txt,
                    "Lectura_Pre": lectura_pre,
                    "Precio_Pre": round(precio_pre, 2),
                    "Cierre_Ayer": round(cierre_ayer, 2),
                    "Gap_%": round(gap_pct, 2),
                    "Vol_Pre": int(round(vol_pre)),
                    "Vol_Pre_%_1D": round(vol_pre_pct_1d, 2),
                    "Pos_Rango_Pre_%": round(pos_rango_pre, 0),
                    "Cercania_Ayer": cercania_txt,
                    "Score_Gap": score_gap,
                }
            )

        df_pre_rank = pd.DataFrame(filas)
        if not df_pre_rank.empty:
            df_pre_rank = df_pre_rank.sort_values(
                by=["Score_Gap", "Vol_Pre"], ascending=[False, False]
            ).reset_index(drop=True)
        return df_pre_rank

    @staticmethod
    def generar_ranking_actividad(datos_mtf: dict[str, dict[str, pd.DataFrame]]) -> pd.DataFrame:
        filas = []

        for ticker, marcos in datos_mtf.items():
            if not isinstance(marcos, dict):
                continue
            df_5m = marcos.get("5m")
            if df_5m is None or df_5m.empty:
                continue
            fechas = (
                df_5m["Fecha"]
                if "Fecha" in df_5m.columns
                else pd.Series(df_5m.index.date, index=df_5m.index)
            )
            ultima_fecha = fechas.max()
            df_hoy = df_5m[fechas == ultima_fecha]
            if df_hoy.empty:
                continue

            df_regular = df_hoy.between_time("09:30", "15:59")
            apertura = df_hoy.between_time("09:30", "09:44")

            precio_actual = float(df_hoy["Close"].iloc[-1])
            if not apertura.empty:
                apertura_dia = float(apertura["Open"].iloc[0])
                rvol_ap_raw = apertura["RVOL"].mean() if "RVOL" in apertura.columns else 0.0
                rvol_apertura = float(rvol_ap_raw) if pd.notna(rvol_ap_raw) else 0.0
                rango_orb_pct = (
                    ((float(apertura["High"].max()) - float(apertura["Low"].min())) / apertura_dia) * 100.0
                    if apertura_dia > 0
                    else 0.0
                )
            elif not df_regular.empty:
                apertura_fb = df_regular.iloc[:3]
                apertura_dia = float(apertura_fb["Open"].iloc[0])
                rvol_ap_raw = apertura_fb["RVOL"].mean() if "RVOL" in apertura_fb.columns else 0.0
                rvol_apertura = float(rvol_ap_raw) if pd.notna(rvol_ap_raw) else 0.0
                rango_orb_pct = (
                    ((float(apertura_fb["High"].max()) - float(apertura_fb["Low"].min())) / apertura_dia) * 100.0
                    if apertura_dia > 0
                    else 0.0
                )
            else:
                apertura_dia = float(df_hoy["Open"].iloc[0])
                rvol_ap_raw = df_hoy.iloc[:3]["RVOL"].mean() if "RVOL" in df_hoy.columns else 0.0
                rvol_apertura = float(rvol_ap_raw) if pd.notna(rvol_ap_raw) else 0.0
                rango_orb_pct = 0.0

            if apertura_dia <= 0:
                continue

            cambio_dia_pct = ((precio_actual / apertura_dia) - 1.0) * 100.0
            rvol_act_raw = df_hoy["RVOL"].iloc[-1] if "RVOL" in df_hoy.columns else 0.0
            rvol_actual = float(rvol_act_raw) if pd.notna(rvol_act_raw) else 0.0
            score = round(rvol_apertura * (1.0 + rango_orb_pct), 2)

            filas.append({
                "Ticker": ticker,
                "Sesion": str(ultima_fecha),
                "Precio": pares.redondear(precio_actual, ticker),
                "Var_Dia_%": round(cambio_dia_pct, 2),
                "RVOL_Apertura": round(rvol_apertura, 2),
                "RVOL_Actual": round(rvol_actual, 2),
                "Rango_ORB_%": round(rango_orb_pct, 2),
                "Score_Actividad": score,
            })

        df_rank = pd.DataFrame(filas)
        if not df_rank.empty:
            df_rank = df_rank.sort_values(by="Score_Actividad", ascending=False).reset_index(drop=True)
        return df_rank