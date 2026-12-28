"""💾 Posiciones de cada portafolio guardado, «📝 Registrar compras» y 📈 cómo va."""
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
from api.rutas import portafolio_seguimiento as rutas_seguimiento
from api.rutas import radar as rutas_radar
from nucleo import capturas_portafolio, exportar_importar, motor_estado, rentabilidad_portafolio, seguimiento_portafolio as sp
from positions_manager import PositionManager
from tests.test_api_lectura import _env_aislado

NY = ZoneInfo("America/New_York")
DIAS = [pd.Timestamp(d, tz=NY) for d in ("2026-12-14", "2026-12-15", "2026-12-16", "2026-12-17", "2026-12-18")]


def _cierres(*v) -> pd.Series:
    return pd.Series([float(x) for x in v], index=DIAS[-len(v):])


CIERRES = {
    "NVDA": _cierres(90, 100, 105, 108, 110),
    "XOM": _cierres(90, 100, 98, 96, 95),
    "SPY": _cierres(500, 500, 502, 504, 505),
}
CREADA = datetime(2026, 12, 15, 11, 0, tzinfo=NY).timestamp()


def _captura(ident="p1", creada=CREADA, pesos=(("NVDA", "Compra", 0.6), ("XOM", "Venta", 0.4))) -> dict:
    filas = [{"Ticker": t, "Dirección": d, "Peso óptimo": w} for t, d, w in pesos]
    return {"id": ident, "creada": creada, "marco": "1D", "filas": filas, "optimizacion": {"resultado": {"filas": filas}}}


def _pos(ident, tk="NVDA", **k) -> dict:
    return {"id": ident, "ticker": tk, "direccion": "LONG", "estado": "ABIERTA", "marco": "1D", "cantidad": 10, "precio_entrada": 100.0,
            "entrada_ts": "2026-12-15T12:00:00-05:00", "portafolio_id": "p1", **k}  # fmt: skip


class TestComoVa(unittest.TestCase):
    def va(self, captura, posiciones=(), cierres=None, spy=CIERRES["SPY"]):
        cierres = CIERRES if cierres is None else cierres
        precio = lambda t: float(cierres[t].iloc[-1]) if t in cierres else None  # noqa: E731
        return sp.como_va(captura, list(posiciones), cierres, spy, precio)

    def test_lo_que_habrian_hecho_sus_pesos(self):
        p = self.va(_captura())["plan"]
        # Una venta gana cuando baja: 0.6 × +10 % + 0.4 × +5 %.
        self.assertEqual((p["dias"], p["desde"], p["pct"], p["iguales"], p["spy"]), (3, "2026-12-15", 8.0, 7.5, 1.0))
        # Las primeras capturas no llevan «Dirección».
        vieja = _captura()
        for f in vieja["filas"]:
            f["Veredicto"] = {"Compra": "COMPRA", "Venta": "VENTA DESACELERANDO"}[f.pop("Dirección")]
        self.assertEqual(self.va(vieja)["plan"]["pct"], 8.0)

    def test_guardado_hoy_en_fin_de_semana_o_sin_reparto(self):
        hoy = self.va(_captura(creada=datetime(2026, 12, 18, 10, 0, tzinfo=NY).timestamp()))["plan"]
        domingo = self.va(_captura(creada=datetime(2026, 12, 20, 10, 0, tzinfo=NY).timestamp()))["plan"]
        for p in (hoy, domingo):
            self.assertEqual((p["dias"], p["desde"], p["pct"]), (0, "2026-12-18", None))
        self.assertIsNone(self.va({**_captura(), "optimizacion": None})["plan"])
        # Antes del primer cierre que hay del SPY no se sabe.
        self.assertIsNone(self.va(_captura(creada=datetime(2020, 1, 2, tzinfo=NY).timestamp()))["plan"])

    def test_un_activo_sin_cierres_no_se_inventa(self):
        sin_xom = {t: s for t, s in CIERRES.items() if t != "XOM"}
        p = self.va(_captura(), cierres=sin_xom)["plan"]
        self.assertEqual((p["pct"], p["iguales"], p["faltan"], p["spy"]), (None, None, ["XOM"], 1.0))
        # Con un peso que no cambia nada sí se da el resultado.
        p = self.va(_captura(pesos=(("NVDA", "Compra", 0.98), ("XOM", "Venta", 0.02))), cierres=sin_xom)["plan"]
        self.assertEqual((p["pct"], p["faltan"]), (9.8, ["XOM"]))

    def test_lo_ganado_de_verdad_con_ventas_por_partes_y_el_mismo_dinero_en_el_spy(self):
        posiciones = [
            _pos("a", cantidad=6),
            _pos("a2", cantidad=4, estado="CERRADA", posicion_origen_id="a", pnl_usd_realizado=20.0, salida_ts="2026-12-16T12:00:00-05:00"),
            _pos("b", "XOM", direccion="SHORT", cantidad=10),
            _pos("fict", ficticia=True, cantidad=999),
            _pos("otro", portafolio_id="p2", cantidad=999),
            _pos("suelta", portafolio_id=None, cantidad=999),
        ]
        r = self.va(_captura(), posiciones)["real"]
        # 6 × 10 + 20 + 10 × 5, sobre los 2000 $ que se pusieron.
        self.assertEqual((r["usd"], r["pct"], r["abiertas"], r["cerradas"]), (130.0, 6.5, 2, 1))
        # SPY: 1600 $ hasta hoy (+1 %) y 400 $ hasta el día 16 (+0.4 %).
        self.assertAlmostEqual(r["spy"], (1600 * 1.0 + 400 * 0.4) / 2000, places=2)
        self.assertEqual((r["vendido"], r["abierto"]), (20.0, 110.0))
        self.assertIsNone(self.va(_captura(), posiciones[3:])["real"])
        # Con su capital, los % son sobre él: vender y volver a invertir no los encoge.
        con = sp.como_va(_captura(), posiciones, CIERRES, CIERRES["SPY"], lambda t: float(CIERRES[t].iloc[-1]), 4000.0)["real"]
        self.assertEqual((con["usd"], con["pct"], con["spy"]), (130.0, 3.25, 0.44))

    def test_comprar_mas_dias_despues_cuenta_desde_ese_dia(self):
        lote = {"ts": "2026-12-17T12:00:00-05:00", "cantidad": 5, "precio": 108.0, "precio_promedio": 104.0}
        r = self.va(_captura(), [_pos("a", cantidad=10, precio_entrada=104.0, historial_scale_in=[lote])])["real"]
        self.assertEqual((r["usd"], r["spy"]), (60.0, round((500 * 1.0 + 540 * 100 * (505 / 504 - 1)) / 1040, 2)))
        # Comprada hoy, o después del último cierre: el SPY aún no se ha movido.
        r = self.va(_captura(), [_pos("a", entrada_ts="2026-12-21T09:40:00-05:00")])["real"]
        self.assertEqual(r["spy"], 0.0)

    def test_por_meses_y_anos_con_compras_y_ventas_por_partes(self):
        dias = ("2025-11-28", "2025-12-31", "2026-01-30", "2026-02-27")
        serie = lambda *v: pd.Series([float(x) for x in v], index=[pd.Timestamp(d, tz=NY) for d in dias])  # noqa: E731
        cierres = {"NVDA": serie(110, 120, 100, 130), "XOM": serie(100, 90, 95, 95)}
        lote = {"ts": "2026-01-15T12:00:00-05:00", "cantidad": 5, "precio": 130.0, "precio_promedio": 115.0}
        # 10 a 100; vende 5 a 120 en diciembre; compra 5 a 130 en enero.
        a = _pos("a", cantidad=10, precio_entrada=115.0, entrada_ts="2025-11-10T12:00:00-05:00", historial_scale_in=[lote])
        a2 = _pos("a2", cantidad=5, estado="CERRADA", posicion_origen_id="a", entrada_ts=a["entrada_ts"], pnl_usd_realizado=100.0, salida_ts="2025-12-20T12:00:00-05:00")
        x = _pos("x", "XOM", direccion="SHORT", cantidad=10, entrada_ts="2025-12-05T12:00:00-05:00")
        va = lambda c, hoy=date(2026, 3, 2): sp.como_va(_captura(), [a, a2, x], c, CIERRES["SPY"], lambda t: float(c[t].iloc[-1]) if t in c else 95.0, 1000.0, hoy)["real"]  # noqa: E731
        r = va(cierres)
        # Llevaba 100 en noviembre; 100 + 5×20 + 100 en diciembre; 100 − 150 + 50 en enero; 100 + 150 + 50 en febrero y ahora.
        esperado = [("2026-03", 0.0), ("2026-02", 30.0), ("2026-01", round(-100 * 300 / 1300, 2)), ("2025-12", round(100 * 200 / 1100, 2)), ("2025-11", 10.0)]
        self.assertEqual([(m["mes"], m["pct"]) for m in r["meses"]], esperado)
        self.assertEqual(r["anos"], [{"ano": 2026, "pct": 0.0}, {"ano": 2025, "pct": 30.0}])
        # Juntos dan el total.
        junto = 1.0
        for m in r["meses"]:
            junto *= 1 + m["pct"] / 100
        self.assertAlmostEqual(100 * (junto - 1), r["pct"], delta=0.05)
        # Sin los cierres de uno que tenía de un mes a otro no se inventa.
        self.assertEqual((va({"NVDA": cierres["NVDA"]})["meses"], va({"NVDA": cierres["NVDA"]})["anos"]), ([], []))
        self.assertEqual(sp.cierres_que_faltan(_captura(), [a, a2, x], {"XOM": cierres["XOM"]}, date(2026, 3, 2)), {"NVDA"})
        self.assertEqual(sp.cierres_que_faltan(_captura(), [_pos("b")], {}, date(2026, 12, 20)), set())

    def test_en_su_primer_mes_el_mes_y_el_ano_son_el_total(self):
        r = sp.como_va(_captura(), [_pos("a")], CIERRES, CIERRES["SPY"], lambda t: 110.0, 4000.0, date(2026, 12, 20))["real"]
        self.assertEqual((r["pct"], r["meses"], r["anos"]), (2.5, [{"mes": "2026-12", "pct": 2.5}], [{"ano": 2026, "pct": 2.5}]))


