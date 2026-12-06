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

from ui.presets_manager import ORDEN_SECCIONES_PRESET, PresetManager
from ui.state_manager import IntradayStateManager


def _crear_pool_sintetico():
    from market_data import YFinanceMultiTimeframeHandler as H

    idx_5m = pd.date_range("2026-12-03 09:30", periods=60, freq="5min", tz="America/New_York")
    idx_1d = pd.date_range("2026-10-01", periods=45, freq="B", tz="America/New_York")

    def _mk(base):
        c = np.linspace(base, base + 4.0, len(idx_5m))
        df5 = H._calcular_indicadores(
            pd.DataFrame(
                {"Open": c - 0.1, "High": c + 0.3, "Low": c - 0.3, "Close": c, "Volume": 100000.0},
                index=idx_5m,
            ),
            78,
            True,
        )
        df15 = H._calcular_indicadores(
            H._remuestrear_intradia(df5[["Open", "High", "Low", "Close", "Volume"]], "15min"),
            20,
            True,
        )
        df1h = H._calcular_indicadores(
            H._remuestrear_intradia(df5[["Open", "High", "Low", "Close", "Volume"]], "60min"),
            20,
            True,
        )
        df4h = H._calcular_indicadores(
            H._remuestrear_4h(df1h[["Open", "High", "Low", "Close", "Volume"]]),
            20,
            False,
        )
        cd = np.linspace(base - 5.0, base + 5.0, len(idx_1d))
        df1d = H._calcular_indicadores(
            pd.DataFrame(
                {"Open": cd - 0.2, "High": cd + 0.5, "Low": cd - 0.5, "Close": cd, "Volume": 5e6},
                index=idx_1d,
            ),
            20,
            False,
        )
        df1w = (
            df1d.resample("W-FRI")
            .agg({"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"})
            .dropna()
        )
        df1w = H._calcular_indicadores(df1w, 12, False)
        return {"5m": df5, "15m": df15, "1h": df1h, "4h": df4h, "1D": df1d, "1W": df1w}

    return {
        "SPY": _mk(500.0),
        "QQQ": _mk(400.0),
        "NVDA": _mk(120.0),
        "AMD": _mk(150.0),
        "AAPL": _mk(220.0),
    }


