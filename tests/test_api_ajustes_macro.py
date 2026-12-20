"""Pruebas de 🌐 Contexto Macro y Eventos desde la app React (`GET /api/ajustes/macro` y `PUT /api/ajustes`),
con datos temporales aislados."""
from __future__ import annotations

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from api.main import app
from nucleo import config_persistencia, motor_estado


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


_H = {"Origin": "http://127.0.0.1:8600"}


class TestApiAjustesMacro(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._env = patch.dict(os.environ, _env_aislado(Path(self._tmp.name)), clear=False)
        self._env.start()
        self.client = TestClient(app)
        cfg = config_persistencia.cargar_configuracion()
        cfg["tickers_pausa_noticia"] = "aapl; NVDA, aapl"
        config_persistencia.guardar_configuracion(cfg)
        self.inicial = config_persistencia.cargar_configuracion()
        params = dict(self.inicial)
        params["riesgo_pct"] = float(params["riesgo_pct"]) / 100.0
        motor_estado.guardar_foto_config({"params": params, "estado_ui": {}, "firma_eval": "firma-vieja"})

    def tearDown(self):
        self._env.stop()
        self._tmp.cleanup()

    def test_lee_lo_guardado(self):
        d = self.client.get("/api/ajustes/macro").json()
        self.assertEqual(d["valores"]["tickers_pausa_noticia"], ["AAPL", "NVDA"])
        self.assertIn("Personalizado", d["escenas"])
        self.assertTrue(d["valores"]["eventos_macro"])
        self.assertTrue(d["hora_ny"].endswith("NY"))

    def test_escena_fija_entorno_y_direccion(self):
        r = self.client.put(
            "/api/ajustes",
            json={"compartidos": {"escena_macro": "Mercado defensivo", "modo_macro": "RIESGO_ON", "tickers_pausa_noticia": ["spy", "qqq"]}},
            headers=_H,
        )
        self.assertEqual(r.status_code, 200, r.text)
        d = config_persistencia.cargar_configuracion()
        self.assertEqual((d["escena_macro"], d["modo_macro"], d["sesgo_macro"]), ("Mercado defensivo", "RIESGO_OFF", "BAJISTA"))
        self.assertEqual(d["tickers_pausa_noticia"], "SPY, QQQ")
        foto = motor_estado.leer_foto_config()
        self.assertEqual(foto["params"]["modo_macro"], "RIESGO_OFF")
        self.assertNotEqual(foto["firma_eval"], "firma-vieja")

    def test_personalizado_y_eventos(self):
        eventos = [
            {"activo": True, "hora_ny": "10:00", "evento": "CPI", "impacto": "medio", "activos": "spy, qqq", "todo_el_dia": False},
            {"activo": False, "hora_ny": "", "evento": "", "impacto": "", "activos": "", "todo_el_dia": False},
        ]
        r = self.client.put(
            "/api/ajustes",
            json={"compartidos": {"escena_macro": "Personalizado", "modo_macro": "RIESGO_ON", "sesgo_macro": "BAJISTA", "eventos_macro": eventos}},
            headers=_H,
        )
        self.assertEqual(r.status_code, 200, r.text)
        d = config_persistencia.cargar_configuracion()
        self.assertEqual((d["modo_macro"], d["sesgo_macro"]), ("RIESGO_ON", "BAJISTA"))
        self.assertEqual(
            d["eventos_macro"],
            [{"activo": True, "hora_ny": "10:00", "evento": "CPI", "impacto": "MEDIO", "activos": "SPY, QQQ", "todo_el_dia": False}],
        )

    def test_errores(self):
        r = self.client.put(
            "/api/ajustes",
            json={"compartidos": {"ventana_macro_min": 7, "mult_evento_macro": 1.5, "escena_macro": "Luna", "eventos_macro": [{"hora_ny": "25:00"}]}},
            headers=_H,
        )
        self.assertEqual(r.status_code, 422)
        self.assertEqual(set(r.json()["detail"]["errores"]), {"ventana_macro_min", "mult_evento_macro", "escena_macro", "eventos_macro"})
        self.assertEqual(config_persistencia.cargar_configuracion(), self.inicial)


if __name__ == "__main__":
    unittest.main()
