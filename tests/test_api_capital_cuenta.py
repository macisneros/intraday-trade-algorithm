"""💰 Capital de la cuenta: cada cierre real lo guarda y le suma su resultado (nucleo/capital_cuenta.py)."""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
import pandas as pd

from api.main import app
from nucleo import capital_cuenta, ciclo_vivo, config_escritura, config_persistencia, motor_estado
from nucleo import movimientos_capital
from positions_manager import PositionManager


def _abierta(pid: str, tk: str = "AAPL", ficticia: bool = False, direccion: str = "LONG") -> dict:
    return {
        "id": pid,
        "ticker": tk,
        "estado": "ABIERTA",
        "direccion": direccion,
        "precio_entrada": 100.0,
        "sl": 95.0 if direccion == "LONG" else 105.0,
        "cantidad": 10.0,
        "marco": "5m",
        "entrada_ts": "2026-12-18T10:00:00-05:00",
        "ficticia": ficticia,
    }


def _cerrada(pid: str, tk: str, salida: str, pnl: float, **extra) -> dict:
    return {
        **_abierta(pid, tk),
        "estado": "CERRADA",
        "precio_salida": 100.0 + pnl / 10.0,
        "salida_ts": salida,
        "motivo_cierre": "Manual",
        "pnl_usd_realizado": pnl,
        **extra,
    }


