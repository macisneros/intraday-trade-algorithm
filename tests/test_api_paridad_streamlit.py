"""Paridad con Streamlit de lo que faltaba en la app React: plantilla de condiciones de cierre, topic de ntfy
(solo escritura) y capital ocupado en Gestión de Riesgo. Con datos temporales aislados."""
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


class TestApiParidadStreamlit(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._env = patch.dict(os.environ, _env_aislado(Path(self._tmp.name)), clear=False)
        self._env.start()
        self.client = TestClient(app)
        cfg = config_persistencia.cargar_configuracion()
        cfg["ntfy_tema"] = "tema-viejo"
        config_persistencia.guardar_configuracion(cfg)
        motor_estado.guardar_foto_config({"params": dict(cfg), "estado_ui": {}, "ntfy_tema": "tema-viejo"})

    def tearDown(self):
        self._env.stop()
        self._tmp.cleanup()

    def test_plantilla_condiciones_guardar_y_desactivar(self):
        cond = {"activa": True, "marco_eval": "15m", "logica": "Y", "en_neutral": True, "usar_impulso_min": True, "impulso_min": 35}
        r = self.client.put("/api/posiciones/plantilla-condiciones", json={"condiciones": cond}, headers=_H)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["resumen"], "15m · Neutral Y Imp<35%")
        guardada = config_persistencia.cargar_configuracion()["condiciones_cierre_default"]
        self.assertTrue(guardada["activa"])
        self.assertEqual(guardada["impulso_min"], 35.0)
        vista = self.client.get("/api/posiciones/vista").json()
        self.assertTrue(vista["condiciones_cierre_default"]["activa"])
        self.assertEqual(config_persistencia.cargar_configuracion()["ntfy_tema"], "tema-viejo")
        r = self.client.put("/api/posiciones/plantilla-condiciones", json={"condiciones": {"activa": False}}, headers=_H)
        self.assertIn("desactivada", r.json()["mensaje"])
        self.assertFalse(config_persistencia.cargar_configuracion()["condiciones_cierre_default"]["activa"])

    def test_tema_ntfy_solo_escritura(self):
        r = self.client.put("/api/ajustes/ntfy-tema", json={"tema": "mi-canal_123"}, headers=_H)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertNotIn("mi-canal_123", r.text)
        self.assertEqual(config_persistencia.cargar_configuracion()["ntfy_tema"], "mi-canal_123")
        foto = motor_estado.leer_foto_config()
        self.assertEqual(foto["ntfy_tema"], "mi-canal_123")
        self.assertNotIn("mi-canal_123", self.client.get("/api/config").text)

    def test_tema_ntfy_invalido_y_origen_ajeno(self):
        r = self.client.put("/api/ajustes/ntfy-tema", json={"tema": "con espacio ñ"}, headers=_H)
        self.assertEqual(r.status_code, 422)
        r = self.client.put("/api/ajustes/ntfy-tema", json={"tema": "otro"}, headers={"Origin": "http://evil.example"})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(config_persistencia.cargar_configuracion()["ntfy_tema"], "tema-viejo")

    def test_config_incluye_capital_invertido(self):
        from positions_manager import PositionManager

        PositionManager.guardar_posiciones(
            [
                {"id": "a", "ticker": "AAPL", "direccion": "LONG", "precio_entrada": 100.0, "cantidad": 3, "estado": "ABIERTA"},
                {"id": "b", "ticker": "MSFT", "direccion": "LONG", "precio_entrada": 50.0, "cantidad": 2, "estado": "CERRADA"},
            ]
        )
        d = self.client.get("/api/config").json()
        self.assertEqual(d["capital_invertido"], 300.0)
        self.assertEqual(d["n_abiertas"], 1)


    def test_restablecer_pone_valores_efectivos_en_la_foto(self):
        from nucleo import ajustes_avanzados

        cfg = config_persistencia.cargar_configuracion()
        foto = motor_estado.leer_foto_config()
        foto["estado_ui"] = {"chk_ponderacion_score": True, "slider_peso_est": 0.9}
        motor_estado.guardar_foto_config(foto)
        r = self.client.post("/api/ajustes/restablecer", json={"confirmar": True}, headers=_H)
        self.assertEqual(r.status_code, 200, r.text)
        foto = motor_estado.leer_foto_config()
        cfg = config_persistencia.cargar_configuracion()
        v = ajustes_avanzados.valores_de_marco(cfg, cfg["marco"])
        for k, val in ajustes_avanzados.params_efectivos(v, float(cfg.get("espacio_min_atr", 1.5) or 1.5)).items():
            self.assertEqual(foto["params"][k], val, k)
        for k, val in ajustes_avanzados.estado_ui(v).items():
            self.assertEqual(foto["estado_ui"][k], val, k)
        self.assertEqual(foto["ntfy_tema"], "tema-viejo")


