"""Pruebas del 📏 Barrido de varios activos de las tablas del Radar (`GET /api/barrido/{marco}`)."""
from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from fastapi.testclient import TestClient

from api import barrido_activos as ba
from api.main import crear_app


class TestBarridoActivos(unittest.TestCase):
    def _senales(self, regla, precios):
        """`senales` con un veredicto que solo depende del precio; devuelve también cuántos evaluó."""
        vistos = []

        def evaluar(_p, _e, _r, _tk, precio):
            vistos.append(precio)
            return {"Veredicto": regla(precio)}

        ctx = SimpleNamespace(params_m={}, estado_ui={}, referencia={}, tk="AAPL")
        with patch.object(ba.vf, "velas_con_cierre", side_effect=lambda _c, p: ({}, p)), patch.object(ba.vf, "evaluar", side_effect=evaluar):
            return ba.senales(ctx, precios), len(vistos)

    def test_encuentra_donde_cambia_la_senal_sin_probarlo_todo(self):
        precios, paso = ba.precios_de(100.004, 1.17)
        self.assertEqual((len(precios), precios[0], precios[12], precios[-1], paso), (25, 98.8, 100.0, 101.2, 0.1))
        for centavos in range(9883, 10120, 7):
            corte = centavos / 100
            regla = lambda p, c=corte: "COMPRA" if p >= c - 1e-9 else "ESPERAR / NEUTRAL"  # noqa: E731
            (senal, cortes), evaluados = self._senales(regla, precios)
            self.assertEqual(senal, [ba.clase(regla(p)) for p in precios], corte)
            ((abajo, arriba),) = cortes.values()
            self.assertEqual((abajo, arriba), (round(corte - 0.01, 2), corte))
            self.assertLessEqual(evaluados, 13)

    def test_tramos_con_la_probabilidad_hasta_la_frontera(self):
        # Movimientos repartidos por igual entre -2 y +2 ATR: cada dólar pesa el 25 %.
        rec = (np.linspace(-2, 2, 40001), 1.0)
        b = SimpleNamespace(rec=rec, atr=1.0, precio=100.0)
        partes, fuera = ba.tramos(b, [99.0, 100.0, 101.0], ["VENTA", "ESPERAR", "ESPERAR"], {0: (99.6, 99.61)}, [-8.0, -1.0, 2.0])
        self.assertEqual([(t.veredicto, t.desde, t.hasta, t.conf_min, t.conf_max) for t in partes],
                         [("VENTA", 99.0, 99.6, -8.0, -8.0), ("ESPERAR", 99.61, 101.0, -1.0, 2.0)])
        self.assertAlmostEqual(partes[0].prob, 0.1525, delta=0.001)
        self.assertAlmostEqual(sum(t.prob for t in partes) + fuera, 1.0, delta=0.001)
        b.rec = None
        partes, fuera = ba.tramos(b, [99.0, 100.0], ["VENTA", "VENTA"], {})
        self.assertEqual((len(partes), partes[0].prob, fuera), (1, None, None))

    def test_los_esperar_van_juntos(self):
        (senal, cortes), _ = self._senales(lambda p: "ESPERAR (EXTENDIDO)" if p > 100 else "ESPERAR / NEUTRAL", [99.0, 100.0, 101.0, 102.0])
        self.assertEqual((senal, cortes), (["ESPERAR"] * 4, {}))

    def test_un_activo_barato_no_repite_precios(self):
        precios, paso = ba.precios_de(0.05, 0.01)
        self.assertEqual((len(precios), paso), (len(set(precios)), 0.01))
        self.assertGreater(precios[0], 0)

    def test_la_api_valida_la_lista_y_el_marco(self):
        cliente = TestClient(crear_app(), base_url="http://127.0.0.1:8600", client=("127.0.0.1", 5000))
        for mala in (" , ", "A" * 20, ",".join(f"T{i}" for i in range(201))):
            self.assertEqual(cliente.get("/api/barrido/5m", params={"tickers": mala}).status_code, 422, mala[:20])
        d = cliente.get("/api/barrido/1D", params={"tickers": "AAPL"}).json()
        self.assertFalse(d["disponible"])
        self.assertEqual(d["activos"], [])


if __name__ == "__main__":
    unittest.main()
