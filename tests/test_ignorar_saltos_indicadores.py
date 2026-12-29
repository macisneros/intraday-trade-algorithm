"""Pruebas de la opción «Ignorar saltos entre sesiones en indicadores» (`ignorar_saltos_indicadores`)."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from intraday_advisor import MultiTimeframeIntradayAdvisor
from market_data import YFinanceMultiTimeframeHandler
from nucleo import (
    ajustes_alertas,
    ajustes_avanzados,
    config_escritura,
    config_persistencia,
    entrada_escalonada,
    firmas_eval,
    motor_estado,
    pares,
    presets_manager,
    saltos,
    senales_detalle,
)
from signal_history import SignalHistoryManager


def _crear_df_dos_sesiones(
    *,
    paso_min: int = 5,
    velas_sesion: int = 30,
    gap: float = -3.0,
    precio_base: float = 120.0,
    clase: str = "",
) -> pd.DataFrame:
    """Construye 2 sesiones intradía con pausa overnight y un salto opcional `gap` al abrir el día 2."""
    tz = "America/New_York"
    idx1 = pd.date_range("2026-12-24 09:30", periods=velas_sesion, freq=f"{paso_min}min", tz=tz)
    idx2 = pd.date_range("2026-12-28 09:30", periods=velas_sesion, freq=f"{paso_min}min", tz=tz)
    idx = idx1.append(idx2)

    osc = np.sin(np.arange(velas_sesion) * 0.6) * 0.15
    close1 = precio_base + osc
    open1 = np.r_[precio_base, close1[:-1]]
    high1 = np.maximum(open1, close1) + 0.12
    low1 = np.minimum(open1, close1) - 0.12

    base2 = close1[-1] + gap
    close2 = base2 + osc
    open2 = np.r_[base2, close2[:-1]]
    high2 = np.maximum(open2, close2) + 0.12
    low2 = np.minimum(open2, close2) - 0.12

    df = pd.DataFrame(
        {
            "Open": np.r_[open1, open2],
            "High": np.r_[high1, high2],
            "Low": np.r_[low1, low2],
            "Close": np.r_[close1, close2],
            "Volume": np.full(len(idx), 150_000.0),
        },
        index=idx,
    )
    return YFinanceMultiTimeframeHandler._calcular_indicadores(
        df,
        ventana_rvol=20,
        reiniciar_vwap_diario=(paso_min <= 60),
        clase=clase,
    )


class TestIgnorarSaltosIndicadores(unittest.TestCase):
    def test_sin_gap_es_identico_al_estandar(self):
        df = _crear_df_dos_sesiones(paso_min=5, velas_sesion=30, gap=0.0)
        limpio = YFinanceMultiTimeframeHandler.aplicar_indicadores_sin_saltos(df)

        for col in ("ATR_14", "ATR", "RSI_14", "ADX_14", "Plus_DI", "Minus_DI", "CHOP_14", "ER_10", "SuperTrend"):
            np.testing.assert_allclose(limpio[col].to_numpy(), df[col].to_numpy(), rtol=1e-12, atol=1e-12)
        np.testing.assert_array_equal(limpio["SuperTrend_Dir"].to_numpy(), df["SuperTrend_Dir"].to_numpy())
        np.testing.assert_array_equal(limpio["Squeeze_On"].to_numpy(), df["Squeeze_On"].to_numpy())

    def test_con_gap_grande_limpia_todos_los_indicadores_y_no_el_atr_del_stop(self):
        df_base = _crear_df_dos_sesiones(paso_min=5, velas_sesion=30, gap=-3.0)
        df_sin = YFinanceMultiTimeframeHandler.aplicar_indicadores_sin_saltos(df_base)
        df_sin2 = YFinanceMultiTimeframeHandler.aplicar_indicadores_sin_saltos(df_sin)

        # Idempotencia
        for col in ("ATR_14", "ATR", "EMA_9", "BB_PctB", "RSI_14", "ADX_14", "CHOP_14", "ER_10", "SuperTrend"):
            np.testing.assert_allclose(df_sin[col].to_numpy(), df_sin2[col].to_numpy(), rtol=1e-12, atol=1e-12)

        # Primera vela del día 2 (índice 30)
        i0 = 30
        self.assertLess(df_sin["ATR_14"].iloc[i0], df_base["ATR_14"].iloc[i0] * 0.75)
        self.assertGreater(df_sin["RSI_14"].iloc[i0], df_base["RSI_14"].iloc[i0] + 15.0)
        self.assertLess(df_sin["Minus_DI"].iloc[i0], df_base["Minus_DI"].iloc[i0] * 0.6)
        self.assertGreater(df_sin["CHOP_14"].iloc[i0], df_base["CHOP_14"].iloc[i0] + 15.0)

        # El ATR del Stop, el VWAP y el volumen NO cambian
        for col in ("ATR", "VWAP", "CMF_20", "RVOL"):
            np.testing.assert_allclose(df_sin[col].to_numpy(), df_base[col].to_numpy(), rtol=1e-12, atol=1e-12)

    def test_con_salto_da_lo_mismo_que_sin_el_a_la_altura_del_precio(self):
        """El día 2 es idéntico con salto o sin él, así que los indicadores también, y las líneas van con el precio."""
        limpiar = YFinanceMultiTimeframeHandler.aplicar_indicadores_sin_saltos
        for salto in (-3.0, 4.0):
            sin = _crear_df_dos_sesiones(gap=0.0)
            con = limpiar(_crear_df_dos_sesiones(gap=salto))
            for col in ("ATR_14", "RSI_14", "BB_PctB", "Squeeze_Mom", "ADX_14", "Plus_DI", "CHOP_14", "ER_10", "SuperTrend_Dir", "Squeeze_On"):
                np.testing.assert_allclose(con[col].astype(float), sin[col].astype(float), atol=1e-8, err_msg=col)
            for col in ("EMA_9", "EMA_21", "SuperTrend"):
                np.testing.assert_allclose(con[col].iloc[30:], sin[col].iloc[30:] + salto, atol=1e-8, err_msg=col)

    def test_1h_detecta_solo_pausa_entre_sesiones_y_no_velas_horarias(self):
        # 2 sesiones de 7 velas de 1h (09:30..15:30) con gap en el día 2
        tz = "America/New_York"
        idx1 = pd.date_range("2026-12-24 09:30", periods=7, freq="60min", tz=tz)
        idx2 = pd.date_range("2026-12-28 09:30", periods=7, freq="60min", tz=tz)
        idx = idx1.append(idx2)
        c1 = np.linspace(120.0, 120.6, 7)
        c2 = np.linspace(116.0, 116.6, 7)
        c = np.r_[c1, c2]
        o = np.r_[120.0, c1[:-1], 116.0, c2[:-1]]
        df = pd.DataFrame(
            {"Open": o, "High": np.maximum(o, c) + 0.15, "Low": np.minimum(o, c) - 0.15, "Close": c, "Volume": 500_000.0},
            index=idx,
        )
        base = YFinanceMultiTimeframeHandler._calcular_indicadores(df, ventana_rvol=20, reiniciar_vwap_diario=True)
        limpio = YFinanceMultiTimeframeHandler.aplicar_indicadores_sin_saltos(base)

        # Día 1 no tiene pausas → debe ser idéntico
        np.testing.assert_allclose(limpio["ATR_14"].iloc[:7], base["ATR_14"].iloc[:7], rtol=1e-12, atol=1e-12)
        # Apertura día 2 sí limpia el gap de -4.6
        self.assertLess(limpio["ATR_14"].iloc[7], base["ATR_14"].iloc[7] * 0.6)
        self.assertGreater(limpio["RSI_14"].iloc[7], base["RSI_14"].iloc[7] + 20.0)

    def test_no_afecta_swing_ni_criptos(self):
        # Diario (1D): paso mediano = 1 día (> 60 min) -> sin cambios
        idx_1d = pd.bdate_range("2026-10-01", periods=30, tz="America/New_York")
        c = np.linspace(100.0, 105.0, 30)
        c[15:] -= 8.0
        o = np.r_[100.0, c[:-1]]
        o[15] -= 8.0
        df_1d = YFinanceMultiTimeframeHandler._calcular_indicadores(
            pd.DataFrame({"Open": o, "High": np.maximum(o, c) + 0.5, "Low": np.minimum(o, c) - 0.5, "Close": c, "Volume": 1e6}, index=idx_1d),
            ventana_rvol=20,
            reiniciar_vwap_diario=False,
        )
        res_1d = YFinanceMultiTimeframeHandler.aplicar_indicadores_sin_saltos(df_1d)
        self.assertIs(res_1d, df_1d)

        # Cripto 24/7 (incluso si hubiera una pausa artificial): no se toca
        df_btc = _crear_df_dos_sesiones(paso_min=5, velas_sesion=20, gap=-500.0, precio_base=50_000.0, clase=pares.CRIPTO)
        res_btc = YFinanceMultiTimeframeHandler.aplicar_indicadores_sin_saltos(df_btc)
        self.assertIs(res_btc, df_btc)

    def test_advisor_aplica_opcion_solo_cuando_esta_activa_y_no_en_cripto(self):
        df = _crear_df_dos_sesiones(paso_min=5, velas_sesion=30, gap=-3.0)
        adv_off = MultiTimeframeIntradayAdvisor(ignorar_saltos_indicadores=False)
        adv_on = MultiTimeframeIntradayAdvisor(ignorar_saltos_indicadores=True)

        p_off = adv_off._asegurar_indicadores(df)
        p_on = adv_on._asegurar_indicadores(df)
        self.assertLess(p_on["ATR_14"].iloc[30], p_off["ATR_14"].iloc[30] * 0.75)
        # El Stop, el Espacio y la Prob. Éxito se miden con el ATR de siempre, el mismo que enseña el Cuadro.
        self.assertEqual(adv_on._extraer_atr(p_on), adv_off._extraer_atr(p_off))
        self.assertAlmostEqual(adv_on._evaluar_indicadores(p_on)["ATR"], df["ATR"].iloc[-1], places=3)
        self.assertGreater(p_on["RSI"].iloc[30], p_off["RSI"].iloc[30] + 15.0)
        self.assertLess(p_on["Minus_DI"].iloc[30], p_off["Minus_DI"].iloc[30] * 0.6)

        adv_btc = adv_on.para("BTC-USD")
        self.assertFalse(adv_btc.ignorar_saltos_indicadores)

    def test_la_muestra_de_prob_exito_no_reusa_las_velas_del_otro_ajuste(self):
        from advisor.calibracion_probabilidad import CalibradorProbabilidad

        datos = {"ORCL": {"5m": _crear_df_dos_sesiones(velas_sesion=60)}}
        guardadas: dict = {}
        for ignorar in (False, True):
            CalibradorProbabilidad.generar_muestra_historica_desde_mtf(
                MultiTimeframeIntradayAdvisor(ignorar_saltos_indicadores=ignorar), datos, preparadas=guardadas
            )
        con, sin = guardadas[("ORCL", "5m", True)], guardadas[("ORCL", "5m", False)]
        self.assertGreater(con["RSI"].iloc[60], sin["RSI"].iloc[60] + 15.0)

    def test_salto_grande_es_motivo_de_cautela_solo_en_la_primera_hora(self):
        df5 = _crear_df_dos_sesiones(gap=-3.0)
        dias = pd.DatetimeIndex(["2026-12-23", "2026-12-24"], tz="America/New_York")
        datos = {"5m": df5, "1D": pd.DataFrame({"Close": 120.0, "ATR": 2.0}, index=dias)}
        hasta = lambda n: {**datos, "5m": df5.iloc[:n]}  # noqa: E731

        self.assertEqual(saltos.motivo_cautela(hasta(31), "5m", "ORCL"), "abrió con un salto grande (-2.5 %)")
        self.assertTrue(saltos.motivo_cautela(hasta(42), "1h", "ORCL"))  # la vela de 1h que cierra a las 10:30
        self.assertEqual(saltos.motivo_cautela(hasta(43), "5m", "ORCL"), "")
        self.assertEqual(saltos.motivo_cautela(hasta(31), "4h", "ORCL"), "")
        self.assertEqual(saltos.motivo_cautela(hasta(31), "5m", "BTC-USD"), "")
        self.assertEqual(saltos.motivo_cautela({**datos, "5m": _crear_df_dos_sesiones(gap=-1.0).iloc[:31]}, "5m", "ORCL"), "")

        plan = entrada_escalonada.sugerir_entrada(
            direccion="VENTA", precio=117.0, sl=118.0, r=1.0, acciones=10, prob_pct=60.0, salto="abrió con un salto grande (-2.5 %)"
        )
        self.assertEqual((plan["partes"], plan["motivos"]), (2, ["abrió con un salto grande (-2.5 %)"]))

    def test_persistencia_avanzados_maestro_chunckies_firma_y_historial(self):
        with tempfile.TemporaryDirectory() as tmp:
            env_prev = {k: os.environ.get(k) for k in ("TRADING_CONFIG_CSV", "TRADING_MOTOR_DIR", "TRADING_PRESETS_JSON")}
            os.environ["TRADING_CONFIG_CSV"] = str(Path(tmp) / "user_config.csv")
            os.environ["TRADING_MOTOR_DIR"] = str(Path(tmp) / "motor")
            os.environ["TRADING_PRESETS_JSON"] = str(Path(tmp) / "presets.json")
            try:
                # Guardar en 5m con maestro encendido, dejando 15m sin activar
                config_escritura.aplicar_cambios(
                    marco_avanzados="5m", avanzados={"chasing_chop_activo": True, "ignorar_saltos_indicadores": True}
                )
                cfg = config_persistencia.cargar_configuracion()
                v5 = ajustes_avanzados.valores_de_marco(cfg, "5m")
                v15 = ajustes_avanzados.valores_de_marco(cfg, "15m")
                self.assertTrue(v5["ignorar_saltos_indicadores"])
                self.assertFalse(v15["ignorar_saltos_indicadores"])

                self.assertEqual([saltos.activo(cfg, m) for m in ("5m", "15m", "1D")], [True, False, False])

                # Apagar maestro conserva la casilla guardada pero el valor efectivo pasa a False
                config_escritura.aplicar_cambios(
                    marco_avanzados="5m", avanzados={"chasing_chop_activo": False}
                )
                cfg2 = config_persistencia.cargar_configuracion()
                v5_off = ajustes_avanzados.valores_de_marco(cfg2, "5m")
                eff_off = ajustes_avanzados.params_efectivos(v5_off)
                self.assertTrue(v5_off["ignorar_saltos_indicadores"])
                self.assertFalse(saltos.activo(cfg2, "5m"))
                self.assertFalse(eff_off["ignorar_saltos_indicadores"])
                self.assertTrue(eff_off["ignorar_saltos_indicadores_guardado"])

                # Firma de muestra de calibración cambia al activar la opción
                eff_on = ajustes_avanzados.params_efectivos({**v5_off, "chasing_chop_activo": True})
                self.assertNotEqual(firmas_eval.firma_muestra(eff_off), firmas_eval.firma_muestra(eff_on))

                # Chunckie de chasing_chop captura la clave
                self.assertIn("ignorar_saltos_indicadores", presets_manager.SECCIONES_PRESET["chasing_chop"]["claves"])
                self.assertIn("saltos", presets_manager.SECCIONES_PRESET["chasing_chop"]["etiqueta"].lower())
                extraido = presets_manager.PresetManager.extraer_datos_secciones(
                    eff_off, ["chasing_chop"], {}
                )
                self.assertTrue(extraido["ignorar_saltos_indicadores"])

                # Snapshot de historial de señales: se anota en intradía cuando está activo, no en 1D ni apagado
                _, res_on, snap_on_raw = SignalHistoryManager.construir_snapshot_config(eff_on, "5m")
                _, res_off, snap_off_raw = SignalHistoryManager.construir_snapshot_config(eff_off, "5m")
                _, _, snap_1d_raw = SignalHistoryManager.construir_snapshot_config(eff_on, "1D")
                snap_on = json.loads(snap_on_raw)
                snap_off = json.loads(snap_off_raw)
                snap_1d = json.loads(snap_1d_raw)
                self.assertIn("SinSaltos", res_on)
                self.assertNotIn("SinSaltos", res_off)
                self.assertTrue(snap_on["ajustes_avanzados"].get("ignorar_saltos_indicadores"))
                self.assertNotIn("ignorar_saltos_indicadores", snap_off["ajustes_avanzados"])
                self.assertNotIn("ignorar_saltos_indicadores", snap_1d["ajustes_avanzados"])
                self.assertIn("Ignorar saltos", senales_detalle.texto_ajustes_avanzados(snap_on["ajustes_avanzados"]))
            finally:
                for k, v in env_prev.items():
                    if v is None:
                        os.environ.pop(k, None)
                    else:
                        os.environ[k] = v

    def test_api_grafico_refleja_supertrend_sin_saltos(self):
        from fastapi.testclient import TestClient
        from api import lectura_segura
        from api.main import crear_app

        with tempfile.TemporaryDirectory() as tmp:
            env_prev = {
                k: os.environ.get(k)
                for k in ("TRADING_CONFIG_CSV", "TRADING_MOTOR_DIR", "TRADING_TICKER_CACHE_JSON", "TRADING_POSITIONS_JSON")
            }
            os.environ["TRADING_CONFIG_CSV"] = str(Path(tmp) / "user_config.csv")
            os.environ["TRADING_MOTOR_DIR"] = str(Path(tmp) / "motor")
            os.environ["TRADING_TICKER_CACHE_JSON"] = str(Path(tmp) / "cache.json")
            os.environ["TRADING_POSITIONS_JSON"] = str(Path(tmp) / "pos.json")
            try:
                lectura_segura.limpiar_cache_paquete()
                df5 = _crear_df_dos_sesiones(paso_min=5, velas_sesion=30, gap=-3.0)
                paquete = {
                    "id": "test_gap_1",
                    "slot": 1,
                    "config": ("5m", "10d", False),
                    "tickers": ["ORCL", "SPY"],
                    "intra": {"ORCL": {"5m": df5}, "SPY": {"5m": df5}},
                    "diario": {},
                    "bloque_diario": 1,
                    "descargado_en": 1_700_000_000.0,
                }
                motor_estado.publicar_datos_vivo(paquete)
                cfg_ini = config_persistencia.cargar_configuracion()
                motor_estado.guardar_foto_config(config_escritura.foto_desde_config(cfg_ini, {}))
                client = TestClient(crear_app())

                config_escritura.aplicar_cambios(
                    marco_avanzados="5m", avanzados={"chasing_chop_activo": True, "ignorar_saltos_indicadores": False}
                )
                r_off = client.get("/api/grafico/ORCL/5m?n_velas=60")
                self.assertEqual(r_off.status_code, 200)
                st_off = r_off.json()["series"]["supertrend_bajista"]

                config_escritura.aplicar_cambios(
                    marco_avanzados="5m", avanzados={"chasing_chop_activo": True, "ignorar_saltos_indicadores": True}
                )
                r_on = client.get("/api/grafico/ORCL/5m?n_velas=60")
                self.assertEqual(r_on.status_code, 200)
                st_on = r_on.json()["series"]["supertrend_bajista"]

                # El salto por sí solo ya no gira el SuperTrend a bajista: sigue alcista, junto al precio nuevo.
                self.assertTrue(any(p["value"] is not None for p in st_off))
                self.assertFalse(any(p["value"] is not None for p in st_on))
                alcista = r_on.json()["series"]["supertrend_alcista"][-1]["value"]
                self.assertTrue(115.0 < alcista < df5["Close"].iloc[-1])
                # La EMA 9 del gráfico va con el precio nuevo desde la primera vela, y la alerta rápida es esa misma.
                ema = lambda r: r.json()["series"]["ema9"]  # noqa: E731
                self.assertLess(ema(r_on)[30]["value"], ema(r_off)[30]["value"] - 1.0)
                cfg = config_persistencia.cargar_configuracion()
                niveles = ajustes_alertas.obtener_niveles_rapidos(paquete, "ORCL", "5m", 100.0, cfg)
                rapida = next(n for n in niveles if n["nombre"] == "EMA 9")
                self.assertAlmostEqual(rapida["precio"], ema(r_on)[-1]["value"], places=1)
            finally:
                lectura_segura.limpiar_cache_paquete()
                for k, v in env_prev.items():
                    if v is None:
                        os.environ.pop(k, None)
                    else:
                        os.environ[k] = v


if __name__ == "__main__":
    unittest.main()
