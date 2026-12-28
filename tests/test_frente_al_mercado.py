"""📉 Posiciones y Diario frente al SPY (nucleo/frente_al_mercado.py) y 🎲 ¿ventaja o suerte? (nucleo/diario_metricas.py)."""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
import numpy as np
import pandas as pd

from api.main import app
from nucleo import frente_al_mercado as fm, motor_estado
from nucleo.diario_metricas import estadisticas, ventaja

DIAS = pd.bdate_range("2026-03-02", "2026-12-22", tz="America/New_York")


def _serie(r, inicio=100.0) -> pd.Series:
    return pd.Series(inicio * np.cumprod(1.0 + r), index=DIAS)


def _mercado():
    rng = np.random.default_rng(3)
    m = rng.normal(0.0005, 0.01, len(DIAS))
    ruido = lambda s: rng.normal(0, s, len(DIAS))  # noqa: E731
    comun = ruido(0.02)
    return {
        "SPY": _serie(m, 600.0),
        "DOBLE": _serie(2 * m),
        "CHIP1": _serie(m + comun),
        "CHIP2": _serie(m + comun + ruido(0.002)),
        "LIBRE": _serie(ruido(0.01)),
    }


class TestSiCae(unittest.TestCase):
    def setUp(self):
        self.c = _mercado()

    def _cae(self, *ps):
        return fm.si_cae([{"ticker": t, "direccion": d, "valor": v} for t, d, v in ps], self.c, self.c["SPY"])

    def test_beta_por_valor_y_ventas_al_reves(self):
        d = self._cae(("DOBLE", "LONG", 1000.0), ("SPY", "SHORT", 500.0))
        self.assertEqual(d["filas"], [{"ticker": "DOBLE", "beta": 2.0, "usd": -40.0}, {"ticker": "SPY", "beta": 1.0, "usd": 10.0}])
        self.assertEqual(d["usd"], -30.0)
        # Dos posiciones del mismo activo cuentan juntas; si se anulan, no queda nada que perder.
        self.assertEqual(self._cae(("DOBLE", "LONG", 500.0), ("DOBLE", "LONG", 500.0))["usd"], -40.0)
        self.assertIsNone(self._cae(("DOBLE", "LONG", 500.0), ("DOBLE", "SHORT", 500.0)))

    def test_avisa_de_las_que_se_mueven_parecido_salvo_si_van_al_reves(self):
        d = self._cae(("CHIP1", "LONG", 300.0), ("CHIP2", "LONG", 300.0), ("LIBRE", "LONG", 400.0))
        self.assertEqual([(set(g["tickers"]), g["peso"]) for g in d["parecidas"]], [({"CHIP1", "CHIP2"}, 60.0)])
        self.assertEqual(self._cae(("CHIP1", "LONG", 300.0), ("CHIP2", "SHORT", 300.0))["parecidas"], [])

    def test_sin_historial(self):
        self.c["NUEVA"] = self.c["LIBRE"].iloc[-20:]
        d = self._cae(("DOBLE", "LONG", 1000.0), ("NUEVA", "LONG", 1000.0), ("NADA", "LONG", 5.0))
        self.assertEqual((d["usd"], d["sin_datos"]), (-40.0, ["NUEVA", "NADA"]))
        self.assertIsNone(self._cae(("NUEVA", "LONG", 1000.0)))
        self.assertIsNone(fm.si_cae([], self.c, self.c["SPY"]))
        self.assertIsNone(fm.si_cae([{"ticker": "DOBLE", "direccion": "LONG", "valor": 1.0}], self.c, None))


