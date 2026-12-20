from __future__ import annotations

import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
import numpy as np
import pandas as pd

from api.lectura_segura import leer_con_reintento, limpiar_cache_paquete
from api.main import app
from nucleo import config_persistencia, config_schema, historial_notificaciones as hist, motor_estado
from nucleo.presets_manager import PresetManager
from positions_manager import PositionManager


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


def _df_velas(n: int = 5, freq: str = "5min") -> pd.DataFrame:
    idx = pd.date_range("2026-04-15 09:30", periods=n, freq=freq, tz="America/New_York")
    return pd.DataFrame(
        {
            "Open": [100.0 + i for i in range(n)],
            "High": [101.5 + i for i in range(n)],
            "Low": [99.5 + i for i in range(n)],
            "Close": [101.0 + i for i in range(n)],
            "Volume": [1000 * (i + 1) for i in range(n)],
            "VWAP": [100.5 + i for i in range(n)],
            "RSI": [np.nan if i == 0 else 55.0 + i for i in range(n)],
        },
        index=idx,
    )


class TestApiLectura(unittest.TestCase):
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

    def test_sin_motor_ni_archivos_responde_claro_sin_500_y_sin_escribir(self):
        r_salud = self.client.get("/api/salud")
        self.assertEqual(r_salud.status_code, 200)
        d_salud = r_salud.json()
        self.assertFalse(d_salud["activo"])
        self.assertFalse(d_salud["sano"])
        self.assertFalse(d_salud["datos_vivo_disponibles"])

        r_cfg = self.client.get("/api/config")
        self.assertEqual(r_cfg.status_code, 200)
        self.assertNotIn("ntfy_tema", r_cfg.json()["config"])

        r_m = self.client.get("/api/config/marcos/5m")
        self.assertEqual(r_m.status_code, 200)
        self.assertEqual(r_m.json()["marco"], "5m")

        r_cuadro = self.client.get("/api/cuadro/5m")
        self.assertEqual(r_cuadro.status_code, 200)
        self.assertFalse(r_cuadro.json()["disponible"])
        self.assertTrue(r_cuadro.json()["motivo"])

        r_velas = self.client.get("/api/velas/NVDA/5m")
        self.assertEqual(r_velas.status_code, 200)
        self.assertFalse(r_velas.json()["disponible"])

        r_notif = self.client.get("/api/notificaciones")
        self.assertEqual(r_notif.status_code, 200)
        self.assertEqual(r_notif.json()["items"], [])
        self.assertEqual(r_notif.json()["total_filtradas"], 0)

        r_pos = self.client.get("/api/posiciones")
        self.assertEqual(r_pos.status_code, 200)
        self.assertEqual(r_pos.json()["posiciones"], [])

        r_pres = self.client.get("/api/presets")
        self.assertEqual(r_pres.status_code, 200)
        self.assertEqual(r_pres.json()["presets"], [])

        # Modo solo lectura: no se debe haber creado ningún archivo de datos.
        self.assertFalse((self.base / ".ntfy" / ".notificaciones.db").exists())
        self.assertFalse((self.base / "user_config.csv").exists())
        self.assertFalse((self.base / "user_positions.json").exists())
        self.assertFalse((self.base / "user_presets.json").exists())

    def test_salud_con_motor_activo_sano_y_con_error(self):
        secreto = "topic_super_secreto_salud_777"
        motor_estado.guardar_foto_config(
            {"params": {"marco": "5m", "ntfy_tema": secreto}, "ntfy_tema": secreto}
        )
        motor_estado.escribir_latido(
            inicio=time.time() - 30,
            ultimo_ciclo={"estado": "ok", "marco": "5m", "ts": time.time(), "activos": 5},
        )
        motor_estado.publicar_datos_vivo(
            {
                "id": "paq-salud-1",
                "slot": 100,
                "config": ["5d", False, True],
                "tickers": ["NVDA", "SPY"],
                "intra": {},
                "diario": {},
                "bloque_diario": 1,
                "descargado_en": time.time(),
            }
        )

        r = self.client.get("/api/salud")
        self.assertEqual(r.status_code, 200)
        self.assertNotIn(secreto, r.text)
        data = r.json()
        self.assertTrue(data["activo"])
        self.assertTrue(data["sano"])
        self.assertTrue(data["datos_vivo_disponibles"])
        self.assertEqual(data["datos_vivo_id"], "paq-salud-1")
        self.assertEqual(data["marco_publicado"], "5m")

        # Simular último ciclo con error: activo=True pero sano=False con motivo claro.
        motor_estado.escribir_latido(
            inicio=time.time() - 30,
            ultimo_ciclo={"estado": "error", "detalle": "fallo de prueba", "ts": time.time()},
        )
        r_err = self.client.get("/api/salud")
        self.assertEqual(r_err.status_code, 200)
        d_err = r_err.json()
        self.assertTrue(d_err["activo"])
        self.assertFalse(d_err["sano"])
        self.assertIn("fallo de prueba", d_err["motivo"])

    def test_config_y_marcos_excluyen_secretos(self):
        secreto = "ntfy_secreto_no_exponer_987654"
        cfg = config_schema._valores_por_defecto()
        cfg["marco"] = "5m"
        cfg["ntfy_tema"] = secreto
        cfg["umbral_veredicto"] = 2.6
        cfg["config_por_marco"] = {"15m": {"umbral_veredicto": 3.2, "ratio_rr": 2.5}}
        cfg["eval_por_marco"] = {
            "15m": {
                "params": {"umbral_veredicto": 3.2, "ratio_rr": 2.5},
                "estado_ui": {"chk_ponderacion_score": True},
            }
        }
        cfg["ntfy_por_marco"] = {
            "15m": {"ntfy_alcance": "Solo favoritos", "ntfy_tipo_senal": "Solo compras"}
        }
        config_persistencia.guardar_configuracion(cfg)

        r_cfg = self.client.get("/api/config")
        self.assertEqual(r_cfg.status_code, 200)
        self.assertNotIn(secreto, r_cfg.text)
        body = r_cfg.json()
        self.assertTrue(body["ntfy_tema_configurado"])
        self.assertEqual(body["marco_activo"], "5m")
        self.assertNotIn("ntfy_tema", body["config"])

        # Marco activo (5m)
        r_5m = self.client.get("/api/config/marcos/5m")
        self.assertEqual(r_5m.status_code, 200)
        self.assertNotIn(secreto, r_5m.text)
        d_5m = r_5m.json()
        self.assertTrue(d_5m["es_marco_activo"])
        self.assertTrue(d_5m["tiene_ajustes_guardados"])
        self.assertEqual(d_5m["evaluacion"]["umbral_veredicto"], 2.6)

        # Marco con ajustes guardados propios (15m)
        r_15m = self.client.get("/api/config/marcos/15m")
        self.assertEqual(r_15m.status_code, 200)
        d_15m = r_15m.json()
        self.assertFalse(d_15m["es_marco_activo"])
        self.assertTrue(d_15m["tiene_ajustes_guardados"])
        self.assertEqual(d_15m["evaluacion"]["umbral_veredicto"], 3.2)
        self.assertEqual(d_15m["notificaciones"]["ntfy_alcance"], "Solo favoritos")
        self.assertTrue(d_15m["estado_ui"]["chk_ponderacion_score"])

        # Marco válido sin ajustes guardados (1d normalizado a 1D)
        r_1d = self.client.get("/api/config/marcos/1d")
        self.assertEqual(r_1d.status_code, 200)
        self.assertEqual(r_1d.json()["marco"], "1D")
        self.assertFalse(r_1d.json()["tiene_ajustes_guardados"])

        # Marco inválido -> 404
        r_bad = self.client.get("/api/config/marcos/2m")
        self.assertEqual(r_bad.status_code, 404)

    def test_cuadro_y_velas_desde_datos_vivo_y_saneamiento_nan(self):
        cuadro_est = pd.DataFrame(
            [
                {
                    "Ticker": "NVDA",
                    "Veredicto": "COMPRA",
                    "Confluencia": 6.25,
                    "RVOL": float("nan"),
                    "ExtraInf": float("inf"),
                },
                {
                    "Ticker": "AAPL",
                    "Veredicto": "ESPERAR",
                    "Confluencia": 1.1,
                    "RVOL": 1.2,
                    "ExtraInf": 0.0,
                },
            ]
        )
        cuadro_ind = pd.DataFrame([{"Ticker": "NVDA", "RSI": 61.5}])

        motor_estado.escribir_latido(
            inicio=time.time() - 10,
            ultimo_ciclo={"estado": "ok", "marco": "5m", "ts": time.time()},
        )
        motor_estado.publicar_datos_vivo(
            {
                "id": "paq-vivo-42",
                "slot": 420,
                "config": ["5d", False, True],
                "tickers": ["AAPL", "NVDA", "SPY"],
                "intra": {"NVDA": {"5m": _df_velas(6, "5min")}},
                "diario": {"NVDA": {"1D": _df_velas(4, "1D")}},
                "bloque_diario": 7,
                "descargado_en": 1776250000.0,
                "cuadros": (None, cuadro_ind, cuadro_est),
            }
        )

        r_c = self.client.get("/api/cuadro/5m?incluir_indicadores=true")
        self.assertEqual(r_c.status_code, 200)
        dc = r_c.json()
        self.assertTrue(dc["disponible"])
        self.assertEqual(dc["datos_id"], "paq-vivo-42")
        self.assertEqual(dc["total"], 2)
        self.assertIsNone(dc["filas"][0]["RVOL"])
        self.assertIsNone(dc["filas"][0]["ExtraInf"])
        self.assertEqual(len(dc["indicadores"]), 1)

        # Otro marco distinto al publicado -> disponible=False con marco_publicado claro (sin recalcular).
        r_otro = self.client.get("/api/cuadro/1h")
        self.assertEqual(r_otro.status_code, 200)
        d_otro = r_otro.json()
        self.assertFalse(d_otro["disponible"])
        self.assertEqual(d_otro["marco_publicado"], "5m")
        self.assertIn("/api/cuadro/5m", d_otro["motivo"])

        # Velas 5m con límite e indicadores (NaN saneado a None).
        r_v = self.client.get("/api/velas/nvda/5m?limite=2&incluir_indicadores=true")
        self.assertEqual(r_v.status_code, 200)
        dv = r_v.json()
        self.assertTrue(dv["disponible"])
        self.assertEqual(dv["ticker"], "NVDA")
        self.assertEqual(dv["total"], 2)
        self.assertIn("VWAP", dv["velas"][0]["indicadores"])

        # Velas 1D desde sección diario.
        r_v1d = self.client.get("/api/velas/NVDA/1d")
        self.assertEqual(r_v1d.status_code, 200)
        self.assertTrue(r_v1d.json()["disponible"])
        self.assertEqual(r_v1d.json()["marco"], "1D")
        self.assertEqual(r_v1d.json()["total"], 4)

        # Ticker ausente -> 200 disponible=False; marco inválido -> 404.
        r_miss = self.client.get("/api/velas/TSLA/5m")
        self.assertEqual(r_miss.status_code, 200)
        self.assertFalse(r_miss.json()["disponible"])
        self.assertEqual(self.client.get("/api/velas/NVDA/3m").status_code, 404)

    def test_notificaciones_filtros_y_paginacion(self):
        t0 = 1776250000.0
        hist.registrar("Warren Strategy · NVDA", "COMPRA en (5m)", "movil", ahora=t0)
        hist.registrar("Warren Strategy · AAPL", "VENTA en (1h)", "navegador", ahora=t0 + 10)
        hist.registrar(
            "Señales vigentes en 5m",
            "NVDA COMPRA · +3.10\n\nTerminadas en esta vela (1):\nMSFT (COMPRA → ESPERAR)",
            "movil",
            ahora=t0 + 20,
        )
        hist.registrar("Alerta Precio · NVDA", "Toco 140.00 (5m)", "movil", ahora=t0 + 30)

        r_all = self.client.get("/api/notificaciones?limite=2&offset=1")
        self.assertEqual(r_all.status_code, 200)
        d_all = r_all.json()
        self.assertEqual(d_all["total_historial"], 4)
        self.assertEqual(d_all["total_filtradas"], 4)
        self.assertEqual(d_all["devueltas"], 2)
        self.assertEqual(d_all["visto_id"], 0)
        self.assertEqual(d_all["ultimo_id"], 4)
        self.assertEqual(d_all["activos_disponibles"], ["AAPL", "MSFT", "NVDA"])

        r_5m = self.client.get("/api/notificaciones?marco=5m&activo=NVDA")
        self.assertEqual(r_5m.status_code, 200)
        self.assertEqual(r_5m.json()["total_historial"], 4)
        self.assertEqual(r_5m.json()["total_filtradas"], 3)
        self.assertEqual(r_5m.json()["activos_disponibles"], ["AAPL", "MSFT", "NVDA"])

        r_precio = self.client.get("/api/notificaciones?tipo=Precio")
        self.assertEqual(r_precio.status_code, 200)
        self.assertEqual(r_precio.json()["total_filtradas"], 1)
        self.assertEqual(r_precio.json()["items"][0]["tipo"], "Precio")

        r_resumen_msft = self.client.get("/api/notificaciones?activo=MSFT")
        self.assertEqual(r_resumen_msft.status_code, 200)
        self.assertEqual(r_resumen_msft.json()["total_filtradas"], 1)
        self.assertEqual(r_resumen_msft.json()["items"][0]["tipo"], "Resumen")

        r_desde = self.client.get("/api/notificaciones?desde_id=2")
        self.assertEqual(r_desde.status_code, 200)
        self.assertEqual([i["id"] for i in r_desde.json()["items"]], [4, 3])

        self.assertEqual(self.client.get("/api/notificaciones?fecha=Ayer").status_code, 422)

    def test_posiciones_y_presets_solo_lectura_sin_secretos(self):
        PositionManager.guardar_posiciones(
            [
                {
                    "id": "p1",
                    "ticker": "NVDA",
                    "direccion": "LONG",
                    "estado": "ABIERTA",
                    "precio_entrada": 130.0,
                    "cantidad": 5.0,
                    "marco": "5m",
                    "ficticia": False,
                },
                {
                    "id": "p2",
                    "ticker": "AAPL",
                    "direccion": "SHORT",
                    "estado": "ABIERTA",
                    "precio_entrada": 200.0,
                    "cantidad": 2.0,
                    "marco": "15m",
                    "ficticia": True,
                },
                {
                    "id": "p3",
                    "ticker": "NVDA",
                    "direccion": "LONG",
                    "estado": "CERRADA",
                    "precio_entrada": 120.0,
                    "precio_salida": 125.0,
                    "cantidad": 4.0,
                    "marco": "5m",
                    "ficticia": False,
                },
            ]
        )

        r_p = self.client.get("/api/posiciones")
        self.assertEqual(r_p.status_code, 200)
        dp = r_p.json()
        self.assertEqual(dp["total"], 3)
        self.assertEqual(dp["abiertas"], 2)
        self.assertEqual(dp["cerradas"], 1)

        r_ab_real = self.client.get("/api/posiciones?estado=ABIERTA&incluir_ficticias=false")
        self.assertEqual(r_ab_real.status_code, 200)
        self.assertEqual(r_ab_real.json()["devueltas"], 1)
        self.assertEqual(r_ab_real.json()["posiciones"][0]["id"], "p1")

        r_tk = self.client.get("/api/posiciones?ticker=nvda")
        self.assertEqual(r_tk.status_code, 200)
        self.assertEqual(r_tk.json()["devueltas"], 2)

        self.assertEqual(self.client.get("/api/posiciones?estado=PAUSADA").status_code, 422)

        # Presets: incluir ntfy_tema secreto y verificar que nunca sale en la respuesta.
        secreto_preset = "topic_en_preset_secreto_555"
        PresetManager.guardar_preset(
            "Alertas Movil",
            ["ntfy"],
            {
                "ntfy_activo": True,
                "ntfy_tema": secreto_preset,
                "ntfy_alcance": "Solo favoritos",
            },
        )
        PresetManager.guardar_preset(
            "Umbral Alto",
            ["umbral"],
            {"usar_umbral_personalizado": True, "umbral_veredicto": 3.5},
        )

        r_pr = self.client.get("/api/presets")
        self.assertEqual(r_pr.status_code, 200)
        self.assertNotIn(secreto_preset, r_pr.text)
        mapa_pr = {p["nombre"]: p for p in r_pr.json()["presets"]}
        self.assertTrue(mapa_pr["Alertas Movil"]["ntfy_tema_incluido_y_omitido"])
        self.assertNotIn("ntfy_tema", mapa_pr["Alertas Movil"]["datos"])
        self.assertEqual(mapa_pr["Alertas Movil"]["datos"]["ntfy_alcance"], "Solo favoritos")
        self.assertFalse(mapa_pr["Umbral Alto"]["ntfy_tema_incluido_y_omitido"])

    def test_tolerancia_a_archivos_corruptos_y_reintentos(self):
        (self.base / ".motor").mkdir(parents=True, exist_ok=True)
        (self.base / ".motor" / "latido.json").write_text("{corrupto", encoding="utf-8")
        (self.base / ".motor" / "datos_vivo.json").write_text("{corrupto", encoding="utf-8")
        (self.base / "user_positions.json").write_text("{corrupto", encoding="utf-8")
        (self.base / "user_presets.json").write_text("{corrupto", encoding="utf-8")

        for ruta in ("/api/salud", "/api/cuadro/5m", "/api/velas/NVDA/5m", "/api/posiciones", "/api/presets"):
            r = self.client.get(ruta)
            self.assertEqual(r.status_code, 200, ruta)

        # Reintento ante fallo transitorio de lectura concurrente.
        llamadas = {"n": 0}

        def _lectura_flaky():
            llamadas["n"] += 1
            if llamadas["n"] < 3:
                raise sqlite3.OperationalError("database is locked")
            return {"ok": True}

        res = leer_con_reintento(_lectura_flaky, intentos=3, pausa_seg=0.001, por_defecto=None)
        self.assertEqual(res, {"ok": True})
        self.assertEqual(llamadas["n"], 3)

    def test_api_y_nucleo_no_importan_ui_ni_streamlit(self):
        raiz = Path(__file__).resolve().parent.parent
        patron = re.compile(r"^\s*(from\s+(ui|streamlit)\b|import\s+(ui|streamlit)\b)", re.MULTILINE)
        for carpeta in ("api", "nucleo"):
            for archivo in sorted((raiz / carpeta).rglob("*.py")):
                contenido = archivo.read_text(encoding="utf-8")
                self.assertIsNone(
                    patron.search(contenido),
                    f"Se encontró import prohibido de ui/streamlit en {archivo}",
                )

    def test_servir_spa_web_dist_y_respetar_404_en_api(self):
        from api import main as api_main

        dist_fake = self.base / "web_dist"
        (dist_fake / "assets").mkdir(parents=True, exist_ok=True)
        (dist_fake / "index.html").write_text("<html><body>Warren React</body></html>", encoding="utf-8")
        (dist_fake / "assets" / "app.js").write_text("console.log('ok');", encoding="utf-8")

        with patch.object(api_main, "ruta_web_dist", return_value=dist_fake):
            r_root = self.client.get("/")
            self.assertEqual(r_root.status_code, 200)
            self.assertIn("Warren React", r_root.text)

            r_asset = self.client.get("/assets/app.js")
            self.assertEqual(r_asset.status_code, 200)
            self.assertIn("console.log", r_asset.text)

            r_api_404 = self.client.get("/api/no-existe-esta-ruta")
            self.assertEqual(r_api_404.status_code, 404)

        # Si web/dist no existe aún, `/` responde 200 JSON sin error 500.
        with patch.object(api_main, "ruta_web_dist", return_value=self.base / "dist_ausente"):
            r_sin = self.client.get("/")
            self.assertEqual(r_sin.status_code, 200)
            self.assertFalse(r_sin.json()["frontend_compilado"])


if __name__ == "__main__":
    unittest.main()
