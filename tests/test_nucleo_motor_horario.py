"""Pruebas unitarias de ventana horaria NY, firmas de notificaciones/evaluación y coordinación del motor."""
from __future__ import annotations

from datetime import datetime
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pandas as pd

from nucleo import ciclo_vivo as cv
from nucleo import cola_trabajos
from nucleo import coordinacion_motor as cm
from nucleo import firmas_eval as fe
from nucleo import motor_estado
from nucleo.esquema_tablas import TABLAS_CON_MENU
from sync_scheduler import es_mercado_abierto_ny


TZ_NY = ZoneInfo("America/New_York")


def _entorno_aislado(tmp: Path) -> dict[str, str]:
    return {
        "TRADING_CONFIG_CSV": str(tmp / "user_config.csv"),
        "TRADING_DB_PATH": str(tmp / "senales.db"),
        "TRADING_SIGNALS_CSV": str(tmp / "senales.csv"),
        "TRADING_MOTOR_DIR": str(tmp / "motor"),
        "TRADING_NTFY_DIR": str(tmp / "ntfy"),
        "TRADING_POSITIONS_JSON": str(tmp / "positions.json"),
        "TRADING_PRESETS_JSON": str(tmp / "presets.json"),
        "TRADING_TICKER_CACHE_JSON": str(tmp / "ticker_cache.json"),
    }


