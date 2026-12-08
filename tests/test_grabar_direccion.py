import os
import tempfile
import unittest
from unittest.mock import patch

from signal_history import (
    SignalHistoryManager,
    direccion_permitida_grabacion,
    normalizar_direccion_grabacion,
)
from test_retro_horario_cache import _cuadros_sinteticos, _datos_mtf_demo

VEREDICTOS = {"SPY": "NEUTRAL", "NVDA": "COMPRA", "AAPL": "VENTA"}


class TestGrabarDireccion(unittest.TestCase):
    def test_normalizar(self):
        self.assertEqual(normalizar_direccion_grabacion("Compras"), "Compras")
        self.assertEqual(normalizar_direccion_grabacion("Ventas"), "Ventas")
        self.assertEqual(normalizar_direccion_grabacion(None), "Ambos")
        self.assertEqual(normalizar_direccion_grabacion("xyz"), "Ambos")

    def test_direccion_permitida(self):
        self.assertTrue(direccion_permitida_grabacion("COMPRA", "Compras"))
        self.assertFalse(direccion_permitida_grabacion("VENTA", "Compras"))
        self.assertTrue(direccion_permitida_grabacion("VENTA", "Ventas"))
        self.assertFalse(direccion_permitida_grabacion("COMPRA", "Ventas"))
        self.assertTrue(direccion_permitida_grabacion("COMPRA", "Ambos"))
        self.assertTrue(direccion_permitida_grabacion("VENTA", "Ambos"))

    def _grabar(self, **kwargs):
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = os.path.join(tmp, "senales.csv")
            with patch.dict(os.environ, {"TRADING_SIGNALS_CSV": csv_path}):
                ind, est = _cuadros_sinteticos(tuple(VEREDICTOS), VEREDICTOS)
                n = SignalHistoryManager.registrar_senales_desde_cuadro(
                    cuadro_est=est,
                    marco="5m",
                    datos_mtf=_datos_mtf_demo(tuple(VEREDICTOS)),
                    cuadro_ind=ind,
                    grabar_activo=True,
                    **kwargs,
                )
                hist = SignalHistoryManager.cargar_historial()
                return n, set(hist["veredicto"].str.upper()) if not hist.empty else set()

    def test_solo_compras(self):
        n, dirs = self._grabar(direccion_grabacion="Compras")
        self.assertEqual(n, 1)
        self.assertEqual(dirs, {"COMPRA"})

    def test_solo_ventas_via_params(self):
        n, dirs = self._grabar(params={"grabar_direccion": "Ventas"})
        self.assertEqual(n, 1)
        self.assertEqual(dirs, {"VENTA"})

    def test_ambos_por_defecto(self):
        n, dirs = self._grabar()
        self.assertEqual(n, 2)
        self.assertEqual(dirs, {"COMPRA", "VENTA"})


if __name__ == "__main__":
    unittest.main()
