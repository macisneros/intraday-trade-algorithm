import json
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

from advisor.desaceleracion import (
    ESTADO_COMPRA,
    ESTADO_COMPRA_DESAC,
    ESTADO_NEUTRAL,
    ESTADO_VENTA,
    ESTADO_VENTA_DESAC,
    evaluar_maquina_estados_tendencia,
)
from intraday_advisor import MultiTimeframeIntradayAdvisor
from replay_engine import recortar_datos_mtf_en_instante
from signal_history import SignalHistoryManager
from stop_loss_calculator import es_veredicto_accionable
from ui.charts_view import IntradayChartsView
from ui.notifications_ntfy import NtfyNotifier
from ui.state_manager import IntradayStateManager
from ui.tab_decision_view import TabDecisionView


def _crear_df_sintetico(
    closes: list[float],
    volumes: list[float] | None = None,
    start: str = "2026-12-01 09:30",
    freq: str = "5min",
    spread_hl: float = 0.4,
) -> pd.DataFrame:
    n = len(closes)
    idx = pd.date_range(start=start, periods=n, freq=freq, tz="America/New_York")
    close_arr = np.asarray(closes, dtype=float)
    open_arr = np.roll(close_arr, 1)
    open_arr[0] = close_arr[0] - 0.1
    high_arr = np.maximum(open_arr, close_arr) + spread_hl
    low_arr = np.minimum(open_arr, close_arr) - spread_hl
    vol_arr = (
        np.asarray(volumes, dtype=float)
        if volumes is not None
        else np.full(n, 100000.0, dtype=float)
    )
    df = pd.DataFrame(
        {
            "Open": open_arr,
            "High": high_arr,
            "Low": low_arr,
            "Close": close_arr,
            "Volume": vol_arr,
        },
        index=idx,
    )
    df["Fecha"] = df.index.date
    return df


def _datos_mtf_desde_df(df: pd.DataFrame, ticker: str = "TEST", marco: str = "5m") -> dict:
    spy_closes = np.full(len(df), 500.0, dtype=float)
    df_spy = _crear_df_sintetico(
        spy_closes.tolist(),
        start=df.index[0].strftime("%Y-%m-%d %H:%M"),
        freq="5min" if marco == "5m" else "15min",
    )
    return {
        ticker: {marco: df.copy()},
        "SPY": {marco: df_spy},
    }