class TestPresetsParcialesYRestablecer(unittest.TestCase):
    def test_guardar_componer_solapar_y_eliminar_presets(self):
        with tempfile.TemporaryDirectory() as tmp:
            json_path = os.path.join(tmp, "presets_test.json")
            with patch.dict(os.environ, {"TRADING_PRESETS_JSON": json_path}):
                self.assertEqual(PresetManager.cargar_presets(), {})

                base = IntradayStateManager._valores_por_defecto()
                base["tickers"] = ["NVDA", "AMD", "QQQ"]
                base["favoritos_ejecucion"] = ["NVDA"]
                datos_radar = PresetManager.extraer_datos_secciones(base, ["radar"])
                self.assertEqual(set(datos_radar.keys()), {"tickers", "favoritos_ejecucion"})
                PresetManager.guardar_preset("Lista Tech", ["radar"], datos_radar)

                base["sensibilidad_desaceleracion"] = "Sensible"
                base["desac_salida_personalizada_activa"] = True
                base["desac_umbral_confluencia_salida"] = 3.5
                base["desac_umbral_impulso_salida"] = 30.0
                datos_desac1 = PresetManager.extraer_datos_secciones(base, ["desaceleracion"])
                PresetManager.guardar_preset("Salidas Rápidas", ["desaceleracion"], datos_desac1)

                base["sensibilidad_desaceleracion"] = "Alta precisión"
                base["desac_umbral_confluencia_salida"] = 1.5
                datos_desac2 = PresetManager.extraer_datos_secciones(base, ["desaceleracion"])
                PresetManager.guardar_preset("Salidas Lentas", ["desaceleracion"], datos_desac2)

                cargados = PresetManager.cargar_presets()
                self.assertEqual(set(cargados.keys()), {"Lista Tech", "Salidas Rápidas", "Salidas Lentas"})

                # Composición sin solapamiento: combina radar + desaceleración únicamente
                parche, secs, solap = PresetManager.componer_presets(
                    ["Lista Tech", "Salidas Rápidas"]
                )
                self.assertEqual(secs, ["radar", "desaceleracion"])
                self.assertEqual(solap, [])
                self.assertEqual(parche["tickers"], ["NVDA", "AMD", "QQQ"])
                self.assertEqual(parche["sensibilidad_desaceleracion"], "Sensible")
                self.assertNotIn("capital", parche)

                # Composición con solapamiento: prevalece el último preset seleccionado
                parche2, secs2, solap2 = PresetManager.componer_presets(
                    ["Lista Tech", "Salidas Rápidas", "Salidas Lentas"]
                )
                self.assertEqual(solap2, ["desaceleracion"])
                self.assertEqual(parche2["sensibilidad_desaceleracion"], "Alta precisión")
                self.assertEqual(parche2["desac_umbral_confluencia_salida"], 1.5)
                self.assertEqual(parche2["tickers"], ["NVDA", "AMD", "QQQ"])

                PresetManager.eliminar_preset("Salidas Lentas")
                self.assertNotIn("Salidas Lentas", PresetManager.cargar_presets())

    def test_flujo_ui_aplicar_multiples_presets_deshacer_y_restablecer_defecto(self):
        from streamlit.testing.v1 import AppTest
        import ui.market_service as ms

        pool = _crear_pool_sintetico()

        def fake_intra(tickers_tuple, **kw):
            return (
                {t: {k: v for k, v in pool[t].items() if k in ("5m", "15m", "1h", "4h")} for t in tickers_tuple if t in pool},
                1700000000.0,
            )

        def fake_diario(tickers_tuple, **kw):
            return (
                {t: {k: v for k, v in pool[t].items() if k in ("1D", "1W")} for t in tickers_tuple if t in pool},
                1700000000.0,
            )

        with tempfile.TemporaryDirectory() as tmp:
            from ui.notifications_ntfy import NtfyNotifier

            csv_path = os.path.join(tmp, "cfg.csv")
            json_path = os.path.join(tmp, "presets.json")
            pos_path = os.path.join(tmp, "positions.json")
            with patch.dict(
                os.environ,
                {
                    "TRADING_CONFIG_CSV": csv_path,
                    "TRADING_PRESETS_JSON": json_path,
                    "TRADING_POSITIONS_JSON": pos_path,
                },
            ), patch.object(ms, "cargar_intradia_cacheado", side_effect=fake_intra), patch.object(
                ms, "cargar_diario_semanal_cacheado", side_effect=fake_diario
            ), patch.object(ms, "_verificar_ticker_en_yf", return_value=True), patch.object(
                NtfyNotifier, "enviar", return_value=False
            ):
                # Pre-cargar 2 presets parciales disjuntos: uno solo toca radar, otro solo desaceleración
                PresetManager.guardar_preset(
                    "Solo Semi",
                    ["radar"],
                    {"tickers": ["NVDA", "AMD"], "favoritos_ejecucion": ["NVDA"]},
                )
                PresetManager.guardar_preset(
                    "Salidas Rápidas",
                    ["desaceleracion"],
                    {
                        "deteccion_desaceleracion_activa": True,
                        "sensibilidad_desaceleracion": "Sensible",
                        "desac_salida_personalizada_activa": True,
                        "desac_salida_por_confluencia": True,
                        "desac_umbral_confluencia_salida": 4.25,
                        "desac_salida_por_impulso": True,
                        "desac_umbral_impulso_salida": 35.0,
                    },
                )

                at = AppTest.from_file(os.path.join(ROOT_DIR, "ui", "app.py"), default_timeout=25)
                at.run()
                self.assertEqual(len(at.exception), 0)

                # Cambiar un valor de Gestión de Riesgo (NO incluido en ninguno de los 2 presets)
                at.number_input(key="num_capital_cuenta").set_value(88000.0).run()
                self.assertEqual(at.session_state["num_capital_cuenta"], 88000.0)

                # Aplicar ambos presets parciales a la vez
                at.multiselect(key="presets_aplicar_multiselect").set_value(
                    ["Solo Semi", "Salidas Rápidas"]
                ).run()
                at.button(key="btn_aplicar_presets_parciales").click().run()
                self.assertEqual(len(at.exception), 0)

                # Verificar que se modificaron SOLO las secciones de ambos presets y capital siguió intacto
                self.assertEqual(at.session_state["radar_tickers_multiselect"], ["NVDA", "AMD"])
                self.assertEqual(at.session_state["radio_sensibilidad_desaceleracion"], "Sensible")
                self.assertTrue(at.session_state["chk_desac_salida_activa"])
                self.assertEqual(at.session_state["slider_desac_umbral_confluencia_salida"], 4.25)
                self.assertEqual(at.session_state["slider_desac_umbral_impulso_salida"], 35)
                self.assertEqual(at.session_state["num_capital_cuenta"], 88000.0)

                # Deshacer aplicación de presets -> restaura radar y desaceleración previos
                at.button(key="btn_deshacer_preset").click().run()
                self.assertEqual(len(at.exception), 0)
                self.assertIn("SPY", at.session_state["radar_tickers_multiselect"])
                self.assertEqual(at.session_state["radio_sensibilidad_desaceleracion"], "Balanceada")
                self.assertFalse(at.session_state["chk_desac_salida_activa"])
                self.assertEqual(at.session_state["num_capital_cuenta"], 88000.0)

                # Capturar un nuevo preset parcial desde la UI (solo sección riesgo)
                at.text_input(key="input_nombre_preset").set_value("Cuenta 88k").run()
                at.multiselect(key="presets_secciones_multiselect").set_value(["riesgo"]).run()
                at.button(key="btn_guardar_preset_parcial").click().run()
                self.assertEqual(len(at.exception), 0)
                presets_guard = PresetManager.cargar_presets()
                self.assertIn("Cuenta 88k", presets_guard)
                self.assertEqual(presets_guard["Cuenta 88k"]["secciones"], ["riesgo"])
                self.assertEqual(presets_guard["Cuenta 88k"]["datos"]["capital"], 88000.0)

                # Restablecer configuración por defecto -> vuelve capital a 25000 y conserva presets guardados
                at.radio(key="radio_marco_global").set_value("1h").run()
                at.button(key="btn_restablecer_config_defecto").click().run()
                self.assertEqual(len(at.exception), 0)
                self.assertEqual(at.session_state["num_capital_cuenta"], 25000.0)
                self.assertEqual(at.session_state["radio_marco_global"], "5m")
                self.assertIn("Cuenta 88k", PresetManager.cargar_presets())

                # Deshacer restablecimiento desde el footer -> vuelve a 88k y marco 1h
                at.button(key="btn_deshacer_restablecimiento").click().run()
                self.assertEqual(len(at.exception), 0)
                self.assertEqual(at.session_state["num_capital_cuenta"], 88000.0)
                self.assertEqual(at.session_state["radio_marco_global"], "1h")


if __name__ == "__main__":
    unittest.main(verbosity=2)
