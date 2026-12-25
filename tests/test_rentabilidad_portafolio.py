"""💵 La rentabilidad de un portafolio guardado frente a una contabilidad aparte, y lo que pasa al corregir, borrar, cambiar el
capital o partirse una acción (nucleo/rentabilidad_portafolio.py)."""
from __future__ import annotations

from datetime import date, timedelta
import os
from pathlib import Path
import random
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
import pandas as pd

from api.main import app
from nucleo import capital_cuenta, capturas_portafolio, config_persistencia, seguimiento_portafolio as sp
from positions_manager import PositionManager as PM
from tests.test_api_lectura import _env_aislado

NY = "America/New_York"
DIAS = [d.tz_localize(NY) for d in pd.bdate_range("2026-08-03", "2026-12-23")]
HOY = date(2026, 12, 24)


def _serie(*tramos) -> pd.Series:
    """(desde qué día, cuánto vale)."""
    s = pd.Series(index=DIAS, dtype=float)
    for dia, v in tramos:
        s[s.index >= pd.Timestamp(dia, tz=NY)] = float(v)
    return s


SUBE = _serie(("2026-08-03", 100), ("2026-09-30", 110), ("2026-10-30", 120), ("2026-11-30", 130), ("2026-12-15", 140))
SPY = _serie(("2026-08-03", 500), ("2026-09-30", 510), ("2026-10-30", 520), ("2026-11-30", 530), ("2026-12-15", 540))


class _Aislado(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, _env_aislado(Path(tmp.name)))
        env.start()
        self.addCleanup(env.stop)

    def abrir(self, precio, n, dia, tk="AAA", direccion="LONG"):
        return PM.abrir_posicion(
            ticker=tk, direccion=direccion, precio_entrada=precio, cantidad=n, marco="1D", entrada_ts=pd.Timestamp(dia, tz=NY) + pd.Timedelta(hours=12),
            ignorar_limites_riesgo=True, permitir_duplicado=True, permitir_fuera_mercado=True, portafolio_id="p1",
        )["id"]  # fmt: skip

    def anadir(self, ident, n, precio, dia):
        PM.anadir_a_posicion(ident, cantidad_extra=n, precio_extra=precio, ignorar_limites_riesgo=True, ts_referencia_iso=pd.Timestamp(dia, tz=NY) + pd.Timedelta(hours=12))

    def vender(self, ident, precio, dia, n=None):
        return PM.cerrar_posicion(ident, precio_salida=precio, salida_ts=pd.Timestamp(dia, tz=NY) + pd.Timedelta(hours=13), cantidad_cerrar=n)["id"]

    def va(self, cierres=None, capital=10_000.0, hoy=HOY, precio=None, antes=None):
        cierres = {"AAA": SUBE, "SPY": SPY, **(cierres or {})}
        captura = {"id": "p1", "creada": DIAS[0].timestamp(), "filas": [], "optimizacion": None, "capital_antes": antes}
        return sp.como_va(captura, PM.cargar_posiciones(), cierres, cierres["SPY"], precio or (lambda t: float(cierres[t].iloc[-1])), capital, hoy=hoy)["real"]

    def meses(self, r):
        return {m["mes"][5:]: m["pct"] for m in r["meses"]}


