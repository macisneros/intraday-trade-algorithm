from __future__ import annotations

import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from api.lectura_segura import limpiar_cache_paquete
from api.main import app
from nucleo import historial_notificaciones as hist, motor_estado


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


class TestApiWebSocket(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self._env_patch = patch.dict(os.environ, _env_aislado(self.base), clear=False)
        self._env_patch.start()
        limpiar_cache_paquete()
        self.client = TestClient(app)

    def tearDown(self):
        limpiar_cache_paquete()
        self._env_patch.stop()
        self._tmp.cleanup()

    def test_ws_sin_motor_envia_conectado_y_responde_ping_sin_crear_db(self):
        with self.client.websocket_connect("/ws/eventos?intervalo_seg=0.05") as ws:
            ev = ws.receive_json()
            self.assertEqual(ev["tipo"], "conectado")
            self.assertFalse(ev["salud"]["activo"])
            self.assertEqual(ev["ultimo_id_notificacion"], 0)
            self.assertIsNone(ev["datos_vivo_id"])

            ws.send_text("ping")
            pong = ws.receive_json()
            self.assertEqual(pong, {"tipo": "pong"})

        self.assertFalse((self.base / ".ntfy" / ".notificaciones.db").exists())

    def test_ws_empuja_notificaciones_cuadro_y_cambio_de_salud(self):
        with self.client.websocket_connect("/ws/eventos?intervalo_seg=0.05") as ws:
            ev0 = ws.receive_json()
            self.assertEqual(ev0["tipo"], "conectado")

            # 1. Nueva notificación en SQLite temporal -> empuje inmediato en el siguiente tick.
            hist.registrar(
                "Warren Strategy · NVDA",
                "COMPRA confirmada (5m)",
                "movil",
                ahora=1776250100.0,
            )
            ev_notif = ws.receive_json()
            self.assertEqual(ev_notif["tipo"], "notificaciones_nuevas")
            self.assertEqual(ev_notif["ultimo_id"], 1)
            self.assertEqual(len(ev_notif["items"]), 1)
            self.assertEqual(ev_notif["items"][0]["activo"], "NVDA")
            self.assertEqual(ev_notif["items"][0]["marco"], "5m")

            # 2. Publicación de nuevo datos_vivo + latido del motor -> cuadro_actualizado y salud_motor.
            ahora = time.time()
            motor_estado.escribir_latido(
                inicio=ahora - 5,
                ultimo_ciclo={"estado": "ok", "marco": "15m", "ts": ahora},
            )
            motor_estado.publicar_datos_vivo(
                {
                    "id": "paq-ws-99",
                    "slot": 99,
                    "config": ["5d", False, True],
                    "tickers": ["NVDA", "SPY"],
                    "intra": {},
                    "diario": {},
                    "bloque_diario": 2,
                    "descargado_en": ahora,
                }
            )
            eventos_recibidos = {}
            for _ in range(2):
                ev = ws.receive_json()
                eventos_recibidos[ev["tipo"]] = ev

            self.assertIn("cuadro_actualizado", eventos_recibidos)
            self.assertEqual(eventos_recibidos["cuadro_actualizado"]["datos_id"], "paq-ws-99")
            self.assertEqual(eventos_recibidos["cuadro_actualizado"]["marco_publicado"], "15m")

            self.assertIn("salud_motor", eventos_recibidos)
            self.assertTrue(eventos_recibidos["salud_motor"]["activo"])
            self.assertTrue(eventos_recibidos["salud_motor"]["sano"])


if __name__ == "__main__":
    unittest.main()
