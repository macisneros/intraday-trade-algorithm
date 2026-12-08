import os
import sys
import tempfile
import unittest
from datetime import datetime
from unittest.mock import patch

import numpy as np
import pandas as pd

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from market_data import YFinanceMultiTimeframeHandler
from sync_scheduler import (
    TZ_NY,
    calcular_fin_vela_ny,
    calcular_slot_sincronizacion,
    es_mercado_abierto_ny,
    evaluar_frescura_datos,
    filtrar_velas_cerradas_intradia,
    formatear_cuenta_regresiva,
    formatear_etiqueta_vela,
    proximo_cierre_epoch,
    segundos_hasta_proximo_cierre,
    vela_5m_esperada_cerrada,
    vela_esta_en_formacion,
)
from ui.app import IntradayDashboardApp
from ui.market_service import MarketDataService
from ui.state_manager import IntradayStateManager


def _df_ohlcv(start: str, periods: int, freq: str = "5min", tz: str | None = "America/New_York") -> pd.DataFrame:
    idx = pd.date_range(start=start, periods=periods, freq=freq, tz=tz)
    base = np.linspace(100.0, 100.0 + periods * 0.2, periods)
    return pd.DataFrame(
        {
            "Open": base - 0.1,
            "High": base + 0.3,
            "Low": base - 0.3,
            "Close": base,
            "Volume": np.full(periods, 50000.0),
        },
        index=idx,
    )


