import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from advisor.contexto_evaluador import ContextoMercadoMixin
from advisor.desaceleracion import _construir_series_historicas
from intraday_advisor import MultiTimeframeIntradayAdvisor
from signal_history import SignalHistoryManager
from ui.state_manager import IntradayStateManager


def _crear_df_sintetico(
    closes: list[float],
    volumes: list[float] | None = None,
    start: str = "2026-12-01 09:30",
    freq: str = "5min",
    spread_hl: float = 0.25,
) -> pd.DataFrame:
    n = len(closes)
    idx = pd.date_range(start=start, periods=n, freq=freq, tz="America/New_York")
    close_arr = np.asarray(closes, dtype=float)
    open_arr = np.roll(close_arr, 1)
    open_arr[0] = close_arr[0] - 0.1
    high_arr = np.maximum(open_arr, close_arr) + spread_hl
    low_arr = np.minimum(open_arr, close_arr) - spread_hl
    vol_arr = (
        np.asarray(volumes, dtype=float)
        if volumes is not None
        else np.full(n, 100000.0, dtype=float)
    )
    df = pd.DataFrame(
        {
            "Open": open_arr,
            "High": high_arr,
            "Low": low_arr,
            "Close": close_arr,
            "Volume": vol_arr,
        },
        index=idx,
    )
    df["Fecha"] = df.index.date
    return df


def _crear_df_1d_previo(high_ayer: float, low_ayer: float, close_ayer: float) -> pd.DataFrame:
    idx = pd.date_range(start="2026-11-30", periods=2, freq="1D", tz="America/New_York")
    df = pd.DataFrame(
        {
            "Open": [close_ayer - 0.5, close_ayer],
            "High": [high_ayer, high_ayer + 1.0],
            "Low": [low_ayer, low_ayer - 1.0],
            "Close": [close_ayer, close_ayer],
            "Volume": [1_000_000.0, 1_000_000.0],
        },
        index=idx,
    )
    df["Fecha"] = df.index.date
    return df


