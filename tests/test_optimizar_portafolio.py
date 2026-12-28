"""Pruebas de ⚖️ Optimizar portafolio (`nucleo/optimizar_portafolio.py`): resultados conocidos, límites y avisos."""
from __future__ import annotations

import unittest

import numpy as np
import pandas as pd

from nucleo import optimizar_portafolio as op


def _cierres(r: np.ndarray, tickers: list[str]) -> dict[str, pd.Series]:
    dias = pd.bdate_range("2026-01-02", periods=len(r) + 1, tz="America/New_York")
    c = 100 * np.vstack([np.ones(r.shape[1]), np.cumprod(1 + r, axis=0)])
    return {t: pd.Series(c[:, k], index=dias) for k, t in enumerate(tickers)}


def _activos(tickers, veredictos=None, sectores=None, **extra) -> list[dict]:
    return [
        {"ticker": t, "veredicto": (veredictos or {}).get(t, "COMPRA"), "sector": (sectores or {}).get(t, f"S{t}"),
         "precio": 100.0, "inversion": None, **extra}
        for t in tickers
    ]  # fmt: skip


class TestOptimizarPortafolio(unittest.TestCase):
    def setUp(self):
        rng = np.random.default_rng(3)
        self.tks = ["A", "B", "C", "D"]
        mezcla = np.array([[1, 0, 0, 0], [0.5, 1.2, 0, 0], [0.2, 0.1, 0.8, 0], [0, 0.3, 0.2, 1.5]])
        self.r = rng.normal(size=(300, 4)) @ mezcla.T * 0.008 + np.array([8, 9, 6, 12]) * 1e-4
        self.cierres = _cierres(self.r, self.tks)
        self.mu, self.cov = self.r.mean(0) * 252, np.cov(self.r, rowvar=False) * 252

    def _pesos(self, tickers=None, cierres=None, **kw) -> tuple[np.ndarray, dict]:
        tickers = tickers or self.tks
        activos = kw.pop("activos", None) or _activos(tickers)
        r = op.optimizar(activos, cierres or self.cierres, **{"periodo": "2a", "peso_max": 1.0, "tasa_libre": 0.0, **kw})
        por = {f["Ticker"]: f["Peso óptimo"] / 100 for f in r["filas"]}
        w = np.array([por.get(t, 0.0) for t in tickers])
        self.assertAlmostEqual(w.sum(), 1.0, places=9)
        return w, r

    def test_coincide_con_las_formulas_conocidas(self):
        inv = np.linalg.inv(self.cov)
        for objetivo, x in (("min_volatilidad", inv @ np.ones(4)), ("sharpe", inv @ self.mu)):
            x = x / x.sum()
            self.assertGreater(x.min(), 0.01, "el caso de prueba debe tener la solución dentro de los límites")
            np.testing.assert_allclose(self._pesos(objetivo=objetivo)[0], x, atol=0.003, err_msg=objetivo)
        w, r = self._pesos(objetivo="paridad_riesgo")
        np.testing.assert_allclose([f["Aporte al riesgo"] for f in r["filas"]], 25.0, atol=0.4)

    def test_cada_objetivo_gana_en_lo_suyo(self):
        """Ningún otro objetivo ni miles de repartos al azar lo mejoran."""
        m = op._Muestra(self.r, 0.0, 0.95)
        azar = np.random.default_rng(5).dirichlet(np.ones(4), 5000)
        medidas = {
            "sharpe": m.sharpe, "sortino": m.sortino, "calmar": m.calmar, "max_diversificacion": m.diversificacion,
            "min_volatilidad": lambda W: -m.volatilidad(W), "min_cvar": lambda W: -m.cvar(W), "min_caida": lambda W: -m.caida(W),
        }  # fmt: skip
        self.assertEqual(
            set(op.OBJETIVOS) - set(medidas), {"max_rendimiento", "min_vol_rendimiento", "paridad_riesgo", "black_litterman"}
        )
        pesos = {o: self._pesos(objetivo=o)[0] for o in medidas}
        for o, f in medidas.items():
            mio = f(pesos[o][None, :])[0]
            rivales = np.vstack([azar, *[w[None, :] for w in pesos.values()]])
            self.assertGreaterEqual(mio, f(rivales).max() - 0.002 * abs(mio), o)

    def test_metas_de_volatilidad_y_rendimiento(self):
        vol_min = self._pesos(objetivo="min_volatilidad")[1]["comparacion"][0]
        meta = vol_min["Volatilidad"] * 1.2
        c = self._pesos(objetivo="max_rendimiento", meta=meta / 100)[1]["comparacion"][0]
        self.assertAlmostEqual(c["Volatilidad"], meta, delta=0.1)
        self.assertGreater(c["Rend. anual"], vol_min["Rend. anual"])
        d = self._pesos(objetivo="min_vol_rendimiento", meta=c["Rend. anual"] / 100)[1]["comparacion"][0]
        self.assertAlmostEqual(d["Volatilidad"], meta, delta=0.15)
        # Metas imposibles: lo más cerca que se puede, y se dice.
        _, r = self._pesos(objetivo="max_rendimiento", meta=0.01)
        self.assertIn("La volatilidad más baja", " ".join(r["avisos"]))
        w, r = self._pesos(objetivo="min_vol_rendimiento", meta=5.0)
        self.assertIn("El rendimiento más alto", " ".join(r["avisos"]))
        self.assertEqual(w.max(), 1.0)

    def test_respeta_los_limites(self):
        sectores = {"A": "Tec", "B": "Tec", "C": "Tec", "D": "Energía"}
        w, r = self._pesos(activos=_activos(self.tks, sectores=sectores), objetivo="min_volatilidad", peso_min=0.1, peso_max=0.5, max_sector=0.6)
        self.assertTrue((w >= 0.1 - 1e-9).all() and (w <= 0.5 + 1e-9).all())
        self.assertLessEqual(w[:3].sum(), 0.6 + 1e-9)
        self.assertEqual([a for a in r["avisos"] if "máximo" in a], [])
        # Límites que no pueden cumplirse: se aflojan lo justo y se avisa.
        w, r = self._pesos(objetivo="sharpe", peso_max=0.1)
        np.testing.assert_allclose(w, 0.25)
        self.assertIn("sube «Peso máx. por activo» por encima de 25 %", r["sin_margen"])
        w, r = self._pesos(activos=_activos(self.tks, sectores=dict.fromkeys(self.tks, "Tec")), objetivo="sharpe", max_sector=0.3)
        self.assertIn("máximo por sector tiene que ser al menos 100 %", " ".join(r["avisos"]))
        self.assertIsNone(r["sin_margen"])
        # El número que pide es el que hay que escribir, sin redondear de menos.
        tres = _activos(["A", "B", "C"])
        _, r = self._pesos(["A", "B", "C"], activos=tres, objetivo="sharpe", peso_max=0.333)
        self.assertIn("por encima de 33.34 %", r["sin_margen"])
        self.assertIsNone(self._pesos(["A", "B", "C"], activos=tres, objetivo="sharpe", peso_max=0.3334)[1]["sin_margen"])
        _, r = self._pesos(["A", "B", "C"], activos=tres, objetivo="sharpe", peso_min=0.34, peso_max=0.5)
        self.assertIn("«Peso mín. por activo» de 33.33 %", r["sin_margen"])
        _, r = self._pesos(activos=_activos(self.tks, sectores={**sectores, "C": "Energía"}), objetivo="sharpe", peso_min=0.2125, max_sector=0.4)
        self.assertIn("al menos 50 %", " ".join(r["avisos"]))
        # Límites que solo dejan un reparto: se dice cuál tocar.
        _, r = self._pesos(objetivo="sharpe", peso_min=0.25)
        self.assertIn("baja «Peso mín. por activo» de 25 %", r["sin_margen"])
        w, r = self._pesos(activos=_activos(self.tks, sectores=sectores), objetivo="sharpe", peso_max=0.2, max_sector=0.6)
        self.assertIn("«Peso máx. por activo»", r["sin_margen"])
        tres = {"A": "Tec", "B": "Energía", "C": "Salud"}
        _, r = self._pesos(["A", "B", "C"], activos=_activos(["A", "B", "C"], sectores=tres), objetivo="sharpe", max_sector=1 / 3)
        self.assertIn("sube «Peso máx. por sector»", r["sin_margen"])
        # «Sin sector» no es un sector: no se limitan juntos.
        _, r = self._pesos(activos=_activos(self.tks, sectores=dict.fromkeys(self.tks, "Sin sector")), max_sector=0.3)
        self.assertEqual([a for a in r["avisos"] if "sector" in a], [])

    def test_una_venta_gana_cuando_baja(self):
        r = self.r.copy()
        r[:, 3] = -np.abs(r[:, 3]) * 0.2
        cierres = _cierres(r, self.tks)
        compra = self._pesos(cierres=cierres)[0][3]
        venta, res = self._pesos(cierres=cierres, activos=_activos(self.tks, {"D": "VENTA"}))
        self.assertEqual(compra, 0.0)
        self.assertGreater(venta[3], 0.3)
        self.assertGreater(next(f for f in res["filas"] if f["Ticker"] == "D")["Rend. anual"], 0)

    def test_reparte_el_dinero_y_compara_con_los_sencillos(self):
        activos = [{**a, "inversion": 100.0 * (k + 1), "precio": 30.0} for k, a in enumerate(_activos(self.tks))]
        _, r = self._pesos(activos=activos, monto=1000.0)
        self.assertEqual([c["Reparto"] for c in r["comparacion"]], ["⚖️ Óptimo", "Mismo riesgo", "Pesos iguales"])
        por = {f["Ticker"]: f for f in r["filas"]}
        self.assertNotIn("Peso actual", por["D"])
        self.assertAlmostEqual(sum(f["Monto $"] for f in r["filas"]), 1000.0)
        for f in r["filas"]:
            self.assertEqual(f["Acciones"], int(f["Monto $"] / 30 + 1e-9))
        _, r = self._pesos(activos=activos, monto=1000.0, fraccionadas=True)
        self.assertLess(1000 - 30 * sum(f["Acciones"] for f in r["filas"]), 0.02)
        # Sin Stop conocido no hay reparto con el mismo riesgo.
        self.assertEqual([c["Reparto"] for c in self._pesos()[1]["comparacion"]], ["⚖️ Óptimo", "Pesos iguales"])

    def test_repartos_sencillos(self):
        """Ni miran el histórico ni usan los límites de peso, y no se comparan consigo mismos."""
        activos = [{**a, "inversion": 100.0 * (k + 1)} for k, a in enumerate(_activos(self.tks))]
        for objetivo, pesos, otro in (
            ("iguales", [0.25] * 4, ["Pesos iguales", "Mismo riesgo"]),
            ("mismo_riesgo", [0.1, 0.2, 0.3, 0.4], ["Mismo riesgo", "Pesos iguales"]),
        ):
            w, r = self._pesos(activos=activos, objetivo=objetivo, peso_max=0.2, max_sector=0.2)
            np.testing.assert_allclose(w, pesos, atol=1e-9)
            self.assertEqual([c["Reparto"] for c in r["comparacion"]], otro)
            self.assertEqual((r["prueba"], r["sin_margen"]), (None, None))
            self.assertNotIn("límite", " ".join(r["avisos"]).lower())
        activos[1]["inversion"] = None
        with self.assertRaisesRegex(op.ErrorOptimizar, "su Stop.* el de B"):
            self._pesos(activos=activos, objetivo="mismo_riesgo")

    def test_meses_de_la_cartera_entera(self):
        """Cada mes seguido de 2 años, con los pesos propuestos, aunque se optimice con 6 meses."""
        w, r = self._pesos(periodo="6m", peso_max=0.6)
        m, curva = r["meses"], np.append(1.0, np.cumprod(1 + self.r @ w))
        esperado = np.array([curva[i + 21] / curva[i] - 1 for i in range(len(curva) - 21)]) * 100
        self.assertEqual(len(esperado), 280)
        np.testing.assert_allclose([m["bajo"], m["medio"], m["alto"], m["peor"], m["mejor"]], [*np.percentile(esperado, (5, 50, 95)), esperado.min(), esperado.max()])
        t = m["tramos"]
        self.assertAlmostEqual(sum(x["pct"] for x in t), 100.0)
        self.assertTrue(t[0]["desde"] <= m["peor"] and esperado.max() < t[-1]["hasta"] and len(t) <= 26)
        for x in t:
            self.assertAlmostEqual(x["pct"], 100 * np.mean((esperado >= x["desde"]) & (esperado < x["hasta"])))
        # El que se queda a 0 % no acorta el histórico de los demás; el que tiene peso, sí.
        corto = {**self.cierres, "D": self.cierres["D"].iloc[-90:]}
        activos = _activos(self.tks)
        self.assertIsNone(op.meses_de(activos, corto, np.array([0.3, 0.3, 0.3, 0.1])))
        self.assertIsNotNone(op.meses_de(activos, corto, np.array([0.4, 0.3, 0.3, 0.0])))

    def test_la_prueba_no_ve_los_dias_en_que_se_mide(self):
        """Cambiar el final del histórico no cambia los pesos con los que se hace la prueba, solo el resultado."""
        corte = int(300 * 0.7)
        otra = self.r.copy()
        otra[corte:] = 0.001
        p = self._pesos(cierres=_cierres(otra, self.tks))[1]["prueba"]
        self.assertEqual(p["dias"], 90)
        self.assertAlmostEqual(p["optimo"]["rendimiento"], (1.001**90 - 1) * 100, places=6)
        self.assertAlmostEqual(p["optimo"]["rendimiento"], p["iguales"]["rendimiento"], places=6)

    def test_avisa_de_parecidos_y_de_activos_sin_historico(self):
        r = np.column_stack([self.r, self.r[:, 0] + np.random.default_rng(1).normal(size=300) * 1e-4])
        cierres = _cierres(r, [*self.tks, "A2"])
        cierres["NUEVA"] = cierres["A"].tail(20)
        _, res = self._pesos([*self.tks, "A2", "NUEVA", "NADA"], cierres, objetivo="paridad_riesgo")
        self.assertIn("no entran: NUEVA, NADA", res["avisos"][0])
        self.assertTrue(any("**A** y **A2** se mueven casi igual" in a for a in res["avisos"]), res["avisos"])

    def test_sin_datos_suficientes(self):
        for tickers in (["A"], ["A", "NADA"]):
            with self.assertRaisesRegex(op.ErrorOptimizar, "al menos 2 activos"):
                op.optimizar(_activos(tickers), self.cierres)
        viejo = self.cierres["A"].iloc[:-30].copy()
        viejo.index = viejo.index - pd.Timedelta(days=5000)
        with self.assertRaisesRegex(op.ErrorOptimizar, "solo comparten 29 días"):
            op.optimizar(_activos(["A", "B"]), {"A": pd.concat([viejo, self.cierres["A"].iloc[-30:]]), "B": self.cierres["B"]})

    def test_uno_que_dejo_de_actualizarse_no_acorta_a_los_demas(self):
        parado = {**self.cierres, "D": self.cierres["D"].iloc[:-60]}
        w, r = self._pesos(cierres=parado, objetivo="min_volatilidad")
        solos = self._pesos(["A", "B", "C"], objetivo="min_volatilidad")
        np.testing.assert_allclose(w[:3], solos[0])
        self.assertEqual((r["hasta"], r["dias"]), (solos[1]["hasta"], solos[1]["dias"]))
        self.assertRegex(r["avisos"][0], r"^Sin cierres recientes, no entran: D \(el último, del \d{4}-\d\d-\d\d\)\.$")
        # Unos festivos de diferencia no son estar parado.
        self.assertGreater(self._pesos(cierres={**self.cierres, "D": self.cierres["D"].iloc[:-5]}, objetivo="paridad_riesgo")[0][3], 0)

    def test_un_reparto_sencillo_incluye_a_los_recien_salidos(self):
        nueva = {**self.cierres, "D": self.cierres["D"].iloc[-10:]}
        w, r = self._pesos(cierres=nueva, objetivo="iguales", monto=1000.0)
        np.testing.assert_allclose(w, [0.25] * 4)
        d = next(f for f in r["filas"] if f["Ticker"] == "D")
        self.assertEqual((d["Volatilidad"], d["Monto $"], set(d)), (None, 250.0, set(r["filas"][0])))
        self.assertIn("entran en el reparto, pero no en las cifras: D", r["avisos"][0])
        self.assertIsNone(r["meses"])
        # Las cifras son las de los otros tres.
        self.assertAlmostEqual(r["comparacion"][0]["Volatilidad"], self._pesos(["A", "B", "C"], objetivo="iguales")[1]["comparacion"][0]["Volatilidad"])
        # Sin nada que medir, queda el reparto.
        w, r = self._pesos(cierres={"A": self.cierres["A"]}, objetivo="iguales")
        np.testing.assert_allclose(w, [0.25] * 4)
        self.assertEqual((r["dias"], r["comparacion"]), (0, [{"Reparto": "Pesos iguales"}]))

    def test_un_ratio_negativo_se_avisa(self):
        cierres = _cierres(self.r - 0.01, self.tks)
        self.assertTrue(any("ningún reparto supera" in a for a in self._pesos(cierres=cierres)[1]["avisos"]))


if __name__ == "__main__":
    unittest.main()