class TestApiCapitalCuenta(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self._env = patch.dict(
            os.environ,
            {
                "TRADING_CONFIG_CSV": str(base / "user_config.csv"),
                "TRADING_DB_PATH": str(base / "senales.db"),
                "TRADING_SIGNALS_CSV": str(base / "senales.csv"),
                "TRADING_MOTOR_DIR": str(base / ".motor"),
                "TRADING_NTFY_DIR": str(base / ".ntfy"),
                "TRADING_POSITIONS_JSON": str(base / "user_positions.json"),
                "TRADING_PRESETS_JSON": str(base / "user_presets.json"),
                "TRADING_TICKER_CACHE_JSON": str(base / ".ticker_cache.json"),
            },
        )
        self._env.start()
        self.addCleanup(self._tmp.cleanup)
        self.addCleanup(self._env.stop)
        p = patch("api.lectura_segura.leer_paquete_datos_vivo_seguro", return_value=(None, None))
        p.start()
        self.addCleanup(p.stop)
        # Corregir un precio de salida de fuera del Radar pide a Yahoo el de ese día: aquí, sin red.
        p = patch("nucleo.market_service._descargar_diario_ref_yf_puro", return_value=pd.DataFrame())
        self.yahoo = p.start()
        self.addCleanup(p.stop)
        cfg = config_persistencia.cargar_configuracion()
        cfg["capital"] = 20000.0
        config_persistencia.guardar_configuracion(cfg)
        motor_estado.guardar_foto_config(
            {"params": {**cfg, "marco": "5m", "gestion_riesgo_activa": True}, "estado_ui": {}, "firma_eval": "inicial"}
        )
        self.client = TestClient(app)

    def _guardar(self, *posiciones: dict) -> None:
        Path(os.environ["TRADING_POSITIONS_JSON"]).write_text(
            json.dumps({"version": 1, "posiciones": list(posiciones)}), encoding="utf-8"
        )

    def _pos(self, pid: str) -> dict:
        return next(p for p in PositionManager.cargar_posiciones() if p["id"] == pid)

    def _capital(self) -> float:
        cfg = float(config_persistencia.cargar_configuracion()["capital"])
        self.assertEqual(cfg, float(motor_estado.leer_foto_config()["params"]["capital"]), "la foto del motor va igual")
        return cfg

    def _cerrar(self, pid: str, precio: float, **extra) -> dict:
        r = self.client.post(
            f"/api/posiciones/{pid}/cerrar", json={"precio_salida": precio, "motivo_cierre": "Manual", **extra}
        )
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def _diario(self, **params) -> dict:
        r = self.client.get("/api/posiciones/vista", params=params)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()["diario"]

    def _ajustar(self, compartidos: dict | None = None, stop: dict | None = None):
        cuerpo = {"compartidos": compartidos or {}, **({"stop": stop, "marco_stop": "1h"} if stop else {})}
        return self.client.put("/api/ajustes", json=cuerpo)

    def test_gestion_de_riesgo_admite_lo_que_dejan_escribir_sus_campos(self):
        # Un capital que las pérdidas dejaron muy bajo se puede corregir, y un porcentaje no va a saltos de 5.
        for ajuste in ({"capital": 320.0}, {"exposicion_max_pct": 33}, {"pausa_minutos": 12}, {"pct_riesgo_correlacionado": 45}):
            r = self._ajustar(ajuste)
            self.assertEqual(r.status_code, 200, r.text)
            clave, valor = next(iter(ajuste.items()))
            self.assertEqual(config_persistencia.cargar_configuracion()[clave], valor)
            self.assertEqual(motor_estado.leer_foto_config()["params"][clave], valor)
        r = self._ajustar({"capital": 9e9})
        self.assertEqual(r.json()["detail"]["errores"]["capital"], "debe estar entre 1 y 5,000,000")

    def test_un_tope_en_porcentaje_no_puede_ser_imposible_de_alcanzar(self):
        self.assertEqual(self._ajustar({"limite_perdida_diaria_tipo": "$", "limite_perdida_diaria_valor": 500.0}).status_code, 200)
        r = self._ajustar({"limite_perdida_diaria_tipo": "%"})
        self.assertEqual(r.status_code, 422, "500 $ no es el 500 %")
        self.assertIn("100", r.json()["detail"]["errores"]["limite_perdida_diaria_valor"])
        self.assertEqual(self._ajustar({"limite_perdida_diaria_tipo": "%", "limite_perdida_diaria_valor": 2.0}).status_code, 200)
        # El piso y el delta del Stop, con la unidad guardada en ese marco.
        self.assertEqual(self._ajustar(stop={"tipo_piso_sl": "$", "piso_sl_pct": 150.0}).status_code, 200)
        self.assertEqual(self._ajustar(stop={"tipo_piso_sl": "%"}).status_code, 422)
        self.assertEqual(self._ajustar(stop={"delta_sl_valor": 60.0}).status_code, 422)
        self.assertEqual(self._ajustar(stop={"ratio_rr": 3.0}).status_code, 200, "lo demás se sigue pudiendo guardar")

    def _limites(self) -> tuple[dict, dict]:
        with patch("positions_manager.PositionManager.evaluar_posiciones_abiertas", return_value=[]):
            return (
                self.client.get("/api/estado-global").json()["limite_diario"],
                self.client.get("/api/posiciones/vista").json()["limite_diario"],
            )

    def test_con_la_gestion_de_riesgo_apagada_no_hay_tope_de_operaciones_ni_pausa(self):
        ahora = PositionManager.ahora_ny().isoformat()
        self._guardar(*(_cerrada(i, "AAPL", ahora, -50.0, entrada_ts=ahora) for i in "ab"))
        self._ajustar({"limite_operaciones_dia": 2, "pausa_perdidas_seguidas": 2, "gestion_riesgo_activa": True})
        for lim in self._limites():
            self.assertTrue(lim["alcanzado"])
            self.assertTrue(lim["pausa_activa"])
        self._ajustar({"gestion_riesgo_activa": False})
        for lim in self._limites():
            self.assertFalse(lim["alcanzado"], lim["motivos"])
            self.assertFalse(lim["pausa_activa"])

    def test_el_limite_diario_cuenta_lo_borrado_hoy_en_todas_las_pantallas(self):
        self._ajustar({"limite_perdida_diaria_activo": True, "limite_perdida_diaria_tipo": "$", "limite_perdida_diaria_valor": 50.0})
        self._guardar(_abierta("a"))
        self._cerrar("a", 90.0)
        r = self.client.post("/api/posiciones/cerradas/eliminar", json={"ids": ["a"], "confirmar": True, "restar_capital": False})
        self.assertEqual(r.status_code, 200, r.text)
        params = config_persistencia.cargar_configuracion()
        # El Radar y el modo básico usan esta misma función.
        for lim in (*self._limites(), capital_cuenta.limite_diario([], [], params)):
            self.assertEqual(lim["perdida_hoy_usd"], 100.0)
            self.assertTrue(lim["alcanzado"])

    def test_ajustes_dice_lo_invertido_de_verdad_y_lo_que_hoy_sumo_al_capital(self):
        self._guardar(_abierta("a"), _abierta("r"), _abierta("f", ficticia=True))
        self._cerrar("a", 110.0)
        r = self.client.get("/api/config").json()
        self.assertEqual((r["capital_invertido"], r["n_abiertas"]), (1000.0, 1), "las ficticias no ocupan tu dinero")
        self.assertEqual(r["capital_sumado_hoy"], 100.0)
        with patch("api.rutas.replay.leer_estado_replay_memoria", return_value=(True, "2026-12-18T15:00:00-05:00", True)):
            self.assertEqual(self.client.get("/api/config").json()["n_abiertas"], 1, "en el backtesting, las ficticias")

    def test_cierre_por_partes_y_total_encadenan_el_capital(self):
        self._guardar(_abierta("a"), _abierta("s", "TSLA", direccion="SHORT"))
        r = self._cerrar("a", 110.0, cantidad_cerrar=4)
        self.assertIn("Tu capital: $20,040.00", r["mensaje"])
        self.assertEqual(self._pos(r["cerrada"]["id"])["capital_cierre"]["antes"], 20000.0)
        self.assertNotIn("capital_cierre", self._pos("a"), "la parte abierta aún no cierra")
        self._cerrar("a", 105.0)
        self.assertEqual(self._pos("a")["capital_cierre"]["antes"], 20040.0)
        self._cerrar("s", 107.0)
        self.assertEqual(self._capital(), 20000.0)
        d = self._diario()
        self.assertEqual(d["capital"]["valor"], "$20,000.00")
        self.assertEqual([p["capital"] for p in d["curva"]], [20000.0, 20040.0, 20070.0, 20000.0])
        self.assertIsNone(d["capital"]["pendiente"])

    def test_ficticia_no_toca_el_capital(self):
        self._guardar(_abierta("f", ficticia=True))
        r = self._cerrar("f", 150.0)
        self.assertNotIn("capital", r["mensaje"])
        self.assertEqual(self._capital(), 20000.0)
        self.assertNotIn("capital_cierre", self._pos("f"))
        self.assertIsNone(self._diario(tipo="Solo ficticias")["capital"])

    def test_cierre_masivo_encadena_uno_tras_otro(self):
        self._guardar(_abierta("a"), _abierta("b", "MSFT"), _abierta("f", "NVDA", ficticia=True))
        evs = [{**_abierta(i, t), "ficticia": i == "f", "precio_actual": px} for i, t, px in
               (("a", "AAPL", 101.0), ("b", "MSFT", 98.0), ("f", "NVDA", 200.0))]
        with patch("api.rutas.posiciones._evaluar_contexto", return_value=(evs, {}, {}, None, False, False, "")):
            r = self.client.post("/api/posiciones/cerrar-eod", json={"confirmar": True})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self._capital(), 19990.0)
        self.assertEqual(self._pos("a")["capital_cierre"]["antes"], 20000.0)
        self.assertEqual(self._pos("b")["capital_cierre"]["antes"], 20010.0)

    def test_un_fallo_al_guardar_el_capital_no_estropea_el_cierre(self):
        self._guardar(_abierta("a"))
        with patch("nucleo.config_escritura.sumar_al_capital", side_effect=OSError("disco")):
            r = self._cerrar("a", 110.0)
        self.assertIn("No se pudo actualizar tu capital", r["mensaje"])
        self.assertEqual(self._pos("a")["estado"], "CERRADA")
        self.assertEqual(self._capital(), 20000.0)

    def test_corregir_precio_y_capital_y_borrar(self):
        self._guardar(_abierta("a"), _abierta("b", "MSFT"))
        self._cerrar("a", 110.0)
        self._cerrar("b", 105.0)
        self.assertEqual(self._capital(), 20150.0)
        # Precio de salida corregido: la diferencia pasa al cierre siguiente y al capital.
        r = self.client.patch("/api/posiciones/cerradas/a", json={"precio_salida": 112.0})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self._pos("b")["capital_cierre"]["antes"], 20120.0)
        self.assertEqual(self._capital(), 20170.0)
        # Capital corregido en el primero: arrastra a los que venían de él.
        r = self.client.patch("/api/posiciones/cerradas/a", json={"capital_cierre": 30000.0})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self._pos("b")["capital_cierre"]["antes"], 30120.0)
        self.assertEqual(self._capital(), 30170.0)
        # Un valor imposible no cambia nada, tampoco el precio que venía en la misma petición.
        r = self.client.patch("/api/posiciones/cerradas/a", json={"capital_cierre": 0, "precio_salida": 150.0})
        self.assertEqual(r.status_code, 422, r.text)
        self.assertEqual(self._pos("a")["precio_salida"], 112.0)
        # La nota sola y borrar sin pedirlo no mueven el capital.
        self.client.patch("/api/posiciones/cerradas/a", json={"nota": "x"})
        self.client.post("/api/posiciones/cerradas/eliminar", json={"ids": ["a"], "confirmar": True})
        self.assertEqual(self._capital(), 30170.0)

    def test_al_borrar_se_elige_si_se_resta_del_capital(self):
        def borrar(*ids, **mas):
            return self.client.post("/api/posiciones/cerradas/eliminar", json={"ids": list(ids), "confirmar": True, **mas})

        self._guardar(*(_abierta(i) for i in "abcdf"), {**_abierta("g"), "ficticia": True})
        for i, precio in zip("abcdg", (120.0, 90.0, 130.0, 110.0, 150.0)):  # +200, -100, +300, +100
            self._cerrar(i, precio)
        self.assertEqual(self._capital(), 20500.0)

        # Restar: sale del capital y del que guardan los siguientes.
        r = borrar("b", restar_capital=True)
        self.assertIn("Tu capital: $20,600.00", r.json()["mensaje"])
        self.assertEqual([self._pos(i)["capital_cierre"]["antes"] for i in "acd"], [20000.0, 20200.0, 20500.0])
        # Sin restar, el de hoy se queda y sube el del principio: la curva sigue sin saltos.
        r = borrar("d")
        self.assertNotIn("capital", r.json()["mensaje"])
        self.assertEqual([self._pos(i)["capital_cierre"]["antes"] for i in "ac"], [20100.0, 20300.0])
        self.assertEqual((self._capital(), self._diario()["capital"]["detalle"]), (20600.0, "empezaste con $20,100.00"))
        # Las ficticias no lo tocan, aunque se pida restar.
        self.assertEqual(borrar("g", restar_capital=True).json()["eliminadas"], 1)
        self.assertEqual(self._capital(), 20600.0)
        # Restar más de lo que hay se rechaza sin borrar nada.
        config_escritura.sumar_al_capital(-20500.0)
        r = borrar("c", restar_capital=True)
        self.assertEqual(r.status_code, 422, r.text)
        self.assertIn("No cambiar mi capital", r.json()["detail"])
        self.assertEqual((self._capital(), self._pos("c")["pnl_usd_realizado"]), (100.0, 300.0))

    def test_borrar_una_perdida_de_hoy_sin_restarla_sigue_en_el_limite_diario(self):
        r = self.client.put("/api/ajustes", json={"compartidos": {"limite_perdida_diaria_activo": True}})
        self.assertEqual(r.status_code, 200, r.text)
        limites = lambda: [  # noqa: E731
            (x["pnl_realizado_hoy"], x["limite_usd"], x["alcanzado"])
            for x in (self.client.get(u).json()["limite_diario"] for u in ("/api/posiciones/vista", "/api/estado-global"))
        ]
        for restar, esperado in ((False, (-500.0, 400.0, True)), (True, (0.0, 400.0, False))):
            with self.subTest(restar=restar):
                capital_cuenta.olvidar_borradas()
                config_escritura.sumar_al_capital(20000.0 - self._capital())
                self._guardar(_abierta("a"))
                self._cerrar("a", 50.0)
                self.assertEqual(limites(), [(-500.0, 400.0, True)] * 2)
                self.client.post(
                    "/api/posiciones/cerradas/eliminar", json={"ids": ["a"], "confirmar": True, "restar_capital": restar}
                )
                self.assertEqual(limites(), [esperado] * 2)

    def test_una_perdida_mayor_que_la_cuenta_la_deja_en_un_dolar(self):
        config_escritura.sumar_al_capital(-19500.0)
        self._guardar(_abierta("a"), _abierta("b", "MSFT"))
        self._cerrar("a", 10.0)  # -900 con 500 de capital
        self.assertEqual(self._capital(), 1.0)
        d = self._diario()
        self.assertEqual((d["capital"]["valor"], d["capital"]["detalle"], d["curva"][-1]["capital"]), ("$1.00", "empezaste con $500.00", 1.0))
        # Corregir el precio y borrarla cuentan lo que de verdad movió.
        r = self.client.patch("/api/posiciones/cerradas/a", json={"precio_salida": 90.0})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self._capital(), 400.0)
        self.client.patch("/api/posiciones/cerradas/a", json={"precio_salida": 10.0})
        self.assertEqual(self._capital(), 1.0)
        self.assertEqual(capital_cuenta.eliminar_cerradas(["a"], restar=True), (1, 500.0))

    def _antes(self, *ids: str) -> list[float | None]:
        return [(self._pos(i).get("capital_cierre") or {}).get("antes") for i in ids]

    def _corregir(self, pid: str, **campos):
        return self.client.patch(f"/api/posiciones/cerradas/{pid}", json=campos)

    def test_una_correccion_que_hunde_la_cuenta_se_puede_deshacer(self):
        for campo, malo, bueno in (("precio_salida", 95.0, 110.0), ("capital_cierre", 500.0, 1000.0)):
            with self.subTest(campo=campo):
                self._ajustar({"capital": 1000.0})
                self._guardar(*({**_abierta(i), "cantidad": 100.0} for i in "abc"))
                for pid, precio in (("a", 110.0), ("b", 85.0), ("c", 101.0)):  # +1000, -1500 y +100
                    self._cerrar(pid, precio)
                self.assertEqual(self._corregir("a", **{campo: malo}).status_code, 200)
                self.assertEqual(self._antes("c"), [1.0], "como al cerrar: una pérdida mayor que la cuenta la deja en $1")
                self.assertEqual(self._capital(), 101.0)
                self.assertEqual(self._corregir("a", **{campo: bueno}).status_code, 200)
                self.assertEqual(self._antes("a", "b", "c"), [1000.0, 2000.0, 500.0])
                self.assertEqual(self._capital(), 600.0)

    def test_una_correccion_sin_sentido_no_cambia_nada(self):
        self._guardar(_abierta("a"), _abierta("b"))
        self._cerrar("a", 110.0)
        self._ajustar({"capital": 200.0})  # Sacaste casi todo: con una pérdida grande en «a» no habría habido de dónde.
        self._cerrar("b", 101.0)
        antes = PositionManager.cargar_posiciones()
        r = self._corregir("a", precio_salida=60.0, capital_cierre=19000.0, nota="x")
        self.assertEqual(r.status_code, 422, r.text)
        self.assertIn("por debajo de $1", r.json()["detail"])
        self.assertEqual(PositionManager.cargar_posiciones(), antes)
        self.assertEqual(self._capital(), 210.0)
        self.assertEqual(self._corregir("a", precio_salida=0.00001).status_code, 422, "se guardaría como 0")

    def test_fuera_del_radar_el_precio_corregido_se_compara_con_el_de_ese_dia(self):
        self._guardar(_abierta("a"))
        self._cerrar("a", 110.0)
        self.yahoo.assert_not_called()  # Cerrar no espera a ninguna descarga.
        dia = pd.Timestamp(self._pos("a")["salida_ts"]).normalize()
        self.yahoo.return_value = pd.DataFrame({"Low": [108.0], "High": [112.0], "Close": [110.0]}, index=[dia])
        for precio in (0.01, 1105.0):
            r = self._corregir("a", precio_salida=precio)
            self.assertEqual(r.status_code, 422)
            self.assertIn("irreal", r.json()["detail"])
        self.assertEqual(self._capital(), 20100.0)
        r = self._corregir("a", precio_salida=111.0, motivo_cierre="TP")
        self.assertEqual(r.status_code, 200, r.text)
        det = r.json()["detalle"]
        self.assertEqual((det["precio_salida"], det["pnl_usd_realizado"], det["capital_cierre"]), (111.0, 110.0, 20000.0))
        self.assertIn("TP · +$110.00", det["etiqueta_selector"])
        self.assertEqual(det, self._diario()["filas"][0]["detalle"], "lo mismo que en la lista")

    def test_poner_el_capital_a_un_cierre_antiguo_rellena_los_demas(self):
        self._guardar(
            *(_cerrada(i, "AAPL", f"2026-12-1{n}T11:00:00-05:00", 100.0 * n) for n, i in enumerate("abc", start=4)), _abierta("z")
        )
        self._cerrar("z", 105.0)
        self.assertEqual(self._corregir("b", capital_cierre=300.0).status_code, 422, "antes de «a» habría sido negativo")
        self.assertEqual(self._antes("a", "b", "c"), [None, None, None])
        self.assertEqual(self._corregir("b", capital_cierre=10000.0).status_code, 200)
        self.assertEqual(self._antes("a", "b", "c", "z"), [9600.0, 10000.0, 10500.0, 20000.0])
        self.assertEqual(self._capital(), 20050.0)
        self.assertIsNone(self._diario()["capital"]["pendiente"])

    def test_lo_que_metes_o_sacas_no_cuenta_como_ganancia(self):
        self._guardar(_abierta("a"), _abierta("b", "MSFT"))
        self._cerrar("a", 120.0)  # +200 sobre 20.000 = +1 %
        r = self.client.put("/api/ajustes", json={"compartidos": {"capital": 40000}})
        self.assertEqual(r.status_code, 200, r.text)
        self._cerrar("b", 140.0)  # +400 sobre 40.000 = +1 %
        d = self._diario()
        self.assertEqual(d["capital"]["valor"], "$40,400.00")
        self.assertEqual(d["capital"]["pct"], "+2.01%")
        self.assertIn("empezaste con $20,000.00 · +$19,800.00 que metiste o ajustaste", d["capital"]["detalle"])
        # 💵 Lo que cambió el capital entre dos cierres es su propio punto, que no mueve lo ganado operando.
        self.assertEqual([(p["etiqueta"], p["capital"]) for p in d["curva"]], [("Inicio", 20000.0), ("#1 AAPL", 20200.0), ("⚖️ Ajuste", 40000.0), ("#2 MSFT", 40400.0)])
        self.assertIn("⚖️ Ajuste: +$19,800.00", d["curva"][2]["detalle"])
        self.assertEqual((d["curva"][2]["movimiento"], d["curva"][2]["acumulado"]), (19800.0, d["curva"][1]["acumulado"]))
        # El globo de cada punto: % del cierre (sobre lo invertido) y % de la cuenta, que acaba en el de la tarjeta.
        self.assertIn("PnL: +$200.00 (+20.00%)", d["curva"][1]["detalle"])
        self.assertEqual([p.get("acumulado_pct") for p in d["curva"]], [None, "+1.00%", "+1.00%", "+2.01%"])
        self.assertFalse(d["capital"]["parcial"])
        # Con filtro de activo, el % y la curva son los de esas operaciones, sobre el capital que había.
        f = self._diario(tickers="MSFT")
        self.assertEqual((f["capital"]["valor"], f["capital"]["pct"], f["capital"]["parcial"]), ("$40,400.00", "+1.00%", True))
        self.assertEqual(f["capital"]["detalle"], "+$400.00 con estas operaciones · toda la cuenta: +2.01%")
        self.assertEqual([p["capital"] for p in f["curva"]], [40000.0, 40400.0])
        self.assertIn("PnL: +$400.00 (+40.00%)", f["curva"][1]["detalle"])

    def test_borrar_un_movimiento_de_antes_de_un_cierre_no_deja_huecos(self):
        self._guardar(_abierta("a"), _abierta("b", "MSFT"))
        self._cerrar("a", 120.0)  # +200 → 20.200
        time.sleep(1.05)
        r = self.client.post("/api/capital/movimientos", json={"tipo": "ajuste", "capital": 19838.05})
        self.assertEqual(r.status_code, 200, r.text)
        mid = r.json()["movimiento"]["id"] if "movimiento" in r.json() else movimientos_capital.listar()[-1]["id"]
        time.sleep(1.05)
        self._cerrar("b", 90.0)  # −100 → 19.738,05
        self.assertEqual(self._pos("b")["capital_cierre"]["antes"], 19838.05)
        # Borrarlo lo deshace como si no hubiera pasado: el capital y el del cierre de después vuelven, sin huecos.
        self.assertEqual(self.client.delete(f"/api/capital/movimientos/{mid}").status_code, 200)
        self.assertEqual(self._capital(), 20100.0)
        self.assertEqual(self._pos("b")["capital_cierre"]["antes"], 20200.0)
        self.assertEqual(self.client.get("/api/capital/movimientos").json()["sin_apuntar"], [])
        self.assertEqual([p["capital"] for p in self._diario()["curva"]], [20000.0, 20200.0, 20100.0])

    def test_un_hueco_que_no_paso_se_quita_sin_tocar_el_capital(self):
        # Como quedaba al borrar una corrección antes del arreglo: el cierre de después guardó el capital con ella.
        self._guardar(_abierta("a"), _abierta("b", "MSFT"))
        self._cerrar("a", 120.0)  # +200 → 20.200
        time.sleep(1.05)
        self._cerrar("b", 90.0)  # −100 → 20.100
        pos = PositionManager.cargar_posiciones()
        next(p for p in pos if p["id"] == "b")["capital_cierre"]["antes"] = 19838.05
        PositionManager.guardar_posiciones(pos)
        huecos = self.client.get("/api/capital/movimientos").json()["sin_apuntar"]
        self.assertEqual([h["monto"] for h in huecos], [-361.95, 361.95])
        r = self.client.post("/api/capital/movimientos/apuntar", json={"desde": huecos[0]["desde"], "tipo": "nada"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["sin_apuntar"], [])
        self.assertEqual(self._pos("b")["capital_cierre"]["antes"], 20200.0)
        self.assertEqual(self._capital(), 20100.0)
        # Tras el último cierre, «no pasó» deshace el cambio del capital de ahora.
        self.assertEqual(self.client.put("/api/ajustes", json={"compartidos": {"capital": 20095.32}}).status_code, 200)
        huecos = self.client.get("/api/capital/movimientos").json()["sin_apuntar"]
        self.assertEqual([(h["monto"], h["hasta"]) for h in huecos], [(-4.68, None)])
        r = self.client.post("/api/capital/movimientos/apuntar", json={"desde": huecos[0]["desde"], "tipo": "nada"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual((r.json()["sin_apuntar"], self._capital()), ([], 20100.0))

    def test_cambiar_la_hora_de_salida_reordena_el_capital(self):
        self._guardar(_abierta("a"), _abierta("b", "MSFT"))
        self._cerrar("a", 120.0)  # +200 → 20.200
        time.sleep(1.05)
        self._cerrar("b", 90.0)  # −100 → 20.100
        r = self.client.post("/api/capital/movimientos", json={"tipo": "deposito", "monto": 500})
        self.assertEqual(r.status_code, 200, r.text)
        # Ni en el futuro, ni antes de su entrada, ni con la bolsa cerrada.
        for ts in ("2027-06-01T11:00:00-04:00", "2026-12-17T11:00:00-05:00", "2026-12-19T11:00:00-05:00"):
            self.assertEqual(self.client.patch("/api/posiciones/cerradas/b", json={"salida_ts": ts}).status_code, 422, ts)
        r = self.client.patch("/api/posiciones/cerradas/b", json={"salida_ts": "2026-12-21T11:00:00-05:00"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["detalle"]["salida_ts"], "2026-12-21T11:00:00-05:00")
        # Pasa a ser el primer cierre: parte del capital de partida y el otro va detrás; el de ahora no cambia.
        self.assertEqual((self._pos("b")["capital_cierre"]["antes"], self._pos("a")["capital_cierre"]["antes"]), (20000.0, 19900.0))
        self.assertEqual(self._capital(), 20600.0)
        self.assertEqual(self.client.get("/api/capital/movimientos").json()["sin_apuntar"], [])
        self.assertEqual([p["capital"] for p in self._diario()["curva"]], [20000.0, 19900.0, 20100.0, 20600.0])

    def test_lo_movido_despues_del_ultimo_cierre_sale_en_ahora(self):
        self._guardar(_abierta("a"))
        self._cerrar("a", 120.0)  # +200 → 20.200
        self.assertEqual([p["etiqueta"] for p in self._diario()["curva"]], ["Inicio", "#1 AAPL"])
        self.assertEqual(self.client.put("/api/ajustes", json={"compartidos": {"capital": 21000}}).status_code, 200)
        d = self._diario()
        self.assertEqual([(p["etiqueta"], p["capital"]) for p in d["curva"]], [("Inicio", 20000.0), ("#1 AAPL", 20200.0), ("⚖️ Ajuste", 21000.0)])
        self.assertIn("⚖️ Ajuste: +$800.00", d["curva"][-1]["detalle"])
        # Lo ganado con las operaciones no cambia; y con un periodo que acaba antes de hoy, no sale.
        self.assertEqual(d["curva"][-1]["acumulado"], d["curva"][-2]["acumulado"])
        self.assertNotIn("⚖️ Ajuste", [p["etiqueta"] for p in self._diario(periodo="Rango personalizado", desde="2020-01-01", hasta="2020-01-02")["curva"]])
        # Un depósito apuntado: su propio punto, con su nombre. Los movimientos se apuntan al segundo: uno del mismo
        # segundo que el cierre quedaría antes que él.
        time.sleep(1.05)
        self.assertEqual(self.client.post("/api/capital/movimientos", json={"tipo": "deposito", "monto": 500, "nota": "nómina"}).status_code, 200)
        d = self._diario()
        self.assertEqual([(p["etiqueta"], p["capital"]) for p in d["curva"]][2:], [("⚖️ Ajuste", 21000.0), ("💵 Depósito", 21500.0)])
        self.assertIn("nómina", d["curva"][3]["detalle"])
        self.assertEqual(d["curva"][3]["movimiento"], 500.0)
        # ✏️ Una corrección mueve el capital en su fecha: su punto baja lo corregido y lo de antes no cambia.
        self.assertEqual(self.client.post("/api/capital/movimientos", json={"tipo": "ajuste", "capital": 21300}).status_code, 200)
        d = self._diario()
        self.assertEqual(
            [(p["etiqueta"], p["capital"]) for p in d["curva"]],
            [("Inicio", 20000.0), ("#1 AAPL", 20200.0), ("⚖️ Ajuste", 21000.0), ("💵 Depósito", 21500.0), ("✏️ Corrección", 21300.0)],
        )
        self.assertEqual(d["curva"][-1]["movimiento"], -200.0)
        self.assertEqual(d["curva"][1]["acumulado"], 200.0)

    def test_el_capital_inicial_se_cambia_y_mueve_toda_la_curva(self):
        # Sin cierres, con el que empieza es el de ahora.
        self.assertEqual(self.client.get("/api/capital/movimientos").json()["inicial"], 20000.0)
        self._guardar(_abierta("a"))
        self._cerrar("a", 120.0)  # +200 → 20.200
        time.sleep(1.05)
        r = self.client.post("/api/capital/movimientos", json={"tipo": "ajuste", "inicial": 15000})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual((r.json()["inicial"], r.json()["capital"]), (15000.0, 15200.0))
        self.assertEqual(r.json()["movimiento"]["nota"], "Capital inicial: $15,000.00")
        d = self._diario()
        self.assertEqual([(p["etiqueta"], p["capital"]) for p in d["curva"]], [("Inicio", 15000.0), ("#1 AAPL", 15200.0), ("✏️ Corrección", 15200.0)])
        self.assertEqual(d["curva"][1]["acumulado"], 200.0)
        # Ya es ese, o dejaría la cuenta por debajo de $1: no cambia nada.
        self.assertEqual(self.client.post("/api/capital/movimientos", json={"tipo": "ajuste", "inicial": 15000}).status_code, 422)
        self.assertEqual(self.client.post("/api/capital/movimientos", json={"tipo": "ajuste", "inicial": 0.5}).status_code, 422)
        self.assertEqual(self.client.get("/api/capital/movimientos").json()["capital"], 15200.0)

    def test_reiniciar_la_cuenta_empieza_la_curva_de_cero(self):
        self._guardar(_abierta("a"), _abierta("b", "MSFT"))
        self._cerrar("a", 120.0)  # +200 → 20.200
        time.sleep(1.05)
        r = self.client.post("/api/capital/movimientos", json={"tipo": "reinicio", "capital": 10000, "nota": "otra etapa"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual((r.json()["capital"], r.json()["inicial"], r.json()["reinicio"]["capital"]), (10000.0, 10000.0, 10000.0))
        d = self._diario()
        self.assertEqual(d["capital"]["valor"], "$10,000.00")
        self.assertEqual([p["etiqueta"] for p in d["curva"]], ["Inicio"])
        self.assertIn("Desde el reinicio de la cuenta", d["curva"][0]["detalle"])
        # Una operación de después: la curva parte del reinicio; lo de antes no se pide apuntar.
        self._cerrar("b", 110.0)  # +100 → 10.100
        d = self._diario()
        self.assertEqual([(p["etiqueta"], p["capital"]) for p in d["curva"]], [("Inicio", 10000.0), ("#1 MSFT", 10100.0)])
        self.assertIn("10,000.00", d["curva"][0]["detalle"])
        self.assertEqual(self.client.get("/api/capital/movimientos").json()["sin_apuntar"], [])
        # Reiniciar con el mismo capital también vale, y sustituye al reinicio de antes.
        m = self.client.post("/api/capital/movimientos", json={"tipo": "reinicio", "capital": 10100}).json()["movimiento"]
        self.assertEqual(m["monto"], 0.0)
        self.assertEqual([x["id"] for x in movimientos_capital.listar() if x["tipo"] == "reinicio"], [m["id"]])

    def test_el_capital_de_un_reinicio_desde_el_pasado_es_el_inicio_de_la_curva(self):
        self._guardar(_abierta("a"), _abierta("b", "MSFT"))
        self._cerrar("a", 120.0)  # +200
        time.sleep(1.05)
        self._cerrar("b", 90.0)  # −100 → 20.100
        # Un reinicio de ahora, y después otro desde antes de todo: manda el último, sin arrastrar lo del primero.
        self.assertEqual(self.client.post("/api/capital/movimientos", json={"tipo": "reinicio", "capital": 19000}).status_code, 200)
        self.assertEqual(self.client.get("/api/capital/movimientos", params={"en": "2026-12-01T00:00:00"}).json()["despues_de"], 100.0)
        r = self.client.post("/api/capital/movimientos", json={"tipo": "reinicio", "capital": 22094.58, "desde": "2026-12-01T00:00:00"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual((r.json()["capital"], r.json()["inicial"]), (22194.58, 22094.58))
        self.assertEqual(r.json()["sin_apuntar"], [])
        self.assertEqual([p["capital"] for p in self._diario()["curva"]], [22094.58, 22294.58, 22194.58])
        self.assertEqual(len([x for x in movimientos_capital.listar() if x["tipo"] == "reinicio"]), 1)

    def test_reiniciar_desde_un_momento_del_pasado(self):
        from datetime import datetime

        from positions_manager import TZ_NY

        self._guardar(_abierta("a"), _abierta("b", "MSFT"))
        self._cerrar("a", 120.0)  # +200 → 20.200
        time.sleep(1.05)
        punto = datetime.now(TZ_NY).isoformat(timespec="seconds")
        time.sleep(1.05)
        self._cerrar("b", 110.0)  # +100 → 20.300
        self.assertEqual(self.client.get("/api/capital/movimientos", params={"en": punto}).json()["capital_en"], 20200.0)
        time.sleep(1.05)
        r = self.client.post("/api/capital/movimientos", json={"tipo": "reinicio", "capital": 5000, "desde": punto})
        self.assertEqual(r.status_code, 200, r.text)
        # Lo de entonces cambia igual el de ahora: 20.300 − 15.200.
        self.assertEqual((r.json()["capital"], r.json()["inicial"]), (5100.0, 5000.0))
        d = self._diario()
        self.assertEqual([(p["etiqueta"], p["capital"]) for p in d["curva"]], [("Inicio", 5000.0), ("#1 MSFT", 5100.0)], "el reinicio no deja punto")
        self.assertEqual(d["capital"]["valor"], "$5,100.00")
        self.assertIn(punto[:10], d["curva"][0]["detalle"])
        # Un punto del futuro no vale.
        r = self.client.post("/api/capital/movimientos", json={"tipo": "reinicio", "capital": 5000, "desde": "2999-01-01T10:00:00"})
        self.assertEqual(r.status_code, 422)

    def test_reiniciar_borrando_todo_lo_de_antes(self):
        from datetime import datetime

        from nucleo import capturas_portafolio
        from positions_manager import TZ_NY

        captura = {
            "marco": "4h", "direccion": "Solo compras", "max_por_sector": 1, "incluir_indices": False,
            "filas": [{"Ticker": "NVDA", "Sector": "Tecnología", "Veredicto": "COMPRA", "Confluencia": 6.0, "Precio": 100.0}],
            "gestion": {"capital": 1000.0},
        }  # fmt: skip
        capturas_portafolio.guardar(captura)
        # Este tiene una posición abierta: se queda.
        suyo = capturas_portafolio.guardar(captura)["id"]
        self._guardar(_abierta("a"), _abierta("b", "MSFT"), {**_abierta("c", "NVDA"), "portafolio_id": suyo})
        self._cerrar("a", 120.0)  # +200 → 20.200
        time.sleep(1.05)
        self.assertEqual(self.client.post("/api/capital/movimientos", json={"tipo": "deposito", "monto": 100}).status_code, 200)
        time.sleep(1.05)
        punto = datetime.now(TZ_NY).isoformat(timespec="seconds")
        time.sleep(1.05)
        self._cerrar("b", 110.0)  # +100 → 20.400
        time.sleep(1.05)
        r = self.client.post("/api/capital/movimientos", json={"tipo": "reinicio", "capital": 20300, "desde": punto, "borrar_antes": True})
        self.assertEqual(r.status_code, 200, r.text)
        b = r.json()["borrado"]
        self.assertEqual((b["operaciones"], b["movimientos"]), (1, 1))
        self.assertEqual((b["portafolios"], len(b["con_abiertas"])), (1, 1))
        self.assertEqual([c["id"] for c in capturas_portafolio.listar()], [suyo])
        # Solo queda el reinicio; el capital no cambia por borrar; la abierta sigue.
        self.assertEqual([m["tipo"] for m in r.json()["movimientos"]], ["reinicio"])
        self.assertEqual(r.json()["capital"], 20400.0)
        ids = {p["id"] for p in PositionManager.cargar_posiciones()}
        self.assertEqual(ids, {"b", "c"})
        d = self._diario()
        self.assertEqual([(p["etiqueta"], p["capital"]) for p in d["curva"]], [("Inicio", 20300.0), ("#1 MSFT", 20400.0)])

    def test_lo_que_nadie_apunto_se_apunta_sin_tocar_el_capital(self):
        self._guardar(_abierta("a"), _abierta("b", "MSFT"))
        self._cerrar("a", 120.0)  # +200 → 20.200
        self.assertEqual(self.client.put("/api/ajustes", json={"compartidos": {"capital": 20100}}).status_code, 200)
        self._cerrar("b", 140.0)  # +400 → 20.500
        self.assertEqual(self.client.put("/api/ajustes", json={"compartidos": {"capital": 20450}}).status_code, 200)
        r = self.client.get("/api/capital/movimientos").json()
        huecos = r["sin_apuntar"]
        self.assertEqual([h["monto"] for h in huecos], [-100.0, -50.0])
        self.assertIsNotNone(huecos[0]["hasta"])
        self.assertIsNone(huecos[1]["hasta"])
        # Un retiro no puede explicar una subida ni un depósito una bajada.
        mal = self.client.post("/api/capital/movimientos/apuntar", json={"desde": huecos[0]["desde"], "tipo": "deposito"})
        self.assertEqual(mal.status_code, 422, mal.text)
        # 📝 Apuntados: el capital no cambia y la curva los nombra en vez de «⚖️ Ajuste».
        ok = self.client.post("/api/capital/movimientos/apuntar", json={"desde": huecos[0]["desde"], "tipo": "retiro", "nota": "comisión"})
        self.assertEqual(ok.status_code, 200, ok.text)
        self.assertTrue(ok.json()["movimiento"]["apuntado"])
        self.assertEqual(self.client.post("/api/capital/movimientos/apuntar", json={"desde": huecos[1]["desde"], "tipo": "ajuste"}).status_code, 200)
        self.assertEqual(self._capital(), 20450.0)
        self.assertEqual(self.client.get("/api/capital/movimientos").json()["sin_apuntar"], [])
        d = self._diario()
        etiquetas = [p["etiqueta"] for p in d["curva"]]
        self.assertNotIn("⚖️ Ajuste", etiquetas)
        self.assertIn("💸 Retiro", etiquetas)
        self.assertEqual(d["curva"][-1]["capital"], 20450.0)
        # Dos veces el mismo, no: ya está explicado.
        otra = self.client.post("/api/capital/movimientos/apuntar", json={"desde": huecos[0]["desde"], "tipo": "retiro"})
        self.assertEqual(otra.status_code, 422, otra.text)
        # Borrar uno apuntado tampoco toca el capital: vuelve a faltar por explicar.
        retiro = next(m for m in self.client.get("/api/capital/movimientos").json()["movimientos"] if m["tipo"] == "retiro")
        self.assertEqual(self.client.delete(f"/api/capital/movimientos/{retiro['id']}").status_code, 200)
        self.assertEqual(self._capital(), 20450.0)
        self.assertEqual([h["monto"] for h in self.client.get("/api/capital/movimientos").json()["sin_apuntar"]], [-100.0])

    def test_filtros_que_dejan_cierres_fuera(self):
        self._guardar(_abierta("a"), _abierta("b", "MSFT"), _abierta("c"), _abierta("f", "NVDA", ficticia=True))
        self._cerrar("a", 120.0)  # +200 → 20.200
        self.client.put("/api/ajustes", json={"compartidos": {"capital": 25200}})  # metes 5.000
        self._cerrar("b", 90.0)  # −100 → 25.100
        self._cerrar("c", 105.0)  # +50 → 25.150
        self._cerrar("f", 150.0)
        todo = self._diario(tipo="Solo reales")
        self.assertEqual([p["capital"] for p in todo["curva"]], [20000.0, 20200.0, 25200.0, 25100.0, 25150.0])
        # Un filtro que las incluye todas no cambia nada.
        igual = self._diario(tipo="Solo reales", tickers=["AAPL", "MSFT"])
        self.assertEqual((igual["curva"], igual["capital"]), (todo["curva"], todo["capital"]))
        # Sin MSFT: su pérdida no baja la curva y lo que metiste antes de ella no se pierde.
        f = self._diario(tickers="AAPL")
        self.assertEqual([p["capital"] for p in f["curva"]], [20000.0, 20200.0, 25200.0, 25250.0])
        self.assertIn("⚖️ Ajuste: +$5,000.00", f["curva"][2]["detalle"])
        self.assertEqual(f["curva"][3]["acumulado_pct"], f["capital"]["pct"])
        self.assertIn("+$250.00 con estas operaciones", f["capital"]["detalle"])
        # Solo una ficticia: el capital es el de ahora y no se le atribuye nada.
        n = self._diario(tickers="NVDA")
        self.assertEqual((n["capital"]["valor"], n["capital"]["pct"]), ("$25,150.00", None))
        self.assertNotIn("capital", n["curva"][0])

    def test_rellenar_cierres_anteriores(self):
        viejas = (
            _cerrada("s1", "SMCI", "2026-12-21T12:15:00-05:00", 164.97),
            _cerrada("s2", "SMCI", "2026-12-21T12:16:00-05:00", 203.76),
            _cerrada("o", "ORCL", "2026-12-22T14:00:00-05:00", 96.14),
        )
        for incluye, antes_orcl, final in ((False, 20000.0, 20096.14), (True, 19903.86, 20000.0)):
            with self.subTest(incluye=incluye):
                self.client.put("/api/ajustes", json={"compartidos": {"capital": 20000}})
                self._guardar(*viejas)
                self.assertEqual(
                    self._diario()["capital"]["pendiente"], {"n": 3, "capital": 20000.0, "ticker": "ORCL", "pnl": 96.14}
                )
                self.assertNotIn("capital_cierre", self._pos("o"), "mirar no guarda nada")
                r = self.client.post("/api/posiciones/cerradas/rellenar-capital", json={"incluye_ultimo": incluye})
                self.assertEqual(r.status_code, 200, r.text)
                self.assertEqual(self._pos("o")["capital_cierre"]["antes"], antes_orcl)
                self.assertEqual(self._pos("s1")["capital_cierre"]["antes"], round(antes_orcl - 368.73, 2))
                self.assertEqual(self._capital(), final)
                d = self._diario()["capital"]
                self.assertIsNone(d["pendiente"])
                self.assertNotIn("ajustaste", d["detalle"])
        r = self.client.post("/api/posiciones/cerradas/rellenar-capital", json={"incluye_ultimo": True})
        self.assertEqual(r.status_code, 422, "solo se hace una vez")

    def test_rellenar_despues_de_un_cierre_nuevo(self):
        self._guardar(_cerrada("v", "ORCL", "2026-12-17T14:00:00-05:00", 100.0), _abierta("a"))
        self._cerrar("a", 105.0)
        self.assertEqual(self._diario()["capital"]["pendiente"]["capital"], 20000.0)
        self.client.post("/api/posiciones/cerradas/rellenar-capital", json={"incluye_ultimo": False})
        self.assertEqual(self._pos("v")["capital_cierre"]["antes"], 20000.0)
        self.assertEqual(self._pos("a")["capital_cierre"]["antes"], 20100.0)
        self.assertEqual(self._capital(), 20150.0)

    def test_un_cierre_no_provoca_el_resumen_pero_si_recalcula_el_radar(self):
        self._guardar(_abierta("a"))
        foto = motor_estado.leer_foto_config()
        foto["params"]["ntfy_marcos_vigilados"] = ["5m"]
        motor_estado.guardar_foto_config(foto)
        self._cerrar("a", 110.0)
        nueva = motor_estado.leer_foto_config()
        self.assertNotEqual(nueva["firma_eval"], foto["firma_eval"], "las acciones se calculan con el capital nuevo")
        # Firma con la que se decide el resumen de «cambiaste los ajustes» de cada marco, y la de a quién se avisa.
        self.assertEqual(
            ciclo_vivo.evaluacion_de_marco(nueva["params"], nueva, "5m")[2],
            ciclo_vivo.evaluacion_de_marco(foto["params"], foto, "5m")[2],
        )
        self.assertEqual(ciclo_vivo.firma_notificaciones(nueva), ciclo_vivo.firma_notificaciones(foto))

    def test_limite_diario_se_mide_con_el_capital_del_inicio_del_dia(self):
        hoy = PositionManager.ahora_ny().replace(microsecond=0).isoformat()
        cerradas = [_cerrada("a", "AAPL", hoy, -390.0, capital_cierre={"antes": 20000.0, "ts": hoy})]
        lim = PositionManager.evaluar_limite_perdida_diaria(
            [], cerradas, capital_cuenta=19610.0, activo=True, tipo_limite="%", valor_limite=2.0
        )
        self.assertEqual(lim["limite_usd"], 400.0)

    def test_restablecer_y_exportar_conservan_el_capital(self):
        self._guardar(_abierta("a"))
        self._cerrar("a", 110.0)
        r = self.client.post("/api/ajustes/restablecer", json={"confirmar": True, "conservar_tickers": True})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self._capital(), 20100.0)
        csv = self.client.get("/api/datos/exportar", params={"secciones": "diario"}).text
        self.assertRegex(csv, r'""capital_cierre"": \{""antes"": 20000\.0')
        self.assertIsNone(capital_cuenta.crecimiento([], []))


if __name__ == "__main__":
    unittest.main()
