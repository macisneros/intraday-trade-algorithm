"""🤖 «Analizar con IA»: la clave de cada persona, el tope de gasto, el historial y cómo acabó. Sin red y sin gastar."""
from __future__ import annotations

import os
from pathlib import Path
import tempfile
from types import SimpleNamespace as N
import unittest
from unittest import mock

import pandas as pd

CLAVE = "sk-ant-api03-" + "x" * 40
OTRA = "sk-ant-api03-" + "y" * 40
RESPUESTA = {
    "conclusion": "dudosa", "seguridad": "baja", "resumen": "r", "razones": ["a"], "en_contra": "b", "invalida": "c", "falta": [],
}
DIARIO = {"resumen": "r", "bien": [], "se_repite": [], "corregir": ["x"], "falta": []}


def _mensaje(texto: str, stop: str = "end_turn", modelo: str = "claude-opus-5-6"):
    uso = N(input_tokens=1000, output_tokens=100, cache_read_input_tokens=0, cache_creation_input_tokens=0)
    return N(usage=uso, model=modelo, stop_reason=stop, content=[N(type="thinking"), N(type="text", text=texto)])


class _ConCarpeta(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        p = mock.patch.dict(os.environ, {"TRADING_MOTOR_DIR": self.dir.name})
        p.start()
        self.addCleanup(p.stop)


class ClaveTests(_ConCarpeta):
    def test_guardar_leer_y_quitar(self):
        from nucleo import ia_clave

        self.assertIsNone(ia_clave.leer())
        ia_clave.guardar(CLAVE)
        self.assertEqual(ia_clave.leer(), CLAVE)
        if os.name == "posix":
            self.assertEqual((Path(self.dir.name) / "ia_clave.json").stat().st_mode & 0o777, 0o600)
        ia_clave.quitar()
        self.assertIsNone(ia_clave.leer())

    def test_un_archivo_danado_no_cuenta_como_sin_clave(self):
        from nucleo import ia_clave

        (Path(self.dir.name) / "ia_clave.json").write_text("{", encoding="utf-8")
        with self.assertRaises(ValueError):
            ia_clave.leer()

    def test_la_cuenta_no_contiene_la_clave(self):
        from nucleo import ia_clave

        self.assertNotIn(ia_clave.cuenta(CLAVE), CLAVE)
        self.assertNotEqual(ia_clave.cuenta(CLAVE), ia_clave.cuenta(OTRA))
        self.assertEqual(ia_clave.cuenta(None), "equipo")


class HistorialTests(_ConCarpeta):
    def test_el_gasto_va_por_cuenta_y_por_mes(self):
        from nucleo import ia_historial as h

        h.apuntar_gasto(0.5, "ana")
        h.apuntar_gasto(0.2, "luis")
        self.assertAlmostEqual(h.gastado_mes("ana"), 0.5)
        self.assertAlmostEqual(h.gastado_mes("luis"), 0.2)
        self.assertEqual(h.gastado_mes("ana", ahora=0), 0)

    def _velas(self, filas):
        idx = pd.date_range("2026-12-30 10:00", periods=len(filas), freq="5min", tz="America/New_York")
        return pd.DataFrame(filas, columns=["High", "Low", "Close"], index=idx)

    def test_como_acabo(self):
        from nucleo.ia_historial import que_paso

        seg = {"precio": 100.0, "sl": 99.0, "tp": 102.0, "desde": "2026-12-30T10:01:00-05:00"}
        # La primera vela empezó antes del análisis: no cuenta.
        self.assertEqual(que_paso(seg, "LONG", self._velas([(103, 98, 100)])), seg)
        r = que_paso(seg, "LONG", self._velas([(103, 98, 100), (101, 99.5, 100.5)]))
        self.assertEqual((r["resultado"], r["pct"]), ("abierto", 0.5))
        r = que_paso(seg, "LONG", self._velas([(100, 100, 100), (102.5, 99.5, 102)]))
        self.assertEqual((r["resultado"], r["pct"], r["final"]), ("objetivo", 2.0, True))
        # La misma vela toca los dos: cuenta el Stop.
        r = que_paso(seg, "LONG", self._velas([(100, 100, 100), (103, 98, 100)]))
        self.assertEqual((r["resultado"], r["pct"]), ("stop", -1.0))
        # Ya resuelto, no se mueve.
        self.assertEqual(que_paso(r, "LONG", self._velas([(100, 100, 100), (110, 100, 110)])), r)

    def test_como_acabo_una_venta(self):
        from nucleo.ia_historial import que_paso

        seg = {"precio": 100.0, "sl": 101.0, "tp": 98.0, "desde": "2026-12-30T10:01:00-05:00"}
        r = que_paso(seg, "SHORT", self._velas([(100, 100, 100), (100.5, 97.5, 98)]))
        self.assertEqual((r["resultado"], r["pct"]), ("objetivo", 2.0))


class CompararTests(_ConCarpeta):
    def test_formato_orden_y_filtro_del_historial(self):
        from api.rutas.ia import _con_todos
        from nucleo import ia_cliente as c, ia_historial as h

        esquema = c.preparar("comparar", {"activos": [{"activo": "PG"}, {"activo": "SNDK"}]})["output_config"]["format"]["schema"]
        puesto = {"activo": "SNDK", "conclusion": "dudosa", "motivo": "m"}
        bien = {"mejor": "ninguna", "resumen": "r", "orden": [puesto], "aviso": ""}
        self.assertTrue(c._cumple(bien, esquema))
        self.assertFalse(c._cumple({**bien, "mejor": "NVDA"}, esquema))
        self.assertFalse(c._cumple({**bien, "orden": [{**puesto, "conclusion": "?"}]}, esquema))
        # Repetido, una vez; el que no ordenó, con los demás; el que no tenía velas, aparte.
        r = _con_todos({**bien, "orden": [puesto, puesto]}, {"PG": "LONG", "SNDK": "SHORT", "X": "LONG"}, ["X"])
        self.assertEqual(r["orden"], [{**puesto, "direccion": "SHORT"}])
        self.assertEqual((r["demas"], r["sin_datos"]), ([{"activo": "PG", "direccion": "LONG"}], ["X"]))
        h.guardar(tipo="comparar", ticker="PG,SNDK", marco="5m", direccion="", motivo="", a_fondo=0, firma="f", respuesta=bien, datos={}, seguimiento={}, modelo="m", coste=0.04)
        self.assertEqual([h.listar(t)[1] for t in ("PG", "sndk", "ND")], [1, 1, 0])
        self.assertTrue({"PG", "SNDK"} <= set(h.activos()))

    def test_filtros_del_historial(self):
        from nucleo import ia_historial as h

        base = {"motivo": "", "a_fondo": 0, "firma": "f", "datos": {}, "seguimiento": {}, "modelo": "m", "coste": 0.03}
        ny = lambda t: pd.Timestamp(t, tz="America/New_York").timestamp()  # noqa: E731
        orden = [{"activo": "PG", "direccion": "LONG", "conclusion": "a_favor"}, {"activo": "SMCI", "direccion": "SHORT", "conclusion": "en_contra"}]
        una = h.guardar(tipo="entrada", ticker="SMCI", marco="1h", direccion="LONG", respuesta={"conclusion": "en_contra"}, creado=ny("2026-12-29 23:59"), **base)
        dos = h.guardar(tipo="comparar", ticker="PG,SMCI,X", marco="5m", direccion="", respuesta={"orden": orden, "demas": [{"activo": "X", "direccion": "LONG"}]}, creado=ny("2026-12-30 00:01"), **base)
        tres = h.guardar(tipo="diario", ticker="", marco="5m", direccion="LONG", respuesta={"resumen": "r"}, creado=ny("2026-12-30 10:00"), **base)
        ids = lambda **f: [a["id"] for a in h.listar(**f)[0]]  # noqa: E731
        self.assertEqual(ids(), [tres, dos, una])
        self.assertEqual(ids(conclusion="en_contra"), [dos, una])
        # Todo del mismo activo: lo que salió a favor fue PG, no SMCI.
        self.assertEqual((ids(conclusion="a_favor"), ids(conclusion="a_favor", ticker="SMCI")), ([dos], []))
        self.assertEqual((ids(direccion="SHORT"), ids(direccion="LONG")), ([dos], [dos, una]))
        self.assertEqual((ids(marco="5m"), ids(marco="1h")), ([dos], [una]))
        self.assertEqual((ids(hasta="2026-12-29T23:59"), ids(desde="2026-12-30T00:01")), ([una], [tres, dos]))
        self.assertEqual(ids(desde="2026-12-29T23:59", hasta="2026-12-30T00:01"), [dos, una])
        self.assertEqual((ids(limite=1), ids(limite=1, antes_de=tres), h.listar(limite=1)[1]), ([tres], [dos], 3))
        ahora = ny("2026-12-30 12:00")
        self.assertEqual(h.rango_fecha("ayer", ahora), (ny("2026-12-29"), ny("2026-12-30")))
        self.assertEqual(h.rango_fecha("7d", ahora), (ny("2026-12-24"), ny("2026-12-31")))


class NoticiasTests(unittest.TestCase):
    def test_solo_las_recientes_y_sin_repetir(self):
        from nucleo import noticias

        def n(titulo, fecha):
            return {"content": {"title": titulo, "pubDate": fecha, "summary": "x " * 200, "provider": {"displayName": "M"}}}

        crudas = [n("Vieja", "2026-12-28T10:00:00Z"), n("A", "2026-12-30T09:00:00Z"), n("B", "2026-12-30T11:30:00Z"), n("A", "2026-12-30T08:00:00Z"), {}, n("Sin fecha", None)]
        r = noticias.recientes(crudas, pd.Timestamp("2026-12-30T12:00:00Z"))
        self.assertEqual([(x["titular"], x["hace_minutos"]) for x in r], [("B", 30), ("A", 180)])
        self.assertLessEqual(len(r[0]["resumen"]), 161)

    def test_sin_habilitar_no_usa_la_red(self):
        from nucleo import noticias

        with mock.patch.object(noticias, "_pedir", side_effect=AssertionError("red")):
            self.assertIsNone(noticias.titulares("SMCI"))


class LlamadaTests(unittest.TestCase):
    def _llamar(self, mensaje, tipo="diario", dialogo=None):
        from nucleo import ia_cliente

        falso = N(beta=N(messages=N(create=mock.Mock(return_value=mensaje))))
        with mock.patch.object(ia_cliente, "_cliente", return_value=falso) as cliente:
            r = ia_cliente.llamar(ia_cliente.preparar(tipo, {"a": 1}, dialogo), CLAVE)
        self.assertEqual(cliente.call_args.args[1], CLAVE)
        return r

    def test_respuesta_y_coste(self):
        import json

        r, coste, _ = self._llamar(_mensaje(json.dumps(DIARIO)))
        self.assertEqual(r, DIARIO)
        self.assertAlmostEqual(coste, (1000 * 4 + 100 * 20) / 1e6)

    def test_lo_que_no_sirve_tambien_se_cuenta(self):
        from nucleo.ia_cliente import ErrorIA

        for m in (_mensaje("{}"), _mensaje("no es json"), _mensaje("", "refusal"), _mensaje("{", "max_tokens"), _mensaje("{}", "schema_enforcement_failed")):
            with self.assertRaises(ErrorIA) as e:
                self._llamar(m)
            self.assertGreater(e.exception.coste, 0)

    def test_una_pregunta_se_contesta_en_texto(self):
        from nucleo import ia_cliente

        r, _, _ = self._llamar(_mensaje("Espera."), "entrada", [("ia", "{}"), ("yo", "¿y si espero?")])
        self.assertEqual(r, "Espera.")
        p = ia_cliente.preparar("entrada", {}, [("ia", "{}"), ("yo", "¿?")])
        self.assertEqual([m["role"] for m in p["messages"]], ["user", "assistant", "user"])
        self.assertNotIn("format", p["output_config"])


class ApiTests(_ConCarpeta):
    def setUp(self):
        super().setUp()
        from fastapi.testclient import TestClient

        from api.main import app
        from nucleo import ia_cliente

        self.api = TestClient(app, base_url="http://127.0.0.1:8600")
        self.llamadas: list[str | None] = []

        def llamar(peticion, clave=None):
            self.llamadas.append(clave)
            return (DIARIO if "format" in peticion["output_config"] else "texto"), 0.01, "claude-opus-5-6"

        extra = {"marco": "", "datos_id": "1", "ticker": "", "direccion": "", "seguimiento": {}, "firma": [1]}
        for p in (
            mock.patch.object(ia_cliente, "llamar", llamar),
            mock.patch.object(ia_cliente, "comprobar", lambda clave: None),
            mock.patch.object(ia_cliente, "hay_cuenta_en_el_equipo", lambda: False),
            mock.patch("api.ia_contexto.diario", lambda: ({"a": 1}, dict(extra))),
        ):
            p.start()
            self.addCleanup(p.stop)

    def _analizar(self, **cuerpo):
        return self.api.post("/api/ia/analizar", json={"tipo": "diario", **cuerpo})

    def test_apagada_por_defecto(self):
        self.assertEqual(self._analizar().status_code, 409)
        self.assertEqual(self.llamadas, [])

    def test_cada_clave_gasta_de_lo_suyo_y_nunca_se_devuelve(self):
        self.api.put("/api/ia/ajustes", json={"activada": True})
        r = self.api.put("/api/ia/clave", json={"clave": CLAVE})
        self.assertEqual((r.status_code, r.json()["cuenta"]), (200, "propia"))
        self.assertNotIn(CLAVE, r.text)
        self.assertEqual(self._analizar().status_code, 200)
        self.assertEqual(self.llamadas, [CLAVE])
        self.assertAlmostEqual(self.api.get("/api/ia/estado").json()["gastado"], 0.01)
        self.assertAlmostEqual(self.api.put("/api/ia/clave", json={"clave": OTRA}).json()["gastado"], 0.0)
        for ruta in ("/api/ia/estado", "/api/ia/historial", "/api/config", "/api/datos/exportar"):
            self.assertNotIn("sk-ant-", self.api.get(ruta).text)

    def test_una_clave_mal_escrita_o_de_otra_web_no_se_guarda(self):
        self.assertEqual(self.api.put("/api/ia/clave", json={"clave": "hola"}).status_code, 422)
        r = self.api.put("/api/ia/clave", json={"clave": CLAVE}, headers={"origin": "https://otra.example"})
        self.assertEqual(r.status_code, 403)
        self.assertFalse((Path(self.dir.name) / "ia_clave.json").exists())

    def test_con_la_clave_danada_no_gasta_de_otra_cuenta(self):
        self.api.put("/api/ia/ajustes", json={"activada": True})
        (Path(self.dir.name) / "ia_clave.json").write_text("{", encoding="utf-8")
        self.assertEqual(self.api.get("/api/ia/estado").json()["cuenta"], "danada")
        self.assertEqual(self._analizar().status_code, 409)
        self.assertEqual(self.llamadas, [])

    def test_repetido_no_se_paga_y_el_tope_frena(self):
        self.api.put("/api/ia/ajustes", json={"activada": True})
        a = self._analizar().json()
        self.assertFalse(a["repetido"])
        self.assertTrue(self._analizar().json()["repetido"])
        self.assertEqual(len(self.llamadas), 1)
        r = self.api.post(f"/api/ia/{a['analisis']['id']}/preguntar", json={"pregunta": "¿?"})
        self.assertEqual([d["texto"] for d in r.json()["analisis"]["dialogo"]], ["¿?", "texto"])
        self.api.put("/api/ia/ajustes", json={"tope": 0.03})
        self.assertEqual(self._analizar(motivo="otra").status_code, 402)
        self.assertEqual(len(self.llamadas), 2)
        # Borrarlo no descuenta el gasto.
        self.assertAlmostEqual(self.api.delete(f"/api/ia/{a['analisis']['id']}").json()["gastado"], 0.02)


    def test_leer_la_orden_de_una_imagen(self):
        from nucleo import ia_cliente, ia_historial, ia_orden

        vacia = {k: "" for k in ia_orden.ESQUEMA["properties"]["ordenes"]["items"]["properties"]}
        leida = {
            **vacia, "ticker": "nvda", "clase": "bolsa", "lado": "compra", "efecto": "no_se_ve", "estado": "ejecutada", "unidad": "unidades",
            "precio": "1,234.50", "cantidad": "10", "comision": "-1.25", "fecha": "2026-12-30", "hora": "25:00", "zona": "+01:00",
        }  # fmt: skip
        self.assertTrue(ia_cliente._cumple({"ordenes": [leida]}, ia_orden.ESQUEMA))
        cuerpo = {"imagen": "A" * 40, "tipo": "image/png"}
        self.assertEqual(self.api.post("/api/ia/leer-orden", json=cuerpo).status_code, 409)
        self.api.put("/api/ia/ajustes", json={"activada": True})
        with mock.patch.object(ia_cliente, "llamar", return_value=({"ordenes": [leida, {**leida, "ticker": "", "precio": ""}]}, 0.02, "m")) as llamar:
            r = self.api.post("/api/ia/leer-orden", json=cuerpo).json()["ordenes"]
        self.assertEqual(llamar.call_args[0][0]["model"], "claude-haiku-5-5")
        self.assertNotIn("fallbacks", llamar.call_args[0][0])
        self.assertEqual([(o["ticker"], o["precio"], o["comision"], o["stop"], o["hora"], o["zona"]) for o in r], [("NVDA", 1234.5, 1.25, None, "", "+01:00")])
        # Cuenta en el gasto del mes, pero no queda en el historial.
        self.assertAlmostEqual(ia_historial.gastado_mes("equipo"), 0.02)
        self.assertEqual(ia_historial.listar()[1], 0)
        self.assertEqual(self.api.post("/api/ia/leer-orden", json={**cuerpo, "tipo": "image/gif"}).status_code, 422)


if __name__ == "__main__":
    unittest.main()
