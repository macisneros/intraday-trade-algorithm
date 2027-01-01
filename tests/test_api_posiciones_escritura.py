"""Pruebas aisladas de los endpoints de escritura de la pestaña 6️⃣ Posiciones y Diario."""
from __future__ import annotations

from datetime import datetime
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import pandas as pd
from fastapi.testclient import TestClient

from api.main import app
from nucleo import ia_orden, motor_estado, pares, salida_escalonada
from positions_manager import TZ_NY, PositionManager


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


def _velas_5m(filas: list[tuple[str, float, float, float, float]]) -> pd.DataFrame:
    idx = pd.DatetimeIndex([pd.Timestamp(ts, tz="America/New_York") for ts, *_ in filas])
    return pd.DataFrame(
        {
            "Open": [o for _, o, _, _, _ in filas],
            "High": [h for _, _, h, _, _ in filas],
            "Low": [l for _, _, _, l, _ in filas],
            "Close": [c for _, _, _, _, c in filas],
            "Volume": [1000] * len(filas),
        },
        index=idx,
    )


def _cerrada(pid: str, tk: str, salida: str, pnl: float, motivo: str = "TP") -> dict:
    return {
        "id": pid,
        "ticker": tk,
        "estado": "CERRADA",
        "direccion": "LONG",
        "precio_entrada": 100.0,
        "precio_salida": 100.0 + pnl,
        "cantidad": 1.0,
        "sl": 99.0,
        "tp": 102.0,
        "entrada_ts": salida,
        "salida_ts": salida,
        "motivo_cierre": motivo,
        "setup": "RUPTURA",
        "ficticia": False,
        "nota": "nota inicial",
        "pnl_usd_realizado": pnl,
        "pnl_pct_realizado": pnl,
        "r_realizado": pnl,
    }