class TestLibreta(_Aislado):
    def test_historias_al_azar_cuadran_con_una_contabilidad_aparte(self):
        dias = [d.tz_localize(NY) for d in pd.bdate_range("2025-10-01", "2026-12-23")]
        for semilla in range(60):
            rng = random.Random(semilla)
            cierres = {}
            for t in ("AAA", "BBB", "SPY"):
                p, v = rng.uniform(20, 900), []
                for _ in dias:
                    p *= 1 + rng.gauss(0.0004, 0.02)
                    v.append(round(p, 2))
                cierres[t] = pd.Series(v, index=dias)
            en = lambda t, d: float(cierres[t].iloc[max(i for i, x in enumerate(dias) if x.date() <= d)])  # noqa: E731, B023
            PM.guardar_posiciones([])
            capital, ops, tiene = 25_000.0, [], {}  # ops: (día, posición, ticker, signo, acciones, precio)
            for i in sorted(rng.sample(range(20, len(dias)), rng.randint(3, 12))):
                dia, que = dias[i].date(), rng.choice(("abrir", "anadir", "anadir", "parte", "parte", "todo"))
                if que == "abrir" or not tiene:
                    t, signo = rng.choice(("AAA", "BBB")), rng.choice((1, 1, -1))
                    precio = round(en(t, dia) * rng.uniform(0.985, 1.015), 2)
                    n = max(1.0, round(capital * rng.uniform(0.02, 0.2) / precio, 2))
                    ident = self.abrir(precio, n, dia, t, "LONG" if signo > 0 else "SHORT")
                    tiene[ident] = [t, signo, 0.0]
                else:
                    ident = rng.choice(list(tiene))
                    t, signo, habia = tiene[ident]
                    precio = round(en(t, dia) * rng.uniform(0.985, 1.015), 2)
                    n = max(0.5, round(habia * rng.uniform(0.1, 2), 2)) if que == "anadir" else habia if que == "todo" else round(habia * rng.uniform(0.2, 0.8), 2)
                    if que == "anadir":
                        self.anadir(ident, n, precio, dia)
                    else:
                        self.vender(ident, precio, dia, n)
                        n = -n
                ops.append((dia, ident, t, signo, n, precio))
                tiene[ident][2] = round(tiene[ident][2] + n, 4)
                if tiene[ident][2] <= 0:
                    del tiene[ident]

            def ganado(hasta):
                return sum(s * n * (en(t, hasta) - p) for d, _, t, s, n, p in ops if d <= hasta)  # noqa: B023

            def en_spy():
                total = 0.0
                for ident in {o[1] for o in ops}:  # noqa: B023
                    dentro = acciones = 0.0
                    for d, i, _, _, n, p in ops:  # noqa: B023
                        if i != ident:
                            continue
                        if n > 0:
                            dentro, total = dentro + n * p / en("SPY", d), total - n * p
                        else:
                            total, dentro = total + dentro * -n / acciones * en("SPY", d), dentro * (1 + n / acciones)
                        acciones += n
                    total += dentro * en("SPY", HOY)
                return total

            r = self.va(cierres, capital)
            with self.subTest(semilla=semilla):
                self.assertAlmostEqual(r["usd"], ganado(HOY), delta=0.3)
                self.assertAlmostEqual(r["spy"], 100 * en_spy() / capital, delta=0.02)
                inicios = [d.date() for d in pd.date_range(min(o[0] for o in ops).replace(day=1), HOY, freq="MS")]
                llevaba = [0.0, *(ganado(d - timedelta(days=1)) for d in inicios[1:]), ganado(HOY)]
                if min(llevaba) > -capital:
                    esperado = [100 * (b - a) / (capital + a) for a, b in zip(llevaba, llevaba[1:])][::-1]
                    self.assertEqual([m["mes"] for m in r["meses"]], [f"{d:%Y-%m}" for d in inicios][::-1])
                    for m, e in zip(r["meses"], esperado):
                        self.assertAlmostEqual(m["pct"], e, delta=0.02)

    def test_el_spy_solo_cuenta_el_dinero_mientras_esta_dentro(self):
        a = self.abrir(100, 50, "2026-08-10")
        self.vender(a, 100, "2026-08-12", 49)
        self.anadir(a, 49, 140, "2026-12-21")
        # 100 $ desde agosto (+8 %) y lo de esta semana, que aún no se ha movido.
        self.assertEqual(self.va()["spy"], 0.08)

    def test_corregir_la_entrada_despues_de_anadir_no_estropea_los_meses(self):
        a = self.abrir(1000, 10, "2026-08-10")
        self.anadir(a, 10, 110, "2026-10-05")
        PM.actualizar_posicion(a, precio_entrada=105)
        self.assertEqual(self.meses(self.va()), {"08": 0.0, "09": 1.0, "10": 1.98, "11": 1.94, "12": 1.9})
        # Si la mal escrita era la segunda, igual.
        PM.guardar_posiciones([])
        a = self.abrir(100, 10, "2026-08-10")
        self.anadir(a, 10, 150, "2026-10-05")
        PM.actualizar_posicion(a, precio_entrada=105)
        self.assertEqual(self.meses(self.va()), {"08": 0.0, "09": 1.0, "10": 1.98, "11": 1.94, "12": 1.9})

    def test_corregir_la_cantidad_o_borrar_lo_abierto_no_cuenta_acciones_que_no_hay(self):
        a = self.abrir(100, 10, "2026-08-10")
        self.anadir(a, 100, 100, "2026-10-05")
        PM.actualizar_posicion(a, cantidad=20)
        r = self.va()
        self.assertEqual((r["usd"], self.meses(r)["09"], self.meses(r)["12"]), (800.0, 1.0, 1.89))
        PM.guardar_posiciones([])
        a = self.abrir(100, 10, "2026-08-10")
        self.anadir(a, 30, 100, "2026-08-20")
        self.vender(a, 110, "2026-10-05", 5)
        PM.eliminar_posiciones_abiertas([a])
        self.assertEqual(self.meses(self.va()), {"08": 0.0, "09": 0.5, "10": 0.0, "11": 0.0, "12": 0.0})

    def test_un_split_corregido_a_mano(self):
        a = self.abrir(100, 10, "2026-08-10")
        self.anadir(a, 10, 110, "2026-10-05")
        self.vender(a, 120, "2026-11-05", 5)
        # Yahoo reparte los cierres de antes; las 15 que quedaban a 105 son 60 a 26,25.
        PM.actualizar_posicion(a, cantidad=60, precio_entrada=26.25)
        r = self.va({"AAA": SUBE / 4})
        self.assertEqual((r["usd"], self.meses(r)), (600.0, {"08": 0.0, "09": 1.0, "10": 1.98, "11": 1.46, "12": 1.44}))

    def test_una_compra_apuntada_con_fecha_anterior_cuenta_desde_su_dia(self):
        a = self.abrir(100, 10, "2026-10-05")
        self.anadir(a, 10, 100, "2026-08-10")
        self.assertEqual(self.meses(self.va()), {"08": 0.0, "09": 1.0, "10": 2.97, "11": 1.92, "12": 1.89})

    def test_el_dia_1_antes_de_abrir_la_bolsa_el_mes_empieza_en_cero(self):
        self.abrir(100, 50, "2026-08-10")
        noviembre = {t: s[s.index <= pd.Timestamp("2026-11-30", tz=NY)] for t, s in (("AAA", SUBE), ("SPY", SPY))}
        r = self.va(noviembre, hoy=date(2026, 12, 1), precio=lambda t: 129.9)
        self.assertEqual((r["usd"], self.meses(r)["12"]), (1495.0, 0.0))


