from __future__ import annotations

from datetime import datetime
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from nucleo import posiciones_logica as pl
from nucleo import presets_manager as pm
from nucleo.presets_manager import (
    PresetManager,
    asegurar_secciones_activadas_en_parche,
    detectar_secciones_inactivas_en_ui,
    seccion_esta_activada,
)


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


class TestNucleoPresetsPosiciones(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self._env_patch = patch.dict(os.environ, _env_aislado(self.base), clear=False)
        self._env_patch.start()

    def tearDown(self):
        self._env_patch.stop()
        self._tmp.cleanup()

    # ------------------------------------------------------------------
    # Presets (Chunckies) — nucleo/presets_manager.py
    # ------------------------------------------------------------------
    def test_guardar_cargar_componer_y_eliminar_presets(self):
        self.assertEqual(PresetManager.cargar_presets(), {})
        self.assertEqual(
            Path(PresetManager.ruta_archivo()),
            (self.base / "user_presets.json").resolve(),
        )

        class _FixedDatetime(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime(2026, 4, 15, 10, 30)

        with patch.object(pm, "datetime", _FixedDatetime):
            PresetManager.guardar_preset(
                "Base Escalping",
                ["umbral", "radar"],
                {
                    "usar_umbral_personalizado": True,
                    "umbral_veredicto": 2.4,
                    "tickers": ["NVDA", "AAPL"],
                    "favoritos_ejecucion": ["NVDA"],
                    "clave_ajena_ignorada": "no debe guardarse",
                },
            )
            PresetManager.guardar_preset(
                "Capa Agresiva",
                ["umbral", "combustible"],
                {
                    "usar_umbral_personalizado": True,
                    "umbral_veredicto": 1.6,
                    "filtros_combustible_activos": True,
                    "rvol_min_senal": 1.8,
                },
            )

        cargados = PresetManager.cargar_presets()
        self.assertEqual(set(cargados.keys()), {"Base Escalping", "Capa Agresiva"})
        self.assertEqual(cargados["Base Escalping"]["secciones"], ["radar", "umbral"])
        self.assertEqual(cargados["Base Escalping"]["actualizado_en"], "2026-04-15 10:30")
        self.assertNotIn("clave_ajena_ignorada", cargados["Base Escalping"]["datos"])

        # Composición en orden: prevalece el último en la sección solapada ("umbral").
        parche_ab, secs_ab, solap_ab = PresetManager.componer_presets(
            ["Base Escalping", "Capa Agresiva"]
        )
        self.assertEqual(secs_ab, ["radar", "umbral", "combustible"])
        self.assertEqual(solap_ab, ["umbral"])
        self.assertEqual(parche_ab["umbral_veredicto"], 1.6)
        self.assertEqual(parche_ab["tickers"], ["NVDA", "AAPL"])
        self.assertEqual(parche_ab["rvol_min_senal"], 1.8)

        # Invertir el orden invierte quién gana en la sección solapada.
        parche_ba, _, solap_ba = PresetManager.componer_presets(
            ["Capa Agresiva", "Base Escalping"]
        )
        self.assertEqual(solap_ba, ["umbral"])
        self.assertEqual(parche_ba["umbral_veredicto"], 2.4)

        # Eliminar uno conserva el otro; eliminar un nombre inexistente no falla.
        restantes = PresetManager.eliminar_preset("Base Escalping")
        self.assertEqual(list(restantes.keys()), ["Capa Agresiva"])
        restantes_2 = PresetManager.eliminar_preset("No Existe")
        self.assertEqual(list(restantes_2.keys()), ["Capa Agresiva"])

        # Validaciones de nombre/secciones vacíos.
        with self.assertRaises(ValueError):
            PresetManager.guardar_preset("   ", ["umbral"], {"umbral_veredicto": 2.0})
        with self.assertRaises(ValueError):
            PresetManager.guardar_preset("Sin Secciones", ["seccion_invalida"], {})

        # JSON corrupto en disco devuelve {} sin explotar.
        Path(PresetManager.ruta_archivo()).write_text("{corrupto", encoding="utf-8")
        self.assertEqual(PresetManager.cargar_presets(), {})

    def test_extraer_datos_secciones_y_moduladores(self):
        params = {
            "gestion_riesgo_activa": False,
            "contexto_macro_activo": False,
            "riesgo_pct_ui": 1.25,
            "capital": 25000.0,
            "umbral_veredicto": 2.0,
            "umbral_slider_guardado": 2.75,
            "chasing_chop_activo": False,
            "filtro_anti_chasing": False,
            "filtro_anti_chasing_guardado": True,
            "etiqueta_neutral_lateral": False,
            "etiqueta_neutral_lateral_guardado": True,
            "deteccion_agotamiento_activa": False,
            "deteccion_desaceleracion_activa": False,
            "deteccion_desaceleracion_activa_guardado": True,
            "confirmacion_senales_activa": False,
            "confirmacion_entrada_activa": False,
            "confirmacion_entrada_activa_guardado": True,
            "moduladores_confluencia_activos": True,
            "mod_confluencia_regimen": False,
            "mod_confluencia_regimen_guardado": True,
            "mod_confluencia_setup": False,
            "mod_confluencia_setup_guardado": False,
            "vistas": {"gestion_riesgo": False, "contexto": False, "flujo": True},
            "alertas_precio_activas": [{"id": "old"}],
        }
        ss = {
            "mem_vista_col_gestion_riesgo": True,
            "mem_vista_col_contexto": True,
            "alertas_precio_activas": [{"id": "al_1", "ticker": "NVDA", "precio_objetivo": 140.0}],
        }

        extraido = PresetManager.extraer_datos_secciones(
            params,
            [
                "riesgo",
                "umbral",
                "chasing_chop",
                "desaceleracion",
                "confirmacion",
                "moduladores",
                "vistas",
                "alertas",
            ],
            session_state=ss,
        )
        self.assertEqual(extraido["riesgo_pct"], 1.25)
        self.assertEqual(extraido["umbral_veredicto"], 2.75)
        self.assertTrue(extraido["filtro_anti_chasing"])
        self.assertTrue(extraido["etiqueta_neutral_lateral"])
        self.assertTrue(extraido["deteccion_desaceleracion_activa"])
        self.assertTrue(extraido["confirmacion_entrada_activa"])
        self.assertTrue(extraido["mult_estructura_activo"])
        self.assertTrue(extraido["vistas"]["gestion_riesgo"])
        self.assertTrue(extraido["vistas"]["contexto"])
        self.assertEqual(extraido["alertas_precio_activas"][0]["id"], "al_1")

        # Fallback de riesgo_pct como fracción (< 0.1 -> porcentaje) y mult_estructura_activo en False.
        extraido_frac = PresetManager.extraer_datos_secciones(
            {
                "riesgo_pct": 0.015,
                "moduladores_confluencia_activos": True,
                "mod_confluencia_regimen_guardado": False,
                "mod_confluencia_setup_guardado": False,
            },
            ["riesgo", "moduladores"],
        )
        self.assertEqual(extraido_frac["riesgo_pct"], 1.5)
        self.assertFalse(extraido_frac["mult_estructura_activo"])

    @unittest.expectedFailure
    def test_extraer_datos_secciones_riesgo_pct_ui_none_deberia_usar_fallback(self):
        # Error real en nucleo/presets_manager.py:504-505:
        # comprueba `"riesgo_pct_ui" in params` sin verificar `is not None`,
        # por lo que `float(None)` lanza TypeError si la clave existe con valor None.
        extraido = PresetManager.extraer_datos_secciones(
            {"riesgo_pct_ui": None, "riesgo_pct": 0.02},
            ["riesgo"],
        )
        self.assertEqual(extraido["riesgo_pct"], 2.0)

    def test_secciones_activadas_y_asegurar_en_parche(self):
        # Secciones sin checkbox habilitador siempre están activadas.
        self.assertTrue(seccion_esta_activada("config", params={}, session_state={}))
        self.assertTrue(seccion_esta_activada("radar", params={}, session_state={}))

        # Prioridad: session_state > params > cfg_inicial.
        self.assertFalse(
            seccion_esta_activada(
                "riesgo",
                params={"gestion_riesgo_activa": True},
                session_state={"chk_gestion_riesgo_activa": False},
            )
        )
        self.assertTrue(
            seccion_esta_activada(
                "umbral",
                params={},
                session_state={"cfg_inicial": {"usar_umbral_personalizado": True}},
            )
        )
        self.assertFalse(
            seccion_esta_activada(
                "condiciones_pos",
                params={"condiciones_cierre_default": {"activa": False}},
            )
        )
        self.assertTrue(
            seccion_esta_activada(
                "condiciones_pos",
                params={"condiciones_cierre_default": {"activa": True}},
            )
        )

        inactivas = detectar_secciones_inactivas_en_ui(
            ["condiciones_pos", "config", "umbral", "riesgo"],
            params={
                "gestion_riesgo_activa": False,
                "usar_umbral_personalizado": False,
                "condiciones_cierre_default": {"activa": False},
            },
        )
        self.assertEqual(inactivas, ["riesgo", "umbral", "condiciones_pos"])

        parche_orig = {
            "umbral_veredicto": 2.2,
            "capital": 10000.0,
            "condiciones_cierre_default": {"activa": False, "en_desacelerando": True},
        }
        parche_act = asegurar_secciones_activadas_en_parche(
            parche_orig, ["riesgo", "umbral", "condiciones_pos"]
        )
        # No muta el parche original.
        self.assertNotIn("gestion_riesgo_activa", parche_orig)
        self.assertFalse(parche_orig["condiciones_cierre_default"]["activa"])

        self.assertTrue(parche_act["gestion_riesgo_activa"])
        self.assertTrue(parche_act["usar_umbral_personalizado"])
        self.assertTrue(parche_act["umbral_confluencia_habilitado"])
        self.assertTrue(parche_act["condiciones_cierre_default"]["activa"])
        self.assertTrue(parche_act["condiciones_cierre_default"]["en_desacelerando"])
        self.assertEqual(parche_act["umbral_veredicto"], 2.2)

    # ------------------------------------------------------------------
    # Posiciones — nucleo/posiciones_logica.py
    # ------------------------------------------------------------------
    def test_calcular_cantidad_desde_monto_enteras_fraccionadas_y_errores(self):
        # Solo enteras con sobrante.
        r_ent = pl.calcular_cantidad_desde_monto(
            1000.0, 150.0, permitir_fraccionadas=False, gestion_riesgo_activa=True
        )
        self.assertIsNone(r_ent["error"])
        self.assertTrue(r_ent["solo_enteras"])
        self.assertEqual(r_ent["cantidad"], 6.0)
        self.assertEqual(r_ent["inversion_real"], 900.0)
        self.assertEqual(r_ent["sobrante_usd"], 100.0)

        # Estabilidad en división exacta con flotantes (30.0 / 0.1 = 300).
        r_exact = pl.calcular_cantidad_desde_monto(
            30.0, 0.1, permitir_fraccionadas=False, gestion_riesgo_activa=True
        )
        self.assertIsNone(r_exact["error"])
        self.assertEqual(r_exact["cantidad"], 300.0)

        # Monto insuficiente para 1 acción entera.
        r_insuf = pl.calcular_cantidad_desde_monto(
            100.0, 150.0, permitir_fraccionadas=False, gestion_riesgo_activa=True
        )
        self.assertEqual(r_insuf["cantidad"], 0.0)
        self.assertEqual(r_insuf["sobrante_usd"], 100.0)
        self.assertIn("no alcanza para comprar 1 acción entera", r_insuf["error"])

        # Fraccionadas permitidas (4 decimales).
        r_frac = pl.calcular_cantidad_desde_monto(
            1000.0, 150.0, permitir_fraccionadas=True, gestion_riesgo_activa=True
        )
        self.assertIsNone(r_frac["error"])
        self.assertFalse(r_frac["solo_enteras"])
        self.assertEqual(r_frac["cantidad"], 6.6667)
        self.assertEqual(r_frac["sobrante_usd"], 0.0)

        # Gestión de riesgo desactivada permite fraccionadas aunque el flag esté False.
        r_sin_gr = pl.calcular_cantidad_desde_monto(
            100.0, 150.0, permitir_fraccionadas=False, gestion_riesgo_activa=False
        )
        self.assertIsNone(r_sin_gr["error"])
        self.assertFalse(r_sin_gr["solo_enteras"])
        self.assertEqual(r_sin_gr["cantidad"], 0.6667)

        # Fraccionadas que redondean a 0.
        r_muy_bajo = pl.calcular_cantidad_desde_monto(
            0.001, 500.0, permitir_fraccionadas=True, gestion_riesgo_activa=True
        )
        self.assertEqual(r_muy_bajo["cantidad"], 0.0)
        self.assertIn("demasiado bajo", r_muy_bajo["error"])

        # Monto o precio <= 0.
        for monto, px in [(0.0, 100.0), (-50.0, 100.0), (500.0, 0.0), (None, 100.0)]:
            r_err = pl.calcular_cantidad_desde_monto(
                monto, px, permitir_fraccionadas=True, gestion_riesgo_activa=True
            )
            self.assertEqual(r_err["cantidad"], 0.0)
            self.assertIsNotNone(r_err["error"])

    @unittest.expectedFailure
    def test_calcular_cantidad_desde_monto_rechaza_nan_e_inf(self):
        # Error real en nucleo/posiciones_logica.py:111-137:
        # no valida np.isfinite/math.isfinite, por lo que NaN/inf provocan
        # ValueError/OverflowError en math.floor o devuelven cantidad=nan sin error.
        r_nan = pl.calcular_cantidad_desde_monto(
            float("nan"), 100.0, permitir_fraccionadas=True, gestion_riesgo_activa=True
        )
        r_inf = pl.calcular_cantidad_desde_monto(
            float("inf"), 100.0, permitir_fraccionadas=False, gestion_riesgo_activa=True
        )
        self.assertIsNotNone(r_nan["error"])
        self.assertIsNotNone(r_inf["error"])

    def test_etiqueta_estado_abierta_todas_las_ramas_y_fuera_radar(self):
        casos = [
            (
                {"evento_critico": "SL_Y_TP_MISMA_VELA", "sl_tocado_etq": "10:15"},
                "⚠️ SL y TP misma vela (10:15)",
            ),
            (
                {"evento_critico": "SL_TOCADO", "sl_tocado_etq": "10:20", "reboto_tras_sl": True},
                "🚨 SL tocado (10:20 · rebotó)",
            ),
            (
                {
                    "evento_critico": "TP_TOCADO",
                    "tp_tocado_etq": "11:00",
                    "retrocedio_tras_tp": True,
                },
                "🎯 TP tocado (11:00 · retrocedió)",
            ),
            ({"evento_critico": "CONDICION_CIERRE"}, "⚡ Condición cumplida"),
            ({"desacelerando_en_mi_dir": True}, "🟡 Desacelerando"),
            ({"en_contra_motor": True}, "🔴 Veredicto en contra"),
            ({"evento_critico": "LISTO_BREAKEVEN"}, "🛡️ +1R (listo BE)"),
            ({"en_breakeven": True}, "🛡️ En BE"),
            (
                {"direccion": "LONG", "precio_entrada": 100.0, "sl": 102.0, "precio_actual": 105.0},
                "🛡️ SL en ganancia",
            ),
            (
                {"direccion": "SHORT", "precio_entrada": 100.0, "sl": 98.0, "precio_actual": 95.0},
                "🛡️ SL en ganancia",
            ),
            ({"precio_actual": None}, "⏳ Sin datos"),
            ({"precio_actual": 101.0}, "🟢 En curso"),
            ({"precio_actual": 101.0, "fuera_de_radar": True}, "🟢 En curso · Fuera radar"),
        ]
        for ev, esperado in casos:
            with self.subTest(ev=ev):
                self.assertEqual(pl._etiqueta_estado_abierta(ev), esperado)

    def test_extraer_impulso_pct_formateadores_y_estilos(self):
        # Extracción de impulso en distintas condiciones.
        self.assertIsNone(pl._extraer_impulso_pct_de_fila_motor(None, "LONG"))
        self.assertEqual(
            pl._extraer_impulso_pct_de_fila_motor(
                {"Veredicto": "COMPRA", "Impulso_%": 120.0}, "LONG"
            ),
            100.0,
        )
        self.assertEqual(
            pl._extraer_impulso_pct_de_fila_motor(
                {"Veredicto": "VENTA DESACELERANDO", "Desaceleracion_%": 35.0, "Impulso": "65%"},
                "SHORT",
            ),
            65.0,
        )
        self.assertEqual(
            pl._extraer_impulso_pct_de_fila_motor({"Veredicto": "VENTA"}, "LONG"),
            0.0,
        )
        self.assertEqual(
            pl._extraer_impulso_pct_de_fila_motor(
                {"Veredicto": "COMPRA", "Quiebre_Brusco": True, "Estado_Previo": "COMPRA"},
                "LONG",
            ),
            0.0,
        )
        self.assertEqual(
            pl._extraer_impulso_pct_de_fila_motor({"Veredicto": "NEUTRAL"}, "LONG"),
            0.0,
        )

        # Formateadores.
        self.assertEqual(pl._fmt_precio(1234.5), "$1,234.50")
        self.assertEqual(pl._fmt_precio(float("nan")), "-")
        self.assertEqual(pl._fmt_precio_md(10.0), "\\$10.00")
        self.assertEqual(pl._fmt_signed_usd(0.001), "$0.00")
        self.assertEqual(pl._fmt_signed_usd(12.34), "+$12.34")
        self.assertEqual(pl._fmt_signed_usd(-12.34), "-$12.34")
        self.assertEqual(pl._fmt_signed_usd_md(5.0), "+\\$5.00")
        self.assertEqual(pl._fmt_signed_pct(0.001), "0.00%")
        self.assertEqual(pl._fmt_signed_pct(-2.5), "-2.50%")
        self.assertEqual(pl._fmt_r(1.5), "+1.50R")
        self.assertEqual(pl._fmt_r(0.0), "0.00R")
        self.assertEqual(pl._fmt_qty(5.0), "5")
        self.assertEqual(pl._fmt_qty(0.25), "0.2500")
        self.assertEqual(pl._fmt_qty(2.345), "2.35")
        self.assertEqual(pl._fmt_qty(float("inf")), "-")
        self.assertEqual(pl._fmt_fecha_ny("2026-04-15T14:30:00Z"), "15/04 10:30")
        self.assertEqual(pl._fmt_fecha_ny(""), "-")

        # Estilos de columnas.
        self.assertIn("#4caf50", pl._estilo_pnl_col("+$10.00"))
        self.assertIn("#ef5350", pl._estilo_pnl_col("-$10.00"))
        self.assertEqual(pl._estilo_pnl_col("-"), "")
        self.assertIn("#7a1c1c", pl._estilo_estado_col("🚨 SL tocado"))
        self.assertIn("#145a32", pl._estilo_estado_col("🎯 TP tocado"))
        self.assertIn("#8a4b08", pl._estilo_estado_col("⚡ Condición cumplida"))
        self.assertIn("#7d5a10", pl._estilo_estado_col("🟡 Desacelerando"))
        self.assertIn("#641e16", pl._estilo_estado_col("🔴 Veredicto en contra"))
        self.assertIn("#1b4f72", pl._estilo_estado_col("🛡️ +1R (listo BE)"))
        self.assertIn("#4a235a", pl._estilo_tipo_col("Ficticia"))
        self.assertIn("#b0bec5", pl._estilo_tipo_col("Real"))


if __name__ == "__main__":
    unittest.main()
