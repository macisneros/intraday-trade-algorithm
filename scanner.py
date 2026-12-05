import pandas as pd


class IntradayScanner:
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
                "Precio": round(precio_actual, 2),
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