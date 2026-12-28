"""Pruebas de la probabilidad de cierre del 📏 Barrido (4️⃣ Gráfico)."""
from __future__ import annotations

import unittest

import numpy as np
import pandas as pd

from nucleo import prob_cierre


def _datos(n_dias: int = 40, activos: int = 16) -> dict:
    """Paseo al azar: cada vela de 5m se mueve 1 ATR de desviación típica; la de las 09:30, 4."""
    rng = np.random.default_rng(7)
    idx = pd.DatetimeIndex(
        [d + pd.Timedelta(minutes=570 + 5 * k) for d in pd.bdate_range("2026-09-01", periods=n_dias, tz="America/New_York") for k in range(78)]
    )
    salida = {}
    for a in range(activos):
        mov = rng.normal(0, 1, len(idx)) * np.where(np.arange(len(idx)) % 78 == 0, 4.0, 1.0)
        cierre = 1000 + np.cumsum(mov)
        salida[f"T{a}"] = {"5m": pd.DataFrame({"Open": cierre - mov, "Close": cierre, "ATR": 1.0}, index=idx)}
    return salida


class TestProbCierre(unittest.TestCase):
    def setUp(self):
        self.muestra = prob_cierre.preparar(_datos())
        self.t = pd.Timestamp("2026-12-01 11:00", tz="America/New_York")

    def _dentro(self, ini: str, minutos: float, ancho: float) -> float:
        desde = pd.Timestamp(f"2026-12-01 {ini}", tz="America/New_York")
        rec = prob_cierre.recorrido(self.muestra, desde, desde + pd.Timedelta(minutes=minutos))
        return prob_cierre.entre(rec, 50 - ancho, 50 + ancho, 50.0, 1.0)

    def test_no_opina_sobre_la_direccion(self):
        rec = prob_cierre.recorrido(self.muestra, self.t, self.t + pd.Timedelta(minutes=5))
        self.assertAlmostEqual(prob_cierre.entre(rec, 48.5, 49.5, 50.0, 1.0), prob_cierre.entre(rec, 50.5, 51.5, 50.0, 1.0), delta=0.01)
        self.assertAlmostEqual(prob_cierre.entre(rec, 0, 50, 50.0, 1.0), 0.5, delta=0.01)
        self.assertAlmostEqual(prob_cierre.entre(rec, 0, 1000, 50.0, 1.0), 1.0)

    def test_menos_tiempo_menos_recorrido(self):
        # En una normal, ±1 desviación típica abarca el 68 %; a los 20 min la desviación se duplica (±0.5 → 38 %).
        self.assertAlmostEqual(self._dentro("11:00", 5, 1.0), 0.68, delta=0.05)
        self.assertAlmostEqual(self._dentro("11:00", 20, 1.0), 0.38, delta=0.05)
        self.assertGreater(self._dentro("11:03", 2, 1.0), 0.8)

    def test_la_apertura_usa_su_propia_muestra(self):
        self.assertLess(self._dentro("09:30", 5, 1.0), 0.3)
        self.assertAlmostEqual(self._dentro("09:35", 5, 1.0), 0.68, delta=0.05)

    def test_el_alcance_deja_fuera_lo_pedido(self):
        rec = prob_cierre.recorrido(self.muestra, self.t, self.t + pd.Timedelta(minutes=5))
        mitad = prob_cierre.alcance(rec, 1.0)
        # En una normal, el 99 % cae a menos de 2.58 desviaciones típicas.
        self.assertAlmostEqual(mitad, 2.58, delta=0.25)
        self.assertAlmostEqual(prob_cierre.entre(rec, 50 - mitad, 50 + mitad, 50.0, 1.0), 0.99, delta=0.005)
        self.assertIsNone(prob_cierre.alcance(None, 1.0))

    def test_sin_muestra_o_sin_tiempo_no_inventa(self):
        fin = self.t + pd.Timedelta(minutes=5)
        self.assertIsNone(prob_cierre.recorrido([], self.t, fin))
        # Sin tiempo por delante la vela ya cerró: cierra donde está el precio.
        cerrada = prob_cierre.recorrido(self.muestra, fin + pd.Timedelta(seconds=30), fin)
        self.assertEqual(prob_cierre.entre(cerrada, 49.99, 50.01, 50.0, 1.0), 1.0)
        self.assertEqual(prob_cierre.entre(cerrada, 50.01, 51, 50.0, 1.0), 0.0)
        rec = prob_cierre.recorrido(self.muestra, self.t, fin)
        self.assertIsNone(prob_cierre.entre(rec, 49, 51, 50.0, None))
        self.assertIsNone(prob_cierre.entre(None, 49, 51, 50.0, 1.0))
        self.assertEqual(prob_cierre.preparar(_datos(), antes_de=pd.Timestamp("2026-01-01", tz="America/New_York")), [])


if __name__ == "__main__":
    unittest.main()
