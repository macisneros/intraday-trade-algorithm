"""💰 Capital de la cuenta: cada cierre real lo guarda y le suma su resultado (nucleo/capital_cuenta.py)."""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from api.main import app
from nucleo import capital_cuenta, ciclo_vivo, config_escritura, config_persistencia, motor_estado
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
        self.assertIn("Antes metiste o ajustaste +$19,800.00", d["curva"][2]["detalle"])
        # El globo de cada punto: % del cierre (sobre lo invertido) y % de la cuenta, que acaba en el de la tarjeta.
        self.assertIn("PnL: +$200.00 (+20.00%)", d["curva"][1]["detalle"])
        self.assertEqual([p.get("acumulado_pct") for p in d["curva"]], [None, "+1.00%", "+2.01%"])
        self.assertFalse(d["capital"]["parcial"])
        # Con filtro de activo, el % y la curva son los de esas operaciones, sobre el capital que había.
        f = self._diario(tickers="MSFT")
        self.assertEqual((f["capital"]["valor"], f["capital"]["pct"], f["capital"]["parcial"]), ("$40,400.00", "+1.00%", True))
        self.assertEqual(f["capital"]["detalle"], "+$400.00 con estas operaciones · toda la cuenta: +2.01%")
        self.assertEqual([p["capital"] for p in f["curva"]], [40000.0, 40400.0])
        self.assertIn("PnL: +$400.00 (+40.00%)", f["curva"][1]["detalle"])

    def test_filtros_que_dejan_cierres_fuera(self):
        self._guardar(_abierta("a"), _abierta("b", "MSFT"), _abierta("c"), _abierta("f", "NVDA", ficticia=True))
        self._cerrar("a", 120.0)  # +200 → 20.200
        self.client.put("/api/ajustes", json={"compartidos": {"capital": 25200}})  # metes 5.000
        self._cerrar("b", 90.0)  # −100 → 25.100
        self._cerrar("c", 105.0)  # +50 → 25.150
        self._cerrar("f", 150.0)
        todo = self._diario(tipo="Solo reales")
        self.assertEqual([p["capital"] for p in todo["curva"]], [20000.0, 20200.0, 25100.0, 25150.0])
        # Un filtro que las incluye todas no cambia nada.
        igual = self._diario(tipo="Solo reales", tickers=["AAPL", "MSFT"])
        self.assertEqual((igual["curva"], igual["capital"]), (todo["curva"], todo["capital"]))
        # Sin MSFT: su pérdida no baja la curva y lo que metiste antes de ella no se pierde.
        f = self._diario(tickers="AAPL")
        self.assertEqual([p["capital"] for p in f["curva"]], [20000.0, 20200.0, 25250.0])
        self.assertIn("Antes metiste o ajustaste +$5,000.00", f["curva"][2]["detalle"])
        self.assertEqual(f["curva"][2]["acumulado_pct"], f["capital"]["pct"])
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
