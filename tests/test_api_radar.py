"""Pruebas de `GET /api/radar/{marco}` (pestaña 1️⃣ Radar y Decisión) con datos temporales aislados."""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
import numpy as np
import pandas as pd

from api.lectura_segura import limpiar_cache_paquete
from api.main import app
from api.rutas import radar
from api.rutas.radar import limpiar_cache_radar
from nucleo import config_persistencia, motor_estado
from nucleo.cuadro_ejecucion import AYUDA_COLUMNAS_TABLA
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


def _df_velas(n: int = 40, freq: str = "5min") -> pd.DataFrame:
    idx = pd.date_range("2026-04-15 09:30", periods=n, freq=freq, tz="America/New_York")
    close = np.linspace(100.0, 110.0, n)
    return pd.DataFrame(
        {
            "Open": close - 0.2,
            "High": close + 0.5,
            "Low": close - 0.5,
            "Close": close,
            "Volume": np.full(n, 10_000.0),
            "VWAP": close - 0.1,
            "ATR": np.full(n, 1.0),
        },
        index=idx,
    )


def _fila_cuadro(ticker: str, veredicto: str, score: float) -> dict:
    return {
        "Ticker": ticker, "Marco": "5m", "MTF_Corto": "3/3 LONG", "MTF_Largo": "2/3 LONG",
        "Mult_Macro": 1.0, "RVOL": 1.5, "Rango_ORB_%": 1.2, "ATR": 1.0, "Ext_ATR": 0.8,
        "Regimen": "TENDENCIA", "Dir_Tendencia": 1, "Divergencia": "-", "Espacio": "Libre",
        "E1_ORB": "LONG", "E4_SQZ": "NEUTRAL", "E6_PB": "NEUTRAL", "Setup": "RUPTURA",
        "Est_Neto": 4, "Ind_Neto": 2, "Flujo_Inst": 1, "Pct_Est": 55.0, "Pct_Ind": 25.0, "Pct_Flujo": 20.0,
        "Score_Total": score, "Confluencia_EMA": 1.1, "Sesgo": "0.0%", "Desaceleracion_%": 0.0,
        "Impulso": "-", "Acciones": 0, "Inversion_$": np.nan, "SL": np.nan, "TP": np.nan,
        "Riesgo_USD": np.nan, "Veredicto": veredicto,
    }