class TestContraSpy(unittest.TestCase):
    SPY = pd.Series([100.0, 110.0, 99.0, 121.0], index=pd.to_datetime(["2026-12-14", "2026-12-15", "2026-12-16", "2026-12-18"]))

    def _crec(self, *ops, inicio=1000.0):
        return {
            "inicio": inicio,
            "puntos": [({"entrada_ts": e and f"{e}T10:00:00-05:00", "salida_ts": f"{s}T15:00:00-05:00"}, m) for e, s, m in ops],
        }

    def test_parte_de_la_vispera_y_mueve_lo_que_metes(self):
        # Entra con el cierre del 14 (víspera). El 17 no hay cierre: vale el del 16.
        d = fm.contra_spy(self._crec(("2026-12-15", "2026-12-15", 0.0), ("2026-12-16", "2026-12-17", 500.0), (None, "2026-12-18", 0.0)), self.SPY)
        self.assertEqual(d["puntos"], [1000.0, 1100.0, 1490.0, round(1490.0 * 121 / 99, 2)])
        self.assertAlmostEqual(d["pct"], 21.0)

    def test_cada_movimiento_en_su_dia_y_las_correcciones_desde_el_principio(self):
        from datetime import date

        # Entre el 1.º y el 2.º cierre: un depósito de 700 el 16 (su punto) y una corrección de −200 (desde el principio).
        crec = self._crec(("2026-12-15", "2026-12-15", 0.0), ("2026-12-16", "2026-12-17", 500.0), (None, "2026-12-18", 0.0))
        movs = [[], [(date(2026, 12, 16), 700.0, True), (date(2026, 12, 16), -200.0, False)], []]
        d = fm.contra_spy(crec, self.SPY, movs, [(date(2026, 12, 18), 100.0, True)], -200.0)
        tercero = round(1492.0 * 121 / 99, 2)
        self.assertEqual(d["puntos"], [800.0, 880.0, 1492.0, 1492.0, tercero, round(tercero + 100.0, 2)])
        self.assertAlmostEqual(d["pct"], 21.0)

    def test_sin_datos_no_compara(self):
        self.assertIsNone(fm.contra_spy(None, self.SPY))
        self.assertIsNone(fm.contra_spy(self._crec(("2026-12-14", "2026-12-15", 0.0)), self.SPY))  # sin víspera
        self.assertIsNone(fm.contra_spy(self._crec(("2026-12-15", "2026-12-30", 0.0)), self.SPY))  # cierres viejos
        self.assertIsNone(fm.contra_spy(self._crec(("2026-12-15", "2026-12-15", 0.0)), None))


class TestVentaja(unittest.TestCase):
    @staticmethod
    def _ops(xs, **extra):
        return [{"precio_entrada": 100.0, "cantidad": 1, "pnl_usd_realizado": float(x), **extra} for x in xs]

    def test_estados(self):
        rng = np.random.default_rng(1)
        ruido = rng.normal(0, 1, 40)
        ruido -= ruido.mean()
        v = ventaja(self._ops(ruido + 1.0))
        margen = 2.0227 * ruido.std(ddof=1) / 40**0.5
        self.assertEqual((v["unidad"], v["media"], v["estado"], v["faltan"]), ("%", 1.0, "ventaja", 0))
        self.assertAlmostEqual(v["margen"], margen, delta=0.006)
        self.assertEqual(ventaja(self._ops(ruido + 0.05))["estado"], "suerte")
        self.assertEqual(ventaja(self._ops(ruido - 1.0))["estado"], "pierde")

    def test_con_pocas_no_opina(self):
        v = ventaja(self._ops([1.0, 1.1, 0.9]))
        self.assertEqual((v["estado"], v["faltan"]), ("faltan", 17))
        self.assertIsNone(ventaja(self._ops([1.0]))["margen"])
        self.assertIsNone(ventaja([]))

    def test_en_r_solo_si_todas_tenian_stop(self):
        con = self._ops([2.0], r_realizado=1.5)
        self.assertEqual((ventaja(con)["unidad"], ventaja(con)["media"]), ("R", 1.5))
        self.assertEqual(ventaja(con + self._ops([1.0]))["unidad"], "%")

    def test_va_en_totales_y_grupos(self):
        e = estadisticas([{**p, "id": str(i), "ticker": "A", "direccion": "LONG"} for i, p in enumerate(self._ops([1.0, 3.0]))])
        self.assertEqual((e["totales"]["ventaja"]["media"], e["grupos"]["activo"][0]["ventaja"]["media"]), (2.0, 2.0))