class TestSyncScheduler(unittest.TestCase):
    def test_slot_y_proximo_cierre_alineados_con_buffer(self):
        # Jueves 2026-12-03 (EST, UTC-5)
        t_antes = datetime(2026, 12, 3, 9, 34, 40, tzinfo=TZ_NY).timestamp()
        t_00 = datetime(2026, 12, 3, 9, 35, 0, tzinfo=TZ_NY).timestamp()
        t_14 = datetime(2026, 12, 3, 9, 35, 14, tzinfo=TZ_NY).timestamp()
        t_15 = datetime(2026, 12, 3, 9, 35, 15, tzinfo=TZ_NY).timestamp()
        t_16 = datetime(2026, 12, 3, 9, 35, 16, tzinfo=TZ_NY).timestamp()

        s_antes = calcular_slot_sincronizacion(t_antes, 300, 15)
        s_00 = calcular_slot_sincronizacion(t_00, 300, 15)
        s_14 = calcular_slot_sincronizacion(t_14, 300, 15)
        s_15 = calcular_slot_sincronizacion(t_15, 300, 15)
        s_16 = calcular_slot_sincronizacion(t_16, 300, 15)

        # No cambia en :35:00 ni en :35:14; avanza exactamente en :35:15
        self.assertEqual(s_antes, s_00)
        self.assertEqual(s_00, s_14)
        self.assertEqual(s_15, s_14 + 1)
        self.assertEqual(s_16, s_15)

        # A las 09:34:40 faltan 35s exactos hasta 09:35:15
        self.assertAlmostEqual(segundos_hasta_proximo_cierre(t_antes, 300, 15), 35.0, places=3)
        # A las 09:35:05 faltan 10s hasta 09:35:15
        t_05 = datetime(2026, 12, 3, 9, 35, 5, tzinfo=TZ_NY).timestamp()
        self.assertAlmostEqual(segundos_hasta_proximo_cierre(t_05, 300, 15), 10.0, places=3)
        # Justo en 09:35:15 el siguiente objetivo es 09:40:15 (300s)
        prox = datetime.fromtimestamp(proximo_cierre_epoch(t_15, 300, 15), tz=TZ_NY)
        self.assertEqual((prox.hour, prox.minute, prox.second), (9, 40, 15))
        self.assertAlmostEqual(segundos_hasta_proximo_cierre(t_15, 300, 15), 300.0, places=3)

    def test_es_mercado_abierto_regular_extendido_y_fin_de_semana(self):
        jueves_0930 = datetime(2026, 12, 3, 9, 30, 0, tzinfo=TZ_NY)
        jueves_0800 = datetime(2026, 12, 3, 8, 0, 0, tzinfo=TZ_NY)
        jueves_1602 = datetime(2026, 12, 3, 16, 2, 0, tzinfo=TZ_NY)
        jueves_1610 = datetime(2026, 12, 3, 16, 10, 0, tzinfo=TZ_NY)
        sabado_1100 = datetime(2026, 12, 5, 11, 0, 0, tzinfo=TZ_NY)

        self.assertTrue(es_mercado_abierto_ny(jueves_0930, incluir_extendido=False))
        self.assertFalse(es_mercado_abierto_ny(jueves_0800, incluir_extendido=False))
        self.assertTrue(es_mercado_abierto_ny(jueves_0800, incluir_extendido=True))
        self.assertTrue(es_mercado_abierto_ny(jueves_1602, incluir_extendido=False))
        self.assertFalse(es_mercado_abierto_ny(jueves_1610, incluir_extendido=False))
        self.assertTrue(es_mercado_abierto_ny(jueves_1610, incluir_extendido=True))
        self.assertFalse(es_mercado_abierto_ny(sabado_1100, incluir_extendido=True))

    def test_fin_vela_y_descarte_vela_en_formacion(self):
        # La vela 1h de las 15:30 en sesión regular cierra a las 16:00 (no 16:30)
        ts_1530 = pd.Timestamp("2026-12-03 15:30:00", tz=TZ_NY)
        fin_1h = calcular_fin_vela_ny(ts_1530, "1h", incluir_extendido=False)
        self.assertEqual((fin_1h.hour, fin_1h.minute), (16, 0))

        # La vela 4h de las 13:30 en sesión regular cierra a las 16:00
        ts_1330 = pd.Timestamp("2026-12-03 13:30:00", tz=TZ_NY)
        fin_4h = calcular_fin_vela_ny(ts_1330, "4h", incluir_extendido=False)
        self.assertEqual((fin_4h.hour, fin_4h.minute), (16, 0))

        # A las 09:40:15 NY, la vela 5m 09:35 ya cerró pero la 09:40 está en formación
        ahora = datetime(2026, 12, 3, 9, 40, 15, tzinfo=TZ_NY)
        df = _df_ohlcv("2026-12-03 09:30", periods=3, freq="5min")  # 09:30, 09:35, 09:40
        self.assertFalse(vela_esta_en_formacion(df.index[1], "5m", ahora_ny=ahora))
        self.assertTrue(vela_esta_en_formacion(df.index[2], "5m", ahora_ny=ahora))

        df_cerradas, recortado = filtrar_velas_cerradas_intradia(df, marco="5m", ahora_ny=ahora)
        self.assertTrue(recortado)
        self.assertEqual(len(df_cerradas), 2)
        self.assertEqual(df_cerradas.index[-1], pd.Timestamp("2026-12-03 09:35:00", tz=TZ_NY))

        # Etiqueta clara de vela cerrada vs en curso
        etq_cerr, en_form_cerr = formatear_etiqueta_vela(df_cerradas.index[-1], "5m", ahora_ny=ahora)
        self.assertFalse(en_form_cerr)
        self.assertEqual(etq_cerr, "09:35–09:40 NY (cerrada)")

        etq_15m, en_form_15m = formatear_etiqueta_vela(
            pd.Timestamp("2026-12-03 09:30:00", tz=TZ_NY), "15m", ahora_ny=ahora
        )
        self.assertTrue(en_form_15m)
        self.assertEqual(etq_15m, "09:30–09:45 NY (en curso)")

    def test_frescura_detecta_lag_yahoo_y_evita_falsos_positivos_festivo_o_cerrado(self):
        ahora = datetime(2026, 12, 3, 9, 45, 20, tzinfo=TZ_NY)
        esperada = vela_5m_esperada_cerrada(ahora, incluir_extendido=False, buffer_seg=15)
        self.assertEqual(esperada, pd.Timestamp("2026-12-03 09:40:00", tz=TZ_NY))

        # Caso 1: Al día (última vela 09:40)
        df_ok = _df_ohlcv("2026-12-03 09:30", periods=3, freq="5min")  # 09:30, 09:35, 09:40
        f_ok = evaluar_frescura_datos({"SPY": {"5m": df_ok}}, "5m", ahora_ny=ahora)
        self.assertFalse(f_ok["datos_retrasados"])
        self.assertEqual(f_ok["desfase_velas_5m"], 0)
        self.assertTrue(f_ok["mercado_abierto"])

        # Caso 2: Yahoo retrasado 1 vela (solo llegó hasta 09:35)
        df_lag = _df_ohlcv("2026-12-03 09:30", periods=2, freq="5min")  # 09:30, 09:35
        f_lag = evaluar_frescura_datos({"SPY": {"5m": df_lag}}, "5m", ahora_ny=ahora)
        self.assertTrue(f_lag["datos_retrasados"])
        self.assertEqual(f_lag["desfase_velas_5m"], 1)

        # Caso 3: Posible festivo (son las 11:00 NY pero solo hay velas de ayer -> no reintentar)
        ahora_festivo = datetime(2026, 12, 3, 11, 0, 20, tzinfo=TZ_NY)
        df_ayer = _df_ohlcv("2026-12-02 15:30", periods=6, freq="5min")
        f_fest = evaluar_frescura_datos({"SPY": {"5m": df_ayer}}, "5m", ahora_ny=ahora_festivo)
        self.assertFalse(f_fest["datos_retrasados"])

        # Caso 4: Fin de semana -> sin desfase
        sabado = datetime(2026, 12, 5, 11, 0, 20, tzinfo=TZ_NY)
        f_sab = evaluar_frescura_datos({"SPY": {"5m": df_ayer}}, "5m", ahora_ny=sabado)
        self.assertFalse(f_sab["datos_retrasados"])
        self.assertFalse(f_sab["mercado_abierto"])

    def test_descarga_intradia_descarta_vela_abierta_solo_si_esta_activo(self):
        # 30 velas desde 09:30 -> última vela 11:55 (cierra 12:00)
        df_mock = _df_ohlcv("2026-12-03 09:30", periods=30, freq="5min")
        ahora_abierta = datetime(2026, 12, 3, 11, 57, 10, tzinfo=TZ_NY)

        handler = YFinanceMultiTimeframeHandler()
        with patch.object(
            YFinanceMultiTimeframeHandler, "_descargar_lote_yf", return_value=df_mock
        ):
            res_cerr = handler.descargar_intradia_mtf(
                ["SPY"],
                periodo="5d",
                incluir_extendido=False,
                solo_velas_cerradas=True,
                ahora_ny=ahora_abierta,
                incluir_spy=False,
            )
            res_abierta = handler.descargar_intradia_mtf(
                ["SPY"],
                periodo="5d",
                incluir_extendido=False,
                solo_velas_cerradas=False,
                ahora_ny=ahora_abierta,
                incluir_spy=False,
            )

        self.assertEqual(
            res_cerr["SPY"]["5m"].index[-1],
            pd.Timestamp("2026-12-03 11:50:00", tz=TZ_NY),
        )
        self.assertEqual(
            res_abierta["SPY"]["5m"].index[-1],
            pd.Timestamp("2026-12-03 11:55:00", tz=TZ_NY),
        )
        self.assertIn("15m", res_cerr["SPY"])
        self.assertIn("1h", res_cerr["SPY"])
        self.assertIn("4h", res_cerr["SPY"])
        self.assertNotIn("1D", res_cerr["SPY"])


