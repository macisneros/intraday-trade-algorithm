"""⏳ Estrategia de entrada de un portafolio guardado: cuándo toca la siguiente parte, y 📏 lo que costó o ahorró esperar."""
from __future__ import annotations

from datetime import date, datetime
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient
import pandas as pd

from api.main import app
from nucleo import ajustes_notificaciones, aviso_partes, capturas_portafolio, estrategia_entrada as ee
from nucleo.notificador_ntfy import NtfyNotifierBase
from positions_manager import PositionManager
from tests.test_api_lectura import _env_aislado
from tests.test_cerrar_portafolio import TestCerrarPortafolio
from tests.test_nucleo_ntfy_eventos import _NotificadorEventosTest

NY = ZoneInfo("America/New_York")
CREADA = datetime(2026, 12, 1, 10, 0, tzinfo=NY).timestamp()
AHORA = datetime(2026, 12, 18, 12, 0, tzinfo=NY)


def _captura(precio=100.0) -> dict:
    filas = [{"Ticker": "NVDA", "Dirección": "Compra", "Peso óptimo": 100.0, "Precio": precio}]
    return {"id": "p1", "creada": CREADA, "filas": filas, "optimizacion": {"resultado": {"filas": filas}}}


def _pos(cantidad=10, precio=100.0, ts="2026-12-15T12:00:00-05:00", **k) -> dict:
    return {"id": "a", "ticker": "NVDA", "direccion": "LONG", "estado": "ABIERTA", "marco": "1D", "cantidad": cantidad,
            "precio_entrada": precio, "entrada_ts": ts, "portafolio_id": "p1", **k}  # fmt: skip


def _diario(altos=(100, 100, 120, 110)) -> dict:
    dias = pd.DatetimeIndex([pd.Timestamp(d, tz=NY) for d in ("2026-12-15", "2026-12-16", "2026-12-17", "2026-12-18")][-len(altos):])
    return {"NVDA": pd.DataFrame({"High": [float(a) for a in altos], "Close": [float(a) for a in altos]}, index=dias)}


def _estado(cfg, suyas=(), precio=100.0, senal="COMPRA", diario=None, captura=None) -> dict:
    return ee.estado(cfg, captura or _captura(), list(suyas), diario or {}, lambda t: precio, lambda t: senal, AHORA)


