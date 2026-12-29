"""Pruebas unitarias para `nucleo/config_persistencia.py`, `config_schema.py` y `config_por_marco.py`."""
from __future__ import annotations

import copy
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from nucleo import config_persistencia as cp
from nucleo import config_por_marco as cpm
from nucleo import config_schema as cs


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


class TestNucleoConfig(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)
        self._env_patch = patch.dict(os.environ, _entorno_aislado(self.tmp_dir))
        self._env_patch.start()

    def tearDown(self) -> None:
        self._env_patch.stop()
        self._tmp.cleanup()

    def test_ida_y_vuelta_valores_por_defecto(self) -> None:
        defaults = cs._valores_por_defecto()
        ruta = cp.guardar_configuracion(defaults, session_state={})
        self.assertEqual(Path(ruta), (self.tmp_dir / "user_config.csv").resolve())
        cargado = cp.cargar_configuracion()

        for clave in (
            "marco",
            "capital",
            "ratio_rr",
            "exposicion_max_pct",
            "permitir_fraccionadas",
            "metodo_sl",
            "periodo",
            "horario_extendido",
            "auto_refresh",
            "ntfy_activo",
            "ntfy_alcance",
            "ntfy_tipo_senal",
            "sensibilidad_desaceleracion",
        ):
            self.assertEqual(cargado[clave], defaults[clave], f"Diferencia en clave {clave}")
        self.assertAlmostEqual(cargado["riesgo_pct"], defaults["riesgo_pct"], places=4)
        self.assertEqual(cargado["tickers"], defaults["tickers"])

    def test_ida_y_vuelta_valores_personalizados(self) -> None:
        cfg = cs._valores_por_defecto()
        cfg.update(
            {
                "marco": "15m",
                "capital": 42000.0,
                "riesgo_pct": 1.25,
                "ratio_rr": 2.5,
                "tickers": ["NVDA", "AMD", "MSFT"],
                "favoritos_ejecucion": ["NVDA"],
                "horario_extendido": True,
                "umbral_veredicto": 6.5,
                "usar_umbral_personalizado": True,
                "ntfy_alcance": "Activos específicos",
                "ntfy_tipo_senal": "Solo COMPRA",
                "ntfy_tickers_especificos": ["NVDA", "MSFT"],
                "ntfy_reglas_tickers": {"NVDA": "Solo COMPRA", "MSFT": "Ambas"},
                "ntfy_marcos_vigilados": ["5m", "15m", "1h"],
                "ntfy_desac_alcance": "Solo favoritos",
                "ntfy_desac_tipo": "Solo COMPRA",
                "ntfy_mov_activo": True,
                "ntfy_mov_direccion": "Solo subidas",
                "ntfy_mov_marcos": ["5m", "15m", "1D"],
                "ntfy_mov_pct": {"5m": 1.5, "15m": 2.5, "1h": 3.0, "4h": 4.0, "1D": 5.5, "1W": 8.0},
                "config_por_marco": {
                    "5m": {"umbral_veredicto": 7.0, "ratio_rr": 2.0},
                    "15m": {"umbral_veredicto": 6.5, "ratio_rr": 2.5},
                },
                "eval_por_marco": {
                    "5m": {"params": {"umbral_veredicto": 7.0}, "estado_ui": {"chk_ponderacion_score": False}},
                    "15m": {"params": {"umbral_veredicto": 6.5}, "estado_ui": {"chk_ponderacion_score": True}},
                },
                "ntfy_por_marco": {
                    "5m": {"ntfy_alcance": "General", "ntfy_alertar_senales": True},
                    "15m": {"ntfy_alcance": "Solo favoritos", "ntfy_alertar_senales": False},
                },
            }
        )
        cp.guardar_configuracion(cfg, session_state={})
        cargado = cp.cargar_configuracion()

        self.assertEqual(cargado["marco"], "15m")
        self.assertAlmostEqual(cargado["capital"], 42000.0)
        self.assertAlmostEqual(cargado["riesgo_pct"], 1.25)
        self.assertAlmostEqual(cargado["ratio_rr"], 2.5)
        self.assertEqual(cargado["tickers"], ["NVDA", "AMD", "MSFT"])
        self.assertTrue(cargado["horario_extendido"])
        self.assertEqual(cargado["ntfy_marcos_vigilados"], ["5m", "15m", "1h"])
        self.assertEqual(cargado["ntfy_desac_alcance"], "Solo favoritos")
        self.assertTrue(cargado["ntfy_mov_activo"])
        self.assertEqual(cargado["ntfy_mov_direccion"], "Solo subidas")
        self.assertEqual(cargado["ntfy_mov_pct"]["15m"], 2.5)
        self.assertEqual(cargado["config_por_marco"]["5m"]["umbral_veredicto"], 7.0)
        self.assertEqual(cargado["config_por_marco"]["15m"]["ratio_rr"], 2.5)
        self.assertEqual(cargado["eval_por_marco"]["15m"]["estado_ui"]["chk_ponderacion_score"], True)
        self.assertEqual(cargado["ntfy_por_marco"]["5m"]["ntfy_alcance"], "General")
        self.assertFalse(cargado["ntfy_por_marco"]["15m"]["ntfy_alertar_senales"])

    def test_ajustes_por_marco_guardar_un_marco_no_altera_otros(self) -> None:
        cfg = cs._valores_por_defecto()
        cfg["config_por_marco"] = {
            "5m": {"umbral_veredicto": 7.5, "ratio_rr": 2.0},
            "1h": {"umbral_veredicto": 6.0, "ratio_rr": 3.0},
        }
        cfg["ntfy_por_marco"] = {
            "5m": {"ntfy_alcance": "General", "ntfy_alertar_senales": True},
            "1h": {"ntfy_alcance": "Solo favoritos", "ntfy_alertar_senales": True},
        }
        cp.guardar_configuracion(cfg, session_state={})

        # Modificamos solo el marco 5m y guardamos
        actual = cp.cargar_configuracion()
        actual["config_por_marco"]["5m"]["umbral_veredicto"] = 8.0
        actual["ntfy_por_marco"]["5m"]["ntfy_alertar_senales"] = False
        cp.guardar_configuracion(actual, session_state={})

        final = cp.cargar_configuracion()
        self.assertEqual(final["config_por_marco"]["5m"]["umbral_veredicto"], 8.0)
        self.assertEqual(final["config_por_marco"]["1h"], {"umbral_veredicto": 6.0, "ratio_rr": 3.0})
        self.assertFalse(final["ntfy_por_marco"]["5m"]["ntfy_alertar_senales"])
        self.assertEqual(
            final["ntfy_por_marco"]["1h"],
            {"ntfy_alcance": "Solo favoritos", "ntfy_alertar_senales": True},
        )

    def test_guardar_con_params_incompleto_no_vacia_otros_marcos(self) -> None:
        cfg = cs._valores_por_defecto()
        cfg["config_por_marco"] = {
            "5m": {"umbral_veredicto": 7.0},
            "1D": {"umbral_veredicto": 5.5, "ratio_rr": 3.0},
        }
        cfg["eval_por_marco"] = {
            "1D": {"params": {"umbral_veredicto": 5.5}, "estado_ui": {}},
        }
        cfg["ntfy_por_marco"] = {
            "1D": {"ntfy_alcance": "Solo favoritos", "ntfy_alertar_senales": True},
        }
        cp.guardar_configuracion(cfg, session_state={})

        incompleto = cs._valores_por_defecto()
        incompleto.pop("config_por_marco", None)
        incompleto.pop("eval_por_marco", None)
        incompleto.pop("ntfy_por_marco", None)
        cp.guardar_configuracion(incompleto, session_state={})

        tras_guardar = cp.cargar_configuracion()
        self.assertIn("1D", tras_guardar["config_por_marco"])
        self.assertIn("1D", tras_guardar["eval_por_marco"])
        self.assertIn("1D", tras_guardar["ntfy_por_marco"])

    def test_guardar_claves_preserva_resto_y_actualiza_cfg_inicial(self) -> None:
        cfg = cs._valores_por_defecto()
        cfg["capital"] = 33000.0
        cfg["marco"] = "1h"
        cfg["config_por_marco"] = {
            "5m": {"umbral_veredicto": 7.5},
            "1h": {"umbral_veredicto": 6.0},
        }
        cp.guardar_configuracion(cfg, session_state={})

        ss = {"cfg_inicial": copy.deepcopy(cfg)}
        cp.guardar_claves({"horario_extendido": True, "periodo": "1mo"}, session_state=ss)

        recargado = cp.cargar_configuracion()
        self.assertTrue(recargado["horario_extendido"])
        self.assertEqual(recargado["periodo"], "1mo")
        self.assertAlmostEqual(recargado["capital"], 33000.0)
        self.assertEqual(recargado["marco"], "1h")
        self.assertEqual(recargado["config_por_marco"]["5m"]["umbral_veredicto"], 7.5)
        self.assertEqual(recargado["config_por_marco"]["1h"]["umbral_veredicto"], 6.0)
        # Actualiza cfg_inicial en sesión
        self.assertTrue(ss["cfg_inicial"]["horario_extendido"])
        self.assertEqual(ss["cfg_inicial"]["periodo"], "1mo")

    def test_filas_configuracion_sin_efectos_no_muta_sesion(self) -> None:
        cfg = cs._valores_por_defecto()
        ss = {"cfg_inicial": {"capital": 10000.0}, "mem_capital": 10000.0}
        copia_antes = copy.deepcopy(ss)

        filas = cp.filas_configuracion(cfg, efectos=False, session_state=ss)
        self.assertGreater(len(filas), 50)
        self.assertEqual(ss, copia_antes)

    def test_parsers_valores_raros_bool_float_int_riesgo(self) -> None:
        self.assertTrue(cs._parsear_bool("true"))
        self.assertTrue(cs._parsear_bool("Sí"))
        self.assertTrue(cs._parsear_bool("1"))
        self.assertFalse(cs._parsear_bool("false", default=True))
        self.assertFalse(cs._parsear_bool("0", default=True))
        self.assertTrue(cs._parsear_bool("", default=True))
        self.assertFalse(cs._parsear_bool(None, default=False))
        self.assertTrue(cs._parsear_bool("texto-raro", default=True))

        self.assertAlmostEqual(cs._parsear_float("3.14", 0.0), 3.14)
        self.assertAlmostEqual(cs._parsear_float("", 2.5), 2.5)
        self.assertAlmostEqual(cs._parsear_float("no-es-numero", 7.0), 7.0)
        self.assertAlmostEqual(cs._parsear_float(None, 4.0), 4.0)

        self.assertEqual(cs._parsear_int("12", 0), 12)
        self.assertEqual(cs._parsear_int("12.9", 0), 12)
        self.assertEqual(cs._parsear_int("", 5), 5)
        self.assertEqual(cs._parsear_int("abc", 9), 9)

        # Escala UI (%) vs fracción decimal heredada (<0.1)
        self.assertAlmostEqual(cs._a_porcentaje_riesgo_ui(0.005), 0.5)
        self.assertAlmostEqual(cs._a_porcentaje_riesgo_ui(1.5), 1.5)
        self.assertAlmostEqual(cs._a_porcentaje_riesgo_ui(25.0), 15.0)  # clip superior
        self.assertAlmostEqual(cs._a_porcentaje_riesgo_ui("invalido", default_pct=0.75), 0.75)

    def test_un_fallo_de_lectura_o_un_valor_danado_no_borra_los_ajustes(self) -> None:
        cfg = {**cs._valores_por_defecto(), "capital": 33000.0, "tickers": ["AAPL", "KO"], "ntfy_tema": "tema", "ratio_rr": 3.0}
        ruta = Path(cp.guardar_configuracion(cfg))
        bueno = ruta.read_text(encoding="utf-8")
        leer = cp.pd.read_csv

        def _falla(veces):
            quedan = [veces]

            def _leer(*a, **k):
                quedan[0] -= 1
                if quedan[0] >= 0:
                    raise PermissionError("ocupado")
                return leer(*a, **k)

            return patch.object(cp.pd, "read_csv", side_effect=_leer)

        def _olvidar():
            cp._CFG_CACHE.update(clave=None, cfg=None)

        with patch.object(cp.time, "sleep"):
            # Ocupado un momento: se reintenta y al guardar no se pierde nada.
            _olvidar()
            with _falla(2):
                cp.guardar_claves({"horario_extendido": True})
            _olvidar()
            final = cp.cargar_configuracion()
            self.assertEqual((final["capital"], final["tickers"], final["ntfy_tema"], final["horario_extendido"]), (33000.0, ["AAPL", "KO"], "tema", True))
            # Sin poder leerlo: lo último leído o, si no hay, un error; el archivo no se toca.
            os.utime(ruta, (1, 1))
            with _falla(99):
                self.assertEqual(cp.cargar_configuracion()["capital"], 33000.0)
            _olvidar()
            antes = ruta.read_text(encoding="utf-8")
            with _falla(99), self.assertRaises(OSError):
                cp.guardar_claves({"horario_extendido": False})
            self.assertEqual(ruta.read_text(encoding="utf-8"), antes)
        # Un valor que no se entiende solo se pierde a sí mismo.
        self.assertIn("\nratio_rr,3.0\n", bueno)
        ruta.write_text(bueno.replace("\nratio_rr,3.0\n", "\nratio_rr,abc\n"), encoding="utf-8")
        final = cp.cargar_configuracion()
        self.assertEqual((final["capital"], final["tickers"], final["ntfy_tema"]), (33000.0, ["AAPL", "KO"], "tema"))
        self.assertEqual(final["ratio_rr"], cs._valores_por_defecto()["ratio_rr"])

    def test_parsers_rechazan_infinito_en_float_e_int(self) -> None:
        self.assertEqual(cs._parsear_int("inf", 10), 10)
        self.assertEqual(cs._parsear_float("inf", 2.0), 2.0)

    def test_parsers_listas_tickers_marcos_reglas_alertas(self) -> None:
        # Tickers: espacios, minúsculas, vacíos, duplicados
        self.assertEqual(
            cs._parsear_lista_tickers(" nvda , aapl, NVDA , , msft "),
            ["NVDA", "AAPL", "MSFT"],
        )
        self.assertEqual(cs._parsear_lista_tickers(""), [])
        self.assertEqual(cs._parsear_lista_tickers(None), [])

        # Marcos de consenso: ignora marcos no válidos, deduplica y cae a default si ninguno es válido
        self.assertEqual(
            cs._parsear_marcos_consenso("5m, 99m, 15m, 5m, foo, 1D"),
            ["5m", "15m", "1D"],
        )
        self.assertEqual(cs._parsear_marcos_consenso("invalido,2m"), ["5m", "15m", "1h"])

        # Reglas ntfy por ticker: normaliza a mayúsculas y descarta claves vacías o reglas inválidas
        reglas = cs._parsear_reglas_ntfy_tickers(
            '{"nvda": "Solo COMPRA", "aapl": "invalida", "": "Ambas", "MSFT": "Solo VENTA"}'
        )
        self.assertEqual(reglas, {"NVDA": "Solo COMPRA", "MSFT": "Solo VENTA"})
        self.assertEqual(cs._parsear_reglas_ntfy_tickers("{json-roto"), {})

        # Lista de alertas: normaliza condición inválida a ">=" y descarta precio <= 0 o ticker vacío
        alertas = cs._parsear_lista_alertas(
            '[{"id": "a1", "ticker": " nvda ", "condicion": ">=", "precio_objetivo": 150.5},'
            ' {"id": "a2", "ticker": "AAPL", "condicion": "==", "precio_objetivo": 200},'
            ' {"id": "a3", "ticker": "MSFT", "condicion": "<=", "precio_objetivo": -5},'
            ' {"id": "a4", "ticker": "", "condicion": ">=", "precio_objetivo": 50}]'
        )
        self.assertEqual(len(alertas), 2)
        self.assertEqual(alertas[0]["ticker"], "NVDA")
        self.assertEqual(alertas[0]["condicion"], ">=")
        self.assertAlmostEqual(alertas[0]["precio_objetivo"], 150.5)
        self.assertEqual(alertas[1]["ticker"], "AAPL")
        self.assertEqual(alertas[1]["condicion"], ">=")
        self.assertEqual(cs._parsear_lista_alertas("no-json"), [])

    def test_cargar_configuracion_con_csv_ausente_o_invalido_devuelve_defaults(self) -> None:
        # Sin archivo -> defaults
        cfg_sin_archivo = cp.cargar_configuracion()
        self.assertEqual(cfg_sin_archivo["marco"], cs._valores_por_defecto()["marco"])

        # CSV con columnas inválidas -> defaults
        (self.tmp_dir / "user_config.csv").write_text("otra_col\nvalor\n", encoding="utf-8")
        cfg_col_mala = cp.cargar_configuracion()
        self.assertEqual(cfg_col_mala["capital"], cs._valores_por_defecto()["capital"])

        # Marco inválido en CSV se ignora y mantiene el default
        (self.tmp_dir / "user_config.csv").write_text(
            "parametro,valor\nmarco,3m\n", encoding="utf-8"
        )
        cfg_marco_invalido = cp.cargar_configuracion()
        self.assertIn(cfg_marco_invalido["marco"], cs.MARCOS_VALIDOS)

    def test_config_por_marco_normalizadores_y_comparador(self) -> None:
        # normalizar descarta claves fuera de CLAVES_POR_MARCO (como capital)
        norm = cpm.normalizar(
            {"5m": {"umbral_veredicto": 6.5, "capital": 99999.0}, "1D": "invalido"}
        )
        self.assertEqual(norm, {"5m": {"umbral_veredicto": 6.5}})

        # es_clave_eval reconoce claves directas, umbral_slider_guardado y *_guardado
        self.assertTrue(cpm.es_clave_eval("umbral_veredicto"))
        self.assertTrue(cpm.es_clave_eval("umbral_slider_guardado"))
        self.assertTrue(cpm.es_clave_eval("filtro_anti_chasing_guardado"))
        self.assertFalse(cpm.es_clave_eval("capital"))
        self.assertFalse(cpm.es_clave_eval("capital_guardado"))

        # normalizar_eval y normalizar_ntfy
        ev = cpm.normalizar_eval(
            {
                "5m": {
                    "params": {"umbral_veredicto": 7.0, "capital": 50000.0},
                    "estado_ui": {"chk_ponderacion_score": True},
                },
                "15m": {"params": "no-dict"},
            }
        )
        self.assertEqual(
            ev,
            {"5m": {"params": {"umbral_veredicto": 7.0}, "estado_ui": {"chk_ponderacion_score": True}}},
        )

        ntfy_m = cpm.normalizar_ntfy(
            {"1h": {"ntfy_alcance": "Solo favoritos", "capital": 123, "ntfy_mov_activo": True}}
        )
        self.assertEqual(ntfy_m, {"1h": {"ntfy_alcance": "Solo favoritos", "ntfy_mov_activo": True}})

        # _igual
        self.assertTrue(cpm._igual(2, 2.0))
        self.assertTrue(cpm._igual([1, 2.0], (1.0, 2)))
        self.assertTrue(cpm._igual({"a": [1, 2]}, {"a": (1.0, 2.0)}))
        self.assertFalse(cpm._igual(2.0, 2.1))
        self.assertFalse(cpm._igual(True, False))


if __name__ == "__main__":
    unittest.main()
