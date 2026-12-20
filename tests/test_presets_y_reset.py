import os
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from ui.presets_manager import ORDEN_SECCIONES_PRESET, PresetManager
from ui.state_manager import IntradayStateManager


def _crear_pool_sintetico():
    from market_data import YFinanceMultiTimeframeHandler as H

    idx_5m = pd.date_range("2026-12-03 09:30", periods=60, freq="5min", tz="America/New_York")
    idx_1d = pd.date_range("2026-10-01", periods=45, freq="B", tz="America/New_York")

    def _mk(base):
        c = np.linspace(base, base + 4.0, len(idx_5m))
        df5 = H._calcular_indicadores(
            pd.DataFrame(
                {"Open": c - 0.1, "High": c + 0.3, "Low": c - 0.3, "Close": c, "Volume": 100000.0},
                index=idx_5m,
            ),
            78,
            True,
        )
        df15 = H._calcular_indicadores(
            H._remuestrear_intradia(df5[["Open", "High", "Low", "Close", "Volume"]], "15min"),
            20,
            True,
        )
        df1h = H._calcular_indicadores(
            H._remuestrear_intradia(df5[["Open", "High", "Low", "Close", "Volume"]], "60min"),
            20,
            True,
        )
        df4h = H._calcular_indicadores(
            H._remuestrear_4h(df1h[["Open", "High", "Low", "Close", "Volume"]]),
            20,
            False,
        )
        cd = np.linspace(base - 5.0, base + 5.0, len(idx_1d))
        df1d = H._calcular_indicadores(
            pd.DataFrame(
                {"Open": cd - 0.2, "High": cd + 0.5, "Low": cd - 0.5, "Close": cd, "Volume": 5e6},
                index=idx_1d,
            ),
            20,
            False,
        )
        df1w = (
            df1d.resample("W-FRI")
            .agg({"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"})
            .dropna()
        )
        df1w = H._calcular_indicadores(df1w, 12, False)
        return {"5m": df5, "15m": df15, "1h": df1h, "4h": df4h, "1D": df1d, "1W": df1w}

    return {
        "SPY": _mk(500.0),
        "QQQ": _mk(400.0),
        "NVDA": _mk(120.0),
        "AMD": _mk(150.0),
        "AAPL": _mk(220.0),
    }