class TestApiPosicionesEscritura(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._env = patch.dict(os.environ, _env_aislado(Path(self._tmp.name)), clear=False)
        self._env.start()
        motor_estado.guardar_foto_config(
            {
                "params": {
                    "marco": "5m",
                    "capital": 25000.0,
                    "riesgo_pct": 0.01,
                    "exposicion_max_pct": 50.0,
                    "permitir_fraccionadas": False,
                    "gestion_riesgo_activa": True,
                    "tickers": ["AAPL", "NVDA"],
                },
                "estado_ui": {},
                "ntfy_tema": "secreto_no_filtrar",
            }
        )
        posiciones = [
            {
                "id": "ab1",
                "ticker": "AAPL",
                "estado": "ABIERTA",
                "direccion": "LONG",
                "precio_entrada": 100.0,
                "sl_inicial": 98.0,
                "sl": 98.0,
                "tp": 110.0,
                "cantidad": 10.0,
                "marco": "5m",
                "entrada_ts": "2026-12-18T10:00:00-05:00",
            },
            {
                "id": "ab2",
                "ticker": "MSFT",
                "estado": "ABIERTA",
                "direccion": "LONG",
                "precio_entrada": 200.0,
                "sl_inicial": 195.0,
                "sl": 195.0,
                "tp": 215.0,
                "cantidad": 5.0,
                "marco": "5m",
                "entrada_ts": "2026-12-18T10:05:00-05:00",
            },
            _cerrada("c1", "NVDA", "2026-12-17T11:00:00-05:00", 5.0, motivo="TP"),
            _cerrada("c2", "META", "2026-12-17T12:00:00-05:00", -2.0, motivo="SL"),
        ]
        Path(os.environ["TRADING_POSITIONS_JSON"]).write_text(
            json.dumps({"version": 1, "posiciones": posiciones}), encoding="utf-8"
        )
        self._p = patch("api.lectura_segura.leer_paquete_datos_vivo_seguro", return_value=(None, None))
        self._p.start()
        # Precio real de mercado simulado: sin él, el alta lo consultaría en Yahoo y la prueba dependería del día.
        self.precios_mercado: dict[str, float] = {}
        self._p_ref = patch("nucleo.market_service.MarketDataService.obtener_referencia_precio_fecha", side_effect=self._precio_ref)
        self._p_ref.start()
        self.client = TestClient(app)

    def _precio_ref(self, ticker, *_args, **_kwargs):
        px = self.precios_mercado.get(ticker)
        return None if px is None else {"precio_ref": px, "low": px * 0.98, "high": px * 1.02, "fecha": "2026-12-18"}

    def tearDown(self):
        self._p_ref.stop()
        self._p.stop()
        self._env.stop()
        self._tmp.cleanup()

    def _editar(self, **k):
        return self.client.patch("/api/posiciones/ab1", json=k)

    def _ab1(self) -> dict:
        return next(p for p in PositionManager.cargar_posiciones() if p["id"] == "ab1")

    def _guardar_ab1(self, **k) -> None:
        PositionManager.guardar_posiciones([{**p, **k} if p["id"] == "ab1" else p for p in PositionManager.cargar_posiciones()])

    def test_cerrar_o_corregir_con_una_pantalla_vieja_no_hace_nada(self):
        cerrar = lambda: self.client.post("/api/posiciones/ab1/cerrar", json={"precio_salida": 101, "cantidad_cerrar": 4, "tenia": 10})  # noqa: E731
        self.assertEqual(cerrar().status_code, 200)
        r = cerrar()
        self.assertEqual((r.status_code, "6 acc" in r.json()["detail"]), (409, True))
        self.assertEqual(self._editar(cantidad=9, tenia=10, nota="no").status_code, 409)
        self.assertEqual((self._ab1()["cantidad"], self._ab1().get("nota") or ""), (6.0, ""))
        # Sin tocar la cantidad, lo demás sí se guarda.
        self.assertEqual(self._editar(nota="si", tenia=10).status_code, 200)
        self.assertEqual(self._editar(cantidad=5, tenia=6).status_code, 200)

    def test_se_corrige_la_fecha_y_hora_de_entrada(self):
        self._guardar_ab1(entrada_ts="2026-12-17T10:00:00-05:00", sl_vigilado_desde="2026-12-17T10:00:00-05:00",
                          historial_scale_in=[{"ts": "2026-12-18T11:00:00-05:00", "cantidad": 2, "precio": 100}])  # fmt: skip
        r = self._editar(entrada_ts="2026-12-16T09:45")
        self.assertEqual(r.status_code, 200, r.text)
        ab1 = self._ab1()
        self.assertEqual((ab1["entrada_ts"][:16], ab1["sl_vigilado_desde"][:19]), ("2026-12-16T09:45", "2026-12-16T09:44:59"))
        # No después de una compra añadida, ni en el futuro; y si no vale, no se cambia nada más.
        for mala in ("2026-12-18T12:00", "2099-01-01T10:00", "2026-12-19T10:00", "2026-12-16T17:00"):
            r = self._editar(entrada_ts=mala, nota="no")
            self.assertEqual(r.status_code, 422, (mala, r.text))
        self.assertEqual((self._ab1()["entrada_ts"][:16], self._ab1().get("nota") or ""), ("2026-12-16T09:45", ""))

    def test_un_stop_que_el_precio_ya_paso_no_se_acepta(self):
        r = self._editar(sl=104, precio_actual_ref=103)
        self.assertEqual((r.status_code, "precio actual" in r.json()["detail"]), (422, True))
        self.assertEqual(self._editar(sl=102, precio_actual_ref=103).status_code, 200)
        # Si el Stop no cambia, se puede guardar lo demás aunque ya esté tocado.
        self.assertEqual(self._editar(nota="x", sl=102, precio_actual_ref=101).status_code, 200)

    def test_al_corregir_el_stop_vuelven_las_partes_que_faltaban(self):
        tramos = [{"parte": 1, "tipo": "ahora", "acciones": 10, "precio": 100}, {"parte": 2, "tipo": "retroceso", "acciones": 10, "precio": 99}]
        plan = {"partes": 2, "direccion": "COMPRA", "tramos": tramos, "entradas": [1], "descartadas": [], "acciones_compradas": 10}
        terminada = lambda: bool(self._ab1()["plan_entrada"].get("terminada"))  # noqa: E731
        self._guardar_ab1(plan_entrada=plan)
        self._editar(sl=101)
        self.assertTrue(terminada())
        self._editar(sl=98)
        self.assertFalse(terminada())
        # Las que terminaste tú, o al vender una parte, no.
        self._editar(sl=101)
        self.client.post("/api/posiciones/ab1/cerrar", json={"precio_salida": 102, "cantidad_cerrar": 4})
        self._editar(sl=98)
        self.assertTrue(terminada())
        self._guardar_ab1(plan_entrada=plan)
        self.client.post("/api/posiciones/ab1/descartar-parte", json={"todas": True})
        self._editar(sl=97)
        self.assertTrue(terminada())

    def test_el_stop_inicial_se_corrige_y_subirlo_no_lo_cambia(self):
        def inicial(**k):
            self.assertEqual(self._editar(**k).status_code, 200)
            return self._ab1()["sl_inicial"]

        self.assertEqual(inicial(sl=99), 98.0)
        self.assertEqual(inicial(sl=97.5), 97.5)  # más lejos que el inicial: es el riesgo de verdad
        self.assertEqual(inicial(sl=99, corrige_sl_inicial=True), 99.0)
        self.assertEqual(inicial(sl=101, corrige_sl_inicial=True), 99.0)

    def test_acciones_de_centavos_y_salida_sin_objetivo(self):
        self._guardar_ab1(precio_entrada=0.5231, sl=0.5049, sl_inicial=0.5049, tp=None, cantidad=1000)
        niveles = PositionManager.calcular_niveles_trailing_sl(self._ab1(), precio_actual=0.56)
        self.assertEqual([n["sl"] for n in niveles], [0.5413])
        r = self.client.post("/api/posiciones/ab1/trailing-sl", json={"nuevo_sl": 0.5413, "precio_actual_ref": 0.56})
        self.assertEqual((r.status_code, self._ab1()["sl"]), (200, 0.5413))
        self.assertTrue(salida_escalonada.estado_salida(self._ab1())["sin_objetivo"])
        self.assertIn("No has puesto objetivo", salida_escalonada.aviso_1r(self._ab1())["texto"])
        self.assertFalse(salida_escalonada.estado_salida({**self._ab1(), "tp": 0.6})["sin_objetivo"])

    def test_seguridad_403_fuera_de_localhost_y_415_sin_json(self):
        rutas = [
            ("post", "/api/posiciones", {"ticker": "NVDA", "precio_entrada": 100, "cantidad": 1}),
            ("post", "/api/posiciones/ab1/cerrar", {"precio_salida": 102, "motivo_cierre": "Manual"}),
            ("post", "/api/posiciones/ab1/ignorar-alerta", {"nivel": "SL"}),
            ("patch", "/api/posiciones/ab1", {"nota": "x"}),
            ("post", "/api/posiciones/ab1/breakeven", {}),
            ("post", "/api/posiciones/ab1/trailing-sl", {"nuevo_sl": 101}),
            ("post", "/api/posiciones/cerrar-eod", {"confirmar": True}),
            ("post", "/api/posiciones/abiertas/eliminar", {"ids": ["ab1"], "confirmar": True}),
            ("patch", "/api/posiciones/cerradas/c1", {"nota": "editada"}),
            ("post", "/api/posiciones/cerradas/eliminar", {"ids": ["c1"], "confirmar": True}),
        ]
        for metodo, ruta, body in rutas:
            fn = getattr(self.client, metodo)
            r_403 = fn(ruta, json=body, headers={"Origin": "https://evil.example.com"})
            self.assertEqual(r_403.status_code, 403, f"Esperado 403 en {metodo.upper()} {ruta}")
            r_415 = fn(
                ruta,
                content=json.dumps(body),
                headers={"Origin": "http://127.0.0.1:8600", "Content-Type": "text/plain"},
            )
            self.assertEqual(r_415.status_code, 415, f"Esperado 415 en {metodo.upper()} {ruta}")

    def test_con_apalancamiento_solo_retiene_el_margen(self):
        r = self.client.get("/api/posiciones/calcular-tamano", params={"monto_usd": 1050, "precio_entrada": 100, "apalancamiento": 5})
        self.assertEqual((r.status_code, r.json()["cantidad"]), (200, 52.0), r.text)
        self.precios_mercado = {"TSLA": 100.0}
        alta = {"ticker": "TSLA", "precio_entrada": 100.0, "cantidad": 200, "sl": 99.5, "entrada_ts": "2026-12-18T11:00:00-05:00"}
        # $20.000 pasan del 50 % de exposición de una cuenta de $25.000; con ×4 solo retiene $5.000.
        self.assertEqual(self.client.post("/api/posiciones", json=alta).status_code, 422)
        r = self.client.post("/api/posiciones", json={**alta, "apalancamiento": 4})
        self.assertEqual(r.status_code, 201, r.text)
        tsla = next(p for p in PositionManager.cargar_posiciones() if p["ticker"] == "TSLA")
        self.assertEqual(tsla["apalancamiento"], 4.0)
        self.assertAlmostEqual(pares.ocupa_posicion(tsla), 5000.0)
        # Sin apalancar no se guarda nada, y un portafolio guardado no admite apalancamiento.
        self.assertNotIn("apalancamiento", self._ab1())
        r = self.client.post("/api/posiciones", json={**alta, "ticker": "TSLA", "cantidad": 1, "apalancamiento": 2, "portafolio_id": "x", "permitir_duplicado": True})
        self.assertEqual((r.status_code, "sin apalancamiento" in r.text), (422, True), r.text)

    def test_el_apalancamiento_de_la_imagen_se_entiende_como_venga(self):
        for texto, n in (("20", 20.0), ("x20", 20.0), ("20:1", 20.0), ("1:20", 20.0), ("1:1", 1.0), ("", None), ("5%", None), ("0", None)):
            self.assertEqual(ia_orden._apalancamiento(texto), n, texto)

    def test_el_apalancamiento_se_corrige_en_abiertas_y_cerradas(self):
        pos = PositionManager.cargar_posiciones()
        abierta = next(p for p in pos if p["id"] == "ab1")
        # Una parte ya vendida de la misma posición, y otra operación que no tiene que ver.
        parte = {**abierta, "id": "v1", "es_parcial": True, "posicion_origen_id": "ab1", "estado": "CERRADA", "cantidad": 4.0, "precio_salida": 105.0,
                 "salida_ts": abierta["entrada_ts"], "pnl_usd_realizado": 20.0}
        PositionManager.guardar_posiciones([*pos, parte, {**parte, "id": "v2", "es_parcial": False, "posicion_origen_id": None}])

        def lev():
            return {p["id"]: p.get("apalancamiento") for p in PositionManager.cargar_posiciones() if p["id"] in ("ab1", "v1", "v2")}

        r = self.client.patch("/api/posiciones/cerradas/v1", json={"apalancamiento": 20})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["detalle"]["apalancamiento"], 20.0)
        self.assertEqual(lev(), {"ab1": 20.0, "v1": 20.0, "v2": None})
        v1 = next(p for p in PositionManager.cargar_posiciones() if p["id"] == "v1")
        self.assertEqual((v1["pnl_usd_realizado"], pares.ocupa_posicion(v1)), (20.0, 20.0))

        self.assertEqual(self.client.patch("/api/posiciones/ab1", json={"apalancamiento": 1}).status_code, 200)
        self.assertEqual(lev(), {"ab1": None, "v1": None, "v2": None})
        for malo in (0.5, 1001):
            self.assertEqual(self.client.patch("/api/posiciones/ab1", json={"apalancamiento": malo}).status_code, 422)
        # Si lo demás no vale, no se queda a medias.
        self.assertEqual(self.client.patch("/api/posiciones/ab1", json={"apalancamiento": 5, "sl": 120.0, "precio_actual_ref": 100.0}).status_code, 422)
        self.assertIsNone(lev()["ab1"])
        PositionManager.enlazar_portafolio("ab1", "pf1")
        self.assertEqual(self.client.patch("/api/posiciones/ab1", json={"apalancamiento": 5}).status_code, 422)
        self.assertIsNone(lev()["ab1"])
        self.assertEqual(self.client.patch("/api/posiciones/ab1", json={"apalancamiento": 5, "portafolio_id": None}).status_code, 200)
        self.assertEqual(lev()["ab1"], 5.0)

    def test_registrar_real_y_ficticia_con_calculo_desde_monto_y_promediar(self):
        r_calc = self.client.get("/api/posiciones/calcular-tamano", params={"monto_usd": 1050, "precio_entrada": 100})
        self.assertEqual(r_calc.status_code, 200)
        d_calc = r_calc.json()
        self.assertEqual(d_calc["cantidad"], 10.0)
        self.assertTrue(d_calc["solo_enteras"])
        self.assertEqual(d_calc["sobrante_usd"], 50.0)
        self.assertIn("10 acc. enteras", d_calc["caption"])

        self.precios_mercado = {"TSLA": 101.0, "AMD": 150.0}
        # Un precio muy lejos del real (error al teclear) se rechaza y no se guarda
        r_irreal = self.client.post(
            "/api/posiciones",
            json={"ticker": "TSLA", "precio_entrada": 1000.0, "cantidad": 1, "entrada_ts": "2026-12-18T11:00:00-05:00"},
        )
        self.assertEqual(r_irreal.status_code, 422, r_irreal.text)
        self.assertIn("Precio de entrada irreal", r_irreal.text)
        self.assertNotIn("TSLA", [p["ticker"] for p in PositionManager.cargar_posiciones()])

        # Registrar posición real usando monto_usd
        r_alta = self.client.post(
            "/api/posiciones",
            json={
                "origen": "manual",
                "ticker": "TSLA",
                "direccion": "LONG",
                "precio_entrada": 100.0,
                "monto_usd": 1050.0,
                "sl": 95.0,
                "tp": 115.0,
                "marco": "15m",
                "setup": "PULLBACK",
                "entrada_ts": "2026-12-18T11:00:00-05:00",
                "nota": "entrada real",
                "ficticia": False,
                "permitir_fuera_mercado": False,
            },
            headers={"Origin": "http://127.0.0.1:8600"},
        )
        self.assertEqual(r_alta.status_code, 201, r_alta.text)
        pos_real = r_alta.json()["posicion"]
        self.assertEqual(pos_real["ticker"], "TSLA")
        self.assertEqual(pos_real["cantidad"], 10.0)
        self.assertFalse(pos_real["ficticia"])

        # Registrar posición ficticia con condiciones de cierre
        r_fict = self.client.post(
            "/api/posiciones",
            json={
                "ticker": "AMD",
                "direccion": "SHORT",
                "precio_entrada": 150.0,
                "cantidad": 4.0,
                "sl": 155.0,
                "tp": 135.0,
                "entrada_ts": "2026-12-18T11:30:00-05:00",
                "ficticia": True,
                "condiciones_cierre": {
                    "activa": True,
                    "marco_eval": "15m",
                    "logica": "O",
                    "en_senal_contraria": True,
                },
            },
            headers={"Origin": "http://localhost:5173"},
        )
        self.assertEqual(r_fict.status_code, 201, r_fict.text)
        pos_fict = r_fict.json()["posicion"]
        self.assertTrue(pos_fict["ficticia"])
        self.assertTrue(pos_fict["condiciones_cierre"]["activa"])
        self.assertEqual(pos_fict["condiciones_cierre"]["marco_eval"], "15m")

        # Promediar (scale-in) la posición real de TSLA
        r_prom = self.client.post(
            "/api/posiciones",
            json={
                "ticker": "TSLA",
                "direccion": "LONG",
                "precio_entrada": 110.0,
                "cantidad": 10.0,
                "promediar_pos_id": pos_real["id"],
                "nota": "scale-in",
            },
        )
        self.assertEqual(r_prom.status_code, 201, r_prom.text)
        self.assertTrue(r_prom.json()["promediada"])
        self.assertEqual(r_prom.json()["posicion"]["cantidad"], 20.0)
        self.assertEqual(r_prom.json()["posicion"]["precio_entrada"], 105.0)
        # Archivo .bak creado por escritura atómica
        self.assertTrue(Path(f"{os.environ['TRADING_POSITIONS_JSON']}.bak").exists())

    def test_alertas_cerrar_e_ignorar_toque_y_condicion(self):
        df_aapl = _velas_5m(
            [
                ("2026-12-18 10:00", 100.0, 101.0, 99.5, 100.5),
                ("2026-12-18 10:05", 100.5, 100.6, 97.5, 99.0),  # toca SL 98.0 y rebota a 99.0
            ]
        )
        paquete = {"tickers": ["AAPL"], "intra": {"AAPL": {"5m": df_aapl}}, "diario": {}}
        with patch("api.lectura_segura.leer_paquete_datos_vivo_seguro", return_value=({"id": "v1"}, paquete)):
            vista = self.client.get("/api/posiciones/vista").json()
            self.assertEqual(len(vista["alertas"]), 1)
            al = vista["alertas"][0]
            self.assertEqual(al["id"], "ab1")
            self.assertEqual(al["motivo_sugerido"], "SL")
            self.assertEqual(al["precio_sugerido"], 98.0)
            self.assertEqual(al["nivel_ignorar"], "SL")

            # Ignorar el toque -> desaparece la alerta
            r_ign = self.client.post(
                "/api/posiciones/ab1/ignorar-alerta",
                json={"nivel": al["nivel_ignorar"], "hasta_ts": al["ultima_vela_ts"]},
            )
            self.assertEqual(r_ign.status_code, 200)
            vista2 = self.client.get("/api/posiciones/vista").json()
            self.assertEqual(vista2["alertas"], [])

            # Ignorar alerta de condición
            r_ign_c = self.client.post(
                "/api/posiciones/ab1/ignorar-alerta",
                json={"nivel": "CONDICION", "hasta_ts": al["ultima_vela_ts"]},
            )
            self.assertEqual(r_ign_c.status_code, 200)
            self.assertTrue(bool(r_ign_c.json()["posicion"]["condicion_ignorada_ts"]))

            # Cerrar con motivo y precio sugeridos
            r_cerr = self.client.post(
                "/api/posiciones/ab1/cerrar",
                json={
                    "precio_salida": al["precio_sugerido"],
                    "motivo_cierre": al["motivo_sugerido"],
                    "salida_ts": al["salida_ts_sugerido"],
                },
            )
            self.assertEqual(r_cerr.status_code, 200)
            self.assertEqual(r_cerr.json()["cerrada"]["motivo_cierre"], "SL")
            self.assertEqual(r_cerr.json()["cerrada"]["pnl_usd_realizado"], -20.0)

    def test_editar_sl_tp_condiciones_breakeven_trailing_y_parcial(self):
        # Editar SL/TP y condiciones de cierre válidas
        r_ed = self.client.patch(
            "/api/posiciones/ab1",
            json={
                "sl": 98.5,
                "tp": 112.0,
                "nota": "ajustada desde React",
                "condiciones_cierre": {
                    "activa": True,
                    "marco_eval": "15m",
                    "logica": "O",
                    "en_desacelerando": True,
                    "en_senal_contraria": True,
                },
            },
        )
        self.assertEqual(r_ed.status_code, 200, r_ed.text)
        p = r_ed.json()["posicion"]
        self.assertEqual(p["sl"], 98.5)
        self.assertEqual(p["tp"], 112.0)
        self.assertEqual(p["nota"], "ajustada desde React")
        self.assertTrue(p["condiciones_cierre"]["activa"])
        self.assertTrue(p["condiciones_cierre"]["en_desacelerando"])

        # Lógica Y con dos veredictos excluyentes -> 422
        r_bad = self.client.patch(
            "/api/posiciones/ab1",
            json={
                "condiciones_cierre": {
                    "activa": True,
                    "marco_eval": "5m",
                    "logica": "Y",
                    "en_desacelerando": True,
                    "en_neutral": True,
                }
            },
        )
        self.assertEqual(r_bad.status_code, 422)

        # Mover SL a Breakeven
        r_be = self.client.post("/api/posiciones/ab1/breakeven", json={})
        self.assertEqual(r_be.status_code, 200)
        self.assertEqual(r_be.json()["posicion"]["sl"], 100.0)
        self.assertTrue(r_be.json()["posicion"]["en_breakeven"])

        # Aplicar Trailing SL a favor (102.0 con precio actual 105.0)
        r_tr = self.client.post(
            "/api/posiciones/ab1/trailing-sl",
            json={"nuevo_sl": 102.0, "precio_actual_ref": 105.0},
        )
        self.assertEqual(r_tr.status_code, 200)
        self.assertEqual(r_tr.json()["posicion"]["sl"], 102.0)

        # Retroceder Trailing SL -> 422
        r_tr_bad = self.client.post(
            "/api/posiciones/ab1/trailing-sl",
            json={"nuevo_sl": 101.0, "precio_actual_ref": 105.0},
        )
        self.assertEqual(r_tr_bad.status_code, 422)

        # Cierre parcial de 4 de 10 acciones
        r_parc = self.client.post(
            "/api/posiciones/ab1/cerrar",
            json={"precio_salida": 105.0, "motivo_cierre": "Manual", "cantidad_cerrar": 4.0},
        )
        self.assertEqual(r_parc.status_code, 200)
        self.assertTrue(r_parc.json()["cerrada"]["es_parcial"])
        self.assertEqual(r_parc.json()["cerrada"]["cantidad_restante"], 6.0)

    def test_cierre_masivo_flat_eod_y_aviso_ventana(self):
        df_aapl = _velas_5m([("2026-12-18 15:45", 102.0, 103.0, 101.5, 102.5)])
        paquete = {"tickers": ["AAPL"], "intra": {"AAPL": {"5m": df_aapl}}, "diario": {}}
        viernes_1550 = datetime(2026, 12, 18, 15, 50, tzinfo=TZ_NY)
        with (
            patch("api.lectura_segura.leer_paquete_datos_vivo_seguro", return_value=({"id": "v2"}, paquete)),
            patch.object(PositionManager, "ahora_ny", return_value=viernes_1550),
        ):
            vista = self.client.get("/api/posiciones/vista").json()
            self.assertTrue(vista["eod"]["en_ventana"])
            self.assertIsNotNone(vista["aviso_eod"])
            self.assertIn("Cierre masivo (Flat EOD)", vista["aviso_eod"])
            self.assertNotIn("sigue en Streamlit", vista["aviso_eod"])
            # Con un marco de varios días el cierre masivo no se ve: el aviso dice dónde está.
            with patch("api.rutas.posiciones._cargar_params_y_foto", return_value=({"marco": "1D", "tickers": ["AAPL"]}, {})):
                self.assertIn("pon el marco en 5m, 15m o 1h", self.client.get("/api/posiciones/vista").json()["aviso_eod"])
            self.assertEqual(vista["eod"]["n_cerrables"], 1)
            self.assertEqual(vista["eod"]["sin_precio"], ["MSFT"])

            # Sin confirmación -> 422
            self.assertEqual(
                self.client.post("/api/posiciones/cerrar-eod", json={"confirmar": False}).status_code,
                422,
            )

            # Con confirmación -> cierra AAPL y omite MSFT sin precio
            r_eod = self.client.post(
                "/api/posiciones/cerrar-eod",
                json={"motivo_cierre": "Cierre EOD", "nota": "flat 15:50", "confirmar": True},
            )
            self.assertEqual(r_eod.status_code, 200)
            d_eod = r_eod.json()
            self.assertEqual(d_eod["n_cerradas"], 1)
            self.assertEqual(d_eod["n_omitidas"], 1)
            self.assertEqual(d_eod["pnl_total_usd"], 25.0)
            abiertas_rest = [p for p in PositionManager.cargar_posiciones() if p["estado"] == "ABIERTA"]
            self.assertEqual([p["id"] for p in abiertas_rest], ["ab2"])

    def test_ticker_manual_inexistente_no_se_registra(self):
        # Como Streamlit: un ticker escrito a mano sin datos en el mercado se rechaza (sin red en la prueba).
        cuerpo = {
            "origen": "manual",
            "ticker": "WOJREOIWJQR",
            "precio_entrada": 10.0,
            "cantidad": 1,
            "ficticia": True,
            "permitir_fuera_mercado": True,
            "validar_ticker_mercado": True,
        }
        with patch("nucleo.market_service._verificar_ticker_en_yf_puro", return_value=False):
            r = self.client.post("/api/posiciones", json=cuerpo, headers={"Origin": "http://127.0.0.1:8600"})
        self.assertEqual(r.status_code, 422, r.text)
        self.assertIn("WOJREOIWJQR no es válido", r.text)
        self.assertNotIn("WOJREOIWJQR", [p["ticker"] for p in PositionManager.cargar_posiciones()])
        with patch("nucleo.market_service._verificar_ticker_en_yf_puro", return_value=True):
            r = self.client.post("/api/posiciones", json={**cuerpo, "ticker": "AAPL"}, headers={"Origin": "http://127.0.0.1:8600"})
        self.assertEqual(r.status_code, 201, r.text)

    def test_borrar_abiertas_seleccionadas_con_confirmacion(self):
        self.assertEqual(
            self.client.post("/api/posiciones/abiertas/eliminar", json={"ids": ["ab1"], "confirmar": False}).status_code,
            422,
        )
        # Pasar un ID cerrado junto con uno abierto: nunca debe borrar cerradas
        r_del = self.client.post(
            "/api/posiciones/abiertas/eliminar",
            json={"ids": ["ab1", "c1"], "confirmar": True},
        )
        self.assertEqual(r_del.status_code, 200)
        self.assertEqual(r_del.json()["eliminadas"], 1)
        todas = PositionManager.cargar_posiciones()
        ids = {p["id"] for p in todas}
        self.assertNotIn("ab1", ids)
        self.assertIn("ab2", ids)
        self.assertIn("c1", ids)

    def test_diario_editar_nota_motivo_y_borrar_cerradas_con_confirmacion(self):
        # Editar cerrada
        r_ed = self.client.patch(
            "/api/posiciones/cerradas/c1",
            json={"motivo_cierre": "Manual", "nota": "toma de ganancia antes de resistencia"},
        )
        self.assertEqual(r_ed.status_code, 200)
        self.assertEqual(r_ed.json()["posicion"]["motivo_cierre"], "Manual")
        self.assertEqual(r_ed.json()["posicion"]["nota"], "toma de ganancia antes de resistencia")

        # Intentar editar abierta como cerrada -> 404
        self.assertEqual(
            self.client.patch("/api/posiciones/cerradas/ab1", json={"nota": "no"}).status_code,
            404,
        )

        # Borrar cerradas sin confirmación -> 422
        self.assertEqual(
            self.client.post("/api/posiciones/cerradas/eliminar", json={"ids": ["c1"], "confirmar": False}).status_code,
            422,
        )

        # Borrar cerradas con confirmación (nunca toca abiertas aunque se pase ab1)
        r_del = self.client.post(
            "/api/posiciones/cerradas/eliminar",
            json={"ids": ["c1", "ab1"], "confirmar": True},
        )
        self.assertEqual(r_del.status_code, 200)
        self.assertEqual(r_del.json()["eliminadas"], 1)
        ids = {p["id"] for p in PositionManager.cargar_posiciones()}
        self.assertNotIn("c1", ids)
        self.assertIn("c2", ids)
        self.assertIn("ab1", ids)


if __name__ == "__main__":
    unittest.main()
