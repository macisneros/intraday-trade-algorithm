"""Pruebas de `GET /api/grafico/{ticker}/{marco}` (pestaña 4️⃣ Gráfico y Estructura) con datos aislados."""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd
from fastapi.testclient import TestClient

from api.main import app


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


def _velas(inicio: str, n: int, freq: str, base: float = 100.0) -> pd.DataFrame:
    idx = pd.date_range(inicio, periods=n, freq=freq, tz="America/New_York")
    c = base + np.arange(n) * 0.1
    df = pd.DataFrame(
        {"Open": c - 0.05, "High": c + 0.5, "Low": c - 0.5, "Close": c, "Volume": np.full(n, 1000.0)}, index=idx
    )
    df["Fecha"] = df.index.date
    df["VWAP"] = c
    df["VWAP_Upper_2"] = c + 1
    df["VWAP_Lower_2"] = c - 1
    df["EMA_9"] = c
    df["EMA_21"] = c
    df["ATR"] = 1.0
    df["SuperTrend"] = c - 1
    df["SuperTrend_Dir"] = np.where(np.arange(n) % 2 == 0, 1, -1)
    df["Squeeze_Mom"] = np.linspace(-1, 1, n)
    df["Squeeze_On"] = np.arange(n) % 3 == 0
    df.loc[df.index[0], "EMA_9"] = np.nan  # los huecos no se envían
    return df


class TestApiGrafico(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self._env = patch.dict(os.environ, _env_aislado(base), clear=False)
        self._env.start()
        dos_dias = pd.concat([_velas("2026-12-17 09:30", 78, "5min"), _velas("2026-12-18 09:30", 78, "5min", 108.0)])
        intra = {"AAPL": {"5m": dos_dias}}
        diario = {"AAPL": {"1D": _velas("2026-01-02", 200, "B"), "1W": _velas("2023-01-06", 150, "W-FRI")}}
        paquete = {"id": "p1", "tickers": ["AAPL"], "intra": intra, "diario": diario}
        self._p = patch(
            "api.rutas.grafico.leer_paquete_datos_vivo_seguro", return_value=({"id": "p1"}, paquete)
        )
        self.mock_paquete = self._p.start()
        Path(os.environ["TRADING_POSITIONS_JSON"]).write_text(
            json.dumps(
                {
                    "version": 1,
                    "posiciones": [
                        {"id": "a", "ticker": "AAPL", "estado": "ABIERTA", "direccion": "LONG", "precio_entrada": 110.0, "sl": 108.0, "tp": 114.0, "cantidad": 1},
                        {"id": "b", "ticker": "AAPL", "estado": "CERRADA", "direccion": "LONG", "precio_entrada": 90.0, "sl": 88.0, "tp": 94.0, "cantidad": 1},
                        {"id": "c", "ticker": "MSFT", "estado": "ABIERTA", "direccion": "LONG", "precio_entrada": 300.0, "sl": 290.0, "tp": 320.0, "cantidad": 1},
                    ],
                }
            ),
            encoding="utf-8",
        )
        self.client = TestClient(app)

    def tearDown(self):
        self._p.stop()
        self._env.stop()
        self._tmp.cleanup()

    def test_velas_indicadores_y_orb_en_5m(self):
        d = self.client.get("/api/grafico/aapl/5m", params={"perfil_volumen": True}).json()
        self.assertTrue(d["disponible"], d)
        self.assertEqual((d["ticker"], d["marco"], d["es_swing"]), ("AAPL", "5m", False))
        self.assertEqual(len(d["velas"]), 156)
        # Hora de Nueva York escrita como UTC: 09:30 NY → 09:30 en el reloj del gráfico.
        self.assertEqual(pd.Timestamp(d["velas"][0]["time"], unit="s").strftime("%H:%M"), "09:30")
        self.assertEqual(len(d["series"]["ema9"]), 154)  # un hueco al inicio de cada una de las dos sesiones
        self.assertEqual(len(d["series"]["supertrend_alcista"]) + len(d["series"]["supertrend_bajista"]), 156)
        self.assertIn("vwap_sup", d["series"])
        # ORB de la última sesión (09:30–09:44): 3 velas desde 108.0.
        self.assertAlmostEqual(d["orb_high"], 108.2 + 0.5)
        self.assertAlmostEqual(d["orb_low"], 108.0 - 0.5)
        self.assertIsNotNone(d["perfil"])
        self.assertIsNotNone(d["cierre_vela_ms"])
        self.assertEqual(d["posiciones"], [{"direccion": "LONG", "ficticia": False, "entrada": 110.0, "sl": 108.0, "tp": 114.0}])

    def test_marco_swing_sin_orb_ni_bandas(self):
        d = self.client.get("/api/grafico/AAPL/1D").json()
        self.assertTrue(d["es_swing"])
        self.assertIsNone(d["orb_high"])
        self.assertNotIn("vwap_sup", d["series"])
        self.assertIsNone(d["cierre_vela_ms"])
        self.assertFalse(d["niveles_htf_disponible"])
        self.assertIsNone(d["perfil"])

    def test_sin_datos_y_valores_no_validos(self):
        d = self.client.get("/api/grafico/ZZZZ/5m").json()
        self.assertFalse(d["disponible"])
        self.assertIn("ZZZZ", d["motivo"])
        self.assertEqual(self.client.get("/api/grafico/AAPL/9m").status_code, 404)
        self.assertEqual(self.client.get("/api/grafico/AAPL/5m", params={"n_velas": 1}).status_code, 422)
        self.mock_paquete.return_value = (None, None)
        self.assertFalse(self.client.get("/api/grafico/AAPL/5m").json()["disponible"])


if __name__ == "__main__":
    unittest.main()
