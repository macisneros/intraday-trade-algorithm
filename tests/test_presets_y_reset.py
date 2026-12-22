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

from nucleo.presets_manager import ORDEN_SECCIONES_PRESET, PresetManager
from nucleo import config_persistencia as _config_persistencia
from nucleo import config_schema as _config_schema


class ConfigNucleo:
    """Lectura/guardado de la configuración directamente sobre nucleo/ (antes, fachada de la interfaz Streamlit)."""

    cargar_configuracion = staticmethod(_config_persistencia.cargar_configuracion)
    guardar_configuracion = staticmethod(_config_persistencia.guardar_configuracion)
    _valores_por_defecto = staticmethod(_config_schema._valores_por_defecto)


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

                base = ConfigNucleo._valores_por_defecto()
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

if __name__ == "__main__":
    unittest.main(verbosity=2)