class TestVistaFrenteAlSpy(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        env = {
            "TRADING_CONFIG_CSV": "user_config.csv", "TRADING_DB_PATH": "s.db", "TRADING_SIGNALS_CSV": "s.csv", "TRADING_MOTOR_DIR": ".motor",
            "TRADING_NTFY_DIR": ".ntfy", "TRADING_POSITIONS_JSON": "p.json", "TRADING_PRESETS_JSON": "pr.json", "TRADING_TICKER_CACHE_JSON": "tc.json",
        }
        self._env = patch.dict(os.environ, {k: str(base / v) for k, v in env.items()}, clear=False)
        self._env.start()
        c = _mercado()
        diario = {t: {"1D": pd.DataFrame({k: s for k in ("Open", "High", "Low", "Close")} | {"Volume": 1e6})} for t, s in c.items()}
        cerrada = {
            "ticker": "CHIP1", "estado": "CERRADA", "direccion": "LONG", "precio_entrada": 100.0, "precio_salida": 110.0, "cantidad": 10,
            "marco": "5m", "motivo_cierre": "Manual",
        }
        posiciones = [
            {"id": "a1", "ticker": "DOBLE", "estado": "ABIERTA", "direccion": "LONG", "precio_entrada": 100.0, "cantidad": 10, "marco": "1D", "entrada_ts": "2026-12-18T10:00:00-05:00"},
            {"id": "f1", "ticker": "LIBRE", "estado": "ABIERTA", "direccion": "LONG", "precio_entrada": 100.0, "cantidad": 10, "marco": "1D", "entrada_ts": "2026-12-18T10:00:00-05:00", "ficticia": True},
            {**cerrada, "id": "c1", "entrada_ts": "2026-12-15T10:00:00-05:00", "salida_ts": "2026-12-15T12:00:00-05:00", "pnl_usd_realizado": 100.0, "capital_cierre": {"antes": 10000.0, "orden": 1}},
            {**cerrada, "id": "c2", "ticker": "CHIP2", "entrada_ts": "2026-12-16T10:00:00-05:00", "salida_ts": "2026-12-17T12:00:00-05:00", "pnl_usd_realizado": 50.0, "capital_cierre": {"antes": 10100.0, "orden": 2}},
        ]
        Path(os.environ["TRADING_POSITIONS_JSON"]).write_text(json.dumps({"version": 1, "posiciones": posiciones}), encoding="utf-8")
        paquete = {"id": "x", "tickers": list(c), "intra": {}, "diario": diario}
        self._p = patch("api.lectura_segura.leer_paquete_datos_vivo_seguro", return_value=({"id": "x"}, paquete))
        self._p.start()
        self.spy = c["SPY"]

    def tearDown(self):
        self._p.stop()
        self._env.stop()
        self._tmp.cleanup()

    def _vista(self, marco, **params):
        motor_estado.guardar_foto_config({"params": {"marco": marco, "capital": 10150.0, "tickers": []}, "estado_ui": {}})
        r = TestClient(app).get("/api/posiciones/vista", params=params)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def test_sale_en_marcos_largos(self):
        d = self._vista("1D")
        # Solo la real: la ficticia no es dinero tuyo.
        self.assertEqual([f["ticker"] for f in d["caida_mercado"]["filas"]], ["DOBLE"])
        self.assertLess(d["caida_mercado"]["usd"], 0)
        self.assertFalse(d["caida_mercado"]["ficticias"])
        curva = d["diario"]["curva"]
        cierre = {t.date().isoformat(): v for t, v in self.spy.items()}
        esperado = round(10000.0 * cierre["2026-12-17"] / cierre["2026-12-14"], 2)
        self.assertAlmostEqual(curva[-1]["spy"], esperado, delta=0.01)
        self.assertEqual((curva[0]["spy"], curva[-1]["capital"], curva[-1]["fecha"]), (10000.0, 10150.0, "2026-12-17"))
        self.assertAlmostEqual(d["diario"]["capital"]["spy"]["diferencia"], 10150.0 - esperado, delta=0.01)

    def test_sin_reales_cuenta_las_ficticias(self):
        ruta = Path(os.environ["TRADING_POSITIONS_JSON"])
        d = json.loads(ruta.read_text(encoding="utf-8"))
        d["posiciones"] = [p for p in d["posiciones"] if p["id"] != "a1"]
        ruta.write_text(json.dumps(d), encoding="utf-8")
        c = self._vista("4h")["caida_mercado"]
        self.assertEqual((c["ficticias"], [f["ticker"] for f in c["filas"]]), (True, ["LIBRE"]))
        d["posiciones"] = [p for p in d["posiciones"] if p["estado"] == "CERRADA"]
        ruta.write_text(json.dumps(d), encoding="utf-8")
        self.assertIsNone(self._vista("4h")["caida_mercado"])

    def test_en_marcos_cortos_solo_el_diario_y_nunca_con_filtros(self):
        largo = self._vista("1D")["diario"]
        for marco in ("5m", "15m", "1h"):
            d = self._vista(marco)
            self.assertIsNone(d["caida_mercado"])
            self.assertEqual(d["diario"]["capital"]["spy"], largo["capital"]["spy"])
            self.assertEqual(d["diario"]["curva"], largo["curva"])
        d = self._vista("4h", tickers="CHIP1")
        self.assertNotIn("spy", d["diario"]["capital"])
        self.assertIsNotNone(d["caida_mercado"])


if __name__ == "__main__":
    unittest.main()
