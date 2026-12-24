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
        d = self.client.get("/api/grafico/aapl/5m", params={"perfil_volumen": True, "n_velas": 200}).json()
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
        self.assertEqual(len(d["posiciones"]), 1)
        pos = d["posiciones"][0]
        self.assertEqual(
            {k: pos[k] for k in ("direccion", "ficticia", "entrada", "sl", "tp")},
            {"direccion": "LONG", "ficticia": False, "entrada": 110.0, "sl": 108.0, "tp": 114.0},
        )
        # Campos para el bloque «Tu operación» del gráfico básico.
        self.assertEqual(pos["id"], "a")
        self.assertEqual(pos["cantidad"], 1.0)
        self.assertTrue(pos["entrada_ts"])
        self.assertIn("marco", pos)

    def test_desde_hasta_solo_dibuja_las_velas_de_la_ventana(self):
        # Como Streamlit (`recortar_velas_visibles`): sin velas de sesiones anteriores a la izquierda.
        d = self.client.get("/api/grafico/AAPL/5m", params={"desde_fecha": "2026-12-18", "desde_hora": "09:30"}).json()
        self.assertEqual(len(d["velas"]), 78)
        hora = lambda t: pd.Timestamp(t, unit="s").strftime("%Y-%m-%d %H:%M")
        self.assertEqual(hora(d["velas"][0]["time"]), "2026-12-18 09:30")
        self.assertEqual(d["rango_desde_ts"], d["velas"][0]["time"])
        self.assertTrue(all(p["time"] >= d["velas"][0]["time"] for p in d["series"]["vwap"]))
        self.assertEqual(d["sesiones_disponibles"], ["2026-12-18", "2026-12-17"])  # el selector sigue ofreciendo todas
        d = self.client.get(
            "/api/grafico/AAPL/5m",
            params={"desde_fecha": "2026-12-17", "desde_hora": "10:00", "hasta_fecha": "2026-12-17", "hasta_hora": "11:00"},
        ).json()
        self.assertEqual([hora(d["velas"][0]["time"]), hora(d["velas"][-1]["time"])], ["2026-12-17 10:00", "2026-12-17 11:00"])
        self.assertEqual(len(d["velas"]), 13)

    def test_ventana_sin_velas_lo_dice(self):
        params = {"desde_fecha": "2026-12-18", "desde_hora": "10:02", "hasta_fecha": "2026-12-18", "hasta_hora": "10:04"}
        d = self.client.get("/api/grafico/AAPL/5m", params=params).json()
        self.assertEqual(len(d["velas"]), 120)
        self.assertIn("No hay velas de 5m", d["aviso_rango"])
        self.assertEqual(self.client.get("/api/grafico/AAPL/5m", params={"desde_fecha": "2026-12-18"}).json()["aviso_rango"], "")

    def test_sin_ventana_solo_las_ultimas_n_velas(self):
        # Como Streamlit (`df.tail(n_velas)`): velas, indicadores y votos cubren el mismo tramo.
        d = self.client.get("/api/grafico/AAPL/5m", params={"n_velas": 50, "inferior": "votos"}).json()
        self.assertEqual(len(d["velas"]), 50)
        self.assertEqual(len(d["series"]["vwap"]), 50)
        self.assertEqual(d["series"]["vwap"][0]["time"], d["velas"][0]["time"])
        self.assertEqual(d["sesiones_disponibles"], ["2026-12-18", "2026-12-17"])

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

    def test_barrido_rechaza_rangos_no_validos(self):
        url = "/api/grafico/AAPL/5m/barrido"
        for rango in ({"desde": 101, "hasta": 100, "paso": 1}, {"desde": 100, "hasta": 101, "paso": 0}, {"desde": 100, "hasta": 200, "paso": 0.01}, {"desde": 100}):
            self.assertEqual(self.client.get(url, params=rango).status_code, 422, rango)
        d = self.client.get("/api/grafico/AAPL/1D/barrido", params={"desde": 100, "hasta": 101, "paso": 0.5}).json()
        self.assertFalse(d["disponible"])
        self.assertEqual(d["puntos"], [])


if __name__ == "__main__":
    unittest.main()
