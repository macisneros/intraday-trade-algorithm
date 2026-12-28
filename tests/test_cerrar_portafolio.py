"""🏁 Cerrar y reabrir un portafolio guardado: solo sin posiciones abiertas, y con su resultado quieto desde entonces."""
from __future__ import annotations

from datetime import date
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
import pandas as pd

from api.main import app
from nucleo import capturas_portafolio, exportar_importar, historico_largo, seguimiento_portafolio as sp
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
        # Portafolio solo pide los que siguen en marcha; el Diario, el detalle de uno.
        r = self.client.get("/api/portafolio/capturas?abiertos=true").json()
        self.assertEqual(([c["id"] for c in r["capturas"]], r["total"], r["cerrados"]), ([self.a], 1, 1))
        self.assertEqual([c["id"] for c in self.lista(f"?ident={self.b}")], [self.b])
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
            self.client.put(f"{ruta}/volver", json={"ticker": "NVDA"}).status_code,
            self.client.put(f"{ruta}/posiciones", json={"posicion": "x", "enlazar": True}).status_code,
            self.client.put(f"{ruta}/nombre", json={"nombre": "Tres"}).status_code,
            # ⏳ Su estrategia de entrada, la general y la de un activo, y 🔔 su aviso.
            self.client.put(f"{ruta}/entrada", json={"modo": "dias", "dias": 5}).status_code,
            self.client.put(f"{ruta}/entrada", json={"modo": "baja", "pct": 4, "ticker": "NVDA"}).status_code,
            self.client.put(f"{ruta}/avisos", json={"avisar": False}).status_code,
        ]
        self.assertEqual(pedir(), [409] * 9)
        self.assertEqual(self.client.patch("/api/posiciones/x", json={"portafolio_id": self.b}).status_code, 409)
        self.assertEqual([p["id"] for p in self.client.get("/api/posiciones/vista").json()["portafolios"]], [self.a])
        self.cerrar(self.b, False)
        self.assertEqual(pedir(), [200] * 9)

    def test_al_reabrirlo_vuelve_a_proponer_lo_que_vendiste(self):
        c = lambda: next(c for c in capturas_portafolio.listar() if c["id"] == self.b)  # noqa: E731
        vendido = [_pos("x", portafolio_id=self.b, **_VENTA)]
        self.assertEqual(sp.vendidas(self.b, vendido, c()), {("NVDA", False): vendido[0]["cantidad"]})
        # Si vuelve solo, porque se deshizo un borrado, no se decide nada.
        self.cerrar(self.b)
        capturas_portafolio.reabrir(self.b)
        self.assertNotIn("vuelve_desde", c()["optimizacion"])
        self.cerrar(self.b)
        self.cerrar(self.b, False)
        self.assertEqual(sp.vendidas(self.b, vendido, c()), {})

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

    def test_la_campana_se_queda_en_la_ultima_venta(self):
        PositionManager.guardar_posiciones([_pos("x", portafolio_id=self.b, **_VENTA)])
        pedir = lambda: self.client.get(f"/api/portafolio/capturas/{self.b}/campana").json()  # noqa: E731
        dias = [d.date() for d in pd.bdate_range("2024-06-03", "2027-02-01")]
        venta = date(2026, 12, 16)
        # Después de la venta se desploma: no cuenta.
        s = pd.Series([100 * 1.001**i if d <= venta else 1.0 for i, d in enumerate(dias)], index=dias)
        with patch.object(historico_largo, "cierres", side_effect=lambda tks: {t: s for t in tks}):
            self.assertEqual(pedir(), {})  # abierto: la suya va con los datos de ahora
            self.cerrar(self.b)
            m = pedir()["meses"]
            self.assertEqual(m["hasta"], "2026-12-16")
            self.assertAlmostEqual(m["peor"], (1.001**21 - 1) * 100, places=6)
            with patch("api.rutas.portafolio._en_replay", return_value=True):
                self.assertEqual(pedir(), {})
        # Sin cierres para tanto, se dice; si algo falla, no se ofrece.
        with patch.object(historico_largo, "cierres", return_value={}):
            self.assertEqual(pedir(), {"meses": None})
        with patch.object(historico_largo, "cierres", side_effect=OSError):
            self.assertEqual(pedir(), {})

    def test_si_vuelve_una_posicion_abierta_se_reabre(self):
        PositionManager.guardar_posiciones([_pos("x", portafolio_id=self.b, cantidad=2)])
        self.assertEqual(self.client.post("/api/posiciones/abiertas/eliminar", json={"ids": ["x"], "confirmar": True}).status_code, 200)
        self.cerrar(self.b)
        r = self.client.post("/api/posiciones/abiertas/deshacer-borrado", json={}).json()
        self.assertIn("vuelve a estar abierto", r["mensaje"])
        self.assertFalse(any(c.get("cerrado") for c in self.lista()))

    def test_viaja_cerrado_y_se_reabre_si_llega_algo_abierto(self):
        PositionManager.guardar_posiciones([_pos("v", portafolio_id=self.b, **_VENTA)])
        self.cerrar(self.b)
        solo = exportar_importar.exportar(["diario", "portafolios"])
        capturas_portafolio.borrar(self.b)
        exportar_importar.importar(solo, ["portafolios"], precios_de=lambda t: {})
        self.assertTrue(next(c for c in capturas_portafolio.listar() if c["id"] == self.b).get("cerrado"))
        PositionManager.guardar_posiciones([_pos("x", portafolio_id=self.b)])
        con = exportar_importar.exportar(["operaciones"])
        PositionManager.guardar_posiciones([])
        exportar_importar.importar(con, ["operaciones"], precios_de=lambda t: {})
        self.assertFalse(any(c.get("cerrado") for c in capturas_portafolio.listar()))

    def test_un_cerrado_viaja_entero_aunque_no_vayan_sus_operaciones(self):
        PositionManager.guardar_posiciones([_pos("v", portafolio_id=self.b, **_VENTA)])
        self.cerrar(self.b)
        fila = lambda: self.client.get("/api/posiciones/vista").json()["diario"]["portafolios_cerrados"]  # noqa: E731
        antes = fila()
        self.assertIsNotNone(antes[0]["ganancia"])
        parte = next(p for p in exportar_importar.partes_exportables() if p["id"] == "portafolios")
        self.assertEqual(parte["cerrados"], 1)
        solo, junto = exportar_importar.exportar(["portafolios"]), exportar_importar.exportar(["diario", "portafolios"])
        # Aquí ya está, y sus operaciones siguen en el Diario: nada que traer.
        self.assertFalse(next(s for s in exportar_importar.analizar(solo)["secciones"] if s["id"] == "portafolios")["cambia"])
        guardado = next(c for c in capturas_portafolio.listar() if c["id"] == self.b)
        for texto, partes in ((solo, ["portafolios"]), (junto, ["portafolios"]), (junto, ["diario", "portafolios"])):
            capturas_portafolio.borrar(self.a, self.b)
            PositionManager.guardar_posiciones([])
            exportar_importar.importar(texto, partes, precios_de=lambda t: {})
            llega = next(c for c in capturas_portafolio.listar() if c["id"] == self.b)
            self.assertEqual({k: v for k, v in llega.items() if k != "memoria"}, guardado)
            self.assertEqual(fila(), antes)
            self.assertFalse(next(c for c in capturas_portafolio.listar() if c["id"] == self.a).get("cerrado"))

    def test_reabrir_uno_importado_no_cuenta_dos_veces_sus_operaciones(self):
        PositionManager.guardar_posiciones([_pos("v", portafolio_id=self.b, **_VENTA)])
        self.cerrar(self.b)
        solo, junto = exportar_importar.exportar(["portafolios"]), exportar_importar.exportar(["diario", "portafolios"])
        ganado = lambda: sp.ganado(self.b, PositionManager.cargar_posiciones())  # noqa: E731
        bien = ganado()
        # Con el Diario vacío y con la misma operación ya apuntada aquí a mano; juntos, o el Diario más tarde.
        for aqui in ([], [_pos("a_mano", **_VENTA)]):
            for pasos in ([(junto, ["diario", "portafolios"])], [(solo, ["portafolios"]), (junto, ["diario"])]):
                capturas_portafolio.borrar(self.b)
                PositionManager.guardar_posiciones(aqui)
                for texto, partes in pasos:
                    exportar_importar.importar(texto, partes, precios_de=lambda t: {})
                    self.assertEqual(ganado(), bien)
                self.cerrar(self.b, False)
                self.assertEqual((ganado(), len(PositionManager.cargar_posiciones())), (bien, 1))

    def borrar(self, *ids):
        r = self.client.post("/api/posiciones/cerradas/eliminar", json={"ids": list(ids), "confirmar": True})
        self.assertEqual(r.status_code, 200, r.text)

    def test_corregir_la_entrada_tambien_en_la_parte_recordada(self):
        parte = _pos("x_p1", portafolio_id=self.b, cantidad=5, posicion_origen_id="x", es_parcial=True, **{**_VENTA, "precio_salida": 104.0, "pnl_usd_realizado": 20.0})
        PositionManager.guardar_posiciones([parte, _pos("x", portafolio_id=self.b, cantidad=5, **{**_VENTA, "precio_salida": 106.0, "pnl_usd_realizado": 30.0})])
        self.borrar("x_p1")
        self.assertEqual(self.client.patch("/api/posiciones/cerradas/x", json={"precio_entrada": 101.0}).status_code, 200)
        m = capturas_portafolio.memoria(self.b)[0]
        self.assertEqual((m["precio_entrada"], m["pnl_usd_realizado"]), (101.0, 15.0))

    def test_la_memoria_viaja_a_un_portafolio_que_ya_estaba_y_se_deshace(self):
        PositionManager.guardar_posiciones([_pos("x", portafolio_id=self.b, **_VENTA)])
        sin = exportar_importar.exportar(["portafolios"])
        self.borrar("x")
        self.assertNotIn("memoria", exportar_importar.exportar(["portafolios"]))
        con = exportar_importar.exportar(["diario", "portafolios"])
        capturas_portafolio.borrar(self.b)
        exportar_importar.importar(sin, ["portafolios"], precios_de=lambda t: {})
        self.assertEqual(capturas_portafolio.memoria(self.b), [])
        fila = next(s for s in exportar_importar.analizar(con)["secciones"] if s["id"] == "portafolios")
        self.assertIn("1 operación borrada que recuerdan", fila["detalle"])
        exportar_importar.importar(con, ["portafolios"], precios_de=lambda t: {})
        self.assertEqual([m["id"] for m in capturas_portafolio.memoria(self.b)], ["x"])
        exportar_importar.deshacer()
        self.assertEqual(capturas_portafolio.memoria(self.b), [])
        # Importar lo que ya recuerda no deja nada que deshacer.
        exportar_importar.importar(con, ["portafolios"], precios_de=lambda t: {})
        exportar_importar.importar(con, ["portafolios"], precios_de=lambda t: {})
        self.assertIsNone(exportar_importar.pendiente_de_deshacer())

    def test_deshacer_la_importacion_olvida_lo_que_trajo_y_no_lo_de_antes(self):
        PositionManager.guardar_posiciones([_pos("x", portafolio_id=self.b, **_VENTA), _pos("y", portafolio_id=self.a, **_VENTA)])
        archivo = exportar_importar.exportar(["diario"])
        self.borrar("x")  # Ya la recordaba antes de importar.
        PositionManager.guardar_posiciones([])
        exportar_importar.importar(archivo, ["diario"], precios_de=lambda t: {})
        self.borrar("x", "y")
        exportar_importar.deshacer()
        self.assertEqual(([m["id"] for m in capturas_portafolio.memoria(self.b)], capturas_portafolio.memoria(self.a)), (["x"], []))