class TestApiRadar(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self._env_patch = patch.dict(os.environ, _env_aislado(self.base), clear=False)
        self._env_patch.start()
        limpiar_cache_paquete()
        limpiar_cache_radar()
        self.client = TestClient(app)

    def tearDown(self):
        limpiar_cache_paquete()
        limpiar_cache_radar()
        self._env_patch.stop()
        self._tmp.cleanup()

    def _publicar(self, *, favoritos=("NVDA",), firma="f1", vista=None) -> None:
        params = {
            "marco": "5m",
            "tickers": ["NVDA", "AAPL"],
            "capital": 25000.0,
            "riesgo_pct": 0.01,
            "gestion_riesgo_activa": True,
            "radar_vista": dict(vista or {}),
            "ntfy_tema": "tema-secreto-no-debe-salir",
        }
        foto = {
            "params": params,
            "estado_ui": {},
            "firma_eval": firma,
            "favoritos_ntfy": list(favoritos),
            "ntfy_tema": "tema-secreto-no-debe-salir",
        }
        self.assertTrue(motor_estado.guardar_foto_config(foto))
        cuadro = pd.DataFrame([_fila_cuadro("NVDA", "COMPRA", 7.5), _fila_cuadro("AAPL", "ESPERAR", 1.0)])
        intra = {tk: {"5m": _df_velas(), "15m": _df_velas(freq="15min")} for tk in ("NVDA", "AAPL")}
        diario = {tk: {"1D": _df_velas(freq="1D")} for tk in ("NVDA", "AAPL")}
        paquete = {
            "id": "paq-1",
            "slot": 1,
            "config": [],
            "tickers": ["NVDA", "AAPL"],
            "intra": intra,
            "diario": diario,
            "bloque_diario": 1,
            "descargado_en": 1_700_000_000.0,
            "cuadros": (None, pd.DataFrame(), cuadro),
            "firma_eval": firma,
            "estado_ui": {},
        }
        self.assertTrue(motor_estado.publicar_datos_vivo(paquete))

    def _vaciar_radar_con_posicion(self) -> dict:
        self._publicar()
        PositionManager.guardar_posiciones([
            {"id": "p1", "ticker": "NVDA", "marco": "5m", "direccion": "COMPRA", "estado": "ABIERTA", "ficticia": False,
             "cantidad": 10, "precio_entrada": 112.0, "sl": 111.0, "tp": 130.0, "entrada_ts": "2026-04-15T10:00:00-04:00"},
        ])
        foto = motor_estado.leer_foto_config()
        # Al guardar los ajustes la firma cambia: el Cuadro publicado con los activos de antes ya no vale.
        foto.update(params={**config_persistencia.cargar_configuracion(), **foto["params"], "tickers": []}, firma_eval="f2")
        config_persistencia.guardar_configuracion(foto["params"])
        self.assertTrue(motor_estado.guardar_foto_config(foto))
        return foto

    def test_apagar_entrar_y_salir_por_partes_cambia_el_cuadro_al_momento(self):
        self._publicar()

        def fila() -> dict:
            r = self.client.get("/api/radar/5m")
            self.assertEqual(r.status_code, 200)
            return next(f for f in r.json()["basico_filas"] if f["Ticker"] == "NVDA")

        guardar = lambda si: self.client.put(  # noqa: E731
            "/api/ajustes", json={"compartidos": {"entrada_por_partes": si, "salida_por_partes": si}}
        )
        guardar(True)  # el primer guardado completa la foto de mentira con los ajustes que le faltan
        antes = fila()
        self.assertGreater(antes["Entrada_Plan"]["partes"], 1)
        self.assertGreater(antes["Entrada_Plan"]["salida"]["partes"], 1)
        r = guardar(False)
        self.assertEqual((r.status_code, r.json().get("cambia_veredictos")), (200, False), r.text)
        plan = fila()["Entrada_Plan"]
        self.assertEqual((plan["partes"], plan["salida"]["partes"]), (1, 1))
        self.assertEqual(plan["motivos"], antes["Entrada_Plan"]["motivos"])

    def test_radar_sin_activos_lo_dice_y_conserva_las_operaciones_abiertas(self):
        self._vaciar_radar_con_posicion()
        for url in ("/api/radar/5m", "/api/radar/5m?prob_despues=true&primeros=5"):
            r = self.client.get(url)
            self.assertEqual(r.status_code, 200, r.text)
            d = r.json()
            self.assertFalse(d["disponible"])
            self.assertTrue(d["radar_vacio"])
            self.assertIn("no tiene activos", d["motivo"])
            self.assertEqual((d["filas"], d["basico_filas"], d["kpis"]), ([], [], None))
            self.assertEqual([p["ticker"] for p in d["posiciones_basico"]], ["NVDA"])
        self.assertIn("no tiene activos", self.client.get("/api/volumen/5m").json()["motivo"])
        # Grabar «todos» con el Radar vacío no graba los activos descargados por otros motivos (posiciones, SPY).
        r = self.client.post(
            "/api/replay/retro/iniciar",
            headers={"Origin": "http://127.0.0.1:8600"},
            json={"marcos": ["5m"], "alcance": "Todos los activos", "desde_ts_iso": "2026-04-15T10:00:00-04:00"},
        )
        self.assertEqual(r.status_code, 422)
        self.assertIn("no tiene activos", r.json()["detail"])

    def test_el_motor_sin_activos_en_el_radar_sigue_avisando_de_las_posiciones(self):
        from nucleo import ciclo_vivo as cv

        foto = self._vaciar_radar_con_posicion()
        self.assertEqual(cv.tickers_requeridos(foto["params"], foto), ["NVDA", "SPY"])
        datos = {tk: {"5m": _df_velas(), "1D": _df_velas(freq="1D")} for tk in ("NVDA", "SPY")}
        with patch.object(cv, "descargar_datos", return_value=datos), \
             patch.object(cv, "_mercado_abierto_para_avisos", return_value=True), \
             patch("nucleo.ntfy_transporte.requests.post") as post:
            post.return_value.status_code = 200
            res = cv.ejecutar_ciclo({})
        self.assertEqual(res["estado"], "ok")
        self.assertEqual(res["grabadas"], 0)
        self.assertEqual(res["ntfy"], 0)
        self.assertEqual(res["ntfy_posiciones"], 1)

    def test_trae_todas_las_columnas_y_el_resumen_del_grafico_las_suyas(self):
        # Las ocultas también llegan, con su grupo: la web las enseña al momento y deja filtrar por ellas.
        self._publicar(vista={"ocultas": ["Regimen", "RVOL"], "plegadas": ["cuadro"]})
        d = self.client.get("/api/radar/5m").json()
        self.assertTrue(d["disponible"], d["motivo"])
        grupos = {c["id"]: c["grupo"] for c in d["columnas"]}
        self.assertEqual((grupos["Ticker"], grupos["Veredicto"], grupos["RVOL"]), ("", "", "📐 Precio y volumen"))
        self.assertIn("Regimen", d["filas"][0])
        ids = [c["id"] for c in d["resumen_columnas"]]
        self.assertEqual(
            ids,
            ["Regimen", "Setup", "Divergencia", "Ext_ATR", "Espacio", "Impulso", "RVOL", "ATR", "Confluencia", "Prob_1R", "Veredicto"],
        )
        etiquetas = {c["id"]: c["etiqueta"] for c in d["resumen_columnas"]}
        self.assertEqual(etiquetas["Ext_ATR"], "Dist. VWAP")
        nvda = next(f for f in d["resumen_filas"] if f["Ticker"] == "NVDA")
        self.assertEqual(nvda["Regimen"].split()[0], "TENDENCIA")
        self.assertEqual(nvda["RVOL"], 1.5)

    def test_resumen_del_grafico_oculta_divergencia_fuera_de_5m(self):
        self._publicar()
        d = self.client.get("/api/radar/15m").json()
        if d["disponible"]:
            self.assertNotIn("Divergencia", [c["id"] for c in d["resumen_columnas"]])

    def test_marco_invalido_da_404(self):
        self.assertEqual(self.client.get("/api/radar/2h").status_code, 404)

    def test_sin_foto_ni_datos_responde_no_disponible_sin_500(self):
        r = self.client.get("/api/radar/5m")
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertFalse(d["disponible"])
        self.assertTrue(d["motivo"])

    def test_reutiliza_cuadro_publicado_con_columnas_ayuda_y_sin_secretos(self):
        self._publicar()
        r = self.client.get("/api/radar/5m")
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertTrue(d["disponible"], d["motivo"])
        self.assertEqual(d["origen"], "motor")
        self.assertEqual([f["Ticker"] for f in d["filas"]], ["NVDA", "AAPL"])
        ids = [c["id"] for c in d["columnas"]]
        self.assertEqual(ids[:2], ["Ticker", "Veredicto"])
        col_ticker = next(c for c in d["columnas"] if c["id"] == "Ticker")
        self.assertEqual(col_ticker["ayuda"], AYUDA_COLUMNAS_TABLA["Ticker"])
        etiquetas = {c["id"]: c["etiqueta"] for c in d["columnas"]}
        self.assertEqual(etiquetas.get("MTF_Corto"), "MTF Corto")
        self.assertTrue(etiquetas.get("Prob_1R", "").startswith("Prob. Éxito ("))
        self.assertEqual(d["favoritos"], ["NVDA"])
        self.assertEqual(d["kpis"]["marco"], "5m")
        self.assertEqual(d["kpis"]["compras"], 1)
        self.assertEqual(d["kpis"]["ventas"], 0)
        self.assertNotIn("tema-secreto-no-debe-salir", json.dumps(d))

    def test_marco_sin_ajustes_guardados_explica_el_motivo(self):
        self._publicar()
        d = self.client.get("/api/radar/1h").json()
        self.assertFalse(d["disponible"])
        self.assertIn("1h", d["motivo"])

    def test_con_posicion_abierta_muestra_aviso_de_capital(self):
        self._publicar()
        PositionManager.guardar_posiciones(
            [
                {
                    "id": "pos-1",
                    "ticker": "MSFT",
                    "direccion": "LONG",
                    "estado": "ABIERTA",
                    "precio_entrada": 100.0,
                    "cantidad": 50,
                    "sl": 95.0,
                    "tp": 110.0,
                    "ficticia": False,
                }
            ]
        )
        d = self.client.get("/api/radar/5m").json()
        self.assertTrue(d["disponible"], d["motivo"])
        self.assertIsNotNone(d["aviso_capital"])
        self.assertIn("capital", d["aviso_capital"]["texto"].lower())

    def test_la_tabla_sale_antes_que_la_prob_exito(self):
        self._publicar()
        completo = self.client.get("/api/radar/5m").json()
        self.assertFalse(completo["prob_pendiente"])
        limpiar_cache_radar()
        seguir, veces, original = threading.Event(), [], radar._modelo_calibracion

        def lento(*a, **k):
            veces.append(1)
            seguir.wait(10)
            return original(*a, **k)

        def sin_prob(filas):
            return [{k: v for k, v in f.items() if k not in ("Prob_1R", "Entrada")} for f in filas]

        with (
            patch.object(radar, "_modelo_calibracion", side_effect=lento),
            patch.object(radar, "_ESPERA_PROB_SEG", 0.01),
            patch.object(radar, "_precalentar_marcos_en_fondo"),
        ):
            d = self.client.get("/api/radar/5m?prob_despues=true").json()
            self.assertTrue(d["prob_pendiente"])
            self.assertEqual({f["Prob_1R"] for f in d["resumen_filas"]}, {radar.PROB_PENDIENTE})
            self.assertEqual({f["Entrada_Plan"] for f in d["basico_filas"]}, {None})
            self.assertEqual(sin_prob(d["filas"]), sin_prob(completo["filas"]))
            # La segunda petición espera a ese mismo cálculo (no lo repite) y trae la tabla entera.
            threading.Timer(0.05, seguir.set).start()
            final = self.client.get("/api/radar/5m").json()
            self.assertEqual((final["prob_pendiente"], final["filas"], len(veces)), (False, completo["filas"], 1))
            self.assertFalse(self.client.get("/api/radar/5m?prob_despues=true").json()["prob_pendiente"])

    def test_primero_los_activos_a_la_vista(self):
        from intraday_advisor import MultiTimeframeIntradayAdvisor
        from nucleo.config_persistencia import cargar_configuracion

        self._publicar()
        lista = ["TSLA", "NVDA", "SPY", "AAPL", "MSFT", "AMD", "META"]
        paquete = motor_estado.leer_datos_vivo("paq-1")
        paquete.update(tickers=lista, intra={t: {"5m": _df_velas()} for t in lista}, diario={}, cuadros=None)
        motor_estado.publicar_datos_vivo(paquete)
        foto = motor_estado.leer_foto_config()
        foto["params"] = {**cargar_configuracion(), **foto["params"], "tickers": lista, "favoritos_ejecucion": ["AMD"], "grabar_senales": True}
        motor_estado.guardar_foto_config(foto)
        limpiar_cache_paquete()

        evaluados, original = [], MultiTimeframeIntradayAdvisor.generar_tableros

        def espia(advisor, datos, tickers=None, marco="5m"):
            evaluados.append(list(tickers))
            return original(advisor, datos, tickers, marco=marco)

        with (
            patch.object(MultiTimeframeIntradayAdvisor, "generar_tableros", espia),
            patch("signal_history.SignalHistoryManager.registrar_senales_desde_cuadro") as grabar,
            patch.object(radar, "_precalentar_marcos_en_fondo"),
        ):
            p = self.client.get("/api/radar/5m?prob_despues=true&visibles=aapl,nvda,otro").json()
            self.assertEqual((p["disponible"], p["parcial"], p["prob_pendiente"], p["kpis"]), (True, True, True, None), p["motivo"])
            # Solo lo que se ve y los favoritos, y nada que no sea pintar la pantalla.
            self.assertEqual(evaluados, [["NVDA", "AAPL", "AMD"]])
            grabar.assert_not_called()
            self.assertEqual((p["heatmap_estrategias"], p["favoritos"]), ([], ["AMD"]))
            # Todas las filas, en el orden de 📡 Activos en Radar.
            self.assertEqual([f["Ticker"] for f in p["filas"]], lista)
            self.assertEqual({f["Ticker"] for f in p["filas"] if f["Veredicto"] == radar.PROB_PENDIENTE}, set(lista) - {"NVDA", "AAPL", "AMD"})

            d = self.client.get("/api/radar/5m?prob_despues=true").json()
            self.assertEqual((d["parcial"], len(evaluados), len(evaluados[-1])), (False, 2, len(lista)))
            self.assertIsNotNone(d["kpis"])
            grabar.assert_called()
            hechas = {f["Ticker"]: f for f in p["filas"]}
            for f in d["filas"]:
                if f["Ticker"] in ("NVDA", "AAPL", "AMD"):
                    quita = ("Prob_1R", "Entrada")
                    self.assertEqual({k: v for k, v in f.items() if k not in quita}, {k: v for k, v in hechas[f["Ticker"]].items() if k not in quita})
            # Con los 51 ya calculados no hay adelanto: se usan.
            self.assertFalse(self.client.get("/api/radar/5m?prob_despues=true&primeros=2").json()["parcial"])
            self.assertEqual(len(evaluados), 2)

            limpiar_cache_radar()
            self.assertTrue(self.client.get("/api/radar/5m?prob_despues=true&primeros=2").json()["parcial"])
            self.assertEqual(evaluados[-1], ["TSLA", "NVDA", "AMD"])
            limpiar_cache_radar()
            o = self.client.get("/api/radar/5m?prob_despues=true&visibles=NVDA").json()
            self.assertTrue(o["parcial"])
            self.assertEqual([f["Veredicto"] != radar.PROB_PENDIENTE for f in o["filas"]], [t in ("NVDA", "AMD") for t in lista])
            limpiar_cache_radar()
            self.assertTrue(self.client.get("/api/radar/5m?prob_despues=true&primeros=3").json()["parcial"])  # 4 de 7
            limpiar_cache_radar()
            self.assertFalse(self.client.get("/api/radar/5m?prob_despues=true&primeros=4").json()["parcial"])  # 5 de 7
            # Quien no lo pide (el modo básico, los planes de entrada…) recibe siempre todo.
            self.assertFalse(self.client.get("/api/radar/5m?visibles=AAPL").json()["parcial"])

    def test_no_escribe_en_archivos_de_datos(self):
        self._publicar()
        antes = {p.name: p.stat().st_mtime_ns for p in (self.base / ".motor").iterdir()}
        self.client.get("/api/radar/5m")
        despues = {p.name: p.stat().st_mtime_ns for p in (self.base / ".motor").iterdir()}
        self.assertEqual(antes, despues)
        self.assertFalse((self.base / "senales.db").exists())

    def test_devuelve_heatmaps_y_permite_guardar_cache_y_favoritos(self):
        self._publicar()
        cuadro_ind = pd.DataFrame(
            [
                {"Ticker": "NVDA", "I1_EMA": "ALCISTA", "I2_ADX": "ALCISTA", "I3_RSI": "NEUTRAL", "I4_BB": "ALCISTA"},
                {"Ticker": "AAPL", "I1_EMA": "BAJISTA", "I2_ADX": "NEUTRAL", "I3_RSI": "BAJISTA", "I4_BB": "NEUTRAL"},
            ]
        )
        cuadro_est = pd.DataFrame([_fila_cuadro("NVDA", "COMPRA", 7.5), _fila_cuadro("AAPL", "ESPERAR", 1.0)])
        paquete = motor_estado.leer_datos_vivo("paq-1")
        paquete["cuadros"] = (None, cuadro_ind, cuadro_est)
        motor_estado.publicar_datos_vivo(paquete)
        limpiar_cache_paquete()

        d = self.client.get("/api/radar/5m").json()
        self.assertEqual(d["heatmap_estrategias_cols"], ["E1_ORB", "E4_SQZ", "E6_PB"])
        self.assertEqual(len(d["heatmap_estrategias"]), 2)
        self.assertEqual(d["heatmap_indicadores_cols"], ["I1_EMA", "I2_ADX", "I3_RSI", "I4_BB"])
        self.assertEqual(len(d["heatmap_indicadores"]), 2)

        r_cache = self.client.put(
            "/api/radar/cache-tickers",
            json={"tickers": ["nvda", "aapl"], "origen": "Cuadro Detallado"},
            headers={"Origin": "http://127.0.0.1:8600", "Content-Type": "application/json"},
        )
        self.assertEqual(r_cache.status_code, 200, r_cache.text)
        self.assertEqual(r_cache.json()["tickers"], ["NVDA", "AAPL"])
        d2 = self.client.get("/api/radar/5m").json()
        self.assertEqual(d2["tickers_cache"], ["NVDA", "AAPL"])

        r_fav = self.client.put(
            "/api/ajustes",
            json={"compartidos": {"favoritos_ejecucion": ["aapl"], "cache_precargada": True}},
            headers={"Origin": "http://127.0.0.1:8600", "Content-Type": "application/json"},
        )
        self.assertEqual(r_fav.status_code, 200, r_fav.text)
        self.assertEqual(motor_estado.leer_foto_config()["favoritos_ntfy"], ["AAPL"])

        # Preserva otras claves de .ticker_cache.json (p. ej. listas_ui) al guardar nueva caché
        ruta_cache = Path(os.environ["TRADING_TICKER_CACHE_JSON"])
        payload = json.loads(ruta_cache.read_text(encoding="utf-8"))
        payload["listas_ui"] = {"tab3_grafico": {"tickers": ["SPY"], "activo": "SPY"}}
        ruta_cache.write_text(json.dumps(payload), encoding="utf-8")

        r_put2 = self.client.put(
            "/api/cache-tickers",
            json={"tickers": ["msft", "nvda"], "origen": "Mapas de calor"},
            headers={"Origin": "http://127.0.0.1:8600", "Content-Type": "application/json"},
        )
        self.assertEqual(r_put2.status_code, 200, r_put2.text)
        guardado_disco = json.loads(ruta_cache.read_text(encoding="utf-8"))
        self.assertEqual(guardado_disco["tickers"], ["MSFT", "NVDA"])
        self.assertEqual(guardado_disco["listas_ui"]["tab3_grafico"]["activo"], "SPY")

        r_get_cache = self.client.get("/api/cache-tickers")
        self.assertEqual(r_get_cache.status_code, 200)
        self.assertEqual(r_get_cache.json()["tickers"], ["MSFT", "NVDA"])
        self.assertTrue(r_get_cache.json()["cache_precargada"])


if __name__ == "__main__":
    unittest.main()
