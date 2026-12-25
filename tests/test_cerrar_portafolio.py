"""🏁 Cerrar y reabrir un portafolio guardado: solo sin posiciones abiertas, y con su resultado quieto desde entonces."""
from __future__ import annotations

from datetime import date
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from api.main import app
from nucleo import capturas_portafolio, exportar_importar, seguimiento_portafolio as sp
from positions_manager import PositionManager
from tests.test_api_lectura import _env_aislado
from tests.test_seguimiento_portafolio import CIERRES, _captura, _pos

_PARAMS = {"objetivo": "sharpe", "periodo": "1y", "tasa_libre": 4, "peso_min": 0, "peso_max": 100, "max_sector": 100, "volatilidad_max": 15,
           "rendimiento_min": 10, "confianza": 95}  # fmt: skip
_VENTA = {"estado": "CERRADA", "precio_salida": 105.0, "pnl_usd_realizado": 50.0, "salida_ts": "2026-12-16T12:00:00-05:00"}


class TestCerrarPortafolio(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, _env_aislado(Path(tmp.name)), clear=False)
        env.start()
        self.addCleanup(env.stop)
        self.client = TestClient(app)
        self.a, self.b = self.guardar("Uno"), self.guardar("Dos")

    def guardar(self, nombre: str) -> str:
        filas = [{"Ticker": t, "Sector": "S", "Dirección": "Compra", "Peso óptimo": 50.0} for t in ("NVDA", "XOM")]
        resultado = {"columnas": ["Ticker", "Peso óptimo"], "filas": filas, "comparacion": [{"Reparto": "⚖️ Óptimo"}], "dias": 252,
                     "desde": "2025-12-15", "hasta": "2026-12-15"}  # fmt: skip
        periodo = next(iter(capturas_portafolio.optimizar_portafolio.PERIODOS))
        objetivo = next(iter(capturas_portafolio.optimizar_portafolio.TODOS))
        return capturas_portafolio.guardar({
            "nombre": nombre, "marco": "1D", "direccion": "Solo compras", "max_por_sector": 1, "filas": filas, "gestion": {"capital": 10_000.0},
            "optimizacion": {"params": {**_PARAMS, "objetivo": objetivo, "periodo": periodo}, "resultado": resultado},
        })["id"]  # fmt: skip

    def cerrar(self, ident: str, cerrado=True, codigo=200) -> dict:
        r = self.client.put(f"/api/portafolio/capturas/{ident}/cerrado", json={"cerrado": cerrado})
        self.assertEqual(r.status_code, codigo, r.text)
        return r.json()

    def lista(self, consulta="") -> list[dict]:
        return self.client.get(f"/api/portafolio/capturas{consulta}").json()["capturas"]

    def test_solo_se_cierra_sin_nada_abierto(self):
        PositionManager.guardar_posiciones([_pos("x", portafolio_id=self.b), _pos("y", portafolio_id=self.b, posicion_origen_id="x", **_VENTA)])
        c = next(c for c in self.lista() if c["id"] == self.b)
        self.assertEqual((c["abiertas"], c["vendidas"]), (["NVDA"], 1))
        antes = PositionManager.cargar_posiciones()
        self.assertIn("NVDA", self.cerrar(self.b, codigo=409)["detail"])
        self.assertNotIn("cerrado", next(c for c in self.lista() if c["id"] == self.b))
        self.assertEqual(PositionManager.cargar_posiciones(), antes)
        # Al cerrarla ya se puede. Las de otro portafolio y las ficticias no lo impiden.
        PositionManager.guardar_posiciones([_pos("x", portafolio_id=self.b, **_VENTA), _pos("z", portafolio_id=self.a), _pos("f", portafolio_id=self.b, ficticia=True)])
        self.cerrar(self.b)
        # El cerrado va detrás, aunque sea el más nuevo, también al pedirlos por páginas.
        self.assertEqual([c["id"] for c in self.lista()], [self.a, self.b])
        self.assertEqual([c["id"] for c in self.lista("?limite=1&desde=1")], [self.b])
        self.cerrar(self.b, False)
        self.assertEqual([c["id"] for c in self.lista()], [self.b, self.a])
        self.cerrar("nada", codigo=404)

    def test_cerrado_no_admite_cambios_hasta_reabrirlo(self):
        self.cerrar(self.b)
        cuando = self.lista()[1]["cerrado"]
        self.cerrar(self.b)
        self.assertEqual(self.lista()[1]["cerrado"], cuando)
        PositionManager.guardar_posiciones([_pos("x", portafolio_id=None)])
        ruta = f"/api/portafolio/capturas/{self.b}"
        pedir = lambda: [  # noqa: E731
            self.client.post(f"{ruta}/compras", json={"compras": [{"ticker": "NVDA", "acciones": 1, "precio": 100}]}).status_code,
            self.client.put(f"{ruta}/capital", json={"capital": 5000}).status_code,
            self.client.put(f"{ruta}/partes", json={"ticker": "NVDA", "partes": 2}).status_code,
            self.client.put(f"{ruta}/posiciones", json={"posicion": "x", "enlazar": True}).status_code,
        ]
        self.assertEqual(pedir(), [409] * 4)
        self.assertEqual(self.client.patch("/api/posiciones/x", json={"portafolio_id": self.b}).status_code, 409)
        self.assertEqual([p["id"] for p in self.client.get("/api/posiciones/vista").json()["portafolios"]], [self.a])
        # El nombre sí.
        self.assertEqual(self.client.put(f"{ruta}/nombre", json={"nombre": "Tres"}).status_code, 200)
        self.assertEqual((self.lista()[1]["nombre"], self.lista()[1]["cerrado"]), ("Tres", cuando))
        self.cerrar(self.b, False)
        self.assertEqual(pedir(), [200] * 4)

    def test_su_resultado_se_queda_en_la_ultima_venta(self):
        c = {**_captura(), "cerrado": "2026-12-18T10:00:00-05:00"}
        ops = [_pos("a", **_VENTA)]
        va = lambda c, ops, hoy=date(2027, 2, 1): sp.como_va(c, ops, CIERRES, CIERRES["SPY"], lambda t: None, 10_000.0, hoy)  # noqa: E731
        abierto, r = va(_captura(), ops), va(c, ops)
        # Un día después de guardarlo: 0.6 × +5 % + 0.4 × +2 %.
        self.assertEqual((r["plan"]["desde"], r["plan"]["hasta"], r["plan"]["dias"], r["plan"]["pct"], r["plan"]["spy"]), ("2026-12-15", "2026-12-16", 1, 3.8, 0.4))
        self.assertEqual((abierto["plan"]["pct"], "hasta" in abierto["plan"]), (8.0, False))
        self.assertEqual([m["mes"] for m in abierto["real"]["meses"]], ["2027-02", "2027-01", "2026-12"])
        self.assertEqual(([m["mes"] for m in r["real"]["meses"]], [a["ano"] for a in r["real"]["anos"]]), (["2026-12"], [2026]))
        self.assertEqual({k: r["real"][k] for k in ("usd", "pct", "spy")}, {k: abierto["real"][k] for k in ("usd", "pct", "spy")})
        # Sin ninguna operación, hasta el día en que se cerró; cerrado el mismo día, aún no hay nada que medir.
        self.assertEqual(va(c, [])["plan"]["hasta"], "2026-12-18")
        self.assertEqual(va({**c, "cerrado": "2026-12-15T17:00:00-05:00"}, [])["plan"]["dias"], 0)

    def test_si_vuelve_una_posicion_abierta_se_reabre(self):
        PositionManager.guardar_posiciones([_pos("x", portafolio_id=self.b, cantidad=2)])
        self.assertEqual(self.client.post("/api/posiciones/abiertas/eliminar", json={"ids": ["x"], "confirmar": True}).status_code, 200)
        self.cerrar(self.b)
        r = self.client.post("/api/posiciones/abiertas/deshacer-borrado", json={}).json()
        self.assertIn("vuelve a estar abierto", r["mensaje"])
        self.assertFalse(any(c.get("cerrado") for c in self.lista()))

    def test_viaja_cerrado_y_se_reabre_si_llega_algo_abierto(self):
        self.cerrar(self.b)
        solo = exportar_importar.exportar(["portafolios"])
        capturas_portafolio.borrar(self.b)
        exportar_importar.importar(solo, ["portafolios"], precios_de=lambda t: {})
        self.assertTrue(next(c for c in capturas_portafolio.listar() if c["id"] == self.b).get("cerrado"))
        PositionManager.guardar_posiciones([_pos("x", portafolio_id=self.b)])
        con = exportar_importar.exportar(["operaciones"])
        PositionManager.guardar_posiciones([])
        exportar_importar.importar(con, ["operaciones"], precios_de=lambda t: {})
        self.assertFalse(any(c.get("cerrado") for c in capturas_portafolio.listar()))


if __name__ == "__main__":
    unittest.main()
