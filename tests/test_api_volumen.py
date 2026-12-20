"""Pruebas de `GET /api/volumen/{marco}` (pestaña 3️⃣ Volumen e Indicadores) con datos aislados."""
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
from api.rutas.volumen import unir_escaner_diagnostico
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
    idx = pd.date_range("2026-12-18 09:30", periods=30, freq="5min", tz="America/New_York")
    c = np.full(30, precio)
    df = pd.DataFrame({"Open": c, "High": c + 1, "Low": c - 1, "Close": c, "Volume": np.full(30, 1000.0)}, index=idx)
    df["RVOL"] = 2.0
    return df


CUADRO_IND = pd.DataFrame(
    [
        {"Ticker": "NVDA", "Marco": "5m", "Regimen": "TENDENCIA", "RSI_Val": 61.234, "Cierre_Vela_%": 75.0, "Precio": 1.0},
        {"Ticker": "AMD", "Marco": "5m", "Regimen": "RANGO", "RSI_Val": 40.0, "Cierre_Vela_%": 10.0, "Precio": 1.0},
        {"Ticker": "SOLO", "Marco": "5m", "Regimen": "RANGO", "RSI_Val": 50.0, "Cierre_Vela_%": 50.0, "Precio": 7.0},
    ]
)


class TestApiVolumen(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._env = patch.dict(os.environ, _env_aislado(Path(self._tmp.name)), clear=False)
        self._env.start()
        rutas_radar.limpiar_cache_radar()
        params = {"marco": "5m", "tickers": ["NVDA", "AMD"]}
        motor_estado.guardar_foto_config({"params": params, "estado_ui": {}, "firma_eval": "f", "ntfy_tema": "secreto"})
        intra = {tk: {"5m": _velas(p)} for tk, p in (("NVDA", 100.0), ("AMD", 50.0))}
        paquete = {"id": "p1", "tickers": list(intra), "intra": intra, "diario": {}}
        self._patches = [
            patch("api.rutas.volumen.leer_paquete_datos_vivo_seguro", return_value=({"id": "p1"}, paquete)),
            patch("api.rutas.volumen._cuadros_de_marco", return_value=(CUADRO_IND, pd.DataFrame(), "motor")),
        ]
        for p in self._patches:
            p.start()
        self.client = TestClient(app)

    def tearDown(self):
        for p in self._patches:
            p.stop()
        self._env.stop()
        self._tmp.cleanup()

    def test_une_escaner_y_diagnostico_por_ticker(self):
        d = self.client.get("/api/volumen/5m").json()
        self.assertTrue(d["disponible"], d)
        self.assertEqual([c["etiqueta"] for c in d["columnas_escaner"]][:3], ["Ticker", "Sesión", "Precio"])
        diag = {c["id"]: c for c in d["columnas_diagnostico"]}
        self.assertEqual(diag["RSI_Val"]["etiqueta"], "RSI")
        self.assertEqual(diag["Cierre_Vela_%"]["formato"], "%.0f%%")
        filas = {f["Ticker"]: f for f in d["filas"]}
        self.assertEqual(set(filas), {"NVDA", "AMD", "SOLO"})
        # El precio del escáner (vela actual) manda sobre el del diagnóstico; el ticker solo del diagnóstico conserva el suyo.
        self.assertEqual(filas["NVDA"]["Precio"], 100.0)
        self.assertEqual(filas["SOLO"]["Precio"], 7.0)
        self.assertEqual(filas["NVDA"]["Regimen"], "TENDENCIA")
        self.assertIsNone(filas["SOLO"]["RVOL_Actual"])
        self.assertNotIn("secreto", str(d))

    def test_marco_no_valido_y_sin_velas(self):
        self.assertEqual(self.client.get("/api/volumen/9m").status_code, 404)
        with patch("api.rutas.volumen.leer_paquete_datos_vivo_seguro", return_value=(None, None)):
            self.assertFalse(self.client.get("/api/volumen/5m").json()["disponible"])

    def test_union_sin_columna_ticker(self):
        unida, cols_scan, cols_diag = unir_escaner_diagnostico(pd.DataFrame({"X": [1]}), pd.DataFrame({"RSI_Val": [5.0]}))
        self.assertEqual(list(unida.columns), ["X", "RSI_Val"])
        self.assertEqual((cols_scan, cols_diag), (["X"], ["RSI_Val"]))


if __name__ == "__main__":
    unittest.main()