if __name__ == "__main__":
    unittest.main()


class TestCurvaDelPortafolio(unittest.TestCase):
    def test_la_curva_parte_del_capital_del_portafolio(self):
        from api.rutas.posiciones import _curva_portafolio

        curva = [
            {"etiqueta": "Inicio", "acumulado": 0.0, "detalle": "Inicio del periodo"},
            {"etiqueta": "#1 MU", "acumulado": 0.0, "detalle": "#1 MU"},
            {"etiqueta": "#2 MU", "acumulado": 30.32, "detalle": "#2 MU"},
        ]
        r = _curva_portafolio(curva, {"capital": 22768.72})
        self.assertEqual([p["capital"] for p in r], [22768.72, 22768.72, 22799.04])
        self.assertEqual(r[0]["detalle"], "Capital del portafolio: $22,768.72")
        self.assertNotIn("acumulado_pct", r[0])
        self.assertEqual([p["acumulado"] for p in r], [0.0, 0.0, 30.32])

    def test_cada_cambio_de_capital_es_su_propio_punto(self):
        from api.rutas.posiciones import _curva_portafolio

        curva = [
            {"etiqueta": "Inicio", "acumulado": 0.0, "detalle": "Inicio del periodo"},
            {"etiqueta": "#1 MU", "acumulado": 100.0, "fecha": "2026-12-10", "detalle": "#1 MU"},
            {"etiqueta": "#2 MU", "acumulado": 150.0, "fecha": "2026-12-15", "detalle": "#2 MU"},
        ]
        # Tenía 10.000 hasta el 12 (incluido), 12.000 hasta el 20 y ahora 11.000.
        captura = {"capital": 11000.0, "capital_antes": [{"hasta": "2026-12-12", "capital": 10000.0}, {"hasta": "2026-12-20", "capital": 12000.0}]}
        r = _curva_portafolio(curva, captura)
        self.assertEqual(
            [(p["etiqueta"], p["capital"], p.get("movimiento")) for p in r],
            [("Inicio", 10000.0, None), ("#1 MU", 10100.0, None), ("💰 Capital", 12100.0, 2000.0), ("#2 MU", 12150.0, None), ("💰 Capital", 11150.0, -1000.0)],
        )
        self.assertEqual([p["acumulado"] for p in r], [0.0, 100.0, 100.0, 150.0, 150.0])
        self.assertEqual((r[2]["fecha"], r[4]["fecha"]), ("2026-12-12", "2026-12-20"))
        self.assertIn("$10,000.00 → $12,000.00", r[2]["detalle"])
