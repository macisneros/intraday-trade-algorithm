"""Pruebas de las esperas: turnos de los cálculos de la API y descargas cuando Yahoo no responde."""
from __future__ import annotations

import threading
import unittest
from unittest.mock import patch

import pandas as pd

import market_data
from api import evaluacion_paralela as ep
from api import turnos
from market_data import YFinanceMultiTimeframeHandler as Yahoo

LISTA = [f"T{i}" for i in range(12)]


def _velas(tickers) -> pd.DataFrame:
    idx = pd.date_range("2026-12-22 14:30", periods=3, freq="5min", tz="UTC", name="Datetime")
    fila = pd.DataFrame({c: [1.0, 2.0, 3.0] for c in ("Open", "High", "Low", "Close", "Volume")}, index=idx)
    return pd.concat({t: fila for t in tickers}, axis=1)


class TestTurnos(unittest.TestCase):
    def test_lo_que_se_espera_pasa_delante_y_lo_de_fondo_termina_despues(self):
        turno, orden, empezado, esperando = turnos.Turno(), [], threading.Event(), threading.Event()

        def fondo():
            with turno:
                orden.append("fondo empieza")
                empezado.set()
                if len(orden) == 1:
                    esperando.wait(5)
                    for _ in range(500):  # tandas: hasta que haya alguien esperando
                        turnos.ceder_si_esperan()
                        threading.Event().wait(0.01)
                orden.append("fondo acaba")

        def pantalla():
            esperando.set()
            with turno:
                orden.append("pantalla")

        a = threading.Thread(target=turnos.en_fondo, args=(fondo,))
        a.start()
        self.assertTrue(empezado.wait(5))
        b = threading.Thread(target=pantalla)
        b.start()
        a.join(10)
        b.join(10)
        self.assertEqual(orden, ["fondo empieza", "pantalla", "fondo empieza", "fondo acaba"])

    def test_ceder_no_se_confunde_con_un_fallo_y_lo_que_se_espera_nunca_cede(self):
        with patch.object(turnos, "_esperando", 1):
            turnos.ceder_si_esperan()  # no es de fondo
            veces = []

            def calcular():
                veces.append(1)
                if len(veces) > 1:
                    return "hecho"
                try:
                    turnos.ceder_si_esperan()
                except Exception:
                    self.fail("se tomó por un fallo del cálculo")

            self.assertEqual(turnos.en_fondo(calcular), "hecho")
        self.assertFalse(turnos.es_fondo())

    def test_un_error_suelta_el_turno(self):
        turno = turnos.Turno()
        with self.assertRaises(ValueError), turno:
            raise ValueError
        with turno:
            pass

    def test_sin_reparto_no_se_esperan_procesos(self):
        with patch.object(ep.replay_paralelo, "habilitado", return_value=False), patch.object(ep.time, "sleep") as dormir:
            ep.esperar_procesos(50)
            ep.esperar_procesos(2)
        dormir.assert_not_called()


class TestYahooSinRespuesta(unittest.TestCase):
    def setUp(self):
        self.reloj, self.pedidos = 0.0, []
        for p in (
            patch.object(market_data.time, "monotonic", side_effect=lambda: self.reloj),
            patch.object(market_data.time, "sleep"),
            patch.object(market_data.yf, "download", side_effect=self._descargar),
        ):
            p.start()
            self.addCleanup(p.stop)
        self.responde = lambda tks: False

    def _descargar(self, tickers, **_k):
        self.pedidos.append(list(tickers))
        if self.responde(tickers):
            return _velas(tickers)
        self.reloj += 10
        return pd.DataFrame()

    def test_si_no_responde_no_se_piden_todos_uno_a_uno(self):
        with patch.object(market_data.yf, "Ticker") as suelto:
            self.assertEqual(Yahoo().descargar_intradia_mtf(LISTA, incluir_spy=False), {})
        suelto.assert_not_called()
        self.assertEqual([len(p) for p in self.pedidos], [12, 12, 1, 1])

    def test_un_fallo_suelto_se_arregla_repitiendo_el_lote(self):
        self.responde = lambda tks: len(self.pedidos) == 2
        raw = Yahoo._descargar_lote_yf(LISTA, "5d", "5m")
        self.assertEqual(sorted(raw.columns.get_level_values(0).unique()), sorted(LISTA))
        self.assertEqual(len(self.pedidos), 2)

    def test_si_solo_falla_el_lote_se_descargan_todos_uno_a_uno(self):
        self.responde = lambda tks: len(tks) == 1
        raw = Yahoo._descargar_lote_yf(LISTA, "5d", "5m")
        for t in LISTA:
            self.assertEqual(len(Yahoo._extraer_df_ticker(raw, t, False)), 3)
        self.assertEqual(len(Yahoo._descargar_lote_yf(LISTA, "2y", "1d", usar_threads=False)), 3)


if __name__ == "__main__":
    unittest.main()
