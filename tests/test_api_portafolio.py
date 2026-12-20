"""Pruebas de `GET /api/portafolio` (pestaña 2️⃣ Portafolio) con datos temporales aislados y sin red."""
from __future__ import annotations

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd
from fastapi.testclient import TestClient

from api.main import app
from api.rutas import radar as rutas_radar
from nucleo import motor_estado


def _env_aislado(base: Path) -> dict[str, str]:
    return {
        "TRADING_CONFIG_CSV": str(base / "user_config.csv"),
        "TRADING_DB_PATH": str(base / "senales.db"),
        "TRADING_SIGNALS_CSV": str(base / "senales.csv"),
        "TRADING_MOTOR_DIR": str(base / ".motor"),
        "TRADING_NTFY_DIR": str(base / ".ntfy"),
        "TRADING_POSITIONS_JSON": str(base / "user_positions.json"),
        "TRADING_PRESETS_JSON": str(base / "user_presets.json"),
        "TRADING_TICKER_CACHE_JSON": str(base / ".ticker_cache.json"),
    }


def _velas(precio: float) -> pd.DataFrame:
    idx = pd.date_range("2026-01-05 09:30", periods=30, freq="5min", tz="America/New_York")
    c = np.full(30, precio)
    return pd.DataFrame({"Open": c, "High": c + 1, "Low": c - 1, "Close": c, "Volume": np.full(30, 1000)}, index=idx)


CUADRO = pd.DataFrame(
    [
        {"Ticker": "NVDA", "Veredicto": "COMPRA", "Score_Total": 6.0, "Acciones": 2, "SL": 95.0, "TP": 110.0, "Riesgo_USD": 10.0},
        {"Ticker": "AMD", "Veredicto": "COMPRA", "Score_Total": 4.0, "Acciones": 1, "SL": 45.0, "TP": 60.0, "Riesgo_USD": 5.0},
        {"Ticker": "XOM", "Veredicto": "VENTA", "Score_Total": -5.0, "Acciones": 3, "SL": 120.0, "TP": 100.0, "Riesgo_USD": 9.0},
        {"Ticker": "SPY", "Veredicto": "COMPRA", "Score_Total": 7.0, "Acciones": 1, "SL": 500.0, "TP": 520.0, "Riesgo_USD": 8.0},
    ]
)
SECTORES = {"NVDA": "Tecnología", "AMD": "Tecnología", "XOM": "Energía"}


class TestApiPortafolio(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self._env = patch.dict(os.environ, _env_aislado(self.base), clear=False)
        self._env.start()
        rutas_radar.limpiar_cache_radar()
        self.client = TestClient(app)
        params = {"marco": "4h", "tickers": ["NVDA", "AMD", "XOM", "SPY"], "capital": 1000.0, "gestion_riesgo_activa": True}
        motor_estado.guardar_foto_config({"params": params, "estado_ui": {}, "firma_eval": "f", "ntfy_tema": "secreto"})
        intra = {tk: {"5m": _velas(p), "4h": _velas(p)} for tk, p in (("NVDA", 100), ("AMD", 50), ("XOM", 110), ("SPY", 510))}
        self.paquete = {"id": "p1", "tickers": list(intra), "intra": intra, "diario": {}}
        self._patches = [
            patch("api.rutas.portafolio.leer_paquete_datos_vivo_seguro", return_value=({"id": "p1"}, self.paquete)),
            patch("api.rutas.portafolio._cuadro_de_marco", return_value=(CUADRO, "motor")),
            patch("nucleo.portafolio_sectores._consultar_yahoo", side_effect=lambda tk: SECTORES.get(tk)),
        ]
        self.mocks = [p.start() for p in self._patches]
        # obtener_sectores tiene `consultar=_consultar_yahoo` fijado al definirse: se sustituye el valor por defecto.
        import nucleo.portafolio_sectores as ps

        self._defaults = ps.obtener_sectores.__kwdefaults__.copy()
        ps.obtener_sectores.__kwdefaults__["consultar"] = lambda tk: SECTORES.get(tk)

    def tearDown(self):
        import nucleo.portafolio_sectores as ps

        ps.obtener_sectores.__kwdefaults__.update(self._defaults)
        for p in self._patches:
            p.stop()
        self._env.stop()
        self._tmp.cleanup()

    def test_solo_compras_un_activo_por_sector(self):
        d = self.client.get("/api/portafolio").json()
        self.assertTrue(d["disponible"], d)
        self.assertEqual(d["marco"], "4h")
        self.assertEqual([f["Ticker"] for f in d["filas"]], ["NVDA"])  # SPY es índice (desactivado) y AMD sobra
        self.assertEqual({f["Ticker"]: f["Motivo"] for f in d["descartados"]}["AMD"], "Ya hay 1 de Tecnología con más Confluencia")
        self.assertEqual(d["resumen"]["riesgo_total"], 10.0)
        self.assertEqual(d["filas"][0]["Precio"], 100.0)
        self.assertEqual(d["filas"][0]["Peso del riesgo"], 100.0)
        self.assertIn("Energía", [s["Sector"] for s in d["radar_por_sector"]])
        self.assertNotIn("secreto", str(d))

    def test_compras_y_ventas_con_indices_y_dos_por_sector(self):
        d = self.client.get(
            "/api/portafolio", params={"direccion": "Compras y ventas", "max_por_sector": 2, "incluir_indices": True}
        ).json()
        self.assertEqual(sorted(f["Ticker"] for f in d["filas"]), ["AMD", "NVDA", "SPY", "XOM"])
        self.assertEqual(d["resumen"]["riesgo_ventas"], 9.0)

    def test_otro_marco_se_evalua_con_la_misma_configuracion(self):
        self.client.get("/api/portafolio", params={"marco": "1D"})
        args = self.mocks[1].call_args.args
        self.assertEqual(args[2]["marco"], "1D")
        self.assertEqual(args[2]["capital"], 1000.0)

    def test_sin_gestion_de_riesgo_oculta_columnas_de_dinero(self):
        foto = motor_estado.leer_foto_config()
        foto["params"]["gestion_riesgo_activa"] = False
        motor_estado.guardar_foto_config(foto)
        d = self.client.get("/api/portafolio").json()
        self.assertEqual(d["columnas"], ["Ticker", "Sector", "Veredicto", "Confluencia", "Precio"])

    def test_valores_no_validos(self):
        self.assertEqual(self.client.get("/api/portafolio", params={"marco": "9m"}).status_code, 404)
        self.assertEqual(self.client.get("/api/portafolio", params={"direccion": "x"}).status_code, 422)
        self.assertEqual(self.client.get("/api/portafolio", params={"max_por_sector": 9}).status_code, 422)

    def test_sin_velas_publicadas(self):
        self.mocks[0].return_value = (None, None)
        d = self.client.get("/api/portafolio").json()
        self.assertFalse(d["disponible"])
        self.assertIn("velas", d["motivo"])


if __name__ == "__main__":
    unittest.main()