class TestCuandoToca(unittest.TestCase):
    def test_libre_nunca_espera(self):
        self.assertEqual(_estado({"modo": "libre"}, [_pos()], precio=200), {})

    def test_cada_n_dias_desde_tu_ultima_compra(self):
        e = _estado({"modo": "dias", "dias": 7}, [_pos()])["NVDA"]
        self.assertTrue(e["espera"])
        self.assertIn("22/12/2026", e["texto"])
        self.assertEqual(_estado({"modo": "dias", "dias": 3}, [_pos()]), {})

    def test_si_baja_desde_la_compra_o_desde_el_maximo(self):
        e = _estado({"modo": "baja", "pct": 3}, [_pos()], precio=98.0)["NVDA"]
        self.assertTrue(e["espera"])
        self.assertIn("$97.00", e["texto"])
        self.assertEqual(_estado({"modo": "baja", "pct": 3}, [_pos()], precio=96.0), {})
        # Si se escapa hacia arriba, con «desde el máximo» basta con que retroceda: 120 → 116.40.
        self.assertEqual(_estado({"modo": "baja", "pct": 3}, [_pos()], precio=115.0), {"NVDA": unittest.mock.ANY})
        self.assertEqual(_estado({"modo": "baja", "pct": 3, "referencia": "maximo"}, [_pos()], precio=115.0, diario=_diario()), {})
        e = _estado({"modo": "baja", "pct": 3, "referencia": "maximo"}, [_pos()], precio=118.0, diario=_diario())["NVDA"]
        self.assertIn("el máximo de $120.00", e["texto"])

    def test_con_la_senal_a_favor(self):
        self.assertEqual(_estado({"modo": "senal"}, [_pos()], senal="COMPRA FUERTE"), {})
        self.assertIn("VENTA", _estado({"modo": "senal"}, [_pos()], senal="VENTA")["NVDA"]["texto"])
        self.assertIn("cuando haya señal", _estado({"modo": "senal"}, [_pos()], senal=None)["NVDA"]["texto"])

    def test_tras_esperar_demasiado_toca_igual(self):
        e = _estado({"modo": "senal", "max_espera": 3}, [_pos()], senal="VENTA")["NVDA"]
        self.assertEqual((e["espera"], e["forzada"], e["dias"]), (False, True, 3))
        self.assertTrue(_estado({"modo": "senal", "max_espera": 4}, [_pos()], senal="VENTA")["NVDA"]["espera"])

    def test_la_primera_compra_solo_espera_si_se_pide(self):
        self.assertEqual(_estado({"modo": "senal"}, [], senal="VENTA"), {})
        e = _estado({"modo": "baja", "pct": 5, "primera": True}, [], precio=99.0)["NVDA"]
        self.assertIn("desde que guardaste el portafolio", e["texto"])
        self.assertEqual(_estado({"modo": "baja", "pct": 5, "primera": True}, [], precio=94.0), {})
        # Si saliste del todo, la siguiente vuelve a ser la primera.
        vendida = _pos(estado="CERRADA", precio_salida=110.0, salida_ts="2026-12-16T12:00:00-05:00", pnl_usd_realizado=100.0)
        self.assertEqual(_estado({"modo": "senal"}, [vendida], senal="VENTA"), {})

    def test_cambiar_de_estrategia_se_apunta_y_no_reinicia_nada(self):
        a = ee.cambiar(None, {"modo": "baja", "pct": 3})
        b = ee.cambiar(a, {"modo": "libre"})
        c = ee.cambiar(b, {"modo": "baja", "pct": 3})
        self.assertEqual([x["modo"] for x in c["cambios"]], ["baja", "libre", "baja"])
        self.assertEqual(ee.cambiar(c, {"modo": "baja", "pct": 4})["cambios"], c["cambios"])
        # Al volver, la condición está donde estaba: se mide desde tu compra.
        self.assertEqual(_estado(a, [_pos()], precio=98.0), _estado(c, [_pos()], precio=98.0))
        self.assertEqual(ee.normalizar({"modo": "x", "pct": 99, "dias": 0})["modo"], "libre")

    def test_cada_activo_con_la_suya_y_los_demas_con_la_general(self):
        filas = [{"Ticker": t, "Dirección": "Compra", "Peso óptimo": 50.0, "Precio": 100.0} for t in ("NVDA", "XOM")]
        captura = {"id": "p1", "creada": CREADA, "filas": filas, "optimizacion": {"resultado": {"filas": filas}}}
        suyas = [_pos(), _pos(ticker="XOM", id="b")]
        general = ee.cambiar(None, {"modo": "dias", "dias": 7})
        cfg = ee.cambiar(general, {"modo": "baja", "pct": 3}, ticker="xom")
        self.assertEqual(ee.de_activo(cfg, "XOM")["modo"], "baja")
        self.assertEqual(ee.de_activo(cfg, "NVDA")["modo"], "dias")
        # Su historial empieza al tener la suya: el cambio desde la general que seguía.
        self.assertEqual([c["modo"] for c in cfg["activos"]["XOM"]["cambios"]], ["baja"])
        e = _estado(cfg, suyas, precio=99.0, captura=captura)
        self.assertIn("22/12/2026", e["NVDA"]["texto"])
        self.assertIn("$97.00", e["XOM"]["texto"])
        # Con la general en «cuando quieras», solo espera el que tiene la suya.
        libre = ee.cambiar(cfg, {"modo": "libre"})
        self.assertEqual(list(_estado(libre, suyas, precio=99.0, captura=captura)), ["XOM"])
        self.assertTrue(ee.activa(libre))
        # Al quitarle la suya vuelve a la general, y cambiar la general no toca la suya.
        self.assertEqual(_estado(ee.cambiar(libre, None, ticker="XOM"), suyas, precio=99.0, captura=captura), {})
        self.assertNotIn("activos", ee.cambiar(libre, None, ticker="XOM"))
        self.assertEqual(ee.cambiar(cfg, {"modo": "senal"})["activos"], cfg["activos"])
        # Lo que no sirve se descarta al leerlo.
        self.assertEqual(list(ee.normalizar({"activos": {"": {"modo": "dias"}, "nvda": {"modo": "x"}, "XOM": 3}})["activos"]), ["NVDA"])


