"""Pruebas de `GET /api/portafolio` (pestaña 2️⃣ Portafolio) con datos temporales aislados y sin red."""
from __future__ import annotations

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import ANY, patch

import numpy as np
import pandas as pd
from fastapi.testclient import TestClient

from api.main import app
from api.rutas import radar as rutas_radar
from nucleo import motor_estado


def _env_aislado(base: Path) -> dict[str, str]:
    return {
        "TRADING_CONFIG_CSV": str(base / "user_config.csv"),
        "TRADING_DB_PATH": str(base / "senales.db"),
        "TRADING_SIGNALS_CSV": str(base / "senales.csv"),
        "TRADING_MOTOR_DIR": str(base / ".motor"),
        "TRADING_NTFY_DIR": str(base / ".ntfy"),
        "TRADING_POSITIONS_JSON": str(base / "user_positions.json"),
        "TRADING_PRESETS_JSON": str(base / "user_presets.json"),
        "TRADING_TICKER_CACHE_JSON": str(base / ".ticker_cache.json"),
    }


def _velas(precio: float) -> pd.DataFrame:
    idx = pd.date_range("2026-01-05 09:30", periods=30, freq="5min", tz="America/New_York")
    c = np.full(30, precio)
    return pd.DataFrame({"Open": c, "High": c + 1, "Low": c - 1, "Close": c, "Volume": np.full(30, 1000)}, index=idx)


CUADRO = pd.DataFrame(
    [
        {"Ticker": "NVDA", "Veredicto": "COMPRA", "Score_Total": 6.0, "Acciones": 2, "SL": 95.0, "TP": 110.0, "Riesgo_USD": 10.0},
        {"Ticker": "AMD", "Veredicto": "COMPRA", "Score_Total": 4.0, "Acciones": 1, "SL": 45.0, "TP": 60.0, "Riesgo_USD": 5.0},
        {"Ticker": "XOM", "Veredicto": "VENTA", "Score_Total": -5.0, "Acciones": 3, "SL": 120.0, "TP": 100.0, "Riesgo_USD": 9.0},
        {"Ticker": "SPY", "Veredicto": "COMPRA", "Score_Total": 7.0, "Acciones": 1, "SL": 500.0, "TP": 520.0, "Riesgo_USD": 8.0},
    ]
)
SECTORES = {"NVDA": "Tecnología", "AMD": "Tecnología", "XOM": "Energía"}