class TestMarketServiceSyncCaching(unittest.TestCase):
    def test_cache_dos_niveles_y_reintento_anti_stale(self):
        fake_ss: dict = {}
        df_lag = _df_ohlcv("2026-12-03 09:30", periods=3, freq="5min")   # última: 09:40
        df_ok = _df_ohlcv("2026-12-03 09:30", periods=4, freq="5min")    # última: 09:45
        df_1d = _df_ohlcv("2026-11-20", periods=10, freq="1D")

        llamadas_intra: list[tuple] = []
        llamadas_diario: list[tuple] = []

        def fake_intra(tickers_tuple, periodo, slot_sync, horario_extendido, solo_velas_cerradas, intento_sync=0, nonce_manual=0):
            llamadas_intra.append((tickers_tuple, slot_sync, intento_sync))
            df_use = df_lag if intento_sync == 0 else df_ok
            return {tk: {"5m": df_use} for tk in tickers_tuple}, t_actual[0]

        def fake_diario(tickers_tuple, bloque_diario, nonce_manual=0):
            llamadas_diario.append((tickers_tuple, bloque_diario))
            return {tk: {"1D": df_1d} for tk in tickers_tuple}, t_actual[0]

        # 09:50:20 NY -> vela esperada cerrada: 09:45
        dt_0950 = datetime(2026, 12, 3, 9, 50, 20, tzinfo=TZ_NY)
        t_actual = [dt_0950.timestamp()]

        class FakeDatetime(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime.fromtimestamp(t_actual[0], tz=tz)

        params = {
            "tickers": ["NVDA"],
            "marco": "5m",
            "periodo": "5d",
            "auto_refresh": True,
            "modo_replay": False,
            "horario_extendido": False,
            "solo_velas_cerradas": True,
            "sync_buffer_seg": 15,
        }

        with (
            patch("ui.market_service.st.session_state", fake_ss),
            patch("ui.market_service.cargar_intradia_cacheado", side_effect=fake_intra),
            patch("ui.market_service.cargar_diario_semanal_cacheado", side_effect=fake_diario),
            patch("ui.market_service.time.time", side_effect=lambda: t_actual[0]),
            patch("ui.market_service.datetime", FakeDatetime),
        ):
            # 1) Primera carga a las 09:50:20: Yahoo devuelve datos retrasados (09:40 < 09:45)
            datos1, meta1 = MarketDataService.obtener_datos_mtf_con_meta(params)
            self.assertIn("NVDA", datos1)
            self.assertIn("5m", datos1["NVDA"])
            self.assertIn("1D", datos1["NVDA"])
            self.assertTrue(meta1["frescura"]["datos_retrasados"])
            self.assertIsNotNone(meta1["proximo_reintento_ts"])
            self.assertEqual(len(llamadas_intra), 1)
            self.assertEqual(len(llamadas_diario), 1)
            ts_descarga_1 = meta1["descargado_en_epoch"]

            # 2) Render intermedio 5s después: debe usar caché y preservar hora real de descarga
            t_actual[0] += 5.0
            _, meta_hit = MarketDataService.obtener_datos_mtf_con_meta(params)
            self.assertEqual(len(llamadas_intra), 1)
            self.assertEqual(len(llamadas_diario), 1)
            self.assertEqual(meta_hit["descargado_en_epoch"], ts_descarga_1)

            # 3) Watchdog dispara reintento corto (+15s): re-descarga SOLO intradía, NO 1D/1W
            t_actual[0] += 11.0
            fake_ss["_sync_forzar_reintento"] = True
            _, meta_retry = MarketDataService.obtener_datos_mtf_con_meta(params)
            self.assertEqual(len(llamadas_intra), 2)
            self.assertEqual(len(llamadas_diario), 1)
            self.assertEqual(meta_retry["intento_sync"], 1)
            self.assertFalse(meta_retry["frescura"]["datos_retrasados"])
            self.assertIsNone(meta_retry["proximo_reintento_ts"])

            # 4) Añadir un ticker nuevo en el mismo bloque: descarga incremental SOLO del nuevo
            params_add = {**params, "tickers": ["NVDA", "AAPL"]}
            MarketDataService.obtener_datos_mtf_con_meta(params_add)
            self.assertEqual(llamadas_intra[-1][0], ("AAPL",))
            self.assertEqual(llamadas_diario[-1][0], ("AAPL",))

            # 5) Siguiente bloque 5m (09:55:20 NY): la vela nueva se descarga en segundo plano
            #    (se siguen mostrando los datos del bloque anterior) y 1D/1W sigue cacheado (TTL 30m)
            t_actual[0] = datetime(2026, 12, 3, 9, 55, 20, tzinfo=TZ_NY).timestamp()
            n_diario_antes = len(llamadas_diario)
            n_intra_antes = len(llamadas_intra)
            descargas_fondo: list[tuple] = []
            with patch(
                "ui.market_service._iniciar_descarga_intradia_fondo",
                side_effect=lambda clave, *a, **k: descargas_fondo.append(clave),
            ):
                datos5, meta5 = MarketDataService.obtener_datos_mtf_con_meta(params_add)
            self.assertEqual(len(llamadas_diario), n_diario_antes)
            self.assertEqual(len(llamadas_intra), n_intra_antes)  # sin descarga bloqueante
            self.assertTrue(meta5["descarga_fondo_pendiente"])
            self.assertIn("NVDA", datos5)
            self.assertEqual(len(descargas_fondo), 1)
            self.assertEqual(descargas_fondo[0][1][4], 0)  # reinicia intento_sync a 0

    def test_persistencia_csv_y_formato_barra_estado(self):
        fake_ss: dict = {}
        with tempfile.TemporaryDirectory() as tmpdir:
            ruta_csv = os.path.join(tmpdir, "user_config_sync.csv")
            with (
                patch.dict(os.environ, {"TRADING_CONFIG_CSV": ruta_csv}),
                patch("ui.state_manager.st.session_state", fake_ss),
            ):
                cfg_def = IntradayStateManager._valores_por_defecto()
                cfg_def["solo_velas_cerradas"] = False
                cfg_def["sync_buffer_seg"] = 25
                IntradayStateManager.guardar_configuracion(cfg_def)
                cfg_leido = IntradayStateManager.cargar_configuracion()
                self.assertFalse(cfg_leido["solo_velas_cerradas"])
                self.assertEqual(cfg_leido["sync_buffer_seg"], 25)

        ahora_epoch = datetime(2026, 12, 3, 9, 36, 15, tzinfo=TZ_NY).timestamp()
        barra = IntradayDashboardApp._formatear_barra_estado(
            {
                "hora_descarga_ny": "09:35:16 EST",
                "ultima_vela": "09:30–09:35 NY (cerrada)",
                "auto_activo": True,
                "modo_replay": False,
                "etq_replay": "",
                "grabar_activo": False,
                "macro_txt": "Normal / Neutral",
                "intervalo_seg": 300,
                "buffer_seg": 15,
                "intento_sync": 0,
                "max_reintentos": 3,
                "proximo_reintento_ts": ahora_epoch + 12,
                "frescura": {"datos_retrasados": True, "mercado_abierto": True},
            },
            ahora_epoch=ahora_epoch,
        )
        self.assertIn("09:35:16 EST", barra)
        self.assertIn("09:30–09:35 NY (cerrada)", barra)
        self.assertIn("09:40:15 NY", barra)
        self.assertIn("en 04:00", barra)
        self.assertIn("Reintento 1/3 en 12s", barra)
        self.assertEqual(formatear_cuenta_regresiva(245), "04:05")


if __name__ == "__main__":
    unittest.main()