def _velas(n=40, cierre=100.0, paso=0.0, bajo=95.0, atr=2.0) -> dict:
    """`n` velas diarias que terminan el día antes de AHORA."""
    dias = pd.date_range(end=pd.Timestamp("2026-12-17", tz=NY), periods=n, freq="D")
    cierres = [cierre + paso * i for i in range(n)]
    return {"NVDA": pd.DataFrame({"Close": cierres, "High": [c + 1 for c in cierres], "Low": [bajo] * n, "ATR": atr}, index=dias)}


class TestComprasPequenas(unittest.TestCase):
    """Una compra de menos de un cuarto de parte no vuelve a empezar la espera; varias seguidas, al sumarlo, sí."""

    def captura(self):
        # $10,000 en NVDA en 4 partes: cada parte, $2,500; un cuarto de parte, $625.
        return {**_captura(), "capital": 10_000.0, "optimizacion": {**_captura()["optimizacion"], "partes_activo": {"NVDA": 4}}}

    def test_no_reinician_la_espera_hasta_sumar_un_cuarto_de_parte(self):
        self.assertEqual(ee.umbral_de(self.captura(), "NVDA"), 625.0)
        cfg = {"modo": "dias", "dias": 7}
        # Compra de $1,000 el 01/12 y una de $100 el 15/12: cuenta desde el 01/12, así que ya tocó.
        mini = [{"ts": "2026-12-15T12:00:00-05:00", "cantidad": 1, "precio": 100.0}]
        p = _pos(11, ts="2026-12-01T12:00:00-05:00", historial_scale_in=mini)
        self.assertEqual(_estado(cfg, [p], captura=self.captura()), {})
        # Ocho de $100: al llegar a $700 (la séptima, más de $625) vuelve a empezar la espera; la octava sola no.
        varias = [{"ts": f"2026-12-15T1{i}:00:00-05:00", "cantidad": 1, "precio": 100.0} for i in range(8)]
        e = _estado(cfg, [_pos(18, ts="2026-12-01T12:00:00-05:00", historial_scale_in=varias)], captura=self.captura())["NVDA"]
        self.assertTrue(e["espera"])
        self.assertTrue(e["desde"].startswith("2026-12-15T16:00"))


    def test_con_partes_desde_ahora_cuenta_la_parte_de_lo_que_faltaba(self):
        # Ya había $9,000 de los $10,000 al elegir 4 partes el 10/12: cada parte es de $250 y un cuarto, $62.50.
        o = self.captura()["optimizacion"]
        captura = {**self.captura(), "optimizacion": {**o, "partes_desde": {"NVDA": "2026-12-10T00:00:00-05:00"}}}
        una = [{"ts": "2026-12-15T12:00:00-05:00", "cantidad": 1, "precio": 100.0}]
        p = _pos(91, ts="2026-12-01T12:00:00-05:00", historial_scale_in=una)
        self.assertAlmostEqual(ee.umbral_de(captura, "NVDA", [p], 100.0), 62.5)
        # La compra de $100 es una parte de las suyas: vuelve a empezar la espera.
        e = _estado({"modo": "dias", "dias": 7}, [p], captura=captura)["NVDA"]
        self.assertTrue(e["espera"] and e["desde"].startswith("2026-12-15"))


