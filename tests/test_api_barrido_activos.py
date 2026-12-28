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
        b = SimpleNamespace(rec=rec, atr=1.0, precio=100.0, medio=0.005)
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

    def test_varios_marcos_dan_lo_mismo_en_proceso_que_aqui(self):
        """`puntos_en_proceso` (barrido de otro marco) da lo mismo que calcularlo aquí y, sin procesos, lo calcula aquí."""
        ctx = SimpleNamespace(params_m={}, estado_ui={}, referencia={}, tk="AAPL")

        def evaluar(_p, _e, _r, _tk, precio):
            return {"Veredicto": "COMPRA" if precio >= 100.5 else "ESPERAR / NEUTRAL", "Score_Total": precio - 100}

        with patch.object(ba.vf, "velas_con_cierre", side_effect=lambda _c, p: ({}, p)), patch.object(ba.vf, "evaluar", side_effect=evaluar), \
                patch.object(ba.vf, "falta_confirmar", return_value=False), patch.object(ba.replay_paralelo, "habilitado", return_value=False):
            aqui = ba.puntos_y_cortes(ctx, [99.0, 100.0, 101.0, 102.0])
            en_proceso = ba.puntos_en_proceso(ctx, [99.0, 100.0, 101.0, 102.0])
        self.assertEqual(aqui, en_proceso)
        puntos, cortes = aqui
        self.assertEqual([(p, v, c) for p, v, c, _ in puntos],
                         [(99.0, "ESPERAR / NEUTRAL", -1.0), (100.0, "ESPERAR / NEUTRAL", 0.0), (101.0, "COMPRA", 1.0), (102.0, "COMPRA", 2.0)])
        self.assertEqual(list(cortes), [1])

    def test_el_grupo_de_procesos_no_se_cierra_mientras_otro_barrido_lo_usa(self):
        with patch.object(ba, "ProcessPoolExecutor") as grupo, patch.object(ba.threading, "Timer") as reloj:
            try:
                ba._procesos()
                ba._procesos()
                ba._cerrar_luego()
                reloj.assert_not_called()
                ba._cerrar_luego()
                reloj.assert_called_once()
            finally:
                ba.cerrar()
            grupo.assert_called_once()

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


class TestPrecioComun(unittest.TestCase):
    def test_todos_los_marcos_parten_del_mismo_precio_en_vivo(self):
        from api.rutas.grafico import con_precio_vivo

        vela = {"open": 100.0, "high": 101.0, "low": 99.0, "close": 100.5, "volume": 10.0}
        ctx = SimpleNamespace(tk="AAPL", ahora=object(), real=dict(vela), viva={**vela, "antiguedad_seg": 3}, ultimo=100.0)
        nuevo = con_precio_vivo(ctx, 101.4)
        self.assertEqual((nuevo.real["close"], nuevo.real["high"], nuevo.real["low"]), (101.4, 101.4, 99.0))
        self.assertEqual((nuevo.viva["close"], nuevo.viva["antiguedad_seg"], nuevo.ultimo), (101.4, 3, 100.0))
        self.assertEqual(ctx.real["close"], 100.5)  # El de aquí no se toca.
        # Un precio de otro momento (más de un 3 %), sin vela en vivo o en Replay: el de aquí.
        self.assertIs(con_precio_vivo(ctx, 110.0), ctx)
        self.assertEqual(con_precio_vivo(SimpleNamespace(**{**vars(ctx), "viva": None}), 101.0).real["close"], 100.5)
        self.assertEqual(con_precio_vivo(SimpleNamespace(**{**vars(ctx), "ahora": None}), 101.0).real["close"], 100.5)


if __name__ == "__main__":
    unittest.main()
