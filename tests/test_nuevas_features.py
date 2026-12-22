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
from nucleo.presets_manager import PresetManager
from nucleo import config_persistencia as _config_persistencia
from nucleo import config_schema as _config_schema


class ConfigNucleo:
    """Lectura/guardado de la configuración directamente sobre nucleo/ (antes, fachada de la interfaz Streamlit)."""

    cargar_configuracion = staticmethod(_config_persistencia.cargar_configuracion)
    guardar_configuracion = staticmethod(_config_persistencia.guardar_configuracion)
    _valores_por_defecto = staticmethod(_config_schema._valores_por_defecto)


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
                params = ConfigNucleo._valores_por_defecto()
                params["limite_perdida_diaria_activo"] = True
                params["limite_perdida_diaria_tipo"] = "$"
                params["limite_perdida_diaria_valor"] = 350.0
                params["limite_perdidas_seguidas"] = 3
                params["limite_perdida_incluir_flotante"] = False
                ConfigNucleo.guardar_configuracion(params)
                cargado = ConfigNucleo.cargar_configuracion()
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
                ConfigNucleo.guardar_configuracion(params)
                cargado_pm = ConfigNucleo.cargar_configuracion()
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

        # También valida la firma real de descargar_datos_premarket (periodo/intervalo/unico)
        from market_data import YFinanceMultiTimeframeHandler
        from nucleo.premarket_datos import descargar_datos_premarket

        def _fake_lote(tickers_req, periodo, intervalo, usar_prepost=False, usar_threads=True):
            self.assertIn(periodo, ("5d", "1mo"))
            self.assertIn(intervalo, ("5m", "1d"))
            return df_nvda_5m.drop(columns=["Fecha"]) if intervalo == "5m" else df_nvda_1d.drop(columns=["Fecha"])

        with patch.object(YFinanceMultiTimeframeHandler, "_descargar_lote_yf", side_effect=_fake_lote):
            res_cache = descargar_datos_premarket(("NVDA",))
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


if __name__ == "__main__":
    unittest.main(verbosity=2)
