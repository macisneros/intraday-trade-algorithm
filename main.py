import os
import subprocess
import sys
import pandas as pd
import config
from market_data import YFinanceMultiTimeframeHandler
from scanner import IntradayScanner
from intraday_advisor import MultiTimeframeIntradayAdvisor


def ejecutar_consola():
    pd.set_option("display.max_columns", None)
    pd.set_option("display.width", 1600)

    print("Descargando velas 5m (yfinance) y construyendo marcos 15m y 1h...")
    handler = YFinanceMultiTimeframeHandler(
        tickers=config.WATCHLIST,
        period=config.PERIODO_HISTORIAL,
    )
    datos_mtf = handler.obtener_datos_mtf()

    if not datos_mtf:
        print("No se pudieron descargar datos de yfinance.")
        return

    scanner_df = IntradayScanner.generar_ranking_actividad(datos_mtf)
    print("\n=== CUADRO 1: ESCÁNER DE ACTIVIDAD INSTITUCIONAL (RVOL Y APERTURA) ===")
    print(scanner_df.to_string(index=False))

    advisor = MultiTimeframeIntradayAdvisor(
        capital=config.CAPITAL_CUENTA,
        riesgo_pct=config.RIESGO_POR_TRADE,
        ratio_rr=config.RATIO_BENEFICIO_RIESGO,
    )
    cuadro_ind, cuadro_est = advisor.generar_tableros(datos_mtf, config.WATCHLIST)

    print("\n=== CUADRO 2: DIAGNÓSTICO TÉCNICO MULTI-TIMEFRAME (5M / 15M / 1H) ===")
    print(cuadro_ind.to_string(index=False))

    print("\n=== CUADRO 3: TABLERO DE DECISIÓN (8 ESTRATEGIAS NO REDUNDANTES) ===")
    print(cuadro_est.to_string(index=False))


def lanzar_ui():
    base_dir = os.path.dirname(os.path.abspath(__file__))
    ruta_app = os.path.join(base_dir, "app.py")
    if not os.path.exists(ruta_app):
        ruta_app = os.path.join(base_dir, "ui", "app.py")
    print("🚀 Abriendo interfaz web interactiva en el navegador...")
    subprocess.run([sys.executable, "-m", "streamlit", "run", ruta_app])


if __name__ == "__main__":
    if "--ui" in sys.argv:
        lanzar_ui()
    else:
        ejecutar_consola()