class TestEscenarios(unittest.TestCase):
    """Fallos encontrados probando escenarios con velas reales."""

    def test_cada_n_dias_cuenta_dias_no_horas(self):
        # Comprada el 11/12 a las 15:30: a 7 días toca el 18/12 desde que abre, no a las 15:30.
        p = _pos(ts="2026-12-11T15:30:00-05:00")
        manana = datetime(2026, 12, 18, 9, 35, tzinfo=NY)
        self.assertEqual(ee.estado({"modo": "dias", "dias": 7}, _captura(), [p], {}, lambda t: 100.0, lambda t: None, manana), {})
        e = ee.estado({"modo": "dias", "dias": 8}, _captura(), [p], {}, lambda t: 100.0, lambda t: None, manana)["NVDA"]
        self.assertEqual((e["dias"], e["texto"]), (7, "⏳ Siguiente parte el 19/12/2026"))

    def test_la_primera_sin_precio_guardado_usa_el_cierre_de_ese_dia(self):
        captura = _captura()
        captura["filas"] = [{k: v for k, v in f.items() if k != "Precio"} for f in captura["filas"]]
        # Guardado el 01/12: el cierre de ese día (o el anterior), 100; con −3 %, $97.
        dias = pd.date_range(end=pd.Timestamp("2026-12-17", tz=NY), periods=30, freq="D")
        diario = {"NVDA": pd.DataFrame({"Close": 100.0, "High": 101.0, "Low": 99.0}, index=dias)}
        e = ee.estado({"modo": "baja", "pct": 3, "primera": True}, captura, [], diario, lambda t: 99.0, lambda t: None, AHORA)["NVDA"]
        self.assertIn("$97.00", e["texto"])

    def test_sin_resultados_a_la_vista_lo_dice_claro(self):
        e = ee.estado({"modo": "baja", "pct": 1, "mas": [{"modo": "resultados"}], "union": "y"}, _captura(), [_pos()], {}, lambda t: 98.0,
                      lambda t: None, AHORA, con_toca=True)["NVDA"]  # fmt: skip
        self.assertTrue(e["texto"].endswith("y no tiene resultados a la vista"))