class TestModuladoresConfluencia(unittest.TestCase):
    def test_matriz_estructura_y_checks_independientes_regimen_setup(self):
        fn = ContextoMercadoMixin._calcular_multiplicador_estructura

        # Score base cero -> neutro 1.00
        self.assertEqual(fn(0.0, "LATERAL", "RUPTURA", est_neto=0), 1.00)

        # Ambos activos (matriz conjunta Régimen × Setup)
        self.assertEqual(fn(7.5, "TENDENCIA", "PULLBACK", est_neto=4), 1.05)
        self.assertEqual(fn(7.5, "TENDENCIA", "SQUEEZE", est_neto=4, e4_sqz="LONG"), 1.05)
        self.assertEqual(fn(-7.5, "TENDENCIA", "RUPTURA", est_neto=-4), 1.05)
        self.assertEqual(fn(7.5, "TENDENCIA", "TENDENCIA", est_neto=3), 1.00)
        self.assertEqual(fn(3.0, "TENDENCIA", "-", est_neto=0), 0.95)
        self.assertEqual(fn(7.5, "TRANSICIÓN", "PULLBACK", est_neto=4), 0.95)
        self.assertEqual(fn(7.5, "TRANSICION", "RUPTURA", est_neto=4), 0.92)
        self.assertEqual(fn(7.5, "TRANSICIÓN", "TENDENCIA", est_neto=3), 0.90)
        self.assertEqual(fn(7.5, "LATERAL", "PULLBACK", est_neto=4, e4_sqz="NEUTRAL"), 0.75)
        self.assertEqual(fn(7.5, "LATERAL", "RUPTURA", est_neto=4, e4_sqz="NEUTRAL"), 0.70)
        self.assertEqual(fn(7.5, "LATERAL", "SQUEEZE", est_neto=4, e4_sqz="LONG"), 0.95)
        self.assertEqual(fn(7.5, "LATERAL", "PULLBACK", est_neto=5, e4_sqz="LONG"), 0.95)
        self.assertEqual(fn(-4.0, "TENDENCIA", "PULLBACK", est_neto=2), 0.95)
        self.assertEqual(fn(-4.0, "LATERAL", "SQUEEZE", est_neto=0, e4_sqz="LONG"), 0.70)

        # Solo Régimen activo (Setup desactivado)
        self.assertEqual(
            fn(7.5, "TENDENCIA", "PULLBACK", est_neto=4, usar_regimen=True, usar_setup=False),
            1.00,
        )
        self.assertEqual(
            fn(7.5, "TRANSICIÓN", "PULLBACK", est_neto=4, usar_regimen=True, usar_setup=False),
            0.90,
        )
        self.assertEqual(
            fn(7.5, "LATERAL", "PULLBACK", est_neto=4, usar_regimen=True, usar_setup=False),
            0.70,
        )
        self.assertEqual(
            fn(7.5, "LATERAL", "SQUEEZE", est_neto=4, e4_sqz="LONG", usar_regimen=True, usar_setup=False),
            0.95,
        )

        # Solo Setup activo (Régimen desactivado)
        self.assertEqual(
            fn(7.5, "LATERAL", "PULLBACK", est_neto=4, usar_regimen=False, usar_setup=True),
            1.05,
        )
        self.assertEqual(
            fn(7.5, "LATERAL", "TENDENCIA", est_neto=3, usar_regimen=False, usar_setup=True),
            1.00,
        )
        self.assertEqual(
            fn(7.5, "TENDENCIA", "-", est_neto=0, usar_regimen=False, usar_setup=True),
            0.95,
        )

        # Ambos desactivados -> 1.00
        self.assertEqual(
            fn(7.5, "LATERAL", "RUPTURA", est_neto=4, usar_regimen=False, usar_setup=False),
            1.00,
        )

    def test_multiplicador_rvol_curva_y_proteccion_swing(self):
        fn = ContextoMercadoMixin._calcular_multiplicador_rvol

        self.assertEqual(fn(0.0, 2.5, "RUPTURA", "5m"), 1.00)
        self.assertEqual(fn(7.5, 2.50, "RUPTURA", "5m"), 1.08)
        self.assertEqual(fn(7.5, 1.75, "RUPTURA", "5m"), 1.04)
        self.assertEqual(fn(7.5, 1.15, "RUPTURA", "5m"), 1.00)
        self.assertEqual(fn(7.5, 0.50, "RUPTURA", "5m"), 0.85)
        self.assertEqual(fn(7.5, 0.50, "SQUEEZE", "5m"), 0.85)
        self.assertEqual(fn(7.5, 0.50, "PULLBACK", "5m"), 0.92)
        self.assertEqual(fn(7.5, 0.50, "TENDENCIA", "5m"), 0.92)
        self.assertEqual(fn(7.5, 0.85, "RUPTURA", "5m"), 0.93)

        # En 1D / 1W no penaliza volumen parcial < 1.0, pero sí bonifica > 1.30
        self.assertEqual(fn(7.5, 0.35, "RUPTURA", "1D"), 1.00)
        self.assertEqual(fn(7.5, 0.35, "RUPTURA", "1W"), 1.00)
        self.assertEqual(fn(7.5, 2.30, "RUPTURA", "1D"), 1.08)

    def test_multiplicador_extension_progresiva_bidireccional(self):
        fn = ContextoMercadoMixin._calcular_multiplicador_extension

        # Zona sana <= 1.50 ATR (60% de 2.50)
        self.assertEqual(fn(7.5, 1.50, max_ext_vwap_atr=2.50), 1.00)
        self.assertEqual(fn(7.5, -2.00, max_ext_vwap_atr=2.50), 1.00)  # LONG bajo VWAP no es chasing
        self.assertEqual(fn(-7.5, 2.00, max_ext_vwap_atr=2.50), 1.00)  # SHORT sobre VWAP no es chasing

        # Rampa progresiva entre 1.50 y 2.50 (punto medio 2.00 -> 0.925 -> 0.93)
        self.assertEqual(fn(7.5, 2.00, max_ext_vwap_atr=2.50), 0.93)
        self.assertEqual(fn(-7.5, -2.00, max_ext_vwap_atr=2.50), 0.93)

        # Límite y extremo en sigma
        self.assertEqual(fn(7.5, 2.60, max_ext_vwap_atr=2.50), 0.80)
        self.assertEqual(fn(-7.5, -2.60, max_ext_vwap_atr=2.50), 0.80)
        self.assertEqual(
            fn(7.5, 1.70, max_ext_vwap_atr=2.50, ext_vwap_sigma=2.4, vwap_std=0.5),
            0.80,
        )

    def test_multiplicador_espacio_adaptativo_con_y_sin_gestion_riesgo(self):
        fn = ContextoMercadoMixin._calcular_multiplicador_espacio

        # 1) Gestión de Riesgo ACTIVA -> usa room_pct_tp
        self.assertEqual(fn(7.5, {"room_pct_tp": None}, gestion_riesgo_activa=True), 1.00)
        self.assertEqual(fn(7.5, {"room_pct_tp": 120.0}, gestion_riesgo_activa=True, espacio_min_tp_pct=50.0), 1.00)
        self.assertEqual(fn(7.5, {"room_pct_tp": 75.0}, gestion_riesgo_activa=True, espacio_min_tp_pct=50.0), 0.94)
        self.assertEqual(fn(7.5, {"room_pct_tp": 50.0}, gestion_riesgo_activa=True, espacio_min_tp_pct=50.0), 0.88)
        self.assertEqual(fn(7.5, {"room_pct_tp": 25.0}, gestion_riesgo_activa=True, espacio_min_tp_pct=50.0), 0.84)
        self.assertEqual(fn(7.5, {"room_pct_tp": 0.0}, gestion_riesgo_activa=True, espacio_min_tp_pct=50.0), 0.80)

        # 2) Gestión de Riesgo DESACTIVADA -> usa room_atr (umbral_libre = 3.0 ATR para min 1.5)
        self.assertEqual(fn(7.5, {"room_atr": None}, gestion_riesgo_activa=False), 1.00)
        self.assertEqual(fn(7.5, {"room_atr": 3.5}, gestion_riesgo_activa=False, espacio_min_atr=1.5), 1.00)
        self.assertEqual(fn(7.5, {"room_atr": 2.25}, gestion_riesgo_activa=False, espacio_min_atr=1.5), 0.94)
        self.assertEqual(fn(7.5, {"room_atr": 1.50}, gestion_riesgo_activa=False, espacio_min_atr=1.5), 0.88)
        self.assertEqual(fn(7.5, {"room_atr": 0.75}, gestion_riesgo_activa=False, espacio_min_atr=1.5), 0.84)
        self.assertEqual(fn(7.5, {"room_atr": 0.0}, gestion_riesgo_activa=False, espacio_min_atr=1.5), 0.80)

    def test_combinacion_entrada_y_formula_sesgo(self):
        comb = ContextoMercadoMixin._combinar_multiplicador_entrada
        sesgo = ContextoMercadoMixin._calcular_pct_sesgo_sin_tope

        # Piso 0.65 y techo 1.08
        self.assertEqual(comb(0.85, 0.80, 0.80), 0.65)
        self.assertEqual(comb(1.08, 1.00, 1.00), 1.08)
        self.assertEqual(comb(1.00, 0.90, 0.90), 0.81)

        # Sesgo = MTF * Macro * Estructura * Entrada
        # 1.20 * 1.05 * 1.05 * 1.08 = 1.42884 -> +42.9%
        self.assertEqual(sesgo(7.0, 1.20, 1.05, 1.05, 1.08), "+42.9%")
        # 1.00 * 1.00 * 0.70 * 0.85 = 0.595 -> -40.5%
        self.assertEqual(sesgo(7.0, 1.00, 1.00, 0.70, 0.85), "-40.5%")
        self.assertEqual(sesgo(0.0, 1.20, 1.05, 0.70, 0.85), "0.0%")

    def test_tablero_modos_espacio_y_preservacion_diagnosticos(self):
        base = [100.0] * 15
        rally = [100.0 + i * 0.25 for i in range(1, 16)]  # Cierre final 103.75
        df = _crear_df_sintetico(base + rally, spread_hl=0.25)
        df_spy = _crear_df_sintetico([500.0] * len(df))

        # 1) Nivel clave justo encima (Máx. ayer = 104.20 -> muro cerca):
        #    Prueba ambos modos de Espacio (con y sin Gestión de Riesgo)
        df_1d_muro = _crear_df_1d_previo(high_ayer=104.20, low_ayer=95.0, close_ayer=99.0)
        datos_muro = {
            "TEST": {"5m": df.copy(), "1D": df_1d_muro},
            "SPY": {"5m": df_spy.copy()},
        }

        adv_riesgo_on = MultiTimeframeIntradayAdvisor(
            umbral_veredicto=7.0,
            gestion_riesgo_activa=True,
            ratio_rr=2.0,
            exigir_alineacion_mtf=False,
            contexto_macro_activo=False,
            filtro_anti_chasing=False,
            filtro_espacio_niveles=True,
            espacio_min_tp_pct=50.0,
            mod_confluencia_regimen=True,
            mod_confluencia_setup=True,
            mod_confluencia_rvol=True,
            mod_confluencia_ext_espacio=True,
            deteccion_desaceleracion_activa=False,
        )
        _, est_on = adv_riesgo_on.generar_tableros(datos_muro, tickers=["TEST"], marco="5m")
        fila_on = est_on.iloc[0]
        self.assertLess(fila_on["Mult_Espacio"], 1.00)
        self.assertIn("R (Máx. ayer)", fila_on["Espacio"])
        self.assertTrue(str(fila_on["Espacio"]).startswith("Cerca:"))
        self.assertIsNotNone(fila_on["Room_R"])
        self.assertEqual(fila_on["Veredicto"], "ESPERAR (CERCA MÁX. AYER)")

        adv_riesgo_off = MultiTimeframeIntradayAdvisor(
            umbral_veredicto=7.0,
            gestion_riesgo_activa=False,
            objetivo_r_calibracion=1.0,
            exigir_alineacion_mtf=False,
            contexto_macro_activo=False,
            filtro_anti_chasing=False,
            filtro_espacio_niveles=True,
            espacio_min_tp_pct=50.0,
            mod_confluencia_regimen=True,
            mod_confluencia_setup=True,
            mod_confluencia_rvol=True,
            mod_confluencia_ext_espacio=True,
            deteccion_desaceleracion_activa=False,
        )
        _, est_off = adv_riesgo_off.generar_tableros(datos_muro, tickers=["TEST"], marco="5m")
        fila_off = est_off.iloc[0]
        self.assertLess(fila_off["Mult_Espacio"], 1.00)
        self.assertIn("R (Máx. ayer)", fila_off["Espacio"])
        self.assertTrue(str(fila_off["Espacio"]).startswith("Cerca:"))
        self.assertIsNotNone(fila_off["Room_R"])
        self.assertEqual(fila_off["Veredicto"], "ESPERAR (CERCA MÁX. AYER)")

        # 2) Diagnóstico ESPERAR (EXTENDIDO) preservado cuando Mult_Ext baja el score bajo 7.0
        df_ext = _crear_df_sintetico([100.0] * 15 + [100.0 + i * 0.9 for i in range(1, 16)], spread_hl=0.25)
        datos_ext = {"TEST": {"5m": df_ext}, "SPY": {"5m": df_spy.copy()}}
        adv_ext = MultiTimeframeIntradayAdvisor(
            umbral_veredicto=7.5,
            exigir_alineacion_mtf=False,
            contexto_macro_activo=False,
            filtro_anti_chasing=True,
            max_ext_vwap_atr=2.50,
            filtro_espacio_niveles=False,
            mod_confluencia_regimen=True,
            mod_confluencia_setup=True,
            mod_confluencia_rvol=False,
            mod_confluencia_ext_espacio=True,
            deteccion_desaceleracion_activa=False,
        )
        _, est_ext = adv_ext.generar_tableros(datos_ext, tickers=["TEST"], marco="5m")
        fila_ext = est_ext.iloc[0]
        self.assertEqual(fila_ext["Mult_Ext"], 0.80)
        self.assertEqual(fila_ext["Veredicto"], "ESPERAR (EXTENDIDO)")

        # 3) Diagnóstico ESPERAR (MERCADO LATERAL) y excepción LATERAL + SQUEEZE
        df_lat = adv_ext._asegurar_indicadores(df_ext.copy())
        df_lat.iloc[-1, df_lat.columns.get_loc("CHOP_14")] = 68.0
        df_lat["Squeeze_On"] = False
        datos_lat = {"TEST": {"5m": df_lat}, "SPY": {"5m": df_spy.copy()}}
        adv_lat = MultiTimeframeIntradayAdvisor(
            umbral_veredicto=7.0,
            exigir_alineacion_mtf=False,
            contexto_macro_activo=False,
            filtro_anti_chasing=False,
            filtro_espacio_niveles=False,
            filtro_regimen_chop=True,
            mod_confluencia_regimen=True,
            mod_confluencia_setup=True,
            mod_confluencia_rvol=False,
            mod_confluencia_ext_espacio=False,
            deteccion_desaceleracion_activa=False,
        )
        _, est_lat = adv_lat.generar_tableros(datos_lat, tickers=["TEST"], marco="5m")
        self.assertEqual(est_lat.iloc[0]["Mult_Estructura"], 0.70)
        self.assertEqual(est_lat.iloc[0]["Sesgo"], "-30.0%")
        self.assertEqual(est_lat.iloc[0]["Veredicto"], "ESPERAR (MERCADO LATERAL)")

        df_sqz = adv_ext._asegurar_indicadores(df_ext.copy())
        df_sqz.iloc[-1, df_sqz.columns.get_loc("CHOP_14")] = 68.0
        df_sqz["Squeeze_On"] = False
        df_sqz.iloc[-3, df_sqz.columns.get_loc("Squeeze_On")] = True
        df_sqz.iloc[-2, df_sqz.columns.get_loc("Squeeze_Mom")] = 1.0
        df_sqz.iloc[-1, df_sqz.columns.get_loc("Squeeze_Mom")] = 2.0
        datos_sqz = {"TEST": {"5m": df_sqz}, "SPY": {"5m": df_spy.copy()}}
        _, est_sqz = adv_lat.generar_tableros(datos_sqz, tickers=["TEST"], marco="5m")
        self.assertEqual(est_sqz.iloc[0]["Mult_Estructura"], 0.95)
        self.assertEqual(est_sqz.iloc[0]["Veredicto"], "COMPRA")

    def test_paridad_score_total_con_desaceleracion_en_multiples_combinaciones(self):
        base = [100.0] * 15
        rally = [100.0 + i * 0.25 for i in range(1, 16)]
        vols = [100000.0] * 29 + [240000.0]  # RVOL alto en última vela
        df = _crear_df_sintetico(base + rally, volumes=vols, spread_hl=0.25)
        df_spy = _crear_df_sintetico([500.0] * len(df))
        df_1d = _crear_df_1d_previo(high_ayer=104.30, low_ayer=95.0, close_ayer=99.0)

        combinaciones = [
            (True, True, True, True, True),
            (True, True, True, True, False),
            (True, False, True, False, True),
            (False, True, False, True, False),
            (False, False, False, False, True),
        ]
        for reg, stp, rv, ext_esp, gr in combinaciones:
            adv = MultiTimeframeIntradayAdvisor(
                umbral_veredicto=7.0,
                gestion_riesgo_activa=gr,
                exigir_alineacion_mtf=False,
                contexto_macro_activo=True,
                modo_macro="RIESGO_ON",
                sesgo_macro="ALCISTA",
                filtro_anti_chasing=False,
                filtro_espacio_niveles=False,
                mod_confluencia_regimen=reg,
                mod_confluencia_setup=stp,
                mod_confluencia_rvol=rv,
                mod_confluencia_ext_espacio=ext_esp,
                deteccion_desaceleracion_activa=True,
            )
            datos = {"TEST": {"5m": df.copy(), "1D": df_1d.copy()}, "SPY": {"5m": df_spy.copy()}}
            _, est = adv.generar_tableros(datos, tickers=["TEST"], marco="5m")
            score_vivo = float(est.iloc[0]["Score_Total"])

            df_prep = adv._asegurar_indicadores(df.copy())
            df_1d_prep = adv._asegurar_indicadores(df_1d.copy())
            series = _construir_series_historicas(
                advisor=adv,
                ticker="TEST",
                marco="5m",
                df_m=df_prep,
                dfs_prep={"5m": df_prep, "1D": df_1d_prep},
                df_spy=df_spy,
                es_swing=False,
            )
            self.assertAlmostEqual(
                float(series["score_total"][-1]),
                score_vivo,
                places=2,
                msg=f"Desalineación en combo={(reg, stp, rv, ext_esp, gr)}",
            )

    def test_persistencia_csv_migracion_legacy_y_snapshot_historial(self):
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = os.path.join(tmp, "cfg_mods.csv")
            with patch.dict(os.environ, {"TRADING_CONFIG_CSV": csv_path}):
                params = IntradayStateManager._valores_por_defecto()
                self.assertTrue(params["moduladores_confluencia_activos"])
                self.assertTrue(params["mod_confluencia_regimen"])
                self.assertTrue(params["mod_confluencia_setup"])
                self.assertTrue(params["mod_confluencia_rvol"])
                self.assertTrue(params["mod_confluencia_ext_espacio"])

                params["moduladores_confluencia_activos"] = False
                params["mod_confluencia_regimen"] = False
                params["mod_confluencia_setup"] = False
                params["mod_confluencia_rvol"] = False
                params["mod_confluencia_ext_espacio"] = False
                params["mod_confluencia_regimen_guardado"] = True
                params["mod_confluencia_setup_guardado"] = False
                params["mod_confluencia_rvol_guardado"] = False
                params["mod_confluencia_ext_espacio_guardado"] = True
                IntradayStateManager.guardar_configuracion(params)
                cargado = IntradayStateManager.cargar_configuracion()
                self.assertFalse(cargado["moduladores_confluencia_activos"])
                self.assertTrue(cargado["mod_confluencia_regimen"])
                self.assertFalse(cargado["mod_confluencia_setup"])
                self.assertFalse(cargado["mod_confluencia_rvol"])
                self.assertTrue(cargado["mod_confluencia_ext_espacio"])

                # Migración desde CSV antiguo que solo tenía mult_estructura_activo=False
                pd.DataFrame(
                    [{"parametro": "mult_estructura_activo", "valor": "False"}]
                ).to_csv(csv_path, index=False)
                migrado = IntradayStateManager.cargar_configuracion()
                self.assertFalse(migrado["mod_confluencia_regimen"])
                self.assertFalse(migrado["mod_confluencia_setup"])

                # Migración desde CSV antiguo con los 4 moduladores en False -> maestro False
                pd.DataFrame(
                    [
                        {"parametro": "mod_confluencia_regimen", "valor": "False"},
                        {"parametro": "mod_confluencia_setup", "valor": "False"},
                        {"parametro": "mod_confluencia_rvol", "valor": "False"},
                        {"parametro": "mod_confluencia_ext_espacio", "valor": "False"},
                    ]
                ).to_csv(csv_path, index=False)
                migrado_off = IntradayStateManager.cargar_configuracion()
                self.assertFalse(migrado_off["moduladores_confluencia_activos"])

        params_snap = IntradayStateManager._valores_por_defecto()
        params_snap["mod_confluencia_regimen"] = True
        params_snap["mod_confluencia_setup"] = False
        params_snap["mod_confluencia_rvol"] = True
        params_snap["mod_confluencia_ext_espacio"] = True
        _, av_txt, cfg_json = SignalHistoryManager.construir_snapshot_config(
            params_snap, marco="5m"
        )
        self.assertIn("Mod(Rég+RVOL+Ext+Esp)", av_txt)
        snap = json.loads(cfg_json)["ajustes_avanzados"]
        self.assertTrue(snap["mod_confluencia_regimen"])
        self.assertFalse(snap["mod_confluencia_setup"])
        self.assertTrue(snap["mod_confluencia_rvol"])
        self.assertTrue(snap["mod_confluencia_ext_espacio"])

    def test_resumen_activo_en_grafico_velas_una_fila_y_orden(self):
        from ui.tab_escaner_velas_view import TabEscanerVelasView

        df_est = pd.DataFrame(
            [
                {
                    "Ticker": "AAPL",
                    "Regimen": "TENDENCIA",
                    "Setup": "PULLBACK",
                    "Ext_ATR": -1.25,
                    "Espacio": "Libre",
                    "Impulso": "Firme",
                    "RVOL": 1.85,
                    "ATR": 0.92,
                    "Score_Total": -6.45,
                    "Veredicto": "VENTA",
                },
                {
                    "Ticker": "NVDA",
                    "Regimen": "LATERAL",
                    "Setup": "-",
                    "Ext_ATR": 0.10,
                    "Espacio": "Cerca: 0.4 ATR (Máx. ayer)",
                    "Impulso": "Neutro",
                    "RVOL": 0.90,
                    "ATR": 1.40,
                    "Score_Total": 1.15,
                    "Veredicto": "ESPERAR / NEUTRAL",
                },
            ]
        )

        fila = TabEscanerVelasView.construir_fila_resumen_grafico(df_est, "aapl")
        self.assertEqual(len(fila), 1)
        self.assertEqual(
            list(fila.columns),
            [
                "Regimen",
                "Setup",
                "Ext_ATR",
                "Espacio",
                "Impulso",
                "RVOL",
                "ATR",
                "Confluencia",
                "Prob_1R",
                "Veredicto",
            ],
        )
        self.assertEqual(fila.iloc[0]["Regimen"], "TENDENCIA")
        self.assertAlmostEqual(float(fila.iloc[0]["Confluencia"]), -6.45, places=2)
        self.assertEqual(fila.iloc[0]["Prob_1R"], "⚪ Sin calibrar")
        self.assertEqual(fila.iloc[0]["Veredicto"], "VENTA")

        self.assertTrue(
            TabEscanerVelasView.construir_fila_resumen_grafico(df_est, "MSFT").empty
        )
        self.assertTrue(
            TabEscanerVelasView.construir_fila_resumen_grafico(None, "AAPL").empty
        )

    def test_espacio_en_r_reglas_gestion_riesgo_y_calibracion(self):
        # 1) Formato directo en evaluar_espacio_niveles: Libre / X.XR / Cerca: X.XR
        ev = ContextoMercadoMixin.evaluar_espacio_niveles
        niveles = {"Máx. ayer": 102.0}
        # stop_dist = 1.0 -> dist_min = 2.0 -> room_r = 2.0R
        res_libre = ev(
            precio=100.0, direccion="COMPRA", stop_dist=1.0,
            niveles=niveles, ratio_rr=2.0, modo_atr=False, espacio_min_tp_pct=50.0,
        )
        self.assertEqual(res_libre["texto_espacio"], "Libre")
        self.assertAlmostEqual(res_libre["room_r"], 2.0, places=2)

        # dist_min = 1.4 -> room_r = 1.4R (entre 50%=1.0R y TP=2.0R)
        res_medio = ev(
            precio=100.6, direccion="COMPRA", stop_dist=1.0,
            niveles=niveles, ratio_rr=2.0, modo_atr=False, espacio_min_tp_pct=50.0,
        )
        self.assertEqual(res_medio["texto_espacio"], "1.4R (Máx. ayer)")

        # dist_min = 0.7 -> room_r = 0.7R (< 50%=1.0R)
        res_cerca = ev(
            precio=101.3, direccion="COMPRA", stop_dist=1.0,
            niveles=niveles, ratio_rr=2.0, modo_atr=False, espacio_min_tp_pct=50.0,
        )
        self.assertEqual(res_cerca["texto_espacio"], "Cerca: 0.7R (Máx. ayer)")

        # 2) Con Gestión de Riesgo ACTIVA usa método SL configurado y ratio_rr;
        #    sin Gestión de Riesgo usa ATR + Piso mínimo (defaults) y objetivo_r_calibracion.
        adv_on = MultiTimeframeIntradayAdvisor(
            gestion_riesgo_activa=True,
            metodo_sl="Porcentaje fijo del precio",
            sl_pct_fijo=2.0,
            delta_sl_valor=0.0,
            delta_sl_pct=0.0,
            ratio_rr=3.0,
            objetivo_r_calibracion=1.0,
        )
        r1_on, rplus_on = adv_on._calcular_1r_y_objetivo_espacio(
            precio=100.0, atr=0.5, direccion="COMPRA",
            df_marco=None, orb_high=None, orb_low=None,
        )
        self.assertAlmostEqual(r1_on, 2.0, places=4)
        self.assertAlmostEqual(rplus_on, 3.0, places=4)

        adv_off = MultiTimeframeIntradayAdvisor(
            gestion_riesgo_activa=False,
            metodo_sl="Porcentaje fijo del precio",
            sl_pct_fijo=2.0,
            ratio_rr=3.0,
            objetivo_r_calibracion=1.5,
        )
        r1_off, rplus_off = adv_off._calcular_1r_y_objetivo_espacio(
            precio=100.0, atr=0.5, direccion="COMPRA",
            df_marco=None, orb_high=None, orb_low=None,
        )
        # ATR + Piso mínimo default: max(0.5 * 1.50, 100 * 0.20%) + delta 0.10% = 0.75 + 0.10 = 0.85
        self.assertAlmostEqual(r1_off, 0.85, places=4)
        self.assertAlmostEqual(rplus_off, 1.5, places=4)

        # 3) Sin Gestión de Riesgo con sl_cfg_calibracion personalizado desde Tab 4
        adv_off_custom = MultiTimeframeIntradayAdvisor(
            gestion_riesgo_activa=False,
            objetivo_r_calibracion=2.5,
            sl_cfg_calibracion={
                "metodo_sl": "Porcentaje fijo del precio",
                "sl_pct_fijo": 1.5,
                "delta_sl_valor": 0.0,
                "tipo_delta_sl": "%",
            },
        )
        r1_custom, rplus_custom = adv_off_custom._calcular_1r_y_objetivo_espacio(
            precio=100.0, atr=0.5, direccion="COMPRA",
            df_marco=None, orb_high=None, orb_low=None,
        )
        self.assertAlmostEqual(r1_custom, 1.5, places=4)
        self.assertAlmostEqual(rplus_custom, 2.5, places=4)


if __name__ == "__main__":
    unittest.main(verbosity=2)
