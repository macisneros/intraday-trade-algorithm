import pandas as pd


class IntradayScanner:
    @staticmethod
    def generar_ranking_actividad(datos_mtf: dict[str, dict[str, pd.DataFrame]]) -> pd.DataFrame:
        filas = []

        for ticker, marcos in datos_mtf.items():
            df_5m = marcos["5m"]
            ultima_fecha = df_5m["Fecha"].max()
            df_hoy = df_5m[df_5m["Fecha"] == ultima_fecha]
            if len(df_hoy) < 3:
                continue

            apertura = df_hoy.between_time("09:30", "09:44")
            if apertura.empty:
                apertura = df_hoy.iloc[:3]

            precio_actual = float(df_hoy["Close"].iloc[-1])
            apertura_dia = float(df_hoy["Open"].iloc[0])
            cambio_dia_pct = ((precio_actual / apertura_dia) - 1) * 100
            rvol_actual = float(df_hoy["RVOL"].iloc[-1])
            rvol_apertura = float(apertura["RVOL"].mean())
            rango_orb_pct = ((apertura["High"].max() - apertura["Low"].min()) / apertura_dia) * 100
            score = round(rvol_apertura * (1 + rango_orb_pct), 2)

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