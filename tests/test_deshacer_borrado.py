"""↩️ Deshacer el último borrado de posiciones abiertas, y qué le pasa entretanto al portafolio guardado del que eran."""
from __future__ import annotations

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from api.main import app
from api.rutas.portafolio_seguimiento import le_queda
from nucleo import capturas_portafolio
from positions_manager import PositionManager, normalizar_condiciones_cierre
from tests.test_api_lectura import _env_aislado

FILAS = [{"Ticker": t, "Dirección": "Compra", "Peso óptimo": 50.0} for t in ("NVDA", "XOM")]


def _pos(ident, tk="NVDA", **k) -> dict:
    return {"id": ident, "ticker": tk, "direccion": "LONG", "estado": "ABIERTA", "marco": "1D", "cantidad": 4, "precio_entrada": 100.0, "sl": 90.0,
            "tp": 130.0, "entrada_ts": "2026-12-15T12:00:00-05:00", **k}  # fmt: skip


class TestDeshacerBorrado(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, _env_aislado(Path(tmp.name)), clear=False)
        env.start()
        self.addCleanup(env.stop)
        self.client = TestClient(app)
        self.captura = {"id": "p1", "creada": 1_798_000_000.0, "marco": "1D", "nombre": "Mi portafolio", "capital": 1000.0, "filas": FILAS,
                        "optimizacion": {"resultado": {"filas": FILAS}}}  # fmt: skip
        self.capturas = [self.captura]
        for nombre, falso in (("listar", lambda *a, **k: list(self.capturas)), ("ids_guardados", lambda: {c["id"] for c in self.capturas})):
            p = patch.object(capturas_portafolio, nombre, side_effect=falso)
            p.start()
            self.addCleanup(p.stop)

    def guardar(self, *ps):
        PositionManager.guardar_posiciones(list(ps))

    def por_id(self):
        return {p["id"]: p for p in PositionManager.cargar_posiciones()}

    def borrar(self, *ids):
        r = self.client.post("/api/posiciones/abiertas/eliminar", json={"ids": list(ids), "confirmar": True})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def deshacer(self, codigo=200):
        r = self.client.post("/api/posiciones/abiertas/deshacer-borrado", json={})
        self.assertEqual(r.status_code, codigo, r.text)
        return r.json()

    def ofrece(self):
        return self.client.get("/api/posiciones/vista").json()["borrado_deshacer"]

    def test_vuelve_tal_como_estaba_y_una_sola_vez(self):
        self.guardar(
            _pos("a", nota="mi nota", portafolio_id="p1", condiciones_cierre=normalizar_condiciones_cierre({"activa": True, "en_neutral": True}),
                 historial_scale_in=[{"ts": "2026-12-16T12:00:00-05:00", "cantidad": 1, "precio": 100.0, "precio_promedio": 100.0}]),
            _pos("a2", cantidad=9, estado="CERRADA", posicion_origen_id="a", portafolio_id="p1", pnl_usd_realizado=-10.0, precio_salida=99.0, salida_ts="2026-12-16T12:00:00-05:00"),
            _pos("b", "XOM", cantidad=1),
        )  # fmt: skip
        antes = self.por_id()
        self.assertIsNone(self.ofrece())
        r = self.borrar("a", "a2")
        self.assertEqual((r["eliminadas"], r["deshacer"], r["mensaje"]), (1, True, "🗑️ Borraste NVDA · 4 acciones."))
        self.assertEqual(set(self.por_id()), {"a2", "b"})
        self.assertEqual(self.ofrece(), "NVDA · 4 acciones")
        r = self.deshacer()
        self.assertEqual((r["mensaje"], r["aviso"]), ("↩️ Recuperaste NVDA · 4 acciones.", False))
        self.assertEqual(self.por_id(), antes)
        self.assertIsNone(self.ofrece())
        self.deshacer(404)
        # Borrar otra vez lo que ya no está no pisa nada.
        self.borrar("b")
        self.assertEqual(self.borrar("b")["eliminadas"], 0)
        self.assertEqual(self.ofrece(), "XOM · 1 acción")

    def test_si_no_se_puede_guardar_no_borra(self):
        self.guardar(_pos("a"))
        with patch("nucleo.posiciones_borradas.escribir_texto_atomico", side_effect=OSError("disco lleno")), self.assertRaises(OSError):
            self.borrar("a")
        self.assertIn("a", self.por_id())

    def test_el_portafolio_deja_de_contarla_y_al_deshacer_queda_igual(self):
        # Había subido por encima de su capital al promediar: aun así, al deshacer vuelve a ser suya.
        self.guardar(_pos("a", cantidad=11, portafolio_id="p1"), _pos("b", "XOM", cantidad=2, portafolio_id="p1"))
        self.assertEqual(le_queda(self.captura), 0.0)
        self.borrar("a")
        self.assertEqual(le_queda(self.captura), 800.0)
        self.assertFalse(self.deshacer()["aviso"])
        self.assertEqual(self.por_id()["a"]["portafolio_id"], "p1")

    def test_si_su_dinero_ya_se_uso_vuelve_sin_portafolio(self):
        self.guardar(_pos("a", cantidad=6, portafolio_id="p1"))
        self.borrar("a")
        self.guardar(_pos("n", "XOM", cantidad=8, portafolio_id="p1"))
        r = self.deshacer()
        self.assertTrue(r["aviso"])
        self.assertIn("NVDA ya no cabe en el capital de 💾 Mi portafolio", r["mensaje"])
        self.assertNotIn("portafolio_id", {k: v for k, v in self.por_id()["a"].items() if v})

    def test_avisa_si_la_volviste_a_apuntar(self):
        self.guardar(_pos("a"), _pos("otra"), _pos("f", ficticia=True))
        self.borrar("a")
        self.assertFalse(self.deshacer()["aviso"])  # «otra» ya estaba cuando la borraste.
        self.borrar("a")
        self.guardar(*self.por_id().values(), _pos("nueva"))
        self.assertIn("NVDA sale dos veces", self.deshacer()["mensaje"])
        self.assertEqual(len(self.por_id()), 4)


if __name__ == "__main__":
    unittest.main()