class TestCapital(_Aislado):
    def test_cambiarlo_no_cambia_lo_que_ya_llevabas(self):
        self.abrir(100, 50, "2026-08-10")
        antes = self.va()
        self.assertEqual((antes["pct"], antes["spy"]), (20.0, 4.0))
        self.assertEqual(self.va(capital=20_000.0, antes=[{"hasta": "2026-12-24", "capital": 10_000.0}]), antes)
        # Desde el día siguiente cuenta el nuevo: +1500 $ sobre 10.000 $ y los 500 $ de después sobre 21.500 $.
        r = self.va(capital=20_000.0, antes=[{"hasta": "2026-12-10", "capital": 10_000.0}])
        self.assertEqual((r["usd"], r["pct"]), (2000.0, round(100 * (1.15 * (1 + 500 / 21_500) - 1), 2)))
        self.assertEqual((self.meses(r)["11"], self.meses(r)["12"]), (self.meses(antes)["11"], round(100 * 500 / 21_500, 2)))
        # El que cambiaste mientras lo montabas, el día de tu primera compra o antes, no cuenta.
        self.assertEqual(self.va(capital=10_000.0, antes=[{"hasta": "2026-08-10", "capital": 500.0}]), antes)

    def test_se_apunta_el_que_habia_una_vez_al_dia_y_viaja_al_exportar(self):
        filas = [{"Ticker": "AAA", "Dirección": "Compra", "Precio": 100.0}]
        c = capturas_portafolio.guardar({"marco": "1D", "direccion": "Solo compras", "max_por_sector": 2, "filas": filas, "gestion": {"capital": 10_000.0}})
        self.assertNotIn("capital_antes", c)
        for n in (10_000.0, 15_000.0, 20_000.0):
            self.assertTrue(capturas_portafolio.cambiar_capital(c["id"], n))
        guardada = capturas_portafolio.listar()[0]
        hoy = pd.Timestamp.now(tz=NY).date().isoformat()
        self.assertEqual((guardada["capital"], guardada["capital_antes"]), (20_000.0, [{"hasta": hoy, "capital": 10_000.0}]))
        self.assertEqual(capturas_portafolio._normalizar(guardada)["capital_antes"], guardada["capital_antes"])
        # Lo dañado se ignora.
        mala = {**guardada, "capital_antes": [{"hasta": "ayer", "capital": 5}, {"hasta": hoy, "capital": -5}, 3]}
        self.assertNotIn("capital_antes", capturas_portafolio._normalizar(mala))