class TestEstrategiasNuevas(unittest.TestCase):
    """Las de ATR, subir, precio, media, soporte, RSI, día del mes y resultados, y combinarlas."""

    def test_baja_n_atr_y_sube_un_pct(self):
        e = _estado({"modo": "atr", "atr": 2}, [_pos()], precio=97.0, diario=_velas())["NVDA"]
        self.assertTrue(e["espera"])
        self.assertIn("$96.00", e["texto"])  # 100 − 2 × $2
        self.assertEqual(_estado({"modo": "atr", "atr": 2}, [_pos()], precio=95.5, diario=_velas()), {})
        # Sin ATR no se puede saber: espera.
        self.assertTrue(_estado({"modo": "atr"}, [_pos()], precio=50.0)["NVDA"]["espera"])
        self.assertIn("$103.00", _estado({"modo": "sube", "sube_pct": 3}, [_pos()], precio=101.0)["NVDA"]["texto"])
        self.assertEqual(_estado({"modo": "sube", "sube_pct": 3}, [_pos()], precio=104.0), {})

    def test_media_soporte_y_rsi(self):
        sube = _velas(paso=1.0)  # de 100 a 139: la media va por debajo del último cierre
        e = _estado({"modo": "media", "ema": 20}, [_pos()], precio=139.0, diario=sube)["NVDA"]
        self.assertIn("media de 20 días", e["texto"])
        self.assertEqual(_estado({"modo": "media", "ema": 20}, [_pos()], precio=120.0, diario=sube), {})
        # Mínimo de 20 días en $95: toca hasta $95.95 con un 1 %.
        self.assertIn("$95.95", _estado({"modo": "soporte"}, [_pos()], precio=99.0, diario=_velas())["NVDA"]["texto"])
        self.assertEqual(_estado({"modo": "soporte"}, [_pos()], precio=95.5, diario=_velas()), {})
        # Tras una subida seguida el RSI está alto; tras una caída fuerte, bajo.
        self.assertTrue(_estado({"modo": "rsi", "rsi": 30}, [_pos()], precio=140.0, diario=sube)["NVDA"]["espera"])
        self.assertEqual(_estado({"modo": "rsi", "rsi": 30}, [_pos()], precio=60.0, diario=_velas(paso=-1.0)), {})

    def test_precio_solo_en_la_de_un_activo(self):
        cfg = ee.cambiar(None, {"modo": "precio", "precio": 90}, ticker="NVDA")
        self.assertIn("$90.00", _estado(cfg, [_pos()], precio=95.0)["NVDA"]["texto"])
        self.assertEqual(_estado(cfg, [_pos()], precio=89.0), {})
        with self.assertRaises(ValueError):
            ee.cambiar(None, {"modo": "precio", "precio": 90})
        # Sin precio escrito no espera a nada.
        self.assertEqual(ee.de_activo(ee.cambiar(None, {"modo": "precio"}, ticker="NVDA"), "NVDA")["modo"], "libre")

    def test_dia_del_mes_y_resultados(self):
        # Compra el 15/12: el día 1 siguiente es el 01/01/2027; el 10, el 10/01.
        self.assertIn("01/01/2027", _estado({"modo": "dia_mes", "dia_mes": 1}, [_pos()])["NVDA"]["texto"])
        self.assertEqual(_estado({"modo": "dia_mes", "dia_mes": 16}, [_pos()]), {})
        cerca = lambda t: date(2026, 12, 22)  # noqa: E731
        e = ee.estado({"modo": "resultados", "resultados_dias": 7}, _captura(), [_pos()], {}, lambda t: 100.0, lambda t: None, AHORA, resultados_de=cerca)
        self.assertIn("22/12/2026", e["NVDA"]["texto"])
        lejos = ee.estado({"modo": "resultados", "resultados_dias": 3}, _captura(), [_pos()], {}, lambda t: 100.0, lambda t: None, AHORA, resultados_de=cerca)
        self.assertEqual(lejos, {})
        # Sin fecha conocida no hay nada que esperar.
        self.assertEqual(ee.estado({"modo": "resultados"}, _captura(), [_pos()], {}, lambda t: 100.0, lambda t: None, AHORA), {})

    def test_combinadas_con_cualquiera_o_con_todas(self):
        baja_o_dias = {"modo": "baja", "pct": 5, "mas": [{"modo": "dias", "dias": 30}], "union": "o"}
        e = _estado(baja_o_dias, [_pos()], precio=99.0)["NVDA"]
        self.assertIn("$95.00", e["texto"])
        self.assertIn(" o el ", e["texto"])
        self.assertEqual(_estado(baja_o_dias, [_pos()], precio=94.0), {})
        # Con «todas», hace falta que baje y que la señal esté a favor.
        y = {"modo": "baja", "pct": 5, "mas": [{"modo": "senal"}], "union": "y"}
        self.assertIn("COMPRA", _estado(y, [_pos()], precio=94.0, senal="VENTA")["NVDA"]["texto"])
        self.assertNotIn("$95.00", _estado(y, [_pos()], precio=94.0, senal="VENTA")["NVDA"]["texto"])
        self.assertEqual(_estado(y, [_pos()], precio=94.0, senal="COMPRA"), {})
        self.assertIn(" y ", _estado(y, [_pos()], precio=99.0, senal="VENTA")["NVDA"]["texto"])
        # Hasta 11 de más, ninguna «cuando quieras», y con la primera en «cuando quieras» no hay ninguna.
        modos = ["dias", "sube", "rsi", "media", "soporte", "atr", "dia_mes", "resultados", "senal", "baja", "dias", "sube", "rsi"]
        n = ee.normalizar({"modo": "baja", "mas": [{"modo": "libre"}, *({"modo": m} for m in modos)]})
        self.assertEqual([c["modo"] for c in n["mas"]], modos[: ee.MAX_MAS])
        self.assertEqual(ee.MAX_MAS, 11)
        self.assertEqual(ee.normalizar({"modo": "libre", "mas": [{"modo": "dias"}]})["mas"], [])
        self.assertTrue(ee.usa_senal(ee.cambiar(None, {"modo": "dias", "mas": [{"modo": "senal"}]})))