if __name__ == "__main__":
    unittest.main()


class TestApiMarcoGlobal(unittest.TestCase):
    """⏱️ Marco Temporal Global: al cambiarlo se cargan los ajustes propios del marco, como en Streamlit."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._env = patch.dict(os.environ, _env_aislado(Path(self._tmp.name)), clear=False)
        self._env.start()
        self.client = TestClient(app)
        cfg = config_persistencia.cargar_configuracion()
        cfg["marco"] = "5m"
        cfg["ratio_rr"] = 2.0
        cfg["ntfy_tema"] = "tema-viejo"
        config_persistencia.guardar_configuracion(cfg)
        motor_estado.guardar_foto_config({"params": dict(cfg), "estado_ui": {}, "ntfy_tema": "tema-viejo"})

    def tearDown(self):
        self._env.stop()
        self._tmp.cleanup()

    def test_cambiar_marco_carga_sus_ajustes_y_conserva_los_del_anterior(self):
        r = self.client.put("/api/ajustes", json={"stop": {"ratio_rr": 3.5}, "marco_stop": "1h"}, headers=_H)
        self.assertEqual(r.status_code, 200, r.text)
        r = self.client.put("/api/ajustes/marco", json={"marco": "1h"}, headers=_H)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertTrue(r.json()["cambiado"])
        cfg = config_persistencia.cargar_configuracion()
        self.assertEqual(cfg["marco"], "1h")
        self.assertEqual(float(cfg["ratio_rr"]), 3.5)
        self.assertEqual(float(cfg["config_por_marco"]["5m"]["ratio_rr"]), 2.0)
        self.assertEqual(cfg["ntfy_tema"], "tema-viejo")
        foto = motor_estado.leer_foto_config()
        self.assertEqual(foto["params"]["marco"], "1h")
        self.assertEqual(float(foto["params"]["ratio_rr"]), 3.5)
        self.assertEqual(self.client.get("/api/config").json()["marco_activo"], "1h")
        r = self.client.put("/api/ajustes/marco", json={"marco": "5m"}, headers=_H)
        self.assertEqual(float(config_persistencia.cargar_configuracion()["ratio_rr"]), 2.0)

    def test_marco_invalido_y_origen_externo(self):
        self.assertEqual(self.client.put("/api/ajustes/marco", json={"marco": "2h"}, headers=_H).status_code, 422)
        r = self.client.put("/api/ajustes/marco", json={"marco": "1h"}, headers={"Origin": "http://evil.example"})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(config_persistencia.cargar_configuracion()["marco"], "5m")


class TestPreMarketDescarga(unittest.TestCase):
    """🌅 Escáner Pre-Market: descarga con el mismo proveedor que Streamlit (`market_data`)."""

    def test_descarga_usa_el_proveedor_de_market_data(self):
        import pandas as pd

        from nucleo import premarket_datos

        class _ProveedorFalso:
            llamadas: list = []

            def _descargar_lote_yf(self, tks, **kw):
                _ProveedorFalso.llamadas.append(kw["intervalo"])
                return {}

            def _extraer_df_ticker(self, raw, tk, unico=False):
                return pd.DataFrame()

            def _preparar_intradia(self, df, usar_prepost=False):
                return pd.DataFrame()

        with patch("market_data.YFinanceMultiTimeframeHandler", _ProveedorFalso):
            premarket_datos.descargar_datos_premarket(["AAPL"])
        self.assertEqual(_ProveedorFalso.llamadas, ["5m", "1d"])


class TestNotificacionesParidad(unittest.TestCase):
    """🔔 Notificaciones: lo que Streamlit hacía desde la propia interfaz y en la app web hace el motor."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._env = patch.dict(os.environ, _env_aislado(Path(self._tmp.name)), clear=False)
        self._env.start()

    def tearDown(self):
        self._env.stop()
        self._tmp.cleanup()

    def test_motor_deja_para_el_navegador_lo_que_no_va_al_movil(self):
        from nucleo import ciclo_vivo as cv

        base = {"ntfy_activo": True, "browser_notif_senales": True, "ntfy_movil_senales": False,
                "ntfy_alertas_precio": True, "browser_notif_alertas": True, "ntfy_movil_alertas": True}
        self.assertEqual(cv.navegador_sin_movil(base, "tema"), (True, False))
        self.assertEqual(cv.navegador_sin_movil(base, ""), (True, True))
        # Con el móvil encendido la web repite lo que llega al móvil (espejo de Streamlit): nada aparte.
        self.assertEqual(cv.navegador_sin_movil({**base, "ntfy_movil_senales": True}, "tema"), (False, False))
        self.assertEqual(cv.navegador_sin_movil({**base, "ntfy_activo": False}, ""), (False, True))
        self.assertEqual(cv.navegador_sin_movil({**base, "browser_notif_senales": False}, ""), (False, True))

    def test_el_motor_registra_en_historial_con_canal_navegador(self):
        from nucleo import historial_notificaciones
        from nucleo.notificador_ntfy import NtfyNotifierBase

        motor = NtfyNotifierBase(tema="", browser_senales=True, navegador_en_historial=True, registrar_historial=True)
        self.assertTrue(motor.puede_entregar_senales)
        self.assertTrue(motor._notificar_navegador(titulo="🟢 COMPRA · AAPL", mensaje="prueba"))
        filas = historial_notificaciones.listar(5)
        self.assertEqual([(f["titulo"], f["canales"]) for f in filas], [("🟢 COMPRA · AAPL", "navegador")])
        # Una alerta de precio sin el canal del navegador encendido no se registra.
        self.assertFalse(motor._notificar_navegador(titulo="⚡ Alerta Precio · AAPL", mensaje="x", es_alerta_precio=True))
        # Sin la marca del motor (base de la interfaz) sigue sin hacer nada, como antes.
        ui = NtfyNotifierBase(tema="", browser_senales=True, registrar_historial=True)
        self.assertFalse(ui._notificar_navegador(titulo="otro", mensaje="y"))
        self.assertEqual(len(historial_notificaciones.listar(5)), 1)

    def test_al_dejar_un_marco_el_motor_guarda_como_evaluarlo(self):
        from nucleo import ajustes_notificaciones, config_escritura

        cfg = config_persistencia.cargar_configuracion()
        cfg["marco"] = "5m"
        cfg["eval_por_marco"] = {}
        cfg["ntfy_marcos_vigilados"] = ["5m", "15m"]
        config_persistencia.guardar_configuracion(cfg)
        motor_estado.guardar_foto_config({"params": dict(cfg), "estado_ui": {}})
        self.assertEqual(ajustes_notificaciones.marcos_sin_ajustes_motor(cfg), ["15m"])
        config_escritura.cambiar_marco_vigente("15m")
        config_escritura.cambiar_marco_vigente("5m")
        cfg = config_persistencia.cargar_configuracion()
        self.assertEqual(ajustes_notificaciones.marcos_sin_ajustes_motor(cfg), [])
        ev = cfg["eval_por_marco"]["15m"]
        self.assertIn("ratio_rr", ev["params"])
        self.assertIn("estado_ui", ev)
        foto = motor_estado.leer_foto_config()
        self.assertIn("15m", foto["params"]["eval_por_marco"])
