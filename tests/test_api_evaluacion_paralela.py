"""Pruebas del reparto entre procesos del Cuadro y de la muestra de Prob. Éxito (`api/evaluacion_paralela.py`)."""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
import unittest
from concurrent.futures import Future
from unittest.mock import patch

import numpy as np
import pandas as pd

from advisor.calibracion_probabilidad import CalibradorProbabilidad
from api import evaluacion_paralela as ep
from intraday_advisor import MultiTimeframeIntradayAdvisor


class _ProcesoFalso:
    """Ejecuta al momento, con su propia memoria como un proceso de verdad."""

    def __init__(self) -> None:
        self.memoria = {"envio": None, "datos": None}
        self.envios = 0

    def submit(self, tarea, *args) -> Future:
        self.envios += tarea is ep._w_datos
        fut: Future = Future()
        with patch.object(ep, "_W", self.memoria):
            try:
                fut.set_result(tarea(*args))
            except Exception as exc:
                fut.set_exception(exc)
        return fut

    def shutdown(self, **_k) -> None:
        pass


def _velas(semilla: int, n: int = 160) -> pd.DataFrame:
    azar = np.random.default_rng(semilla)
    idx = pd.date_range("2026-04-13 09:30", periods=n, freq="5min", tz="America/New_York")
    close = 100 + np.cumsum(azar.normal(0, 0.4, n))
    return pd.DataFrame(
        {"Open": close - 0.1, "High": close + 0.4, "Low": close - 0.4, "Close": close, "Volume": azar.uniform(5e3, 5e4, n)},
        index=idx,
    )


class TestEvaluacionParalela(unittest.TestCase):
    def setUp(self):
        self.tickers = ["TSLA", "SPY", "AAPL", "NVDA", "MSFT", "AMD", "META", "QQQ", "GOOG", "XOM"]
        self.datos = {t: {"5m": _velas(i)} for i, t in enumerate(self.tickers)}
        self.procesos = [_ProcesoFalso() for _ in range(3)]
        for p in (
            patch.dict(ep._POOL, {**ep._VACIO, "ejecutores": self.procesos, "listo": True}),
            patch.object(ep, "_cerrar_luego"),
            patch.object(ep.replay_paralelo, "habilitado", return_value=True),
        ):
            p.start()
            self.addCleanup(p.stop)
        self.advisor = MultiTimeframeIntradayAdvisor(umbral_veredicto=1.0)

    def test_cuadro_identico_y_en_el_orden_del_radar(self):
        # Orden escrito por el usuario, con un activo sin velas: ni alfabético ni el de los grupos.
        lista = ["XOM", "TSLA", "SINVELAS", "AAPL", "SPY", "NVDA", "GOOG", "MSFT", "AMD", "META", "QQQ"]
        ind, est = self.advisor.generar_tableros(self.datos, lista, marco="5m")
        ind_r, est_r = ep.evaluar(self.advisor, self.datos, lista, "5m")
        self.assertEqual(est_r["Ticker"].tolist(), [t for t in lista if t != "SINVELAS"])
        pd.testing.assert_frame_equal(ind, ind_r)
        pd.testing.assert_frame_equal(est, est_r)

    def test_muestra_de_prob_exito_identica(self):
        completa = CalibradorProbabilidad.generar_muestra_historica_desde_mtf(self.advisor, self.datos, marco="5m")
        repartida = ep.muestra_historica(self.advisor, self.datos, marco="5m")
        self.assertGreater(len(completa), 0)
        pd.testing.assert_frame_equal(completa, repartida)
        self.assertEqual(completa.attrs, repartida.attrs)

    def test_las_velas_se_mandan_una_vez_por_descarga(self):
        for _ in range(2):
            self.assertIsNotNone(ep.evaluar(self.advisor, self.datos, self.tickers, "5m"))
        self.assertEqual([p.envios for p in self.procesos], [1, 1, 1])
        nuevas = {**self.datos, "AAPL": {"5m": _velas(99)}}
        _, est = self.advisor.generar_tableros(nuevas, self.tickers, marco="5m")
        pd.testing.assert_frame_equal(est, ep.evaluar(self.advisor, nuevas, self.tickers, "5m")[1])
        self.assertEqual([p.envios for p in self.procesos], [2, 2, 2])

    def test_unas_velas_nuevas_a_mitad_no_mezclan_ni_cierran_los_procesos(self):
        real, veces = ep._w_evaluar, []

        def evaluar(envio, *a):
            veces.append(1)
            if len(veces) == 4:  # segunda tanda: otra petición ya mandó otras velas
                ep._POOL["envio"] += 1
                ep._w_datos(ep._POOL["envio"], {})
            return real(envio, *a)

        with patch.object(ep, "_w_evaluar", evaluar), patch.object(ep, "_POR_TANDA", 2):
            self.assertIsNone(ep.evaluar(self.advisor, self.datos, self.tickers, "5m"))
        self.assertIsNotNone(ep._POOL["ejecutores"])

    def test_si_algo_falla_o_hay_pocos_activos_no_reparte(self):
        pocos = {t: self.datos[t] for t in self.tickers[:5]}
        self.assertIsNone(ep.evaluar(self.advisor, pocos, self.tickers[:5], "5m"))
        self.procesos[1].memoria = {}
        with patch.object(ep, "_w_datos", side_effect=MemoryError):
            self.assertIsNone(ep.evaluar(self.advisor, self.datos, self.tickers, "5m"))
        self.assertIsNone(ep._POOL["ejecutores"])


@unittest.skipIf(sys.platform == "win32", "usa señales POSIX")
class TestCierreDeGolpe(unittest.TestCase):
    def test_los_procesos_auxiliares_terminan_con_la_app(self):
        codigo = (
            "import os, time\n"
            "from concurrent.futures import ProcessPoolExecutor\n"
            "from api import replay_paralelo as rp\n"
            "ej = ProcessPoolExecutor(max_workers=1, initializer=rp._w_inicio)\n"
            "print(ej.submit(os.getpid).result(), flush=True)\n"
            "time.sleep(60)\n"
        )
        app = subprocess.Popen([sys.executable, "-c", codigo], stdout=subprocess.PIPE, text=True)
        auxiliar = int(app.stdout.readline())
        os.kill(auxiliar, 0)  # está vivo
        app.send_signal(signal.SIGKILL)
        app.wait()
        app.stdout.close()
        limite = time.monotonic() + 10
        while time.monotonic() < limite:
            try:
                os.kill(auxiliar, 0)
            except ProcessLookupError:
                return
            time.sleep(0.05)
        os.kill(auxiliar, signal.SIGKILL)
        self.fail("El proceso auxiliar siguió vivo sin la app.")


if __name__ == "__main__":
    unittest.main()
