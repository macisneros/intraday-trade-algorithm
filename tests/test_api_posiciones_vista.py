"""Pruebas de la pestaña 6️⃣ (`/api/posiciones/vista`) con datos aislados."""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from api.main import app
from nucleo import motor_estado
from nucleo.posiciones_vista import alerta_salida, fila_cerrada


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


def _cerrada(pid, tk, salida, pnl, motivo="TP", setup="RUPTURA", ficticia=False):
    return {
        "id": pid, "ticker": tk, "estado": "CERRADA", "direccion": "LONG", "precio_entrada": 100.0, "precio_salida": 100.0 + pnl,
        "cantidad": 1, "sl": 99.0, "tp": 102.0, "entrada_ts": salida, "salida_ts": salida, "motivo_cierre": motivo,
        "setup": setup, "ficticia": ficticia, "pnl_usd_realizado": pnl, "pnl_pct_realizado": pnl, "r_realizado": pnl,
    }


class TestApiPosicionesVista(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._env = patch.dict(os.environ, _env_aislado(Path(self._tmp.name)), clear=False)
        self._env.start()
        motor_estado.guardar_foto_config(
            {"params": {"marco": "5m", "capital": 10000.0, "gestion_riesgo_activa": True, "favoritos_ejecucion": ["MSFT"]}, "estado_ui": {}, "ntfy_tema": "secreto"}
        )
        posiciones = [
            {"id": "a1", "ticker": "AAPL", "estado": "ABIERTA", "direccion": "LONG", "precio_entrada": 100.0, "sl": 98.0, "tp": 110.0, "cantidad": 10, "marco": "5m", "entrada_ts": "2026-12-18T10:00:00-05:00"},
            _cerrada("c1", "MSFT", "2026-12-15T11:00:00-05:00", 2.0),
            _cerrada("c2", "NVDA", "2026-12-16T11:00:00-05:00", -1.0, motivo="SL", setup="SQUEEZE"),
            _cerrada("c3", "NVDA", "2026-12-17T11:00:00-05:00", 3.0, ficticia=True),
        ]
        Path(os.environ["TRADING_POSITIONS_JSON"]).write_text(json.dumps({"version": 1, "posiciones": posiciones}), encoding="utf-8")
        self._p = patch("api.lectura_segura.leer_paquete_datos_vivo_seguro", return_value=(None, None))
        self._p.start()
        self.client = TestClient(app)

    def tearDown(self):
        self._p.stop()
        self._env.stop()
        self._tmp.cleanup()

    def test_vista_completa_sin_velas(self):
        d = self.client.get("/api/posiciones/vista").json()
        self.assertEqual([a["fila"]["Ticker"] for a in d["abiertas"]], ["AAPL"])
        self.assertEqual(d["kpis"][0]["titulo"], "Posiciones Abiertas")
        self.assertEqual(d["kpis"][0]["valor"], "1")
        di = d["diario"]
        self.assertEqual((di["total"], di["n_filtradas"]), (3, 3))
        self.assertEqual([f["fila"]["Ticker"] for f in di["filas"]], ["NVDA", "NVDA", "MSFT"])  # más recientes primero
        self.assertEqual(di["curva"][-1]["acumulado"], 4.0)
        self.assertEqual(di["filas"][1]["estilos"]["PnL $"], "color: #ef5350; font-weight: 700;")
        self.assertEqual(di["opciones_motivos"], ["SL", "TP"])
        self.assertEqual(di["favoritos"], ["MSFT"])
        self.assertNotIn("secreto", json.dumps(d))
        # PnL % total: lo ganado entre lo invertido (3 operaciones de $100), y sigue a los filtros.
        self.assertEqual((di["metricas"][0]["valor"], di["metricas"][0]["pct"]), ("+$4.00", "+1.33%"))
        self.assertEqual([m.get("pct") for m in di["metricas"]], ["+1.33%", "+1.67%", "-0.33%", None, None, None])
        solo = self.client.get("/api/posiciones/vista", params={"motivos": "SL"}).json()["diario"]["metricas"][0]
        self.assertEqual((solo["valor"], solo["pct"]), ("-$1.00", "-1.00%"))
        nada = self.client.get("/api/posiciones/vista", params={"tickers": "ZZZ"}).json()["diario"]["metricas"][0]
        self.assertIsNone(nada["pct"])

    def test_pnl_pct_cuenta_el_apalancamiento(self):
        from nucleo.posiciones_vista import fila_abierta, fila_cerrada, pct_sobre_puesto

        btc = {"ticker": "BTC-USD", "direccion": "LONG", "precio_entrada": 49278.29, "precio_salida": 49362.08, "cantidad": 3.0,
               "pnl_usd_realizado": 251.37, "pnl_pct_realizado": 0.17}
        self.assertEqual(fila_cerrada(btc)["PnL %"], "+0.17%")
        # Lo mismo que «PnL $» entre «Monto $»: 251.37 / 7,391.74; no el 0.17 redondeado por 20.
        self.assertEqual(fila_cerrada({**btc, "apalancamiento": 20.0})["PnL %"], "+3.40%")
        self.assertAlmostEqual(pct_sobre_puesto(-0.17, {**btc, "direccion": "SHORT", "apalancamiento": 20.0}, 49362.08), -3.40, places=2)
        abierta = {**btc, "precio_actual": 49278.29 * 0.99, "pnl_usd": -1478.35, "pnl_pct": -1.0, "mfe_pct": 0.5, "mae_pct": 1.0,
                   "velas_barridas": 3, "estado": "ABIERTA"}
        self.assertEqual((fila_abierta(abierta)["PnL %"], fila_abierta(abierta)["MFE / MAE"]), ("-1.00%", "+0.50% / -1.00%"))
        f = fila_abierta({**abierta, "apalancamiento": 20.0})
        self.assertEqual((f["PnL %"], f["MFE / MAE"]), ("-20.00%", "+10.00% / -20.00%"))

    def test_pnl_pct_total_pesa_por_dinero_invertido(self):
        from nucleo.diario_metricas import pct_ganancias_y_perdidas, pnl_pct_invertido

        def op(precio, cant, pnl):
            return {"precio_entrada": precio, "cantidad": cant, "pnl_usd_realizado": pnl}

        # Las partes de una venta escalonada suman igual que juntas; la que no tiene datos no cuenta.
        ops = [op(116.82, 192.29, 96.14), op(26.07, 424.5, 203.76), op(26.07, 423, 164.97)]
        self.assertAlmostEqual(pnl_pct_invertido(ops), 1.0433, places=3)
        self.assertAlmostEqual(pnl_pct_invertido([*ops, op(None, 10, 50), op(10, 5, None)]), 1.0433, places=3)
        self.assertIsNone(pnl_pct_invertido([]))
        # Ganancias y Pérdidas usan la misma base: suman el % de la Ganancia Neta.
        mezcla = [{**o, "id": str(i)} for i, o in enumerate([*ops, op(50, 10, -30)])]
        gan, per = pct_ganancias_y_perdidas(mezcla)
        self.assertGreater(gan, 0)
        self.assertLess(per, 0)
        self.assertAlmostEqual(gan + per, pnl_pct_invertido(mezcla))
        self.assertEqual(pct_ganancias_y_perdidas([]), (None, None))

    def test_filtros_del_diario(self):
        g = lambda **q: self.client.get("/api/posiciones/vista", params=q).json()["diario"]  # noqa: E731
        self.assertEqual(g(tipo="Solo reales")["n_filtradas"], 2)
        self.assertEqual(g(tipo="Solo ficticias")["n_filtradas"], 1)
        self.assertEqual(g(motivos=["SL"])["n_filtradas"], 1)
        self.assertEqual(g(tickers=["nvda"])["n_filtradas"], 2)
        self.assertEqual(g(usar_favoritos=True)["n_filtradas"], 1)
        # Por sector: con lo demás se combina, y los que no lo tienen son una opción más.
        self.assertEqual(g()["opciones_sectores"], ["Sin sector"])
        Path(os.environ["TRADING_TICKER_CACHE_JSON"]).write_text(
            json.dumps({"tickers": [], "sectores": {"NVDA": {"sector": "Tecnología", "t": 1}}}), encoding="utf-8")
        sec = g(sectores=["Tecnología"])
        self.assertEqual((sec["n_filtradas"], sec["total"], sec["opciones_sectores"]), (2, 3, ["Tecnología", "Sin sector"]))
        self.assertEqual((sec["metricas"][0]["valor"], sec["curva"][-1]["acumulado"]), ("+$2.00", 2.0))
        self.assertEqual([s["fila"]["Ops"] for s in sec["setups"]], [1, 1])
        self.assertEqual([f["fila"]["Ticker"] for f in g(sectores=["Sin sector"])["filas"]], ["MSFT"])
        self.assertEqual(g(sectores=["Sin sector", "Tecnología"])["n_filtradas"], 3)
        self.assertEqual(g(sectores=["Tecnología"], tipo="Solo reales", motivos=["SL"])["n_filtradas"], 1)
        self.assertEqual(g(sectores=["Tecnología"], usar_favoritos=True)["n_filtradas"], 0)
        r = g(periodo="Rango personalizado", desde="2026-12-17", hasta="2026-12-15")
        self.assertTrue(r["rango_invertido"])
        self.assertEqual(r["rango_txt"], "2026-12-15 → 2026-12-17")
        self.assertEqual(self.client.get("/api/posiciones/vista", params={"periodo": "x"}).status_code, 422)
        self.assertEqual(self.client.get("/api/posiciones/vista", params={"periodo": "Rango personalizado", "desde": "ayer"}).status_code, 422)

    def test_textos_compartidos(self):
        nivel, texto = alerta_salida(
            {"ticker": "AAPL", "direccion": "LONG", "evento_critico": "TP_TOCADO", "tp": 110.0, "tp_tocado_etq": "10:05",
             "tp_extremo_vela": 111.0, "tp_extremo": 111.0, "precio_actual": 109.0},
            "5m",
        )
        self.assertEqual(nivel, "success")
        self.assertIn("alcanzó tu **TP (\\$110.00)**", texto)
        self.assertEqual(fila_cerrada({**_cerrada("x", "MSFT", "", 1.0), "es_parcial": True})["Motivo"], "✂️ TP")


if __name__ == "__main__":
    unittest.main()
