"""Pruebas de 👁️ Vistas, 🔔 Notificaciones por marco, 🎯 Alertas y 📹 Registro de Señales desde la API."""
from __future__ import annotations

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
import pandas as pd

from api.lectura_segura import limpiar_cache_paquete
from api.main import app
from nucleo import ciclo_vivo, config_persistencia, motor_estado, ntfy_estado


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


_H = {"Origin": "http://127.0.0.1:8600", "Content-Type": "application/json"}


def _publicar_paquete_precio(ticker: str = "NVDA", precio: float = 120.0) -> None:
    idx = pd.date_range("2026-04-15 09:30", periods=5, freq="5min", tz="America/New_York")
    df_5m = pd.DataFrame(
        {
            "Open": [precio - 1.0] * 5,
            "High": [precio + 2.0] * 5,
            "Low": [precio - 2.0] * 5,
            "Close": [precio] * 5,
            "Volume": [10000] * 5,
            "VWAP": [precio - 1.5] * 5,
            "EMA_9": [precio + 1.2] * 5,
            "EMA_21": [precio - 2.5] * 5,
        },
        index=idx,
    )
    motor_estado.publicar_datos_vivo(
        {
            "id": "paq-alertas-1",
            "slot": 1,
            "config": ["10d", False, True],
            "tickers": [ticker],
            "intra": {ticker: {"5m": df_5m}},
            "diario": {},
            "bloque_diario": 1,
            "descargado_en": 1700000000.0,
        }
    )
    limpiar_cache_paquete()