class TestCosteDeEsperar(unittest.TestCase):
    def test_precio_medio_frente_a_la_primera_compra(self):
        # 10 a $100 y 10 más a $90: media $95, todo de golpe habría costado $2,000.
        p = _pos(cantidad=20, precio=95.0, historial_scale_in=[{"ts": "2026-12-17T12:00:00-05:00", "cantidad": 10, "precio": 90.0, "precio_promedio": 95.0}])
        c = ee.coste_de_esperar([p], {})
        self.assertEqual((c["ahorro"], c["pct"]), (100.0, -5.0))
        self.assertEqual((c["activos"][0]["primera"], c["activos"][0]["media"], c["activos"][0]["compras"]), (100.0, 95.0, 2))
        self.assertIsNone(ee.coste_de_esperar([_pos()], {}))


class TestEndpoint(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, _env_aislado(Path(tmp.name)), clear=False)
        env.start()
        self.addCleanup(env.stop)
        self.client = TestClient(app)
        self.id = TestCerrarPortafolio.guardar(self, "Uno")

    def test_guardar_la_estrategia(self):
        r = self.client.put(f"/api/portafolio/capturas/{self.id}/entrada", json={"modo": "baja", "pct": 3, "referencia": "maximo", "max_espera": 30})
        self.assertEqual(r.status_code, 200, r.text)
        e = next(c for c in capturas_portafolio.listar() if c["id"] == self.id)["entrada"]
        self.assertEqual((e["modo"], e["pct"], e["referencia"], e["max_espera"], len(e["cambios"])), ("baja", 3.0, "maximo", 30, 1))
        self.assertEqual(self.client.put(f"/api/portafolio/capturas/{self.id}/entrada", json={"modo": "nada"}).status_code, 422)
        self.assertEqual(self.client.put("/api/portafolio/capturas/otro/entrada", json={"modo": "libre"}).status_code, 404)

    def test_la_de_un_activo(self):
        url = f"/api/portafolio/capturas/{self.id}/entrada"
        r = self.client.put(url, json={"modo": "dias", "dias": 5, "ticker": "nvda"})
        self.assertEqual(r.status_code, 200, r.text)
        e = next(c for c in capturas_portafolio.listar() if c["id"] == self.id)["entrada"]
        self.assertEqual((e["modo"], e["activos"]["NVDA"]["modo"], e["activos"]["NVDA"]["dias"]), ("libre", "dias", 5))
        # Uno que no está en el portafolio, o volver a la general sin decir cuál, no.
        self.assertEqual(self.client.put(url, json={"modo": "dias", "ticker": "ZZZZ"}).status_code, 422)
        self.assertEqual(self.client.put(url, json={"modo": "libre", "general": True}).status_code, 422)
        self.assertEqual(self.client.put(url, json={"modo": "libre", "ticker": "NVDA", "general": True}).status_code, 200)
        self.assertNotIn("activos", next(c for c in capturas_portafolio.listar() if c["id"] == self.id)["entrada"])

    def test_combinadas_y_precio_por_la_api(self):
        url = f"/api/portafolio/capturas/{self.id}/entrada"
        cuerpo = {"modo": "baja", "pct": 5, "mas": [{"modo": "dias", "dias": 30}, {"modo": "rsi", "rsi": 25}], "union": "y"}
        self.assertEqual(self.client.put(url, json=cuerpo).status_code, 200)
        e = next(c for c in capturas_portafolio.listar() if c["id"] == self.id)["entrada"]
        self.assertEqual(([c["modo"] for c in e["mas"]], e["union"], e["mas"][1]["rsi"]), (["dias", "rsi"], "y", 25.0))
        # Más de 11 de más, un número fuera de su límite o un precio en la general, no.
        self.assertEqual(self.client.put(url, json={**cuerpo, "mas": [{"modo": "dias"}] * 12}).status_code, 422)
        self.assertEqual(self.client.put(url, json={**cuerpo, "mas": [{"modo": "dias"}] * 11}).status_code, 200)
        self.assertEqual(self.client.put(url, json={"modo": "rsi", "rsi": 80}).status_code, 422)
        self.assertEqual(self.client.put(url, json={"modo": "precio", "precio": 90}).status_code, 422)
        self.assertEqual(self.client.put(url, json={"modo": "precio", "precio": 90, "ticker": "NVDA"}).status_code, 200)



