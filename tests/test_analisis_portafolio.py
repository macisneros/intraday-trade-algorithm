"""Pruebas de los análisis de Portafolio: 🧠 Black-Litterman, 📊 comparar, 🔍 radiografía, ➕ candidatos, 🧪 prueba histórica,
📚 histórico de 5 años y 🏦 Altman Z. Sin red."""
from __future__ import annotations

from datetime import date
import os
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

from nucleo import analisis_portafolio as an
from nucleo import calendario_resultados, historico_largo, prueba_historica, solvencia
from nucleo import optimizar_portafolio as op
from tests.test_optimizar_portafolio import _activos, _cierres

LIMITES = {"periodo": "1a", "tasa_libre": 0.0, "peso_min": 0.0, "peso_max": 1.0, "max_sector": 1.0, "confianza": 0.95}
METAS = {"max_rendimiento": 0.2, "min_vol_rendimiento": 0.1}


class TestAnalisisPortafolio(unittest.TestCase):
    def setUp(self):
        rng = np.random.default_rng(11)
        n = 700
        self.mercado = rng.normal(5e-4, 0.01, n)
        ruido = rng.normal(0, 0.008, (n, 4))
        # A y B casi iguales; C medio mercado; D va por libre.
        a = 1.5 * self.mercado + ruido[:, 0]
        r = np.column_stack([a, a + ruido[:, 1] * 0.2, 0.5 * self.mercado + ruido[:, 2], ruido[:, 3] + 3e-4, self.mercado])
        self.tks = ["A", "B", "C", "D"]
        todos = _cierres(r, [*self.tks, "SPY"])
        self.spy = todos.pop("SPY")
        self.cierres = todos

    # --- 🧠 Black-Litterman ---

    def _bl(self, opiniones, veredictos=None, **kw):
        r = op.optimizar(_activos(self.tks, veredictos), self.cierres, objetivo="black_litterman", opiniones=opiniones, **{**LIMITES, **kw})
        return {f["Ticker"]: f for f in r["filas"]}, r

    def test_las_opiniones_mueven_lo_esperado_segun_la_confianza(self):
        base, r = self._bl([])
        self.assertIn("Sin opiniones", " ".join(r["avisos"]))
        self.assertIsNone(r["prueba"])
        # De partida, el reparto por igual gana la prima del mercado.
        self.assertAlmostEqual(np.mean([f["Rend. esperado"] for f in base.values()]), 5.5, places=6)
        dichos = []
        for c in (0.25, 0.5, 0.95):
            f, _ = self._bl([{"activo": "D", "contra": "", "rendimiento": 0.30, "confianza": c}])
            dichos.append(f["D"]["Rend. esperado"])
            self.assertGreater(f["D"]["Peso óptimo"], base["D"]["Peso óptimo"])
        self.assertTrue(base["D"]["Rend. esperado"] < dichos[0] < dichos[1] < dichos[2] < 30.0)
        self.assertAlmostEqual(dichos[1], (base["D"]["Rend. esperado"] + 30.0) / 2, places=6)

    def test_opinion_comparada_ventas_y_activos_que_faltan(self):
        f, r = self._bl([{"activo": "C", "contra": "D", "rendimiento": 0.10, "confianza": 0.99}, {"activo": "Z", "contra": "", "rendimiento": 1.0, "confianza": 0.5}])
        self.assertAlmostEqual(f["C"]["Rend. esperado"] - f["D"]["Rend. esperado"], 10.0, delta=0.5)
        self.assertIn("no está en el portafolio: Z", " ".join(r["avisos"]))
        # Creer que D baja favorece venderlo.
        f, r = self._bl([{"activo": "D", "contra": "", "rendimiento": -0.30, "confianza": 0.95}], {"D": "VENTA", "C": "VENTA"})
        self.assertGreater(f["D"]["Rend. esperado"], 20.0)
        self.assertIn("ventas sin opinión salen perdiendo: C.", " ".join(r["avisos"]))

    # --- 📊 Comparar ---

    def test_comparar_da_lo_mismo_que_optimizar(self):
        c = an.comparar(_activos(self.tks), self.cierres, metas=METAS, **LIMITES)
        claves = [f["clave"] for f in c["filas"]]
        self.assertEqual(set(claves), set(op.OBJETIVOS) - {"black_litterman"} | {"iguales"})
        por = {f["clave"]: f for f in c["filas"]}
        for o in ("sharpe", "min_cvar", "paridad_riesgo"):
            r = op.optimizar(_activos(self.tks), self.cierres, objetivo=o, **LIMITES)
            self.assertEqual({f["Ticker"]: f["Peso óptimo"] for f in r["filas"]}, por[o]["pesos"], o)
            self.assertAlmostEqual(r["prueba"]["optimo"]["rendimiento"], por[o]["Rend. no visto"], places=9)
            self.assertEqual(r["prueba"]["dias"], c["dias_no_vistos"])
        # La frontera sube de riesgo y de rendimiento, y ningún método queda por encima.
        x, y = np.array([[p["x"], p["y"]] for p in c["frontera"]]).T
        self.assertTrue((np.diff(x) > -1e-6).all() and (np.diff(y) > 0).all())
        for f in c["filas"]:
            self.assertLessEqual(f["Rend. anual"], np.interp(f["Volatilidad"], x, y) + 0.4, f["clave"])  # entre dos puntos la frontera se curva

    def test_comparar_incluye_opiniones_y_reparto_actual(self):
        activos = [{**a, "inversion": 100.0 * (k + 1)} for k, a in enumerate(_activos(self.tks))]
        op1 = [{"activo": "D", "contra": "", "rendimiento": 0.3, "confianza": 0.5}]
        c = an.comparar(activos, self.cierres, metas=METAS, opiniones=op1, **LIMITES)
        por = {f["clave"]: f for f in c["filas"]}
        self.assertEqual(por["actual"]["pesos"], {"A": 10.0, "B": 20.0, "C": 30.0, "D": 40.0})
        self.assertIsNone(por["black_litterman"]["Rend. no visto"])
        # Si los límites solo dejan un reparto no se repite once veces.
        c = an.comparar(activos[:2], self.cierres, metas=METAS, **{**LIMITES, "peso_max": 0.4})
        self.assertTrue(c["sin_margen"])
        self.assertEqual(([f["clave"] for f in c["filas"]], c["frontera"]), (["actual", "iguales"], []))

    def test_radiografia_y_prueba_con_un_reparto_sencillo(self):
        activos = [{**a, "inversion": 100.0 * (k + 1)} for k, a in enumerate(_activos(self.tks))]
        for objetivo, claves in (("iguales", ["iguales", "actual"]), ("mismo_riesgo", ["actual", "iguales"])):
            r = an.radiografia(activos, self.cierres, self.spy, objetivo=objetivo, meta=None, **LIMITES)
            self.assertEqual([f["clave"] for f in r["resumen"]], claves)
            with self.assertRaisesRegex(op.ErrorOptimizar, "Elige otro objetivo"):
                self._probar(activos=activos, objetivo=objetivo)

    # --- 🔍 Radiografía ---

    def test_radiografia(self):
        r = an.radiografia(_activos(self.tks, {"C": "VENTA"}), self.cierres, self.spy, objetivo="sharpe", meta=None, **LIMITES)
        por = {f["Ticker"]: f for f in r["filas"]}
        self.assertAlmostEqual(por["A"]["Beta"], 1.5, delta=0.15)
        self.assertAlmostEqual(por["C"]["Beta"], -0.5, delta=0.15)  # vendido: gana cuando el mercado baja
        self.assertAlmostEqual(por["D"]["Beta"], 0.0, delta=0.15)
        self.assertEqual([g["tickers"] for g in r["grupos"]], [["A", "B"]])
        iguales = r["resumen"][-1]
        self.assertAlmostEqual(iguales["Beta"], np.mean([f["Beta"] for f in r["filas"]]), places=6)
        self.assertAlmostEqual(iguales["Si el SPY cae 10 %"], -10 * iguales["Beta"], places=6)
        self.assertTrue(1.0 < iguales["Apuestas distintas"] < 4.0)
        c = r["correlaciones"]
        self.assertEqual(sorted(c["tickers"]), self.tks)
        self.assertEqual(abs(c["tickers"].index("A") - c["tickers"].index("B")), 1)
        sin = an.radiografia(_activos(self.tks), self.cierres, None, objetivo="sharpe", meta=None, **LIMITES)
        self.assertIsNone(sin["filas"][0]["Beta"])
        self.assertIn("No hay histórico del SPY", " ".join(sin["avisos"]))

    # --- ➕ Candidatos ---

    def test_candidatos(self):
        otros = _activos(["B", "D", "X"])
        r = an.candidatos(_activos(["A", "C"]), otros, self.cierres, periodo="1a", tasa_libre=0.0)
        self.assertEqual([f["Ticker"] for f in r["filas"]], ["D", "B"])  # el que va por libre, primero
        self.assertIn("🛡️", r["filas"][0]["Qué aporta"])
        self.assertIn("➖", r["filas"][1]["Qué aporta"])
        self.assertIn("X", " ".join(r["avisos"]))
        x = pd.DataFrame(self.cierres).pct_change().iloc[1:].tail(252)
        base = (x["A"] + x["C"]) / 2
        cambio = ((0.9 * base + 0.1 * x["D"]).std() - base.std()) * 252**0.5 * 100
        self.assertAlmostEqual(r["filas"][0]["Cambio de volatilidad"], cambio, places=6)

    def test_que_quitar(self):
        r = an.candidatos(_activos(["A", "B", "D"]), [], self.cierres, periodo="1a", tasa_libre=0.0)
        x = pd.DataFrame(self.cierres).pct_change().iloc[1:].tail(252)[["A", "B", "D"]]
        base = x.mean(axis=1)
        cambio = {t: (x.drop(columns=t).mean(axis=1).std() - base.std()) * 252**0.5 * 100 for t in x}
        quitar = {f["Ticker"]: f for f in r["quitar"]}
        # Sobra uno de los dos casi iguales; el que va por libre, no.
        self.assertTrue(quitar)
        self.assertNotIn("D", quitar)
        for t, f in quitar.items():
            self.assertAlmostEqual(f["Cambio de volatilidad"], cambio[t], places=6)
            self.assertLess(f["Cambio de volatilidad"], 0)
        # Cuenta lo que lleva cada uno: con casi todo en D, quitarlo a él es lo que cambia.
        pesos = [{**a, "inversion": 900.0 if a["ticker"] == "D" else 50.0} for a in _activos(["A", "B", "D"])]
        r = an.candidatos(pesos, [], self.cierres, periodo="1a", tasa_libre=0.0)
        base, sin_d = x["A"] * 0.05 + x["B"] * 0.05 + x["D"] * 0.9, (x["A"] + x["B"]) / 2
        esperado = (sin_d.std() - base.std()) * 252**0.5 * 100
        self.assertEqual("D" in {f["Ticker"] for f in r["quitar"]}, 1 - sin_d.std() / base.std() >= 0.01)
        for f in r["quitar"]:
            if f["Ticker"] == "D":
                self.assertAlmostEqual(f["Cambio de volatilidad"], esperado, places=6)
        # Con 2 no se puede quitar ninguno.
        self.assertEqual(an.candidatos(_activos(["A", "B"]), [], self.cierres, periodo="1a", tasa_libre=0.0)["quitar"], [])

    # --- 🧪 Prueba histórica ---

    def _probar(self, cierres=None, activos=None, **kw):
        args = {"objetivo": "min_volatilidad", "meta": None, "cada": "trimestre", "coste": 0.001, **LIMITES, "periodo": "6m", **kw}
        return prueba_historica.probar(activos or _activos(self.tks), cierres or self.cierres, self.spy, **args)

    def test_la_prueba_historica_no_ve_el_futuro(self):
        """Cambiar los precios a partir de un día no toca nada de lo anterior."""
        r = self._probar()
        corte = r["fechas"][300]
        otros = {t: s.where(s.index.strftime("%Y-%m-%d") < corte, s * np.linspace(1, 3, len(s))) for t, s in self.cierres.items()}
        d = self._probar(otros)
        for k in ("optimo", "iguales"):
            self.assertEqual(r["curvas"][k][:300], d["curvas"][k][:300])
            self.assertNotEqual(r["curvas"][k][300:], d["curvas"][k][300:])

    def test_la_prueba_historica_cuadra_a_mano(self):
        r = self._probar(coste=0.0)
        spy = self.spy.iloc[-r["dias"] - 1 :]
        self.assertAlmostEqual(r["curvas"]["spy"][-1], (spy.iloc[-1] / spy.iloc[0] - 1) * 100, places=1)
        por = {f["clave"]: f for f in r["filas"]}
        self.assertEqual(por["optimo"]["Comisiones"], 0.0)
        caro = {f["clave"]: f for f in self._probar(coste=0.01)["filas"]}
        self.assertLess(caro["optimo"]["Ganancia total"], por["optimo"]["Ganancia total"])
        self.assertAlmostEqual(caro["spy"]["Comisiones"], 1.0, places=6)  # solo la compra del primer día
        self.assertLess(por["optimo"]["Volatilidad"], por["iguales"]["Volatilidad"])
        self.assertGreater(self._probar(cada="mes")["cambios"], r["cambios"] * 2)

    def test_la_prueba_historica_deja_fuera_a_los_recientes_y_explica_lo_que_no_puede(self):
        corto = {**self.cierres, "D": self.cierres["D"].iloc[-300:]}
        r = self._probar(corto)
        self.assertEqual(r["activos"], ["A", "B", "C"])
        self.assertIn("D", r["avisos"][0])
        # Uno que dejó de actualizarse tampoco corta la prueba de los demás.
        parado = self._probar({**self.cierres, "D": self.cierres["D"].iloc[:-60]})
        self.assertEqual((parado["activos"], parado["hasta"]), (["A", "B", "C"], r["hasta"]))
        self.assertIn("Sin cierres recientes, no entran: D", parado["avisos"][0])
        for kw, texto in (({"objetivo": "black_litterman"}, "opiniones"), ({"activos": _activos(["A"])}, "al menos 2 activos")):
            with self.assertRaisesRegex(op.ErrorOptimizar, texto):
                self._probar(**kw)