class TestApiAjustesNotificacionesYAlertas(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._env = patch.dict(os.environ, _env_aislado(Path(self._tmp.name)), clear=False)
        self._env.start()
        limpiar_cache_paquete()
        self.client = TestClient(app)
        cfg = config_persistencia.cargar_configuracion()
        cfg["marco"] = "5m"
        cfg["tickers"] = ["NVDA", "AAPL", "SPY"]
        cfg["ntfy_tema"] = "secreto-no-exponer-123"
        config_persistencia.guardar_configuracion(cfg)
        params = dict(cfg)
        params["riesgo_pct"] = float(params["riesgo_pct"]) / 100.0
        motor_estado.guardar_foto_config({"params": params, "estado_ui": {}, "firma_eval": "firma-1"})

    def tearDown(self):
        limpiar_cache_paquete()
        self._env.stop()
        self._tmp.cleanup()

    def test_notificaciones_lee_sin_secreto_y_guarda_por_marco_y_motor(self):
        r = self.client.get("/api/ajustes/notificaciones/1h")
        self.assertEqual(r.status_code, 200, r.text)
        self.assertNotIn("secreto-no-exponer-123", r.text)
        d = r.json()
        self.assertTrue(d["ntfy_tema_configurado"])
        self.assertEqual(d["marco"], "1h")
        self.assertEqual(self.client.get("/api/ajustes/notificaciones/2h").status_code, 404)

        firma_antes = ciclo_vivo.firma_notificaciones(motor_estado.leer_foto_config())

        r_put = self.client.put(
            "/api/ajustes",
            json={
                "compartidos": {
                    "ntfy_marcos_vigilados": ["5m", "1h"],
                    "ntfy_mov_pct": {"1h": 3.5},
                    "ntfy_pos_alcance": "Activos específicos",
                    "ntfy_pos_tickers": ["nvda"],
                },
                "notificaciones": {
                    "ntfy_alertar_senales": True,
                    "ntfy_alcance": "Activos específicos",
                    "ntfy_reglas_tickers": {"NVDA": "Solo COMPRA", "AAPL": "Solo VENTA"},
                    "ntfy_mov_activo": True,
                    "ntfy_mov_direccion": "Solo subidas",
                },
                "marco_notificaciones": "1h",
            },
            headers=_H,
        )
        self.assertEqual(r_put.status_code, 200, r_put.text)
        cfg = config_persistencia.cargar_configuracion()
        self.assertEqual(cfg["ntfy_tema"], "secreto-no-exponer-123")
        self.assertEqual(cfg["ntfy_marcos_vigilados"], ["5m", "1h"])
        self.assertEqual(cfg["ntfy_mov_pct"]["1h"], 3.5)
        self.assertIn("1h", cfg["ntfy_mov_marcos"])
        self.assertEqual(cfg["ntfy_por_marco"]["1h"]["ntfy_reglas_tickers"], {"NVDA": "Solo COMPRA", "AAPL": "Solo VENTA"})
        self.assertEqual(cfg["ntfy_por_marco"]["1h"]["ntfy_tickers_especificos"], ["NVDA", "AAPL"])
        # El primer nivel (marco vigente 5m) no fue pisado por 1h.
        self.assertNotEqual(cfg["ntfy_alcance"], "Activos específicos")

        firma_despues = ciclo_vivo.firma_notificaciones(motor_estado.leer_foto_config())
        self.assertNotEqual(firma_antes, firma_despues)

    def _put(self, **cuerpo):
        r = self.client.put("/api/ajustes", json=cuerpo, headers=_H)
        self.assertEqual(r.status_code, 200, r.text)

    def _pantalla(self, marco: str) -> dict:
        return self.client.get(f"/api/ajustes/notificaciones/{marco}").json()["marco_valores"]

    def _motor(self, marco: str) -> dict:
        return ciclo_vivo.params_notif_de_marco(motor_estado.leer_foto_config()["params"], marco)

    def test_vigilar_un_marco_nunca_abierto_avisa_de_lo_que_ensena_la_pantalla(self):
        class Notificador:
            medidos: list = []

            def procesar_movimientos_fuertes(self, _datos, params):
                self.medidos.append(params["ntfy_mov_marcos"])
                return 0

        self._put(
            compartidos={"ntfy_marcos_vigilados": ["5m"]},
            notificaciones={"ntfy_mov_activo": True},
            marco_notificaciones="5m",
        )
        self.assertTrue(self._pantalla("1h")["ntfy_alertar_senales"])
        self._put(compartidos={"ntfy_marcos_vigilados": ["5m", "1h"]})
        self.assertFalse(self._pantalla("1h")["ntfy_mov_activo"])
        self.assertTrue(self._pantalla("1h")["ntfy_alertar_senales"])
        foto = motor_estado.leer_foto_config()["params"]
        ciclo_vivo.avisar_movimientos(Notificador(), foto, {})
        # Una configuración de antes, sin entrada propia de 1h, también.
        antigua = {**foto, "ntfy_por_marco": {"5m": foto["ntfy_por_marco"]["5m"]}}
        ciclo_vivo.avisar_movimientos(Notificador(), antigua, {})
        self.assertEqual(Notificador.medidos, [["5m"], ["5m"]])

    def test_un_marco_vigilado_no_cambia_al_ver_otro(self):
        cfg = config_persistencia.cargar_configuracion()
        cfg["ntfy_marcos_vigilados"] = ["5m", "1h"]
        cfg["ntfy_por_marco"] = {"4h": {"ntfy_alcance": "Solo favoritos", "ntfy_alertar_senales": False}}
        config_persistencia.guardar_configuracion(cfg)
        antes = self._pantalla("1h")
        r = self.client.put("/api/ajustes/marco", json={"marco": "4h"}, headers=_H)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self._pantalla("4h")["ntfy_alcance"], "Solo favoritos")
        self.assertEqual(self._pantalla("1h"), antes)
        for clave, valor in antes.items():
            self.assertEqual(self._motor("1h")[clave], valor, clave)

    def test_copiar_un_marco_nunca_abierto_no_apaga_las_senales(self):
        self._put(compartidos={"ntfy_marcos_vigilados": ["5m"]})
        r = self.client.post("/api/ajustes/copiar-marco", json={"origen": "1h", "destino": "5m"}, headers=_H)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertTrue(self._pantalla("5m")["ntfy_alertar_senales"])
        self.assertTrue(self._motor("5m")["ntfy_alertar_senales"])

    def test_vistas_y_grabacion_en_compartidos(self):
        r = self.client.put(
            "/api/ajustes",
            json={
                "compartidos": {
                    "vistas": {"metricas": False, "ocultar_favoritos": True},
                    "grabar_senales": True,
                    "grabar_direccion": "Compras",
                    "grabar_vivo_alcance": "Activos específicos",
                    "grabar_vivo_tickers": ["nvda", "aapl"],
                }
            },
            headers=_H,
        )
        self.assertEqual(r.status_code, 200, r.text)
        cfg = config_persistencia.cargar_configuracion()
        self.assertFalse(cfg["vistas"]["metricas"])
        self.assertTrue(cfg["vistas"]["ocultar_favoritos"])
        self.assertTrue(cfg["vistas"]["ticker"])  # conserva las demás vistas
        self.assertTrue(cfg["grabar_senales"])
        self.assertEqual(cfg["grabar_direccion"], "Compras")
        self.assertEqual(cfg["grabar_vivo_tickers"], ["NVDA", "AAPL"])

    def test_crud_alertas_precio_y_niveles_rapidos(self):
        _publicar_paquete_precio("NVDA", 120.0)
        r_get = self.client.get("/api/ajustes/alertas?ticker=NVDA&marco=5m")
        self.assertEqual(r_get.status_code, 200, r_get.text)
        d = r_get.json()
        self.assertEqual(d["precio_actual"], 120.0)
        self.assertTrue(len(d["niveles_rapidos"]) >= 1)

        # Rechaza alerta que ya se cumple (120 >= 115)
        r_bad = self.client.post(
            "/api/ajustes/alertas",
            json={"ticker": "NVDA", "condicion": ">=", "precio_objetivo": 115.0},
            headers=_H,
        )
        self.assertEqual(r_bad.status_code, 422)

        # Crea alerta válida (120 < 125)
        r_ok = self.client.post(
            "/api/ajustes/alertas",
            json={"ticker": "NVDA", "condicion": ">=", "precio_objetivo": 125.0, "nivel": "EMA 9"},
            headers=_H,
        )
        self.assertEqual(r_ok.status_code, 200, r_ok.text)
        aid = r_ok.json()["alerta"]["id"]

        # Duplicado con nivel rápido se rechaza
        r_dup = self.client.post(
            "/api/ajustes/alertas",
            json={"ticker": "NVDA", "condicion": ">=", "precio_objetivo": 125.0, "nivel": "EMA 9"},
            headers=_H,
        )
        self.assertEqual(r_dup.status_code, 422)

        # Editar alerta activa manteniendo pausada (permite precio que ya cumple)
        r_ed = self.client.patch(
            f"/api/ajustes/alertas/{aid}",
            json={"condicion": ">=", "precio_objetivo": 110.0, "mantener_pausada": True},
            headers=_H,
        )
        self.assertEqual(r_ed.status_code, 200, r_ed.text)
        self.assertIn(aid, motor_estado.leer_foto_config().get("alertas_pausadas_ids", []))

        # Simular disparada y reactivarla cuando ya no cumple
        cfg = config_persistencia.cargar_configuracion()
        alerta = cfg["alertas_precio_activas"].pop()
        alerta["precio_objetivo"] = 130.0
        alerta["disparada_en"] = "2026-04-15 10:00 NY"
        cfg["alertas_precio_disparadas"] = [alerta]
        config_persistencia.guardar_configuracion(cfg)

        with patch.object(ntfy_estado, "olvidar_alerta_precio") as mock_olv:
            r_re = self.client.post(f"/api/ajustes/alertas/{aid}/reactivar", json={}, headers=_H)
            self.assertEqual(r_re.status_code, 200, r_re.text)
            mock_olv.assert_called_once_with(aid)

        cfg2 = config_persistencia.cargar_configuracion()
        self.assertEqual(len(cfg2["alertas_precio_activas"]), 1)
        self.assertEqual(len(cfg2["alertas_precio_disparadas"]), 0)

        # Borrar alerta
        r_del = self.client.delete(
            f"/api/ajustes/alertas/{aid}",
            headers={"Origin": "http://127.0.0.1:8600"},
        )
        self.assertEqual(r_del.status_code, 200, r_del.text)
        self.assertEqual(len(config_persistencia.cargar_configuracion()["alertas_precio_activas"]), 0)


if __name__ == "__main__":
    unittest.main()
