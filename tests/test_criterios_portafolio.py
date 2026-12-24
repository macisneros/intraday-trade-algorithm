"""Criterios con los que Portafolio elige qué activos entran cuando un sector tiene más de los que caben."""
import os
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

from nucleo import calendario_resultados, criterios_portafolio as cp, fundamentales, solvencia


def _cand(sectores: dict[str, str], ventas=()) -> list[dict]:
    return [{"Ticker": t, "Sector": s, "Dirección": "Venta" if t in ventas else "Compra"} for t, s in sectores.items()]


def _serie(r) -> pd.Series:
    return pd.Series(100 * np.cumprod(1 + np.asarray(r)), index=pd.bdate_range("2025-01-02", periods=len(r)))


class TestCriterios(unittest.TestCase):
    def setUp(self):
        rng = np.random.default_rng(3)
        ruido = rng.normal(0, 1, (300, 3))
        ruido = (ruido - ruido.mean(axis=0)) / ruido.std(axis=0)
        self.c = {
            "SUBE": _serie(0.002 + 0.02 * ruido[:, 0]),
            "CALMA": _serie(0.0002 + 0.004 * ruido[:, 1]),
            "BAJA": _serie(-0.002 + 0.02 * ruido[:, 2]),
        }
        self.cand = _cand({"SUBE": "Tec", "CALMA": "Tec", "BAJA": "Tec"})

    def _entran(self, criterio, cand=None, maximo=1, cierres=None):
        cand = cand or self.cand
        datos, motivos = cp.elegir(cand, self.c if cierres is None else cierres, maximo, criterio)
        self.assertEqual(set(datos), {x["Ticker"] for x in cand})
        return [x["Ticker"] for x in cand if x["Ticker"] not in motivos], datos, motivos

    def test_los_de_precio(self):
        for criterio, gana in (("volatilidad", "CALMA"), ("tendencia", "SUBE"), ("sharpe", "SUBE"), ("caida", "CALMA")):
            entran, datos, motivos = self._entran(criterio)
            self.assertEqual(entran, [gana], criterio)
            self.assertEqual(motivos["BAJA"], f"Ya hay 1 de Tec {cp.CRITERIOS[criterio].gana}")
        # Una venta cuenta al revés: la que baja pasa a tener la mejor tendencia.
        self.assertEqual(self._entran("tendencia", _cand({"SUBE": "Tec", "BAJA": "Tec"}, ventas=("SUBE", "BAJA")))[0], ["BAJA"])

    def test_una_cripto_no_deja_sin_datos_a_las_acciones(self):
        """Cotiza también en fin de semana: el último año se cuenta con los días de cada uno."""
        dias = pd.date_range("2025-01-02", periods=420)
        cripto = pd.Series(100 * np.cumprod(1 + np.random.default_rng(5).normal(0, 0.03, 420)), index=dias)
        cand = [*self.cand, {"Ticker": "BTC-USD", "Sector": "Sin sector", "Dirección": "Compra"}]
        for criterio in ("tendencia", "sharpe", "caida"):
            solas = self._entran(criterio)[1]
            con = self._entran(criterio, cand, cierres={**self.c, "BTC-USD": cripto})[1]
            for t, v in solas.items():
                self.assertIsNotNone(con[t], (criterio, t))
                self.assertAlmostEqual(con[t], v, delta=0.05 * abs(v) + 1)

    def test_formulas(self):
        n = 252
        r = pd.Series(np.tile([0.02, -0.01], n // 2))
        self.assertAlmostEqual(cp._de_precio("volatilidad", r), float(r.std()) * np.sqrt(252) * 100)
        self.assertAlmostEqual(cp._de_precio("sharpe", r), (0.005 * 252 - 0.04) / (float(r.std()) * np.sqrt(252)))
        self.assertAlmostEqual(cp._de_precio("caida", r), -1.0)
        # La tendencia no cuenta el último mes.
        plano = pd.Series([0.0] * (n - 21) + [0.05] * 21)
        self.assertAlmostEqual(cp._de_precio("tendencia", plano), 0.0)
        self.assertIsNone(cp._de_precio("tendencia", r.iloc[:100]))
        self.assertIsNotNone(cp._de_precio("volatilidad", r.iloc[:100]))

    def test_conjunto_une_volatilidad_y_correlacion(self):
        rng = np.random.default_rng(8)
        m, a, b = rng.normal(0, 0.01, (3, 300))
        # PEGADO va con el mercado; LOCO va por libre pero se mueve muchísimo; LIBRE va por libre y tranquilo.
        c = {"XOM": _serie(m), "PEGADO": _serie(m * 1.1), "LOCO": _serie(a * 6), "LIBRE": _serie(b)}
        sectores = {"XOM": "Energía", "PEGADO": "Tec", "LOCO": "Tec", "LIBRE": "Tec"}
        entran, datos, motivos = self._entran("conjunto", _cand(sectores), cierres=c)
        self.assertEqual(entran, ["XOM", "LIBRE"])
        self.assertAlmostEqual((datos["XOM"] + datos["LIBRE"]) / 2, 1.0)
        self.assertGreater(datos["LOCO"], datos["PEGADO"])
        self.assertEqual(motivos["LOCO"], "Ya hay 1 de Tec que añade menos riesgo al conjunto")
        # Solo por parecido, el que se mueve muchísimo no sería peor que el pegado.
        _, parecido, _ = self._entran("parecidos", _cand(sectores), cierres=c)
        self.assertLess(parecido["LOCO"], parecido["PEGADO"])

    def test_los_de_empresa_solo_comparan_dentro_del_sector(self):
        cand = _cand({"SUBE": "Tec", "CALMA": "Tec", "BAJA": "Tec", "B1": "Finanzas", "B2": "Finanzas"})
        z = {"SUBE": {"z": 2.0}, "CALMA": {"z": None}, "BAJA": {"z": 5.0}, "B1": {"z": None}, "B2": {"z": None}}
        cierres = {**self.c, "B2": self.c["SUBE"] * 1.0}
        with patch.object(solvencia, "solvencia", return_value=z):
            entran, datos, motivos = self._entran("solvencia", cand, cierres=cierres)
        # Los bancos no tienen Altman Z: entre ellos decide el parecido, y sin histórico se sale primero.
        self.assertEqual(entran, ["BAJA", "B2"])
        self.assertIsNone(datos["B2"])
        self.assertEqual(motivos["SUBE"], "Ya hay 1 de Tec con mejor Altman Z")
        self.assertIn("no hay dato (Altman Z)", motivos["CALMA"])
        self.assertIn("le falta histórico", motivos["B1"])

    def test_a_igualdad_de_dato_decide_el_parecido(self):
        f = {t: {"per": None, "dividendo": 0.0, "tamano": 5e9} for t in self.c}
        with patch.object(fundamentales, "fundamentales", return_value=f):
            entran, datos, motivos = self._entran("dividendo")
            self.assertEqual(len(entran), 1)
            self.assertTrue(all("con el mismo dato (Dividendo)" in m for m in motivos.values()))
            self.assertEqual(self._entran("tamano")[1]["SUBE"], 5.0)
        f = {"SUBE": {"roe": 5.0, "crecimiento": -3.0}, "CALMA": {"roe": 30.0, "crecimiento": 1.0}, "BAJA": {"roe": -9.0, "crecimiento": 40.0}}
        with patch.object(fundamentales, "fundamentales", return_value=f):
            self.assertEqual((self._entran("roe")[0], self._entran("crecimiento")[0]), (["CALMA"], ["BAJA"]))

    def test_varios_criterios_ganan_por_puesto_medio(self):
        f = {"SUBE": {"per": 10.0, "crecimiento": 1.0}, "CALMA": {"per": 12.0, "crecimiento": 30.0}, "BAJA": {"per": None, "crecimiento": 50.0}}
        with patch.object(fundamentales, "fundamentales", return_value=f):
            datos, motivos = cp.elegir_por(self.cand, self.c, 1, ("per", "crecimiento"))
        # Sin PER se va última en ese criterio; con el mismo puesto medio decide el parecido.
        self.assertEqual(datos["Puesto medio"], {"SUBE": 2.0, "CALMA": 2.0, "BAJA": 2.0})
        self.assertEqual(len(motivos), 2)
        self.assertTrue(all("mismo puesto medio" in m for m in motivos.values()))
        f["CALMA"]["per"] = 9.0
        with patch.object(fundamentales, "fundamentales", return_value=f):
            datos, motivos = cp.elegir_por(self.cand, self.c, 1, ("per", "crecimiento"))
        self.assertEqual((datos["Puesto medio"]["CALMA"], datos["PER"]["BAJA"]), (1.5, None))
        self.assertEqual(motivos, dict.fromkeys(("SUBE", "BAJA"), "Ya hay 1 de Tec con mejor puesto medio"))

    def test_un_criterio_sin_datos_en_el_sector_no_cuenta_en_el(self):
        cand = _cand({"SUBE": "Finanzas", "BAJA": "Finanzas", "CALMA": "Finanzas"})
        sin = {t: {"z": None} for t in self.c}
        with patch.object(solvencia, "solvencia", return_value=sin):
            datos, motivos = cp.elegir_por(cand, self.c, 1, ("solvencia", "tendencia"))
            self.assertEqual((set(motivos), datos["Puesto medio"]["SUBE"]), ({"CALMA", "BAJA"}, 1.0))
            # Sin ningún dato decide el parecido.
            with patch.object(fundamentales, "fundamentales", return_value={}):
                datos, motivos = cp.elegir_por(cand, self.c, 1, ("solvencia", "per"))
        self.assertEqual((set(datos["Puesto medio"].values()), len(motivos)), ({None}, 2))
        self.assertTrue(all("no hay datos" in m for m in motivos.values()))

    def test_varios_con_los_que_dependen_del_conjunto(self):
        for criterios in (("parecidos", "tendencia"), ("conjunto", "sharpe"), ("parecidos", "sharpe", "caida")):
            datos, motivos = cp.elegir_por(self.cand, self.c, 1, criterios)
            dentro = [t for t in self.c if t not in motivos]
            self.assertEqual(len(dentro), 1)
            # El que entra tiene el mejor puesto medio de los que se ven.
            self.assertEqual(datos["Puesto medio"][dentro[0]], min(datos["Puesto medio"].values()), criterios)
            self.assertEqual(cp.elegir_por(self.cand, self.c, 3, criterios)[1], {})
            self.assertEqual(cp.elegir_por([], {}, 1, criterios)[1], {})

    def test_leer(self):
        self.assertEqual((cp.leer("per, sharpe,per"), cp.leer("")), (("per", "sharpe"), ()))
        for mal in ("per,otro", "per,roe,sharpe,caida"):
            self.assertRaises(ValueError, cp.leer, mal)

    def test_si_caben_todos_entran_todos(self):
        for criterio in cp.CRITERIOS:
            with patch.object(solvencia, "solvencia", return_value={}), patch.object(fundamentales, "fundamentales", return_value={}):
                self.assertEqual(len(self._entran(criterio, maximo=3)[0]), 3)
                self.assertEqual(len(self._entran(criterio, maximo=1, cierres={})[0]), 1)
                self.assertEqual(cp.elegir([], {}, 1, criterio), ({}, {}))


class TestFundamentales(unittest.TestCase):
    def test_calculo(self):
        info = {"quoteType": "EQUITY", "trailingPE": 20.123, "currentPrice": 50.0, "dividendRate": 1.5, "marketCap": 9e9, "currency": "USD", "returnOnEquity": 0.253, "revenueGrowth": -0.04}
        self.assertEqual(fundamentales.calcular(info), {"per": 20.12, "dividendo": 3.0, "tamano": 9e9, "roe": 25.3, "crecimiento": -4.0})
        sin = fundamentales.calcular({**info, "trailingPE": -4, "dividendRate": None, "currency": "EUR", "returnOnEquity": None, "revenueGrowth": "x"})
        self.assertEqual(sin, {"per": None, "dividendo": 0.0, "tamano": None, "roe": None, "crecimiento": None})
        self.assertEqual(fundamentales.calcular({**info, "quoteType": "ETF"}), dict.fromkeys(("per", "dividendo", "tamano", "roe", "crecimiento")))

    def test_se_pide_una_vez_por_semana_y_solo_con_permiso(self):
        dato = {"per": 10.0, "dividendo": 1.0, "tamano": 1e9, "roe": 20.0, "crecimiento": 5.0}
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"TRADING_MOTOR_DIR": tmp}), patch.dict(
            fundamentales._fallidos, clear=True
        ), patch.object(fundamentales, "_bajar", side_effect=lambda t: dato if t == "A" else 1 / 0) as baja:
            with patch.object(calendario_resultados, "_descarga_habilitada", False):
                self.assertEqual(fundamentales.fundamentales(["A"]), {})
            baja.assert_not_called()
            with patch.object(calendario_resultados, "_descarga_habilitada", True):
                for _ in range(2):
                    self.assertEqual(fundamentales.fundamentales(["a", "MAL"]), {"A": dato})
            self.assertEqual(baja.call_count, 2)


if __name__ == "__main__":
    unittest.main()