class TestApiSeguimiento(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        env = patch.dict(os.environ, _env_aislado(Path(self._tmp.name)), clear=False)
        env.start()
        self.addCleanup(env.stop)
        rutas_radar.limpiar_cache_radar()
        self.client = TestClient(app)
        self.params()
        diario = {t: {"1D": pd.DataFrame({c: s for c in ("Open", "High", "Low", "Close")} | {"Volume": s * 10})} for t, s in CIERRES.items()}
        self.paquete = {"id": "p1", "tickers": list(CIERRES), "intra": {}, "diario": diario}
        cuadro = pd.DataFrame([{"Ticker": t, "Veredicto": "COMPRA", "Score_Total": 5.0, "Acciones": 1, "SL": 90.0, "TP": 130.0, "Riesgo_USD": 5.0} for t in CIERRES])
        leer = lambda *a, **k: ({"id": "p1"}, self.paquete)  # noqa: E731
        for ruta, falso in (
            ("rutas.portafolio_seguimiento.leer_paquete_datos_vivo_seguro", leer),
            ("rutas.portafolio.leer_paquete_datos_vivo_seguro", leer),
            ("lectura_segura.leer_paquete_datos_vivo_seguro", leer),
            ("rutas.portafolio._cuadro_de_marco", lambda *a, **k: (cuadro, "motor")),
        ):
            p = patch(f"api.{ruta}", side_effect=falso)
            p.start()
            self.addCleanup(p.stop)
        self.capturas = [_captura(), _captura("p2")]
        p = patch.object(capturas_portafolio, "listar", side_effect=lambda *a, **k: list(self.capturas))
        p.start()
        self.addCleanup(p.stop)
        p = patch.object(capturas_portafolio, "ids_guardados", side_effect=lambda: {c["id"] for c in self.capturas})
        p.start()
        self.addCleanup(p.stop)

    def params(self, **k):
        params = {"marco": "1D", "tickers": list(CIERRES), "capital": 10_000.0, "gestion_riesgo_activa": True, "exposicion_max_pct": 50.0, **k}
        motor_estado.guardar_foto_config({"params": params, "estado_ui": {}, "firma_eval": "f"})

    def comprar(self, *compras, ident="p1", **kw):
        base = {"ticker": "NVDA", "acciones": 10, "precio": 110.0}
        return self.client.post(f"/api/portafolio/capturas/{ident}/compras", json={"compras": [{**base, **c} for c in compras]}, **kw)

    def abiertas(self):
        return [p for p in PositionManager.cargar_posiciones() if p["estado"] == "ABIERTA"]

    def test_registra_todas_y_la_siguiente_parte_se_suma(self):
        r = self.comprar({"sl": 100, "tp": 140}, {"ticker": "xom", "venta": True, "acciones": 5, "precio": 95})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertIn("2 posiciones nuevas", r.json()["mensaje"])
        self.assertEqual(r.json()["aviso"], "")
        a, b = self.abiertas()
        self.assertEqual((a["ticker"], a["sl"], a["tp"], a["marco"], a["setup"], a["portafolio_id"]), ("NVDA", 100.0, 140.0, "1D", "Portafolio", "p1"))
        self.assertEqual((b["ticker"], b["direccion"], b["sl"], b["ficticia"]), ("XOM", "SHORT", None, False))
        # Segunda parte: misma posición, precio promedio y el Stop que ya tenía. Y avisa si te pasas de tu máximo.
        r = self.comprar({"acciones": 40, "precio": 120.0, "sl": 1})
        self.assertIn("1 compra sumada", r.json()["mensaje"])
        self.assertIn("50 %", r.json()["aviso"])
        a = self.abiertas()[0]
        self.assertEqual((len(self.abiertas()), a["cantidad"], a["precio_entrada"], a["sl"]), (2, 50.0, 118.0, 100.0))
        # El mismo activo en otro portafolio es otra posición, aunque sea la misma compra.
        self.comprar({}, ident="p2")
        self.assertEqual([p["portafolio_id"] for p in self.abiertas()], ["p1", "p1", "p2"])

    def test_el_capital_no_baja_de_lo_invertido(self):
        PositionManager.guardar_posiciones([
            _pos("a"), _pos("b", tk="XOM", direccion="SHORT", cantidad=5), _pos("cerrada", estado="CERRADA", precio_salida=105, salida_ts="2026-12-16"),
            _pos("otro", portafolio_id="p2"), _pos("suelta", portafolio_id=None),
        ])  # fmt: skip
        with patch.object(capturas_portafolio, "cambiar_capital", return_value=True) as cambiar:
            poner = lambda n: self.client.put("/api/portafolio/capturas/p1/capital", json={"capital": n})  # noqa: E731
            r = poner(1499)
            self.assertEqual(r.status_code, 422, r.text)
            self.assertIn("$1,500.00", r.json()["detail"])
            cambiar.assert_not_called()
            self.assertEqual([poner(n).status_code for n in (1500, 9000)], [200, 200])

    def test_si_una_no_vale_no_se_registra_ninguna(self):
        PositionManager.guardar_posiciones([_pos("mia", portafolio_id=None)])
        antes = PositionManager.cargar_posiciones()
        for mala in ({"ticker": "AMD"}, {"venta": True}, {"acciones": 1.5}, {"sl": 200}, {"tp": 50}):
            r = self.comprar({"ticker": "XOM", "venta": True, "precio": 95}, mala)
            self.assertEqual(r.status_code, 422, (mala, r.text))
            self.assertIn("No se registró ninguna", r.json()["detail"])
            self.assertEqual(PositionManager.cargar_posiciones(), antes)
        self.assertEqual(self.comprar({"acciones": 0}).status_code, 422)
        self.assertEqual(self.client.post("/api/portafolio/capturas/p1/compras", json={"compras": []}).status_code, 422)
        self.assertEqual(self.comprar({}, ident="nada").status_code, 404)
        self.assertEqual(self.comprar({}, headers={"origin": "http://malo.com"}).status_code, 403)
        self.params(permitir_fraccionadas=True)
        self.assertEqual(self.comprar({"acciones": 1.5}).status_code, 200)

    def ahora(self, **k):
        return self.client.get("/api/portafolio/ahora", params={"marco": "1D", "compras": "NVDA", "ventas": "XOM", "captura": "p1", **k}).json()

    def test_registrar_dos_veces_lo_mismo_solo_cuenta_una(self):
        dos = ({"tenia": 0}, {"ticker": "XOM", "venta": True, "precio": 95, "tenia": 0})
        self.assertEqual(self.comprar(*dos).status_code, 200)
        antes = PositionManager.cargar_posiciones()
        r = self.comprar(*dos)
        self.assertEqual(r.status_code, 409, r.text)
        self.assertIn("NVDA, XOM", r.json()["detail"])
        # Con una sola que haya cambiado, tampoco entran las demás.
        self.assertEqual(self.comprar({"tenia": 10}, dos[1]).status_code, 409)
        self.assertEqual(PositionManager.cargar_posiciones(), antes)
        # Las de otro portafolio no cuentan, y la siguiente parte sí entra.
        self.assertEqual(self.comprar({"tenia": 0}, ident="p2").status_code, 200)
        self.assertEqual(self.comprar({"tenia": 10}).status_code, 200)
        self.assertEqual(self.abiertas()[0]["cantidad"], 20)

    def test_las_compras_llevan_la_fecha_y_hora_escritas(self):
        post = lambda c, ts: self.client.post("/api/portafolio/capturas/p1/compras", json={"compras": [{"ticker": "NVDA", "acciones": 10, "precio": 110.0, **c}], "entrada_ts": ts})  # noqa: E731
        r = post({}, "2026-12-16T10:30")
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self.abiertas()[0]["entrada_ts"][:16], "2026-12-16T10:30")
        # Una parte más no puede ser de antes de la entrada, ni del futuro.
        antes = PositionManager.cargar_posiciones()
        self.assertEqual(post({}, "2026-12-15T10:30").status_code, 422)
        self.assertEqual(post({}, "2099-01-01T10:30").status_code, 422)
        self.assertEqual(post({}, "no es fecha").status_code, 422)
        # Con el mercado cerrado a esa hora: sábado, o antes de abrir.
        for cerrado in ("2026-12-19T11:00", "2026-12-17T08:00"):
            r = post({}, cerrado)
            self.assertEqual(r.status_code, 422, (cerrado, r.text))
            self.assertIn("La bolsa no opera", r.json()["detail"])
        self.assertEqual(PositionManager.cargar_posiciones(), antes)
        self.assertEqual(post({}, "2026-12-17T11:00").status_code, 200)
        self.assertEqual(self.abiertas()[0]["cantidad"], 20)

    def test_un_precio_irreal_no_se_registra(self):
        r = self.comprar({"ticker": "XOM", "venta": True, "precio": 95}, {"precio": 1100})
        self.assertEqual(r.status_code, 422)
        self.assertIn("irreal", r.json()["detail"])
        self.assertEqual(self.abiertas(), [])
        # Sin precio con que comparar, vale el tuyo.
        self.paquete["diario"].pop("NVDA")
        self.assertEqual(self.comprar({"precio": 1100}).status_code, 200)

    def test_la_campana_usa_los_pesos_guardados(self):
        self.assertIsNone(self.ahora()["meses"])  # con 5 días no hay meses
        dias = pd.bdate_range("2026-01-02", periods=200, tz=NY)
        sube = pd.Series(100 * 1.001 ** pd.RangeIndex(200).to_numpy(), index=dias)
        for t in ("NVDA", "XOM"):
            self.paquete["diario"][t] = {"1D": pd.DataFrame({c: sube for c in ("Open", "High", "Low", "Close", "Volume")})}
        m = self.ahora()["meses"]
        # 0.6 en compra y 0.4 en venta de lo mismo: la cartera gana 0.2 de lo que sube cada día.
        self.assertAlmostEqual(m["medio"], (1.0002**21 - 1) * 100, places=6)
        self.assertEqual(m["hasta"], str(dias[-1].date()))
        self.capturas[0]["optimizacion"]["resultado"]["filas"] = [{"Ticker": "NVDA", "Peso óptimo": 100.0}, {"Ticker": "XOM", "Peso óptimo": 0.0}]
        self.assertAlmostEqual(self.ahora()["meses"]["medio"], (1.001**21 - 1) * 100, places=6)
        # Si algo falla, lo demás sigue saliendo.
        with patch.object(sp, "campana", side_effect=ValueError):
            d = self.ahora()
        self.assertEqual((d["meses"], d["disponible"]), (None, True))

    def test_dice_lo_que_ya_vendiste_las_compras_y_el_capital_libre(self):
        self.comprar({})
        self.comprar({}, ident="p2")
        ident = self.abiertas()[0]["id"]
        PositionManager.cerrar_posicion(ident, precio_salida=120.0, motivo_cierre="Manual", cantidad_cerrar=4)
        d = self.ahora()
        self.assertEqual(d["vendidas"], [{"ticker": "NVDA", "venta": False, "acciones": 4.0}])
        self.assertEqual([(p["acciones"], p["compras"], p["coste"]) for p in d["posiciones"] if p["suya"]], [(6.0, 1, 660.0)])
        # El otro portafolio también gasta del mismo capital.
        self.assertEqual(d["capital_libre"], 10_000 - 16 * 110)
        PositionManager.cerrar_posicion(ident, precio_salida=90.0, motivo_cierre="SL")
        self.assertEqual(self.ahora()["vendidas"][0]["acciones"], 10.0)

    def test_lo_comprado_antes_de_elegir_las_partes_no_gasta_ninguna(self):
        lote = lambda ts: {"ts": ts, "cantidad": 1, "precio": 100.0}  # noqa: E731
        p = _pos("a", historial_scale_in=[lote("2026-12-16T12:00:00-05:00"), lote("2026-12-18T12:00:00-05:00")])
        self.assertEqual([sp.compras_hechas(p, d) for d in (None, "2026-12-17T00:00:00-05:00", "2026-12-19T00:00:00-05:00")], [3, 1, 0])
        self.comprar({})
        self.capturas[0]["optimizacion"]["partes_desde"] = {"NVDA": "2099-01-01T00:00:00-05:00"}
        self.assertEqual([(x["compras"], x["hechas"]) for x in self.ahora()["posiciones"] if x["suya"]], [(0, 1)])

    def test_junta_lo_que_ya_vendiste_de_cada_activo(self):
        v = lambda i, n, usd, **k: _pos(i, estado="CERRADA", cantidad=n, pnl_usd_realizado=usd, precio_salida=99.0, salida_ts="2026-12-17T12:00:00-05:00", **k)  # noqa: E731
        ventas = rentabilidad_portafolio._ventas([_pos("a"), v("b", 5, -5.4), v("c", 3.5, -3.24), v("d", 2, 4, tk="XOM", direccion="SHORT")])
        self.assertEqual(ventas, [{"ticker": "NVDA", "venta": False, "acciones": 8.5, "usd": -8.64}, {"ticker": "XOM", "venta": True, "acciones": 2, "usd": 4.0}])

    def test_al_comprar_otra_vez_lo_vendido_deja_de_contar(self):
        lote = {"ts": "2026-12-18T12:00:00-05:00", "cantidad": 5, "precio": 100.0}
        cerrada = _pos("a2", estado="CERRADA", cantidad=4, posicion_origen_id="a", salida_ts="2026-12-17T12:00:00-05:00")
        self.assertEqual(sp.vendidas("p1", [_pos("a"), cerrada]), {("NVDA", False): 4})
        self.assertEqual(sp.vendidas("p1", [_pos("a", historial_scale_in=[lote]), cerrada]), {})
        self.assertEqual(sp.vendidas("p1", [_pos("b", entrada_ts="2026-12-18T12:00:00"), cerrada]), {})
        self.assertEqual(sp.vendidas("p1", [{**cerrada, "ficticia": True}, {**cerrada, "portafolio_id": "p2"}]), {})
        # También si después de vender dijiste de volver a comprarlo o cambiaste sus partes; si fue antes, o de otro, no.
        con = lambda k, tk, dia: sp.vendidas("p1", [cerrada], {"optimizacion": {k: {tk: f"2026-12-{dia}T12:00:00-05:00"}}})  # noqa: E731
        for k in ("partes_desde", "vuelve_desde"):
            self.assertEqual([con(k, "NVDA", 18), con(k, "NVDA", 16), con(k, "XOM", 18)], [{}, {("NVDA", False): 4}, {("NVDA", False): 4}])

    def test_vender_para_volver_a_su_peso_no_es_salirse(self):
        c = _captura(pesos=(("NVDA", "Compra", 50.0), ("XOM", "Venta", 50.0)))
        venta = lambda n, precio, dia=17, **k: _pos(f"v{dia}", estado="CERRADA", cantidad=n, posicion_origen_id="a", precio_salida=precio,  # noqa: E731
                                                    pnl_usd_realizado=n * (precio - 100.0), salida_ts=f"2026-12-{dia}T12:00:00-05:00", **k)  # fmt: skip
        ver = lambda *p, capital=1000.0, precio=None: sp.vendidas("p1", list(p), c, capital, precio)  # noqa: E731
        # 5 acciones a 100 que doblan: al vender 1.25 aún pesan la mitad. Quedarse con 1.75 ya es salir de una parte.
        self.assertEqual(ver(_pos("a", cantidad=3.75), venta(1.25, 200.0)), {})
        self.assertEqual(ver(_pos("a", cantidad=1.75), venta(1.25, 200.0), venta(2, 200.0, 18)), {("NVDA", False): 2})
        # Cerrarla entera siempre es salir, y sin saber su capital se cuenta todo.
        self.assertEqual(ver(venta(5, 70.0)), {("NVDA", False): 5})
        self.assertEqual(ver(_pos("a", cantidad=3.75), venta(1.25, 200.0), capital=None), {("NVDA", False): 1.25})
        # Con lo demás perdiendo había menos dinero: lo que quedó seguía en su peso.
        otra = _pos("x", "XOM", direccion="SHORT", cantidad=5)
        self.assertEqual(ver(_pos("a", cantidad=4), venta(1, 100.0), otra), {("NVDA", False): 1})
        self.assertEqual(ver(_pos("a", cantidad=4), venta(1, 100.0), otra, precio=lambda t: 130.0), {})

    def test_lo_ganado_al_vender_es_dinero_del_portafolio(self):
        self.capturas = [{**_captura(), "capital": 2000.0}]
        cerrar = lambda **k: _pos("v", estado="CERRADA", salida_ts="2026-12-17T12:00:00-05:00", **k)  # noqa: E731
        queda = lambda: rutas_seguimiento.le_queda(self.capturas[0])  # noqa: E731
        PositionManager.guardar_posiciones([_pos("a"), cerrar(precio_salida=140.0, pnl_usd_realizado=400.0), _pos("s", portafolio_id="p2", estado="CERRADA", pnl_usd_realizado=999.0)])
        self.assertEqual((queda(), self.ahora()["ganado"]), (1400.0, 400.0))
        PositionManager.guardar_posiciones([_pos("a"), cerrar(precio_salida=70.0, pnl_usd_realizado=-300.0)])
        self.assertEqual((queda(), self.ahora()["ganado"]), (700.0, -300.0))
        # Con esa pérdida, para pagar los 1000 $ que hay puestos hacen falta 1300 $.
        with patch.object(capturas_portafolio, "cambiar_capital", return_value=True):
            poner = lambda n: self.client.put("/api/portafolio/capturas/p1/capital", json={"capital": n})  # noqa: E731
            self.assertEqual([poner(n).status_code for n in (1299, 1300)], [422, 200])
            self.assertIn("$1,300.00", poner(1299).json()["detail"])

    def test_con_sus_activos_fuera_del_radar_siguen_sus_posiciones(self):
        PositionManager.guardar_posiciones([_pos("a")])
        for tickers in (["AMD"], []):
            self.params(tickers=tickers)
            d = self.ahora()
            self.assertEqual([(p["id"], p["precio"]) for p in d["posiciones"]], [("a", 110.0)], tickers)
            self.assertEqual((d["gestion_riesgo_activa"], d["capital"], d["capital_libre"]), (True, 10_000.0, 9_000.0))
        with patch("api.rutas.replay.leer_estado_replay_memoria", return_value=(True, "", False)):
            self.assertIsNone(self.ahora()["posiciones"])

    def test_la_de_un_portafolio_que_ya_no_esta_cuenta_como_de_ninguno(self):
        self.paquete["intra"] = {"NVDA": {"5m": self.paquete["diario"]["NVDA"]["1D"]}}
        self.params(limite_perdida_diaria_activo=True, limite_operaciones_dia=9)
        hoy = datetime.now(NY).replace(microsecond=0).isoformat()
        PositionManager.guardar_posiciones([_pos("h", portafolio_id="ya_no", marco="5m", entrada_ts=hoy), _pos("a", marco="5m", entrada_ts=hoy)])
        d = self.client.get("/api/posiciones/vista").json()
        self.assertEqual((d["eod"]["n_total"], d["eod"]["n_portafolio"], d["limite_diario"]["operaciones_hoy"]), (1, 1, 1))
        # Sin poder leer los portafolios no se cierra ninguna que lleve uno.
        with patch.object(capturas_portafolio, "ids_guardados", return_value=None):
            self.client.post("/api/posiciones/cerrar-eod", json={"confirmar": True})
            self.assertEqual(len(self.abiertas()), 2)
        self.client.post("/api/posiciones/cerrar-eod", json={"confirmar": True})
        self.assertEqual([p["id"] for p in self.abiertas()], ["a"])

    def test_en_replay_no_se_registra_ni_se_enlaza(self):
        PositionManager.guardar_posiciones([_pos("a")])
        with patch("api.rutas.replay.leer_estado_replay_memoria", return_value=(True, "", False)):
            self.assertEqual(self.comprar({}).status_code, 409)
            self.assertEqual(self.client.put("/api/portafolio/capturas/p1/posiciones", json={"posicion": "a", "enlazar": False}).status_code, 409)
            self.assertEqual(self.client.get("/api/portafolio/capturas/como-va?ids=p1").json(), {})

    def test_enlazar_y_soltar_las_que_ya_tenias(self):
        PositionManager.guardar_posiciones(
            [
                _pos("a", portafolio_id=None), _pos("a2", portafolio_id=None, posicion_origen_id="a", es_parcial=True, estado="CERRADA", precio_salida=105, salida_ts="2026-12-16"),
                _pos("de_otro", portafolio_id="p2"), _pos("de_uno_borrado", portafolio_id="ya_no"), _pos("intradia", portafolio_id=None, marco="5m"),
                _pos("lado", portafolio_id=None, direccion="SHORT"), _pos("ajena", "AMD", portafolio_id=None), _pos("fict", portafolio_id=None, ficticia=True),
            ]
        )  # fmt: skip
        pedir = lambda: {p["id"]: p["suya"] for p in self.client.get("/api/portafolio/ahora", params={"marco": "1D", "compras": "NVDA", "ventas": "XOM", "captura": "p1"}).json()["posiciones"]}
        cambiar = lambda i, e: self.client.put("/api/portafolio/capturas/p1/posiciones", json={"posicion": i, "enlazar": e}).status_code
        self.assertEqual(pedir(), {"a": False, "de_uno_borrado": False})
        self.assertEqual(cambiar("a", True), 200)
        self.assertEqual(pedir(), {"a": True, "de_uno_borrado": False})
        # Con su venta parcial.
        self.assertEqual({p["id"] for p in PositionManager.cargar_posiciones() if p.get("portafolio_id") == "p1"}, {"a", "a2"})
        self.assertEqual([cambiar(i, True) for i in ("de_otro", "intradia", "lado", "ajena", "fict", "nada")], [404] * 6)
        self.assertEqual(cambiar("a", False), 200)
        self.assertNotIn("portafolio_id", next(p for p in PositionManager.cargar_posiciones() if p["id"] == "a"))
        # Sin decir de qué portafolio guardado, no hay posiciones.
        self.assertIsNone(self.client.get("/api/portafolio/ahora", params={"marco": "1D", "compras": "NVDA"}).json()["posiciones"])

    def test_no_se_enlaza_lo_que_no_cabe_en_su_capital(self):
        self.capturas = [{**_captura(), "capital": 1500.0}]
        PositionManager.guardar_posiciones([_pos("suya"), _pos("mil", portafolio_id=None), _pos("poca", portafolio_id=None, cantidad=5)])
        poner = lambda i, e=True: self.client.put("/api/portafolio/capturas/p1/posiciones", json={"posicion": i, "enlazar": e})  # noqa: E731
        self.assertEqual(self.client.get("/api/posiciones/vista").json()["portafolios"][0]["libre"], 500.0)
        antes = PositionManager.cargar_posiciones()
        crear = {"ticker": "NVDA", "precio_entrada": 110, "cantidad": 5, "marco": "1D", "ignorar_limites_riesgo": True, "permitir_fuera_mercado": True,
                 "permitir_duplicado": True, "entrada_ts": "2026-12-18T11:00:00", "portafolio_id": "p1"}  # fmt: skip
        for r in (
            poner("mil"),
            self.client.patch("/api/posiciones/mil", json={"ignorar_limites_riesgo": True, "portafolio_id": "p1"}),
            self.client.post("/api/posiciones", json=crear),
        ):
            self.assertEqual(r.status_code, 422, r.text)
            self.assertIn("le quedan $500.00", r.json()["detail"])
        self.assertEqual(PositionManager.cargar_posiciones(), antes)
        # La que cabe entra, la que ya era suya no cuenta dos veces y soltar se puede siempre.
        self.assertEqual([poner("poca").status_code, poner("suya").status_code, poner("suya", False).status_code, poner("mil").status_code], [200] * 4)

    def test_un_activo_con_0_por_ciento_no_se_puede_enlazar(self):
        self.capturas = [_captura(pesos=(("NVDA", "Compra", 0), ("XOM", "Venta", 100)))]
        PositionManager.guardar_posiciones([_pos("libre", portafolio_id=None), _pos("ya_suya")])
        poner = lambda i, e: self.client.put("/api/portafolio/capturas/p1/posiciones", json={"posicion": i, "enlazar": e}).status_code  # noqa: E731
        self.assertEqual(self.client.get("/api/posiciones/vista").json()["portafolios"][0]["activos"], [{"ticker": "XOM", "venta": True}])
        self.assertEqual({p["id"]: p["suya"] for p in self.ahora()["posiciones"]}, {"ya_suya": True})
        self.assertEqual(poner("libre", True), 404)
        r = self.client.patch("/api/posiciones/libre", json={"ignorar_limites_riesgo": True, "portafolio_id": "p1"})
        self.assertEqual((r.status_code, "0 %" in r.json()["detail"]), (422, True))
        self.assertEqual(self.comprar({}).status_code, 422)
        # La que ya se enlazó se sigue viendo y se puede soltar.
        self.assertEqual(poner("ya_suya", False), 200)
        self.assertEqual(self.ahora()["posiciones"], [])

    def test_elegir_el_portafolio_al_crear_la_posicion(self):
        crear = lambda **k: self.client.post("/api/posiciones", json={"ticker": "NVDA", "precio_entrada": 110, "cantidad": 5, "marco": "5m", "ignorar_limites_riesgo": True, "permitir_fuera_mercado": True, "permitir_duplicado": True, "entrada_ts": "2026-12-18T11:00:00", "portafolio_id": "p1", **k})  # noqa: E731  # fmt: skip
        r = crear()
        self.assertEqual(r.status_code, 201, r.text)
        self.assertIn("Es del portafolio 💾 15/12 11:00", r.json()["mensaje"])
        # De un marco intradía pasa al del portafolio; uno largo se respeta.
        self.assertEqual([(p["portafolio_id"], p["marco"]) for p in self.abiertas()], [("p1", "1D")])
        self.assertEqual(crear(marco="1W", ticker="XOM", direccion="SHORT", precio_entrada=95).json()["posicion"]["marco"], "1W")
        for n, vacio in ((6, None), (7, "")):
            r = crear(portafolio_id=vacio, cantidad=n)
            self.assertEqual(r.status_code, 201, r.text)
            p = r.json()["posicion"]
            self.assertEqual((p.get("portafolio_id"), p["marco"]), (None, "5m"))
        antes = PositionManager.cargar_posiciones()
        for mala, codigo in (({"ticker": "AMD"}, 422), ({"direccion": "SHORT"}, 422), ({"ficticia": True}, 422), ({"portafolio_id": "nada"}, 404), ({"promediar_pos_id": antes[0]["id"]}, 422)):
            self.assertEqual(crear(**mala).status_code, codigo, mala)
        with patch("api.rutas.replay.leer_estado_replay_memoria", return_value=(True, "", False)):
            self.assertEqual(crear().status_code, 409)
            self.assertEqual(self.client.get("/api/posiciones/vista").json()["portafolios"], [])
        self.assertEqual(PositionManager.cargar_posiciones(), antes)
        # Sumar a una que ya es de un portafolio lo conserva.
        self.assertEqual(crear(portafolio_id=None, promediar_pos_id=antes[0]["id"], cantidad=8).status_code, 201)
        self.assertEqual(self.abiertas()[0]["portafolio_id"], "p1")

    def test_elegir_el_portafolio_al_editar_la_posicion(self):
        PositionManager.guardar_posiciones([
            _pos("a", portafolio_id=None, marco="15m"), _pos("a2", portafolio_id=None, marco="15m", posicion_origen_id="a", es_parcial=True, estado="CERRADA", precio_salida=105, salida_ts="2026-12-16"),
            _pos("fict", portafolio_id=None, ficticia=True), _pos("amd", "AMD", portafolio_id=None), _pos("huerfana", portafolio_id="ya_no"),
        ])  # fmt: skip
        editar = lambda i, **k: self.client.patch(f"/api/posiciones/{i}", json={"ignorar_limites_riesgo": True, **k})  # noqa: E731
        de = lambda: {p["id"]: (p.get("portafolio_id"), p["marco"]) for p in PositionManager.cargar_posiciones()}  # noqa: E731
        r = editar("a", portafolio_id="p1", nota="larga")
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual((r.json()["posicion"]["portafolio_id"], r.json()["posicion"]["nota"]), ("p1", "larga"))
        # Su venta parcial va con ella, con el marco en que se hizo.
        self.assertEqual((de()["a"], de()["a2"]), (("p1", "1D"), ("p1", "15m")))
        # Si no se dice nada del portafolio, se queda como está.
        editar("a", nota="otra")
        self.assertEqual(de()["a"], ("p1", "1D"))
        d = self.client.get("/api/posiciones/vista").json()
        self.assertEqual([p["id"] for p in d["portafolios"]], ["p1", "p2"])
        self.assertEqual(d["portafolios"][0]["activos"], [{"ticker": "NVDA", "venta": False}, {"ticker": "XOM", "venta": True}])
        self.assertEqual({f["id"]: f["detalle"]["portafolio_id"] for f in d["abiertas"]}, {"a": "p1", "fict": "", "amd": "", "huerfana": ""})
        # Pasarla a otro portafolio, y a ninguno.
        editar("a", portafolio_id="p2")
        self.assertEqual((de()["a"][0], de()["a2"][0]), ("p2", "p2"))
        self.assertIn("Ya no es de ningún portafolio", editar("a", portafolio_id=None).json()["mensaje"])
        self.assertEqual((de()["a"], de()["a2"][0]), ((None, "1D"), None))
        # Si no puede ser de ese portafolio, tampoco cambia lo demás; ni al revés.
        antes = PositionManager.cargar_posiciones()
        for i, k, codigo in (("fict", {"portafolio_id": "p1"}, 422), ("amd", {"portafolio_id": "p1"}, 422), ("a", {"portafolio_id": "nada"}, 404), ("a", {"portafolio_id": "p1", "cantidad": -1}, 422)):
            self.assertEqual(editar(i, nota="no", **k).status_code, codigo, (i, k))
        self.assertEqual(PositionManager.cargar_posiciones(), antes)

    def test_borrar_el_portafolio_no_borra_sus_posiciones(self):
        PositionManager.guardar_posiciones([_pos("a"), _pos("b", portafolio_id="p2")])
        with patch.object(capturas_portafolio, "borrar", return_value=1):
            self.assertEqual(self.client.post("/api/portafolio/capturas/eliminar", json={"ids": ["p1"]}).status_code, 200)
        self.assertEqual([(p["id"], p.get("portafolio_id")) for p in PositionManager.cargar_posiciones()], [("a", None), ("b", "p2")])

    def test_como_va_por_la_api_y_con_un_activo_que_ya_no_se_publica(self):
        self.comprar({"precio": 100.0})
        d = self.client.get("/api/portafolio/capturas/como-va?ids=p1,p2,nada").json()
        self.assertEqual(set(d), {"p1", "p2"})
        self.assertEqual((d["p1"]["plan"]["pct"], d["p1"]["real"]["usd"], d["p2"]["real"]), (8.0, 100.0, None))
        xom = self.paquete["diario"].pop("XOM")["1D"]["Close"]
        with patch("nucleo.historico_largo.cierres", return_value={"XOM": xom}) as largo:
            self.assertEqual(self.client.get("/api/portafolio/capturas/como-va?ids=p1").json()["p1"]["plan"]["pct"], 8.0)
        largo.assert_called_once_with(["XOM"])
        self.assertEqual(self.client.get("/api/portafolio/capturas/como-va").json(), {})

    def test_el_precio_es_el_mismo_que_en_posiciones(self):
        # La última vela de 5m no es el cierre oficial del día (110).
        cinco = (self.paquete["diario"]["NVDA"]["1D"] - 0.525).shift(freq="12h55min")
        self.paquete["intra"] = {"NVDA": {"5m": cinco}}
        d = self.ahora()
        propuesto = next(f["Precio"] for f in d["filas"] if f["Ticker"] == "NVDA")
        self.assertAlmostEqual(propuesto, 109.475, delta=0.0051)
        # Sin velas de 5m, el del mayor detalle que haya.
        self.assertEqual(next(f["Precio"] for f in d["filas"] if f["Ticker"] == "XOM"), 95.0)
        # Comprar a lo que propone no sale ganando ni perdiendo en ningún sitio.
        self.assertEqual(self.comprar({"precio": propuesto}).status_code, 200)
        self.assertEqual([p["precio"] for p in self.ahora()["posiciones"]], [propuesto])
        self.assertEqual(self.client.get("/api/portafolio/capturas/como-va?ids=p1").json()["p1"]["real"]["usd"], 0.0)
        abierta = self.client.get("/api/posiciones/vista").json()["abiertas"]
        self.assertIn("'PnL $': '$0.00'", str(abierta))
        # Al construir uno nuevo sigue siendo el cierre de su marco.
        with patch("nucleo.portafolio_sectores.obtener_sectores", return_value=dict.fromkeys(CIERRES, "Tecnología")):
            nuevo = self.client.get("/api/portafolio?marco=1D&direccion=Solo compras&max_por_sector=5&solo_veredicto=false&mano=NVDA").json()
        self.assertEqual([f["Precio"] for f in nuevo["filas"] if f["Ticker"] == "NVDA"], [110.0])

    def test_en_posiciones_dice_de_que_portafolio_es_y_el_cierre_del_dia_no_la_toca(self):
        cinco = self.paquete["diario"]["NVDA"]["1D"]
        self.paquete["intra"] = {"NVDA": {"5m": cinco}}
        PositionManager.guardar_posiciones([_pos("a", setup="Portafolio"), _pos("b", setup="E1"), _pos("c", setup="E1", portafolio_id=None)])
        d = self.client.get("/api/posiciones/vista").json()
        texto = str(d["abiertas"])
        self.assertIn("E1 · 💾 15/12 11:00", texto)
        self.assertEqual((d["eod"]["n_total"], d["eod"]["n_portafolio"]), (1, 2))
        r = self.client.post("/api/posiciones/cerrar-eod", json={"confirmar": True, "motivo_cierre": "Cierre EOD"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual([p["id"] for p in self.abiertas()], ["a", "b"])

    def test_el_diario_se_filtra_por_portafolio(self):
        cerr = {"estado": "CERRADA", "precio_salida": 120.0, "salida_ts": "2026-12-21T15:00:00-05:00", "motivo_cierre": "Manual"}
        PositionManager.guardar_posiciones([
            _pos("a", pnl_usd_realizado=10.0, **cerr), _pos("b", portafolio_id=None, pnl_usd_realizado=5.0, **cerr),
            _pos("c", portafolio_id="borrado", pnl_usd_realizado=1.0, **cerr), _pos("d", portafolio_id="p2"),
        ])
        ver = lambda **q: self.client.get("/api/posiciones/vista", params=q).json()["diario"]  # noqa: E731
        ids = lambda d: sorted(f["id"] for f in d["filas"])  # noqa: E731
        d = ver()
        # p2 solo tiene una abierta: no es una opción. La de un portafolio borrado cuenta como de ninguno.
        self.assertEqual([o["value"] for o in d["opciones_portafolios"]], ["ninguno", "p1"])
        self.assertEqual(ids(d), ["a", "b", "c"])
        self.assertEqual((ids(ver(portafolio="p1")), ver(portafolio="p1")["ganancia_neta"]), (["a"], "+$10.00"))
        self.assertEqual(ids(ver(portafolio="ninguno")), ["b", "c"])
        self.assertEqual(ids(ver(portafolio="ninguno", motivos="TP")), [])
        self.assertEqual(ids(ver(portafolio="borrado")), ["a", "b", "c"])

    def test_el_diario_resume_los_portafolios_cerrados(self):
        cerr = {"estado": "CERRADA", "precio_salida": 120.0, "motivo_cierre": "Manual"}
        PositionManager.guardar_posiciones([
            _pos("a", pnl_usd_realizado=10.0, salida_ts="2026-12-17T15:00:00-05:00", **cerr),
            _pos("b", "XOM", pnl_usd_realizado=-4.0, salida_ts="2026-12-21T15:00:00-05:00", **cerr),
            _pos("c", portafolio_id="p2", pnl_usd_realizado=7.0, salida_ts="2026-12-21T15:00:00-05:00", **cerr),
        ])
        ver = lambda **q: self.client.get("/api/posiciones/vista", params=q).json()["diario"]["portafolios_cerrados"]  # noqa: E731
        self.assertEqual(ver(), [])
        self.capturas[0].update(cerrado="2026-12-23T10:00:00-05:00", capital=1000.0, nombre="Uno")
        esperada = {"id": "p1", "nombre": "Uno", "cerrado": "2026-12-23T10:00:00-05:00", "desde": "2026-12-15", "hasta": "2026-12-21", "dias": 6, "capital": 1000.0,
                    "ganancia": 6.0, "operaciones": 2, "ganadoras": 1, "perdedoras": 1}  # fmt: skip
        self.assertEqual(ver(), [esperada])
        # Los filtros del Diario son de las operaciones: no quitan ninguno ni cambian sus cifras.
        self.assertEqual(ver(periodo="Rango personalizado", desde="2026-12-16", hasta="2026-12-18"), [esperada])
        self.assertEqual(ver(tipo="Solo ficticias"), [esperada])
        self.assertEqual(ver(portafolio="p2"), [esperada])
        # Sin sus operaciones en el Diario no se pierde: va por el día en que se cerró.
        PositionManager.guardar_posiciones([])
        fila = ver()[0]
        self.assertEqual((fila["desde"], fila["hasta"], fila["dias"], fila["ganancia"], fila["operaciones"]), (None, "2026-12-23", None, None, 0))

    def test_vender_una_parte_conserva_el_portafolio_y_viaja_al_exportar(self):
        self.comprar({})
        ident = self.abiertas()[0]["id"]
        PositionManager.cerrar_posicion(ident, precio_salida=120.0, motivo_cierre="Manual", cantidad_cerrar=4)
        self.assertEqual([p.get("portafolio_id") for p in PositionManager.cargar_posiciones()], ["p1", "p1"])
        self.assertEqual({exportar_importar._posicion_valida(p)["portafolio_id"] for p in PositionManager.cargar_posiciones()}, {"p1"})


if __name__ == "__main__":
    unittest.main()
