"""Pruebas de 🔧 Ajustes Avanzados por marco desde la app React (`GET /api/ajustes/avanzados/{marco}` y
`PUT /api/ajustes` con `avanzados`), con datos temporales aislados."""
from __future__ import annotations

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from api.main import app
from nucleo import ajustes_avanzados, config_escritura, config_persistencia, motor_estado
from nucleo.config_por_marco import _igual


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


_JSON = {"Content-Type": "application/json", "Origin": "http://127.0.0.1:8600"}


class TestApiAjustesAvanzados(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._env = patch.dict(os.environ, _env_aislado(Path(self._tmp.name)), clear=False)
        self._env.start()
        self.client = TestClient(app)
        cfg = config_persistencia.cargar_configuracion()
        cfg["marco"] = "4h"
        # Cada marco con sus propios ajustes ya guardados (como los deja Streamlit).
        for m in config_escritura.MARCOS:
            ajustes_avanzados.aplicar_a_config(cfg, m, {}, marco_vigente="4h")
        config_persistencia.guardar_configuracion(cfg)
        self.inicial = config_persistencia.cargar_configuracion()
        params = dict(self.inicial)
        params["riesgo_pct"] = float(params["riesgo_pct"]) / 100.0
        motor_estado.guardar_foto_config({"params": params, "estado_ui": {}, "firma_eval": "firma-vieja"})

    def tearDown(self):
        self._env.stop()
        self._tmp.cleanup()

    def _put(self, avanzados, marco, origen="http://127.0.0.1:8600"):
        return self.client.put(
            "/api/ajustes", json={"avanzados": avanzados, "marco_avanzados": marco}, headers={**_JSON, "Origin": origen}
        )

    def test_lee_los_valores_del_marco(self):
        r = self.client.get("/api/ajustes/avanzados/15m")
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertEqual(d["marco_vigente"], "4h")
        self.assertEqual(d["marcos_superiores"], ["1h", "4h"])
        self.assertEqual(set(d["valores"]), set(ajustes_avanzados.CAMPOS))
        self.assertEqual(self.client.get("/api/ajustes/avanzados/2h").status_code, 404)

    def test_otro_marco_no_toca_los_demas_ni_el_primer_nivel(self):
        r = self._put({"usar_umbral_personalizado": True, "umbral_veredicto": 5.25, "chasing_chop_activo": False}, "1h")
        self.assertEqual(r.status_code, 200, r.text)
        d = config_persistencia.cargar_configuracion()
        for k, v in self.inicial.items():
            if k not in ("config_por_marco", "eval_por_marco"):
                self.assertTrue(_igual(v, d.get(k)), k)
        for m in config_escritura.MARCOS:
            if m != "1h":
                self.assertEqual(d["config_por_marco"][m], self.inicial["config_por_marco"][m])
                self.assertEqual(d["eval_por_marco"][m], self.inicial["eval_por_marco"][m])
        guardado = d["config_por_marco"]["1h"]
        self.assertEqual(guardado["umbral_veredicto"], 5.25)
        self.assertTrue(guardado["filtro_anti_chasing"])  # la casilla se conserva con el maestro apagado
        motor = d["eval_por_marco"]["1h"]["params"]
        self.assertEqual(motor["umbral_veredicto"], 5.25)
        self.assertFalse(motor["filtro_anti_chasing"])
        self.assertTrue(motor["filtro_anti_chasing_guardado"])
        foto = motor_estado.leer_foto_config()
        self.assertEqual(foto["params"]["eval_por_marco"]["1h"]["params"]["umbral_veredicto"], 5.25)
        self.assertEqual(foto["params"]["umbral_veredicto"], self.inicial["umbral_veredicto"])

    def test_marco_vigente_actualiza_primer_nivel_foto_y_estado(self):
        r = self._put({"peso_flujo": 0.35, "modo_busqueda_1d": "A favor de 1D", "usar_umbral_personalizado": False, "umbral_veredicto": 3.0}, "4h")
        self.assertEqual(r.status_code, 200, r.text)
        d = config_persistencia.cargar_configuracion()
        self.assertEqual(d["peso_flujo"], 0.35)
        self.assertEqual(d["umbral_veredicto"], 3.0)  # el archivo guarda la posición del slider
        foto = motor_estado.leer_foto_config()
        self.assertEqual(foto["params"]["umbral_veredicto"], ajustes_avanzados.UMBRAL_CONFLUENCIA_DEFAULT)
        self.assertEqual(foto["params"]["umbral_slider_guardado"], 3.0)
        self.assertEqual(foto["estado_ui"]["slider_peso_flujo"], 0.35)
        self.assertEqual(foto["estado_ui"]["modo_busqueda_1d_radio"], "A favor de 1D")
        self.assertNotEqual(foto["firma_eval"], "firma-vieja")
        self.assertTrue(motor_estado.leer_id_config_externa())

    def test_errores_y_origen(self):
        r = self._put({"umbral_veredicto": 5.1, "foo": 1}, "2h")
        self.assertEqual(r.status_code, 422)
        errores = r.json()["detail"]["errores"]
        self.assertEqual(set(errores), {"umbral_veredicto", "foo", "marco_avanzados"})
        self.assertEqual(self._put({"peso_flujo": 0.3}, "5m", origen="http://otra-web.com").status_code, 403)
        self.assertEqual(config_persistencia.cargar_configuracion(), self.inicial)


if __name__ == "__main__":
    unittest.main()
