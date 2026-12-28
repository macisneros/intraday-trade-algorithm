"""Pruebas de API aisladas para Presets (Chunckies), avisos de Gráfico, Señales (borrar/vaciar/calibración) y Pre-Market."""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pandas as pd
from fastapi.testclient import TestClient

from api.main import crear_app
from api.rutas import replay as rutas_replay
from nucleo import config_persistencia, grafico_calculos, premarket_datos, ticker_cache_disco
from nucleo.presets_manager import PresetManager
from signal_history import SignalHistoryManager


class TestApiMigracionExtra(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self._env_prev = {
            k: os.environ.get(k)
            for k in (
                "TRADING_CONFIG_CSV",
                "TRADING_PRESETS_JSON",
                "TRADING_TICKER_CACHE_JSON",
                "TRADING_SIGNALS_CSV",
                "TRADING_DB_PATH",
                "TRADING_POSITIONS_JSON",
                "TRADING_MOTOR_DIR",
            )
        }
        os.environ["TRADING_CONFIG_CSV"] = str(self.base / "user_config.csv")
        os.environ["TRADING_PRESETS_JSON"] = str(self.base / "user_presets.json")
        os.environ["TRADING_TICKER_CACHE_JSON"] = str(self.base / ".ticker_cache.json")
        os.environ["TRADING_SIGNALS_CSV"] = str(self.base / "senales.csv")
        os.environ["TRADING_DB_PATH"] = str(self.base / "senales.db")
        os.environ["TRADING_POSITIONS_JSON"] = str(self.base / "posiciones.json")
        os.environ["TRADING_MOTOR_DIR"] = str(self.base / ".motor")

        # Config base aislada con un secreto ntfy_tema para comprobar que nunca se expone ni se sobrescribe.
        cfg = config_persistencia.cargar_configuracion()
        cfg["capital"] = 30000.0
        cfg["riesgo_pct"] = 0.75
        cfg["tickers"] = ["AAPL", "NVDA"]
        cfg["favoritos_ejecucion"] = ["NVDA"]
        cfg["ntfy_tema"] = "secreto-super-privado"
        config_persistencia.guardar_configuracion(cfg)

        rutas_replay.reiniciar_estado_replay_memoria()
        self.client = TestClient(crear_app(), base_url="http://127.0.0.1:8600")

    def tearDown(self):
        rutas_replay.reiniciar_estado_replay_memoria()
        for k, v in self._env_prev.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._tmp.cleanup()

    def test_presets_guardar_aplicar_eliminar_sin_secretos(self):
        r = self.client.post(
            "/api/presets",
            json={"nombre": "RiesgoBase", "secciones": ["riesgo", "ntfy"], "marco": "5m"},
        )
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["nombre"], "RiesgoBase")

        # GET /api/presets no debe contener nunca el secreto ntfy_tema
        gl = self.client.get("/api/presets")
        self.assertEqual(gl.status_code, 200)
        self.assertNotIn("secreto-super-privado", gl.text)
        self.assertEqual(gl.json()["total"], 1)

        # Cambia riesgo y capital en config y vuelve a aplicar el Chunckie, que trae un capital de antes
        cat = PresetManager.cargar_presets()
        self.assertNotIn("capital", cat["RiesgoBase"]["datos"])
        cat["RiesgoBase"]["datos"]["capital"] = 11111.0
        cfg = config_persistencia.cargar_configuracion()
        cfg["riesgo_pct"] = 2.0
        cfg["capital"] = 99000.0
        config_persistencia.guardar_configuracion(cfg)

        with mock.patch.object(PresetManager, "cargar_presets", return_value=cat):
            ra = self.client.post(
                "/api/presets/aplicar",
                json={"nombres": ["RiesgoBase"], "marco": "5m", "activar_secciones": True},
            )
        self.assertEqual(ra.status_code, 200, ra.text)
        cfg_despues = config_persistencia.cargar_configuracion()
        self.assertEqual(float(cfg_despues["riesgo_pct"]), 0.75)
        self.assertEqual(float(cfg_despues["capital"]), 99000.0)
        # El secreto original sigue intacto
        self.assertEqual(cfg_despues["ntfy_tema"], "secreto-super-privado")

        # Eliminar Chunckie
        rd = self.client.delete("/api/presets/RiesgoBase")
        self.assertEqual(rd.status_code, 200, rd.text)
        self.assertEqual(rd.json()["total"], 0)

    def test_dias_y_horas_para_grabar_segun_los_marcos_marcados(self):
        def velas(inicio, n, freq):
            idx = pd.date_range(inicio, periods=n, freq=freq, tz="America/New_York")
            return pd.DataFrame({c: 100.0 for c in ("Open", "High", "Low", "Close", "Volume")}, index=idx)

        isos = {
            "5m": list(velas("2026-12-22 09:30", 3, "5min").index),
            "4h": list(velas("2026-12-21 09:30", 2, "4h").index) + list(velas("2026-12-22 09:30", 2, "4h").index),
            "1D": list(velas("2026-12-18", 5, "D").index),
        }
        with mock.patch.object(rutas_replay, "leer_paquete_datos_vivo_seguro", return_value=(None, {"x": 1})), mock.patch.object(
            rutas_replay, "_unir_velas_paquete", return_value={}
        ), mock.patch("replay_engine.obtener_instantes_disponibles", side_effect=lambda _d, marco, tickers: isos.get(marco, [])):
            def pedir(marcos):
                r = self.client.get("/api/replay/retro/velas", params={"marcos": marcos})
                self.assertEqual(r.status_code, 200, r.text)
                return r.json()

            solo = pedir("5m")
            self.assertEqual(solo["fechas_disponibles"], ["2026-12-22"])
            self.assertEqual(solo["horas_por_fecha"], {"2026-12-22": ["09:30", "09:35", "09:40"]})
            # Los días de todos; en cada uno, las horas del más pequeño que lo tenga.
            varios = pedir("1D,4h,5m")
            self.assertEqual(varios["fechas_disponibles"], [f"2026-12-{d}" for d in (22, 21, 20, 19, 18)])
            self.assertEqual(varios["horas_por_fecha"], {"2026-12-22": ["09:30", "09:35", "09:40"], "2026-12-21": ["09:30", "13:30"]})
            self.assertEqual(varios["instantes_iso"], sorted(varios["instantes_iso"]))
            self.assertEqual({m: v[:10] for m, v in varios["primeras"].items()}, {"5m": "2026-12-22", "4h": "2026-12-21", "1D": "2026-12-18"})
            dia = pedir("1D")
            self.assertFalse(dia["es_intradia"])
            self.assertEqual(dia["horas_por_fecha"], {})
        self.assertEqual(self.client.get("/api/replay/retro/velas", params={"marcos": "7m"}).status_code, 404)

    def test_grafico_cerrar_aviso_persiste_en_ticker_cache(self):
        r = self.client.post(
            "/api/grafico/avisos/cerrar",
            json={"tipo": "quiebre", "clave": "NVDA|5m|2026-12-18 10:15"},
        )
        self.assertEqual(r.status_code, 200, r.text)
        self.assertIn("NVDA|5m|2026-12-18 10:15", ticker_cache_disco.cargar_quiebres_cerrados_disco())

        r2 = self.client.post(
            "/api/grafico/avisos/cerrar",
            json={"tipo": "divergencia", "clave": "AAPL|5m|↓", "valor": "2026-12-18 11:00"},
        )
        self.assertEqual(r2.status_code, 200, r2.text)
        self.assertEqual(
            ticker_cache_disco.cargar_divergencias_cerradas_disco().get("AAPL|5m|↓"),
            "2026-12-18 11:00",
        )

    def test_avisos_cerrados_en_replay_reaparecen_al_repetir_la_vela(self):
        idx = pd.date_range("2026-12-22 09:30", periods=12, freq="5min", tz="America/New_York")
        velas = pd.DataFrame({c: 100.0 for c in ("Open", "High", "Low", "Close")}, index=idx)
        nivel = {"marcos": ["1D"], "nivel": 101.0, "fecha": "2026-12-22", "tipo": "Resistencia", "nombres": ["máx. de ayer"],
                 "distancia": 1.0, "distancia_pct": 1.0, "distancia_atr": 1.0}

        def avisos(n, en_replay=True):
            # Quiebre a las 10:00, desaceleración a las 10:05 y divergencia marcada solo a las 10:10 (vela 9).
            fila = {"Ticker": "NVDA", "Quiebres_Impulso": "2026-12-22 10:00|VENTA",
                    "Desac_Impulso": "2026-12-22 10:05|2026-12-22 10:05|VENTA DESACELERANDO|100|0|0",
                    "Divergencia": "Posible Giro ↑ en $99.00" if n == 9 else ""}
            with mock.patch("advisor.niveles_htf.niveles_htf_cercanos", return_value=[nivel] if n >= 9 else []):
                return grafico_calculos.construir_avisos_grafico(
                    pd.DataFrame([fila]), "5m", {"NVDA": {"5m": velas.iloc[:n]}}, ["NVDA"],
                    {"deteccion_desaceleracion_activa": True}, en_replay=en_replay,
                )

        def tipos(lista):
            return {a["tipo"] for a in lista}

        todos = {"quiebre", "desaceleracion", "divergencia", "nivel_htf"}
        self.assertEqual(tipos(avisos(9, en_replay=False)), todos)
        with rutas_replay._REPLAY_LOCK:
            rutas_replay._ESTADO_REPLAY_MEM["activo"] = True
        vistos = avisos(9)
        self.assertEqual(tipos(vistos), todos)
        for a in vistos:
            r = self.client.post("/api/grafico/avisos/cerrar", json={k: a[k] for k in ("tipo", "clave", "valor")})
            self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(avisos(9), [])
        self.assertEqual(avisos(10), [])
        # Al volver antes de ellos y repetir las velas, salen otra vez.
        self.assertEqual(tipos(avisos(6)), set())
        self.assertEqual(tipos(avisos(8)), {"quiebre", "desaceleracion"})
        self.assertEqual(tipos(avisos(9)), todos)
        # Nada de lo de Replay toca lo de vivo: ni los cierres ni la divergencia que ya estaba apuntada.
        self.assertEqual(ticker_cache_disco.cargar_quiebres_cerrados_disco(), set())
        self.assertEqual(tipos(avisos(10, en_replay=False)), todos)

    def test_senales_eliminar_vaciar_y_calibracion(self):
        # Crea 2 señales sintéticas en la BD aislada
        df = pd.DataFrame(
            [
                {
                    "id": "sig_1",
                    "fecha_ny": "2026-12-18",
                    "hora_ny": "10:00",
                    "ticker": "AAPL",
                    "marco": "5m",
                    "veredicto": "COMPRA",
                    "origen": "En vivo",
                    "precio_senal": 200.0,
                    "confluencia": 7.5,
                    "operada": False,
                    "nota": "",
                },
                {
                    "id": "sig_2",
                    "fecha_ny": "2026-12-18",
                    "hora_ny": "10:15",
                    "ticker": "NVDA",
                    "marco": "5m",
                    "veredicto": "VENTA",
                    "origen": "En vivo",
                    "precio_senal": 140.0,
                    "confluencia": -8.0,
                    "operada": False,
                    "nota": "",
                },
            ]
        )
        SignalHistoryManager.guardar_historial(df)

        # Calibración con historial (sin necesidad de velas en vivo)
        rc = self.client.get("/api/senales/calibracion?marco=5m&fuente=historial")
        self.assertEqual(rc.status_code, 200, rc.text)
        self.assertEqual(rc.json()["marco"], "5m")
        self.assertIn("equilibrio_pct", rc.json())

        # Eliminar una señal
        re_ = self.client.post("/api/senales/eliminar", json={"ids": ["sig_1"]})
        self.assertEqual(re_.status_code, 200, re_.text)
        self.assertEqual(re_.json()["eliminadas"], 1)
        self.assertEqual(len(SignalHistoryManager.cargar_historial()), 1)

        # Vaciar sin confirmar -> 422
        rv_no = self.client.post("/api/senales/vaciar", json={"confirmar": False})
        self.assertEqual(rv_no.status_code, 422)

        # Vaciar confirmado -> limpia y pausa grabación
        rv_ok = self.client.post("/api/senales/vaciar", json={"confirmar": True})
        self.assertEqual(rv_ok.status_code, 200, rv_ok.text)
        self.assertTrue(SignalHistoryManager.cargar_historial().empty)
        self.assertFalse(bool(config_persistencia.cargar_configuracion().get("grabar_senales", False)))

    def test_premarket_endpoint_con_descarga_simulada(self):
        idx_5m = pd.date_range("2026-12-18 08:00", periods=4, freq="5min", tz="America/New_York")
        df_5m = pd.DataFrame(
            {
                "Open": [103.0, 103.5, 104.0, 104.5],
                "High": [103.8, 104.2, 104.8, 105.0],
                "Low": [102.9, 103.2, 103.9, 104.1],
                "Close": [103.5, 104.0, 104.5, 104.8],
                "Volume": [50_000, 60_000, 70_000, 80_000],
            },
            index=idx_5m,
        )
        idx_1d = pd.date_range("2026-12-16", periods=2, freq="1D", tz="America/New_York")
        df_1d = pd.DataFrame(
            {
                "Open": [99.0, 100.0],
                "High": [101.0, 102.0],
                "Low": [98.5, 99.5],
                "Close": [100.0, 100.0],
                "Volume": [5_000_000, 5_000_000],
            },
            index=idx_1d,
        )
        fake_datos = {"NVDA": {"5m": df_5m, "1D": df_1d}}

        with mock.patch.object(premarket_datos, "descargar_datos_premarket", return_value=fake_datos):
            r = self.client.post(
                "/api/volumen/premarket",
                json={"universo_modo": "Solo favoritos", "tickers_extra": ""},
            )
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertTrue(body["ok"])
        self.assertEqual(len(body["filas"]), 1)
        self.assertEqual(body["filas"][0]["Ticker"], "NVDA")
        self.assertAlmostEqual(body["filas"][0]["Gap_%"], 4.8, places=1)
        self.assertEqual(body["filas"][0]["En_Radar"], "✅")
        # Cada cabecera lleva su ayuda (tooltip), como en Streamlit.
        ayudas = {c["id"]: c["ayuda"] for c in body["columnas"]}
        self.assertTrue(all(ayudas.values()), ayudas)
        self.assertIn("Semáforo objetivo", ayudas["Lectura_Pre"])

    def test_estado_global_copiar_marco_restablecer_y_deshacer_preset(self):
        # Estado global sin velas publicadas responde 200 sin secretos
        eg = self.client.get("/api/estado-global")
        self.assertEqual(eg.status_code, 200, eg.text)
        self.assertNotIn("secreto-super-privado", eg.text)
        self.assertIn("motor", eg.json())
        self.assertIn("limite_diario", eg.json())

        # Copiar ajustes de 5m a 15m
        r_cp = self.client.post("/api/ajustes/copiar-marco", json={"origen": "5m", "destino": "15m"})
        self.assertEqual(r_cp.status_code, 200, r_cp.text)
        self.assertTrue(r_cp.json()["ok"])

        # Guardar Chunckie, modificar capital, aplicar y deshacer conservando ntfy_tema
        self.client.post(
            "/api/presets",
            json={"nombre": "CapaUndo", "secciones": ["riesgo"], "marco": "5m"},
        )
        cfg = config_persistencia.cargar_configuracion()
        cfg["riesgo_pct"] = 2.0
        cfg["capital"] = 77777.0
        config_persistencia.guardar_configuracion(cfg)

        ra = self.client.post(
            "/api/presets/aplicar",
            json={"nombres": ["CapaUndo"], "marco": "5m", "activar_secciones": True},
        )
        self.assertEqual(ra.status_code, 200, ra.text)
        cfg = config_persistencia.cargar_configuracion()
        self.assertEqual(float(cfg["riesgo_pct"]), 0.75)
        self.assertEqual(float(cfg["capital"]), 77777.0)
        # Un cierre entre aplicar y deshacer cambia el capital: deshacer no lo devuelve atrás.
        cfg["capital"] = 78000.0
        config_persistencia.guardar_configuracion(cfg)

        ru = self.client.post("/api/presets/deshacer")
        self.assertEqual(ru.status_code, 200, ru.text)
        cfg_undo = config_persistencia.cargar_configuracion()
        self.assertEqual(float(cfg_undo["riesgo_pct"]), 2.0)
        self.assertEqual(float(cfg_undo["capital"]), 78000.0)
        self.assertEqual(cfg_undo["ntfy_tema"], "secreto-super-privado")

        # Restablecer sin confirmar -> 422
        r_no = self.client.post("/api/ajustes/restablecer", json={"confirmar": False})
        self.assertEqual(r_no.status_code, 422)

        # Restablecer confirmado -> conserva ntfy_tema y tickers si conservar_tickers=True
        r_ok = self.client.post(
            "/api/ajustes/restablecer",
            json={"confirmar": True, "conservar_tickers": True},
        )
        self.assertEqual(r_ok.status_code, 200, r_ok.text)
        cfg_reset = config_persistencia.cargar_configuracion()
        self.assertEqual(cfg_reset["ntfy_tema"], "secreto-super-privado")
        self.assertEqual(cfg_reset["tickers"], ["AAPL", "NVDA"])

    def test_grafico_lista_personalizada_y_calibracion_config_1r(self):
        rp = self.client.put(
            "/api/grafico/lista-personalizada",
            json={"tickers": ["nvda", "aapl"], "activo": "NVDA"},
        )
        self.assertEqual(rp.status_code, 200, rp.text)
        rg = self.client.get("/api/grafico/lista-personalizada")
        self.assertEqual(rg.status_code, 200, rg.text)
        self.assertEqual(rg.json()["tickers"], ["NVDA", "AAPL"])
        self.assertEqual(rg.json()["activo"], "NVDA")

        rc1 = self.client.put(
            "/api/senales/calibracion/config-1r",
            json={"objetivo_r_calibracion": 2.5, "sl_cfg_calibracion": {"metodo_sl": "ATR Dinámico", "mult_atr_sl": 1.8}},
        )
        self.assertEqual(rc1.status_code, 200, rc1.text)
        cfg_desp = config_persistencia.cargar_configuracion()
        self.assertEqual(float(cfg_desp["objetivo_r_calibracion"]), 2.5)
        self.assertAlmostEqual(float(cfg_desp["sl_cfg_calibracion"]["mult_atr_sl"]), 1.8, places=2)

    def test_replay_estado_y_actualizacion_aislada(self):
        r0 = self.client.get("/api/replay/estado?marco=5m")
        self.assertEqual(r0.status_code, 200, r0.text)
        b0 = r0.json()
        self.assertFalse(b0["modo_replay"])
        self.assertEqual(b0["marco"], "5m")
        self.assertEqual(b0["etiqueta_salto"], "+1h")

        r1 = self.client.put(
            "/api/replay/estado",
            json={
                "modo_replay": True,
                "replay_ts_iso": "2026-12-18T11:30:00-05:00",
                "replay_operaciones_ficticias": True,
                "marco": "5m",
            },
        )
        self.assertEqual(r1.status_code, 200, r1.text)
        b1 = r1.json()
        self.assertTrue(b1["modo_replay"])
        self.assertTrue(b1["replay_operaciones_ficticias"])
        self.assertEqual(b1["replay_ts_iso"], "2026-12-18T11:30:00-05:00")

        # Verificar que estado-global refleja Modo Replay sin exponer ntfy_tema
        eg = self.client.get("/api/estado-global")
        self.assertEqual(eg.status_code, 200)
        self.assertTrue(eg.json()["modo_replay"])
        self.assertTrue(eg.json()["replay_operaciones_ficticias"])
        self.assertNotIn("secreto-super-privado", eg.text)

        # Salir de Modo Replay
        r2 = self.client.put("/api/replay/estado", json={"modo_replay": False, "marco": "5m"})
        self.assertEqual(r2.status_code, 200, r2.text)
        self.assertFalse(r2.json()["modo_replay"])


if __name__ == "__main__":
    unittest.main()