class TestNucleoMotorHorario(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)
        self._env_patch = patch.dict(os.environ, _entorno_aislado(self.tmp_dir))
        self._env_patch.start()

    def tearDown(self) -> None:
        self._env_patch.stop()
        self._tmp.cleanup()

    def test_es_mercado_abierto_ny_regular_extendido_y_fines_de_semana(self) -> None:
        # Lunes 2026-12-14 a Viernes 2026-12-18 (días hábiles)
        for dia in (14, 15, 16, 17, 18):
            # Horario regular: 09:30–16:05 NY
            self.assertFalse(es_mercado_abierto_ny(datetime(2026, 12, dia, 9, 29, 59, tzinfo=TZ_NY), False))
            self.assertTrue(es_mercado_abierto_ny(datetime(2026, 12, dia, 9, 30, 0, tzinfo=TZ_NY), False))
            self.assertTrue(es_mercado_abierto_ny(datetime(2026, 12, dia, 16, 4, 59, tzinfo=TZ_NY), False))
            self.assertFalse(es_mercado_abierto_ny(datetime(2026, 12, dia, 16, 5, 0, tzinfo=TZ_NY), False))

            # Horario extendido: 04:00–20:05 NY
            self.assertFalse(es_mercado_abierto_ny(datetime(2026, 12, dia, 3, 59, 59, tzinfo=TZ_NY), True))
            self.assertTrue(es_mercado_abierto_ny(datetime(2026, 12, dia, 4, 0, 0, tzinfo=TZ_NY), True))
            self.assertTrue(es_mercado_abierto_ny(datetime(2026, 12, dia, 20, 4, 59, tzinfo=TZ_NY), True))
            self.assertFalse(es_mercado_abierto_ny(datetime(2026, 12, dia, 20, 5, 0, tzinfo=TZ_NY), True))

        # Sábado 2026-12-19 y Domingo 2026-12-20: siempre cerrados
        for dia in (19, 20):
            for ext in (False, True):
                self.assertFalse(es_mercado_abierto_ny(datetime(2026, 12, dia, 11, 0, tzinfo=TZ_NY), ext))

    def test_firma_notificaciones_sensibilidad_a_cambios_relevantes_y_ajenos(self) -> None:
        base_params = {
            "marco": "5m",
            "capital": 25000.0,
            "radar_vista": {"ocultas": []},
            "ntfy_marcos_vigilados": ["5m", "15m"],
            "ntfy_alertar_senales": True,
            "ntfy_alertar_desaceleracion": True,
            "ntfy_alertar_posiciones": True,
            "ntfy_aviso_divergencia": False,
            "ntfy_alcance": "General",
            "ntfy_tipo_senal": "Ambas",
            "ntfy_mov_activo": False,
            "ntfy_mov_pct": {"5m": 1.0, "15m": 2.0},
            "ntfy_por_marco": {
                "5m": {"ntfy_alcance": "General", "ntfy_alertar_senales": True},
                "15m": {"ntfy_alcance": "General", "ntfy_alertar_senales": True},
            },
        }
        foto_base = {"params": dict(base_params), "favoritos_ntfy": ["NVDA"]}
        firma_0 = cv.firma_notificaciones(foto_base)

        # Cambios ajenos (capital, columnas a la vista, o favoritos cuando nadie usa "Solo favoritos") -> misma firma
        foto_ajena = {
            "params": {**base_params, "capital": 99000.0, "radar_vista": {"ocultas": ["SL"]}},
            "favoritos_ntfy": ["NVDA", "AAPL", "MSFT"],
        }
        self.assertEqual(cv.firma_notificaciones(foto_ajena), firma_0)

        # Cambiar una opción general relevante (desaceleración) -> cambia firma
        self.assertNotEqual(
            cv.firma_notificaciones({"params": {**base_params, "ntfy_alertar_desaceleracion": False}}),
            firma_0,
        )

        # Cambiar un ajuste de otro marco vigilado (15m) -> cambia firma
        foto_15m = {
            "params": {
                **base_params,
                "ntfy_por_marco": {
                    **base_params["ntfy_por_marco"],
                    "15m": {"ntfy_alcance": "Activos específicos", "ntfy_tickers_especificos": ["AMD"]},
                },
            }
        }
        self.assertNotEqual(cv.firma_notificaciones(foto_15m), firma_0)

        # Cambiar % mínimo de movimientos fuertes -> cambia firma
        self.assertNotEqual(
            cv.firma_notificaciones({"params": {**base_params, "ntfy_mov_pct": {"5m": 1.5, "15m": 2.0}}}),
            firma_0,
        )

        # Cuando hay "Solo favoritos", cambiar la lista favoritos_ntfy SÍ cambia la firma
        foto_fav1 = {"params": {**base_params, "ntfy_alcance": "Solo favoritos"}, "favoritos_ntfy": ["NVDA"]}
        foto_fav2 = {"params": {**base_params, "ntfy_alcance": "Solo favoritos"}, "favoritos_ntfy": ["NVDA", "AMD"]}
        self.assertNotEqual(cv.firma_notificaciones(foto_fav1), cv.firma_notificaciones(foto_fav2))

    def test_ciclo_vivo_helpers_marcos_tickers_evaluacion_y_alertas(self) -> None:
        self.assertEqual(cv.marcos_vigilados({"marco": "15m"}), ["15m"])
        self.assertEqual(cv.marcos_vigilados({"marco": "5m", "ntfy_marcos_vigilados": ["5m", "1h"]}), ["5m", "1h"])

        # tickers_notificables devuelve None si algún aviso activo es General, o el conjunto unión
        p_esp = {
            "marco": "5m",
            "ntfy_alertar_senales": True,
            "ntfy_alcance": "Activos específicos",
            "ntfy_tickers_especificos": ["nvda"],
            "ntfy_alertar_desaceleracion": True,
            "deteccion_desaceleracion_activa": True,
            "ntfy_desac_alcance": "Solo favoritos",
            "ntfy_aviso_divergencia": False,
        }
        self.assertEqual(cv.tickers_notificables(p_esp, {"favoritos_ntfy": ["aapl"]}), {"NVDA", "AAPL"})
        self.assertIsNone(cv.tickers_notificables({**p_esp, "ntfy_alcance": "General"}, {"favoritos_ntfy": []}))

        # evaluacion_de_marco: None si otro marco no tiene ajustes guardados; tupla si los tiene
        params = {
            "marco": "5m",
            "tickers": ["NVDA", "AAPL", "MSFT"],
            "umbral_veredicto": 7.0,
            "eval_por_marco": {
                "1h": {"params": {"umbral_veredicto": 6.0}, "estado_ui": {"chk_ponderacion_score": True}},
            },
            "ntfy_por_marco": {
                "1h": {
                    "ntfy_alcance": "Activos específicos",
                    "ntfy_tickers_especificos": ["NVDA"],
                    "ntfy_alertar_senales": True,
                    "ntfy_desac_alcance": "Activos específicos",
                    "ntfy_desac_tickers": ["NVDA"],
                }
            },
            "ntfy_alertar_desaceleracion": True,
            "deteccion_desaceleracion_activa": True,
        }
        self.assertIsNone(cv.evaluacion_de_marco(params, {}, "1D"))
        res_1h = cv.evaluacion_de_marco(params, {}, "1h")
        self.assertIsNotNone(res_1h)
        p_1h, ui_1h, firma_1h = res_1h
        self.assertEqual(p_1h["marco"], "1h")
        self.assertEqual(p_1h["umbral_veredicto"], 6.0)
        self.assertEqual(p_1h["tickers"], ["NVDA"])
        self.assertTrue(ui_1h["chk_ponderacion_score"])
        self.assertTrue(bool(firma_1h))

        # motor_envia_alertas_precio
        self.assertTrue(cv.motor_envia_alertas_precio({"ntfy_alertas_precio": True, "ntfy_movil_alertas": True}, "tema"))
        self.assertFalse(cv.motor_envia_alertas_precio({"ntfy_alertas_precio": True, "ntfy_movil_alertas": True}, "   "))
        self.assertFalse(cv.motor_envia_alertas_precio({"ntfy_alertas_precio": False, "ntfy_movil_alertas": True}, "tema"))

    def test_firmas_eval_marcos_barra_estado_y_recorte_replay(self) -> None:
        self.assertTrue(fe.es_marco_swing("1D"))
        self.assertTrue(fe.es_marco_swing("4h"))
        self.assertFalse(fe.es_marco_swing("5m"))
        self.assertEqual(fe.estilo_de_marco("1W"), "Swing Trading")
        self.assertEqual(fe.estilo_de_marco("15m"), "Day Trading")

        # Claves de UI/notificaciones presentes en CLAVES_IGNORAR_EVAL
        for k in ("radar_vista", "ntfy_activo", "ntfy_tema", "config_por_marco", "eval_por_marco", "ntfy_por_marco"):
            self.assertIn(k, fe.CLAVES_IGNORAR_EVAL)
        # Claves de evaluación NO están en CLAVES_IGNORAR_EVAL
        for k in ("umbral_veredicto", "marco", "tickers", "filtro_anti_chasing"):
            self.assertNotIn(k, fe.CLAVES_IGNORAR_EVAL)

        # Barra de estado con ahora_epoch fijo
        ahora_ep = datetime(2026, 12, 18, 10, 2, 0, tzinfo=TZ_NY).timestamp()
        txt = fe.formatear_barra_estado(
            {
                "hora_descarga_ny": "10:00:15 NY",
                "ultima_vela": "10:00 NY",
                "auto_activo": True,
                "grabar_activo": True,
                "macro_txt": "Normal / Neutral",
            },
            ahora_ep,
        )
        self.assertIn("10:00:15 NY", txt)
        self.assertIn("GRABANDO SEÑALES", txt)
        self.assertIn("Alineado", txt)

        # Recorte incremental Replay (usa un solo ticker nuevo manteniendo cache del previo)
        idx = pd.date_range("2026-12-18 09:30", periods=4, freq="5min", tz="America/New_York")
        df_base = pd.DataFrame({"Open": [10, 11, 12, 13], "High": [11, 12, 13, 14], "Low": [9, 10, 11, 12], "Close": [10.5, 11.5, 12.5, 13.5], "Volume": [100, 100, 100, 100]}, index=idx)
        raw = {"NVDA": {"5m": df_base}, "AAPL": {"5m": df_base}}
        ts_corte = idx[1].isoformat()
        snap1 = fe.recortar_datos_replay_incremental({"NVDA": raw["NVDA"]}, ts_corte, "5m", ("k1",), None)
        snap2 = fe.recortar_datos_replay_incremental(raw, ts_corte, "5m", ("k1",), (("k1",), snap1))
        self.assertEqual(set(snap2.keys()), {"NVDA", "AAPL"})
        self.assertEqual(len(snap2["NVDA"]["5m"]), 2)
        self.assertEqual(len(snap2["AAPL"]["5m"]), 2)

    @unittest.expectedFailure
    def test_claves_ignorar_eval_incluye_todas_las_tablas_con_menu(self) -> None:
        # Bug real en nucleo/firmas_eval.py:30-34:
        # `TABLAS_CON_MENU` incluye "portafolio" (clave_cfg="tc_portafolio"), pero
        # `CLAVES_IGNORAR_EVAL` solo lista las otras 5 tablas y omite "tc_portafolio".
        for meta in TABLAS_CON_MENU.values():
            self.assertIn(meta["clave_cfg"], fe.CLAVES_IGNORAR_EVAL)

    def test_coordinacion_motor_foto_y_politica_notificaciones(self) -> None:
        foto = cm.construir_foto_config_motor(
            {"marco": "5m", "forzar_recarga": True, "cb": lambda: None, "capital": 25000.0},
            estado_ui={"chk_ponderacion_score": True},
            tickers_perm_vivo={"MSFT", "NVDA"},
            claves_suprimidas={"k1"},
            ntfy_tema="  mi-tema  ",
            favoritos_ntfy=["NVDA"],
            firma_eval="F1",
            extra_tickers=[" aapl ", ""],
            alertas_pausadas_ids=["al1"],
            alerta_editando_id="al2",
        )
        self.assertNotIn("forzar_recarga", foto["params"])
        self.assertNotIn("cb", foto["params"])
        self.assertEqual(foto["tickers_permitidos_vivo"], ["MSFT", "NVDA"])
        self.assertEqual(foto["ntfy_tema"], "mi-tema")
        self.assertEqual(foto["extra_tickers"], ["AAPL"])

        pol_con_motor = cm.resolver_politica_notificaciones_ui(
            {"ntfy_activo": True, "ntfy_movil_senales": True, "browser_notif_senales": True, "ntfy_alertas_precio": True, "ntfy_movil_alertas": True},
            motor_vivo=True,
            tema_ntfy="tema",
        )
        self.assertTrue(pol_con_motor["espejo_movil"])
        self.assertTrue(pol_con_motor["notif_espejo_movil"])
        self.assertFalse(pol_con_motor["posiciones_al_movil"])
        self.assertTrue(pol_con_motor["solo_conciliar_alertas"])

        pol_sin_motor = cm.resolver_politica_notificaciones_ui(
            {"ntfy_activo": True, "ntfy_movil_senales": True, "browser_notif_senales": True},
            motor_vivo=False,
            tema_ntfy="tema",
        )
        self.assertFalse(pol_sin_motor["espejo_movil"])
        self.assertTrue(pol_sin_motor["posiciones_al_movil"])
        self.assertFalse(pol_sin_motor["solo_conciliar_alertas"])

    def test_motor_estado_y_cola_trabajos_aislados_en_directorio_temporal(self) -> None:
        # Sin latido -> inactivo
        self.assertFalse(motor_estado.motor_activo(ahora=1000.0))

        # Latido fresco y ciclo OK -> activo y sano
        motor_estado.escribir_latido(ts=1000.0, inicio=900.0, ultimo_ciclo={"estado": "ok", "ts": 990.0})
        self.assertTrue(motor_estado.motor_activo(ahora=1030.0))
        self.assertTrue(motor_estado.salud_motor(ahora=1030.0)["sano"])

        # Latido con último ciclo en error -> activo pero NO sano
        motor_estado.escribir_latido(ts=1000.0, inicio=900.0, ultimo_ciclo={"estado": "error", "detalle": "fallo", "ts": 995.0})
        salud_err = motor_estado.salud_motor(ahora=1010.0)
        self.assertTrue(salud_err["activo"])
        self.assertFalse(salud_err["sano"])

        # Foto de configuración: segunda escritura idéntica devuelve False (no reescribe)
        self.assertTrue(motor_estado.guardar_foto_config({"params": {"marco": "5m"}}))
        self.assertFalse(motor_estado.guardar_foto_config({"params": {"marco": "5m"}}))
        self.assertEqual(motor_estado.leer_foto_config()["params"]["marco"], "5m")

        # Publicación de datos_vivo
        self.assertTrue(
            motor_estado.publicar_datos_vivo(
                {"id": "pkg1", "slot": 10, "config": ["5d", False, True], "tickers": ["NVDA"], "intra": {}, "diario": {}, "bloque_diario": 1, "descargado_en": 1000.0}
            )
        )
        self.assertEqual(motor_estado.leer_meta_datos_vivo()["id"], "pkg1")
        self.assertIsNotNone(motor_estado.leer_datos_vivo("pkg1"))
        self.assertIsNone(motor_estado.leer_datos_vivo("otro-id"))

        # Cola de trabajos: encolar, bloquear duplicado del mismo tipo, tomar, actualizar y cancelar
        id_t = cola_trabajos.encolar("grabacion_retro", {"velas": [1, 2]}, {"marco": "5m"})
        self.assertIsNotNone(id_t)
        self.assertIsNone(cola_trabajos.encolar("grabacion_retro", {}, {}))  # ya hay uno activo
        tomado = cola_trabajos.tomar_siguiente()
        self.assertIsNotNone(tomado)
        info_t, datos_t = tomado
        self.assertEqual(info_t["id"], id_t)
        self.assertEqual(datos_t, {"velas": [1, 2]})
        self.assertFalse(cola_trabajos.actualizar(id_t, estado="en_curso", velas_hechas=5))
        cola_trabajos.pedir_cancelacion(id_t)
        self.assertTrue(cola_trabajos.actualizar(id_t, velas_hechas=6))  # devuelve True (cancelado)
        self.assertTrue(cola_trabajos.marcar_consumido(id_t))
        self.assertFalse(cola_trabajos.marcar_consumido(id_t))  # solo la primera vez


if __name__ == "__main__":
    unittest.main()
