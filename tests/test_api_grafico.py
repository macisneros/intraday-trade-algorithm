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

    def test_recorrido_de_la_sesion_frente_al_atr_diario_de_antes(self):
        from nucleo.grafico_calculos import recorrido_diario

        cinco = _velas("2026-12-18 09:30", 78, "5min", 108.0)
        fuera = _velas("2026-12-18 16:00", 3, "5min", 500.0)  # fuera de la sesión regular no cuenta
        dias = _velas("2026-11-02", 35, "B")  # hasta el 18 de diciembre
        dias.loc[dias.index[-1], "ATR"] = 99.0  # el de hoy tampoco
        r = recorrido_diario({"5m": pd.concat([cinco, fuera]), "1D": dias})
        self.assertEqual((r["atr_diario"], str(r["dia"])), (1.0, "2026-12-18"))
        self.assertAlmostEqual(r["maximo"] - r["minimo"], 8.7)
        self.assertIsNone(recorrido_diario({"5m": cinco}))
        d = self.client.get("/api/grafico/AAPL/5m").json()
        self.assertEqual((d["recorrido"]["dia"], d["recorrido"]["es_hoy"]), ("2026-12-18", False))

    def test_mejor_precio_desde_la_entrada(self):
        from nucleo.grafico_calculos import maximos_a_favor

        tz = "America/New_York"
        v5 = pd.DataFrame({"High": [109.0, 101.0, 103.0], "Low": [95.0, 99.0, 98.0]}, index=pd.DatetimeIndex(["2026-12-18 09:30", "2026-12-18 09:35", "2026-12-18 09:40"], tz=tz))
        v1 = pd.DataFrame({"High": [150.0, 120.0], "Low": [90.0, 97.0]}, index=pd.DatetimeIndex(["2026-12-16", "2026-12-17"], tz=tz))
        datos = {"5m": v5, "1D": v1}
        # La vela de la entrada no cuenta: parte de ella fue antes.
        entrada = pd.Timestamp("2026-12-18 09:30", tz=tz)
        (largo,), (corto,) = maximos_a_favor(datos, entrada, True), maximos_a_favor(datos, entrada, False)
        self.assertEqual((largo["precio"], largo["cuando"], largo["solo_dia"]), (103.0, v5.index[2], False))
        self.assertEqual(corto["precio"], 98.0)
        # Si las de 5m no llegan tan atrás, con las diarias de los días siguientes.
        (antigua,) = maximos_a_favor(datos, pd.Timestamp("2026-12-16 11:00", tz=tz), True)
        self.assertEqual((antigua["precio"], antigua["solo_dia"]), (120.0, True))
        self.assertEqual(maximos_a_favor(datos, v5.index[-1], True), [])
        # Una venta a las 09:42 parte en dos: su vela ya cuenta como de después. Y al cerrar, no cuenta la de la salida.
        venta = pd.Timestamp("2026-12-18 09:42", tz=tz)
        self.assertEqual([m["precio"] for m in maximos_a_favor(datos, entrada, True, [venta])], [101.0, 103.0])
        self.assertEqual([m["precio"] for m in maximos_a_favor(datos, entrada, True, [venta], venta)], [101.0])

    def test_niveles_por_dia_sin_mirar_el_futuro(self):
        from nucleo.grafico_calculos import niveles_por_dia

        tz = "America/New_York"
        idx = pd.DatetimeIndex(["2026-12-16", "2026-12-17", "2026-12-18"], tz=tz)
        diario = pd.DataFrame({"High": [10.0, 12.0, 99.0], "Low": [8.0, 9.0, 1.0]}, index=idx)
        v5 = pd.DataFrame({"Close": [11.0, 11.0, 11.0]}, index=pd.DatetimeIndex(["2026-12-17 15:55", "2026-12-18 09:30", "2026-12-18 09:35"], tz=tz))
        dias, ahora = niveles_por_dia(v5, diario, "5m", "", pd.Timestamp("2026-12-21").date())
        ayer = [{n["nombre"]: n["valor"] for n in d["niveles"]}["máx. de ayer"] for d in dias]
        self.assertEqual(ayer, [10.0, 12.0])
        self.assertEqual({n["nombre"]: n["valor"] for n in ahora}["máx. semana anterior"], 99.0)

    def test_vale_la_pena_solo_si_se_pide(self):
        self.assertIsNone(self.client.get("/api/grafico/AAPL/5m").json()["vale"])

    def test_operacion_cerrada_con_su_venta_parcial(self):
        comun = {"ticker": "AAPL", "estado": "CERRADA", "direccion": "LONG", "precio_entrada": 100.0, "entrada_ts": "2026-01-05T10:00:00-05:00"}
        posiciones = [
            {**comun, "id": "x", "cantidad": 6, "precio_salida": 103.0, "salida_ts": "2026-01-06T11:00:00-05:00"},
            {**comun, "id": "y", "cantidad": 4, "precio_salida": 102.0, "salida_ts": "2026-01-06T10:00:00-05:00", "es_parcial": True, "posicion_origen_id": "x"},
        ]
        Path(os.environ["TRADING_POSITIONS_JSON"]).write_text(json.dumps({"version": 1, "posiciones": posiciones}), encoding="utf-8")
        d = self.client.get("/api/grafico/AAPL/5m").json()
        self.assertEqual(d["posiciones"], [])
        c = d["operacion_cerrada"]
        self.assertEqual((c["id"], c["cantidad"]), ("x", 0.0))
        self.assertEqual([(v["precio"], v["cantidad"]) for v in c["ventas"]], [(102.0, 4.0), (103.0, 6.0)])
        self.assertEqual(c["cerrada_ts"], c["ventas"][-1]["time"])

    def test_fuerza_frente_al_spy_empieza_de_cero_cada_dia(self):
        from nucleo.grafico_calculos import fuerza_vs_spy

        idx = pd.DatetimeIndex(["2026-12-17 09:30", "2026-12-17 09:35", "2026-12-18 09:30"], tz="America/New_York")
        activo = pd.DataFrame({"Open": [100.0, 101.0, 200.0], "Close": [101.0, 103.0, 198.0]}, index=idx)
        spy = pd.DataFrame({"Open": [50.0, 50.0, 50.0], "Close": [50.0, 50.5, 49.75]}, index=idx)
        np.testing.assert_allclose(fuerza_vs_spy(activo, spy, False, "AAPL"), [1.0, 2.0, -0.5])
        np.testing.assert_allclose(fuerza_vs_spy(activo, spy, True, "AAPL").iloc[1], (103 / 101 - 1.01) * 100)
        np.testing.assert_allclose(fuerza_vs_spy(activo, None, False, "SPY"), [1.0, 3.0, -1.0])
        self.assertTrue(fuerza_vs_spy(activo, None, False, "AAPL").empty)

    def test_barrido_rechaza_rangos_no_validos(self):
        url = "/api/grafico/AAPL/5m/barrido"
        for rango in ({"desde": 101, "hasta": 100, "paso": 1}, {"desde": 100, "hasta": 101, "paso": 0}, {"desde": 100, "hasta": 200, "paso": 0.01}, {"desde": 100}):
            self.assertEqual(self.client.get(url, params=rango).status_code, 422, rango)
        d = self.client.get("/api/grafico/AAPL/1D/barrido", params={"desde": 100, "hasta": 101, "paso": 0.5}).json()
        self.assertFalse(d["disponible"])
        self.assertEqual(d["puntos"], [])


if __name__ == "__main__":
    unittest.main()