class TestApiPortafolio(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self._env = patch.dict(os.environ, _env_aislado(self.base), clear=False)
        self._env.start()
        rutas_radar.limpiar_cache_radar()
        self.client = TestClient(app)
        params = {"marco": "4h", "tickers": ["NVDA", "AMD", "XOM", "SPY"], "capital": 1000.0, "gestion_riesgo_activa": True}
        motor_estado.guardar_foto_config({"params": params, "estado_ui": {}, "firma_eval": "f", "ntfy_tema": "secreto"})
        intra = {tk: {"5m": _velas(p), "4h": _velas(p)} for tk, p in (("NVDA", 100), ("AMD", 50), ("XOM", 110), ("SPY", 510))}
        self.paquete = {"id": "p1", "tickers": list(intra), "intra": intra, "diario": {}}
        self._patches = [
            patch("api.rutas.portafolio.leer_paquete_datos_vivo_seguro", return_value=({"id": "p1"}, self.paquete)),
            patch("api.rutas.portafolio._cuadro_de_marco", return_value=(CUADRO, "motor")),
            patch("nucleo.portafolio_sectores._consultar_yahoo", side_effect=lambda tk: SECTORES.get(tk)),
            patch("api.rutas.portafolio_analisis.leer_paquete_datos_vivo_seguro", return_value=({"id": "p1"}, self.paquete)),
        ]
        self.mocks = [p.start() for p in self._patches]
        # obtener_sectores tiene `consultar=_consultar_yahoo` fijado al definirse: se sustituye el valor por defecto.
        import nucleo.portafolio_sectores as ps

        self._defaults = ps.obtener_sectores.__kwdefaults__.copy()
        ps.obtener_sectores.__kwdefaults__["consultar"] = lambda tk: SECTORES.get(tk)

    def tearDown(self):
        import nucleo.portafolio_sectores as ps

        ps.obtener_sectores.__kwdefaults__.update(self._defaults)
        for p in self._patches:
            p.stop()
        self._env.stop()
        self._tmp.cleanup()

    def test_solo_compras_un_activo_por_sector(self):
        d = self.client.get("/api/portafolio").json()
        self.assertTrue(d["disponible"], d)
        self.assertEqual(d["marco"], "4h")
        self.assertEqual([f["Ticker"] for f in d["filas"]], ["NVDA"])  # SPY es índice (desactivado) y AMD sobra
        self.assertEqual({f["Ticker"]: f["Motivo"] for f in d["descartados"]}["AMD"], "Ya hay 1 de Tecnología con más Confluencia")
        self.assertEqual(d["resumen"]["riesgo_total"], 10.0)
        self.assertEqual(d["filas"][0]["Precio"], 100.0)
        self.assertEqual(d["filas"][0]["Peso del riesgo"], 100.0)
        self.assertIn("Energía", [s["Sector"] for s in d["radar_por_sector"]])
        self.assertNotIn("secreto", str(d))

    def test_compras_y_ventas_con_indices_y_dos_por_sector(self):
        d = self.client.get(
            "/api/portafolio", params={"direccion": "Compras y ventas", "max_por_sector": 2, "incluir_indices": True}
        ).json()
        self.assertEqual(sorted(f["Ticker"] for f in d["filas"]), ["AMD", "NVDA", "SPY", "XOM"])
        self.assertEqual(d["resumen"]["riesgo_ventas"], 9.0)

    def test_otro_marco_se_evalua_con_la_misma_configuracion(self):
        self.client.get("/api/portafolio", params={"marco": "1D"})
        args = self.mocks[1].call_args.args
        self.assertEqual(args[2]["marco"], "1D")
        self.assertEqual(args[2]["capital"], 1000.0)

    def _params(self, **cambios):
        foto = motor_estado.leer_foto_config()
        foto["params"].update(cambios)
        motor_estado.guardar_foto_config(foto)

    def _capturas(self, **params) -> dict:
        r = self.client.get("/api/portafolio/capturas", params=params)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def test_sin_gestion_de_riesgo_oculta_columnas_de_dinero(self):
        self._params(gestion_riesgo_activa=False)
        d = self.client.get("/api/portafolio").json()
        self.assertEqual(d["columnas"], ["Ticker", "Sector", "Veredicto", "Confluencia", "Precio", "Peso del riesgo"])
        self.assertNotIn("Riesgo $", d["filas"][0])

    def test_peso_del_riesgo_igual_con_la_gestion_apagada(self):
        """Apagada, el peso sale de lo guardado en Gestión de Riesgo: el mismo que saldría al encenderla."""
        from sl_live_sync import recalcular_fila_ejecucion

        pide = {"direccion": "Compras y ventas", "max_por_sector": 2, "incluir_indices": True}
        riesgo = {"capital": 100_000.0, "riesgo_pct": 0.01, "metodo_sl": "Porcentaje fijo del precio", "sl_pct_fijo": 2.0}
        self._params(gestion_riesgo_activa=False, exposicion_max_pct=30.0, **riesgo)
        filas = self.client.get("/api/portafolio", params=pide).json()["filas"]
        params = motor_estado.leer_foto_config()["params"]
        precio = {"NVDA": 100.0, "AMD": 50.0, "XOM": 110.0, "SPY": 510.0}
        usd = {
            f["Ticker"]: recalcular_fila_ejecucion(precio[f["Ticker"]], 0.0, f["Veredicto"], params=params)["riesgo_usd"]
            for f in filas
        }
        for f in filas:
            self.assertAlmostEqual(f["Peso del riesgo"], 100 * usd[f["Ticker"]] / sum(usd.values()), places=6)
        # Con un capital que no llega ni a una acción, el peso sale igual.
        self._params(capital=20.0)
        filas = self.client.get("/api/portafolio", params=pide).json()["filas"]
        self.assertAlmostEqual(sum(f["Peso del riesgo"] for f in filas), 100.0, places=6)
        self.assertTrue(all(f["Peso del riesgo"] > 0 for f in filas))

    def _guardar(self, d: dict, **cabeceras):
        """Como la web: con la gestión apagada se mandan los datos que saldrían encendida."""
        claves = ("marco", "direccion", "max_por_sector", "incluir_indices", "solo_veredicto")
        c = d.get("captura") or d
        cuerpo = {**{k: d[k] for k in claves}, "filas": c["filas"], "gestion": c["gestion"], "gestion_activa": d["gestion_riesgo_activa"]}
        return self.client.post("/api/portafolio/capturas", json=cuerpo, headers=cabeceras)

    def test_solo_se_guarda_al_pedirlo_y_como_se_ve(self):
        d = self.client.get("/api/portafolio").json()
        self.assertEqual(self._capturas()["total"], 0)
        # Los veredictos cambian justo antes de pulsar: se guarda lo que estaba en pantalla.
        self.mocks[1].return_value = (CUADRO[CUADRO["Ticker"] != "NVDA"], "motor")
        self.assertEqual(self._guardar(d).status_code, 200)
        c = self._capturas()["capturas"][0]
        self.assertEqual((c["marco"], c["direccion"], c["filas"]), ("4h", "Solo compras", d["filas"]))
        self.assertEqual((c["columnas"], c["gestion"]["capital"], c["gestion"]["riesgo_total"]), (d["columnas"], 1000.0, 10.0))
        self.assertRegex(c["fecha"], r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$")

    def test_portafolio_de_ahora_para_las_capturas(self):
        """Solo esos activos, cada uno en su dirección, con las señales y la gestión de este momento."""
        from sl_live_sync import recalcular_fila_ejecucion

        riesgo = {"capital": 100_000.0, "riesgo_pct": 0.01, "metodo_sl": "Porcentaje fijo del precio", "sl_pct_fijo": 2.0}
        self._params(**riesgo)
        ver = {f["Ticker"]: (f["Veredicto"], f["Score_Total"]) for _, f in CUADRO.iterrows()}
        otra = next(t for t, (v, _) in ver.items() if t != "NVDA" and v != "VENTA")
        pedir = lambda **q: self.client.get("/api/portafolio/ahora", params={"marco": "4h", **q})
        d = pedir(compras="nvda,ZZZZ", ventas=otra).json()
        filas = {f["Ticker"]: f for f in d["filas"]}
        self.assertEqual(set(filas), {"NVDA", otra})
        self.assertEqual({t: (f["Veredicto"], f["Confluencia"]) for t, f in filas.items()}, {t: ver[t] for t in filas})
        self.assertEqual((filas["NVDA"]["Dirección"], filas[otra]["Dirección"]), ("Compra", "Venta"))
        calc = recalcular_fila_ejecucion(filas[otra]["Precio"], 0.0, "VENTA", params=motor_estado.leer_foto_config()["params"])
        self.assertEqual((filas[otra]["Acciones"], filas[otra]["SL"], filas[otra]["TP"]), (calc["acciones"], calc["sl"], calc["tp"]))
        self.assertEqual((d["gestion"]["capital"], d["gestion_riesgo_activa"], d["fraccionadas"]), (100_000.0, True, False))
        self.assertAlmostEqual(sum(f["Peso del riesgo"] for f in filas.values()), 100.0)
        # Apagada, no hay columnas de dinero.
        self._params(gestion_riesgo_activa=False, **riesgo)
        d = pedir(compras="NVDA").json()
        self.assertEqual((d["gestion"], "SL" in d["filas"][0], d["filas"][0]["Veredicto"]), (None, False, ver["NVDA"][0]))
        self.assertEqual(pedir().json()["filas"], [])
        self.assertEqual(self.client.get("/api/portafolio/ahora", params={"marco": "2h"}).status_code, 404)

    def test_avisa_de_los_que_presentan_resultados_pronto(self):
        from datetime import date

        from nucleo import calendario_resultados as cr

        fechas = {"A": "2026-12-23", "B": "2026-12-24", "C": "2026-12-30", "D": "2026-12-31", "E": "", "F": "2026-12-22"}
        with patch.object(cr, "_estado_actual", return_value={"fechas": fechas}):
            r = cr.resultados_cercanos([*fechas, "NUEVO"], hoy=date(2026, 12, 23))
            self.assertEqual(
                r,
                {"A": "Presenta resultados hoy", "B": "Presenta resultados mañana", "C": "Presenta resultados el miércoles 30/12"},
            )
        with patch.object(cr, "resultados_cercanos", side_effect=lambda ts: {t: "x" for t in ts}):
            d = self.client.get("/api/portafolio", params={"max_por_sector": 2}).json()
            self.assertEqual(set(d["resultados"]), {f["Ticker"] for f in d["filas"]})

    def test_captura_con_la_gestion_apagada_guarda_lo_que_saldria_encendida(self):
        from sl_live_sync import recalcular_fila_ejecucion

        riesgo = {"capital": 100_000.0, "riesgo_pct": 0.01, "metodo_sl": "Porcentaje fijo del precio", "sl_pct_fijo": 2.0}
        self._params(gestion_riesgo_activa=False, **riesgo)
        d = self.client.get("/api/portafolio").json()
        self.assertNotIn("Riesgo $", d["filas"][0])
        self.assertEqual(self._guardar(d).status_code, 200)
        c = self._capturas()["capturas"][0]
        self.assertFalse(c["gestion_activa"])
        calc = recalcular_fila_ejecucion(100.0, 0.0, "COMPRA", params=motor_estado.leer_foto_config()["params"])
        f = c["filas"][0]
        self.assertEqual((f["Acciones"], f["SL"], f["TP"], f["Riesgo $"]), (calc["acciones"], calc["sl"], calc["tp"], calc["riesgo_usd"]))
        self.assertEqual((c["gestion"]["capital"], c["gestion"]["riesgo_total"]), (100_000.0, calc["riesgo_usd"]))
        self.assertIn("Riesgo $", c["columnas"])
        # Encendida, no hay nada que suponer. Las primeras capturas, sin la marca, siguen valiendo.
        self._params(gestion_riesgo_activa=True)
        d = self.client.get("/api/portafolio").json()
        self.assertIsNone(d["captura"])
        self._guardar(d)
        self.assertTrue(self._capturas()["capturas"][0]["gestion_activa"])
        cuerpo = {k: d[k] for k in ("marco", "direccion", "max_por_sector", "filas")}
        self.assertEqual(self.client.post("/api/portafolio/capturas", json=cuerpo).status_code, 200)
        c = self._capturas()["capturas"][0]
        self.assertEqual((c["gestion"], c["gestion_activa"], c["solo_veredicto"]), (None, False, True))

    def test_sin_exigir_veredicto_entra_cualquier_activo(self):
        from sl_live_sync import recalcular_fila_ejecucion

        cuadro = CUADRO.copy()
        for tk, ver, score in (("NVDA", "ESPERAR", 2.0), ("AMD", "NEUTRAL", -3.0), ("SPY", "COMPRA DESACELERANDO", 1.0)):
            cuadro.loc[cuadro["Ticker"] == tk, ["Veredicto", "Score_Total", "Acciones", "SL", "TP", "Riesgo_USD"]] = [
                ver, score, float("nan"), float("nan"), float("nan"), float("nan")
            ]  # fmt: skip
        self.mocks[1].return_value = (cuadro, "motor")
        self._params(capital=100_000.0, riesgo_pct=0.01, metodo_sl="Porcentaje fijo del precio", sl_pct_fijo=2.0)
        params = motor_estado.leer_foto_config()["params"]

        def pide(**kw):
            d = self.client.get("/api/portafolio", params={"max_por_sector": 5, "incluir_indices": True, **kw}).json()
            return d, {f["Ticker"]: f for f in d["filas"]}

        d, filas = pide(direccion="Compras y ventas")
        self.assertEqual((list(filas), "Dirección" in d["columnas"], "Dirección" in d["filas"][0]), (["XOM"], False, False))
        d, filas = pide(direccion="Compras y ventas", solo_veredicto=False)
        self.assertEqual({t: f["Dirección"] for t, f in filas.items()}, {"XOM": "Venta", "AMD": "Venta", "NVDA": "Compra", "SPY": "Compra"})
        self.assertEqual(filas["NVDA"]["Veredicto"], "ESPERAR")
        self.assertIn("Dirección", d["columnas"])
        # El que tiene veredicto conserva lo del Cuadro; a los demás se les calcula con la Gestión de Riesgo.
        self.assertEqual(filas["XOM"]["SL"], 120.0)
        calc = recalcular_fila_ejecucion(50.0, 0.0, "VENTA", params=params)
        self.assertEqual((filas["AMD"]["SL"], filas["AMD"]["Riesgo $"]), (calc["sl"], calc["riesgo_usd"]))
        self.assertGreater(filas["AMD"]["SL"], 50.0)
        self.assertAlmostEqual(d["resumen"]["riesgo_total"], sum(f["Riesgo $"] for f in d["filas"]))
        self.assertAlmostEqual(sum(f["Peso del riesgo"] for f in d["filas"]), 100.0)
        # En una sola dirección todos van hacia ese lado, en el orden del Radar.
        d, filas = pide(direccion="Solo compras", solo_veredicto=False)
        self.assertEqual((list(filas), {f["Dirección"] for f in d["filas"]}), (["NVDA", "AMD", "XOM", "SPY"], {"Compra"}))
        self.assertLess(filas["XOM"]["SL"], 110.0)
        d, filas = pide(direccion="Solo ventas", solo_veredicto=False, max_por_sector=1)
        # Sin histórico diario para compararlos, se queda el que va antes en el Radar.
        self.assertEqual(list(filas), ["NVDA", "XOM", "SPY"])
        self.assertIn("le falta histórico", d["descartados"][0]["Motivo"])
        # Se optimiza hacia donde cuenta cada uno, y se sigue viendo su veredicto de verdad.
        self._diario()
        activos = [{"ticker": f["Ticker"], "veredicto": "VENTA", "senal": f["Veredicto"], "sector": f["Sector"]} for f in d["filas"]]
        r = self.client.post("/api/portafolio/optimizar", json={"activos": activos}).json()
        self.assertIn("Dirección", r["columnas"])
        self.assertEqual({f["Ticker"]: (f["Veredicto"], f["Dirección"]) for f in r["filas"]}["NVDA"], ("ESPERAR", "Venta"))
        self._guardar(d)
        c = self._capturas()["capturas"][0]
        self.assertEqual((c["solo_veredicto"], c["filas"]), (False, d["filas"]))

    def test_en_cada_sector_entra_el_que_menos_se_parece_al_resto(self):
        rng = np.random.default_rng(5)
        idx = pd.bdate_range("2025-01-02", periods=300, tz="America/New_York")
        comun, propio = rng.normal(0, 0.01, 300), rng.normal(0, 0.01, 300)
        # NVDA, con más Confluencia, va pegada a XOM; AMD va por libre.
        rend = {"XOM": comun, "NVDA": comun + rng.normal(0, 0.002, 300), "AMD": propio, "SPY": comun}

        def publicar(ultimo=0.0):
            for tk, x in rend.items():
                c = 100 * np.cumprod(1 + np.append(x[:-1], x[-1] + ultimo))
                self.paquete["diario"][tk] = {"1D": pd.DataFrame({"Open": c, "High": c, "Low": c, "Close": c, "Volume": 1}, index=idx)}

        def pide(**kw):
            return self.client.get("/api/portafolio", params={"solo_veredicto": False, **kw}).json()

        publicar()
        d = pide()
        self.assertEqual([f["Ticker"] for f in d["filas"]], ["AMD", "XOM"])
        motivos = {f["Ticker"]: f["Motivo"] for f in d["descartados"]}
        self.assertEqual(motivos["NVDA"], "Ya hay 1 de Tecnología que se mueve menos como el resto")
        self.assertIn("Índice", motivos["SPY"])
        # Ni la señal ni el día en curso cambian la selección.
        cuadro = CUADRO.copy()
        cuadro["Score_Total"] = -cuadro["Score_Total"]
        self.mocks[1].return_value = (cuadro, "motor")
        publicar(ultimo=0.3)
        self.assertEqual([f["Ticker"] for f in pide()["filas"]], ["AMD", "XOM"])
        # Si caben todos, entran todos; uno sin histórico es el primero en salir.
        self.assertEqual([f["Ticker"] for f in pide(max_por_sector=2)["filas"]], ["NVDA", "AMD", "XOM"])
        del self.paquete["diario"]["AMD"]
        d = pide()
        self.assertEqual([f["Ticker"] for f in d["filas"]], ["NVDA", "XOM"])
        self.assertIn("le falta histórico", {f["Ticker"]: f["Motivo"] for f in d["descartados"]}["AMD"])

    def test_criterio_de_seleccion(self):
        def pide(**kw):
            return self.client.get("/api/portafolio", params={"solo_veredicto": False, **kw})

        f = {t: {"per": p, "dividendo": 0.0, "tamano": None} for t, p in (("NVDA", 50.0), ("AMD", 20.0), ("XOM", 12.0))}
        with patch("nucleo.fundamentales.fundamentales", return_value=f) as pedidos:
            d = pide().json()
            self.assertEqual((d["criterio"], d["columnas_criterio"], d["nota_criterio"]), ("parecidos", ["Parecido al resto"], ""))
            pedidos.assert_not_called()  # solo se piden si se elige uno de empresa
            d = pide(criterio="per").json()
            self.assertEqual({x["Ticker"]: x["PER"] for x in d["filas"]}, {"AMD": 20.0, "XOM": 12.0})
            self.assertIn("PER", d["columnas"])
            nvda = next(x for x in d["descartados"] if x["Ticker"] == "NVDA")
            self.assertEqual((nvda["PER"], nvda["Motivo"]), (50.0, "Ya hay 1 de Tecnología con menor PER"))
            pedidos.assert_called_once()
            d = pide(criterio="per,dividendo").json()
            self.assertEqual(d["columnas_criterio"], ["Puesto medio", "PER", "Dividendo"])
            self.assertEqual({x["Ticker"]: x["Puesto medio"] for x in d["filas"] + d["descartados"]}, {"AMD": 1.25, "XOM": 1.0, "NVDA": 1.75, "SPY": None})
            self.assertEqual(d["columnas"][:5], ["Ticker", "Sector", "Puesto medio", "PER", "Dividendo"])
        # Sin criterio no sale nadie, pero sí el radar por sectores.
        d = pide(criterio="").json()
        self.assertTrue(d["disponible"])
        self.assertEqual((d["filas"], d["descartados"], d["criterio"], d["resumen"]["n_activos"]), ([], [], "", 0))
        self.assertTrue(d["radar_por_sector"])
        for mal in ("otro", "per,otro", "per,roe,sharpe,caida"):
            self.assertEqual(pide(criterio=mal).status_code, 422)
        # Con solo veredictos sigue mandando la Confluencia, y no hay columna de más.
        d = self.client.get("/api/portafolio").json()
        self.assertEqual((d["criterio"], d["columnas_criterio"]), (None, []))

    def test_activos_anadidos_a_mano(self):
        def pide(**kw):
            d = self.client.get("/api/portafolio", params={"solo_veredicto": False, **kw}).json()
            return d, [f["Ticker"] for f in d["filas"]]

        solos, elegidos = pide()
        otro = next(t for t in ("NVDA", "AMD") if t not in elegidos)
        # Entran aunque su sector esté completo o a 0, y no cambian a quién elige la app. El que no está en el Radar no cuenta.
        d, tickers = pide(mano=f"spy,{otro},TSLA")
        self.assertEqual((set(tickers), len(tickers)), ({*elegidos, otro, "SPY"}, 4))
        self.assertEqual((set(d["a_mano"]), d["a_mano_sin_datos"], d["descartados"]), ({otro, "SPY"}, [], []))
        self.assertEqual({f["Dirección"] for f in d["filas"]}, {"Compra"})
        self.assertNotIn("Motivo", d["columnas"])
        self.assertAlmostEqual(sum(f["Peso del riesgo"] for f in d["filas"]), 100.0)
        # Uno que ya elige la app no se repite ni cuenta como añadido.
        d, tickers = pide(mano=elegidos[0])
        self.assertEqual((tickers, d["a_mano"]), (elegidos, []))
        # Sin criterio, solo los añadidos.
        d, tickers = pide(criterio="", mano="XOM,AMD")
        self.assertEqual((tickers, d["criterio"], d["descartados"], d["resumen"]["n_candidatos"]), (["AMD", "XOM"], "", [], 4))
        # La captura recuerda cuáles fueron.
        cuerpo = {k: d[k] for k in ("marco", "direccion", "max_por_sector", "criterio", "a_mano", "filas")}
        self.assertEqual(self.client.post("/api/portafolio/capturas", json=cuerpo).status_code, 200)
        self.assertEqual(self._capturas()["capturas"][0]["a_mano"], ["AMD", "XOM"])
        # Uno del Radar que aún no tiene velas se dice.
        with patch("api.rutas.portafolio._cuadro_de_marco", return_value=(CUADRO[CUADRO["Ticker"] != "XOM"], "motor")):
            d, tickers = pide(mano="XOM")
        self.assertEqual((d["a_mano_sin_datos"], "XOM" in tickers), (["XOM"], False))

    def test_activos_excluidos(self):
        def pide(**kw):
            d = self.client.get("/api/portafolio", params={"solo_veredicto": False, **kw}).json()
            return d, [f["Ticker"] for f in d["filas"]], {f["Ticker"]: f["Motivo"] for f in d["descartados"]}

        _, elegidos, _ = pide()
        tec = next(t for t in elegidos if t in ("NVDA", "AMD"))
        otro = "AMD" if tec == "NVDA" else "NVDA"
        # Se quita sin que entre otro en su sitio, y se dice por qué.
        d, tickers, motivos = pide(excluir=f"{tec.lower()},TSLA")
        self.assertEqual((tickers, d["excluidos"]), ([t for t in elegidos if t != tec], [tec]))
        self.assertEqual(motivos[tec], "Lo excluiste")
        self.assertIn(f"(contando {tec}, que excluiste)", motivos[otro])
        self.assertAlmostEqual(sum(f["Peso del riesgo"] for f in d["filas"]), 100.0)
        # Uno que tampoco iba a entrar no cambia nada; si además se añade, entra.
        d, tickers, motivos = pide(excluir=otro)
        self.assertEqual((tickers, motivos[otro]), (elegidos, "Lo excluiste"))
        d, tickers, _ = pide(excluir=otro, mano=otro)
        self.assertEqual((otro in tickers, d["excluidos"], d["a_mano"]), (True, [], [otro]))
        # Sin ninguno dentro también responde.
        self.assertEqual(pide(excluir=",".join(elegidos))[1], [])
        # El portafolio guardado lo recuerda.
        d, *_ = pide(excluir=tec)
        cuerpo = {k: d[k] for k in ("marco", "direccion", "max_por_sector", "criterio", "a_mano", "excluidos", "filas")}
        self.assertEqual(self.client.post("/api/portafolio/capturas", json=cuerpo).status_code, 200)
        self.assertEqual(self._capturas()["capturas"][0]["excluidos"], [tec])

    def test_un_etf_de_materias_primas_cuenta_como_un_sector_mas(self):
        def pide():
            return self.client.get("/api/portafolio", params={"solo_veredicto": False}).json()

        with patch.dict(SECTORES, {"XOM": "Materias primas"}):
            (self.base / ".ticker_cache.json").unlink(missing_ok=True)
            d = pide()
        # Entra sin marcar «Incluir índices», a diferencia del SPY.
        self.assertIn(("XOM", "Materias primas"), [(f["Ticker"], f["Sector"]) for f in d["filas"]])
        self.assertNotIn("SPY", [f["Ticker"] for f in d["filas"]])
        self.assertEqual((d["n_sectores_total"], d["resumen"]["sectores_cubiertos"]), (11, ["Materias primas", "Tecnología"]))
        self.assertEqual([r["Sector"] for r in d["radar_por_sector"]], ["Tecnología", "Materias primas", "Índices"])

    def test_cantidad_de_cada_sector(self):
        def pide(*sector, **kw):
            return self.client.get("/api/portafolio", params={"solo_veredicto": False, "sector": sector, **kw})

        def tickers(d):
            return {f["Ticker"] for f in d["filas"]}

        d = pide("Tecnología:2", "Energía:0", "Índices:1").json()
        self.assertEqual(tickers(d), {"NVDA", "AMD", "SPY"})
        self.assertEqual(d["por_sector"], {"Tecnología": 2, "Energía": 0, "Índices": 1})
        self.assertEqual([f["Motivo"] for f in d["descartados"]], ["Pusiste 0 en Energía"])
        # Los que no se dicen siguen el máximo común; pedir más de los que hay no falla.
        d = pide("Tecnología:9", max_por_sector=1).json()
        self.assertEqual((tickers(d), d["por_sector"]), ({"NVDA", "AMD", "XOM"}, {"Tecnología": 2, "Energía": 1, "Índices": 0}))
        d = pide("Tecnología:1", criterio="parecidos,tendencia").json()
        self.assertEqual(len(tickers(d) & {"NVDA", "AMD"}), 1)
        self.assertIn("Ya hay 1 de Tecnología", str(d["descartados"]))
        self.assertEqual(tickers(pide("Tecnología:0", "Energía:0").json()), set())
        self.assertIsNone(pide().json()["por_sector"])
        for mal in ("Tecnología", "Tecnología:-1", "Tecnología:x", ":2"):
            self.assertEqual(pide(mal).status_code, 422, mal)
        # La captura recuerda cómo se eligió.
        d = pide("Tecnología:2", "Energía:0").json()
        cuerpo = {k: d[k] for k in ("marco", "direccion", "max_por_sector", "por_sector", "filas")}
        self.assertEqual(self.client.post("/api/portafolio/capturas", json=cuerpo).status_code, 200)
        self.assertEqual(self._capturas()["capturas"][0]["por_sector"], {"Tecnología": 2, "Energía": 0, "Índices": 0})

    def test_paginas_y_borrado_de_capturas(self):
        d = self.client.get("/api/portafolio").json()
        ids = [self._guardar(d).json()["id"] for _ in range(3)]
        self.assertEqual([c["id"] for c in self._capturas(limite=2)["capturas"]], [ids[2], ids[1]])
        ruta = "/api/portafolio/capturas/eliminar"
        self.assertEqual(self.client.post(ruta, json={"ids": ids}, headers={"Origin": "https://otra.web"}).status_code, 403)
        self.assertEqual(self.client.post(ruta, json={"ids": [ids[0]]}).json()["eliminadas"], 1)
        # La segunda página ya no existe: se enseña la última que queda.
        r = self._capturas(limite=2, desde=2)
        self.assertEqual((r["total"], r["desde"], [c["id"] for c in r["capturas"]]), (2, 0, [ids[2], ids[1]]))

    def test_nombre_de_los_portafolios_guardados(self):
        """Siempre tienen uno: el de por defecto mientras no se les ponga otro."""
        from nucleo import capturas_portafolio as cp

        base = {"marco": "1D", "direccion": "Solo compras", "max_por_sector": 1, "filas": [{"Ticker": "NVDA"}]}
        with patch("nucleo.capturas_portafolio.time.time", side_effect=[1766500000.0, 1766600000.0]):
            a, b = (cp.guardar(base)["id"] for _ in range(2))
        nombres = lambda: {c["id"]: c["nombre"] for c in self._capturas()["capturas"]}  # noqa: E731
        pone = lambda i, n: self.client.put(f"/api/portafolio/capturas/{i}/nombre", json={"nombre": n})  # noqa: E731
        defecto = nombres()
        self.assertEqual(defecto[a], f"Portafolio {cp.fecha_ny(1766500000.0)}")
        self.assertRegex(cp.etiqueta(cp.listar()[1]), r"^💾 \d\d/\d\d \d\d:\d\d$")
        self.assertEqual(pone(a, "  Jubilación \n larga ").json()["nombre"], "Jubilación larga")
        self.assertEqual(cp.etiqueta(cp.listar()[1]), "💾 Jubilación larga")
        self.assertEqual(self._capturas()["capturas"][1]["nombre_defecto"], defecto[a])
        # Dos no se pueden llamar igual, tampoco como el de por defecto de otro; el suyo propio sí vale.
        for repetido in ("JUBILACIÓN larga", defecto[a]):
            self.assertEqual((pone(b, repetido).status_code, nombres()[b]), (422, defecto[b]))
        self.assertEqual(pone(b, defecto[b]).json()["nombre"], defecto[b])
        self.assertEqual(pone(a, "x" * 60).json()["nombre"], "x" * 40)
        # Se conserva al pasarlo a otra instancia, y vacío vuelve al de por defecto.
        pone(a, "Jubilación")
        exportadas = cp.listar()
        cp.borrar(a, b)
        cp.importar(cp.las_que_faltan(exportadas))
        self.assertEqual(nombres(), {a: "Jubilación", b: defecto[b]})
        self.assertEqual(pone(a, " ").json()["nombre"], defecto[a])
        self.assertEqual(pone("no-esta", "x").status_code, 404)
        self.assertEqual(self.client.put(f"/api/portafolio/capturas/{a}/nombre", json={"nombre": "x"}, headers={"Host": "otro.com"}).status_code // 100, 4)

    def test_el_nombre_nuevo_llega_a_los_filtros_que_lo_llevan(self):
        from nucleo import capturas_portafolio, config_escritura, config_persistencia
        from nucleo.presets_manager import PresetManager

        i = capturas_portafolio.guardar({"marco": "1D", "direccion": "Solo compras", "max_por_sector": 1, "filas": [{"Ticker": "NVDA"}], "nombre": "Uno"})["id"]
        pone = lambda n: self.client.put(f"/api/portafolio/capturas/{i}/nombre", json={"nombre": n}).json()  # noqa: E731
        self.assertFalse(pone("Uno")["filtros"])
        menu = lambda n: {"ord": [], "flt": [  # noqa: E731
            {"col": "Setup", "op": "es", "val": [f"💾 {n}", f"TENDENCIA · 💾 {n}", "💾 Uno más"]},
            {"col": "Setup", "op": "contiene", "val": n},
            {"col": "Ticker", "op": "contiene", "val": "Uno"},
        ]}  # fmt: skip
        config_escritura.aplicar_cambios({"tc_pos_cerradas": menu("Uno")})
        PresetManager.guardar_preset("Mío", ["tabla_pos_cerradas"], {"tc_pos_cerradas": menu("Uno")})
        PresetManager.guardar_preset("Otro", ["tabla_pos_abiertas"], {"tc_pos_abiertas": {"ord": [], "flt": []}})
        otro = PresetManager.cargar_presets()["Otro"]
        self.assertTrue(pone("Dos")["filtros"])
        self.assertEqual(config_persistencia.cargar_configuracion()["tc_pos_cerradas"], menu("Dos"))
        self.assertEqual(motor_estado.leer_foto_config()["ntfy_tema"], "secreto")
        presets = PresetManager.cargar_presets()
        self.assertEqual((presets["Mío"]["datos"]["tc_pos_cerradas"], presets["Otro"]), (menu("Dos"), otro))
        # Si los filtros no se pueden guardar, el nombre se cambia igual.
        with patch("nucleo.nombre_en_filtros.renombrar", side_effect=OSError):
            self.assertEqual(pone("Tres"), {"ok": True, "nombre": "Tres", "filtros": False})

    def test_captura_que_no_se_puede_guardar(self):
        d = self.client.get("/api/portafolio").json()
        self.assertEqual(self._guardar(d, Origin="https://otra.web").status_code, 403)
        self.assertEqual(self._guardar({**d, "filas": []}).status_code, 422)
        self.assertEqual(self._guardar({**d, "marco": "9m"}).status_code, 422)
        with patch("nucleo.capturas_portafolio._conectar", side_effect=OSError("disco lleno")):
            r = self._guardar(d)
            self.assertEqual((r.status_code, r.json()["detail"]), (500, "No se pudo guardar el portafolio. Inténtalo de nuevo."))
        self.assertEqual(self._capturas()["total"], 0)

    def _diario(self, dias: int = 300) -> None:
        rng = np.random.default_rng(2)
        idx = pd.bdate_range("2025-01-02", periods=dias, tz="America/New_York")
        for tk in self.paquete["tickers"]:
            c = 100 * np.cumprod(1 + rng.normal(0.0005, 0.01, dias))
            self.paquete["diario"][tk] = {"1D": pd.DataFrame({"Open": c, "High": c, "Low": c, "Close": c, "Volume": 1}, index=idx)}

    def _optimizar(self, filas: list[dict], cabeceras: dict | None = None, **kw):
        activos = [
            {"ticker": f["Ticker"], "veredicto": f["Veredicto"], "sector": f["Sector"], "precio": f["Precio"], "inversion": f.get("Inversión $")}
            for f in filas
        ]
        return self.client.post("/api/portafolio/optimizar", json={"activos": activos, **kw}, headers=cabeceras)

    def test_optimizar_el_portafolio_a_la_vista(self):
        self._diario()
        pide = {"direccion": "Compras y ventas", "max_por_sector": 2, "incluir_indices": True}
        filas = self.client.get("/api/portafolio", params=pide).json()["filas"]
        r = self._optimizar(filas, peso_max=50, monto=1000)
        self.assertEqual(r.status_code, 200, r.text)
        d = r.json()
        self.assertEqual({f["Ticker"] for f in d["filas"]}, {"NVDA", "AMD", "XOM", "SPY"})
        self.assertAlmostEqual(sum(f["Peso óptimo"] for f in d["filas"]), 100.0, places=6)
        self.assertLessEqual(max(f["Peso óptimo"] for f in d["filas"]), 50.0 + 1e-9)
        self.assertNotIn("Peso actual", d["columnas"])
        self.assertEqual((d["dias"], d["prueba"]["dias"]), (252, 76))
        self.assertNotIn("secreto", r.text)
        # Con la gestión apagada no se reparte dinero.
        self._params(gestion_riesgo_activa=False)
        d = self._optimizar(self.client.get("/api/portafolio", params=pide).json()["filas"]).json()
        self.assertEqual(
            d["columnas"], ["Ticker", "Sector", "Veredicto", "Peso óptimo", "Aporte al riesgo", "Rend. anual", "Volatilidad"]
        )

    def test_el_orden_del_radar_no_cambia_el_reparto(self):
        self._diario()
        filas = self.client.get("/api/portafolio", params={"direccion": "Compras y ventas", "max_por_sector": 2, "incluir_indices": True}).json()["filas"]
        for objetivo in ("min_caida", "iguales", "sharpe"):
            a, b = (self._optimizar(f, objetivo=objetivo).json() for f in (filas, filas[::-1]))
            self.assertEqual(a["filas"], b["filas"], objetivo)

    def test_captura_del_reparto_optimo(self):
        """Guarda el reparto con lo que se eligió, y un resultado incompleto se rechaza en vez de guardarse a medias."""
        from nucleo import capturas_portafolio

        self._diario()
        d = self.client.get("/api/portafolio", params={"direccion": "Compras y ventas", "max_por_sector": 2}).json()
        r = self._optimizar(d["filas"], peso_max=60, monto=1000).json()
        elegido = {"objetivo": "sharpe", "periodo": "1a", "tasa_libre": 4, "peso_min": 0, "peso_max": 60, "max_sector": 100,
                   "volatilidad_max": 15, "rendimiento_min": 15, "confianza": 95}  # fmt: skip
        cuerpo = {k: d[k] for k in ("marco", "direccion", "max_por_sector", "incluir_indices", "filas", "gestion")}
        ruta = "/api/portafolio/capturas"
        ok = self.client.post(ruta, json={**cuerpo, "optimizacion": {"params": elegido, "resultado": r}})
        self.assertEqual(ok.status_code, 200, ok.text)
        c = self._capturas()["capturas"][0]
        self.assertEqual(c["filas"], d["filas"])
        # La 🔔 campana no se guarda: solo sale en el reparto de ahora.
        self.assertEqual(c["optimizacion"], {"params": elegido, "resultado": {k: v for k, v in r.items() if k != "meses"}})
        self.assertTrue(capturas_portafolio.valida(c))
        # En cuántas partes se entra: solo las que ofrece el menú.
        for partes, queda in ((2, 2), (5, 5), (12, 12), (1, None), (True, None), (13, None), (2.5, None), ("3", None)):
            o = capturas_portafolio._optimizacion({"params": elegido, "resultado": r, "partes": partes})
            self.assertEqual(o.get("partes"), queda)
        # Y las de cada activo: solo las que son distintas de las de todos, y de activos suyos.
        con_peso = [f["Ticker"] for f in r["filas"] if f["Peso óptimo"] >= 0.05]
        a, b = con_peso[:2]
        o = capturas_portafolio._optimizacion({"params": elegido, "resultado": r, "partes": 6, "partes_activo": {a: 1, b: 6, "OTRO": 2}})
        self.assertEqual((o["partes"], o["partes_activo"]), (6, {a: 1}))
        for malo in ({a: True}, {a: 13}, {a: "3"}, [a], None):
            self.assertNotIn("partes_activo", capturas_portafolio._optimizacion({"params": elegido, "resultado": r, "partes_activo": malo}))
        pone = lambda t, n, i=c["id"]: self.client.put(f"{ruta}/{i}/partes", json={"ticker": t, "partes": n}).status_code  # noqa: E731
        self.assertEqual([pone(a, 4), pone(b, 3), pone(a, 1), pone("OTRO", 2), pone(a, 13), pone(a, 2, "no-esta")], [200, 200, 200, 422, 422, 404])
        cambiada = self._capturas()["capturas"][0]
        desde = cambiada["optimizacion"]["partes_desde"]
        self.assertEqual(cambiada["optimizacion"], {**c["optimizacion"], "partes_activo": {b: 3}, "partes_desde": desde, "vuelve_desde": ANY})
        self.assertIn(b, desde)
        o = capturas_portafolio._optimizacion({"params": elegido, "resultado": r, "partes_desde": {**desde, "OTRO": desde[b], a: "ayer"}})
        self.assertEqual(o["partes_desde"], {b: desde[b]})
        self.assertEqual({**cambiada, "optimizacion": None}, {**c, "optimizacion": None})
        # Contando las compras que ya lleva, sin fecha: valen todas. Los demás activos conservan la suya.
        r_total = self.client.put(f"{ruta}/{c['id']}/partes", json={"ticker": b, "partes": 3, "en_total": True})
        self.assertEqual((r_total.status_code, self._capturas()["capturas"][0]["optimizacion"]["partes_desde"]), (200, {a: desde[a]}))
        # Volver a comprar un activo del que saliste solo cambia su fecha.
        antes = self._capturas()["capturas"][0]
        vuelve = lambda t, i=c["id"], **kw: self.client.put(f"{ruta}/{i}/volver", json={"ticker": t}, **kw).status_code  # noqa: E731
        self.assertEqual([vuelve(a), vuelve("OTRO"), vuelve(a, "no-esta"), vuelve(a, headers={"Origin": "https://otra.web"})], [200, 422, 404, 403])
        luego = self._capturas()["capturas"][0]
        self.assertGreater(luego["optimizacion"]["vuelve_desde"][a], antes["optimizacion"]["vuelve_desde"][a])
        self.assertEqual(luego, {**antes, "optimizacion": {**antes["optimizacion"], "vuelve_desde": {**antes["optimizacion"]["vuelve_desde"], a: ANY}}})
        self.assertEqual(capturas_portafolio._normalizar(capturas_portafolio.listar()[0])["optimizacion"]["vuelve_desde"], luego["optimizacion"]["vuelve_desde"])
        self.assertEqual(pone(b, 3), 200)
        cambiada = self._capturas()["capturas"][0]
        # 💰 Al guardarlo se copia el capital de la gestión; luego va por su cuenta y no toca lo demás.
        self.assertEqual(c["capital"], d["gestion"]["capital"])
        capital = lambda n, i=c["id"], **kw: self.client.put(f"{ruta}/{i}/capital", json={"capital": n}, **kw).status_code  # noqa: E731
        self.assertEqual([capital(n) for n in (0, 0.5, -5, 5_000_001, "x", None)], [422] * 6)
        self.assertEqual([capital(8000, "no-esta"), capital(8000, headers={"Origin": "https://otra.web"}), capital(7500.254)], [404, 403, 200])
        # El que tenía queda apuntado, para que lo ganado hasta hoy se siga midiendo con él.
        antes = [{"hasta": pd.Timestamp.now(tz="America/New_York").date().isoformat(), "capital": c["capital"]}]
        self.assertEqual(self._capturas()["capturas"][0], {**cambiada, "capital": 7500.25, "capital_antes": antes})
        self.assertEqual(capturas_portafolio._normalizar(capturas_portafolio.listar()[0])["capital"], 7500.25)
        self.assertEqual(self.client.get("/api/portafolio").json()["capital"], d["capital"])
        # Al pasarlo a otra instancia se conservan.
        self.assertEqual(capturas_portafolio._normalizar(capturas_portafolio.listar()[0])["optimizacion"]["partes_activo"], {b: 3})
        self.assertEqual(self.client.put(f"{ruta}/{c['id']}/partes", json={"ticker": a, "partes": 2}, headers={"Origin": "https://otra.web"}).status_code, 403)
        # Los repartos sencillos también se capturan; uno desconocido, no.
        for objetivo, estado in (("iguales", 200), ("mismo_riesgo", 200), ("otro", 422)):
            r2 = self._optimizar(d["filas"], objetivo=objetivo)
            self.assertEqual(r2.status_code, estado, r2.text)
            r2 = r2.json() if estado == 200 else r
            c2 = self.client.post(ruta, json={**cuerpo, "optimizacion": {"params": {**elegido, "objetivo": objetivo}, "resultado": r2}})
            self.assertEqual(c2.status_code, estado, c2.text)
        self.assertEqual(self._capturas()["total"], 3)
        for malo in ({}, {**r, "filas": []}, {**r, "filas": [{"Ticker": "A"}]}, {**r, "prueba": {"dias": 3}}):
            mal = self.client.post(ruta, json={**cuerpo, "optimizacion": {"params": elegido, "resultado": malo}})
            self.assertEqual(mal.status_code, 422, mal.text)
        self.assertEqual(self._capturas()["total"], 3)

    def test_capital_de_los_guardados_antes_de_tenerlo(self):
        """Los que se guardaron sin su capital usan el de la gestión de entonces o, si se escribió a mano, lo que se repartía."""
        from nucleo.capturas_portafolio import capital_de

        def c(monto=0.0, activa=True, **g):
            return {"gestion": g or None, "gestion_activa": activa, "optimizacion": {"resultado": {"filas": [{"Monto $": monto}, {"Monto $": None}]}}}

        self.assertEqual(capital_de(c(5277.24, capital=22792.72, inversion_total=5277.24)), 22792.72)
        self.assertEqual(capital_de(c(0, activa=False, capital=22792.72, inversion_total=29079.85)), 22792.72)
        self.assertEqual(capital_de(c(100, capital=1000, inversion_total=900)), 100)
        self.assertEqual(capital_de(c(100, activa=False, capital=1000, inversion_total=100)), 100)
        self.assertEqual(capital_de({**c(100, capital=1000, inversion_total=900), "capital": 750}), 750)
        self.assertIsNone(capital_de(c()))
        self.assertIsNone(capital_de({"capital": float("nan"), "gestion": None}))

    def _analizar(self, ruta: str, tickers=("NVDA", "AMD", "XOM"), cabeceras: dict | None = None, **kw):
        activos = [{"ticker": t, "veredicto": "COMPRA", "sector": SECTORES.get(t, "")} for t in tickers]
        return self.client.post(f"/api/portafolio/{ruta}", json={"activos": activos, **kw}, headers=cabeceras)

    def test_los_analisis_responden_y_solo_desde_aqui(self):
        self._diario(500)
        for ruta in ("comparar", "radiografia", "candidatos", "prueba", "solvencia"):
            self.assertEqual(self._analizar(ruta, cabeceras={"Origin": "https://otra.web"}).status_code, 403, ruta)
            r = self._analizar(ruta, periodo="6m")
            self.assertEqual(r.status_code, 200, r.text)
            self.assertNotIn("secreto", r.text)
        self.assertEqual([f["Ticker"] for f in self._analizar("candidatos").json()["filas"]], ["SPY"])
        # Sin descargas (como en las pruebas) la prueba usa los 2 años publicados, y lo dice.
        self.assertIn("se usaron los 2", self._analizar("prueba", periodo="6m").json()["avisos"][-1])
        r = self._analizar("prueba", objetivo="black_litterman")
        self.assertEqual((r.status_code, "opiniones son de hoy" in r.json()["detail"]), (422, True))
        self.assertEqual(self._analizar("radiografia", tickers=("NVDA",)).status_code, 422)

    def test_captura_de_black_litterman_guarda_las_opiniones(self):
        from nucleo import capturas_portafolio

        self._diario()
        d = self.client.get("/api/portafolio", params={"direccion": "Compras y ventas", "max_por_sector": 2}).json()
        opiniones = [{"activo": "NVDA", "contra": "AMD", "rendimiento": 12, "confianza": 75}]
        r = self._optimizar(d["filas"], objetivo="black_litterman", opiniones=opiniones).json()
        self.assertIn("Rend. esperado", r["columnas"])
        elegido = {"objetivo": "black_litterman", "periodo": "1a", "tasa_libre": 4, "peso_min": 0, "peso_max": 40, "max_sector": 100,
                   "volatilidad_max": 15, "rendimiento_min": 15, "confianza": 95, "prima_mercado": 5.5, "opiniones": opiniones}  # fmt: skip
        cuerpo = {k: d[k] for k in ("marco", "direccion", "max_por_sector", "incluir_indices", "filas", "gestion")}
        ok = self.client.post("/api/portafolio/capturas", json={**cuerpo, "optimizacion": {"params": elegido, "resultado": r}})
        self.assertEqual(ok.status_code, 200, ok.text)
        c = self._capturas()["capturas"][0]
        self.assertEqual(c["optimizacion"]["params"], elegido)
        self.assertEqual(c["optimizacion"]["resultado"]["filas"], r["filas"])
        self.assertTrue(capturas_portafolio.valida(c))

    def test_la_prueba_historica_en_replay_no_ve_el_futuro(self):
        """Aunque el histórico de 5 años llegue más allá del instante del Replay."""
        self._diario(500)
        largos = {t: x["1D"]["Close"].set_axis([d.date() for d in x["1D"].index]) for t, x in self.paquete["diario"].items()}

        def recorte(datos, _marco):
            return {t: {m: df[df.index < "2026-10-01"] if m == "1D" else df for m, df in x.items()} for t, x in datos.items()}, True, "x", None

        with (
            patch("nucleo.historico_largo.cierres", side_effect=lambda tks: {t: largos[t] for t in tks}),
            patch("api.rutas.replay.aplicar_replay_a_datos", side_effect=recorte),
        ):
            self.assertLess(self._analizar("prueba", periodo="6m").json()["hasta"], "2026-10-01")
            self.assertEqual(self._analizar("solvencia").json(), {"solvencia": {}})
        self.assertGreater(max(largos["NVDA"].index).isoformat(), "2026-10-01")

    def test_optimizar_en_replay_no_ve_el_futuro(self):
        self._diario()
        filas = [{"Ticker": t, "Veredicto": "COMPRA", "Sector": t, "Precio": 1.0} for t in ("NVDA", "AMD")]

        def recorte(datos, _marco):
            return {t: {m: df[df.index < "2025-10-01"] if m == "1D" else df for m, df in x.items()} for t, x in datos.items()}, True, "x", None

        with patch("api.rutas.replay.aplicar_replay_a_datos", side_effect=recorte):
            self.assertLess(self._optimizar(filas).json()["hasta"], "2025-10-01")

    def test_optimizar_pide_datos_validos(self):
        filas = [{"Ticker": t, "Veredicto": "COMPRA", "Sector": t, "Precio": 1.0} for t in ("NVDA", "AMD")]
        self.assertEqual(self._optimizar(filas, cabeceras={"Origin": "https://otra.web"}).status_code, 403)
        r = self._optimizar(filas)
        self.assertEqual((r.status_code, "histórico diario" in r.json()["detail"]), (422, True))
        self.assertEqual(self._optimizar(filas, objetivo="otro").status_code, 422)
        self.assertIn("no puede ser mayor", self._optimizar(filas, peso_min=60, peso_max=50).json()["detail"])
        muchos = [{**filas[0], "Ticker": f"T{k}"} for k in range(101)]
        self.assertIn("Hay 101 activos y como mucho se pueden repartir 100", self._optimizar(muchos).json()["detail"])

    def test_dice_el_ultimo_dia_con_cierres(self):
        """Con él la web sabe cuándo repetir el reparto y los análisis."""
        self.assertEqual(self.client.get("/api/portafolio").json()["dia_cierres"], "")
        for tk, dias in (("NVDA", 5), ("AMD", 4)):
            self.paquete["diario"][tk] = {"1D": _velas(100).head(dias).set_axis(pd.bdate_range("2026-01-05", periods=dias, tz="America/New_York"))}
        self.assertEqual(self.client.get("/api/portafolio").json()["dia_cierres"], "2026-01-09")

    def test_el_cierre_de_hoy_no_cuenta_hasta_que_cierra_la_bolsa(self):
        """A medias, el reparto dependería de la hora a la que se calculó."""
        self._diario()
        filas = self.client.get("/api/portafolio", params={"incluir_indices": True}).json()["filas"]
        ultimo = self.paquete["diario"]["NVDA"]["1D"].index[-1]
        ayer, hoy = str(self.paquete["diario"]["NVDA"]["1D"].index[-2].date()), str(ultimo.date())

        def dias(**publicado) -> tuple[str, str]:
            self.paquete.update({"bloque_diario": None, "descargado_en": None, **publicado})
            return self.client.get("/api/portafolio").json()["dia_cierres"], self._optimizar(filas).json()["hasta"]

        def a_las(h: int, m: int = 0) -> float:
            return ultimo.replace(hour=h, minute=m).timestamp()

        self.assertEqual(dias(descargado_en=a_las(11)), (ayer, ayer))
        self.assertEqual(dias(descargado_en=a_las(16, 1)), (hoy, hoy))
        # Manda cuándo se leyó la vela diaria, no la de 5m, y no la hora a la que se mira.
        self.assertEqual(dias(bloque_diario=int(a_las(15, 30) // 1800), descargado_en=a_las(16, 1)), (ayer, ayer))
        self.assertEqual(dias(bloque_diario=int(a_las(16) // 1800), descargado_en=a_las(16, 1)), (hoy, hoy))
        self.assertEqual(dias(descargado_en=a_las(11) + 3 * 86400), (hoy, hoy))
        with patch("nucleo.sesion_bolsa.leer_archivo", return_value={"cierres": {hoy: "13:00"}}):
            self.assertEqual(dias(descargado_en=a_las(13, 5)), (hoy, hoy))

    def test_una_accion_mas_cara_que_el_capital_tambien_tiene_stop(self):
        self._params(capital=150.0)
        d = self.client.get("/api/portafolio", params={"solo_veredicto": False, "incluir_indices": True}).json()
        spy = next(f for f in d["filas"] if f["Ticker"] == "SPY")
        self.assertEqual(spy["SL"], 500.0)  # con señal, el del Cuadro
        sin = CUADRO.assign(Veredicto="NEUTRAL", Acciones=None, SL=None, TP=None, Riesgo_USD=None)
        for cuadro in (sin, sin.assign(Veredicto="COMPRA")):
            with patch("api.rutas.portafolio._cuadro_de_marco", return_value=(cuadro, "motor")):
                d = self.client.get("/api/portafolio", params={"solo_veredicto": False, "incluir_indices": True}).json()
            spy = next(f for f in d["filas"] if f["Ticker"] == "SPY")
            self.assertIsNone(spy["Acciones"])
            self.assertTrue(0 < spy["SL"] < spy["Precio"] < spy["TP"], spy)

    def test_valores_no_validos(self):
        self.assertEqual(self.client.get("/api/portafolio", params={"marco": "9m"}).status_code, 404)
        self.assertEqual(self.client.get("/api/portafolio", params={"direccion": "x"}).status_code, 422)
        self.assertEqual(self.client.get("/api/portafolio", params={"max_por_sector": 9}).status_code, 422)

    def test_sin_velas_publicadas(self):
        self.mocks[0].return_value = (None, None)
        d = self.client.get("/api/portafolio").json()
        self.assertFalse(d["disponible"])
        self.assertIn("velas", d["motivo"])


if __name__ == "__main__":
    unittest.main()