class TestDesaceleracionTendencia(unittest.TestCase):
    def _advisor(
        self,
        sensibilidad: str = "Balanceada",
        activa: bool = True,
        gestion_riesgo_activa: bool = True,
        filtro_anti_chasing: bool = False,
        filtro_espacio_niveles: bool = False,
        mod_confluencia_ext_espacio: bool = False,
    ):
        return MultiTimeframeIntradayAdvisor(
            capital=25000.0,
            riesgo_pct=0.01,
            ratio_rr=2.0,
            umbral_veredicto=7.0,
            exigir_alineacion_mtf=False,
            filtros_combustible_activos=False,
            filtro_anti_chasing=filtro_anti_chasing,
            filtro_espacio_niveles=filtro_espacio_niveles,
            mod_confluencia_ext_espacio=mod_confluencia_ext_espacio,
            gestion_riesgo_activa=gestion_riesgo_activa,
            deteccion_desaceleracion_activa=activa,
            sensibilidad_desaceleracion=sensibilidad,
        )

    def test_invariante_neutral_nunca_salta_a_desacelerando(self):
        """Una tendencia tibia que nunca llega a COMPRA/VENTA no debe entrar a DESACELERANDO."""
        closes = [100.0 + 0.15 * np.sin(i * 0.4) for i in range(45)]
        df = _crear_df_sintetico(closes)
        adv = self._advisor(sensibilidad="Sensible")
        df_prep = adv._asegurar_indicadores(df)
        res = evaluar_maquina_estados_tendencia(
            advisor=adv,
            ticker="TEST",
            marco="5m",
            df_m=df_prep,
            dfs_prep={"5m": df_prep},
            df_spy=None,
            es_swing=False,
            ultimo_score_total=3.0,
            ultimo_buy_ok=False,
            ultimo_sell_ok=False,
            sensibilidad="Sensible",
        )
        estados = res["historial_estados"]
        for prev_e, cur_e in zip(estados[:-1], estados[1:]):
            if prev_e == ESTADO_NEUTRAL:
                self.assertNotIn(
                    cur_e,
                    (ESTADO_COMPRA_DESAC, ESTADO_VENTA_DESAC),
                    f"Transición ilegal {prev_e} -> {cur_e}",
                )

    def test_ciclo_alcista_completo_compra_desacelerando_neutral(self):
        """Verifica NEUTRAL -> COMPRA -> COMPRA DESACELERANDO -> NEUTRAL."""
        base = [100.0] * 15
        rally = [100.0 + i * 0.9 for i in range(1, 19)]
        freno = [116.3, 116.1, 115.6, 114.9, 114.2, 113.7]
        # Quiebre de estructura sin formar una nueva tendencia bajista completa
        quiebre = [112.0, 110.2, 110.4, 110.1, 110.3]
        closes = base + rally + freno + quiebre

        df = _crear_df_sintetico(closes, spread_hl=0.25)
        adv = self._advisor(sensibilidad="Balanceada")
        df_prep = adv._asegurar_indicadores(df)
        res = evaluar_maquina_estados_tendencia(
            advisor=adv,
            ticker="TEST",
            marco="5m",
            df_m=df_prep,
            dfs_prep={"5m": df_prep},
            df_spy=None,
            es_swing=False,
            ultimo_score_total=-2.0,
            ultimo_buy_ok=False,
            ultimo_sell_ok=False,
            sensibilidad="Balanceada",
        )
        estados = res["historial_estados"]

        for prev_e, cur_e in zip(estados[:-1], estados[1:]):
            if prev_e == ESTADO_NEUTRAL:
                self.assertNotIn(cur_e, (ESTADO_COMPRA_DESAC, ESTADO_VENTA_DESAC))

        self.assertIn(ESTADO_COMPRA, estados)
        self.assertIn(ESTADO_COMPRA_DESAC, estados)
        self.assertLess(estados.index(ESTADO_COMPRA), estados.index(ESTADO_COMPRA_DESAC))
        self.assertEqual(estados[-1], ESTADO_NEUTRAL)

    def test_ciclo_bajista_completo_venta_desacelerando_neutral(self):
        """Verifica NEUTRAL -> VENTA -> VENTA DESACELERANDO -> NEUTRAL."""
        base = [120.0] * 15
        caida = [120.0 - i * 0.9 for i in range(1, 19)]
        freno = [103.7, 103.9, 104.4, 105.1, 105.8, 106.3]
        quiebre = [108.0, 109.8, 109.6, 109.9, 109.7]
        closes = base + caida + freno + quiebre

        df = _crear_df_sintetico(closes, spread_hl=0.25)
        adv = self._advisor(sensibilidad="Balanceada")
        df_prep = adv._asegurar_indicadores(df)
        res = evaluar_maquina_estados_tendencia(
            advisor=adv,
            ticker="TEST",
            marco="5m",
            df_m=df_prep,
            dfs_prep={"5m": df_prep},
            df_spy=None,
            es_swing=False,
            ultimo_score_total=2.0,
            ultimo_buy_ok=False,
            ultimo_sell_ok=False,
            sensibilidad="Balanceada",
        )
        estados = res["historial_estados"]
        self.assertIn(ESTADO_VENTA, estados)
        self.assertIn(ESTADO_VENTA_DESAC, estados)
        self.assertLess(estados.index(ESTADO_VENTA), estados.index(ESTADO_VENTA_DESAC))
        self.assertEqual(estados[-1], ESTADO_NEUTRAL)

    def test_salto_brusco_omite_estado_intermedio(self):
        """Un desplome violento en 1 vela salta directo COMPRA -> NEUTRAL con quiebre_brusco=True."""
        base = [100.0] * 15
        rally = [100.0 + i * 0.8 for i in range(1, 16)]
        closes = base + rally + [98.0]
        df = _crear_df_sintetico(closes, spread_hl=0.25)
        adv = self._advisor(sensibilidad="Balanceada")
        df_prep = adv._asegurar_indicadores(df)

        res = evaluar_maquina_estados_tendencia(
            advisor=adv,
            ticker="TEST",
            marco="5m",
            df_m=df_prep,
            dfs_prep={"5m": df_prep},
            df_spy=None,
            es_swing=False,
            ultimo_score_total=-5.0,
            ultimo_buy_ok=False,
            ultimo_sell_ok=False,
            sensibilidad="Balanceada",
        )
        self.assertEqual(res["estado_previo"], ESTADO_COMPRA)
        self.assertEqual(res["estado_actual"], ESTADO_NEUTRAL)
        self.assertTrue(res["quiebre_brusco"])
        self.assertEqual(res["estado_impulso"], "Quiebre brusco")

    def test_pausa_sana_una_vela_no_genera_falso_positivo(self):
        """1 vela pequeña de respiro sobre EMA_9 con tendencia sana NO dispara DESACELERANDO."""
        base = [100.0] * 15
        rally = [100.0 + i * 0.8 for i in range(1, 16)]
        closes = base + rally + [111.85]
        df = _crear_df_sintetico(closes, spread_hl=0.20)
        adv = self._advisor(sensibilidad="Balanceada")
        datos = _datos_mtf_desde_df(df)
        _, df_est = adv.generar_tableros(datos, tickers=["TEST"], marco="5m")

        self.assertEqual(len(df_est), 1)
        self.assertEqual(df_est.iloc[0]["Veredicto"], ESTADO_COMPRA)

    def test_inmunidad_volumen_parcial_vela_abierta(self):
        """Un RVOL diminuto en la última vela abierta no debe provocar falsa desaceleración."""
        base = [100.0] * 15
        rally = [100.0 + i * 0.8 for i in range(1, 16)]
        closes = base + rally
        vols = [100000.0] * (len(closes) - 1) + [2000.0]
        df = _crear_df_sintetico(closes, volumes=vols, spread_hl=0.20)
        adv = self._advisor(sensibilidad="Balanceada")
        datos = _datos_mtf_desde_df(df)
        _, df_est = adv.generar_tableros(datos, tickers=["TEST"], marco="5m")

        self.assertEqual(df_est.iloc[0]["Veredicto"], ESTADO_COMPRA)
        self.assertLess(df_est.iloc[0]["Desaceleracion_%"], 40.0)

    def test_desacelerando_no_es_accionable_para_nueva_entrada(self):
        """COMPRA/VENTA DESACELERANDO debe reportar Acciones=0 y SL/TP/Inversión/Riesgo NaN."""
        self.assertFalse(es_veredicto_accionable(ESTADO_COMPRA_DESAC))
        self.assertFalse(es_veredicto_accionable(ESTADO_VENTA_DESAC))
        self.assertTrue(es_veredicto_accionable(ESTADO_COMPRA))
        self.assertTrue(es_veredicto_accionable(ESTADO_VENTA))

        base = [100.0] * 15
        rally = [100.0 + i * 0.9 for i in range(1, 19)]
        freno = [116.3, 116.1, 115.5, 114.6, 113.9]
        df = _crear_df_sintetico(base + rally + freno, spread_hl=0.25)
        adv = self._advisor(sensibilidad="Balanceada")
        datos = _datos_mtf_desde_df(df)
        _, df_est = adv.generar_tableros(datos, tickers=["TEST"], marco="5m")

        fila = df_est.iloc[0]
        self.assertEqual(fila["Veredicto"], ESTADO_COMPRA_DESAC)
        self.assertEqual(int(fila["Acciones"]), 0)
        self.assertTrue(pd.isna(fila["SL"]))
        self.assertTrue(pd.isna(fila["TP"]))
        self.assertTrue(pd.isna(fila["Inversion_$"]))
        self.assertTrue(pd.isna(fila["Riesgo_USD"]))
        self.assertIn("Frenando", fila["Impulso"])

    def test_gestion_riesgo_desactivada_conserva_compra_y_desacelerando(self):
        """En modo análisis técnico puro (gestion_riesgo_activa=False), ambos estados funcionan sin sizing."""
        base = [100.0] * 15
        rally = [100.0 + i * 0.9 for i in range(1, 19)]
        freno = [116.3, 116.1, 115.5, 114.6, 113.9]

        adv = self._advisor(sensibilidad="Balanceada", gestion_riesgo_activa=False)

        df_compra = _crear_df_sintetico(base + rally, spread_hl=0.25)
        _, est_c = adv.generar_tableros(_datos_mtf_desde_df(df_compra), tickers=["TEST"], marco="5m")
        self.assertEqual(est_c.iloc[0]["Veredicto"], ESTADO_COMPRA)
        self.assertEqual(int(est_c.iloc[0]["Acciones"]), 0)
        self.assertTrue(pd.isna(est_c.iloc[0]["SL"]))

        df_desac = _crear_df_sintetico(base + rally + freno, spread_hl=0.25)
        _, est_d = adv.generar_tableros(_datos_mtf_desde_df(df_desac), tickers=["TEST"], marco="5m")
        self.assertEqual(est_d.iloc[0]["Veredicto"], ESTADO_COMPRA_DESAC)
        self.assertEqual(int(est_d.iloc[0]["Acciones"]), 0)
        self.assertTrue(pd.isna(est_d.iloc[0]["SL"]))

    def test_filtro_1d_tambien_filtra_desacelerando_y_modo_a_favor(self):
        df_1d_up = _crear_df_sintetico([100.0 + i for i in range(25)], freq="1D")
        df_1d_dn = _crear_df_sintetico([125.0 - i for i in range(25)], freq="1D")

        adv_compras = MultiTimeframeIntradayAdvisor(
            busqueda_direccional_1d=True,
            modo_busqueda_1d="Solo compras",
        )
        sen_v, _ = adv_compras.aplicar_filtro_1d_a_senal(ESTADO_VENTA_DESAC, df_1d_up)
        sen_c, _ = adv_compras.aplicar_filtro_1d_a_senal(ESTADO_COMPRA_DESAC, df_1d_up)
        self.assertEqual(sen_v, "NEUTRAL")
        self.assertEqual(sen_c, ESTADO_COMPRA_DESAC)

        adv_favor = MultiTimeframeIntradayAdvisor(
            busqueda_direccional_1d=True,
            modo_busqueda_1d="A favor de 1D",
        )
        sen_v_dn, _ = adv_favor.aplicar_filtro_1d_a_senal(ESTADO_VENTA_DESAC, df_1d_dn)
        sen_c_dn, _ = adv_favor.aplicar_filtro_1d_a_senal(ESTADO_COMPRA_DESAC, df_1d_dn)
        self.assertEqual(sen_v_dn, ESTADO_VENTA_DESAC)
        self.assertEqual(sen_c_dn, "NEUTRAL")

    def test_modo_replay_determinista_sin_lookahead(self):
        """Recortar datos con replay_engine reproduce exactamente el estado en la vela histórica."""
        base = [100.0] * 15
        rally = [100.0 + i * 0.9 for i in range(1, 19)]
        freno = [116.3, 116.1, 115.6, 114.9, 114.2, 113.7]
        quiebre = [112.0, 110.2, 110.4, 110.1, 110.3]
        df_full = _crear_df_sintetico(base + rally + freno + quiebre, spread_hl=0.25)
        datos_full = _datos_mtf_desde_df(df_full)
        adv = self._advisor(sensibilidad="Balanceada")

        # Instante en pleno rally (vela 30): debe marcar COMPRA
        ts_rally = df_full.index[30].isoformat()
        datos_rep_rally = recortar_datos_mtf_en_instante(datos_full, ts_rally, marco_activo="5m")
        _, est_rally = adv.generar_tableros(datos_rep_rally, tickers=["TEST"], marco="5m")
        self.assertEqual(est_rally.iloc[0]["Veredicto"], ESTADO_COMPRA)

        # Instante en pleno freno (vela 38): debe marcar COMPRA DESACELERANDO
        ts_freno = df_full.index[38].isoformat()
        datos_rep_freno = recortar_datos_mtf_en_instante(datos_full, ts_freno, marco_activo="5m")
        _, est_freno = adv.generar_tableros(datos_rep_freno, tickers=["TEST"], marco="5m")
        self.assertEqual(est_freno.iloc[0]["Veredicto"], ESTADO_COMPRA_DESAC)

        # Instante final tras el quiebre: debe marcar ESPERAR / NEUTRAL
        _, est_final = adv.generar_tableros(datos_full, tickers=["TEST"], marco="5m")
        self.assertEqual(est_final.iloc[0]["Veredicto"], "ESPERAR / NEUTRAL")

    def test_reversion_completa_compra_a_venta(self):
        """Una reversión sostenida tras COMPRA transita a NEUTRAL y luego a VENTA válida."""
        base = [100.0] * 15
        rally = [100.0 + i * 0.9 for i in range(1, 19)]
        freno = [116.3, 116.1, 115.6, 114.9, 114.2, 113.7]
        caida_fuerte = [112.0, 110.2, 108.5, 107.0, 105.5, 104.2, 103.0, 102.0, 101.0, 100.0]
        df = _crear_df_sintetico(base + rally + freno + caida_fuerte, spread_hl=0.25)
        adv = self._advisor(sensibilidad="Balanceada")
        _, est = adv.generar_tableros(_datos_mtf_desde_df(df), tickers=["TEST"], marco="5m")
        self.assertEqual(est.iloc[0]["Veredicto"], ESTADO_VENTA)

    def test_signal_history_snapshot_e_ignora_desacelerando(self):
        """El historial incluye la config de desaceleración en el snapshot y no graba avisos de salida."""
        params = IntradayStateManager._valores_por_defecto()
        params["deteccion_desaceleracion_activa"] = True
        params["sensibilidad_desaceleracion"] = "Alta precisión"
        _, av_txt, cfg_json = SignalHistoryManager.construir_snapshot_config(params, marco="5m")
        self.assertIn("Desac: Alta precisión", av_txt)
        snap = json.loads(cfg_json)
        self.assertTrue(snap["ajustes_avanzados"]["deteccion_desaceleracion_activa"])
        self.assertEqual(snap["ajustes_avanzados"]["sensibilidad_desaceleracion"], "Alta precisión")

        with tempfile.TemporaryDirectory() as tmp:
            sig_csv = os.path.join(tmp, "senales.csv")
            with patch.dict(os.environ, {"TRADING_SIGNALS_CSV": sig_csv}):
                df_est = pd.DataFrame(
                    [
                        {
                            "Ticker": "NVDA",
                            "Veredicto": ESTADO_COMPRA_DESAC,
                            "Score_Total": 5.8,
                            "RVOL": 1.2,
                            "Setup": "TENDENCIA",
                            "Regimen": "TENDENCIA",
                            "Espacio": "Libre",
                        },
                        {
                            "Ticker": "TSLA",
                            "Veredicto": ESTADO_COMPRA,
                            "Score_Total": 8.2,
                            "RVOL": 1.5,
                            "Setup": "RUPTURA",
                            "Regimen": "TENDENCIA",
                            "Espacio": "Libre",
                        },
                    ]
                )
                df_ind = pd.DataFrame(
                    [
                        {"Ticker": "NVDA", "Precio": 140.0},
                        {"Ticker": "TSLA", "Precio": 320.0},
                    ]
                )
                n_grab = SignalHistoryManager.registrar_senales_desde_cuadro(
                    cuadro_est=df_est,
                    marco="5m",
                    cuadro_ind=df_ind,
                    grabar_activo=True,
                    params=params,
                )
                self.assertEqual(n_grab, 1)
                hist = SignalHistoryManager.cargar_historial()
                self.assertEqual(list(hist["ticker"]), ["TSLA"])

    def test_ntfy_alerta_desaceleracion_y_quiebre_brusco_sin_duplicados(self):
        with tempfile.TemporaryDirectory() as tmp:
            hist_path = os.path.join(tmp, "hist.json")
            ntfy = NtfyNotifier(
                tema="test-topic",
                alcance="General",
                tipo_senal="Ambas",
                alertar_desaceleracion=True,
                ruta_historial=hist_path,
            )
            enviados_log = []

            def fake_enviar(mensaje, titulo="", prioridad="default", tags=None):
                enviados_log.append((titulo, mensaje, prioridad, tags))
                return True

            with patch.object(ntfy, "enviar", side_effect=fake_enviar):
                import streamlit as st

                st.session_state.pop("test_ntfy_hist", None)

                df1 = pd.DataFrame([{"Ticker": "NVDA", "Veredicto": "COMPRA", "Score_Total": 8.5, "RVOL": 1.4, "Impulso": "Acelerando"}])
                mtf1 = {"NVDA": {"5m": pd.DataFrame({"Close": [100]}, index=pd.to_datetime(["2026-12-01 10:00"]))}}
                self.assertEqual(ntfy.procesar_cuadro(df1, "5m", mtf1, estado_key="test_ntfy_hist"), 1)

                df2 = pd.DataFrame([{"Ticker": "NVDA", "Veredicto": "COMPRA DESACELERANDO", "Score_Total": 6.1, "RVOL": 1.1, "Impulso": "Frenando 64% (SQZ↓ · EMA9↓)"}])
                mtf2 = {"NVDA": {"5m": pd.DataFrame({"Close": [99]}, index=pd.to_datetime(["2026-12-01 10:05"]))}}
                self.assertEqual(ntfy.procesar_cuadro(df2, "5m", mtf2, estado_key="test_ntfy_hist"), 1)
                self.assertIn("Desaceleración", enviados_log[-1][0])
                self.assertIn("COMPRA DESACELERANDO", enviados_log[-1][1])

                self.assertEqual(ntfy.procesar_cuadro(df2, "5m", mtf2, estado_key="test_ntfy_hist"), 0)

                df3 = pd.DataFrame([{"Ticker": "TSLA", "Veredicto": "COMPRA", "Score_Total": 9.0, "RVOL": 1.8, "Impulso": "Acelerando"}])
                mtf3 = {"TSLA": {"5m": pd.DataFrame({"Close": [420]}, index=pd.to_datetime(["2026-12-01 10:10"]))}}
                self.assertEqual(ntfy.procesar_cuadro(df3, "5m", mtf3, estado_key="test_ntfy_hist"), 1)

                df4 = pd.DataFrame([{"Ticker": "TSLA", "Veredicto": "ESPERAR / NEUTRAL", "Score_Total": -2.0, "RVOL": 2.5, "Impulso": "Quiebre brusco"}])
                mtf4 = {"TSLA": {"5m": pd.DataFrame({"Close": [405]}, index=pd.to_datetime(["2026-12-01 10:15"]))}}
                self.assertEqual(ntfy.procesar_cuadro(df4, "5m", mtf4, estado_key="test_ntfy_hist"), 1)
                self.assertIn("Quiebre", enviados_log[-1][0])
                self.assertEqual(enviados_log[-1][2], "high")

    def test_reaceleracion_desacelerando_vuelve_a_compra(self):
        """Tras un pullback que activa COMPRA DESACELERANDO, un nuevo impulso retoma COMPRA."""
        base = [100.0] * 15
        rally1 = [100.0 + i * 0.9 for i in range(1, 16)]
        pullback = [113.4, 113.0, 112.4, 111.8, 111.3]
        rally2 = [112.6, 113.9, 115.2, 116.5, 117.8]
        df = _crear_df_sintetico(base + rally1 + pullback + rally2, spread_hl=0.25)
        adv = self._advisor(sensibilidad="Balanceada")
        df_prep = adv._asegurar_indicadores(df)
        res = evaluar_maquina_estados_tendencia(
            advisor=adv,
            ticker="TEST",
            marco="5m",
            df_m=df_prep,
            dfs_prep={"5m": df_prep},
            df_spy=None,
            es_swing=False,
            ultimo_score_total=9.5,
            ultimo_buy_ok=True,
            ultimo_sell_ok=False,
            sensibilidad="Balanceada",
        )
        estados = res["historial_estados"]
        self.assertIn(ESTADO_COMPRA_DESAC, estados)
        idx_desac = estados.index(ESTADO_COMPRA_DESAC)
        self.assertIn(ESTADO_COMPRA, estados[idx_desac + 1 :])
        self.assertEqual(estados[-1], ESTADO_COMPRA)

    def test_ui_estilos_grafico_4colores_y_persistencia_csv(self):
        self.assertIn("#f9a825", TabDecisionView._estilizar_veredicto(ESTADO_COMPRA_DESAC))
        self.assertIn("#ef6c00", TabDecisionView._estilizar_veredicto(ESTADO_VENTA_DESAC))
        cols_all = TabDecisionView._obtener_columnas_visibles({"estructura": True, "veredicto": True})
        self.assertEqual(
            cols_all[cols_all.index("Regimen") : cols_all.index("Impulso") + 1],
            ["Regimen", "Setup", "Ext_ATR", "Espacio", "Objetivo_R", "Metodo_R", "Impulso"],
        )
        self.assertEqual(cols_all[-3:], ["Confluencia", "Prob_1R", "Veredicto"])
        self.assertIn("ATR", TabDecisionView._obtener_columnas_visibles({"volumen": True, "estructura": False, "metricas": False}))
        self.assertNotIn("Ext_ATR", TabDecisionView._obtener_columnas_visibles({"metricas": True, "estructura": False}))
        cols_ver = TabDecisionView._obtener_columnas_visibles({"estructura": False, "veredicto": True})
        self.assertNotIn("Impulso", cols_ver)

        df = _crear_df_sintetico([100, 102, 105, 104, 102, 99, 96, 98, 101])
        df["Squeeze_Mom"] = [1.0, 2.0, 3.0, 2.0, 1.0, -1.0, -3.0, -2.0, 0.5]
        df["Squeeze_On"] = [True, True, False, False, False, False, False, True, False]
        fig = IntradayChartsView.graficar_velas_mtf(df, "TEST", "5m")
        sqz_trace = [t for t in fig.data if t.name == "Squeeze Mom"][0]
        colores = list(sqz_trace.marker.color)
        self.assertIn("#00e676", colores)
        self.assertIn("#2e7d32", colores)
        self.assertIn("#ff1744", colores)
        self.assertIn("#8e2438", colores)
        # Conserva los puntos Squeeze On/Off propios de day_trading_bug_fix
        sqz_dots = [t for t in fig.data if t.name == "Squeeze On/Off"]
        self.assertEqual(len(sqz_dots), 1)

        with tempfile.TemporaryDirectory() as tmp:
            csv_path = os.path.join(tmp, "test_cfg.csv")
            with patch.dict(os.environ, {"TRADING_CONFIG_CSV": csv_path}):
                params = IntradayStateManager._valores_por_defecto()
                params["deteccion_desaceleracion_activa"] = True
                params["sensibilidad_desaceleracion"] = "Alta precisión"
                params["ntfy_alertar_desaceleracion"] = False
                IntradayStateManager.guardar_configuracion(params)
                cargado = IntradayStateManager.cargar_configuracion()
                self.assertTrue(cargado["deteccion_desaceleracion_activa"])
                self.assertEqual(cargado["sensibilidad_desaceleracion"], "Alta precisión")
                self.assertFalse(cargado["ntfy_alertar_desaceleracion"])

    def test_ui_app_sys_path_guard(self):
        app_path = os.path.join(ROOT_DIR, "ui", "app.py")
        with open(app_path, encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn("_ROOT_DIR = str(Path(__file__).resolve().parent.parent)", src)
        self.assertIn("sys.path.insert(0, _ROOT_DIR)", src)

    def test_cierre_automatico_desacelerando_confluencia_impulso_y_logica_o(self):
        """Prueba extensión opcional de cierre: apagada, solo Confluencia, solo Impulso y primera condición (O)."""
        # Escenario bajista que entra en VENTA y frena sin cruzar VWAP/EMA/ST aún
        base_dn = [120.0] * 15
        caida = [120.0 - i * 0.9 for i in range(1, 19)]
        freno_dn = [103.7, 103.9, 104.5, 105.4, 106.1]
        df_dn = _crear_df_sintetico(base_dn + caida + freno_dn, spread_hl=0.25)
        datos_dn = _datos_mtf_desde_df(df_dn)

        # 1) Apagado (default): permanece en VENTA DESACELERANDO
        adv_off = self._advisor(sensibilidad="Balanceada")
        _, est_off = adv_off.generar_tableros(datos_dn, tickers=["TEST"], marco="5m")
        fila_off = est_off.iloc[0]
        self.assertEqual(fila_off["Veredicto"], ESTADO_VENTA_DESAC)
        score_abs = abs(float(fila_off["Score_Total"]))
        decel_pct = float(fila_off["Desaceleracion_%"])
        impulso_pct = max(0.0, min(100.0, 100.0 - decel_pct))
        self.assertGreater(decel_pct, 50.0)
        self.assertLess(impulso_pct, 50.0)
        self.assertIn(f"{int(impulso_pct)}% · Frenando", str(fila_off["Impulso"]))

        def _adv_ext(activa, por_conf, umb_conf, por_imp, umb_imp):
            return MultiTimeframeIntradayAdvisor(
                capital=25000.0,
                riesgo_pct=0.01,
                ratio_rr=2.0,
                umbral_veredicto=7.0,
                exigir_alineacion_mtf=False,
                filtros_combustible_activos=False,
                filtro_anti_chasing=False,
                filtro_espacio_niveles=False,
                mod_confluencia_ext_espacio=False,
                deteccion_desaceleracion_activa=True,
                sensibilidad_desaceleracion="Balanceada",
                desac_salida_personalizada_activa=activa,
                desac_salida_por_confluencia=por_conf,
                desac_umbral_confluencia_salida=umb_conf,
                desac_salida_por_impulso=por_imp,
                desac_umbral_impulso_salida=umb_imp,
            )

        # 2) Solo Confluencia: cierra si score_dir <= umbral, mantiene si umbral está muy bajo
        adv_conf_hit = _adv_ext(True, True, score_abs + 0.5, False, 0.0)
        _, est_ch = adv_conf_hit.generar_tableros(datos_dn, tickers=["TEST"], marco="5m")
        self.assertEqual(est_ch.iloc[0]["Veredicto"], "ESPERAR / NEUTRAL")

        adv_conf_miss = _adv_ext(True, True, max(0.0, score_abs - 1.5), False, 50.0)
        _, est_cm = adv_conf_miss.generar_tableros(datos_dn, tickers=["TEST"], marco="5m")
        self.assertEqual(est_cm.iloc[0]["Veredicto"], ESTADO_VENTA_DESAC)

        # 3) Solo % de Impulso restante (0-50%): cierra si impulso_pct <= umbral, mantiene si umbral < impulso_pct
        adv_imp_hit = _adv_ext(True, False, 0.0, True, min(50.0, impulso_pct + 5.0))
        _, est_ih = adv_imp_hit.generar_tableros(datos_dn, tickers=["TEST"], marco="5m")
        self.assertEqual(est_ih.iloc[0]["Veredicto"], "ESPERAR / NEUTRAL")

        if impulso_pct > 5.0:
            adv_imp_miss = _adv_ext(True, False, 6.5, True, max(0.0, impulso_pct - 5.0))
            _, est_im = adv_imp_miss.generar_tableros(datos_dn, tickers=["TEST"], marco="5m")
            self.assertEqual(est_im.iloc[0]["Veredicto"], ESTADO_VENTA_DESAC)

        # 4) Lógica O (primera que se cumpla): solo Impulso se cumple (Confluencia NO) -> cierra igual
        adv_or_imp = _adv_ext(True, True, max(0.0, score_abs - 1.5), True, min(50.0, impulso_pct + 5.0))
        _, est_oi = adv_or_imp.generar_tableros(datos_dn, tickers=["TEST"], marco="5m")
        self.assertEqual(est_oi.iloc[0]["Veredicto"], "ESPERAR / NEUTRAL")

        # Lógica O: solo Confluencia se cumple (Impulso NO) -> cierra igual
        adv_or_conf = _adv_ext(True, True, score_abs + 0.5, True, 0.0)
        _, est_oc = adv_or_conf.generar_tableros(datos_dn, tickers=["TEST"], marco="5m")
        self.assertEqual(est_oc.iloc[0]["Veredicto"], "ESPERAR / NEUTRAL")

        # 5) Activa pero sin ninguna condición marcada -> mantiene DESACELERANDO
        adv_none = _adv_ext(True, False, 6.5, False, 50.0)
        _, est_none = adv_none.generar_tableros(datos_dn, tickers=["TEST"], marco="5m")
        self.assertEqual(est_none.iloc[0]["Veredicto"], ESTADO_VENTA_DESAC)

        # 6) Simetría alcista (COMPRA DESACELERANDO -> NEUTRAL al cumplirse condición)
        base_up = [100.0] * 15
        rally = [100.0 + i * 0.9 for i in range(1, 19)]
        freno_up = [116.3, 116.1, 115.5, 114.6, 113.9]
        datos_up = _datos_mtf_desde_df(_crear_df_sintetico(base_up + rally + freno_up, spread_hl=0.25))
        _, est_up_off = adv_off.generar_tableros(datos_up, tickers=["TEST"], marco="5m")
        self.assertEqual(est_up_off.iloc[0]["Veredicto"], ESTADO_COMPRA_DESAC)
        adv_up_on = _adv_ext(True, True, 6.0, True, 45.0)
        _, est_up_on = adv_up_on.generar_tableros(datos_up, tickers=["TEST"], marco="5m")
        self.assertEqual(est_up_on.iloc[0]["Veredicto"], "ESPERAR / NEUTRAL")

        # 7) Regresión exacta del bug de falsa re-entrada:
        #    Si una vela posterior a DESACELERANDO tiene raw_sell_ok=True sin re-aceleración real,
        #    subir Confluencia <= 10.0 o Impulso <= 50% NO puede resucitar una VENTA falsa.
        from advisor.desaceleracion import _construir_series_historicas

        freno_largo = [103.7, 103.9, 104.5, 105.4, 106.1, 105.9, 106.2]
        df_bug = _crear_df_sintetico(base_dn + caida + freno_largo, spread_hl=0.25)
        df_bug_prep = adv_off._asegurar_indicadores(df_bug)
        orig_series = {
            k: (v.copy() if hasattr(v, "copy") else v)
            for k, v in _construir_series_historicas(
                adv_off, "TEST", "5m", df_bug_prep, {"5m": df_bug_prep}, None, False
            ).items()
        }
        orig_series["raw_sell_ok"][-2] = True
        orig_series["st_dir"][-3:] = -1
        orig_series["ema9"][-3:] = orig_series["ema21"][-3:] - 0.5
        orig_series["close"][-3:] = orig_series["vwap"][-3:] - 0.1
        orig_series["score_total"][-1] = -0.95

        with patch("advisor.desaceleracion._construir_series_historicas", return_value=orig_series):
            r_off = evaluar_maquina_estados_tendencia(
                adv_off, "TEST", "5m", df_bug_prep, {"5m": df_bug_prep}, None, False,
                -0.95, False, False, salida_personalizada_activa=False,
            )
            self.assertEqual(r_off["estado_actual"], ESTADO_VENTA_DESAC)
            imp_actual = float(r_off["impulso_pct"])

            for umb_c in (2.0, 5.0, 7.5, 10.0):
                r_c = evaluar_maquina_estados_tendencia(
                    adv_off, "TEST", "5m", df_bug_prep, {"5m": df_bug_prep}, None, False,
                    -0.95, False, False,
                    salida_personalizada_activa=True,
                    salida_por_confluencia=True,
                    umbral_confluencia_salida=umb_c,
                    salida_por_impulso=False,
                )
                self.assertEqual(
                    r_c["estado_actual"],
                    ESTADO_NEUTRAL,
                    f"Confluencia <= {umb_c} debe cerrar a NEUTRAL, nunca resucitar VENTA",
                )
                self.assertNotIn(ESTADO_VENTA, r_c["historial_estados"][-3:])

            for umb_i in (min(100.0, imp_actual + 1.0), 50.0, 100.0):
                r_i = evaluar_maquina_estados_tendencia(
                    adv_off, "TEST", "5m", df_bug_prep, {"5m": df_bug_prep}, None, False,
                    -0.95, False, False,
                    salida_personalizada_activa=True,
                    salida_por_confluencia=False,
                    salida_por_impulso=True,
                    umbral_impulso_salida=umb_i,
                )
                self.assertEqual(
                    r_i["estado_actual"],
                    ESTADO_NEUTRAL,
                    f"Impulso <= {umb_i}% debe cerrar a NEUTRAL, nunca resucitar VENTA",
                )
                self.assertNotIn(ESTADO_VENTA, r_i["historial_estados"][-3:])

            # 8) Coherencia 1-a-1 con el valor actual de la tabla (sin candado de velas previas):
            #    a) Confluencia: vela previa -3.50, actual -7.62 -> 5.00 mantiene, 7.75 cierra.
            orig_series["score_total"][-2] = -3.50
            orig_series["score_total"][-1] = -7.62
            r_keep = evaluar_maquina_estados_tendencia(
                adv_off, "TEST", "5m", df_bug_prep, {"5m": df_bug_prep}, None, False,
                -7.62, False, False,
                salida_personalizada_activa=True,
                salida_por_confluencia=True,
                umbral_confluencia_salida=5.0,
                salida_por_impulso=False,
            )
            self.assertEqual(r_keep["estado_actual"], ESTADO_VENTA_DESAC)

            r_close = evaluar_maquina_estados_tendencia(
                adv_off, "TEST", "5m", df_bug_prep, {"5m": df_bug_prep}, None, False,
                -7.62, False, False,
                salida_personalizada_activa=True,
                salida_por_confluencia=True,
                umbral_confluencia_salida=7.75,
                salida_por_impulso=False,
            )
            self.assertEqual(r_close["estado_actual"], ESTADO_NEUTRAL)

            #    b) Impulso restante (0-50%): umbral < impulso_actual mantiene, umbral >= impulso_actual cierra.
            if imp_actual > 0.0:
                r_imp_keep = evaluar_maquina_estados_tendencia(
                    adv_off, "TEST", "5m", df_bug_prep, {"5m": df_bug_prep}, None, False,
                    -7.62, False, False,
                    salida_personalizada_activa=True,
                    salida_por_confluencia=False,
                    salida_por_impulso=True,
                    umbral_impulso_salida=max(0.0, imp_actual - 1.0),
                )
                self.assertEqual(r_imp_keep["estado_actual"], ESTADO_VENTA_DESAC)

            r_imp_close = evaluar_maquina_estados_tendencia(
                adv_off, "TEST", "5m", df_bug_prep, {"5m": df_bug_prep}, None, False,
                -7.62, False, False,
                salida_personalizada_activa=True,
                salida_por_confluencia=False,
                salida_por_impulso=True,
                umbral_impulso_salida=imp_actual,
            )
            self.assertEqual(r_imp_close["estado_actual"], ESTADO_NEUTRAL)

    def test_persistencia_csv_y_snapshot_cierre_desacelerando(self):
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = os.path.join(tmp, "cfg_desac_sal.csv")
            with patch.dict(os.environ, {"TRADING_CONFIG_CSV": csv_path}):
                params = IntradayStateManager._valores_por_defecto()
                self.assertFalse(params["desac_salida_personalizada_activa"])
                self.assertEqual(params["desac_umbral_impulso_salida"], 20.0)
                params["desac_salida_personalizada_activa"] = True
                params["desac_salida_por_confluencia"] = True
                params["desac_umbral_confluencia_salida"] = 3.25
                params["desac_salida_por_impulso"] = True
                params["desac_umbral_impulso_salida"] = 25.0
                IntradayStateManager.guardar_configuracion(params)
                cargado = IntradayStateManager.cargar_configuracion()
                self.assertTrue(cargado["desac_salida_personalizada_activa"])
                self.assertTrue(cargado["desac_salida_por_confluencia"])
                self.assertEqual(cargado["desac_umbral_confluencia_salida"], 3.25)
                self.assertTrue(cargado["desac_salida_por_impulso"])
                self.assertEqual(cargado["desac_umbral_impulso_salida"], 25.0)

                # Verifica rango completo 0-100% en persistencia CSV
                params["desac_umbral_impulso_salida"] = 75.0
                IntradayStateManager.guardar_configuracion(params)
                cargado_75 = IntradayStateManager.cargar_configuracion()
                self.assertEqual(cargado_75["desac_umbral_impulso_salida"], 75.0)
                params["desac_umbral_impulso_salida"] = 25.0

        _, av_txt, cfg_json = SignalHistoryManager.construir_snapshot_config(params, marco="5m")
        self.assertIn("Cierre: Conf≤3.25 o Imp≤25%", av_txt)
        snap = json.loads(cfg_json)["ajustes_avanzados"]
        self.assertTrue(snap["desac_salida_personalizada_activa"])
        self.assertEqual(snap["desac_umbral_confluencia_salida"], 3.25)
        self.assertTrue(snap["desac_salida_por_impulso"])
        self.assertEqual(snap["desac_umbral_impulso_salida"], 25.0)

    def test_replay_cache_sincroniza_agregar_y_quitar_activos(self):
        """En Modo Replay, agregar o quitar activos debe reflejarse de inmediato sin recorte obsoleto."""
        from ui.app import IntradayDashboardApp

        df_spy = _crear_df_sintetico([500.0 + i * 0.2 for i in range(40)])
        df_nvda = _crear_df_sintetico([120.0 + i * 0.3 for i in range(40)])
        df_coin = _crear_df_sintetico([200.0 + i * 0.4 for i in range(40)])
        ts_corte = df_spy.index[25].isoformat()
        base_key = (("5m", False, True, "10d", 25, "", ""), "5m", ts_corte, 0)

        raw_inicial = {
            "SPY": {"5m": df_spy},
            "NVDA": {"5m": df_nvda},
        }
        snap1 = IntradayDashboardApp._obtener_datos_replay_cacheados(
            datos_mtf_raw=raw_inicial,
            replay_ts_iso=ts_corte,
            marco_activo="5m",
            base_key_replay=base_key,
            cache_snap=None,
        )
        self.assertEqual(set(snap1.keys()), {"SPY", "NVDA"})
        self.assertEqual(snap1["NVDA"]["5m"].index[-1], df_spy.index[25])

        # Agregar COIN con la misma cache key (SPY no cambió) debe recortarlo e incluirlo
        raw_con_coin = {**raw_inicial, "COIN": {"5m": df_coin}}
        snap2 = IntradayDashboardApp._obtener_datos_replay_cacheados(
            datos_mtf_raw=raw_con_coin,
            replay_ts_iso=ts_corte,
            marco_activo="5m",
            base_key_replay=base_key,
            cache_snap=(base_key, snap1),
        )
        self.assertEqual(set(snap2.keys()), {"SPY", "NVDA", "COIN"})
        self.assertEqual(snap2["COIN"]["5m"].index[-1], df_spy.index[25])
        self.assertIs(snap2["SPY"], snap1["SPY"])

        # Quitar NVDA con la misma cache key debe removerlo de inmediato del snapshot
        raw_sin_nvda = {"SPY": {"5m": df_spy}, "COIN": {"5m": df_coin}}
        snap3 = IntradayDashboardApp._obtener_datos_replay_cacheados(
            datos_mtf_raw=raw_sin_nvda,
            replay_ts_iso=ts_corte,
            marco_activo="5m",
            base_key_replay=base_key,
            cache_snap=(base_key, snap2),
        )
        self.assertEqual(set(snap3.keys()), {"SPY", "COIN"})
        self.assertNotIn("NVDA", snap3)


if __name__ == "__main__":
    unittest.main(verbosity=2)
