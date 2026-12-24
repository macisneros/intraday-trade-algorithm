"""Pruebas de la escritura de ajustes desde la app React (`PUT /api/ajustes`) con datos temporales aislados."""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from api.main import app
from nucleo import config_escritura, config_persistencia, motor_estado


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


class TestApiAjustes(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self._env_patch = patch.dict(os.environ, _env_aislado(self.base), clear=False)
        self._env_patch.start()
        self.client = TestClient(app)
        # Configuración de partida: la de por defecto con ajustes por marco ya guardados y el marco 4h a la vista.
        cfg = config_persistencia.cargar_configuracion()
        cfg["marco"] = "4h"
        cfg["ntfy_tema"] = "tema-secreto-no-debe-salir"
        stop = {k: cfg[k] for k in ("ratio_rr", "metodo_sl", "mult_atr_sl", "piso_sl_pct", "piso_sl_valor")}
        cfg["config_por_marco"] = {m: dict(stop) for m in config_escritura.MARCOS}
        cfg["eval_por_marco"] = {m: {"params": dict(stop), "estado_ui": {}} for m in config_escritura.MARCOS}
        config_persistencia.guardar_configuracion(cfg)
        self.cfg_inicial = config_persistencia.cargar_configuracion()

    def tearDown(self):
        self._env_patch.stop()
        self._tmp.cleanup()

    def _guardar_foto(self):
        params = dict(self.cfg_inicial)
        params["riesgo_pct"] = float(params["riesgo_pct"]) / 100.0
        foto = {"params": params, "estado_ui": {}, "firma_eval": "firma-vieja", "ntfy_tema": "x"}
        self.assertTrue(motor_estado.guardar_foto_config(foto))

    def test_el_radar_se_puede_quedar_sin_activos(self):
        self._guardar_foto()
        with patch("api.rutas.ajustes._lanzar_recarga_velas_si_motor_detenido", return_value=False):
            r = self.client.put("/api/ajustes", headers=_JSON, content=json.dumps({"compartidos": {"tickers": []}}))
            self.assertEqual(r.status_code, 200, r.text)
            # Guardado de verdad: no vuelve la lista por defecto al releerlo ni al restablecer lo demás.
            self.assertEqual(config_persistencia.cargar_configuracion()["tickers"], [])
            self.assertEqual(motor_estado.leer_foto_config()["params"]["tickers"], [])
            config_escritura.restablecer_valores_por_defecto(conservar_tickers=True)
            self.assertEqual(config_persistencia.cargar_configuracion()["tickers"], [])

    def test_lo_que_sale_del_radar_deja_de_ser_favorito(self):
        cfg = config_persistencia.cargar_configuracion()
        cfg.update(tickers=["NVDA", "AAPL", "SMCI"], favoritos_ejecucion=["SMCI", "NVDA"])
        config_persistencia.guardar_configuracion(cfg)
        self.cfg_inicial = config_persistencia.cargar_configuracion()
        self._guardar_foto()

        def poner(**comp):
            with patch("api.rutas.ajustes._lanzar_recarga_velas_si_motor_detenido", return_value=False):
                r = self.client.put("/api/ajustes", headers=_JSON, content=json.dumps({"compartidos": comp}))
            self.assertEqual(r.status_code, 200, r.text)
            favs = config_persistencia.cargar_configuracion()["favoritos_ejecucion"]
            foto = motor_estado.leer_foto_config()
            self.assertEqual(foto["params"].get("favoritos_ejecucion"), favs)
            return favs

        self.assertEqual(poner(tickers=["SMCI", "AAPL", "NVDA"]), ["SMCI", "NVDA"])  # solo cambia el orden
        self.assertEqual(poner(tickers=["AAPL", "NVDA"]), ["NVDA"])
        self.assertEqual(poner(tickers=[]), [])
        self.assertEqual(poner(tickers=["SMCI", "NVDA"]), [])  # al volver, sin la marca
        self.assertEqual(poner(tickers=["SMCI", "NVDA", "AAPL"], favoritos_ejecucion=["SMCI"]), ["SMCI"])  # deshacer
        # Una marca que ya estaba suelta de antes tampoco reaparece.
        cfg = config_persistencia.cargar_configuracion()
        cfg.update(tickers=["AAPL"], favoritos_ejecucion=["SMCI", "AAPL"])
        config_persistencia.guardar_configuracion(cfg)
        self.assertEqual(poner(tickers=["AAPL", "SMCI"]), ["AAPL"])

    def test_guarda_compartidos_sin_tocar_lo_demas(self):
        r = self.client.put(
            "/api/ajustes",
            headers=_JSON,
            content=json.dumps({"compartidos": {"capital": 30000, "riesgo_pct": 1.0, "horario_extendido": True}}),
        )
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["claves"], ["capital", "horario_extendido", "riesgo_pct"])
        cfg = config_persistencia.cargar_configuracion()
        self.assertEqual(cfg["capital"], 30000.0)
        self.assertEqual(cfg["riesgo_pct"], 1.0)
        self.assertTrue(cfg["horario_extendido"])
        self.assertEqual(cfg["ntfy_tema"], "tema-secreto-no-debe-salir")
        for k in self.cfg_inicial:
            if k not in ("capital", "riesgo_pct", "horario_extendido"):
                self.assertEqual(
                    json.dumps(cfg.get(k), default=str, sort_keys=True),
                    json.dumps(self.cfg_inicial.get(k), default=str, sort_keys=True),
                    k,
                )

    def test_stop_de_otro_marco_solo_cambia_ese_marco(self):
        r = self.client.put(
            "/api/ajustes",
            headers=_JSON,
            content=json.dumps({"stop": {"mult_atr_sl": 2.5, "piso_sl_pct": 0.4}, "marco_stop": "1h"}),
        )
        self.assertEqual(r.status_code, 200, r.text)
        cfg = config_persistencia.cargar_configuracion()
        self.assertEqual(cfg["config_por_marco"]["1h"]["mult_atr_sl"], 2.5)
        self.assertEqual(cfg["config_por_marco"]["1h"]["piso_sl_valor"], 0.4)
        self.assertEqual(cfg["eval_por_marco"]["1h"]["params"]["mult_atr_sl"], 2.5)
        self.assertEqual(cfg["mult_atr_sl"], self.cfg_inicial["mult_atr_sl"])  # el marco a la vista es 4h
        for m in ("5m", "15m", "4h", "1D", "1W"):
            self.assertEqual(cfg["config_por_marco"][m]["mult_atr_sl"], self.cfg_inicial["mult_atr_sl"], m)

    def test_stop_del_marco_a_la_vista_cambia_tambien_el_primer_nivel(self):
        r = self.client.put(
            "/api/ajustes",
            headers=_JSON,
            content=json.dumps({"stop": {"ratio_rr": 3.0}, "marco_stop": "4h"}),
        )
        self.assertEqual(r.status_code, 200, r.text)
        cfg = config_persistencia.cargar_configuracion()
        self.assertEqual(cfg["ratio_rr"], 3.0)
        self.assertEqual(cfg["config_por_marco"]["4h"]["ratio_rr"], 3.0)

    def test_valores_invalidos_no_guardan_nada(self):
        antes = Path(os.environ["TRADING_CONFIG_CSV"]).read_bytes()
        r = self.client.put(
            "/api/ajustes",
            headers=_JSON,
            content=json.dumps(
                {
                    "compartidos": {"capital": 0, "periodo": "2y", "ntfy_tema": "otro", "tickers": ["AAPL", "$$"]},
                    "stop": {"ratio_rr": 0.7},
                    "marco_stop": "1h",
                }
            ),
        )
        self.assertEqual(r.status_code, 422)
        errores = r.json()["detail"]["errores"]
        self.assertEqual(set(errores), {"capital", "periodo", "ntfy_tema", "tickers", "ratio_rr"})
        self.assertEqual(Path(os.environ["TRADING_CONFIG_CSV"]).read_bytes(), antes)
        self.assertEqual(motor_estado.leer_id_config_externa(), "")

    def test_rechaza_otros_origenes_y_no_json(self):
        r = self.client.put(
            "/api/ajustes",
            headers={"Content-Type": "application/json", "Origin": "https://sitio-malicioso.example"},
            content=json.dumps({"compartidos": {"capital": 30000}}),
        )
        self.assertEqual(r.status_code, 403)
        r = self.client.put(
            "/api/ajustes",
            headers={"Content-Type": "text/plain", "Origin": "http://127.0.0.1:8600"},
            content=json.dumps({"compartidos": {"capital": 30000}}),
        )
        self.assertIn(r.status_code, (415, 422))
        self.assertEqual(config_persistencia.cargar_configuracion()["capital"], self.cfg_inicial["capital"])

    def test_avisa_al_motor_y_a_streamlit(self):
        self._guardar_foto()
        r = self.client.put(
            "/api/ajustes",
            headers=_JSON,
            content=json.dumps({"compartidos": {"riesgo_pct": 2.0, "periodo": "60d"}}),
        )
        self.assertTrue(r.json()["motor_avisado"])
        foto = motor_estado.leer_foto_config()
        self.assertAlmostEqual(foto["params"]["riesgo_pct"], 0.02)
        self.assertEqual(foto["params"]["riesgo_pct_ui"], 2.0)
        self.assertEqual(foto["params"]["periodo"], "60d")
        self.assertNotEqual(foto["firma_eval"], "firma-vieja")
        self.assertTrue(motor_estado.leer_id_config_externa())

    def test_tickers_se_normalizan(self):
        r = self.client.put(
            "/api/ajustes",
            headers=_JSON,
            content=json.dumps({"compartidos": {"tickers": [" nvda", "AAPL", "NVDA", "brk-b"]}}),
        )
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(config_persistencia.cargar_configuracion()["tickers"], ["NVDA", "AAPL", "BRK-B"])

    def test_validar_tickers_sin_red(self):
        with patch("nucleo.market_service._verificar_ticker_en_yf_puro", return_value=False):
            r = self.client.post(
                "/api/ajustes/validar-tickers",
                headers=_JSON,
                content=json.dumps({"tickers": ["ZZZZ", "$$"]}),
            )
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(
            [(x["ticker"], x["valido"]) for x in r.json()],
            [("ZZZZ", False), ("$$", False)],
        )


if __name__ == "__main__":
    unittest.main()
