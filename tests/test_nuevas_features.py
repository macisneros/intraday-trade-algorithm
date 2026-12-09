from datetime import date, datetime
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

from advisor.calibracion_probabilidad import (
    CalibradorProbabilidad,
    intervalo_wilson,
    regresion_isotonica_pava,
)
from positions_manager import PositionManager, TZ_NY
from scanner import IntradayScanner
from signal_history import SignalHistoryManager
from ui.charts_view import IntradayChartsView
from ui.presets_manager import PresetManager
from ui.state_manager import IntradayStateManager
from ui.tab_escaner_velas_view import TabEscanerVelasView


class TestNuevasFeatures(unittest.TestCase):
    def test_limite_perdida_diaria_pct_usd_flotante_y_racha_con_parciales(self):
        hoy = date(2026, 12, 4)
        cerradas = [
            # Dos cierres parciales perdedores de la MISMA posición -> cuentan como 1 pérdida en racha
            {
                "id": "p_1a",
                "posicion_origen_id": "orig_1",
                "salida_ts": "2026-12-04T10:10:00-05:00",
                "pnl_usd_realizado": -100.0,
            },
            {
                "id": "p_1b",
                "posicion_origen_id": "orig_1",
                "salida_ts": "2026-12-04T10:20:00-05:00",
                "pnl_usd_realizado": -150.0,
            },
            # Segunda operación perdedora del día
            {
                "id": "p_2",
                "salida_ts": "2026-12-04T11:00:00-05:00",
                "pnl_usd_realizado": -170.0,
            },
            # Operación de ayer (no debe contar)
            {
                "id": "p_ayer",
                "salida_ts": "2026-12-03T15:00:00-05:00",
                "pnl_usd_realizado": -900.0,
            },
        ]
        # Total realizado hoy = -420. Tope 2% de 25,000 = $500 -> 84% consumido (alerta preventiva)
        ev_prev = PositionManager.evaluar_limite_perdida_diaria(
            evaluaciones_abiertas=[],
            posiciones_cerradas=cerradas,
            capital_cuenta=25000.0,
            activo=True,
            tipo_limite="%",
            valor_limite=2.0,
            max_perdidas_seguidas=3,
            incluir_flotante=True,
            fecha_ref=hoy,
        )
        self.assertFalse(ev_prev["alcanzado"])
        self.assertTrue(ev_prev["alerta_preventiva"])
        self.assertAlmostEqual(ev_prev["perdida_hoy_usd"], 420.0, places=2)
        self.assertAlmostEqual(ev_prev["restante_usd"], 80.0, places=2)
        self.assertEqual(ev_prev["perdidas_seguidas_hoy"], 2)

        # Con flotante de -$90 -> pérdida efectiva $510 >= $500 -> alcanzado!
        ev_flot = PositionManager.evaluar_limite_perdida_diaria(
            evaluaciones_abiertas=[{"pnl_usd": -90.0}],
            posiciones_cerradas=cerradas,
            capital_cuenta=25000.0,
            activo=True,
            tipo_limite="%",
            valor_limite=2.0,
            max_perdidas_seguidas=3,
            incluir_flotante=True,
            fecha_ref=hoy,
        )
        self.assertTrue(ev_flot["alcanzado"])
        self.assertAlmostEqual(ev_flot["perdida_hoy_usd"], 510.0, places=2)

        # Sin incluir flotante, no alcanza $500; pero con max_perdidas_seguidas=2 sí dispara racha
        ev_racha = PositionManager.evaluar_limite_perdida_diaria(
            evaluaciones_abiertas=[{"pnl_usd": -90.0}],
            posiciones_cerradas=cerradas,
            capital_cuenta=25000.0,
            activo=True,
            tipo_limite="$",
            valor_limite=600.0,
            max_perdidas_seguidas=2,
            incluir_flotante=False,
            fecha_ref=hoy,
        )
        self.assertTrue(ev_racha["alcanzado"])
        self.assertTrue(any("racha" in m.lower() for m in ev_racha["motivos"]))

        # Una ganadora más reciente reinicia la racha a 0
        cerradas_con_win = cerradas + [
            {
                "id": "p_3",
                "salida_ts": "2026-12-04T11:30:00-05:00",
                "pnl_usd_realizado": 50.0,
            }
        ]
        ev_reset = PositionManager.evaluar_limite_perdida_diaria(
            evaluaciones_abiertas=[],
            posiciones_cerradas=cerradas_con_win,
            capital_cuenta=25000.0,
            activo=True,
            tipo_limite="$",
            valor_limite=600.0,
            max_perdidas_seguidas=2,
            incluir_flotante=False,
            fecha_ref=hoy,
        )
        self.assertFalse(ev_reset["alcanzado"])
        self.assertEqual(ev_reset["perdidas_seguidas_hoy"], 0)

    def test_persistencia_limite_diario_csv_y_chunckie(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {
                "TRADING_CONFIG_CSV": os.path.join(tmp, "cfg.csv"),
                "TRADING_PRESETS_JSON": os.path.join(tmp, "presets.json"),
            }
            with patch.dict(os.environ, env):
                params = IntradayStateManager._valores_por_defecto()
                params["limite_perdida_diaria_activo"] = True
                params["limite_perdida_diaria_tipo"] = "$"
                params["limite_perdida_diaria_valor"] = 350.0
                params["limite_perdidas_seguidas"] = 3
                params["limite_perdida_incluir_flotante"] = False
                IntradayStateManager.guardar_configuracion(params)
                cargado = IntradayStateManager.cargar_configuracion()
                self.assertTrue(cargado["limite_perdida_diaria_activo"])
                self.assertEqual(cargado["limite_perdida_diaria_tipo"], "$")
                self.assertAlmostEqual(cargado["limite_perdida_diaria_valor"], 350.0, places=2)
                self.assertEqual(cargado["limite_perdidas_seguidas"], 3)
                self.assertFalse(cargado["limite_perdida_incluir_flotante"])

                datos_sec = PresetManager.extraer_datos_secciones(params, ["riesgo"])
                self.assertTrue(datos_sec["limite_perdida_diaria_activo"])
                self.assertEqual(datos_sec["limite_perdidas_seguidas"], 3)

                # También valida persistencia de configuración Pre-Market en CSV y Chunckie
                params["premarket_universo_modo"] = "Solo favoritos"
                params["premarket_tickers_extra"] = "ARM, IONQ"
                params["premarket_filtro_dir"] = "Gap Up (+)"
                params["premarket_filtro_gap_min"] = 1.75
                params["premarket_filtro_vol_min"] = 50_000
                params["premarket_solo_recomendados"] = True
                IntradayStateManager.guardar_configuracion(params)
                cargado_pm = IntradayStateManager.cargar_configuracion()
                self.assertEqual(cargado_pm["premarket_universo_modo"], "Solo favoritos")
                self.assertEqual(cargado_pm["premarket_tickers_extra"], "ARM, IONQ")
                self.assertEqual(cargado_pm["premarket_filtro_dir"], "Gap Up (+)")
                self.assertAlmostEqual(cargado_pm["premarket_filtro_gap_min"], 1.75, places=2)
                self.assertEqual(cargado_pm["premarket_filtro_vol_min"], 50_000)
                self.assertTrue(cargado_pm["premarket_solo_recomendados"])

                datos_pm = PresetManager.extraer_datos_secciones(params, ["premarket"])
                PresetManager.guardar_preset("PreMarket Favs", ["premarket"], datos_pm)
                parche_pm, secs_pm, _ = PresetManager.componer_presets(["PreMarket Favs"])
                self.assertEqual(secs_pm, ["premarket"])
                self.assertEqual(parche_pm["premarket_universo_modo"], "Solo favoritos")
                self.assertEqual(parche_pm["premarket_tickers_extra"], "ARM, IONQ")
                self.assertTrue(parche_pm["premarket_solo_recomendados"])

    def test_escaner_premarket_gappers_gap_up_down_y_ruptura_ayer(self):
        idx_pre = pd.date_range("2026-12-04 07:00", periods=6, freq="5min", tz=TZ_NY)
        idx_1d = pd.date_range("2026-12-01", periods=3, freq="1D", tz=TZ_NY)

        # NVDA: Cierre ayer $140, Máx ayer $142 -> Pre-Market $145.60 (+4.0%, sobre Máx. ayer)
        df_nvda_5m = pd.DataFrame(
            {
                "Open": [143.0, 143.5, 144.0, 144.5, 145.0, 145.2],
                "High": [143.6, 144.1, 144.8, 145.1, 145.5, 146.0],
                "Low": [142.8, 143.2, 143.8, 144.2, 144.8, 145.0],
                "Close": [143.5, 144.0, 144.5, 145.0, 145.2, 145.6],
                "Volume": [100_000, 120_000, 150_000, 130_000, 200_000, 300_000],
            },
            index=idx_pre,
        )
        df_nvda_5m["Fecha"] = df_nvda_5m.index.date
        df_nvda_1d = pd.DataFrame(
            {
                "Open": [136.0, 138.0, 139.0],
                "High": [139.0, 141.0, 142.0],
                "Low": [135.0, 137.0, 138.5],
                "Close": [138.0, 139.5, 140.0],
                "Volume": [10_000_000, 10_000_000, 10_000_000],
            },
            index=idx_1d,
        )
        df_nvda_1d["Fecha"] = df_nvda_1d.index.date

        # AAPL: Cierre ayer $200, Mín ayer $198 -> Pre-Market $196.00 (-2.0%, bajo Mín. ayer)
        df_aapl_5m = pd.DataFrame(
            {
                "Open": [198.0, 197.5, 197.0, 196.8, 196.4, 196.2],
                "High": [198.2, 197.8, 197.2, 197.0, 196.6, 196.4],
                "Low": [197.4, 197.0, 196.5, 196.2, 196.0, 195.8],
                "Close": [197.5, 197.0, 196.8, 196.4, 196.2, 196.0],
                "Volume": [0, 0, 0, 0, 0, 0],  # Yahoo a veces entrega volumen 0 en pre-market
            },
            index=idx_pre,
        )
        df_aapl_5m["Fecha"] = df_aapl_5m.index.date
        df_aapl_1d = pd.DataFrame(
            {
                "Open": [201.0, 200.5, 201.0],
                "High": [202.0, 201.5, 202.0],
                "Low": [199.0, 198.5, 198.0],
                "Close": [200.5, 200.2, 200.0],
                "Volume": [5_000_000, 5_000_000, 5_000_000],
            },
            index=idx_1d,
        )
        df_aapl_1d["Fecha"] = df_aapl_1d.index.date

        df_scan = IntradayScanner.generar_escaner_premarket(
            {
                "NVDA": {"5m": df_nvda_5m, "1D": df_nvda_1d},
                "AAPL": {"5m": df_aapl_5m, "1D": df_aapl_1d},
            }
        )
        self.assertEqual(len(df_scan), 2)
        self.assertEqual(df_scan.iloc[0]["Ticker"], "NVDA")
        self.assertAlmostEqual(float(df_scan.iloc[0]["Gap_%"]), 4.0, places=2)
        self.assertEqual(int(df_scan.iloc[0]["Vol_Pre"]), 1_000_000)
        self.assertAlmostEqual(float(df_scan.iloc[0]["Vol_Pre_%_1D"]), 10.0, places=1)
        self.assertIn("Sobre Máx. ayer", str(df_scan.iloc[0]["Cercania_Ayer"]))
        self.assertEqual(df_scan.iloc[0]["Lectura_Pre"], "🔥 Sigue subiendo ↑ (rompió Máx. ayer)")

        self.assertEqual(df_scan.iloc[1]["Ticker"], "AAPL")
        self.assertAlmostEqual(float(df_scan.iloc[1]["Gap_%"]), -2.0, places=2)
        self.assertIn("Bajo Mín. ayer", str(df_scan.iloc[1]["Cercania_Ayer"]))
        self.assertEqual(df_scan.iloc[1]["Lectura_Pre"], "🔥 Sigue bajando ↓ (rompió Mín. ayer)")

        # También valida la firma real de cargar_datos_premarket_cacheado (periodo/intervalo/unico)
        from market_data import YFinanceMultiTimeframeHandler
        from ui.market_service import cargar_datos_premarket_cacheado

        def _fake_lote(tickers_req, periodo, intervalo, usar_prepost=False, usar_threads=True):
            self.assertIn(periodo, ("5d", "1mo"))
            self.assertIn(intervalo, ("5m", "1d"))
            return df_nvda_5m.drop(columns=["Fecha"]) if intervalo == "5m" else df_nvda_1d.drop(columns=["Fecha"])

        with patch.object(YFinanceMultiTimeframeHandler, "_descargar_lote_yf", side_effect=_fake_lote):
            res_cache = cargar_datos_premarket_cacheado(("NVDA",), nonce=777)
            self.assertIn("NVDA", res_cache)
            self.assertFalse(res_cache["NVDA"]["5m"].empty)
            self.assertFalse(res_cache["NVDA"]["1D"].empty)

        # Modo Replay: corte_ts recorta velas pre-market estrictamente <= corte_ts (sin lookahead)
        idx_pre_ayer = pd.date_range("2026-12-03 07:00", periods=3, freq="5min", tz=TZ_NY)
        df_nvda_ayer = pd.DataFrame(
            {
                "Open": [140.0, 140.2, 140.5],
                "High": [140.3, 140.6, 140.8],
                "Low": [139.8, 140.0, 140.3],
                "Close": [140.2, 140.5, 140.7],
                "Volume": [10_000, 15_000, 20_000],
            },
            index=idx_pre_ayer,
        )
        df_nvda_ayer["Fecha"] = df_nvda_ayer.index.date
        df_nvda_2d = pd.concat([df_nvda_ayer, df_nvda_5m])

        # Corte a las 07:10 del 2026-12-04 -> solo 3 velas (07:00, 07:05, 07:10): Close=$144.5, Vol=370_000
        df_rep_mid = IntradayScanner.generar_escaner_premarket(
            {"NVDA": {"5m": df_nvda_2d, "1D": df_nvda_1d}},
            corte_ts="2026-12-04T07:10:00-05:00",
        )
        self.assertEqual(len(df_rep_mid), 1)
        self.assertEqual(df_rep_mid.iloc[0]["Sesion"], "2026-12-04")
        self.assertEqual(df_rep_mid.iloc[0]["Hora_Pre"], "07:10 NY")
        self.assertAlmostEqual(float(df_rep_mid.iloc[0]["Precio_Pre"]), 144.5, places=2)
        self.assertEqual(int(df_rep_mid.iloc[0]["Vol_Pre"]), 370_000)

        # Corte al día anterior 2026-12-03 11:00 NY -> usa sesión 2026-12-03 y cierre del 2026-12-02 ($139.5)
        df_rep_ayer = IntradayScanner.generar_escaner_premarket(
            {"NVDA": {"5m": df_nvda_2d, "1D": df_nvda_1d}},
            corte_ts="2026-12-03T11:00:00-05:00",
        )
        self.assertEqual(len(df_rep_ayer), 1)
        self.assertEqual(df_rep_ayer.iloc[0]["Sesion"], "2026-12-03")
        self.assertAlmostEqual(float(df_rep_ayer.iloc[0]["Cierre_Ayer"]), 139.5, places=2)
        self.assertAlmostEqual(float(df_rep_ayer.iloc[0]["Precio_Pre"]), 140.7, places=2)

    def test_clasificar_lectura_premarket_todas_las_etiquetas(self):
        # 1) Continuación alcista y bajista
        l_up = IntradayScanner.clasificar_lectura_premarket(
            gap_pct=3.2, pos_rango_pre=82.0, en_ruptura=True, dist_nivel_pct=1.4
        )
        self.assertEqual(l_up, "🔥 Sigue subiendo ↑ (rompió Máx. ayer)")
        self.assertTrue(IntradayScanner.es_lectura_pre_recomendada(l_up))

        l_dn = IntradayScanner.clasificar_lectura_premarket(
            gap_pct=-6.5, pos_rango_pre=8.0, en_ruptura=True, dist_nivel_pct=3.73
        )
        self.assertEqual(l_dn, "🔥 Sigue bajando ↓ (rompió Mín. ayer)")
        self.assertTrue(IntradayScanner.es_lectura_pre_recomendada(l_dn))

        # 2) Nivel clave (sin romper aún y a <= 0.5% de Máx./Mín. ayer, como AMD -5.14%, 0.11%)
        l_lvl = IntradayScanner.clasificar_lectura_premarket(
            gap_pct=-5.14, pos_rango_pre=24.0, en_ruptura=False, dist_nivel_pct=-0.11
        )
        self.assertEqual(l_lvl, "🎯 Nivel clave")
        self.assertTrue(IntradayScanner.es_lectura_pre_recomendada(l_lvl))

        # 3) Posible Gap-Fill (como MSFT -1.89%, Rango Pre 74%)
        l_fill_dn = IntradayScanner.clasificar_lectura_premarket(
            gap_pct=-1.89, pos_rango_pre=74.0, en_ruptura=True, dist_nivel_pct=1.55
        )
        self.assertEqual(l_fill_dn, "🔄 Posible Gap-Fill")
        self.assertTrue(IntradayScanner.es_lectura_pre_recomendada(l_fill_dn))

        l_fill_up = IntradayScanner.clasificar_lectura_premarket(
            gap_pct=2.5, pos_rango_pre=28.0, en_ruptura=True, dist_nivel_pct=0.8
        )
        self.assertEqual(l_fill_up, "🔄 Posible Gap-Fill")

        # 4) Muy extendido (|Gap %| >= 8%)
        l_ext = IntradayScanner.clasificar_lectura_premarket(
            gap_pct=9.4, pos_rango_pre=95.0, en_ruptura=True, dist_nivel_pct=7.0
        )
        self.assertEqual(l_ext, "⚠️ Muy extendido")
        self.assertFalse(IntradayScanner.es_lectura_pre_recomendada(l_ext))

        # 5) Observar: gap intermedio o gap pequeño con volumen inusual >= 3% del 1D
        l_obs_mid = IntradayScanner.clasificar_lectura_premarket(
            gap_pct=-4.90, pos_rango_pre=47.0, en_ruptura=True, dist_nivel_pct=2.84
        )
        self.assertEqual(l_obs_mid, "👀 Observar")
        self.assertFalse(IntradayScanner.es_lectura_pre_recomendada(l_obs_mid))

        l_obs_vol = IntradayScanner.clasificar_lectura_premarket(
            gap_pct=0.45,
            pos_rango_pre=55.0,
            en_ruptura=False,
            dist_nivel_pct=-1.2,
            vol_pre_pct_1d=4.5,
        )
        self.assertEqual(l_obs_vol, "👀 Observar")

        # 6) Ruido
        l_ruido = IntradayScanner.clasificar_lectura_premarket(
            gap_pct=0.30,
            pos_rango_pre=50.0,
            en_ruptura=False,
            dist_nivel_pct=-1.5,
            vol_pre_pct_1d=0.4,
        )
        self.assertEqual(l_ruido, "⚪ Ruido")
        self.assertFalse(IntradayScanner.es_lectura_pre_recomendada(l_ruido))

        # Estilos de color devuelven CSS no vacío para cada etiqueta
        for etq in (l_up, l_dn, l_lvl, l_fill_dn, l_ext, l_obs_mid, l_ruido):
            self.assertTrue(bool(TabEscanerVelasView._estilo_lectura_pre(etq)))

    def test_resultado_1r_congelado_y_probabilidad_calibrada_isotonica(self):
        idx = pd.date_range("2026-12-04 10:00", periods=4, freq="5min", tz=TZ_NY)
        # COMPRA en $100, r_unit=$2 -> +1R=$102, -1R=$98
        df_win = pd.DataFrame(
            {"High": [101.0, 102.5, 103.0, 97.0], "Low": [99.0, 100.5, 101.0, 96.5]},
            index=idx,
        )
        r_win = SignalHistoryManager.evaluar_resultado_1r_en_velas("COMPRA", 100.0, 2.0, df_win)
        self.assertTrue(r_win["resuelta"])
        self.assertEqual(r_win["exito_1r"], 1)

        # -1R tocado antes que +1R -> exito_1r=0 aunque después suba a $105
        df_loss = pd.DataFrame(
            {"High": [100.5, 105.0], "Low": [97.8, 100.0]},
            index=idx[:2],
        )
        r_loss = SignalHistoryManager.evaluar_resultado_1r_en_velas("COMPRA", 100.0, 2.0, df_loss)
        self.assertTrue(r_loss["resuelta"])
        self.assertEqual(r_loss["exito_1r"], 0)

        # Misma vela toca +1R y -1R -> conservador = 0
        df_tie = pd.DataFrame({"High": [103.0], "Low": [97.0]}, index=idx[:1])
        r_tie = SignalHistoryManager.evaluar_resultado_1r_en_velas("COMPRA", 100.0, 2.0, df_tie)
        self.assertTrue(r_tie["resuelta"])
        self.assertEqual(r_tie["exito_1r"], 0)

        # Congelamiento en CSV persiste aunque luego no haya velas en datos_mtf
        with tempfile.TemporaryDirectory() as tmp:
            sig_csv = os.path.join(tmp, "senales.csv")
            with patch.dict(os.environ, {"TRADING_SIGNALS_CSV": sig_csv}):
                df_h = pd.DataFrame(
                    [
                        {
                            "id": "sig_1",
                            "fecha_ny": "2026-12-04",
                            "hora_ny": "10:00",
                            "vela_ts": "2026-12-04T10:00:00-05:00",
                            "ticker": "NVDA",
                            "marco": "5m",
                            "veredicto": "COMPRA",
                            "precio_senal": 100.0,
                            "confluencia": 6.8,
                            "setup": "PULLBACK",
                            "regimen": "TENDENCIA",
                            "espacio": "Libre",
                            "rvol": 1.8,
                            "atr_senal": 1.3333,
                            "sl_senal": 98.0,
                            "tp_senal": 104.0,
                        }
                    ]
                )
                SignalHistoryManager.guardar_historial(df_h)
                df_full = df_win.copy()
                df_full["Open"] = 100.0
                df_full["Close"] = [100.5, 102.2, 102.8, 97.0]
                ev1 = SignalHistoryManager.evaluar_historial_con_datos(
                    SignalHistoryManager.cargar_historial(),
                    {"NVDA": {"5m": df_full}},
                    persistir_resueltas=True,
                )
                self.assertEqual(ev1.iloc[0]["exito_1r"], "1")
                self.assertTrue(bool(ev1.iloc[0]["evaluada_definitiva"]))

                # Sin velas futuras -> mantiene el resultado congelado
                ev2 = SignalHistoryManager.evaluar_historial_con_datos(
                    SignalHistoryManager.cargar_historial(),
                    {},
                )
                self.assertEqual(ev2.iloc[0]["exito_1r"], "1")
                self.assertTrue(bool(ev2.iloc[0]["evaluada_definitiva"]))

        # PAVA monotonía y Wilson CI
        iso = regresion_isotonica_pava([0.40, 0.60, 0.50, 0.80], [10, 10, 10, 10])
        self.assertTrue(all(iso[i] <= iso[i + 1] + 1e-9 for i in range(len(iso) - 1)))
        lo_w, hi_w = intervalo_wilson(15, 25)
        self.assertLess(lo_w, 60.0)
        self.assertGreater(hi_w, 60.0)

        # Calibrador con muestra insuficiente (<20) -> n/d
        df_peq = pd.DataFrame(
            {"marco": ["5m"] * 5, "confluencia": [5.0, 6.0, 7.0, 8.0, 9.0], "exito_1r": [0, 1, 1, 0, 1]}
        )
        m_peq = CalibradorProbabilidad.entrenar_desde_df(df_peq, marco="5m")
        self.assertFalse(m_peq["suficiente"])
        pred_peq = CalibradorProbabilidad.predecir_probabilidad(m_peq, 7.0)
        self.assertIsNone(pred_peq["prob_pct"])
        self.assertIn("n/d", pred_peq["etiqueta"])

        # Calibrador con muestra suficiente (60 señales) -> curva monótona + gráfico + fila resumen
        filas_cal = []
        for s_val, p_win in ((4.8, 0.35), (6.0, 0.55), (7.2, 0.70), (8.8, 0.85)):
            for idx_k in range(15):
                filas_cal.append(
                    {
                        "marco": "5m",
                        "confluencia": s_val if idx_k % 2 == 0 else -s_val,
                        "exito_1r": 1 if (idx_k / 15.0) < p_win else 0,
                        "ajustes_avanzados": "Estándar",
                    }
                )
        m_ok = CalibradorProbabilidad.entrenar_desde_df(pd.DataFrame(filas_cal), marco="5m")
        self.assertTrue(m_ok["suficiente"])
        self.assertEqual(m_ok["n_total"], 60)
        p_bajo = CalibradorProbabilidad.predecir_probabilidad(m_ok, 4.8)
        p_alto = CalibradorProbabilidad.predecir_probabilidad(m_ok, 8.8)
        self.assertGreater(p_alto["prob_pct"], p_bajo["prob_pct"])
        self.assertIn("%", p_alto["etiqueta"])

        fig_cal = IntradayChartsView.graficar_curva_calibracion(m_ok)
        self.assertIsNotNone(fig_cal)
        self.assertEqual(len(fig_cal.data), 3)

        df_est_ex = pd.DataFrame(
            [
                {
                    "Ticker": "AAPL",
                    "Regimen": "TENDENCIA",
                    "Setup": "PULLBACK",
                    "Ext_ATR": 0.8,
                    "Espacio": "Libre",
                    "Impulso": "Firme",
                    "RVOL": 1.9,
                    "ATR": 1.1,
                    "Score_Total": 7.2,
                    "Veredicto": "COMPRA",
                }
            ]
        )
        fila_res = TabEscanerVelasView.construir_fila_resumen_grafico(
            df_est_ex, "AAPL", modelo_calibracion=m_ok
        )
        self.assertIn("Prob_1R", fila_res.columns)
        self.assertEqual(
            list(fila_res.columns[-3:]), ["Confluencia", "Prob_1R", "Veredicto"]
        )

    def test_flujo_ui_limite_diario_premarket_y_calibracion(self):
        from streamlit.testing.v1 import AppTest
        import ui.market_service as ms
        import ui.tab_escaner_velas_view as tev
        from tests.test_posiciones import _crear_pool_sintetico_con_rebote_sl

        viernes_ny = datetime(2026, 12, 4, 15, 0, tzinfo=TZ_NY)
        pool = _crear_pool_sintetico_con_rebote_sl()

        def fake_intra(tickers_tuple, **kw):
            return (
                {
                    t: {k: v for k, v in pool[t].items() if k in ("5m", "15m", "1h", "4h")}
                    for t in tickers_tuple
                    if t in pool
                },
                1700000000.0,
            )

        def fake_diario(tickers_tuple, **kw):
            return (
                {
                    t: {k: v for k, v in pool[t].items() if k in ("1D", "1W")}
                    for t in tickers_tuple
                    if t in pool
                },
                1700000000.0,
            )

        idx_pre = pd.date_range("2026-12-04 07:30", periods=4, freq="5min", tz=TZ_NY)
        idx_1d = pd.date_range("2026-12-01", periods=3, freq="1D", tz=TZ_NY)
        df_pltr_5m = pd.DataFrame(
            {
                "Open": [52.0, 52.5, 53.0, 53.2],
                "High": [52.6, 53.1, 53.4, 53.8],
                "Low": [51.9, 52.4, 52.8, 53.0],
                "Close": [52.5, 53.0, 53.2, 53.5],
                "Volume": [50_000, 60_000, 70_000, 80_000],
            },
            index=idx_pre,
        )
        df_pltr_5m["Fecha"] = df_pltr_5m.index.date
        df_pltr_1d = pd.DataFrame(
            {
                "Open": [49.0, 49.5, 50.0],
                "High": [50.0, 50.5, 51.0],
                "Low": [48.5, 49.0, 49.5],
                "Close": [49.5, 50.0, 50.0],
                "Volume": [2_000_000, 2_000_000, 2_000_000],
            },
            index=idx_1d,
        )
        df_pltr_1d["Fecha"] = df_pltr_1d.index.date

        with tempfile.TemporaryDirectory() as tmp:
            env = {
                "TRADING_CONFIG_CSV": os.path.join(tmp, "cfg.csv"),
                "TRADING_PRESETS_JSON": os.path.join(tmp, "presets.json"),
                "TRADING_POSITIONS_JSON": os.path.join(tmp, "positions.json"),
                "TRADING_SIGNALS_CSV": os.path.join(tmp, "signals.csv"),
            }
            with patch.dict(os.environ, env), patch.object(
                ms, "cargar_intradia_cacheado", side_effect=fake_intra
            ), patch.object(
                ms, "cargar_diario_semanal_cacheado", side_effect=fake_diario
            ), patch.object(
                tev,
                "cargar_datos_premarket_cacheado",
                return_value={"PLTR": {"5m": df_pltr_5m, "1D": df_pltr_1d}},
            ) as mock_premarket, patch.object(
                PositionManager, "ahora_ny", return_value=viernes_ny
            ):
                # Sembrar pérdida realizada hoy de -$600 (supera tope 2% = $500)
                p_loss = PositionManager.abrir_posicion(
                    ticker="AAPL",
                    direccion="LONG",
                    precio_entrada=200.0,
                    cantidad=30.0,
                    sl=180.0,
                    entrada_ts="2026-12-04T09:40:00-05:00",
                    ignorar_limites_riesgo=True,
                )
                PositionManager.cerrar_posicion(
                    p_loss["id"],
                    precio_salida=180.0,
                    motivo_cierre="SL",
                    salida_ts="2026-12-04T10:30:00-05:00",
                )

                at = AppTest.from_file(
                    os.path.join(ROOT_DIR, "ui", "app.py"), default_timeout=25
                )
                at.run()
                self.assertEqual(len(at.exception), 0)

                # 1) Activar Límite de Pérdida Diaria (2% = $500) -> aparece banner y bloquea manual
                at.sidebar.checkbox(key="chk_limite_perdida_diaria").set_value(True).run()
                self.assertEqual(len(at.exception), 0)
                self.assertTrue(
                    any("Límite de pérdida diaria alcanzado" in str(e.value) for e in at.error),
                    "Debe mostrar el banner global de límite diario alcanzado.",
                )
                at.session_state["exp_pos_registrar_nueva"] = True
                at.run()
                at.radio(key="pos_modo_alta_radio").set_value(
                    "Entrada manual (ticker y fecha/hora)"
                ).run()
                at.text_input(key="pos_man_ticker").set_value("NVDA").run()
                self.assertTrue(at.button(key="btn_abrir_pos_manual").disabled)
                self.assertTrue(
                    any(c.key == "pos_man_forzar_limite_diario" for c in at.checkbox),
                    "Debe exigir casilla de confirmación al superar el límite diario.",
                )

                # 2) Escáner Pre-Market -> detecta PLTR (+7%, 🔥 Sigue subiendo), filtra recomendados y lo envía al Radar
                at.button(key="btn_escanear_premarket").click().run()
                self.assertEqual(len(at.exception), 0)
                df_pre_ss = at.session_state["_premarket_scan_df"]
                self.assertIn("Lectura_Pre", df_pre_ss.columns)
                self.assertEqual(df_pre_ss.iloc[0]["Lectura_Pre"], "🔥 Sigue subiendo ↑ (rompió Máx. ayer)")
                at.checkbox(key="premarket_solo_recomendados").set_value(True).run()
                self.assertEqual(len(at.exception), 0)
                self.assertEqual(
                    list(at.multiselect(key="premarket_enviar_radar_sel").value),
                    [],
                    "El multiselect 'Enviar gappers al Radar' debe iniciar vacío.",
                )
                self.assertTrue(at.button(key="btn_premarket_enviar_radar").disabled)
                at.multiselect(key="premarket_enviar_radar_sel").select("PLTR").run()
                at.button(key="btn_premarket_enviar_radar").click().run()
                self.assertEqual(len(at.exception), 0)
                self.assertIn("PLTR", at.session_state["tickers_intradia"])

                # 2b) Opción "Solo favoritos": sin favoritos avisa y limpia resultado previo; con favoritos escanea solo esos tickers
                calls_antes = mock_premarket.call_count
                at.selectbox(key="premarket_universo_modo").set_value("Solo favoritos").run()
                at.button(key="btn_escanear_premarket").click().run()
                self.assertEqual(len(at.exception), 0)
                self.assertEqual(mock_premarket.call_count, calls_antes)
                self.assertNotIn("_premarket_scan_df", at.session_state)
                self.assertTrue(
                    any("favoritos marcados" in str(w.value).lower() for w in at.warning)
                )

                at.multiselect(key="multiselect_favoritos_ejecucion").select("NVDA").run()
                at.button(key="btn_escanear_premarket").click().run()
                self.assertEqual(len(at.exception), 0)
                self.assertEqual(mock_premarket.call_count, calls_antes + 1)
                self.assertEqual(mock_premarket.call_args.args[0], ("NVDA",))

                # 2c) Validación de tickers adicionales (dentro de st.form con enter_to_submit=False):
                # rechaza inexistente (FKAJHSF) y acepta válido (ARM) al pulsar Escanear
                with patch.object(
                    ms.MarketDataService,
                    "validar_ticker",
                    side_effect=lambda tk: (tk != "FKAJHSF", "ok" if tk != "FKAJHSF" else "sin datos recientes"),
                ):
                    at.text_input(key="premarket_tickers_extra").set_value("fkajhsf, arm")
                    at.button(key="btn_escanear_premarket").click().run()
                    self.assertEqual(len(at.exception), 0)
                    self.assertEqual(mock_premarket.call_args.args[0], ("NVDA", "ARM"))
                    self.assertTrue(
                        any("FKAJHSF" in str(w.value) for w in at.warning),
                        "Debe advertir cuando un ticker adicional no existe.",
                    )

                    # Al cambiar de universo con un escaneo activo (incluso con ticker inválido),
                    # debe re-escanear automáticamente el nuevo universo y no quedarse en el anterior
                    at.selectbox(key="premarket_universo_modo").set_value("Solo Radar actual").run()
                    self.assertEqual(len(at.exception), 0)
                    self.assertEqual(
                        at.session_state["_premarket_scan_universo"], "Solo Radar actual"
                    )
                    self.assertIn("AAPL", mock_premarket.call_args.args[0])
                    self.assertIn("ARM", mock_premarket.call_args.args[0])
                    self.assertNotIn("FKAJHSF", mock_premarket.call_args.args[0])

                    at.selectbox(key="premarket_universo_modo").set_value(
                        "Radar + Líderes líquidos (~35)"
                    ).run()
                    self.assertEqual(len(at.exception), 0)
                    self.assertEqual(
                        at.session_state["_premarket_scan_universo"],
                        "Radar + Líderes líquidos (~35)",
                    )
                    self.assertGreater(len(mock_premarket.call_args.args[0]), 20)
                    # ARM ya pertenece al universo por defecto -> debe avisar que ya está incluido
                    self.assertTrue(
                        any("ARM" in str(i.value) and "ya incluido" in str(i.value) for i in at.info),
                        "Debe avisar cuando un ticker adicional ya está incluido en el universo seleccionado.",
                    )

                    # Volver a Solo favoritos para probar guardado en Chunckie
                    at.selectbox(key="premarket_universo_modo").set_value("Solo favoritos").run()
                    self.assertEqual(len(at.exception), 0)

                # 2d) Guardar configuración Pre-Market en Chunckie y reaplicarlo tras cambiar filtros
                with patch.object(
                    ms.MarketDataService, "validar_ticker", return_value=(True, "ok")
                ):
                    at.text_input(key="premarket_tickers_extra").set_value("ARM")
                    at.button(key="btn_escanear_premarket").click().run()
                at.selectbox(key="premarket_filtro_dir").set_value("Gap Up (+)").run()
                at.number_input(key="premarket_filtro_gap_min").set_value(2.0).run()
                at.checkbox(key="premarket_solo_recomendados").set_value(True).run()

                at.sidebar.text_input(key="input_nombre_preset").set_value("Mi PreMarket").run()
                at.sidebar.multiselect(key="presets_secciones_multiselect").select("premarket").run()
                at.sidebar.button(key="btn_guardar_preset_parcial").click().run()
                self.assertEqual(len(at.exception), 0)

                # Cambiar valores manualmente y luego aplicar el Chunckie
                with patch.object(
                    ms.MarketDataService, "validar_ticker", return_value=(True, "ok")
                ):
                    at.selectbox(key="premarket_universo_modo").set_value("Solo Radar actual").run()
                    at.text_input(key="premarket_tickers_extra").set_value("")
                    at.button(key="btn_escanear_premarket").click().run()
                at.checkbox(key="premarket_solo_recomendados").set_value(False).run()

                at.sidebar.multiselect(key="presets_aplicar_multiselect").select("Mi PreMarket").run()
                at.sidebar.button(key="btn_aplicar_presets_parciales").click().run()
                self.assertEqual(len(at.exception), 0)
                self.assertEqual(at.session_state["premarket_universo_modo"], "Solo favoritos")
                self.assertEqual(at.session_state["premarket_tickers_extra"], "ARM")
                self.assertEqual(at.session_state["_mem_premarket_filtro_dir"], "Gap Up (+)")
                self.assertAlmostEqual(float(at.session_state["_mem_premarket_filtro_gap_min"]), 2.0, places=2)
                self.assertTrue(bool(at.session_state["_mem_premarket_solo_recomendados"]))

                # 3) Calibrar probabilidad con velas actuales -> corre sin errores
                at.button(key="btn_recalibrar_prob_velas").click().run()
                self.assertEqual(len(at.exception), 0)

                # 4) Expander Pre-Market persiste al refrescar página (vía query_params pm_open=1)
                exp_pm = next(e for e in at.expander if "Pre-Market" in str(e.label))
                ws_pm = at._tree.get_widget_states()
                for w in ws_pm.widgets:
                    if w.id == exp_pm.proto.id:
                        w.bool_value = True
                        break
                else:
                    w_pm = ws_pm.widgets.add()
                    w_pm.id = exp_pm.proto.id
                    w_pm.bool_value = True
                at._run(ws_pm, timeout=25)
                self.assertTrue(at.session_state["exp_premarket_gappers"])
                qp_raw = at.query_params.get("pm_open")
                qp_val = qp_raw[0] if isinstance(qp_raw, list) and qp_raw else qp_raw
                self.assertEqual(str(qp_val), "1")

                # Nueva sesión simulando F5 / Cmd+R con pm_open=1 -> expander abre automáticamente
                at_reload = AppTest.from_file(
                    os.path.join(ROOT_DIR, "ui", "app.py"), default_timeout=25
                )
                at_reload.query_params["pm_open"] = "1"
                at_reload.run()
                self.assertEqual(len(at_reload.exception), 0)
                self.assertTrue(at_reload.session_state["exp_premarket_gappers"])

    def test_notificaciones_navegador_sonido_sin_ntfy_y_deduplicacion(self):
        import streamlit as st
        from ui.browser_notifications import BrowserNotifier
        from ui.notifications_ntfy import NtfyNotifier

        self.assertEqual(BrowserNotifier.inferir_tono("Warren Strategy · NVDA", "COMPRA en NVDA"), "buy")
        self.assertEqual(BrowserNotifier.inferir_tono("Warren Strategy · NVDA", "VENTA en NVDA"), "sell")
        self.assertEqual(BrowserNotifier.inferir_tono("🚨 Posición NVDA · SL tocado", "cruzó SL"), "urgent")
        self.assertEqual(BrowserNotifier.inferir_tono("⚡ Alerta Precio · AAPL", "PRECIO OBJETIVO"), "price")
        self.assertEqual(BrowserNotifier.inferir_tono("⚠️ Desaceleración · NVDA", ""), "warning")

        with tempfile.TemporaryDirectory() as tmp:
            fake_ss: dict = {
                "alertas_precio_activas": [
                    {
                        "id": "al_1",
                        "ticker": "NVDA",
                        "condicion": ">=",
                        "precio_objetivo": 120.0,
                        "nivel": "",
                        "creada_en": "2026-12-04 10:00 NY",
                        "disparada_en": "",
                        "precio_disparo": None,
                    }
                ],
                "alertas_precio_disparadas": [],
            }
            with patch.object(st, "session_state", fake_ss):
                # Sin topic ntfy, pero con browser_senales y browser_alertas activos
                notif = NtfyNotifier(
                    tema="",
                    alertar_desaceleracion=True,
                    alertar_posiciones=True,
                    browser_senales=True,
                    browser_sonido_senales=True,
                    browser_alertas=True,
                    browser_sonido_alertas=True,
                    ruta_historial=os.path.join(tmp, "h_sig.json"),
                    ruta_historial_alertas=os.path.join(tmp, "h_al.json"),
                    ruta_historial_posiciones=os.path.join(tmp, "h_pos.json"),
                )
                self.assertFalse(notif.esta_configurado)
                self.assertTrue(notif.puede_entregar_senales)
                self.assertTrue(notif.puede_entregar_alertas)

                # 1) Alerta de precio se dispara al navegador sin requerir ntfy
                df_ind = pd.DataFrame([{"Ticker": "NVDA", "Precio": 121.5}])
                n_al = notif.procesar_alertas_precio(marco="5m", cuadro_ind=df_ind)
                self.assertEqual(n_al, 1)
                self.assertEqual(len(fake_ss["alertas_precio_disparadas"]), 1)

                # 2) Señal COMPRA en cuadro se encola al navegador y se deduplica en segunda pasada
                df_est = pd.DataFrame(
                    [{"Ticker": "NVDA", "Veredicto": "COMPRA", "Score_Total": 8.5, "RVOL": 1.8}]
                )
                n_s1 = notif.procesar_cuadro(df_est, marco="5m")
                n_s2 = notif.procesar_cuadro(df_est, marco="5m")
                self.assertEqual(n_s1, 1)
                self.assertEqual(n_s2, 0)

                # 3) Posición real toca SL -> encola tono urgente; posición ficticia se ignora
                evals_pos = [
                    {
                        "id": "p_real",
                        "ticker": "AAPL",
                        "direccion": "LONG",
                        "ficticia": False,
                        "precio_entrada": 200.0,
                        "precio_actual": 197.0,
                        "sl": 198.0,
                        "sl_tocado": True,
                        "sl_tocado_ts": "2026-12-04T11:00:00-05:00",
                        "sl_tocado_etq": "12-04 11:00",
                        "evento_critico": "SL_TOCADO",
                    },
                    {
                        "id": "p_fict",
                        "ticker": "TSLA",
                        "direccion": "LONG",
                        "ficticia": True,
                        "precio_entrada": 300.0,
                        "precio_actual": 290.0,
                        "sl": 295.0,
                        "sl_tocado": True,
                        "sl_tocado_ts": "2026-12-04T11:00:00-05:00",
                        "sl_tocado_etq": "12-04 11:00",
                        "evento_critico": "SL_TOCADO",
                    },
                ]
                n_p = notif.procesar_posiciones_abiertas(evals_pos, marco="5m")
                self.assertEqual(n_p, 1)

                cola = BrowserNotifier.obtener_cola_pendiente()
                self.assertEqual(len(cola), 3)
                tonos = [e["tone"] for e in cola]
                self.assertEqual(tonos, ["price", "buy", "urgent"])
                html = BrowserNotifier._construir_html_js(cola)
                self.assertIn("AudioContext", html)
                self.assertIn("Notification", html)

                # 4) Con topic ntfy configurado pero app móvil desactivada -> NO llama ntfy.enviar(), sí entrega a navegador
                fake_ss_movil = {
                    "alertas_precio_activas": [
                        {
                            "id": "al_2",
                            "ticker": "NVDA",
                            "condicion": ">=",
                            "precio_objetivo": 120.0,
                            "nivel": "",
                            "creada_en": "2026-12-04 10:00 NY",
                            "disparada_en": "",
                            "precio_disparo": None,
                        }
                    ],
                    "alertas_precio_disparadas": [],
                }
                with patch.object(st, "session_state", fake_ss_movil):
                    notif_solo_web = NtfyNotifier(
                        tema="mi-topic-privado",
                        ntfy_movil_senales=False,
                        ntfy_movil_alertas=False,
                        browser_senales=True,
                        browser_alertas=True,
                        ruta_historial=os.path.join(tmp, "h_sig2.json"),
                        ruta_historial_alertas=os.path.join(tmp, "h_al2.json"),
                        ruta_historial_posiciones=os.path.join(tmp, "h_pos2.json"),
                    )
                    self.assertTrue(notif_solo_web.esta_configurado)
                    self.assertFalse(notif_solo_web.ntfy_senales_activo)
                    self.assertFalse(notif_solo_web.ntfy_alertas_activo)
                    with patch.object(notif_solo_web, "enviar", return_value=True) as mock_env:
                        self.assertEqual(
                            notif_solo_web.procesar_alertas_precio(marco="5m", cuadro_ind=df_ind),
                            1,
                        )
                        self.assertEqual(
                            notif_solo_web.procesar_cuadro(df_est, marco="5m"),
                            1,
                        )
                        self.assertEqual(mock_env.call_count, 0)
                    self.assertEqual(len(BrowserNotifier.obtener_cola_pendiente()), 2)

    def test_flujo_ui_checkbox_replay_ficticias_persiste_y_notificaciones_navegador(self):
        from streamlit.testing.v1 import AppTest
        import ui.market_service as ms
        from tests.test_posiciones import _crear_pool_sintetico_con_rebote_sl

        pool = _crear_pool_sintetico_con_rebote_sl()

        def fake_intra(tickers_tuple, **kw):
            return (
                {
                    t: {k: v for k, v in pool[t].items() if k in ("5m", "15m", "1h", "4h")}
                    for t in tickers_tuple
                    if t in pool
                },
                1700000000.0,
            )

        def fake_diario(tickers_tuple, **kw):
            return (
                {
                    t: {k: v for k, v in pool[t].items() if k in ("1D", "1W")}
                    for t in tickers_tuple
                    if t in pool
                },
                1700000000.0,
            )

        with tempfile.TemporaryDirectory() as tmp:
            csv_path = os.path.join(tmp, "cfg.csv")
            presets_path = os.path.join(tmp, "presets.json")
            pos_path = os.path.join(tmp, "positions.json")
            with patch.dict(
                os.environ,
                {
                    "TRADING_CONFIG_CSV": csv_path,
                    "TRADING_PRESETS_JSON": presets_path,
                    "TRADING_POSITIONS_JSON": pos_path,
                },
            ), patch.object(ms, "cargar_intradia_cacheado", side_effect=fake_intra), patch.object(
                ms, "cargar_diario_semanal_cacheado", side_effect=fake_diario
            ), patch.object(ms, "_verificar_ticker_en_yf", return_value=True):
                at = AppTest.from_file(os.path.join(ROOT_DIR, "ui", "app.py"), default_timeout=25)
                at.run()
                self.assertEqual(len(at.exception), 0)

                # 1) Activar Replay -> marcar operaciones ficticias -> apagar Replay -> reactivar Replay -> sigue marcado!
                at.sidebar.toggle(key="toggle_modo_replay").set_value(True).run()
                at.sidebar.checkbox(key="chk_replay_operaciones_ficticias").set_value(True).run()
                self.assertTrue(at.sidebar.checkbox(key="chk_replay_operaciones_ficticias").value)

                at.sidebar.toggle(key="toggle_modo_replay").set_value(False).run()
                at.sidebar.toggle(key="toggle_modo_replay").set_value(True).run()
                self.assertEqual(len(at.exception), 0)
                self.assertTrue(
                    at.sidebar.checkbox(key="chk_replay_operaciones_ficticias").value,
                    "El checkbox de operaciones ficticias debe permanecer marcado al desactivar y reactivar Replay.",
                )

                # Desmarcarlo manualmente -> apagar y reactivar Replay -> debe seguir desmarcado
                at.sidebar.checkbox(key="chk_replay_operaciones_ficticias").set_value(False).run()
                at.sidebar.toggle(key="toggle_modo_replay").set_value(False).run()
                at.sidebar.toggle(key="toggle_modo_replay").set_value(True).run()
                self.assertFalse(at.sidebar.checkbox(key="chk_replay_operaciones_ficticias").value)

                # 2) Volver a Vivo y verificar checkboxes de app móvil y navegador en Notificaciones y Alertas (sin sub-checks de sonido ni botones de prueba)
                at.sidebar.toggle(key="toggle_modo_replay").set_value(False).run()
                self.assertTrue(at.sidebar.checkbox(key="ntfy_movil_senales").value)
                self.assertTrue(at.sidebar.checkbox(key="ntfy_movil_alertas").value)
                at.sidebar.checkbox(key="ntfy_movil_senales").set_value(False).run()
                at.sidebar.checkbox(key="browser_notif_senales").set_value(True).run()
                self.assertEqual(len(at.exception), 0)
                self.assertFalse(at.sidebar.checkbox(key="ntfy_movil_senales").value)
                self.assertFalse(
                    any(c.key in ("browser_sonido_senales", "browser_sonido_alertas") for c in at.sidebar.checkbox)
                )
                self.assertFalse(
                    any(b.key in ("btn_probar_browser_notif", "btn_probar_browser_alerta") for b in at.sidebar.button)
                )

                at.sidebar.checkbox(key="ntfy_movil_alertas").set_value(False).run()
                at.sidebar.checkbox(key="browser_notif_alertas").set_value(True).run()
                self.assertEqual(len(at.exception), 0)
                self.assertFalse(at.sidebar.checkbox(key="ntfy_movil_alertas").value)
                self.assertFalse(
                    any(c.key in ("browser_sonido_senales", "browser_sonido_alertas") for c in at.sidebar.checkbox)
                )

                # 3) Desactivar DESACELERANDO en Ajustes Avanzados -> deshabilita Alertar desaceleración SIN resetear su valor
                chk_alert_desac = at.sidebar.checkbox(key="ntfy_alertar_desaceleracion")
                self.assertTrue(chk_alert_desac.value)
                self.assertFalse(chk_alert_desac.disabled)
                at.sidebar.checkbox(key="chk_deteccion_desaceleracion").set_value(False).run()
                self.assertEqual(len(at.exception), 0)
                chk_alert_desac_off = at.sidebar.checkbox(key="ntfy_alertar_desaceleracion")
                self.assertTrue(chk_alert_desac_off.disabled)
                self.assertTrue(chk_alert_desac_off.value)
                at.sidebar.checkbox(key="chk_deteccion_desaceleracion").set_value(True).run()
                chk_alert_desac_on = at.sidebar.checkbox(key="ntfy_alertar_desaceleracion")
                self.assertFalse(chk_alert_desac_on.disabled)
                self.assertTrue(chk_alert_desac_on.value)

    def test_tab_historial_operada_no_resetea_data_editor_ni_scroll(self):
        """
        Regresión: al marcar 'Operada' o editar 'Nota' en 4️⃣ Señales y Calibración,
        se guarda al instante en CSV pero el DataFrame base de st.data_editor se mantiene
        congelado (mismos arrow bytes e identidad de widget), evitando que el grid se
        remonte y regrese el scroll horizontal al inicio de la tabla.
        """
        from streamlit.testing.v1 import AppTest
        from signal_history import SignalHistoryManager

        with tempfile.TemporaryDirectory() as tmp:
            hist_csv = os.path.join(tmp, "senales_test.csv")
            with patch.dict(os.environ, {"TRADING_SIGNALS_CSV": hist_csv}):
                df_ini = pd.DataFrame(
                    [
                        {
                            "id": "sig_1",
                            "fecha_ny": "2026-12-04",
                            "hora_ny": "10:00",
                            "ticker": "AAPL",
                            "marco": "5m",
                            "veredicto": "COMPRA",
                            "precio_senal": 220.0,
                            "confluencia": 7.5,
                            "setup": "RUPTURA",
                            "regimen": "TENDENCIA",
                            "espacio": "OK",
                            "rvol": 1.12,
                            "contexto_macro": "Normal / Neutral (1.00x)",
                            "ajustes_avanzados": "Umbral: 3.75",
                            "config_snapshot": "",
                            "operada": False,
                            "nota": "",
                        },
                        {
                            "id": "sig_2",
                            "fecha_ny": "2026-12-04",
                            "hora_ny": "09:55",
                            "ticker": "AMD",
                            "marco": "5m",
                            "veredicto": "VENTA",
                            "precio_senal": 210.0,
                            "confluencia": -7.2,
                            "setup": "PULLBACK",
                            "regimen": "TENDENCIA",
                            "espacio": "OK",
                            "rvol": 0.44,
                            "contexto_macro": "Normal / Neutral (1.00x)",
                            "ajustes_avanzados": "Umbral: 3.75",
                            "config_snapshot": "",
                            "operada": False,
                            "nota": "",
                        },
                    ]
                )
                SignalHistoryManager.guardar_historial(df_ini)

                app_src = f"""
import os, sys
sys.path.insert(0, {ROOT_DIR!r})
os.environ["TRADING_SIGNALS_CSV"] = {hist_csv!r}
import streamlit as st
from ui.tab_historial_view import TabHistorialView

TabHistorialView().render(datos_mtf={{}}, grabar_activo=False, marco_activo="5m")
"""
                at = AppTest.from_string(app_src, default_timeout=20).run()
                self.assertEqual(len(at.exception), 0, f"Excepciones init: {list(at.exception)}")

                # Capturar identidad (id + arrow bytes) del st.data_editor antes de editar
                ed_key = "editor_historial_0_p1_t10"
                base_antes = at.session_state[f"_base_df_{ed_key}"].copy()

                # Simular que el usuario marca Operada=True en fila 1 (AMD) -> ejecuta callback y guarda en CSV
                from ui.tab_historial_view import _auto_guardar_edicion_cb
                import streamlit as st

                fake_ss = {
                    ed_key: {"edited_rows": {1: {"operada": True, "nota": "Buena entrada"}}},
                    f"_ids_{ed_key}": ["sig_1", "sig_2"],
                }
                with patch.object(st, "session_state", fake_ss):
                    _auto_guardar_edicion_cb(ed_key)

                # Verificar persistencia inmediata en CSV
                df_csv_post = SignalHistoryManager.cargar_historial().set_index("id")
                self.assertTrue(bool(df_csv_post.loc["sig_2", "operada"]))
                self.assertEqual(str(df_csv_post.loc["sig_2", "nota"]), "Buena entrada")
                self.assertFalse(bool(df_csv_post.loc["sig_1", "operada"]))

                # En el siguiente rerun, el DataFrame base del editor NO debe mutar (evita remount y salto de scroll)
                at.run()
                self.assertEqual(len(at.exception), 0)
                base_despues = at.session_state[f"_base_df_{ed_key}"]
                pd.testing.assert_frame_equal(base_antes, base_despues)

                # Al filtrar 'Operada es Sí' (controles genéricos de tabla), solo queda sig_2 y refresca limpio
                at.session_state["tc_flt_reglas_hist_senales"] = [
                    {"col": "operada", "op": "es", "val": "Sí"}
                ]
                at.run()
                self.assertEqual(len(at.exception), 0)
                # Al cambiar las filas visibles, el editor se remonta con una nueva versión de clave.
                ed_key_op = f"editor_historial_{int(at.session_state['_hist_editor_ver'])}_p1_t10"
                self.assertEqual(at.session_state[f"_ids_{ed_key_op}"], ["sig_2"])

    def test_paginacion_tablas_y_mapas_de_calor_max_10_y_opcion_todos(self):
        """
        Verifica el paginado (máx. 10 filas/página):
        - Mapas de calor y Cuadro Detallado de Ejecución: paginados + opción 'Ver todos'
        - Escáner Pre-Market, Escáner Volúmenes, Historial de Señales y Posiciones Abiertas:
          solo paginados (SIN opción 'Ver todos').
        """
        from streamlit.testing.v1 import AppTest
        from ui.sidebar_helpers import calcular_rango_paginacion

        # 1) Cálculo puro y tope máximo de 10 filas por página
        self.assertEqual(calcular_rango_paginacion(25, pagina=1, tamano_pagina=50), (0, 10, 1, 3, 10))
        self.assertEqual(calcular_rango_paginacion(25, pagina=3, tamano_pagina=10), (20, 25, 3, 3, 10))
        self.assertEqual(calcular_rango_paginacion(25, pagina=9, tamano_pagina=10), (20, 25, 3, 3, 10))
        self.assertEqual(calcular_rango_paginacion(25, pagina=2, tamano_pagina=10, ver_todos=True), (0, 25, 1, 1, 10))

        # 2) UI: Mapas de calor + Cuadro Detallado (con Ver todos) + Escáner + Historial + Posiciones (solo paginado)
        with tempfile.TemporaryDirectory() as tmp:
            hist_csv = os.path.join(tmp, "senales_pag.csv")
            filas_hist = [
                {
                    "id": f"sig_{i:02d}",
                    "fecha_ny": "2026-12-04",
                    "hora_ny": f"{10 + i // 10:02d}:{i % 60:02d}",
                    "ticker": f"TK{i:02d}",
                    "marco": "5m",
                    "veredicto": "COMPRA",
                    "precio_senal": 100.0 + i,
                    "confluencia": 7.0,
                    "setup": "RUPTURA",
                    "regimen": "TENDENCIA",
                    "espacio": "OK",
                    "rvol": 1.2,
                    "contexto_macro": "Normal / Neutral (1.00x)",
                    "ajustes_avanzados": "Umbral: 3.75",
                    "config_snapshot": "",
                    "operada": False,
                    "nota": "",
                }
                for i in range(14)
            ]
            with patch.dict(os.environ, {"TRADING_SIGNALS_CSV": hist_csv}):
                from signal_history import SignalHistoryManager

                SignalHistoryManager.guardar_historial(pd.DataFrame(filas_hist))

            app_src = f"""
import os, sys
sys.path.insert(0, {ROOT_DIR!r})
os.environ["TRADING_SIGNALS_CSV"] = {hist_csv!r}
import pandas as pd
import streamlit as st
from positions_manager import PositionManager
from ui.tab_decision_view import TabDecisionView
from ui.tab_escaner_velas_view import TabEscanerVelasView
from ui.tab_historial_view import TabHistorialView
from ui.tab_posiciones_view import TabPosicionesView

tks = [f"TK{{i:02d}}" for i in range(14)]
idx = pd.date_range("2026-12-04 09:30", periods=30, freq="5min", tz="America/New_York")
datos_mtf = {{
    t: {{"5m": pd.DataFrame({{"Open": 100.0, "High": 101.0, "Low": 99.0, "Close": 100.5, "Volume": 1000}}, index=idx)}}
    for t in tks
}}
cuadro_est = pd.DataFrame([
    {{
        "Ticker": t, "Est_Neto": 1.0, "Ind_Neto": 1.0, "Est_Pos": 1.0, "Est_Neg": 0.0, "Est_Neu": 0.0,
        "Confianza %": 60.0, "Alineacion": "LONG", "Flujo_Inst": 1.0, "Mult_Macro": 1.0,
        "MTF_Corto": "3/3 LONG", "MTF_Largo": "2/3 LONG", "RVOL": 1.2, "Rango_ORB_%": 1.5,
        "Score_Total": 5.0, "Acciones": "-", "SL": "-", "TP": "-",
        "Veredicto": "ESPERAR / NEUTRAL", "Precio": 100.5, "Setup": "NINGUNO", "Score": 5.0, "Impulso %": 60.0,
        "EMA_9_21": "LONG", "SuperTrend": "LONG",
    }}
    for t in tks
])
cuadro_ind = pd.DataFrame([
    {{"Ticker": t, "Ind_Neto": 1.0, "Precio": 100.5, "RSI": "ALCISTA", "ADX": "ALCISTA"}}
    for t in tks
])
params = {{
    "marco": "5m", "capital": 25000.0, "riesgo_pct": 0.5, "ratio_rr": 2.0,
    "exposicion_max_pct": 50.0, "permitir_fraccionadas": False, "metodo_sl": "ATR + Piso mínimo",
    "mult_atr_sl": 1.5, "piso_sl_pct": 0.2, "modo_replay": False,
    "vistas": {{"ocultar_cuadro_ejecucion": False, "ocultar_favoritos": True}},
    "favoritos_ejecucion": [], "tickers": tks,
}}
TabDecisionView().render(params=params, datos_mtf=datos_mtf, cuadro_ind=cuadro_ind, cuadro_est=cuadro_est)

# Escáner Pre-Market (14 filas) + Escáner de Volúmenes (14 filas)
df_pre = pd.DataFrame([
    {{
        "Ticker": t, "Lectura_Pre": "🔥 Sigue subiendo ↑ (rompió Máx. ayer)", "Precio_Pre": 105.0 + i,
        "Cierre_Ayer": 100.0 + i, "Gap_%": 5.0, "Vol_Pre": 10000, "Vol_Pre_%_1D": 4.0,
        "Pos_Rango_Pre_%": 80.0, "Cercania_Ayer": "Sobre Máx. ayer", "Score_Gap": 10.0 - i * 0.1,
        "Sesion_Pre": "2026-12-04", "Hora_Pre_NY": "09:25 NY",
    }}
    for i, t in enumerate(tks)
])
st.session_state["_premarket_scan_df"] = df_pre
st.session_state["_premarket_scan_ts"] = "09:25 NY"
st.session_state["_premarket_scan_universo"] = "Solo mi Radar"
st.session_state["premarket_universo_modo"] = "Solo mi Radar"
st.session_state["_premarket_scan_ctx"] = ("Solo mi Radar", "", False, "")
TabEscanerVelasView.render_escaner_premarket(tickers_radar=tks)

scanner_df = pd.DataFrame([
    {{"Ticker": t, "Sesion": "2026-12-04", "Precio": 100.5, "Var_Dia_%": 1.0,
      "RVOL_Apertura": 1.5, "RVOL_Actual": 1.2, "Rango_ORB_%": 1.0, "Score_Actividad": 2.0}}
    for t in tks
])
TabEscanerVelasView.render_escaner_y_diagnostico(scanner_df=scanner_df, cuadro_ind=cuadro_ind, tickers_radar=tks)

# Historial de Señales (14 filas)
TabHistorialView().render(datos_mtf={{}}, grabar_activo=False, marco_activo="5m")

# Posiciones Abiertas (14 filas)
evs_ab = [
    {{
        "id": f"pos_{{i:02d}}", "ticker": t, "direccion": "LONG", "ficticia": False,
        "entrada_ts": "2026-12-04T10:00:00-05:00", "setup": "RUPTURA", "cantidad": 10.0,
        "precio_entrada": 100.0, "precio_actual": 101.0, "sl": 98.0, "tp": 104.0,
        "pnl_usd": 10.0, "pnl_pct": 1.0, "r_actual": 0.5, "riesgo_abierto_usd": 20.0,
        "velas_barridas": 5, "mfe_pct": 1.5, "mae_pct": 0.3, "veredicto_motor": "COMPRA",
        "condicion_resumen": "-", "estado_vivo": "ABIERTA",
    }}
    for i, t in enumerate(tks)
]
res_p = PositionManager.resumir_portafolio(evs_ab, [], capital_cuenta=25000.0)
TabPosicionesView().render(
    params=params, datos_mtf_raw=datos_mtf, cuadro_est=cuadro_est,
    evaluaciones_abiertas=evs_ab, posiciones_cerradas=[], resumen_portafolio=res_p,
)
"""
            at = AppTest.from_string(app_src, default_timeout=25).run()
            self.assertEqual(len(at.exception), 0, f"Excepciones: {list(at.exception)}")

            # Heatmaps y Cuadro Detallado SÍ tienen opción 'Ver todos' y arrancan en máx. 10 filas
            chk_keys = {c.key for c in at.checkbox}
            self.assertIn("pag_all_hm_tab1", chk_keys)
            self.assertIn("pag_all_tab1_ejecucion", chk_keys)
            self.assertFalse(at.checkbox(key="pag_all_hm_tab1").value)
            self.assertFalse(at.checkbox(key="pag_all_tab1_ejecucion").value)

            # Escáner Pre-Market, Tab 2 Vol/Diag (paginador único), Historial y Posiciones Abiertas NO tienen 'Ver todos'
            self.assertNotIn("pag_all_premarket_scan", chk_keys)
            self.assertNotIn("pag_all_tab2_vol_diag", chk_keys)
            self.assertNotIn("pag_all_hist_senales", chk_keys)
            self.assertNotIn("pag_all_pos_abiertas", chk_keys)

            # Verificar tope máximo 10 en selectboxes de tamaño
            for k_pag in ("hm_tab1", "tab1_ejecucion", "premarket_scan", "tab2_vol_diag", "hist_senales", "pos_abiertas"):
                sb = at.selectbox(key=f"pag_tam_{k_pag}")
                self.assertEqual(sb.value, 10)
                nums_opc = [int(str(o).split()[0]) for o in sb.options]
                self.assertLessEqual(max(nums_opc), 10)

            # Avanzar a página 2 en Historial (14 filas -> pág 2 tiene 4 filas) y Posiciones Abiertas
            at.button(key="pag_next_hist_senales").click().run()
            self.assertEqual(len(at.exception), 0)
            self.assertEqual(at.session_state["pag_num_hist_senales"], 2)
            self.assertEqual(
                len(at.session_state["_ids_editor_historial_0_p2_t10"]),
                4,
            )

            at.button(key="pag_next_pos_abiertas").click().run()
            self.assertEqual(len(at.exception), 0)
            self.assertEqual(at.session_state["pag_num_pos_abiertas"], 2)

            at.button(key="pag_next_premarket_scan").click().run()
            self.assertEqual(len(at.exception), 0)
            self.assertEqual(at.session_state["pag_num_premarket_scan"], 2)

            # Activar 'Ver todos' en Mapas de Calor y Cuadro Detallado -> deshabilita selector de tamaño y muestra los 14
            at.checkbox(key="pag_all_hm_tab1").set_value(True).run()
            at.checkbox(key="pag_all_tab1_ejecucion").set_value(True).run()
            self.assertEqual(len(at.exception), 0)
            self.assertTrue(at.selectbox(key="pag_tam_hm_tab1").disabled)
            self.assertTrue(at.selectbox(key="pag_tam_tab1_ejecucion").disabled)
            self.assertTrue(at.button(key="pag_next_hm_tab1").disabled)
            self.assertTrue(at.button(key="pag_next_tab1_ejecucion").disabled)

    def test_filtros_ordenamiento_tablas_sincronizado_y_altura_completa_ver_todos(self):
        """
        Verifica:
        1) Parseo numérico de columnas formateadas ($, %, R, ATR, Est_Neto) y orden/filtro deshabilitables.
        2) Todas las 6 tablas tienen controles inline (sin expander) de Ordenar y Filtrar por cualquier columna.
        3) Filtro sincronizado entre 'Escáner de Volúmenes' y 'Diagnóstico Numérico Puro' (si una o ambas filtran,
           la otra oculta exactamente los mismos tickers).
        4) 'Cuadro Detallado de Ejecución y Sizing' al marcar 'Ver todos los activos' usa height='content'
           (sin tope de altura que corte filas).
        """
        from streamlit.testing.v1 import AppTest
        from ui.table_controls import (
            aplicar_orden_tabla,
            aplicar_regla_filtro,
            es_columna_numerica,
            extraer_valor_numerico,
        )

        # 1) Pruebas unitarias de parseo, filtrado y ordenamiento numérico/categórico
        self.assertEqual(extraer_valor_numerico("+$244.50"), 244.50)
        self.assertEqual(extraer_valor_numerico("-$13.70"), -13.70)
        self.assertEqual(extraer_valor_numerico("-1.76 ATR"), -1.76)
        self.assertEqual(extraer_valor_numerico("+2.00R"), 2.0)
        self.assertEqual(extraer_valor_numerico("-3 (60.0%)"), -3.0)
        self.assertIsNone(extraer_valor_numerico("2026-12-04"))
        self.assertIsNone(extraer_valor_numerico("09:55"))
        self.assertIsNone(extraer_valor_numerico("3/3 SHORT"))

        df_u = pd.DataFrame(
            {
                "Ticker": ["AAPL", "AMD", "NVDA"],
                "PnL $": ["-$13.70", "+$244.50", "$0.00"],
                "Veredicto": ["VENTA", "COMPRA", "ESPERAR / NEUTRAL"],
            }
        )
        self.assertTrue(es_columna_numerica(df_u["PnL $"]))
        self.assertFalse(es_columna_numerica(df_u["Veredicto"]))
        mask_pos = aplicar_regla_filtro(df_u, {"col": "PnL $", "op": ">=", "val": 0.0})
        self.assertEqual(df_u.loc[mask_pos, "Ticker"].tolist(), ["AMD", "NVDA"])
        ord_ss = {"tc_ord_reglas_u": [{"col": "PnL $", "asc": False}]}
        self.assertEqual(
            aplicar_orden_tabla(df_u, key="u", columnas=list(df_u.columns), session_state=ord_ss)["Ticker"].tolist(),
            ["AMD", "NVDA", "AAPL"],
        )
        # Solo reglas agregadas afectan: cambiar desplegables borrador sin agregar NO ordena
        ord_ss_borrador = {"tc_ord_col_u": "PnL $", "tc_ord_dir_u": "↓ Desc", "tc_ord_reglas_u": []}
        self.assertEqual(
            aplicar_orden_tabla(df_u, key="u", columnas=list(df_u.columns), session_state=ord_ss_borrador)["Ticker"].tolist(),
            ["AAPL", "AMD", "NVDA"],
        )

        # Multi-ordenamiento (1° Veredicto Asc, 2° PnL $ Desc)
        df_m = pd.DataFrame(
            {
                "Ticker": ["A", "B", "C", "D"],
                "Veredicto": ["COMPRA", "COMPRA", "VENTA", "VENTA"],
                "PnL $": ["+$10.00", "+$50.00", "-$5.00", "+$20.00"],
            }
        )
        m_ss = {
            "tc_ord_reglas_m": [{"col": "Veredicto", "asc": True}, {"col": "PnL $", "asc": False}],
        }
        self.assertEqual(
            aplicar_orden_tabla(df_m, key="m", columnas=list(df_m.columns), session_state=m_ss)["Ticker"].tolist(),
            ["B", "A", "D", "C"],
        )
        m_ss["tc_ord_reglas_m"] = []
        self.assertEqual(
            aplicar_orden_tabla(df_m, key="m", columnas=list(df_m.columns), session_state=m_ss)["Ticker"].tolist(),
            ["A", "B", "C", "D"],
        )

        # 2) Integración UI: menú único Tab 2 (join interno) + multi-orden + controles en todas las tablas + altura completa
        with tempfile.TemporaryDirectory() as tmp:
            hist_csv = os.path.join(tmp, "senales_tc.csv")
            filas_hist = [
                {
                    "id": f"sig_{i:02d}",
                    "fecha_ny": "2026-12-04",
                    "hora_ny": f"10:{i:02d}",
                    "ticker": f"TK{i:02d}",
                    "marco": "5m",
                    "veredicto": "COMPRA" if i % 2 == 0 else "VENTA",
                    "precio_senal": 100.0 + i * 5.0,
                    "confluencia": float(i),
                    "setup": "RUPTURA",
                    "regimen": "TENDENCIA",
                    "espacio": "Libre",
                    "rvol": round(0.5 + i * 0.25, 2),
                    "contexto_macro": "Normal / Neutral (1.00x)",
                    "ajustes_avanzados": "Umbral: 3.75",
                    "config_snapshot": "",
                    "operada": i % 3 == 0,
                    "nota": "",
                }
                for i in range(14)
            ]
            with patch.dict(os.environ, {"TRADING_SIGNALS_CSV": hist_csv}):
                from signal_history import SignalHistoryManager

                SignalHistoryManager.guardar_historial(pd.DataFrame(filas_hist))

            app_src = f"""
import os, sys
sys.path.insert(0, {ROOT_DIR!r})
os.environ["TRADING_SIGNALS_CSV"] = {hist_csv!r}
import pandas as pd
import streamlit as st
from positions_manager import PositionManager
from ui.tab_decision_view import TabDecisionView
from ui.tab_escaner_velas_view import TabEscanerVelasView
from ui.tab_historial_view import TabHistorialView
from ui.tab_posiciones_view import TabPosicionesView

tks = [f"TK{{i:02d}}" for i in range(14)]
idx = pd.date_range("2026-12-04 09:30", periods=30, freq="5min", tz="America/New_York")
datos_mtf = {{
    t: {{"5m": pd.DataFrame({{"Open": 100.0, "High": 101.0, "Low": 99.0, "Close": 100.5, "Volume": 1000}}, index=idx)}}
    for t in tks
}}
cuadro_est = pd.DataFrame([
    {{
        "Ticker": t, "Est_Neto": float(i), "Ind_Neto": 1.0, "Est_Pos": 1.0, "Est_Neg": 0.0, "Est_Neu": 0.0,
        "Confianza %": 60.0, "Alineacion": "LONG", "Flujo_Inst": 1.0, "Mult_Macro": 1.0,
        "MTF_Corto": "3/3 LONG", "MTF_Largo": "2/3 LONG", "RVOL": round(0.5 + i * 0.25, 2), "Rango_ORB_%": 1.5,
        "Score_Total": float(i), "Acciones": "-", "SL": "-", "TP": "-",
        "Veredicto": "COMPRA" if i % 2 == 0 else "VENTA", "Precio": 100.5 + i, "Setup": "RUPTURA",
        "Score": float(i), "Impulso %": 60.0, "EMA_9_21": "LONG", "SuperTrend": "LONG",
    }}
    for i, t in enumerate(tks)
])
cuadro_ind = pd.DataFrame([
    {{
        "Ticker": t, "Marco": "5m", "Hora_NY": "10:00", "Regimen": "TENDENCIA", "Espacio": "Libre",
        "Precio": 100.5 + i, "Volumen": 1000 + i * 100, "VWAP": 100.0, "ATR": 1.0, "Ext_ATR": 0.5,
        "EMA_9": 100.0, "EMA_21": 99.0, "SuperTrend": "LONG", "BB_%B": 0.5,
        "RSI_Val": float(30 + i * 4), "ADX_Val": 25.0, "Plus_DI": 20.0, "Minus_DI": 10.0,
        "CHOP_14": 40.0, "ER_10": 0.6, "Cierre_Vela_%": 80.0, "CMF_Val": 0.1, "Alpha_%": 1.0,
        "Ind_Neto": 1, "Impulso": "Acelerando", "RSI": "ALCISTA", "ADX": "ALCISTA",
    }}
    for i, t in enumerate(tks)
])
params = {{
    "marco": "5m", "capital": 25000.0, "riesgo_pct": 0.5, "ratio_rr": 2.0,
    "exposicion_max_pct": 50.0, "permitir_fraccionadas": False, "metodo_sl": "ATR + Piso mínimo",
    "mult_atr_sl": 1.5, "piso_sl_pct": 0.2, "modo_replay": False,
    "vistas": {{"ocultar_cuadro_ejecucion": False, "ocultar_favoritos": True}},
    "favoritos_ejecucion": [], "tickers": tks,
}}
TabDecisionView().render(params=params, datos_mtf=datos_mtf, cuadro_ind=cuadro_ind, cuadro_est=cuadro_est)

scanner_df = pd.DataFrame([
    {{
        "Ticker": t, "Sesion": "2026-12-04", "Precio": 100.5 + i, "Var_Dia_%": float(i - 5),
        "RVOL_Apertura": 1.5, "RVOL_Actual": round(0.5 + i * 0.25, 2),
        "Rango_ORB_%": 1.0, "Score_Actividad": float(i),
    }}
    for i, t in enumerate(tks)
])
TabEscanerVelasView.render_escaner_y_diagnostico(scanner_df=scanner_df, cuadro_ind=cuadro_ind, tickers_radar=tks)
TabHistorialView().render(datos_mtf={{}}, grabar_activo=False, marco_activo="5m")
evs_ab = [
    {{
        "id": f"pos_{{i:02d}}", "ticker": t, "direccion": "LONG" if i % 2 == 0 else "SHORT", "ficticia": False,
        "entrada_ts": "2026-12-04T10:00:00-05:00", "setup": "RUPTURA", "cantidad": 10.0,
        "precio_entrada": 100.0, "precio_actual": 100.0 + i, "sl": 98.0, "tp": 115.0,
        "pnl_usd": float(i * 10 - 30), "pnl_pct": float(i - 3), "r_actual": float(i * 0.2),
        "riesgo_abierto_usd": 20.0, "velas_barridas": 5, "mfe_pct": 1.5, "mae_pct": 0.3,
        "veredicto_motor": "COMPRA", "condicion_resumen": "-", "estado_vivo": "ABIERTA",
    }}
    for i, t in enumerate(tks)
]
res_p = PositionManager.resumir_portafolio(evs_ab, [], capital_cuenta=25000.0)
TabPosicionesView().render(
    params=params, datos_mtf_raw=datos_mtf, cuadro_est=cuadro_est,
    evaluaciones_abiertas=evs_ab, posiciones_cerradas=[], resumen_portafolio=res_p,
)
"""
            at = AppTest.from_string(app_src, default_timeout=25).run()
            self.assertEqual(len(at.exception), 0, f"Excepciones init: {list(at.exception)}")

            # Sin checkboxes 'Ordenar'/'Filtrar'; desplegables siempre listos y botones ➕ presentes
            chk_keys_all = {c.key for c in at.checkbox}
            sb_keys_all = {s.key for s in at.selectbox}
            for k in ("tab1_ejecucion", "tab2_vol_diag", "hist_senales", "pos_abiertas"):
                self.assertNotIn(f"tc_ord_on_{k}", chk_keys_all)
                self.assertNotIn(f"tc_flt_on_{k}", chk_keys_all)
                self.assertFalse(at.selectbox(key=f"tc_ord_col_{k}").disabled)
                self.assertFalse(at.selectbox(key=f"tc_flt_col_{k}").disabled)
                self.assertFalse(at.button(key=f"tc_ord_add_{k}").disabled)

            # Tab 2 tiene UN solo paginador ('tab2_vol_diag') controlando ambas tablas (sin 'tab2_scanner_vol' ni 'tab2_diag_num')
            self.assertIn("pag_tam_tab2_vol_diag", sb_keys_all)
            self.assertNotIn("pag_tam_tab2_scanner_vol", sb_keys_all)
            self.assertNotIn("pag_tam_tab2_diag_num", sb_keys_all)
            self.assertNotIn("pag_all_tab2_vol_diag", chk_keys_all)

            # Cambiar desplegables borrador SIN pulsar ➕ NO debe filtrar ni ordenar todavía
            at.selectbox(key="tc_ord_col_tab2_vol_diag").set_value("RVOL_Actual").run()
            at.selectbox(key="tc_ord_dir_tab2_vol_diag").set_value("↓ Desc").run()
            at.selectbox(key="tc_flt_col_tab2_vol_diag").set_value("RVOL_Actual").run()
            at.selectbox(key="tc_flt_op_tab2_vol_diag").set_value(">=").run()
            at.text_input(key="tc_flt_val_num_tab2_vol_diag").set_value("2.5").run()
            self.assertEqual(len(at.exception), 0)
            # Siguen las primeras 10 filas en orden original TK00..TK09 en AMBAS tablas
            self.assertEqual(at.dataframe[1].value["Ticker"].tolist(), [f"TK{i:02d}" for i in range(10)])
            self.assertEqual(at.dataframe[2].value["Ticker"].tolist(), [f"TK{i:02d}" for i in range(10)])

            # El paginador único de Tab 2 mueve AMBAS tablas a página 2 (TK10..TK13) a la vez
            at.button(key="pag_next_tab2_vol_diag").click().run()
            self.assertEqual(len(at.exception), 0)
            self.assertEqual(at.dataframe[1].value["Ticker"].tolist(), ["TK10", "TK11", "TK12", "TK13"])
            self.assertEqual(at.dataframe[2].value["Ticker"].tolist(), ["TK10", "TK11", "TK12", "TK13"])

            # Al pulsar ➕ para agregar filtro RVOL_Actual >= 2.5 y luego ➕ para RSI_Val <= 70 -> ambas quedan con TK08, TK09, TK10
            at.button(key="tc_flt_add_tab2_vol_diag").click().run()
            at.selectbox(key="tc_flt_col_tab2_vol_diag").set_value("RSI_Val").run()
            at.selectbox(key="tc_flt_op_tab2_vol_diag").set_value("<=").run()
            at.text_input(key="tc_flt_val_num_tab2_vol_diag").set_value("70").run()
            # Antes de pulsar ➕ en RSI_Val <= 70, aún no aplica RSI (sigue solo RVOL >= 2.5 -> 6 activos TK08..TK13)
            self.assertEqual(at.dataframe[1].value["Ticker"].tolist(), [f"TK{i:02d}" for i in range(8, 14)])
            self.assertEqual(at.dataframe[2].value["Ticker"].tolist(), [f"TK{i:02d}" for i in range(8, 14)])
            at.button(key="tc_flt_add_tab2_vol_diag").click().run()
            self.assertEqual(len(at.exception), 0)
            self.assertEqual(at.dataframe[1].value["Ticker"].tolist(), ["TK08", "TK09", "TK10"])
            self.assertEqual(at.dataframe[2].value["Ticker"].tolist(), ["TK08", "TK09", "TK10"])

            # Agregar ordenamiento con ➕ (1° RVOL_Actual ↓) -> ordena AMBAS tablas igual;
            # como RVOL_Actual no forma subgrupos > 1 en TK08..TK10, intentar agregar 2° Ticker ↑ queda bloqueado
            at.selectbox(key="tc_ord_col_tab2_vol_diag").set_value("RVOL_Actual").run()
            at.selectbox(key="tc_ord_dir_tab2_vol_diag").set_value("↓ Desc").run()
            at.button(key="tc_ord_add_tab2_vol_diag").click().run()
            at.selectbox(key="tc_ord_col_tab2_vol_diag").set_value("Ticker").run()
            at.selectbox(key="tc_ord_dir_tab2_vol_diag").set_value("↑ Asc").run()
            self.assertTrue(
                at.button(key="tc_ord_add_tab2_vol_diag").disabled,
                "No debe permitir agregar 2° orden si el 1° no formó subgrupos > 1.",
            )
            self.assertEqual(len(at.session_state["tc_ord_reglas_tab2_vol_diag"]), 1)
            self.assertEqual(at.dataframe[1].value["Ticker"].tolist(), ["TK10", "TK09", "TK08"])
            self.assertEqual(at.dataframe[2].value["Ticker"].tolist(), ["TK10", "TK09", "TK08"])

            # Limpiar filtros -> ambas tablas vuelven a 10 filas (pág 1 de 14) manteniendo el mismo orden
            at.button(key="tc_flt_clr_tab2_vol_diag").click().run()
            self.assertEqual(len(at.exception), 0)
            self.assertEqual(len(at.dataframe[1].value), 10)
            self.assertEqual(len(at.dataframe[2].value), 10)
            self.assertEqual(at.dataframe[1].value["Ticker"].tolist(), at.dataframe[2].value["Ticker"].tolist())

            # Cuadro Detallado con 'Ver todos los activos' marcado -> height='content' (sin cortar a 10 filas)
            # y multi-ordenamiento con empates reales (1° Veredicto ↓ + 2° Confluencia ↑ vs ↓)
            at.checkbox(key="pag_all_tab1_ejecucion").set_value(True).run()
            self.assertEqual(len(at.exception), 0)
            self.assertEqual(len(at.dataframe[0].value), 14)
            self.assertFalse(any("Mostrando **" in str(m.value) for m in at.markdown))

            at.selectbox(key="tc_ord_col_tab1_ejecucion").set_value("Veredicto").run()
            at.selectbox(key="tc_ord_dir_tab1_ejecucion").set_value("↓ Desc").run()
            at.button(key="tc_ord_add_tab1_ejecucion").click().run()
            at.selectbox(key="tc_ord_col_tab1_ejecucion").set_value("Confluencia").run()
            at.selectbox(key="tc_ord_dir_tab1_ejecucion").set_value("↓ Desc").run()
            at.button(key="tc_ord_add_tab1_ejecucion").click().run()
            self.assertEqual(len(at.exception), 0)
            df_ej_desc = at.dataframe[0].value
            # Primeras 7 filas son VENTA ordenadas de mayor a menor Confluencia (13, 11, 9, 7, 5, 3, 1)
            self.assertEqual(df_ej_desc["Veredicto"].tolist()[:7], ["VENTA"] * 7)
            self.assertEqual(df_ej_desc["Ticker"].tolist()[:7], ["TK13", "TK11", "TK09", "TK07", "TK05", "TK03", "TK01"])
            # Siguientes 7 filas son COMPRA ordenadas de mayor a menor Confluencia (12, 10, 8, 6, 4, 2, 0)
            self.assertEqual(df_ej_desc["Veredicto"].tolist()[7:], ["COMPRA"] * 7)
            self.assertEqual(df_ej_desc["Ticker"].tolist()[7:], ["TK12", "TK10", "TK08", "TK06", "TK04", "TK02", "TK00"])

            # Cambiar el 2° criterio a Confluencia ↑ Asc -> sigue permitido porque reemplaza el 2° nivel (1° Veredicto sí tiene subgrupos > 1)
            at.selectbox(key="tc_ord_col_tab1_ejecucion").set_value("Confluencia").run()
            at.selectbox(key="tc_ord_dir_tab1_ejecucion").set_value("↑ Asc").run()
            self.assertFalse(at.button(key="tc_ord_add_tab1_ejecucion").disabled)
            at.button(key="tc_ord_add_tab1_ejecucion").click().run()
            df_ej_asc = at.dataframe[0].value
            self.assertEqual(df_ej_asc["Ticker"].tolist()[:7], ["TK01", "TK03", "TK05", "TK07", "TK09", "TK11", "TK13"])
            self.assertEqual(df_ej_asc["Ticker"].tolist()[7:], ["TK00", "TK02", "TK04", "TK06", "TK08", "TK10", "TK12"])

            # Intentar agregar un 3° criterio (Ticker) cuando (Veredicto, Confluencia) ya separa todas las filas -> bloqueado
            at.selectbox(key="tc_ord_col_tab1_ejecucion").set_value("Ticker").run()
            self.assertTrue(
                at.button(key="tc_ord_add_tab1_ejecucion").disabled,
                "No debe permitir un 3° nivel si los 2 anteriores ya no dejan subgrupos > 1.",
            )
            self.assertEqual(len(at.session_state["tc_ord_reglas_tab1_ejecucion"]), 2)

            # 3 niveles jerárquicos solo sobre subgrupos de tamaño > 1 (y 4° bloqueado cuando ya no hay subgrupos > 1)
            from ui.table_controls import tiene_subgrupos_ordenables

            df_3niv = pd.DataFrame(
                [
                    {"Ticker": "A", "Veredicto": "VENTA", "Regimen": "TRANSICIÓN", "Confluencia": -3.43},
                    {"Ticker": "B", "Veredicto": "VENTA", "Regimen": "TRANSICIÓN", "Confluencia": -6.00},
                    {"Ticker": "C", "Veredicto": "VENTA", "Regimen": "LATERAL", "Confluencia": -4.69},
                    {"Ticker": "D", "Veredicto": "VENTA", "Regimen": "LATERAL", "Confluencia": -3.98},
                    {"Ticker": "F", "Veredicto": "VENTA", "Regimen": "TENDENCIA", "Confluencia": -9.00},
                    {"Ticker": "E", "Veredicto": "COMPRA", "Regimen": "LATERAL", "Confluencia": 8.32},
                ]
            )
            r_n1 = [{"col": "Veredicto", "asc": False}]
            r_n2 = r_n1 + [{"col": "Regimen", "asc": True}]
            r_n3 = r_n2 + [{"col": "Confluencia", "asc": False}]
            self.assertTrue(tiene_subgrupos_ordenables(df_3niv, r_n1))
            self.assertTrue(tiene_subgrupos_ordenables(df_3niv, r_n2))
            self.assertFalse(tiene_subgrupos_ordenables(df_3niv, r_n3))
            res_3niv = aplicar_orden_tabla(
                df_3niv,
                key="sub3",
                columnas=list(df_3niv.columns),
                session_state={"tc_ord_reglas_sub3": r_n3},
            )
            self.assertEqual(res_3niv["Ticker"].tolist(), ["D", "C", "F", "A", "B", "E"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
