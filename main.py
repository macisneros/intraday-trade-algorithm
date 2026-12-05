import os
import subprocess
import sys
import pandas as pd
import config
from market_data import YFinanceMultiTimeframeHandler
from scanner import IntradayScanner
from intraday_advisor import MultiTimeframeIntradayAdvisor


def _obtener_df_1d_consola(datos_mtf: dict, ticker: str) -> pd.DataFrame | None:
    """Recupera el DataFrame de 1D del ticker desde datos_mtf o lo construye por resampleo si falta."""
    info_ticker = datos_mtf.get(ticker) if isinstance(datos_mtf, dict) else None
    if not isinstance(info_ticker, dict):
        return None

    for clave in ("1D", "1d", "D", "daily"):
        df_d = info_ticker.get(clave)
        if isinstance(df_d, pd.DataFrame) and not df_d.empty:
            return df_d

    for base_clave in ("1h", "1H", "15m", "5m"):
        df_base = info_ticker.get(base_clave)
        if (
            isinstance(df_base, pd.DataFrame)
            and not df_base.empty
            and isinstance(df_base.index, pd.DatetimeIndex)
        ):
            agg_map = {}
            for col, func in (
                ("Open", "first"),
                ("High", "max"),
                ("Low", "min"),
                ("Close", "last"),
                ("Volume", "sum"),
            ):
                if col in df_base.columns:
                    agg_map[col] = func
            if agg_map:
                df_res = df_base.resample("1D").agg(agg_map).dropna(how="all")
                if not df_res.empty:
                    return df_res

    return None


def ejecutar_consola():
    pd.set_option("display.max_columns", None)
    pd.set_option("display.width", 1600)

    incluir_ext = bool(getattr(config, "INCLUIR_HORARIO_EXTENDIDO", False))
    print("Descargando velas 5m (yfinance) y construyendo marcos 15m y 1h...")
    handler = YFinanceMultiTimeframeHandler(
        tickers=config.WATCHLIST,
        period=config.PERIODO_HISTORIAL,
        incluir_extendido=incluir_ext,
    )
    datos_mtf = handler.obtener_datos_mtf(incluir_extendido=incluir_ext)
    datos_mtf = YFinanceMultiTimeframeHandler.recortar_sesion_regular(
        datos_mtf, incluir_extendido=incluir_ext
    )

    if not datos_mtf:
        print("No se pudieron descargar datos de yfinance.")
        return

    scanner_df = IntradayScanner.generar_ranking_actividad(datos_mtf)
    print("\n=== CUADRO 1: ESCÁNER DE ACTIVIDAD INSTITUCIONAL (RVOL Y APERTURA) ===")
    print(scanner_df.to_string(index=False))

    busqueda_1d = bool(getattr(config, "BUSQUEDA_DIRECCIONAL_1D", False))
    modo_1d = str(getattr(config, "MODO_BUSQUEDA_1D", "Solo compras"))

    advisor = MultiTimeframeIntradayAdvisor(
        capital=config.CAPITAL_CUENTA,
        riesgo_pct=config.RIESGO_POR_TRADE,
        ratio_rr=config.RATIO_BENEFICIO_RIESGO,
        umbral_veredicto=getattr(config, "UMBRAL_VEREDICTO", 7.0),
        busqueda_direccional_1d=busqueda_1d,
        modo_busqueda_1d=modo_1d,
        metodo_sl=getattr(config, "METODO_SL", "ATR + Piso %"),
        mult_atr_sl=getattr(config, "MULT_ATR_SL", 1.50),
        piso_sl_pct=getattr(config, "PISO_SL_PCT", 0.20),
        sl_pct_fijo=getattr(config, "SL_PCT_FIJO", 0.50),
        lookback_estructura_sl=getattr(config, "LOOKBACK_ESTRUCTURA_SL", 20),
        mult_rango_sl=getattr(config, "MULT_RANGO_SL", 1.00),
        delta_sl_pct=getattr(config, "DELTA_SL_PCT", 0.10),
    )
    cuadro_ind, cuadro_est = advisor.generar_tableros(datos_mtf, config.WATCHLIST)

    if (
        busqueda_1d
        and not cuadro_est.empty
        and "Ticker" in cuadro_est.columns
        and "Veredicto" in cuadro_est.columns
        and hasattr(advisor, "aplicar_filtro_1d_a_senal")
    ):
        for idx, fila in cuadro_est.iterrows():
            ticker_act = fila["Ticker"]
            df_1d = _obtener_df_1d_consola(datos_mtf, ticker_act)
            senal_filtrada, _ = advisor.aplicar_filtro_1d_a_senal(
                fila["Veredicto"], df_1d
            )
            if str(senal_filtrada) != str(fila["Veredicto"]):
                cuadro_est.at[idx, "Veredicto"] = senal_filtrada
                if "Acciones" in cuadro_est.columns:
                    cuadro_est.at[idx, "Acciones"] = 0

    print("\n=== CUADRO 2: DIAGNÓSTICO TÉCNICO MULTI-TIMEFRAME (5M / 15M / 1H) ===")
    print(cuadro_ind.to_string(index=False))

    print("\n=== CUADRO 3: TABLERO DE DECISIÓN Y PLAN DE RIESGO ===")
    print(cuadro_est.to_string(index=False))


def lanzar_ui():
    base_dir = os.path.dirname(os.path.abspath(__file__))
    ruta_app = os.path.join(base_dir, "ui/app.py")
    if not os.path.exists(ruta_app):
        ruta_app = os.path.join(base_dir, "ui", "ui/app.py")
    print("🚀 Abriendo interfaz web interactiva en el navegador...")
    subprocess.run([sys.executable, "-m", "streamlit", "run", ruta_app])


if __name__ == "__main__":
    if "--ui" in sys.argv:
        lanzar_ui()
    else:
        ejecutar_consola()