class TestAvisoPartes(unittest.TestCase):
    """🪜 El motor avisa una vez por parte cuando toca la siguiente, solo en 4h, 1D y 1W."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, _env_aislado(Path(tmp.name)), clear=False)
        env.start()
        self.addCleanup(env.stop)
        NtfyNotifierBase.reiniciar_estado_red()
        self.addCleanup(NtfyNotifierBase.reiniciar_estado_red)
        self.id = TestCerrarPortafolio.guardar(self, "Jubilación")
        capturas_portafolio.cambiar_partes(self.id, "NVDA", 3)
        capturas_portafolio.cambiar_entrada(self.id, {"modo": "senal"})
        PositionManager.guardar_posiciones([_pos(portafolio_id=self.id)])

    def avisos(self, senal="COMPRA", marcos=("1D",)):
        return aviso_partes.avisos(list(marcos), PositionManager.cargar_posiciones(), {}, lambda t: 100.0, lambda m: {"NVDA": senal, "XOM": senal})

    def test_avisa_solo_de_lo_que_le_queda_y_cumple(self):
        a = self.avisos()
        # XOM no tiene compras y la primera no espera: siempre toca, no hay nada que avisar.
        self.assertEqual([x["titulo"] for x in a], ["🪜 Toca otra parte · NVDA"])
        self.assertIn("Jubilación", a[0]["mensaje"])
        self.assertIn("la señal está en COMPRA", a[0]["mensaje"])
        self.assertEqual(self.avisos(senal="VENTA"), [])
        self.assertEqual(self.avisos(marcos=("4h",)), [])
        # Lo que queda se mide por lo invertido: con 1 parte en total y $1,000 de los $5,000 que le tocan, aún le falta…
        capturas_portafolio.cambiar_partes(self.id, "NVDA", 1, en_total=True)
        self.assertEqual(len(self.avisos()), 1)
        # …y con todo comprado ($5,000) ya no avisa…
        PositionManager.guardar_posiciones([_pos(50, portafolio_id=self.id)])
        self.assertEqual(self.avisos(), [])
        # …ni con «Cuando quieras».
        PositionManager.guardar_posiciones([_pos(portafolio_id=self.id)])
        capturas_portafolio.cambiar_partes(self.id, "NVDA", 3, en_total=True)
        self.assertEqual(len(self.avisos()), 1)
        capturas_portafolio.cambiar_entrada(self.id, {"modo": "libre"})
        self.assertEqual(self.avisos(), [])
        # …salvo que ese activo lleve la suya.
        capturas_portafolio.cambiar_entrada(self.id, {"modo": "senal"}, "NVDA")
        self.assertEqual(len(self.avisos()), 1)

    def test_muchas_compras_pequenas_no_terminan_el_activo(self):
        # 12 partes y 12 compras de una acción ($100 cada una de los $5,000): ha hecho tantas compras como partes, pero le
        # falta casi todo, así que sigue avisando.
        capturas_portafolio.cambiar_partes(self.id, "NVDA", 12, en_total=True)
        ampliaciones = [{"ts": f"2026-12-15T{10 + i // 6}:{(i % 6) * 10:02d}:00-05:00", "cantidad": 1, "precio": 100.0} for i in range(11)]
        PositionManager.guardar_posiciones([_pos(12, portafolio_id=self.id, historial_scale_in=ampliaciones)])
        self.assertEqual(len(self.avisos()), 1)
        # Sin acciones fraccionadas, si no llega para una acción más no hay nada por comprar.
        captura = next(c for c in capturas_portafolio.listar() if c["id"] == self.id)
        self.assertNotIn("NVDA", aviso_partes.pendientes(captura, [_pos(49.5, portafolio_id=self.id)], lambda t: 100.0))

    def test_con_partes_desde_ahora_no_se_calla_antes_de_tiempo(self):
        # De NVDA tocan 50 acciones. Tenías 45 al elegir 12 partes: se reparten las 5 que faltaban. Con 3 más faltan 2 (2
        # puntos de peso): con media parte del peso entero (2,08) ya no avisaría; con la suya (0,21), sí.
        c = next(c for c in capturas_portafolio.listar() if c["id"] == self.id)
        c = {**c, "optimizacion": {**c["optimizacion"], "partes_activo": {"NVDA": 12}, "partes_desde": {"NVDA": "2026-12-10T00:00:00-05:00"}}}
        tres = [{"ts": "2026-12-15T12:00:00-05:00", "cantidad": 3, "precio": 100.0}]
        p = _pos(48, ts="2026-12-01T12:00:00-05:00", portafolio_id=self.id, historial_scale_in=tres)
        self.assertIn("NVDA", aviso_partes.pendientes(c, [p], lambda t: 100.0))

    def test_una_sola_vez_por_parte(self):
        envios: list[dict] = []
        n = _NotificadorEventosTest(envios, tema="tema-test", modo_async=False, registrar_historial=True, ntfy_movil_senales=True,
                                    browser_senales=False, browser_alertas=False, sesion={})  # fmt: skip
        self.assertEqual(n.procesar_partes_portafolio(self.avisos()), 1)
        self.assertEqual(n.procesar_partes_portafolio(self.avisos()), 0)
        self.assertEqual(len(envios), 1)
        self.assertEqual(envios[0]["titulo"], "🪜 Toca otra parte · NVDA")

    def test_el_boton_de_cada_portafolio(self):
        self.assertEqual(len(self.avisos()), 1)
        client = TestClient(app)
        url = f"/api/portafolio/capturas/{self.id}/avisos"
        self.assertEqual(client.put(url, json={"avisar": False}).status_code, 200)
        self.assertIs(next(c for c in capturas_portafolio.listar() if c["id"] == self.id)["avisar"], False)
        self.assertEqual(self.avisos(), [])
        self.assertEqual(client.put(url, json={"avisar": True}).status_code, 200)
        self.assertNotIn("avisar", next(c for c in capturas_portafolio.listar() if c["id"] == self.id))
        self.assertEqual(len(self.avisos()), 1)
        self.assertEqual(client.put("/api/portafolio/capturas/otro/avisos", json={"avisar": True}).status_code, 404)
        self.assertEqual(client.put(url, json={"avisar": "sí"}).status_code, 422)
        # Ya no es un ajuste de 🔔 Notificaciones.
        with self.assertRaises(ajustes_notificaciones.ErrorNotificaciones):
            ajustes_notificaciones.validar_marco({"ntfy_partes_portafolio": False})


if __name__ == "__main__":
    unittest.main()