class TestDescargas(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        for p in (
            patch.dict(os.environ, {"TRADING_MOTOR_DIR": self._tmp.name}),
            patch.object(calendario_resultados, "_descarga_habilitada", True),
            patch.dict(historico_largo._fallidos, clear=True),
            patch.dict(solvencia._fallidos, clear=True),
        ):
            p.start()
            self.addCleanup(p.stop)

    def test_historico_largo_una_descarga_al_dia(self):
        idx = pd.bdate_range(end="2026-12-23", periods=5, tz="America/New_York")
        hoy = date(2026, 12, 23)
        with patch.object(historico_largo, "_bajar", side_effect=lambda t: pd.Series([1.0, 2, 3, 4, 5], index=idx) if t == "A" else pd.Series(dtype=float)) as baja:
            s = historico_largo.cierres(["A", "MAL"], hoy=hoy)
            self.assertEqual((list(s), len(s["A"]), s["A"].index[-1]), (["A"], 4, date(2026, 12, 22)))  # sin el día en curso
            historico_largo.cierres(["A", "MAL"], hoy=hoy)
            self.assertEqual(baja.call_count, 2)
            baja.side_effect = OSError("sin red")
            self.assertEqual(len(historico_largo.cierres(["A"], hoy=date(2026, 12, 24))["A"]), 4)  # vale lo de ayer
            self.assertEqual(historico_largo.cierres(["A"], hoy=date(2027, 1, 15)), {})

    def test_sin_permiso_no_se_descarga(self):
        with (
            patch.object(calendario_resultados, "_descarga_habilitada", False),
            patch.object(historico_largo, "_bajar") as a,
            patch.object(solvencia, "_bajar") as b,
        ):
            self.assertEqual(historico_largo.cierres(["A"]), {})
            self.assertEqual(solvencia.solvencia(["A"]), {"A": {"z": None, "zona": "Sin datos"}})
            a.assert_not_called()
            b.assert_not_called()

    def test_altman_z(self):
        col = pd.Timestamp("2025-12-31")
        balance = pd.DataFrame({col: {"Total Assets": 1000, "Total Liabilities Net Minority Interest": 400, "Working Capital": 200, "Retained Earnings": 300}})
        cuentas = pd.DataFrame({col: {"EBIT": 100, "Total Revenue": 800}})
        info = {"quoteType": "EQUITY", "sector": "Technology", "marketCap": 1200, "currency": "USD", "financialCurrency": "USD"}
        # 1.2·0.2 + 1.4·0.3 + 3.3·0.1 + 0.6·3 + 0.8
        self.assertEqual(solvencia.calcular(info, balance, cuentas), {"z": 3.59, "zona": "🟢 Segura", "ejercicio": "2025-12-31"})
        self.assertEqual([solvencia.zona(z) for z in (3.0, 2.99, 1.81, 1.8)], ["🟢 Segura", "🟡 Dudosa", "🟡 Dudosa", "🔴 Riesgo alto"])
        for cambio, texto in (({"sector": "Financial Services"}, "financieras"), ({"quoteType": "ETF"}, "no es una empresa"), ({"financialCurrency": "TWD"}, "otra moneda"), ({"marketCap": None}, "Sin datos")):
            d = solvencia.calcular({**info, **cambio}, balance, cuentas)
            self.assertIsNone(d["z"])
            self.assertIn(texto, d["zona"])
        # Un dato que falta no se cuenta como cero.
        self.assertIsNone(solvencia.calcular(info, balance.drop("Retained Earnings"), cuentas)["z"])

    def test_altman_z_se_guarda_y_los_fallos_se_reintentan(self):
        with patch.object(solvencia, "_bajar", side_effect=lambda t: {"z": 4.0, "zona": "🟢 Segura"} if t == "A" else 1 / 0) as baja:
            self.assertEqual(solvencia.solvencia(["A", "B"]), {"A": {"z": 4.0, "zona": "🟢 Segura"}, "B": {"z": None, "zona": "Sin datos"}})
            solvencia.solvencia(["A", "B"])
            self.assertEqual(baja.call_count, 2)
            solvencia._fallidos.clear()
            solvencia.solvencia(["A", "B"])
            self.assertEqual(baja.call_count, 3)


if __name__ == "__main__":
    unittest.main()