class TestCorregirLaEntradaDeLoVendido(_Aislado):
    def setUp(self):
        super().setUp()
        for p in (
            patch("api.lectura_segura.leer_paquete_datos_vivo_seguro", return_value=(None, None)),
            patch("nucleo.market_service._descargar_diario_ref_yf_puro", return_value=pd.DataFrame()),
        ):
            p.start()
            self.addCleanup(p.stop)
        cfg = config_persistencia.cargar_configuracion()
        config_persistencia.guardar_configuracion({**cfg, "capital": 20_000.0})
        self.client = TestClient(app, base_url="http://127.0.0.1:8600")

    def cerrar(self, ident, precio, n):
        r = self.client.post(f"/api/posiciones/{ident}/cerrar", json={"precio_salida": precio, "motivo_cierre": "Manual", "cantidad_cerrar": n})
        self.assertEqual(r.status_code, 200, r.text)

    def vendidas(self):
        return [(p["precio_entrada"], p["pnl_usd_realizado"]) for p in PM.cargar_posiciones() if p["estado"] == "CERRADA"]

    def test_al_corregir_la_abierta_tambien_lo_vendido_y_el_capital(self):
        a = self.abrir(130, 10, "2026-12-21")
        self.cerrar(a, 110, 3)
        self.cerrar(a, 111, 2)
        self.assertEqual((self.vendidas(), capital_cuenta.capital_actual()), ([(130.0, -60.0), (130.0, -38.0)], 19_902.0))
        r = self.client.patch(f"/api/posiciones/{a}", json={"precio_entrada": 103.0})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertIn("lo que ya vendiste (5 acc): ganaste $37.00. 💰 Tu capital: $20,037.00.", r.json()["mensaje"])
        self.assertEqual((self.vendidas(), capital_cuenta.capital_actual()), ([(103.0, 21.0), (103.0, 16.0)], 20_037.0))
        # Cada cierre parte del capital que dejó el anterior.
        self.assertEqual([p["capital_cierre"]["antes"] for p in capital_cuenta.anotados(PM.cargar_posiciones())], [20_000.0, 20_021.0])
        # Cambiar otra cosa no toca las ventas.
        self.assertNotIn("vendiste", self.client.patch(f"/api/posiciones/{a}", json={"nota": "x"}).json()["mensaje"])

    def test_la_que_se_vendio_antes_de_anadir_se_corrige_en_el_diario(self):
        a = self.abrir(130, 10, "2026-12-21")
        self.cerrar(a, 110, 5)
        self.anadir(a, 5, 110, "2026-12-22")
        r = self.client.patch(f"/api/posiciones/{a}", json={"precio_entrada": 106.5})
        self.assertIn("Una venta de antes de añadir acciones se queda como estaba", r.json()["mensaje"])
        self.assertEqual(self.vendidas(), [(130.0, -100.0)])
        venta = next(p["id"] for p in PM.cargar_posiciones() if p["estado"] == "CERRADA")
        r = self.client.patch(f"/api/posiciones/cerradas/{venta}", json={"precio_entrada": 103.0})
        self.assertEqual((r.status_code, r.json()["detalle"]["precio_entrada"]), (200, 103.0))
        self.assertEqual((self.vendidas(), capital_cuenta.capital_actual()), ([(103.0, 35.0)], 20_035.0))
        for malo in (0, -5):
            self.assertEqual(self.client.patch(f"/api/posiciones/cerradas/{venta}", json={"precio_entrada": malo}).status_code, 422)
        self.assertEqual(self.vendidas(), [(103.0, 35.0)])

    def test_en_el_diario_se_corrigen_a_la_vez_todas_las_ventas_de_la_posicion(self):
        a, otra = self.abrir(130, 10, "2026-12-21"), self.abrir(130, 1, "2026-12-21")
        self.cerrar(a, 110, 4)
        self.cerrar(a, 110, 6)
        self.cerrar(otra, 110, 1)
        r = self.client.patch(f"/api/posiciones/cerradas/{a}", json={"precio_entrada": 100.0, "precio_salida": 112.0})
        self.assertIn("se corrigió en las 2 ventas", r.json()["mensaje"])
        self.assertEqual(sorted(self.vendidas()), [(100.0, 40.0), (100.0, 72.0), (130.0, -20.0)])
        self.assertEqual(capital_cuenta.capital_actual(), 20_092.0)

    def test_si_dejaria_la_cuenta_sin_dinero_no_cambia_nada(self):
        a, b = self.abrir(100, 400, "2026-12-21"), self.abrir(100, 1, "2026-12-21")
        self.cerrar(a, 100, 300)
        # Sacaste 500 $ antes del siguiente cierre: con esa pérdida no los habría habido.
        config_persistencia.guardar_configuracion({**config_persistencia.cargar_configuracion(), "capital": 19_500.0})
        self.cerrar(b, 100, 1)
        antes = PM.cargar_posiciones()
        r = self.client.patch(f"/api/posiciones/{a}", json={"precio_entrada": 180.0, "ignorar_limites_riesgo": True})
        self.assertEqual(r.status_code, 422, r.text)
        self.assertEqual((PM.cargar_posiciones(), capital_cuenta.capital_actual()), (antes, 19_500.0))


if __name__ == "__main__":
    unittest.main()
