import os
import subprocess
import sys
import numpy as np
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
    solo_cerradas = bool(getattr(config, "EVALUAR_SOLO_VELAS_CERRADAS", True))
    print("Descargando velas 5m (yfinance) y construyendo marcos 15m y 1h...")
    handler = YFinanceMultiTimeframeHandler(
        tickers=config.WATCHLIST,
        period=config.PERIODO_HISTORIAL,
        incluir_extendido=incluir_ext,
        solo_velas_cerradas=solo_cerradas,
    )
    datos_mtf = handler.obtener_datos_mtf(
        incluir_extendido=incluir_ext,
        solo_velas_cerradas=solo_cerradas,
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
        exposicion_max_pct=getattr(config, "EXPOSICION_MAX_TRADE_PCT", 50.0),
        permitir_fraccionadas=getattr(config, "PERMITIR_ACCIONES_FRACCIONADAS", False),
        gestion_riesgo_activa=getattr(config, "GESTION_RIESGO_ACTIVA", True),
        contexto_macro_activo=getattr(config, "CONTEXTO_MACRO_ACTIVO", True),
        umbral_veredicto=getattr(config, "UMBRAL_VEREDICTO", 7.0),
        mtf_modo_seleccion=getattr(config, "MTF_MODO_SELECCION", "Automático"),
        busqueda_direccional_1d=busqueda_1d,
        modo_busqueda_1d=modo_1d,
        metodo_sl=getattr(config, "METODO_SL", "ATR + Piso mínimo"),
        mult_atr_sl=getattr(config, "MULT_ATR_SL", 1.50),
        piso_sl_pct=getattr(config, "PISO_SL_PCT", 0.20),
        tipo_piso_sl=getattr(config, "TIPO_PISO_SL", "%"),
        sl_pct_fijo=getattr(config, "SL_PCT_FIJO", 0.50),
        lookback_estructura_sl=getattr(config, "LOOKBACK_ESTRUCTURA_SL", 20),
        mult_rango_sl=getattr(config, "MULT_RANGO_SL", 1.00),
        delta_sl_valor=getattr(config, "DELTA_SL_PCT", 0.10),
        tipo_delta_sl=getattr(config, "TIPO_DELTA_SL", "%"),
        delta_sl_pct=getattr(config, "DELTA_SL_PCT", 0.10),
        filtro_anti_chasing=getattr(config, "FILTRO_ANTI_CHASING", True),
        max_ext_vwap_atr=getattr(config, "MAX_EXT_VWAP_ATR", 2.50),
        filtro_regimen_chop=getattr(config, "FILTRO_REGIMEN_CHOP", True),
        mod_confluencia_regimen=getattr(config, "MOD_CONFLUENCIA_REGIMEN", True),
        mod_confluencia_setup=getattr(config, "MOD_CONFLUENCIA_SETUP", True),
        mod_confluencia_rvol=getattr(config, "MOD_CONFLUENCIA_RVOL", True),
        mod_confluencia_ext_espacio=getattr(config, "MOD_CONFLUENCIA_EXT_ESPACIO", True),
        filtro_calidad_vela=getattr(config, "FILTRO_CALIDAD_VELA", True),
        filtro_espacio_niveles=getattr(config, "FILTRO_ESPACIO_NIVELES", True),
        espacio_min_tp_pct=getattr(config, "ESPACIO_MIN_TP_PCT", 50.0),
        espacio_min_atr=getattr(config, "ESPACIO_MIN_ATR", 1.50),
        espacio_solo_con_veredicto=getattr(config, "ESPACIO_SOLO_CON_VEREDICTO", False),
        espacio_incluir_orb=getattr(config, "ESPACIO_INCLUIR_ORB", True),
        deteccion_desaceleracion_activa=getattr(
            config, "DETECCION_DESACELERACION_ACTIVA", True
        ),
        sensibilidad_desaceleracion=getattr(
            config, "SENSIBILIDAD_DESACELERACION", "Balanceada"
        ),
        desac_salida_personalizada_activa=getattr(
            config, "DESAC_SALIDA_PERSONALIZADA_ACTIVA", False
        ),
        desac_salida_por_confluencia=getattr(
            config, "DESAC_SALIDA_POR_CONFLUENCIA", True
        ),
        desac_umbral_confluencia_salida=getattr(
            config, "DESAC_UMBRAL_CONFLUENCIA_SALIDA", 2.0
        ),
        desac_salida_por_impulso=getattr(config, "DESAC_SALIDA_POR_IMPULSO", True),
        desac_umbral_impulso_salida=getattr(
            config, "DESAC_UMBRAL_IMPULSO_SALIDA", 20.0
        ),
    )
    cuadro_ind, cuadro_est = advisor.generar_tableros(datos_mtf, config.WATCHLIST)

    print("\n=== CUADRO 2: DIAGNÓSTICO TÉCNICO MULTI-TIMEFRAME (5M / 15M / 1H) ===")
    print(cuadro_ind.to_string(index=False))

    print("\n=== CUADRO 3: TABLERO DE DECISIÓN Y PLAN DE RIESGO ===")
    print(cuadro_est.to_string(index=False))


def lanzar_ui(extra_args: list[str] | None = None):
    base_dir = os.path.dirname(os.path.abspath(__file__))
    ruta_app = os.path.join(base_dir, "ui", "app.py")
    if not os.path.exists(ruta_app):
        ruta_app = os.path.join(base_dir, "app.py")
    print("🚀 Abriendo interfaz web interactiva en el navegador...")
    cmd = [sys.executable, "-m", "streamlit", "run", ruta_app, *(extra_args or [])]
    subprocess.run(cmd)


if __name__ == "__main__":
    if "--ui" in sys.argv:
        args_ui = [arg for arg in sys.argv[1:] if arg != "--ui"]
        lanzar_ui(args_ui)
    else:
        ejecutar_consola()