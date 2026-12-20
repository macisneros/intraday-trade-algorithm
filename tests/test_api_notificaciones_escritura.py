"""Pruebas de escritura de notificaciones (`POST /api/notificaciones/vistas` y `/borrar`) aisladas."""
from __future__ import annotations

import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from api.main import app
from nucleo import historial_notificaciones as hist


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


class TestApiNotificacionesEscritura(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._env = patch.dict(os.environ, _env_aislado(Path(self._tmp.name)), clear=False)
        self._env.start()
        self.client = TestClient(app)

    def tearDown(self):
        self._env.stop()
        self._tmp.cleanup()

    def test_marcar_vistas_y_borrar_individual_filtro_y_todas(self):
        ahora = time.time()
        hist.registrar("Warren Strategy · NVDA", "COMPRA en (5m)", "movil", ahora=ahora - 60)
        hist.registrar("Warren Strategy · AAPL", "VENTA en (1h)", "navegador", ahora=ahora - 30)
        hist.registrar("Alerta Precio · MSFT", "Toco 400 (5m)", "movil", ahora=ahora - 10)

        r0 = self.client.get("/api/notificaciones").json()
        self.assertEqual(r0["total_historial"], 3)
        self.assertEqual(r0["no_vistas"], 3)
        ids = [it["id"] for it in r0["items"]]

        # Marcar vistas
        rv = self.client.post("/api/notificaciones/vistas", json={}, headers=_H)
        self.assertEqual(rv.status_code, 200, rv.text)
        self.assertEqual(rv.json()["no_vistas"], 0)
        self.assertEqual(rv.json()["visto_id"], max(ids))

        # Borrar una sola por id (MSFT)
        rb1 = self.client.post("/api/notificaciones/borrar", json={"ids": [ids[0]]}, headers=_H)
        self.assertEqual(rb1.status_code, 200, rb1.text)
        self.assertEqual(rb1.json()["borradas"], 1)
        self.assertEqual(rb1.json()["total_historial"], 2)

        # Borrar filtradas por marco 1h (AAPL)
        rb2 = self.client.post(
            "/api/notificaciones/borrar",
            json={"filtro": {"marcos": ["1h"], "tipos": [], "activos": [], "fecha": "Todas"}},
            headers=_H,
        )
        self.assertEqual(rb2.status_code, 200, rb2.text)
        self.assertEqual(rb2.json()["borradas"], 1)
        self.assertEqual(rb2.json()["total_historial"], 1)

        # Borrar todas hasta el último id visto (NVDA)
        restante = self.client.get("/api/notificaciones").json()["items"][0]["id"]
        rb3 = self.client.post("/api/notificaciones/borrar", json={"hasta_id": restante}, headers=_H)
        self.assertEqual(rb3.status_code, 200, rb3.text)
        self.assertEqual(rb3.json()["total_historial"], 0)

    def test_seguridad_y_validaciones(self):
        r403 = self.client.post(
            "/api/notificaciones/vistas",
            json={},
            headers={"Origin": "https://externo.example", "Content-Type": "application/json"},
        )
        self.assertEqual(r403.status_code, 403)
        r422 = self.client.post("/api/notificaciones/borrar", json={}, headers=_H)
        self.assertEqual(r422.status_code, 422)


if __name__ == "__main__":
    unittest.main()