class TestPresetsParcialesYRestablecer(unittest.TestCase):
    def test_guardar_componer_solapar_y_eliminar_presets(self):
        with tempfile.TemporaryDirectory() as tmp:
            json_path = os.path.join(tmp, "presets_test.json")
            with patch.dict(os.environ, {"TRADING_PRESETS_JSON": json_path}):
                self.assertEqual(PresetManager.cargar_presets(), {})

                base = IntradayStateManager._valores_por_defecto()
                base["tickers"] = ["NVDA", "AMD", "QQQ"]
                base["favoritos_ejecucion"] = ["NVDA"]
                datos_radar = PresetManager.extraer_datos_secciones(base, ["radar"])
                self.assertEqual(set(datos_radar.keys()), {"tickers", "favoritos_ejecucion"})
                PresetManager.guardar_preset("Lista Tech", ["radar"], datos_radar)

                base["sensibilidad_desaceleracion"] = "Sensible"
                base["desac_salida_personalizada_activa"] = True
                base["desac_umbral_confluencia_salida"] = 3.5
                base["desac_umbral_impulso_salida"] = 30.0
                datos_desac1 = PresetManager.extraer_datos_secciones(base, ["desaceleracion"])
                PresetManager.guardar_preset("Salidas Rápidas", ["desaceleracion"], datos_desac1)

                base["sensibilidad_desaceleracion"] = "Alta precisión"
                base["desac_umbral_confluencia_salida"] = 1.5
                datos_desac2 = PresetManager.extraer_datos_secciones(base, ["desaceleracion"])
                PresetManager.guardar_preset("Salidas Lentas", ["desaceleracion"], datos_desac2)

                cargados = PresetManager.cargar_presets()
                self.assertEqual(set(cargados.keys()), {"Lista Tech", "Salidas Rápidas", "Salidas Lentas"})

                # Composición sin solapamiento: combina radar + desaceleración únicamente
                parche, secs, solap = PresetManager.componer_presets(
                    ["Lista Tech", "Salidas Rápidas"]
                )
                self.assertEqual(secs, ["radar", "desaceleracion"])
                self.assertEqual(solap, [])
                self.assertEqual(parche["tickers"], ["NVDA", "AMD", "QQQ"])
                self.assertEqual(parche["sensibilidad_desaceleracion"], "Sensible")
                self.assertNotIn("capital", parche)

                # Composición con solapamiento: prevalece el último preset seleccionado
                parche2, secs2, solap2 = PresetManager.componer_presets(
                    ["Lista Tech", "Salidas Rápidas", "Salidas Lentas"]
                )
                self.assertEqual(solap2, ["desaceleracion"])
                self.assertEqual(parche2["sensibilidad_desaceleracion"], "Alta precisión")
                self.assertEqual(parche2["desac_umbral_confluencia_salida"], 1.5)
                self.assertEqual(parche2["tickers"], ["NVDA", "AMD", "QQQ"])

                PresetManager.eliminar_preset("Salidas Lentas")
                self.assertNotIn("Salidas Lentas", PresetManager.cargar_presets())

    def test_flujo_ui_aplicar_multiples_presets_deshacer_y_restablecer_defecto(self):
        from streamlit.testing.v1 import AppTest
        import ui.market_service as ms

        pool = _crear_pool_sintetico()

        def fake_intra(tickers_tuple, **kw):
            return (
                {t: {k: v for k, v in pool[t].items() if k in ("5m", "15m", "1h", "4h")} for t in tickers_tuple if t in pool},
                1700000000.0,
            )

        def fake_diario(tickers_tuple, **kw):
            return (
                {t: {k: v for k, v in pool[t].items() if k in ("1D", "1W")} for t in tickers_tuple if t in pool},
                1700000000.0,
            )

        with tempfile.TemporaryDirectory() as tmp:
            from ui.notifications_ntfy import NtfyNotifier

            csv_path = os.path.join(tmp, "cfg.csv")
            json_path = os.path.join(tmp, "presets.json")
            pos_path = os.path.join(tmp, "positions.json")
            with patch.dict(
                os.environ,
                {
                    "TRADING_CONFIG_CSV": csv_path,
                    "TRADING_PRESETS_JSON": json_path,
                    "TRADING_POSITIONS_JSON": pos_path,
                },
            ), patch.object(ms, "cargar_intradia_cacheado", side_effect=fake_intra), patch.object(
                ms, "cargar_diario_semanal_cacheado", side_effect=fake_diario
            ), patch.object(ms, "_verificar_ticker_en_yf", return_value=True), patch.object(
                NtfyNotifier, "enviar", return_value=False
            ):
                # Pre-cargar 2 presets parciales disjuntos: uno solo toca radar, otro solo desaceleración
                PresetManager.guardar_preset(
                    "Solo Semi",
                    ["radar"],
                    {"tickers": ["NVDA", "AMD"], "favoritos_ejecucion": ["NVDA"]},
                )
                PresetManager.guardar_preset(
                    "Salidas Rápidas",
                    ["desaceleracion"],
                    {
                        "deteccion_desaceleracion_activa": True,
                        "sensibilidad_desaceleracion": "Sensible",
                        "desac_salida_personalizada_activa": True,
                        "desac_salida_por_confluencia": True,
                        "desac_umbral_confluencia_salida": 4.25,
                        "desac_salida_por_impulso": True,
                        "desac_umbral_impulso_salida": 35.0,
                    },
                )

                at = AppTest.from_file(os.path.join(ROOT_DIR, "ui", "app.py"), default_timeout=25)
                at.run()
                self.assertEqual(len(at.exception), 0)

                # Cambiar un valor de Gestión de Riesgo (NO incluido en ninguno de los 2 presets)
                at.number_input(key="num_capital_cuenta").set_value(88000.0).run()
                self.assertEqual(at.session_state["num_capital_cuenta"], 88000.0)

                # Aplicar ambos presets parciales a la vez
                at.multiselect(key="presets_aplicar_multiselect").set_value(
                    ["Solo Semi", "Salidas Rápidas"]
                ).run()
                at.button(key="btn_aplicar_presets_parciales").click().run()
                self.assertEqual(len(at.exception), 0)
                self.assertEqual(at.session_state["presets_aplicar_multiselect"], [])

                # Verificar que se modificaron SOLO las secciones de ambos presets y capital siguió intacto
                self.assertEqual(at.session_state["radar_tickers_multiselect"], ["NVDA", "AMD"])
                self.assertEqual(at.session_state["radio_sensibilidad_desaceleracion"], "Sensible")
                self.assertTrue(at.session_state["chk_desac_salida_activa"])
                self.assertEqual(at.session_state["slider_desac_umbral_confluencia_salida"], 4.25)
                self.assertEqual(at.session_state["slider_desac_umbral_impulso_salida"], 35)
                self.assertEqual(at.session_state["num_capital_cuenta"], 88000.0)

                # Deshacer aplicación de presets -> restaura radar y desaceleración previos
                at.button(key="btn_deshacer_preset").click().run()
                self.assertEqual(len(at.exception), 0)
                self.assertIn("SPY", at.session_state["radar_tickers_multiselect"])
                self.assertEqual(at.session_state["radio_sensibilidad_desaceleracion"], "Balanceada")
                self.assertFalse(at.session_state["chk_desac_salida_activa"])
                self.assertEqual(at.session_state["num_capital_cuenta"], 88000.0)

                # Capturar un nuevo preset parcial desde la UI (solo sección riesgo)
                at.text_input(key="input_nombre_preset").set_value("Cuenta 88k").run()
                at.multiselect(key="presets_secciones_multiselect").set_value(["riesgo"]).run()
                at.button(key="btn_guardar_preset_parcial").click().run()
                self.assertEqual(len(at.exception), 0)
                presets_guard = PresetManager.cargar_presets()
                self.assertIn("Cuenta 88k", presets_guard)
                self.assertEqual(presets_guard["Cuenta 88k"]["secciones"], ["riesgo"])
                self.assertEqual(presets_guard["Cuenta 88k"]["datos"]["capital"], 88000.0)

                # «Restablecer por Defecto» ya no existe; en su lugar está «Descartar cambios» respecto a lo guardado
                self.assertEqual(
                    [b.key for b in at.sidebar.button if b.key == "btn_restablecer_config_defecto"],
                    [],
                )

                # Guardar configuración base (88k y marco 1h)
                at.radio(key="radio_marco_global").set_value("1h").run()
                btn_guardar = next(b for b in at.sidebar.button if "Guardar Configuración" in str(b.label))
                btn_guardar.click().run()
                self.assertEqual(len(at.exception), 0)
                # Sin cambios pendientes, el botón «Descartar cambios» no aparece
                self.assertEqual(
                    [b.key for b in at.sidebar.button if b.key == "btn_descartar_cambios_config"],
                    [],
                )

                # Hacer cambios sin guardar (capital 99k y marco 15m) -> aparece aviso + «Descartar cambios»
                at.number_input(key="num_capital_cuenta").set_value(99000.0).run()
                at.radio(key="radio_marco_global").set_value("15m").run()
                self.assertTrue(
                    any("Cambios sin guardar" in str(w.value) for w in at.sidebar.warning),
                    "Debe mostrar el aviso «Cambios sin guardar» antes de descartar.",
                )
                at.button(key="btn_descartar_cambios_config").click().run()
                self.assertEqual(len(at.exception), 0)
                # Vuelve a la última configuración guardada (88k y 1h) y conserva los presets guardados
                self.assertEqual(at.session_state["num_capital_cuenta"], 88000.0)
                self.assertEqual(at.session_state["radio_marco_global"], "1h")
                self.assertIn("Cuenta 88k", PresetManager.cargar_presets())
                self.assertEqual(
                    [b.key for b in at.sidebar.button if b.key == "btn_descartar_cambios_config"],
                    [],
                )

    def test_seccion_alertas_en_chunckies_guarda_aplica_y_deshace_sin_tocar_notificaciones(self):
        from streamlit.testing.v1 import AppTest
        import ui.market_service as ms
        from ui.notifications_ntfy import NtfyNotifier
        from ui.presets_manager import SECCIONES_PRESET

        self.assertIn("alertas", ORDEN_SECCIONES_PRESET)
        self.assertEqual(
            ORDEN_SECCIONES_PRESET.index("alertas"),
            ORDEN_SECCIONES_PRESET.index("ntfy") + 1,
        )
        self.assertIn("ntfy_alertas_precio", SECCIONES_PRESET["alertas"]["claves"])
        self.assertIn("ntfy_movil_alertas", SECCIONES_PRESET["alertas"]["claves"])
        self.assertIn("browser_notif_alertas", SECCIONES_PRESET["alertas"]["claves"])
        self.assertIn("alertas_precio_activas", SECCIONES_PRESET["alertas"]["claves"])
        self.assertNotIn("ntfy_alertas_precio", SECCIONES_PRESET["ntfy"]["claves"])
        self.assertNotIn("ntfy_movil_alertas", SECCIONES_PRESET["ntfy"]["claves"])
        self.assertNotIn("browser_notif_alertas", SECCIONES_PRESET["ntfy"]["claves"])

        pool = _crear_pool_sintetico()

        def fake_intra(tickers_tuple, **kw):
            return (
                {t: {k: v for k, v in pool[t].items() if k in ("5m", "15m", "1h", "4h")} for t in tickers_tuple if t in pool},
                1700000000.0,
            )

        def fake_diario(tickers_tuple, **kw):
            return (
                {t: {k: v for k, v in pool[t].items() if k in ("1D", "1W")} for t in tickers_tuple if t in pool},
                1700000000.0,
            )

        with tempfile.TemporaryDirectory() as tmp:
            csv_path = os.path.join(tmp, "cfg.csv")
            json_path = os.path.join(tmp, "presets.json")
            pos_path = os.path.join(tmp, "positions.json")
            with patch.dict(
                os.environ,
                {
                    "TRADING_CONFIG_CSV": csv_path,
                    "TRADING_PRESETS_JSON": json_path,
                    "TRADING_POSITIONS_JSON": pos_path,
                },
            ), patch.object(ms, "cargar_intradia_cacheado", side_effect=fake_intra), patch.object(
                ms, "cargar_diario_semanal_cacheado", side_effect=fake_diario
            ), patch.object(ms, "_verificar_ticker_en_yf", return_value=True), patch.object(
                NtfyNotifier, "enviar", return_value=False
            ):
                at = AppTest.from_file(os.path.join(ROOT_DIR, "ui", "app.py"), default_timeout=25)
                at.run()
                self.assertEqual(len(at.exception), 0)

                # Configurar la sección 🎯 Alertas (móvil OFF, navegador ON, 1 alerta activa NVDA >= 150)
                at.checkbox(key="ntfy_movil_alertas").set_value(False).run()
                at.checkbox(key="browser_notif_alertas").set_value(True).run()
                at.session_state["alertas_precio_activas"] = [
                    {
                        "id": "al_test_nvda",
                        "ticker": "NVDA",
                        "condicion": ">=",
                        "precio_objetivo": 150.0,
                        "nivel": "",
                    }
                ]
                at.run()

                # Guardar Chunckie solo con la sección "alertas"
                at.text_input(key="input_nombre_preset").set_value("Mis Alertas").run()
                at.multiselect(key="presets_secciones_multiselect").set_value(["alertas"]).run()
                at.button(key="btn_guardar_preset_parcial").click().run()
                self.assertEqual(len(at.exception), 0)

                guard = PresetManager.cargar_presets()
                self.assertIn("Mis Alertas", guard)
                self.assertEqual(guard["Mis Alertas"]["secciones"], ["alertas"])
                self.assertFalse(guard["Mis Alertas"]["datos"]["ntfy_movil_alertas"])
                self.assertTrue(guard["Mis Alertas"]["datos"]["browser_notif_alertas"])
                self.assertEqual(len(guard["Mis Alertas"]["datos"]["alertas_precio_activas"]), 1)

                # Modificar 🎯 Alertas y también 🔔 Notificaciones (esta última no debe ser tocada)
                at.checkbox(key="ntfy_movil_alertas").set_value(True).run()
                at.checkbox(key="browser_notif_alertas").set_value(False).run()
                at.checkbox(key="ntfy_activo").set_value(False).run()
                at.session_state["alertas_precio_activas"] = []
                at.run()

                # Aplicar Chunckie "Mis Alertas"
                at.multiselect(key="presets_aplicar_multiselect").set_value(["Mis Alertas"]).run()
                at.button(key="btn_aplicar_presets_parciales").click().run()
                self.assertEqual(len(at.exception), 0)
                self.assertEqual(at.session_state["presets_aplicar_multiselect"], [])

                self.assertFalse(at.session_state["ntfy_movil_alertas"])
                self.assertTrue(at.session_state["browser_notif_alertas"])
                self.assertEqual(len(at.session_state["alertas_precio_activas"]), 1)
                self.assertEqual(at.session_state["alertas_precio_activas"][0]["ticker"], "NVDA")
                # 🔔 Notificaciones quedó intacto
                self.assertFalse(at.session_state["ntfy_activo"])

                # Deshacer -> vuelve a móvil ON, navegador OFF y 0 alertas activas
                at.button(key="btn_deshacer_preset").click().run()
                self.assertEqual(len(at.exception), 0)
                self.assertTrue(at.session_state["ntfy_movil_alertas"])
                self.assertFalse(at.session_state["browser_notif_alertas"])
                self.assertEqual(at.session_state["alertas_precio_activas"], [])

    def test_chunckie_avisa_si_seccion_esta_deshabilitada_por_modo_replay(self):
        from streamlit.testing.v1 import AppTest
        import ui.market_service as ms
        from ui.notifications_ntfy import NtfyNotifier

        pool = _crear_pool_sintetico()

        def fake_intra(tickers_tuple, **kw):
            return (
                {t: {k: v for k, v in pool[t].items() if k in ("5m", "15m", "1h", "4h")} for t in tickers_tuple if t in pool},
                1700000000.0,
            )

        def fake_diario(tickers_tuple, **kw):
            return (
                {t: {k: v for k, v in pool[t].items() if k in ("1D", "1W")} for t in tickers_tuple if t in pool},
                1700000000.0,
            )

        with tempfile.TemporaryDirectory() as tmp:
            csv_path = os.path.join(tmp, "cfg.csv")
            json_path = os.path.join(tmp, "presets.json")
            pos_path = os.path.join(tmp, "positions.json")
            with patch.dict(
                os.environ,
                {
                    "TRADING_CONFIG_CSV": csv_path,
                    "TRADING_PRESETS_JSON": json_path,
                    "TRADING_POSITIONS_JSON": pos_path,
                },
            ), patch.object(ms, "cargar_intradia_cacheado", side_effect=fake_intra), patch.object(
                ms, "cargar_diario_semanal_cacheado", side_effect=fake_diario
            ), patch.object(ms, "_verificar_ticker_en_yf", return_value=True), patch.object(
                NtfyNotifier, "enviar", return_value=False
            ):
                PresetManager.guardar_preset(
                    "Solo Notif",
                    ["ntfy"],
                    {"ntfy_activo": True, "browser_notif_senales": True},
                )
                PresetManager.guardar_preset(
                    "Mixto Radar Notif",
                    ["radar", "ntfy"],
                    {
                        "tickers": ["NVDA", "AMD"],
                        "favoritos_ejecucion": ["NVDA"],
                        "ntfy_activo": True,
                        "browser_notif_senales": True,
                    },
                )

                at = AppTest.from_file(os.path.join(ROOT_DIR, "ui", "app.py"), default_timeout=25).run()
                self.assertEqual(len(at.exception), 0)
                self.assertFalse(at.session_state["browser_notif_senales"])

                # Activar Modo Replay (deshabilita 🔔 Notificaciones y 🎯 Alertas)
                at.toggle(key="toggle_modo_replay").set_value(True).run()
                self.assertEqual(len(at.exception), 0)

                # 1) Aplicar Chunckie solo de Notificaciones -> no aplica y muestra aviso claro
                at.multiselect(key="presets_aplicar_multiselect").set_value(["Solo Notif"]).run()
                self.assertTrue(
                    any("deshabilitada" in str(w.value) and "Modo Replay" in str(w.value) for w in at.warning),
                    "Debe advertir en la vista previa que la sección está deshabilitada por Modo Replay.",
                )
                at.button(key="btn_aplicar_presets_parciales").click().run()
                self.assertEqual(len(at.exception), 0)
                self.assertFalse(at.session_state["browser_notif_senales"])
                self.assertTrue(
                    any("No se aplicó" in str(w.value) and "Solo Notif" in str(w.value) for w in at.warning),
                    "Debe mostrar aviso al usuario indicando que no se aplicó el Chunckie.",
                )

                # 2) Aplicar Chunckie mixto (radar + ntfy) -> aplica radar, omite ntfy, vacía multiselect y avisa
                at.multiselect(key="presets_aplicar_multiselect").set_value(["Mixto Radar Notif"]).run()
                at.button(key="btn_aplicar_presets_parciales").click().run()
                self.assertEqual(len(at.exception), 0)
                self.assertEqual(at.session_state["radar_tickers_multiselect"], ["NVDA", "AMD"])
                self.assertFalse(at.session_state["browser_notif_senales"])
                self.assertEqual(at.session_state["presets_aplicar_multiselect"], [])
                self.assertTrue(
                    any("Aplicado parcialmente" in str(w.value) and "No se aplicó" in str(w.value) for w in at.warning),
                    "Debe mostrar aviso de aplicación parcial al omitir la sección deshabilitada.",
                )

                # 3) Desactivar Modo Replay -> ahora sí aplica Solo Notif y vacía multiselect
                at.toggle(key="toggle_modo_replay").set_value(False).run()
                at.multiselect(key="presets_aplicar_multiselect").set_value(["Solo Notif"]).run()
                at.button(key="btn_aplicar_presets_parciales").click().run()
                self.assertEqual(len(at.exception), 0)
                self.assertTrue(at.session_state["browser_notif_senales"])
                self.assertEqual(at.session_state["presets_aplicar_multiselect"], [])

    def test_chunckies_menus_filtros_orden_tablas_y_filtros_hm_abajo_paginador(self):
        from streamlit.testing.v1 import AppTest
        import ui.market_service as ms
        from ui.notifications_ntfy import NtfyNotifier
        from ui.presets_manager import SECCIONES_PRESET
        from ui.state_manager import IntradayStateManager
        from ui.table_controls import TABLAS_CON_MENU

        for meta in TABLAS_CON_MENU.values():
            self.assertIn(meta["sec_id"], SECCIONES_PRESET)

        pool = _crear_pool_sintetico()

        def fake_intra(tickers_tuple, **kw):
            return (
                {t: {k: v for k, v in pool[t].items() if k in ("5m", "15m", "1h", "4h")} for t in tickers_tuple if t in pool},
                1700000000.0,
            )

        def fake_diario(tickers_tuple, **kw):
            return (
                {t: {k: v for k, v in pool[t].items() if k in ("1D", "1W")} for t in tickers_tuple if t in pool},
                1700000000.0,
            )

        with tempfile.TemporaryDirectory() as tmp:
            csv_path = os.path.join(tmp, "cfg.csv")
            json_path = os.path.join(tmp, "presets.json")
            pos_path = os.path.join(tmp, "positions.json")
            with patch.dict(
                os.environ,
                {
                    "TRADING_CONFIG_CSV": csv_path,
                    "TRADING_PRESETS_JSON": json_path,
                    "TRADING_POSITIONS_JSON": pos_path,
                },
            ), patch.object(ms, "cargar_intradia_cacheado", side_effect=fake_intra), patch.object(
                ms, "cargar_diario_semanal_cacheado", side_effect=fake_diario
            ), patch.object(ms, "_verificar_ticker_en_yf", return_value=True), patch.object(
                NtfyNotifier, "enviar", return_value=False
            ):
                at = AppTest.from_file(os.path.join(ROOT_DIR, "ui", "app.py"), default_timeout=25).run()
                self.assertEqual(len(at.exception), 0)

                # --- Parte 1: Filtros de Mapas de Calor movidos debajo del paginador (NO en sidebar) ---
                self.assertEqual(
                    [r.key for r in at.sidebar.radio if r.key == "filtro_filas_modo"],
                    [],
                    "filtro_filas_modo ya no debe estar como radio en el sidebar.",
                )
                self.assertEqual(
                    [c.key for c in at.sidebar.checkbox if c.key == "hm_filtro_estados_activo"],
                    [],
                    "hm_filtro_estados_activo ya no debe estar en el sidebar.",
                )
                # Debe ser una lista desplegable (selectbox) en el área principal
                sb_modo = at.main.selectbox(key="filtro_filas_modo")
                self.assertEqual(sb_modo.value, "Todos los activos")

                # Seleccionar "Activos en específico" muestra el multiselect inline y filtra
                sb_modo.set_value("Activos en específico").run()
                self.assertEqual(len(at.exception), 0)
                at.main.multiselect(key="filtro_filas_especificos").set_value(["NVDA"]).run()
                self.assertEqual(len(at.exception), 0)
                self.assertEqual(at.session_state["filtro_filas_especificos"], ["NVDA"])

                # Volver a "Todos los activos" y agregar un subgrupo con el mismo patrón que filtros (➕)
                at.main.selectbox(key="filtro_filas_modo").set_value("Todos los activos").run()
                at.main.multiselect(key="hm_sub_borrador").set_value(["LONG_ALCISTA", "NEUTRAL"]).run()
                # Antes de pulsar ➕ no debe haber subgrupos activos
                self.assertEqual(at.session_state["hm_subconjuntos_estados"], [])
                self.assertFalse(at.session_state["hm_filtro_estados_activo"])

                at.main.button(key="btn_agregar_subconjunto_hm").click().run()
                self.assertEqual(len(at.exception), 0)
                self.assertEqual(
                    at.session_state["hm_subconjuntos_estados"],
                    [["LONG_ALCISTA", "NEUTRAL"]],
                )
                self.assertTrue(at.session_state["hm_filtro_estados_activo"])
                self.assertEqual(at.session_state["hm_sub_borrador"], [])
                self.assertEqual(at.session_state["pag_num_hm_tab1"], 1)

                # Limpiar subgrupos desactiva el filtro de estados
                at.main.button(key="btn_limpiar_subconjuntos_hm").click().run()
                self.assertEqual(len(at.exception), 0)
                self.assertEqual(at.session_state["hm_subconjuntos_estados"], [])
                self.assertFalse(at.session_state["hm_filtro_estados_activo"])

                # Lista desplegable de ordenamiento de mapas de calor (verde, rojo, gris e inversos)
                from ui.sidebar_helpers import OPCIONES_ORDEN_HEATMAPS, ordenar_heatmaps_por_metricas

                sb_ord_hm = at.main.selectbox(key="hm_orden_metricas")
                self.assertEqual(sb_ord_hm.value, "Sin ordenamiento")
                self.assertEqual(tuple(sb_ord_hm.options), OPCIONES_ORDEN_HEATMAPS)
                sb_ord_hm.set_value("Mayor cantidad de métricas en verde").run()
                self.assertEqual(len(at.exception), 0)
                self.assertEqual(
                    at.session_state["hm_orden_metricas"],
                    "Mayor cantidad de métricas en verde",
                )

                # Verificar orden exacto en las 7 opciones sobre matrices sintéticas
                df_e_hm = pd.DataFrame(
                    [
                        {"Ticker": "VERDE_TOP", "E1_ORB": "LONG", "E2_VWAP": "LONG", "E3_ST": "NEUTRAL"},
                        {"Ticker": "ROJO_TOP", "E1_ORB": "SHORT", "E2_VWAP": "SHORT", "E3_ST": "SHORT"},
                        {"Ticker": "GRIS_TOP", "E1_ORB": "NEUTRAL", "E2_VWAP": "NEUTRAL", "E3_ST": "NEUTRAL"},
                    ]
                )
                df_i_hm = pd.DataFrame(
                    [
                        {"Ticker": "VERDE_TOP", "I1_EMA": "ALCISTA", "I2_ADX": "ALCISTA"},
                        {"Ticker": "ROJO_TOP", "I1_EMA": "BAJISTA", "I2_ADX": "NEUTRAL"},
                        {"Ticker": "GRIS_TOP", "I1_EMA": "NEUTRAL", "I2_ADX": "ALCISTA"},
                    ]
                )
                # Totales (est+ind): VERDE_TOP=(4V,0R,1G), ROJO_TOP=(0V,4R,1G), GRIS_TOP=(1V,0R,4G)
                e_mv, i_mv = ordenar_heatmaps_por_metricas(df_e_hm, df_i_hm, "Mayor cantidad de métricas en verde")
                self.assertEqual(e_mv["Ticker"].tolist(), ["VERDE_TOP", "GRIS_TOP", "ROJO_TOP"])
                self.assertEqual(i_mv["Ticker"].tolist(), ["VERDE_TOP", "GRIS_TOP", "ROJO_TOP"])
                e_nv, _ = ordenar_heatmaps_por_metricas(df_e_hm, df_i_hm, "Menor cantidad de métricas en verde")
                self.assertEqual(e_nv["Ticker"].tolist(), ["ROJO_TOP", "GRIS_TOP", "VERDE_TOP"])
                e_mr, _ = ordenar_heatmaps_por_metricas(df_e_hm, df_i_hm, "Mayor cantidad de métricas en rojo")
                self.assertEqual(e_mr["Ticker"].tolist()[0], "ROJO_TOP")
                e_nr, _ = ordenar_heatmaps_por_metricas(df_e_hm, df_i_hm, "Menor cantidad de métricas en rojo")
                self.assertEqual(e_nr["Ticker"].tolist()[-1], "ROJO_TOP")
                e_mg, _ = ordenar_heatmaps_por_metricas(df_e_hm, df_i_hm, "Mayor cantidad de métricas en gris")
                self.assertEqual(e_mg["Ticker"].tolist()[0], "GRIS_TOP")
                e_ng, _ = ordenar_heatmaps_por_metricas(df_e_hm, df_i_hm, "Menor cantidad de métricas en gris")
                self.assertEqual(e_ng["Ticker"].tolist()[-1], "GRIS_TOP")
                e_sin, _ = ordenar_heatmaps_por_metricas(df_e_hm, df_i_hm, "Sin ordenamiento")
                self.assertEqual(e_sin["Ticker"].tolist(), ["VERDE_TOP", "ROJO_TOP", "GRIS_TOP"])

                # --- Parte 2: Chunckies para menús de filtros y ordenamientos de tablas ---
                at.session_state["tc_ord_reglas_tab1_ejecucion"] = [
                    {"col": "Confluencia", "asc": False}
                ]
                at.session_state["tc_flt_reglas_tab1_ejecucion"] = [
                    {"col": "Ticker", "op": "es", "val": ["NVDA", "AAPL"]}
                ]
                at.session_state["tc_ord_reglas_tab2_vol_diag"] = [
                    {"col": "Precio", "asc": True}
                ]
                at.run()

                # Guardar Chunckie SOLO para tabla_ejecucion
                at.text_input(key="input_nombre_preset").set_value("Orden Ejecucion").run()
                at.multiselect(key="presets_secciones_multiselect").set_value(["tabla_ejecucion"]).run()
                at.button(key="btn_guardar_preset_parcial").click().run()
                self.assertEqual(len(at.exception), 0)

                guard = PresetManager.cargar_presets()
                self.assertIn("Orden Ejecucion", guard)
                self.assertEqual(guard["Orden Ejecucion"]["secciones"], ["tabla_ejecucion"])
                self.assertEqual(
                    guard["Orden Ejecucion"]["datos"]["tc_tab1_ejecucion"],
                    {
                        "ord": [{"col": "Confluencia", "asc": False}],
                        "flt": [{"col": "Ticker", "op": "es", "val": ["NVDA", "AAPL"]}],
                    },
                )

                # Limpiar reglas de tab1_ejecucion y dejar intacta tab2_vol_diag
                at.session_state["tc_ord_reglas_tab1_ejecucion"] = []
                at.session_state["tc_flt_reglas_tab1_ejecucion"] = []
                at.session_state["pag_num_tab1_ejecucion"] = 2
                at.run()

                # Aplicar Chunckie "Orden Ejecucion"
                at.multiselect(key="presets_aplicar_multiselect").set_value(["Orden Ejecucion"]).run()
                at.button(key="btn_aplicar_presets_parciales").click().run()
                self.assertEqual(len(at.exception), 0)
                self.assertEqual(at.session_state["presets_aplicar_multiselect"], [])
                self.assertEqual(
                    at.session_state["tc_ord_reglas_tab1_ejecucion"],
                    [{"col": "Confluencia", "asc": False}],
                )
                self.assertEqual(
                    at.session_state["tc_flt_reglas_tab1_ejecucion"],
                    [{"col": "Ticker", "op": "es", "val": ["NVDA", "AAPL"]}],
                )
                self.assertEqual(at.session_state["pag_num_tab1_ejecucion"], 1)
                # tab2_vol_diag no fue tocado
                self.assertEqual(
                    at.session_state["tc_ord_reglas_tab2_vol_diag"],
                    [{"col": "Precio", "asc": True}],
                )

                # Deshacer Chunckie -> tab1_ejecucion vuelve a vacío
                at.button(key="btn_deshacer_preset").click().run()
                self.assertEqual(len(at.exception), 0)
                self.assertEqual(at.session_state["tc_ord_reglas_tab1_ejecucion"], [])
                self.assertEqual(at.session_state["tc_flt_reglas_tab1_ejecucion"], [])
                self.assertEqual(
                    at.session_state["tc_ord_reglas_tab2_vol_diag"],
                    [{"col": "Precio", "asc": True}],
                )

                # Persistencia CSV round-trip de menús de tablas
                cfg_save = IntradayStateManager._valores_por_defecto()
                cfg_save["tc_tab1_ejecucion"] = {
                    "ord": [{"col": "Confluencia", "asc": False}],
                    "flt": [{"col": "RVOL", "op": ">=", "val": 1.5}],
                }
                with patch.object(IntradayStateManager, "_ruta_csv", return_value=csv_path):
                    IntradayStateManager.guardar_configuracion(cfg_save)
                    carg = IntradayStateManager.cargar_configuracion()
                    self.assertEqual(carg["tc_tab1_ejecucion"], cfg_save["tc_tab1_ejecucion"])

    def test_cargar_chunckie_confirmar_activacion_y_guardar_solo_activas(self):
        from streamlit.testing.v1 import AppTest
        import ui.market_service as ms
        from ui.notifications_ntfy import NtfyNotifier

        pool = _crear_pool_sintetico()

        def fake_intra(tickers_tuple, **kw):
            return (
                {t: {k: v for k, v in pool[t].items() if k in ("5m", "15m", "1h", "4h")} for t in tickers_tuple if t in pool},
                1700000000.0,
            )

        def fake_diario(tickers_tuple, **kw):
            return (
                {t: {k: v for k, v in pool[t].items() if k in ("1D", "1W")} for t in tickers_tuple if t in pool},
                1700000000.0,
            )

        with tempfile.TemporaryDirectory() as tmp:
            csv_path = os.path.join(tmp, "cfg.csv")
            json_path = os.path.join(tmp, "presets.json")
            pos_path = os.path.join(tmp, "positions.json")
            with patch.dict(
                os.environ,
                {
                    "TRADING_CONFIG_CSV": csv_path,
                    "TRADING_PRESETS_JSON": json_path,
                    "TRADING_POSITIONS_JSON": pos_path,
                },
            ), patch.object(ms, "cargar_intradia_cacheado", side_effect=fake_intra), patch.object(
                ms, "cargar_diario_semanal_cacheado", side_effect=fake_diario
            ), patch.object(ms, "_verificar_ticker_en_yf", return_value=True), patch.object(
                NtfyNotifier, "enviar", return_value=False
            ):
                PresetManager.guardar_preset(
                    "Mi Notif",
                    ["ntfy"],
                    {
                        "ntfy_activo": True,
                        "ntfy_movil_senales": False,
                        "browser_notif_senales": True,
                        "ntfy_tema": "tema-guardado-123",
                    },
                )
                PresetManager.guardar_preset(
                    "Mi Umbral",
                    ["umbral"],
                    {
                        "usar_umbral_personalizado": True,
                        "umbral_confluencia_habilitado": True,
                        "umbral_veredicto": 4.25,
                    },
                )

                at = AppTest.from_file(os.path.join(ROOT_DIR, "ui", "app.py"), default_timeout=25).run()
                self.assertEqual(len(at.exception), 0)

                # 1) Solo se pueden guardar secciones activadas si tienen checkbox habilitador
                # umbral viene desactivado por defecto -> guardar debe quedar deshabilitado con aviso
                self.assertFalse(at.session_state["chk_umbral_confluencia"])
                at.text_input(key="input_nombre_preset").set_value("No Debe Guardar").run()
                at.multiselect(key="presets_secciones_multiselect").set_value(["umbral"]).run()
                self.assertTrue(
                    at.button(key="btn_guardar_preset_parcial").disabled,
                    "No debe permitir guardar una sección cuyo checkbox habilitador está desactivado.",
                )
                self.assertTrue(
                    any("Solo puedes guardar secciones activadas" in str(w.value) for w in at.warning)
                )

                # Al activar el checkbox de umbral -> ahora sí permite guardar
                at.checkbox(key="chk_umbral_confluencia").set_value(True).run()
                self.assertFalse(at.button(key="btn_guardar_preset_parcial").disabled)
                at.slider(key="slider_umbral_confluencia").set_value(5.5).run()
                at.button(key="btn_guardar_preset_parcial").click().run()
                self.assertEqual(len(at.exception), 0)
                self.assertIn("No Debe Guardar", PresetManager.cargar_presets())

                # 2) Aplicar un Chunckie cuando su sección está desactivada -> pregunta al usuario
                at.checkbox(key="chk_umbral_confluencia").set_value(False).run()
                self.assertFalse(at.session_state["chk_umbral_confluencia"])
                at.multiselect(key="presets_aplicar_multiselect").set_value(["Mi Umbral"]).run()
                at.button(key="btn_aplicar_presets_parciales").click().run()
                self.assertEqual(len(at.exception), 0)
                # Aún NO aplicó ni activó -> mostró confirmación
                self.assertFalse(at.session_state["chk_umbral_confluencia"])
                self.assertNotEqual(at.session_state["slider_umbral_confluencia"], 4.25)
                self.assertTrue(
                    any(b.key == "btn_confirmar_activar_chunckie" for b in at.sidebar.button),
                    "Debe preguntar al usuario si desea activar el menú y aplicar los cambios.",
                )

                # Si cancela -> no activa ni modifica nada
                at.button(key="btn_cancelar_activar_chunckie").click().run()
                self.assertEqual(len(at.exception), 0)
                self.assertFalse(at.session_state["chk_umbral_confluencia"])
                self.assertNotEqual(at.session_state["slider_umbral_confluencia"], 4.25)

                # Si vuelve a aplicar y ACEPTA -> activa el menú y aplica los cambios
                at.button(key="btn_aplicar_presets_parciales").click().run()
                at.button(key="btn_confirmar_activar_chunckie").click().run()
                self.assertEqual(len(at.exception), 0)
                self.assertTrue(at.session_state["chk_umbral_confluencia"])
                self.assertEqual(at.session_state["slider_umbral_confluencia"], 4.25)
                self.assertEqual(at.session_state["presets_aplicar_multiselect"], [])

                # 3) Funcionalidad ✏️ Cargar: prepara el editor para actualizar el Chunckie tomando
                #    los valores actuales de sus secciones (NO sobreescribe la UI con valores viejos)
                #    y tampoco permite guardar si alguna sección está desactivada.
                self.assertTrue(at.session_state["ntfy_activo"])
                at.checkbox(key="ntfy_movil_senales").set_value(True).run()
                at.checkbox(key="browser_notif_senales").set_value(False).run()
                at.selectbox(key="preset_admin_sel").set_value("Mi Notif").run()
                at.button(key="btn_cargar_edit_preset").click().run()
                self.assertEqual(len(at.exception), 0)
                self.assertEqual(at.session_state["input_nombre_preset"], "Mi Notif")
                self.assertEqual(at.session_state["presets_secciones_multiselect"], ["ntfy"])
                # Conserva los valores actuales del instante (no los sobreescribió con el guardado previo)
                self.assertTrue(at.session_state["ntfy_movil_senales"])
                self.assertFalse(at.session_state["browser_notif_senales"])
                self.assertFalse(at.button(key="btn_guardar_preset_parcial").disabled)
                # Al pulsar Actualizar Chunckie guarda los valores de este instante
                at.button(key="btn_guardar_preset_parcial").click().run()
                self.assertEqual(len(at.exception), 0)
                self.assertTrue(
                    PresetManager.cargar_presets()["Mi Notif"]["datos"]["ntfy_movil_senales"]
                )
                self.assertFalse(
                    PresetManager.cargar_presets()["Mi Notif"]["datos"]["browser_notif_senales"]
                )

                # Caso B: sección desactivada (ntfy OFF) al pulsar ✏️ Cargar -> prepara editor pero impide guardar
                at.checkbox(key="ntfy_activo").set_value(False).run()
                at.selectbox(key="preset_admin_sel").set_value("Mi Notif").run()
                at.button(key="btn_cargar_edit_preset").click().run()
                self.assertEqual(len(at.exception), 0)
                self.assertEqual(at.session_state["input_nombre_preset"], "Mi Notif")
                self.assertEqual(at.session_state["presets_secciones_multiselect"], ["ntfy"])
                self.assertFalse(at.session_state["ntfy_activo"])
                self.assertTrue(
                    at.button(key="btn_guardar_preset_parcial").disabled,
                    "No debe permitir actualizar el Chunckie cargado si su sección está desactivada.",
                )
                # Salir del modo edición de Mi Notif y restaurar ntfy_activo para pasos siguientes
                at.button(key="btn_cancelar_edicion_preset").click().run()
                at.checkbox(key="ntfy_activo").set_value(True).run()

                # 4) Sección unificada 'Mercado lateral y anti-chasing' con checkbox maestro
                self.assertTrue(at.checkbox(key="chk_chasing_chop_activo").value)
                self.assertFalse(at.checkbox(key="chk_filtro_regimen_chop").disabled)
                self.assertFalse(at.checkbox(key="chk_filtro_anti_chasing").disabled)
                at.checkbox(key="chk_chasing_chop_activo").set_value(False).run()
                self.assertTrue(at.checkbox(key="chk_filtro_regimen_chop").disabled)
                self.assertTrue(at.checkbox(key="chk_filtro_anti_chasing").disabled)
                self.assertTrue(at.slider(key="slider_max_ext_vwap_atr").disabled)
                at.text_input(key="input_nombre_preset").set_value("Mi Chop").run()
                at.multiselect(key="presets_secciones_multiselect").set_value(["chasing_chop"]).run()
                self.assertTrue(at.button(key="btn_guardar_preset_parcial").disabled)
                at.checkbox(key="chk_chasing_chop_activo").set_value(True).run()
                self.assertFalse(at.button(key="btn_guardar_preset_parcial").disabled)

                # 5) Aplicar 2 Chunckies desactivados a la vez -> un anuncio separado por cada Chunckie
                at.checkbox(key="ntfy_activo").set_value(False).run()
                at.checkbox(key="chk_umbral_confluencia").set_value(False).run()
                at.multiselect(key="presets_aplicar_multiselect").set_value(["Mi Notif", "Mi Umbral"]).run()
                at.button(key="btn_aplicar_presets_parciales").click().run()
                self.assertEqual(len(at.exception), 0)
                warns_sep = [str(w.value) for w in at.sidebar.warning]
                self.assertTrue(any("Chunckie **Mi Notif**" in w and "Mi Umbral" not in w for w in warns_sep))
                self.assertTrue(any("Chunckie **Mi Umbral**" in w and "Mi Notif" not in w for w in warns_sep))
                # Cancelar el primero (Mi Notif) -> sigue activo el anuncio del segundo (Mi Umbral)
                at.button(key="btn_cancelar_activar_chunckie").click().run()
                self.assertEqual(len(at.exception), 0)
                self.assertFalse(at.session_state["ntfy_activo"])
                self.assertTrue(
                    any("Chunckie **Mi Umbral**" in str(w.value) for w in at.sidebar.warning),
                    "Al cancelar el primer Chunckie, debe permanecer el anuncio individual del segundo.",
                )
                # Aceptar el segundo (Mi Umbral) -> activa solo umbral y aplica sus valores
                at.button(key="btn_confirmar_activar_chunckie").click().run()
                self.assertEqual(len(at.exception), 0)
                self.assertFalse(at.session_state["ntfy_activo"])
                self.assertTrue(at.session_state["chk_umbral_confluencia"])
                self.assertEqual(at.session_state["slider_umbral_confluencia"], 4.25)

                # 6) Si el usuario quita un Chunckie del multiselect después de pulsar Aplicar, su anuncio desaparece
                at.checkbox(key="ntfy_activo").set_value(False).run()
                at.checkbox(key="chk_umbral_confluencia").set_value(False).run()
                at.multiselect(key="presets_aplicar_multiselect").set_value(["Mi Notif", "Mi Umbral"]).run()
                at.button(key="btn_aplicar_presets_parciales").click().run()
                self.assertTrue(any("Chunckie **Mi Notif**" in str(w.value) for w in at.sidebar.warning))
                self.assertTrue(any("Chunckie **Mi Umbral**" in str(w.value) for w in at.sidebar.warning))
                # Quitar Mi Notif del multiselect -> desaparece su anuncio y queda solo Mi Umbral
                at.multiselect(key="presets_aplicar_multiselect").set_value(["Mi Umbral"]).run()
                self.assertFalse(any("Chunckie **Mi Notif**" in str(w.value) for w in at.sidebar.warning))
                self.assertTrue(any("Chunckie **Mi Umbral**" in str(w.value) for w in at.sidebar.warning))
                # Vaciar el multiselect -> desaparecen todos los anuncios
                at.multiselect(key="presets_aplicar_multiselect").set_value([]).run()
                self.assertFalse(any("Chunckie **Mi Umbral**" in str(w.value) for w in at.sidebar.warning))
                self.assertFalse(any(b.key == "btn_confirmar_activar_chunckie" for b in at.sidebar.button))

                # 7) Validación de nombre de Chunckie ya tomado (insensible a mayúsculas)
                at.text_input(key="input_nombre_preset").set_value("mi umbral").run()
                at.multiselect(key="presets_secciones_multiselect").set_value(["radar"]).run()
                self.assertTrue(
                    at.button(key="btn_guardar_preset_parcial").disabled,
                    "No debe permitir crear un Chunckie con un nombre ya tomado.",
                )
                self.assertTrue(any("ya está tomado" in str(w.value) for w in at.sidebar.warning))
                # Al haber salido del modo edición, intentar tomar 'mi notif' tampoco debe permitirse
                at.text_input(key="input_nombre_preset").set_value("mi notif").run()
                self.assertTrue(at.button(key="btn_guardar_preset_parcial").disabled)
                # Nombre nuevo sí permite guardar
                at.text_input(key="input_nombre_preset").set_value("Nombre Unico Nuevo").run()
                self.assertFalse(at.button(key="btn_guardar_preset_parcial").disabled)

                # 8) Sección unificada 'Espacio a niveles clave y calidad de vela' con checkbox maestro
                self.assertTrue(at.checkbox(key="chk_espacio_niveles_activo").value)
                self.assertFalse(at.checkbox(key="chk_filtro_espacio_niveles").disabled)
                self.assertFalse(at.checkbox(key="chk_espacio_solo_veredicto").disabled)
                self.assertFalse(at.checkbox(key="chk_filtro_calidad_vela").disabled)
                at.checkbox(key="chk_espacio_niveles_activo").set_value(False).run()
                self.assertTrue(at.checkbox(key="chk_filtro_espacio_niveles").disabled)
                self.assertTrue(at.checkbox(key="chk_espacio_solo_veredicto").disabled)
                self.assertTrue(at.checkbox(key="chk_filtro_calidad_vela").disabled)
                self.assertTrue(at.slider(key="slider_espacio_min_tp_pct").disabled)
                at.multiselect(key="presets_secciones_multiselect").set_value(["vela_espacio"]).run()
                self.assertTrue(at.button(key="btn_guardar_preset_parcial").disabled)
                at.checkbox(key="chk_espacio_niveles_activo").set_value(True).run()
                self.assertFalse(at.checkbox(key="chk_filtro_espacio_niveles").disabled)
                self.assertFalse(at.checkbox(key="chk_espacio_solo_veredicto").disabled)
                self.assertFalse(at.checkbox(key="chk_filtro_calidad_vela").disabled)
                self.assertFalse(at.button(key="btn_guardar_preset_parcial").disabled)

                # 9) Regresión: pulsar ✏️ Cargar o botones de Chunckies NO debe desmarcar
                #    'Ver todas las filas' (mapa de calor) ni 'Ver todos los activos' (cuadro ejecución)
                at.main.checkbox(key="pag_all_hm_tab1").set_value(True).run()
                at.main.checkbox(key="pag_all_tab1_ejecucion").set_value(True).run()
                self.assertTrue(at.main.checkbox(key="pag_all_hm_tab1").value)
                self.assertTrue(at.main.checkbox(key="pag_all_tab1_ejecucion").value)

                at.selectbox(key="preset_admin_sel").set_value("Mi Notif").run()
                at.button(key="btn_cargar_edit_preset").click().run()
                self.assertEqual(len(at.exception), 0)
                self.assertTrue(
                    at.main.checkbox(key="pag_all_hm_tab1").value,
                    "Ver todas las filas del mapa de calor no debe desmarcarse al pulsar Cargar.",
                )
                self.assertTrue(
                    at.main.checkbox(key="pag_all_tab1_ejecucion").value,
                    "Ver todos los activos del cuadro de ejecución no debe desmarcarse al pulsar Cargar.",
                )

                # 10) Mientras 'Mi Notif' está siendo editado, NO debe permitirse aplicarlo en 'Aplicar Chunckies',
                #     el campo 'Nombre del Chunckie' debe estar deshabilitado, y '❌ Cancelar actualización'
                #     sale de edición, rehabilita el campo nombre y vuelve a permitir aplicarlo
                self.assertTrue(
                    at.text_input(key="input_nombre_preset").disabled,
                    "El campo Nombre del Chunckie debe estar deshabilitado mientras se actualiza.",
                )
                at.multiselect(key="presets_aplicar_multiselect").set_value(["Mi Notif"]).run()
                self.assertTrue(
                    at.button(key="btn_aplicar_presets_parciales").disabled,
                    "No debe permitir aplicar un Chunckie que está siendo editado.",
                )
                self.assertTrue(
                    any("mientras está siendo editado" in str(w.value) for w in at.sidebar.warning)
                )
                self.assertTrue(
                    any(b.key == "btn_cancelar_edicion_preset" for b in at.sidebar.button),
                    "Debe mostrarse el botón Cancelar actualización al editar un Chunckie.",
                )
                at.button(key="btn_cancelar_edicion_preset").click().run()
                self.assertEqual(len(at.exception), 0)
                self.assertEqual(at.session_state["input_nombre_preset"], "")
                self.assertFalse(
                    at.text_input(key="input_nombre_preset").disabled,
                    "El campo Nombre del Chunckie debe rehabilitarse al cancelar actualización.",
                )
                self.assertEqual(at.session_state["presets_secciones_multiselect"], [])
                self.assertFalse(
                    any(b.key == "btn_cancelar_edicion_preset" for b in at.sidebar.button)
                )
                self.assertFalse(at.button(key="btn_aplicar_presets_parciales").disabled)
                self.assertTrue(at.main.checkbox(key="pag_all_hm_tab1").value)
                self.assertTrue(at.main.checkbox(key="pag_all_tab1_ejecucion").value)


if __name__ == "__main__":
    unittest.main(verbosity=2)
