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

from positions_manager import PositionManager
from ui.charts_view import IntradayChartsView
from ui.notifications_ntfy import NtfyNotifier


def _mk_df_5m(rows: list[tuple[str, float, float, float, float]]) -> pd.DataFrame:
    idx = pd.DatetimeIndex(
        [pd.Timestamp(ts, tz="America/New_York") for ts, _, _, _, _ in rows]
    )
    return pd.DataFrame(
        {
            "Open": [o for _, o, _, _, _ in rows],
            "High": [h for _, _, h, _, _ in rows],
            "Low": [l for _, _, _, l, _ in rows],
            "Close": [c for _, _, _, _, c in rows],
            "Volume": [100000.0] * len(rows),
        },
        index=idx,
    )


def _crear_pool_sintetico_con_rebote_sl():
    from market_data import YFinanceMultiTimeframeHandler as H

    idx_5m = pd.date_range("2026-12-03 09:30", periods=60, freq="5min", tz="America/New_York")
    idx_1d = pd.date_range("2026-10-01", periods=45, freq="B", tz="America/New_York")

    def _mk(base, con_dip_sl=False):
        c = np.linspace(base, base + 2.0, len(idx_5m))
        h = c + 0.3
        l = c - 0.3
        if con_dip_sl:
            # Vela -6: entrada ~120.0; vela -3: mechazo por debajo de SL=119.0 (118.40);
            # vela -1 (actual): rebota por encima de entrada (121.50)!
            c[-6] = 120.0
            h[-6] = 120.3
            l[-6] = 119.8
            c[-5] = 119.7
            h[-5] = 120.1
            l[-5] = 119.5
            c[-4] = 119.4
            h[-4] = 119.8
            l[-4] = 119.2
            c[-3] = 119.3
            h[-3] = 119.6
            l[-3] = 118.40
            c[-2] = 120.6
            h[-2] = 120.9
            l[-2] = 119.9
            c[-1] = 121.50
            h[-1] = 121.70
            l[-1] = 120.80

        df5 = H._calcular_indicadores(
            pd.DataFrame(
                {"Open": c - 0.1, "High": h, "Low": l, "Close": c, "Volume": 100000.0},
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
        "NVDA": _mk(118.5, con_dip_sl=True),
        "AMD": _mk(150.0),
        "AAPL": _mk(220.0),
    }



def _aplicar_chunckies_confirmando(at) -> None:
    """Pulsa 'Aplicar' y, si una sección está desactivada, confirma 'Sí, activar y aplicar' (flujo real)."""
    if at.sidebar.button(key="btn_aplicar_presets_parciales").disabled:
        # Tras aplicar, la selección se vacía y el botón queda deshabilitado: re-elegir como haría el usuario.
        ms = at.sidebar.multiselect(key="presets_aplicar_multiselect")
        ms.set_value([ms.options[0]]).run()
    at.sidebar.button(key="btn_aplicar_presets_parciales").click().run()
    for _ in range(5):
        if not any(b.key == "btn_confirmar_activar_chunckie" for b in at.sidebar.button):
            break
        at.sidebar.button(key="btn_confirmar_activar_chunckie").click().run()

class TestPosicionesYBarridoVelas(unittest.TestCase):
    def setUp(self):
        self._ntfy_patcher = patch.object(NtfyNotifier, "enviar", return_value=False)
        self._ntfy_patcher.start()
        self.addCleanup(self._ntfy_patcher.stop)

    def test_barrido_detecta_sl_tocado_tras_rebote_e_ignora_vela_de_entrada(self):
        with tempfile.TemporaryDirectory() as tmp:
            pos_path = os.path.join(tmp, "pos.json")
            with patch.dict(os.environ, {"TRADING_POSITIONS_JSON": pos_path}):
                # Vela de entrada (10:00) tiene Low=97.0 (< SL=98.0), pero NO debe disparar (es <= entrada_ts).
                # Vela 10:10 toca SL (Low=97.50) y luego 10:15 rebota a 101.50!
                df_5m = _mk_df_5m([
                    ("2026-12-03 10:00", 100.0, 100.5, 97.0, 100.0),
                    ("2026-12-03 10:05", 100.0, 100.6, 99.1, 100.2),
                    ("2026-12-03 10:10", 100.1, 100.2, 97.50, 99.2),
                    ("2026-12-03 10:15", 99.3, 101.8, 99.2, 101.50),
                ])
                pos = PositionManager.abrir_posicion(
                    ticker="NVDA",
                    direccion="LONG",
                    precio_entrada=100.0,
                    cantidad=10.0,
                    sl=98.0,
                    tp=104.0,
                    entrada_ts="2026-12-03T10:00:00-05:00",
                    setup="PULLBACK",
                )

                # Caso 1: solo velas hasta 10:05 -> NO dispara aunque vela 10:00 tuviera Low=97.0
                ev_pre = PositionManager.evaluar_posicion_con_velas(
                    pos, {"NVDA": {"5m": df_5m.iloc[:2]}}
                )
                self.assertFalse(ev_pre["sl_tocado"])
                self.assertEqual(ev_pre["evento_critico"], "OK")

                # Caso 2: con todas las velas hasta 10:15 -> detecta toque de SL en 10:10 pese al rebote a 101.50
                ev = PositionManager.evaluar_posicion_con_velas(
                    pos, {"NVDA": {"5m": df_5m}}
                )
                self.assertTrue(ev["sl_tocado"])
                self.assertFalse(ev["tp_tocado"])
                self.assertEqual(ev["evento_critico"], "SL_TOCADO")
                self.assertTrue(ev["reboto_tras_sl"])
                self.assertEqual(ev["sl_extremo"], 97.5)
                self.assertIn("10:10", ev["sl_tocado_etq"])
                self.assertEqual(ev["precio_actual"], 101.5)
                self.assertEqual(ev["pnl_usd"], 15.0)
                self.assertEqual(ev["r_actual"], 0.75)

                # Caso 3: ignorar toque previo avanza cursor a 10:15 -> deja de alertar hasta nueva vela
                pos_ign = PositionManager.ignorar_toque_nivel(
                    pos["id"], nivel="SL", hasta_ts_iso=ev["ultima_vela_ts"]
                )
                ev_ign = PositionManager.evaluar_posicion_con_velas(
                    pos_ign, {"NVDA": {"5m": df_5m}}
                )
                self.assertFalse(ev_ign["sl_tocado"])
                self.assertEqual(ev_ign["evento_critico"], "OK")

                # Caso 4: llega nueva vela 10:20 que vuelve a tocar SL -> alerta nuevamente
                df_5m_nuevo = _mk_df_5m([
                    ("2026-12-03 10:00", 100.0, 100.5, 97.0, 100.0),
                    ("2026-12-03 10:05", 100.0, 100.6, 99.1, 100.2),
                    ("2026-12-03 10:10", 100.1, 100.2, 97.50, 99.2),
                    ("2026-12-03 10:15", 99.3, 101.8, 99.2, 101.50),
                    ("2026-12-03 10:20", 101.0, 101.1, 97.80, 98.10),
                ])
                ev_re = PositionManager.evaluar_posicion_con_velas(
                    pos_ign, {"NVDA": {"5m": df_5m_nuevo}}
                )
                self.assertTrue(ev_re["sl_tocado"])
                self.assertIn("10:20", ev_re["sl_tocado_etq"])

    def test_short_orden_cronologico_sl_tp_misma_vela_breakeven_y_swing_1d(self):
        with tempfile.TemporaryDirectory() as tmp:
            pos_path = os.path.join(tmp, "pos.json")
            with patch.dict(os.environ, {"TRADING_POSITIONS_JSON": pos_path}):
                # SHORT: TP primero en 10:05 (Low=95.5 <= 96.0), luego SL en 10:10 (High=102.5 >= 102.0)
                df_short = _mk_df_5m([
                    ("2026-12-03 10:00", 100.0, 100.5, 99.5, 100.0),
                    ("2026-12-03 10:05", 99.5, 99.8, 95.5, 96.2),
                    ("2026-12-03 10:10", 96.5, 102.5, 96.4, 101.5),
                ])
                pos_s = PositionManager.abrir_posicion(
                    ticker="TSLA",
                    direccion="SHORT",
                    precio_entrada=100.0,
                    cantidad=5.0,
                    sl=102.0,
                    tp=96.0,
                    entrada_ts="2026-12-03T10:00:00-05:00",
                    setup="RUPTURA",
                )
                ev_s = PositionManager.evaluar_posicion_con_velas(
                    pos_s, {"TSLA": {"5m": df_short}}
                )
                self.assertTrue(ev_s["tp_tocado"])
                self.assertTrue(ev_s["sl_tocado"])
                self.assertEqual(ev_s["evento_critico"], "TP_TOCADO")
                self.assertTrue(ev_s["retrocedio_tras_tp"])

                # Misma vela toca ambos niveles -> SL_Y_TP_MISMA_VELA
                df_misma = _mk_df_5m([
                    ("2026-12-03 10:00", 100.0, 100.5, 99.5, 100.0),
                    ("2026-12-03 10:05", 100.0, 103.0, 95.0, 100.0),
                ])
                ev_misma = PositionManager.evaluar_posicion_con_velas(
                    pos_s, {"TSLA": {"5m": df_misma}}
                )
                self.assertEqual(ev_misma["evento_critico"], "SL_Y_TP_MISMA_VELA")

                # Breakeven: riesgo abierto pasa a 0 pero el cálculo de R conserva sl_inicial (2.0)
                df_be = _mk_df_5m([
                    ("2026-12-03 10:00", 100.0, 100.2, 99.8, 100.0),
                    ("2026-12-03 10:05", 99.8, 99.9, 96.8, 97.0),
                ])
                ev_antes_be = PositionManager.evaluar_posicion_con_velas(
                    pos_s, {"TSLA": {"5m": df_be}}
                )
                self.assertTrue(ev_antes_be["listo_breakeven"])
                self.assertEqual(ev_antes_be["riesgo_abierto_usd"], 10.0)
                self.assertEqual(ev_antes_be["r_actual"], 1.5)

                pos_be = PositionManager.mover_sl_breakeven(
                    pos_s["id"], ts_referencia_iso="2026-12-03T10:05:00-05:00"
                )
                ev_tras_be = PositionManager.evaluar_posicion_con_velas(
                    pos_be, {"TSLA": {"5m": df_be}}
                )
                self.assertEqual(ev_tras_be["riesgo_abierto_usd"], 0.0)
                self.assertEqual(ev_tras_be["r_actual"], 1.5)
                self.assertFalse(ev_tras_be["listo_breakeven"])

                # Swing anterior al inicio de 5m: barre 1D previo a 5m y detecta toque histórico de SL
                idx_1d = pd.DatetimeIndex(
                    [
                        pd.Timestamp("2026-11-20", tz="America/New_York"),
                        pd.Timestamp("2026-11-24", tz="America/New_York"),
                        pd.Timestamp("2026-12-03", tz="America/New_York"),
                    ]
                )
                df_1d = pd.DataFrame(
                    {
                        "Open": [100.0, 99.0, 103.0],
                        "High": [101.0, 100.0, 105.0],
                        "Low": [99.5, 94.0, 102.0],
                        "Close": [100.0, 98.0, 104.0],
                    },
                    index=idx_1d,
                )
                df_5m_rec = _mk_df_5m([("2026-12-03 10:00", 103.5, 104.5, 103.0, 104.0)])
                pos_swing = PositionManager.abrir_posicion(
                    ticker="AAPL",
                    direccion="LONG",
                    precio_entrada=100.0,
                    cantidad=10.0,
                    sl=95.0,
                    tp=115.0,
                    marco="1D",
                    entrada_ts="2026-11-20T16:00:00-05:00",
                )
                ev_swing = PositionManager.evaluar_posicion_con_velas(
                    pos_swing, {"AAPL": {"5m": df_5m_rec, "1D": df_1d}}
                )
                self.assertTrue(ev_swing["sl_tocado"])
                self.assertEqual(ev_swing["sl_extremo"], 94.0)
                self.assertTrue(ev_swing["reboto_tras_sl"])

    def test_grafico_velas_y_ntfy_posiciones_deduplicado(self):
        df_5m = _mk_df_5m([
            ("2026-12-03 10:00", 100.0, 101.0, 99.5, 100.5),
            ("2026-12-03 10:05", 100.5, 102.0, 100.0, 101.5),
        ])
        fig = IntradayChartsView.graficar_velas_mtf(
            df=df_5m,
            ticker="NVDA",
            marco="5m",
            posiciones_ticker=[
                {"direccion": "LONG", "precio_entrada": 100.0, "sl": 98.5, "tp": 103.0}
            ],
        )
        anotaciones = [a.text for a in (fig.layout.annotations or [])]
        self.assertTrue(any("Entrada LONG" in t for t in anotaciones))
        self.assertTrue(any("SL Pos." in t for t in anotaciones))
        self.assertTrue(any("TP Pos." in t for t in anotaciones))

        with tempfile.TemporaryDirectory() as tmp:
            hist_pos = os.path.join(tmp, "ntfy_pos.json")
            notif = NtfyNotifier(
                tema="tema_test",
                alertar_posiciones=True,
                ruta_historial_posiciones=hist_pos,
            )
            evaluaciones = [
                {
                    "id": "pos_1",
                    "ticker": "NVDA",
                    "direccion": "LONG",
                    "precio_entrada": 100.0,
                    "precio_actual": 101.5,
                    "sl": 98.0,
                    "sl_extremo": 97.5,
                    "sl_tocado_ts": "2026-12-03T10:10:00-05:00",
                    "sl_tocado_etq": "2026-12-03 10:10 NY",
                    "reboto_tras_sl": True,
                    "evento_critico": "SL_TOCADO",
                    "listo_breakeven": False,
                    "desacelerando_en_mi_dir": True,
                    "veredicto_motor": "COMPRA DESACELERANDO",
                    "impulso_motor": "40% · Frenando",
                    "ultima_vela_ts": "2026-12-03T10:15:00-05:00",
                }
            ]
            with patch.object(notif, "enviar", return_value=True) as mock_env:
                n1 = notif.procesar_posiciones_abiertas(
                    evaluaciones, marco="5m", estado_key="test_ntfy_pos_1"
                )
                n2 = notif.procesar_posiciones_abiertas(
                    evaluaciones, marco="5m", estado_key="test_ntfy_pos_1"
                )
                self.assertEqual(n1, 2)  # SL + Desaceleración
                self.assertEqual(n2, 0)  # Deduplicado
                self.assertEqual(mock_env.call_count, 2)

    def test_flujo_ui_replay_a_vivo_detecta_sl_tras_rebote_cierra_y_conserva_en_reset(self):
        from streamlit.testing.v1 import AppTest
        import ui.market_service as ms

        pool = _crear_pool_sintetico_con_rebote_sl()
        ts_entrada_nvda = pool["NVDA"]["5m"].index[-6].isoformat()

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
            presets_path = os.path.join(tmp, "presets.json")
            pos_path = os.path.join(tmp, "positions.json")
            with patch.dict(
                os.environ,
                {
                    "TRADING_CONFIG_CSV": csv_path,
                    "TRADING_PRESETS_JSON": presets_path,
                    "TRADING_POSITIONS_JSON": pos_path,
                },
            ), patch.object(ms, "cargar_intradia_cacheado", side_effect=fake_intra), patch.object(
                ms, "cargar_diario_semanal_cacheado", side_effect=fake_diario
            ), patch.object(ms, "_verificar_ticker_en_yf", return_value=True), patch.object(
                PositionManager,
                "ahora_ny",
                return_value=pd.Timestamp("2026-12-04 14:30", tz="America/New_York").to_pydatetime(),
            ):
                # Posición abierta en vela -6: vela -3 tocó SL (118.40 <= 119.0), vela -1 rebotó a 121.50
                pos = PositionManager.abrir_posicion(
                    ticker="NVDA",
                    direccion="LONG",
                    precio_entrada=120.0,
                    cantidad=10.0,
                    sl=119.0,
                    tp=123.0,
                    marco="5m",
                    setup="PULLBACK",
                    entrada_ts=ts_entrada_nvda,
                )

                at = AppTest.from_file(os.path.join(ROOT_DIR, "ui", "app.py"), default_timeout=25)
                at.run()
                self.assertEqual(len(at.exception), 0)

                # En Vivo debe detectarse el toque de SL pese al rebote y aparecer banner de error + botón confirmar
                errores_vivo = [str(e.value) for e in at.error]
                self.assertTrue(
                    any("NVDA" in txt and "SL" in txt and "rebotó" in txt for txt in errores_vivo),
                    f"No se encontró aviso de SL tras rebote: {errores_vivo}",
                )

                # Entrar a Modo Replay: el banner de Replay debe avisar que hay 1 posición abierta pausada
                at.toggle(key="toggle_modo_replay").set_value(True).run()
                self.assertEqual(len(at.exception), 0)
                infos_replay = [str(i.value) for i in at.info]
                self.assertTrue(
                    any("posición(es) abierta(s)" in txt and "NVDA" in txt for txt in infos_replay),
                    f"No se encontró aviso de posición abierta en Replay: {infos_replay}",
                )

                # Volver a Vivo y confirmar cierre por SL desde la alerta de 6️⃣ Posiciones
                at.toggle(key="toggle_modo_replay").set_value(False).run()
                self.assertEqual(len(at.exception), 0)
                at.button(key=f"pos_alert_confirm_{pos['id']}").click().run()
                self.assertEqual(len(at.exception), 0)

                pos_actual = PositionManager.cargar_posiciones()
                self.assertEqual(len(pos_actual), 1)
                self.assertEqual(pos_actual[0]["estado"], "CERRADA")
                self.assertEqual(pos_actual[0]["motivo_cierre"], "SL")
                self.assertEqual(pos_actual[0]["pnl_usd_realizado"], -10.0)
                self.assertEqual(pos_actual[0]["r_realizado"], -1.0)

                # Abrir una nueva posición rápida desde Tab 1 y verificar que «Descartar cambios» NO borra posiciones
                at.button(key="btn_tab1_tomar_posicion").click().run()
                self.assertEqual(len(at.exception), 0)
                self.assertEqual(len(PositionManager.cargar_posiciones()), 2)

                btn_guardar = next(b for b in at.sidebar.button if "Guardar Configuración" in str(b.label))
                btn_guardar.click().run()
                self.assertEqual(len(at.exception), 0)
                at.number_input(key="num_capital_cuenta").set_value(50000.0).run()
                at.button(key="btn_descartar_cambios_config").click().run()
                self.assertEqual(len(at.exception), 0)
                self.assertEqual(at.session_state["num_capital_cuenta"], 25000.0)
                self.assertEqual(len(PositionManager.cargar_posiciones()), 2)

    def test_ganancia_neta_y_filtro_por_fechas_en_diario(self):
        from datetime import date

        with tempfile.TemporaryDirectory() as tmp:
            pos_path = os.path.join(tmp, "pos_fechas.json")
            with patch.dict(os.environ, {"TRADING_POSITIONS_JSON": pos_path}):
                # 3 operaciones cerradas en distintas fechas NY:
                # 2026-11-25: +$300 (LONG 100->130 x 10)
                # 2026-12-03: -$120 (LONG 100->88 x 10)
                # 2026-12-04: +$250 (SHORT 100->75 x 10)
                p1 = PositionManager.abrir_posicion(
                    ticker="NVDA", direccion="LONG", precio_entrada=100.0, cantidad=10.0,
                    sl=95.0, tp=130.0, setup="PULLBACK", entrada_ts="2026-11-25T10:00:00-05:00",
                )
                PositionManager.cerrar_posicion(
                    p1["id"], precio_salida=130.0, motivo_cierre="TP", salida_ts="2026-11-25T14:00:00-05:00"
                )
                p2 = PositionManager.abrir_posicion(
                    ticker="AMD", direccion="LONG", precio_entrada=100.0, cantidad=10.0,
                    sl=88.0, tp=124.0, setup="RUPTURA", entrada_ts="2026-12-03T10:00:00-05:00",
                )
                PositionManager.cerrar_posicion(
                    p2["id"], precio_salida=88.0, motivo_cierre="SL", salida_ts="2026-12-03T11:30:00-05:00"
                )
                p3 = PositionManager.abrir_posicion(
                    ticker="TSLA", direccion="SHORT", precio_entrada=100.0, cantidad=10.0,
                    sl=110.0, tp=75.0, setup="SQUEEZE", entrada_ts="2026-12-04T09:45:00-05:00",
                )
                PositionManager.cerrar_posicion(
                    p3["id"], precio_salida=75.0, motivo_cierre="TP", salida_ts="2026-12-04T15:00:00-05:00"
                )

                cerradas = PositionManager.cargar_posiciones()

                # Todo el historial: ganancias +550, pérdidas 120 -> neta +430
                res_all = PositionManager.resumir_portafolio([], cerradas)
                self.assertEqual(res_all["ganancia_bruta_usd"], 550.0)
                self.assertEqual(res_all["perdida_bruta_usd"], 120.0)
                self.assertEqual(res_all["ganancia_neta_usd"], 430.0)

                # Últimos 2 días (2026-12-03 a 2026-12-04): ganancias +250, pérdidas 120 -> neta +130
                f_2d = PositionManager.filtrar_cerradas_por_fechas(
                    cerradas, fecha_desde=date(2026, 12, 3), fecha_hasta=date(2026, 12, 4)
                )
                self.assertEqual(len(f_2d), 2)
                res_2d = PositionManager.resumir_portafolio([], f_2d)
                self.assertEqual(res_2d["ganancia_bruta_usd"], 250.0)
                self.assertEqual(res_2d["perdida_bruta_usd"], 120.0)
                self.assertEqual(res_2d["ganancia_neta_usd"], 130.0)

                # Franja pasada (solo noviembre): +300 neta, 0 pérdidas
                f_nov = PositionManager.filtrar_cerradas_por_fechas(
                    cerradas, fecha_desde="2026-11-20", fecha_hasta="2026-11-30"
                )
                self.assertEqual(len(f_nov), 1)
                res_nov = PositionManager.resumir_portafolio([], f_nov)
                self.assertEqual(res_nov["ganancia_bruta_usd"], 300.0)
                self.assertEqual(res_nov["perdida_bruta_usd"], 0.0)
                self.assertEqual(res_nov["ganancia_neta_usd"], 300.0)

                # Rango invertido se normaliza sin error
                f_inv = PositionManager.filtrar_cerradas_por_fechas(
                    cerradas, fecha_desde=date(2026, 12, 4), fecha_hasta=date(2026, 12, 3)
                )
                self.assertEqual(len(f_inv), 2)

    def test_validaciones_niveles_duplicados_y_precision_cero(self):
        with tempfile.TemporaryDirectory() as tmp:
            pos_path = os.path.join(tmp, "pos_val.json")
            with patch.dict(os.environ, {"TRADING_POSITIONS_JSON": pos_path}):
                # LONG con SL > Entrada o TP < Entrada debe ser rechazado
                with self.assertRaises(ValueError):
                    PositionManager.abrir_posicion(
                        ticker="AAPL", direccion="LONG", precio_entrada=1000.0,
                        cantidad=100.0, sl=24334.0, tp=12.0,
                    )
                with self.assertRaises(ValueError):
                    PositionManager.abrir_posicion(
                        ticker="AAPL", direccion="LONG", precio_entrada=100.0,
                        cantidad=10.0, sl=95.0, tp=99.0,
                    )
                # SHORT con SL < Entrada o TP > Entrada debe ser rechazado
                with self.assertRaises(ValueError):
                    PositionManager.abrir_posicion(
                        ticker="AAPL", direccion="SHORT", precio_entrada=100.0,
                        cantidad=10.0, sl=95.0, tp=90.0,
                    )
                with self.assertRaises(ValueError):
                    PositionManager.abrir_posicion(
                        ticker="AAPL", direccion="SHORT", precio_entrada=100.0,
                        cantidad=10.0, sl=105.0, tp=102.0,
                    )

                # Apertura válida + protección anti-duplicado
                p_ok = PositionManager.abrir_posicion(
                    ticker="QQQ", direccion="LONG", precio_entrada=654.55,
                    cantidad=2009.0, sl=600.0, tp=660.0,
                    entrada_ts="2026-12-03T10:00:00-05:00",
                )
                with self.assertRaises(ValueError):
                    PositionManager.abrir_posicion(
                        ticker="QQQ", direccion="LONG", precio_entrada=654.55,
                        cantidad=2009.0, sl=600.0, tp=660.0,
                        entrada_ts="2026-12-03T10:00:00-05:00",
                    )

                # Ruido float (654.5499877 vs 654.55 x 2009) NO debe producir -$0.02 fantasma
                df_ruido = _mk_df_5m([
                    ("2026-12-03 10:00", 654.55, 654.60, 654.50, 654.54998779),
                ])
                ev_cero = PositionManager.evaluar_posicion_con_velas(
                    p_ok, {"QQQ": {"5m": df_ruido}}
                )
                self.assertEqual(ev_cero["pnl_usd"], 0.0)
                self.assertEqual(ev_cero["pnl_pct"], 0.0)
                self.assertEqual(ev_cero["r_actual"], 0.0)

                # Edición: rechaza SL >= TP, pero permite trailing SL a ganancia/BE (< TP)
                with self.assertRaises(ValueError):
                    PositionManager.actualizar_posicion(p_ok["id"], sl=665.0, tp=660.0)
                upd_be = PositionManager.actualizar_posicion(p_ok["id"], sl=655.0, tp=660.0)
                self.assertEqual(upd_be["sl"], 655.0)

    def test_flujo_ui_validacion_direccion_ocultar_cuadro_y_feedback_tab1(self):
        from streamlit.testing.v1 import AppTest
        import ui.market_service as ms

        pool = _crear_pool_sintetico_con_rebote_sl()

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
            presets_path = os.path.join(tmp, "presets.json")
            pos_path = os.path.join(tmp, "positions.json")
            with patch.dict(
                os.environ,
                {
                    "TRADING_CONFIG_CSV": csv_path,
                    "TRADING_PRESETS_JSON": presets_path,
                    "TRADING_POSITIONS_JSON": pos_path,
                },
            ), patch.object(ms, "cargar_intradia_cacheado", side_effect=fake_intra), patch.object(
                ms, "cargar_diario_semanal_cacheado", side_effect=fake_diario
            ), patch.object(ms, "_verificar_ticker_en_yf", return_value=True), patch.object(
                PositionManager,
                "ahora_ny",
                return_value=pd.Timestamp("2026-12-04 14:30", tz="America/New_York").to_pydatetime(),
            ):
                at = AppTest.from_file(os.path.join(ROOT_DIR, "ui", "app.py"), default_timeout=25)
                at.run()
                self.assertEqual(len(at.exception), 0)

                # Ocultar Cuadro Detallado NO debe ocultar Registrar posición rápida
                at.checkbox(key="vista_ocultar_cuadro_ejecucion").set_value(True).run()
                self.assertEqual(len(at.exception), 0)
                tk_sel = at.selectbox(key="tab1_pos_rapida_ticker").value

                # Cambiar dirección a SHORT y luego LONG recalcula SL y TP coherentemente
                at.selectbox(key=f"tab1_q_dir_{tk_sel}").set_value("SHORT").run()
                px_s = at.number_input(key=f"tab1_q_px_{tk_sel}").value
                sl_s = at.number_input(key=f"tab1_q_sl_{tk_sel}_SHORT").value
                tp_s = at.number_input(key=f"tab1_q_tp_{tk_sel}_SHORT").value
                if sl_s > 0:
                    self.assertGreater(sl_s, px_s)
                if tp_s > 0:
                    self.assertLess(tp_s, px_s)

                at.selectbox(key=f"tab1_q_dir_{tk_sel}").set_value("LONG").run()
                px_l = at.number_input(key=f"tab1_q_px_{tk_sel}").value
                sl_l = at.number_input(key=f"tab1_q_sl_{tk_sel}_LONG").value
                tp_l = at.number_input(key=f"tab1_q_tp_{tk_sel}_LONG").value
                if sl_l > 0:
                    self.assertLess(sl_l, px_l)
                if tp_l > 0:
                    self.assertGreater(tp_l, px_l)

                # Niveles ilógicos en LONG (SL > Entrada, TP < Entrada) deshabilitan el botón
                at.number_input(key=f"tab1_q_sl_{tk_sel}_LONG").set_value(px_l + 50.0).run()
                at.number_input(key=f"tab1_q_tp_{tk_sel}_LONG").set_value(max(0.5, px_l - 50.0)).run()
                self.assertTrue(at.button(key="btn_tab1_tomar_posicion").disabled)

                # Restaurar niveles válidos y tomar posición -> feedback inmediato + bloqueo anti-duplicado
                at.number_input(key=f"tab1_q_sl_{tk_sel}_LONG").set_value(round(px_l - 2.0, 2)).run()
                at.number_input(key=f"tab1_q_tp_{tk_sel}_LONG").set_value(round(px_l + 4.0, 2)).run()
                self.assertFalse(at.button(key="btn_tab1_tomar_posicion").disabled)
                at.button(key="btn_tab1_tomar_posicion").click().run()
                self.assertEqual(len(at.exception), 0)
                self.assertEqual(len(PositionManager.cargar_posiciones()), 1)
                self.assertTrue(
                    any("registrada" in str(s.value) for s in at.success),
                    "Debe mostrarse confirmación inmediata en Tab 1 al registrar posición.",
                )
                # Sin confirmar el checkbox extra, el botón queda deshabilitado para evitar duplicados
                self.assertTrue(at.button(key="btn_tab1_tomar_posicion").disabled)

    def test_regresiones_video2_sl_cruzado_actual_r_reparado_ticker_invalido_be_y_hoy(self):
        from datetime import datetime
        from streamlit.testing.v1 import AppTest
        import ui.market_service as ms
        from positions_manager import TZ_NY

        with tempfile.TemporaryDirectory() as tmp:
            pos_path = os.path.join(tmp, "pos_v2.json")
            with patch.dict(os.environ, {"TRADING_POSITIONS_JSON": pos_path}):
                # 1) Posición con precio actual ya por debajo del SL en la última vela -> debe detectar SL_TOCADO
                df_qqq = _mk_df_5m([("2026-12-04 15:55", 655.0, 655.5, 654.2, 654.55)])
                p_qqq = PositionManager.abrir_posicion(
                    ticker="QQQ", direccion="LONG", precio_entrada=659.0, cantidad=19.0,
                    sl=658.0, tp=700.0, entrada_ts="2026-12-04T15:55:00-05:00",
                )
                ev_qqq = PositionManager.evaluar_posicion_con_velas(
                    p_qqq, {"QQQ": {"5m": df_qqq}}
                )
                self.assertTrue(ev_qqq["sl_tocado"])
                self.assertEqual(ev_qqq["evento_critico"], "SL_TOCADO")

                # Ignorar toque en esa vela limpia la alerta
                p_qqq_ign = PositionManager.ignorar_toque_nivel(
                    p_qqq["id"], nivel="SL", hasta_ts_iso=ev_qqq["ultima_vela_ts"]
                )
                ev_qqq_ign = PositionManager.evaluar_posicion_con_velas(
                    p_qqq_ign, {"QQQ": {"5m": df_qqq}}
                )
                self.assertFalse(ev_qqq_ign["sl_tocado"])

                # 2) Reparación de sl_inicial legacy inválido -> restaura R real (-0.73R)
                legacy = dict(p_qqq)
                legacy["id"] = "pos_legacy_1"
                legacy["ticker"] = "AAPL"
                legacy["precio_entrada"] = 1000.0
                legacy["cantidad"] = 1.0
                legacy["sl_inicial"] = 24334.0
                legacy["sl"] = 100.0
                legacy["tp"] = 10000.0
                PositionManager.guardar_posiciones([legacy])
                df_aapl = _mk_df_5m([("2026-12-04 15:55", 346.0, 347.0, 345.0, 345.69)])
                ev_leg = PositionManager.evaluar_posicion_con_velas(
                    legacy, {"AAPL": {"5m": df_aapl}}
                )
                self.assertEqual(ev_leg["r_actual"], -0.73)

                # 3) Validación contra precio actual rechaza SL >= precio actual en LONG
                errs_act = PositionManager.validar_niveles_posicion(
                    direccion="LONG",
                    precio_entrada=659.0,
                    sl=658.0,
                    tp=700.0,
                    precio_actual_ref=654.55,
                )
                self.assertTrue(any("precio actual" in e for e in errs_act))

        # 4) UI: ticker inválido en entrada manual bloqueado, BE deshabilitado en pérdida, cierre manual aparece en "Hoy"
        pool = _crear_pool_sintetico_con_rebote_sl()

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
            presets_path = os.path.join(tmp, "presets.json")
            pos_path = os.path.join(tmp, "positions.json")
            with patch.dict(
                os.environ,
                {
                    "TRADING_CONFIG_CSV": csv_path,
                    "TRADING_PRESETS_JSON": presets_path,
                    "TRADING_POSITIONS_JSON": pos_path,
                },
            ), patch.object(ms, "cargar_intradia_cacheado", side_effect=fake_intra), patch.object(
                ms, "cargar_diario_semanal_cacheado", side_effect=fake_diario
            ), patch.object(ms, "_verificar_ticker_en_yf", side_effect=lambda tk: tk in pool):
                # Posición en pérdida (AAPL ~222, entrada 300) -> SL a BE debe estar deshabilitado
                p_loss = PositionManager.abrir_posicion(
                    ticker="AAPL", direccion="LONG", precio_entrada=300.0, cantidad=5.0,
                    sl=150.0, tp=400.0, entrada_ts=pool["AAPL"]["5m"].index[-1].isoformat(),
                )
                at = AppTest.from_file(os.path.join(ROOT_DIR, "ui", "app.py"), default_timeout=25)
                at.run()
                self.assertEqual(len(at.exception), 0)

                # Etiquetas de pestañas estáticas (sin contadores dinámicos)
                self.assertEqual(
                    [t.label for t in at.tabs],
                    [
                        "1️⃣ Radar y Decisión",
                        "2️⃣ Portafolio",
                        "3️⃣ Volumen e Indicadores",
                        "4️⃣ Gráfico y Estructura",
                        "5️⃣ Señales y Calibración",
                        "6️⃣ Posiciones y Diario",
                    ],
                )
                # Seleccionar la posición abierta en Gestionar Posición Abierta
                at.selectbox(key="pos_gestion_sel_id").set_value(p_loss["id"]).run()
                # Botón SL a BE deshabilitado en pérdida
                self.assertTrue(at.button(key=f"btn_be_pos_{p_loss['id']}").disabled)

                # Intentar registrar ticker inventado "IORWEUOUWIR" en entrada manual -> rechazado
                at.radio(key="pos_modo_alta_radio").set_value("Entrada manual (ticker y fecha/hora)").run()
                at.text_input(key="pos_man_ticker").set_value("IORWEUOUWIR").run()
                at.button(key="btn_abrir_pos_manual").click().run()
                self.assertEqual(len(at.exception), 0)
                self.assertEqual(len(PositionManager.cargar_posiciones()), 1)
                self.assertTrue(
                    any("IORWEUOUWIR" in str(e.value) for e in at.error),
                    "Debe rechazar tickers inexistentes en entrada manual.",
                )

                # Cerrar posición manualmente -> salida_ts corresponde a HOY (NY) y aparece en filtro "Hoy"
                at.button(key=f"btn_cerrar_pos_{p_loss['id']}").click().run()
                self.assertEqual(len(at.exception), 0)
                cerradas = PositionManager.cargar_posiciones()
                self.assertEqual(cerradas[0]["estado"], "CERRADA")
                hoy_ny = datetime.now(TZ_NY).date()
                self.assertEqual(
                    PositionManager._normalizar_fecha_ny(cerradas[0]["salida_ts"]),
                    hoy_ny,
                )

    def test_regresiones_video3_fecha_futura_duplicado_exacto_expander_y_cierre_atipico(self):
        from datetime import datetime, timedelta
        from streamlit.testing.v1 import AppTest
        import ui.market_service as ms
        from positions_manager import TZ_NY

        with tempfile.TemporaryDirectory() as tmp:
            pos_path = os.path.join(tmp, "pos_v3.json")
            viernes_ny = datetime(2026, 12, 4, 14, 0, tzinfo=TZ_NY)
            with patch.dict(os.environ, {"TRADING_POSITIONS_JSON": pos_path}), patch.object(
                PositionManager, "ahora_ny", return_value=viernes_ny
            ):
                # 1) Fecha futura rechazada
                with self.assertRaises(ValueError):
                    PositionManager.abrir_posicion(
                        ticker="NVDA", direccion="LONG", precio_entrada=100.0, cantidad=10.0,
                        entrada_ts=(viernes_ny + timedelta(days=3)).isoformat(),
                    )
                with self.assertRaises(ValueError):
                    PositionManager.abrir_posicion(
                        ticker="NVDA", direccion="LONG", precio_entrada=100.0, cantidad=10.0,
                        entrada_ts=(viernes_ny + timedelta(hours=2)).isoformat(),
                    )

                # 2) Duplicado exacto (misma hora/precio/cantidad) rechazado incluso con permitir_duplicado=True
                ts_pasado = (viernes_ny - timedelta(hours=1)).replace(microsecond=0).isoformat()
                PositionManager.abrir_posicion(
                    ticker="NVDA", direccion="LONG", precio_entrada=100.0, cantidad=10.0,
                    entrada_ts=ts_pasado,
                )
                with self.assertRaises(ValueError):
                    PositionManager.abrir_posicion(
                        ticker="NVDA", direccion="LONG", precio_entrada=100.0, cantidad=10.0,
                        entrada_ts=ts_pasado, permitir_duplicado=True,
                    )
                # Pero una segunda entrada distinta (otro precio) SÍ se permite con permitir_duplicado=True
                p2 = PositionManager.abrir_posicion(
                    ticker="NVDA", direccion="LONG", precio_entrada=102.0, cantidad=10.0,
                    entrada_ts=ts_pasado, permitir_duplicado=True,
                )
                self.assertEqual(p2["precio_entrada"], 102.0)

        # 3) UI: expander se mantiene abierto al interactuar + cierre a precio atípico pide confirmación
        pool = _crear_pool_sintetico_con_rebote_sl()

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
            presets_path = os.path.join(tmp, "presets.json")
            pos_path = os.path.join(tmp, "positions.json")
            with patch.dict(
                os.environ,
                {
                    "TRADING_CONFIG_CSV": csv_path,
                    "TRADING_PRESETS_JSON": presets_path,
                    "TRADING_POSITIONS_JSON": pos_path,
                },
            ), patch.object(ms, "cargar_intradia_cacheado", side_effect=fake_intra), patch.object(
                ms, "cargar_diario_semanal_cacheado", side_effect=fake_diario
            ), patch.object(ms, "_verificar_ticker_en_yf", side_effect=lambda tk: tk in pool):
                p_aapl = PositionManager.abrir_posicion(
                    ticker="AAPL", direccion="LONG", precio_entrada=200.0, cantidad=10.0,
                    sl=190.0, tp=250.0, entrada_ts=pool["AAPL"]["5m"].index[-1].isoformat(),
                )
                at = AppTest.from_file(os.path.join(ROOT_DIR, "ui", "app.py"), default_timeout=25)
                at.run()
                self.assertEqual(len(at.exception), 0)

                # Abrir expander y cambiar modo interno -> debe mantenerse abierto (True)
                at.session_state["exp_pos_registrar_nueva"] = True
                at.run()
                at.radio(key="pos_modo_alta_radio").set_value("Entrada manual (ticker y fecha/hora)").run()
                self.assertTrue(at.session_state["exp_pos_registrar_nueva"])

                # Precio de cierre atípico ($10 vs ~$222) deshabilita botón hasta marcar confirmación
                at.selectbox(key="pos_gestion_sel_id").set_value(p_aapl["id"]).run()
                at.number_input(key=f"pos_cerrar_px_{p_aapl['id']}").set_value(10.0).run()
                self.assertTrue(at.button(key=f"btn_cerrar_pos_{p_aapl['id']}").disabled)
                at.checkbox(key=f"pos_cerrar_confirm_atip_{p_aapl['id']}").set_value(True).run()
                self.assertFalse(at.button(key=f"btn_cerrar_pos_{p_aapl['id']}").disabled)

    def test_bloqueo_compras_fines_de_semana(self):
        from datetime import date, datetime
        from streamlit.testing.v1 import AppTest
        import ui.market_service as ms
        from positions_manager import TZ_NY

        sabado_ny = datetime(2026, 12, 5, 15, 0, tzinfo=TZ_NY)
        self.assertTrue(PositionManager.es_fin_de_semana_ny(sabado_ny))
        self.assertEqual(PositionManager.ultimo_dia_habil_ny(sabado_ny.date()), date(2026, 12, 4))
        self.assertEqual(PositionManager.ultimo_dia_habil_ny(date(2026, 12, 6)), date(2026, 12, 4))

        with tempfile.TemporaryDirectory() as tmp:
            pos_path = os.path.join(tmp, "pos_finde.json")
            with patch.dict(os.environ, {"TRADING_POSITIONS_JSON": pos_path}), patch.object(
                PositionManager, "ahora_ny", return_value=sabado_ny
            ):
                # Sábado explícito, domingo anterior o entrada_ts=None en sábado -> rechazados
                with self.assertRaises(ValueError):
                    PositionManager.abrir_posicion(
                        ticker="NVDA", direccion="LONG", precio_entrada=100.0, cantidad=10.0,
                        entrada_ts="2026-12-05T11:00:00-05:00",
                    )
                with self.assertRaises(ValueError):
                    PositionManager.abrir_posicion(
                        ticker="NVDA", direccion="LONG", precio_entrada=100.0, cantidad=10.0,
                        entrada_ts="2026-11-29T11:00:00-05:00",  # domingo
                    )
                with self.assertRaises(ValueError):
                    PositionManager.abrir_posicion(
                        ticker="NVDA", direccion="LONG", precio_entrada=100.0, cantidad=10.0,
                    )
                # Viernes hábil SÍ se permite
                ok_viernes = PositionManager.abrir_posicion(
                    ticker="NVDA", direccion="LONG", precio_entrada=100.0, cantidad=10.0,
                    entrada_ts="2026-12-04T15:30:00-05:00",
                )
                self.assertEqual(ok_viernes["ticker"], "NVDA")

        # UI en sábado: bloquea alta en vivo (Tab 1 y Tab 6 radar), pero Entrada manual arranca en viernes y bloquea sábado previo
        pool = _crear_pool_sintetico_con_rebote_sl()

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
            presets_path = os.path.join(tmp, "presets.json")
            pos_path = os.path.join(tmp, "positions.json")
            with patch.dict(
                os.environ,
                {
                    "TRADING_CONFIG_CSV": csv_path,
                    "TRADING_PRESETS_JSON": presets_path,
                    "TRADING_POSITIONS_JSON": pos_path,
                },
            ), patch.object(ms, "cargar_intradia_cacheado", side_effect=fake_intra), patch.object(
                ms, "cargar_diario_semanal_cacheado", side_effect=fake_diario
            ), patch.object(ms, "_verificar_ticker_en_yf", side_effect=lambda tk: tk in pool), patch.object(
                PositionManager, "ahora_ny", return_value=sabado_ny
            ):
                at = AppTest.from_file(os.path.join(ROOT_DIR, "ui", "app.py"), default_timeout=25)
                at.run()
                self.assertEqual(len(at.exception), 0)

                # Botones de apertura en vivo quedan deshabilitados en fin de semana
                # hasta marcar "Habilitar operación fuera de mercado".
                claves_botones = {b.key for b in at.button}
                for clave_btn in ("btn_tab1_tomar_posicion", "btn_abrir_pos_radar"):
                    if clave_btn in claves_botones:
                        self.assertTrue(at.button(key=clave_btn).disabled, clave_btn)
                self.assertTrue(
                    any(
                        "fin de semana" in str(m.value).lower()
                        for m in list(at.info) + list(at.warning)
                    ),
                    "Debe informar que la bolsa no opera fines de semana.",
                )

                # En Entrada manual, la fecha por defecto es viernes 2026-12-04; un sábado pasado deshabilita el botón
                at.radio(key="pos_modo_alta_radio").set_value("Entrada manual (ticker y fecha/hora)").run()
                self.assertEqual(at.date_input(key="pos_man_fecha").value, date(2026, 12, 4))
                at.text_input(key="pos_man_ticker").set_value("NVDA").run()
                at.date_input(key="pos_man_fecha").set_value(date(2026, 11, 28)).run()  # sábado
                self.assertTrue(at.button(key="btn_abrir_pos_manual").disabled)

                # Cambiar a viernes 2026-12-04 habilita y registra correctamente
                at.date_input(key="pos_man_fecha").set_value(date(2026, 12, 4)).run()
                self.assertFalse(at.button(key="btn_abrir_pos_manual").disabled)
                at.button(key="btn_abrir_pos_manual").click().run()
                self.assertEqual(len(at.exception), 0)
                self.assertEqual(len(PositionManager.cargar_posiciones()), 1)

    def test_regresiones_video4_horario_bolsa_ticker_vacio_y_limpieza_form(self):
        from datetime import date, datetime, time as dt_time
        from streamlit.testing.v1 import AppTest
        import ui.market_service as ms
        from positions_manager import TZ_NY

        viernes_ny = datetime(2026, 12, 4, 15, 0, tzinfo=TZ_NY)
        with tempfile.TemporaryDirectory() as tmp:
            pos_path = os.path.join(tmp, "pos_v4.json")
            with patch.dict(os.environ, {"TRADING_POSITIONS_JSON": pos_path}), patch.object(
                PositionManager, "ahora_ny", return_value=viernes_ny
            ):
                # 01:05 AM NY y 21:30 PM NY rechazados siempre
                with self.assertRaises(ValueError):
                    PositionManager.abrir_posicion(
                        ticker="NVDA", direccion="SHORT", precio_entrada=100.0, cantidad=10.0,
                        entrada_ts="2026-12-04T01:05:00-05:00", horario_extendido=True,
                    )
                with self.assertRaises(ValueError):
                    PositionManager.abrir_posicion(
                        ticker="NVDA", direccion="SHORT", precio_entrada=100.0, cantidad=10.0,
                        entrada_ts="2026-12-04T21:30:00-05:00", horario_extendido=True,
                    )
                # 08:00 AM NY rechazado en sesión regular, permitido con horario_extendido=True
                with self.assertRaises(ValueError):
                    PositionManager.abrir_posicion(
                        ticker="NVDA", direccion="SHORT", precio_entrada=100.0, cantidad=10.0,
                        entrada_ts="2026-12-04T08:00:00-05:00", horario_extendido=False,
                    )
                ok_ext = PositionManager.abrir_posicion(
                    ticker="NVDA", direccion="SHORT", precio_entrada=100.0, cantidad=10.0,
                    entrada_ts="2026-12-04T08:00:00-05:00", horario_extendido=True,
                )
                self.assertEqual(ok_ext["ticker"], "NVDA")

        # UI: botón deshabilitado con ticker vacío o espacios, hora 01:05 deshabilita botón, y registro limpia formulario
        pool = _crear_pool_sintetico_con_rebote_sl()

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
            presets_path = os.path.join(tmp, "presets.json")
            pos_path = os.path.join(tmp, "positions.json")
            with patch.dict(
                os.environ,
                {
                    "TRADING_CONFIG_CSV": csv_path,
                    "TRADING_PRESETS_JSON": presets_path,
                    "TRADING_POSITIONS_JSON": pos_path,
                },
            ), patch.object(ms, "cargar_intradia_cacheado", side_effect=fake_intra), patch.object(
                ms, "cargar_diario_semanal_cacheado", side_effect=fake_diario
            ), patch.object(ms, "_verificar_ticker_en_yf", side_effect=lambda tk: tk in pool), patch.object(
                PositionManager, "ahora_ny", return_value=viernes_ny
            ):
                at = AppTest.from_file(os.path.join(ROOT_DIR, "ui", "app.py"), default_timeout=25)
                at.run()
                self.assertEqual(len(at.exception), 0)

                at.radio(key="pos_modo_alta_radio").set_value("Entrada manual (ticker y fecha/hora)").run()
                # Ticker vacío -> botón deshabilitado
                self.assertTrue(at.button(key="btn_abrir_pos_manual").disabled)
                # Solo espacios -> botón deshabilitado y error visible
                at.text_input(key="pos_man_ticker").set_value("   ").run()
                self.assertTrue(at.button(key="btn_abrir_pos_manual").disabled)

                # Ticker válido pero hora 01:05 NY -> botón deshabilitado y error horario visible
                at.text_input(key="pos_man_ticker").set_value("NVDA").run()
                at.time_input(key="pos_man_hora").set_value(dt_time(1, 5)).run()
                self.assertTrue(at.button(key="btn_abrir_pos_manual").disabled)
                self.assertTrue(
                    any("01:05" in str(e.value) for e in list(at.error) + list(at.warning)),
                    "Debe rechazar hora 01:05 NY fuera de horario de bolsa.",
                )

                # Hora válida 14:30 NY -> habilita, registra y limpia el formulario
                at.time_input(key="pos_man_hora").set_value(dt_time(14, 30)).run()
                self.assertFalse(at.button(key="btn_abrir_pos_manual").disabled)
                at.button(key="btn_abrir_pos_manual").click().run()
                self.assertEqual(len(at.exception), 0)
                self.assertEqual(len(PositionManager.cargar_posiciones()), 1)
                self.assertEqual(at.session_state["pos_man_ticker"], "")
                self.assertEqual(at.session_state["pos_man_px"], 100.0)
                self.assertEqual(at.session_state["pos_man_qty"], 10.0)
                self.assertTrue(at.session_state["exp_pos_registrar_nueva"])

    def test_regresiones_video5_extremo_vela_listo_be_selector_y_reset_manual(self):
        from datetime import datetime
        from streamlit.testing.v1 import AppTest
        import ui.market_service as ms
        from positions_manager import TZ_NY

        viernes_ny = datetime(2026, 12, 4, 15, 0, tzinfo=TZ_NY)
        with tempfile.TemporaryDirectory() as tmp:
            pos_path = os.path.join(tmp, "pos_v5.json")
            with patch.dict(os.environ, {"TRADING_POSITIONS_JSON": pos_path}), patch.object(
                PositionManager, "ahora_ny", return_value=viernes_ny
            ):
                # 1) sl_extremo_vela (primera vela que cruza) vs sl_extremo (mínimo global posterior)
                df_sl = _mk_df_5m([
                    ("2026-12-03 10:00", 140.0, 141.0, 139.5, 140.0),
                    ("2026-12-03 10:05", 138.4, 138.7, 137.78, 138.70),  # primer toque SL=138
                    ("2026-12-03 10:10", 137.0, 137.5, 124.50, 125.00),  # mínimo posterior más bajo
                    ("2026-12-03 10:15", 135.0, 139.0, 134.5, 138.63),   # rebote actual
                ])
                pos_sl = PositionManager.abrir_posicion(
                    ticker="NVDA",
                    direccion="LONG",
                    precio_entrada=140.0,
                    cantidad=10.4,
                    sl=138.0,
                    tp=180.0,
                    entrada_ts="2026-12-03T10:00:00-05:00",
                )
                ev_sl = PositionManager.evaluar_posicion_con_velas(pos_sl, {"NVDA": {"5m": df_sl}})
                self.assertEqual(ev_sl["evento_critico"], "SL_TOCADO")
                self.assertIn("10:05", ev_sl["sl_tocado_etq"])
                self.assertAlmostEqual(ev_sl["sl_extremo_vela"], 137.78, places=2)
                self.assertAlmostEqual(ev_sl["sl_extremo"], 124.50, places=2)
                self.assertFalse(ev_sl["listo_breakeven"])

                # 2) MFE >= +1R histórico pero precio actual en pérdida -> NO debe marcar listo_breakeven
                df_mfe_rojo = _mk_df_5m([
                    ("2026-12-03 10:00", 140.0, 141.0, 139.5, 140.0),
                    ("2026-12-03 10:05", 145.0, 171.5, 144.0, 168.0),   # MFE = +1.57R (con SL=120)
                    ("2026-12-03 10:10", 150.0, 151.0, 136.0, 138.63),  # ahora en pérdida (-$1.37)
                ])
                pos_mfe = PositionManager.abrir_posicion(
                    ticker="NVDA",
                    direccion="LONG",
                    precio_entrada=140.0,
                    cantidad=10.0,
                    sl=120.0,
                    tp=180.0,
                    entrada_ts="2026-12-03T10:00:00-05:00",
                )
                ev_rojo = PositionManager.evaluar_posicion_con_velas(pos_mfe, {"NVDA": {"5m": df_mfe_rojo}})
                self.assertTrue(ev_rojo["alcanzo_1r"])
                self.assertFalse(ev_rojo["listo_breakeven"])
                self.assertEqual(ev_rojo["evento_critico"], "OK")

                # Si vuelve a estar en ganancia tras haber tocado +1R -> sí marca listo_breakeven
                df_mfe_verde = _mk_df_5m([
                    ("2026-12-03 10:00", 140.0, 141.0, 139.5, 140.0),
                    ("2026-12-03 10:05", 145.0, 171.5, 144.0, 168.0),
                    ("2026-12-03 10:10", 160.0, 161.0, 141.0, 145.0),
                ])
                ev_verde = PositionManager.evaluar_posicion_con_velas(pos_mfe, {"NVDA": {"5m": df_mfe_verde}})
                self.assertTrue(ev_verde["listo_breakeven"])
                self.assertEqual(ev_verde["evento_critico"], "LISTO_BREAKEVEN")

                # 3) ntfy separa extremo de vela vs extremo posterior
                hist_pos = os.path.join(tmp, "ntfy_v5.json")
                notif = NtfyNotifier(tema="t_v5", alertar_posiciones=True, ruta_historial_posiciones=hist_pos)
                with patch.object(notif, "enviar", return_value=True) as mock_env:
                    n_env = notif.procesar_posiciones_abiertas([ev_sl], marco="5m", estado_key="k_ntfy_v5")
                    self.assertEqual(n_env, 1)
                    msg_env = mock_env.call_args.kwargs["mensaje"]
                    self.assertIn("137.78", msg_env)
                    self.assertIn("124.50", msg_env)

        # 4) UI: selector distingue SL/TP entre 2 entradas similares y alerta muestra mínimo vela + mínimo posterior
        pool = _crear_pool_sintetico_con_rebote_sl()
        df5_nvda = pool["NVDA"]["5m"].copy()
        ts_ent = df5_nvda.index[-6].isoformat()
        # Hacer que la vela -3 sea el primer toque (118.40) y la vela -2 baje aún más (116.20) antes de rebotar en -1 (121.50)
        df5_nvda.iloc[-2, df5_nvda.columns.get_loc("Low")] = 116.20
        pool["NVDA"]["5m"] = df5_nvda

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
            presets_path = os.path.join(tmp, "presets.json")
            pos_path = os.path.join(tmp, "positions.json")
            with patch.dict(
                os.environ,
                {
                    "TRADING_CONFIG_CSV": csv_path,
                    "TRADING_PRESETS_JSON": presets_path,
                    "TRADING_POSITIONS_JSON": pos_path,
                },
            ), patch.object(ms, "cargar_intradia_cacheado", side_effect=fake_intra), patch.object(
                ms, "cargar_diario_semanal_cacheado", side_effect=fake_diario
            ), patch.object(
                PositionManager, "ahora_ny", return_value=viernes_ny
            ):
                PositionManager.abrir_posicion(
                    ticker="NVDA", direccion="LONG", precio_entrada=120.0, cantidad=10.0,
                    sl=None, tp=125.0, entrada_ts=ts_ent,
                )
                PositionManager.abrir_posicion(
                    ticker="NVDA", direccion="LONG", precio_entrada=120.0, cantidad=10.0,
                    sl=119.0, tp=125.0, entrada_ts=ts_ent, permitir_duplicado=True,
                )

                at = AppTest.from_file(os.path.join(ROOT_DIR, "ui", "app.py"), default_timeout=25)
                at.run()
                self.assertEqual(len(at.exception), 0)

                # Alerta debe distinguir mínimo vela ($118.40) y mínimo posterior ($116.20)
                textos_err = [str(e.value) for e in at.error]
                self.assertTrue(
                    any("118.40" in t and "116.20" in t and "posterior" in t for t in textos_err),
                    f"La alerta SL debe distinguir mínimo vela y mínimo posterior. Recibido: {textos_err}",
                )

                # Selector de gestión incluye opción "ninguna" por defecto + 2 etiquetas distintas con SL
                sb_sel = at.selectbox(key="pos_gestion_sel_id")
                self.assertEqual(sb_sel.value, "")
                etiquetas_visibles = list(sb_sel.options)
                self.assertEqual(len(etiquetas_visibles), 3)
                self.assertEqual(len(set(etiquetas_visibles)), 3)
                self.assertIn("Ninguna", etiquetas_visibles[0])
                self.assertTrue(any("SL -" in etq for etq in etiquetas_visibles))
                self.assertTrue(any("SL $119.00" in etq for etq in etiquetas_visibles))
                self.assertFalse(any(str(b.key).startswith("btn_cerrar_pos_") for b in at.button))

    def test_condiciones_cierre_motor_warren_logica_o_y_direccion_y_auto_cierre(self):
        from datetime import datetime
        from positions_manager import TZ_NY, resumir_condiciones_cierre

        viernes_ny = datetime(2026, 12, 4, 15, 0, tzinfo=TZ_NY)
        with tempfile.TemporaryDirectory() as tmp:
            pos_path = os.path.join(tmp, "pos_cond.json")
            with patch.dict(os.environ, {"TRADING_POSITIONS_JSON": pos_path}), patch.object(
                PositionManager, "ahora_ny", return_value=viernes_ny
            ):
                # 1) Validación: activa=True sin ninguna condición marcada debe fallar
                with self.assertRaises(ValueError):
                    PositionManager.abrir_posicion(
                        ticker="NVDA",
                        direccion="LONG",
                        precio_entrada=100.0,
                        cantidad=10.0,
                        entrada_ts="2026-12-03T10:00:00-05:00",
                        condiciones_cierre={
                            "activa": True,
                            "en_desacelerando": False,
                            "en_neutral": False,
                            "en_senal_contraria": False,
                            "en_quiebre_brusco": False,
                            "usar_confluencia_min": False,
                            "usar_impulso_min": False,
                        },
                    )

                # 2) LONG: lógica O vs lógica Y sobre Desacelerando, Neutral, Contraria, Quiebre, Score e Impulso
                cond_o = {
                    "activa": True,
                    "accion": "confirmar",
                    "logica": "O",
                    "en_desacelerando": True,
                    "en_neutral": True,
                    "en_senal_contraria": True,
                    "en_quiebre_brusco": True,
                    "usar_confluencia_min": True,
                    "confluencia_min": 4.0,
                    "usar_impulso_min": True,
                    "impulso_min": 40.0,
                }
                self.assertIn("Desac.", resumir_condiciones_cierre(cond_o))
                self.assertIn("Score<4.0", resumir_condiciones_cierre(cond_o))
                self.assertIn("Imp<40%", resumir_condiciones_cierre(cond_o))

                # Tendencia fuerte: no dispara
                r_ok = PositionManager.evaluar_condiciones_cierre_motor(
                    direccion="LONG",
                    precio_entrada=100.0,
                    condiciones_cierre=cond_o,
                    veredicto_motor="COMPRA",
                    confluencia_motor=6.5,
                    impulso_pct_motor=75.0,
                    quiebre_brusco=False,
                    precio_actual=102.0,
                )
                self.assertFalse(r_ok["cumplida"])

                # Desacelerando + Score < 4.0 + Impulso < 40% -> dispara los 3 motivos
                r_desac = PositionManager.evaluar_condiciones_cierre_motor(
                    direccion="LONG",
                    precio_entrada=100.0,
                    condiciones_cierre=cond_o,
                    veredicto_motor="COMPRA DESACELERANDO",
                    confluencia_motor=3.2,
                    impulso_pct_motor=30.0,
                    quiebre_brusco=False,
                    precio_actual=101.0,
                )
                self.assertTrue(r_desac["cumplida"])
                self.assertEqual(len(r_desac["motivos_cumplidos"]), 3)

                # Quiebre brusco direccional: si venía de VENTA en un LONG -> NO dispara
                cond_quiebre = {
                    "activa": True,
                    "logica": "O",
                    "en_senal_contraria": False,
                    "en_quiebre_brusco": True,
                }
                r_q_op = PositionManager.evaluar_condiciones_cierre_motor(
                    direccion="LONG",
                    precio_entrada=100.0,
                    condiciones_cierre=cond_quiebre,
                    veredicto_motor="ESPERAR / NEUTRAL",
                    quiebre_brusco=True,
                    estado_previo_motor="VENTA",
                    precio_actual=101.0,
                )
                self.assertFalse(r_q_op["cumplida"])
                r_q_mi = PositionManager.evaluar_condiciones_cierre_motor(
                    direccion="LONG",
                    precio_entrada=100.0,
                    condiciones_cierre=cond_quiebre,
                    veredicto_motor="ESPERAR / NEUTRAL",
                    quiebre_brusco=True,
                    estado_previo_motor="COMPRA",
                    precio_actual=101.0,
                )
                self.assertTrue(r_q_mi["cumplida"])

                # Lógica Y + SHORT (Score_Total negativo a favor): exige TODAS las condiciones a la vez
                cond_y_short = {
                    "activa": True,
                    "accion": "confirmar",
                    "logica": "Y",
                    "en_desacelerando": True,
                    "en_senal_contraria": False,
                    "usar_confluencia_min": True,
                    "confluencia_min": 4.0,
                    "solo_en_ganancia": True,
                }
                # SHORT con Score=-5.0 (confluencia a favor=+5.0 >= 4.0) aunque esté desacelerando -> NO cumple Y
                r_y_no = PositionManager.evaluar_condiciones_cierre_motor(
                    direccion="SHORT",
                    precio_entrada=100.0,
                    condiciones_cierre=cond_y_short,
                    veredicto_motor="VENTA DESACELERANDO",
                    confluencia_motor=-5.0,
                    precio_actual=98.0,
                )
                self.assertFalse(r_y_no["cumplida"])
                # SHORT con Score=-3.0 (+3.0 < 4.0) + VENTA DESACELERANDO pero en pérdida ($101 > $100) -> bloqueado por solo_en_ganancia
                r_y_perd = PositionManager.evaluar_condiciones_cierre_motor(
                    direccion="SHORT",
                    precio_entrada=100.0,
                    condiciones_cierre=cond_y_short,
                    veredicto_motor="VENTA DESACELERANDO",
                    confluencia_motor=-3.0,
                    precio_actual=101.0,
                )
                self.assertFalse(r_y_perd["cumplida"])
                # SHORT con Score=-3.0 + VENTA DESACELERANDO + en ganancia ($97 < $100) -> CUMPLE Y
                r_y_si = PositionManager.evaluar_condiciones_cierre_motor(
                    direccion="SHORT",
                    precio_entrada=100.0,
                    condiciones_cierre=cond_y_short,
                    veredicto_motor="VENTA DESACELERANDO",
                    confluencia_motor=-3.0,
                    precio_actual=97.0,
                )
                self.assertTrue(r_y_si["cumplida"])
                self.assertEqual(len(r_y_si["motivos_cumplidos"]), 2)

                # 3) Evaluación con marco seleccionable independiente (posición en 5m, condición evaluada en 1h)
                df_5m = _mk_df_5m([
                    ("2026-12-03 10:00", 100.0, 100.5, 99.5, 100.0),
                    ("2026-12-03 10:05", 100.2, 102.0, 100.0, 101.5),
                ])
                pos_conf = PositionManager.abrir_posicion(
                    ticker="NVDA",
                    direccion="LONG",
                    precio_entrada=100.0,
                    cantidad=10.0,
                    sl=95.0,
                    tp=110.0,
                    marco="5m",
                    entrada_ts="2026-12-03T10:00:00-05:00",
                    condiciones_cierre={
                        "activa": True,
                        "marco_eval": "1h",
                        "logica": "O",
                        "en_senal_contraria": True,
                        "usar_confluencia_min": True,
                        "confluencia_min": 4.0,
                    },
                )
                # En 5m está COMPRA fuerte, pero en 1h (el marco elegido) está VENTA -> debe disparar usando 1h
                motor_map = {
                    ("NVDA", "5m"): {
                        "Ticker": "NVDA",
                        "Veredicto": "COMPRA",
                        "Score_Total": 8.0,
                        "Impulso": "Acelerando",
                        "Impulso_%": 90.0,
                        "Quiebre_Brusco": False,
                    },
                    ("NVDA", "1h"): {
                        "Ticker": "NVDA",
                        "Veredicto": "VENTA",
                        "Score_Total": -5.5,
                        "Impulso": "25% · Frenando",
                        "Impulso_%": 25.0,
                        "Quiebre_Brusco": False,
                    },
                }
                ev_c = PositionManager.evaluar_posicion_con_velas(
                    pos_conf, {"NVDA": {"5m": df_5m}}, motor_por_tk_marco=motor_map
                )
                self.assertEqual(ev_c["evento_critico"], "CONDICION_CIERRE")
                self.assertEqual(ev_c["condicion_marco"], "1h")
                self.assertIn("1h ·", ev_c["condicion_resumen"])
                self.assertEqual(ev_c["condicion_accion"], "confirmar")
                self.assertTrue(ev_c["condicion_cumplida"])

                # Ignorar condición en la vela actual (10:05) -> deja de alertar hasta que llegue vela 10:10
                pos_ign = PositionManager.ignorar_condicion_cierre(
                    pos_conf["id"], hasta_ts_iso=ev_c["ultima_vela_ts"]
                )
                ev_ign = PositionManager.evaluar_posicion_con_velas(
                    pos_ign, {"NVDA": {"5m": df_5m}}, motor_por_tk_marco=motor_map
                )
                self.assertEqual(ev_ign["evento_critico"], "OK")
                self.assertFalse(ev_ign["condicion_cumplida"])

                df_5m_sig = _mk_df_5m([
                    ("2026-12-03 10:00", 100.0, 100.5, 99.5, 100.0),
                    ("2026-12-03 10:05", 100.2, 102.0, 100.0, 101.5),
                    ("2026-12-03 10:10", 101.4, 101.6, 100.8, 101.0),
                ])
                ev_sig = PositionManager.evaluar_posicion_con_velas(
                    pos_ign, {"NVDA": {"5m": df_5m_sig}}, motor_por_tk_marco=motor_map
                )
                self.assertEqual(ev_sig["evento_critico"], "CONDICION_CIERRE")

                # ntfy deduplicado para alerta CONDICION_CIERRE mencionando el marco evaluado (1h)
                hist_cond = os.path.join(tmp, "ntfy_cond.json")
                notif = NtfyNotifier(tema="t_cond", alertar_posiciones=True, ruta_historial_posiciones=hist_cond)
                with patch.object(notif, "enviar", return_value=True) as mock_env:
                    self.assertEqual(
                        notif.procesar_posiciones_abiertas([ev_sig], marco="5m", estado_key="k_c1"), 1
                    )
                    self.assertIn("1h", mock_env.call_args.kwargs["mensaje"])
                    self.assertEqual(
                        notif.procesar_posiciones_abiertas([ev_sig], marco="5m", estado_key="k_c1"), 0
                    )
                    self.assertEqual(mock_env.call_count, 1)

    def test_flujo_ui_condiciones_cierre_marco_seleccionable_y_confirmacion(self):
        from datetime import datetime
        from streamlit.testing.v1 import AppTest
        import ui.market_service as ms
        from positions_manager import TZ_NY

        viernes_ny = datetime(2026, 12, 4, 15, 0, tzinfo=TZ_NY)
        pool = _crear_pool_sintetico_con_rebote_sl()
        ts_ent = pool["AAPL"]["5m"].index[-6].isoformat()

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

        def fake_motor_pos(**kw):
            return {
                ("AAPL", "5m"): {
                    "Ticker": "AAPL",
                    "Veredicto": "COMPRA",
                    "Score_Total": 7.5,
                    "Impulso": "Acelerando",
                    "Impulso_%": 90.0,
                    "Quiebre_Brusco": False,
                    "Estado_Previo": "COMPRA",
                },
                ("AAPL", "15m"): {
                    "Ticker": "AAPL",
                    "Veredicto": "COMPRA",
                    "Score_Total": 7.0,
                    "Impulso": "Acelerando",
                    "Impulso_%": 85.0,
                    "Quiebre_Brusco": False,
                    "Estado_Previo": "COMPRA",
                },
                ("AAPL", "1h"): {
                    "Ticker": "AAPL",
                    "Veredicto": "COMPRA DESACELERANDO",
                    "Score_Total": 2.5,
                    "Impulso": "30% · Frenando",
                    "Impulso_%": 30.0,
                    "Quiebre_Brusco": False,
                    "Estado_Previo": "COMPRA",
                },
            }

        with tempfile.TemporaryDirectory() as tmp:
            csv_path = os.path.join(tmp, "cfg.csv")
            presets_path = os.path.join(tmp, "presets.json")
            pos_path = os.path.join(tmp, "positions.json")
            with patch.dict(
                os.environ,
                {
                    "TRADING_CONFIG_CSV": csv_path,
                    "TRADING_PRESETS_JSON": presets_path,
                    "TRADING_POSITIONS_JSON": pos_path,
                },
            ), patch.object(ms, "cargar_intradia_cacheado", side_effect=fake_intra), patch.object(
                ms, "cargar_diario_semanal_cacheado", side_effect=fake_diario
            ), patch.object(
                ms.MarketDataService, "evaluar_motor_para_posiciones", side_effect=fake_motor_pos
            ), patch.object(
                PositionManager, "ahora_ny", return_value=viernes_ny
            ):
                # Abrir AAPL en 5m con condición inicialmente evaluada en 15m (donde está COMPRA -> NO dispara)
                pos_aapl = PositionManager.abrir_posicion(
                    ticker="AAPL",
                    direccion="LONG",
                    precio_entrada=220.0,
                    cantidad=5.0,
                    sl=200.0,
                    tp=250.0,
                    marco="5m",
                    entrada_ts=ts_ent,
                    condiciones_cierre={
                        "activa": True,
                        "marco_eval": "15m",
                        "logica": "O",
                        "en_desacelerando": True,
                        "en_senal_contraria": False,
                        "usar_confluencia_min": True,
                        "confluencia_min": 4.0,
                    },
                )

                at = AppTest.from_file(os.path.join(ROOT_DIR, "ui", "app.py"), default_timeout=25)
                at.run()
                self.assertEqual(len(at.exception), 0)

                # En 15m está en COMPRA -> sigue abierta sin alerta de cierre
                self.assertFalse(
                    any(b.key == f"pos_alert_confirm_{pos_aapl['id']}" for b in at.button),
                    "En 15m (COMPRA) no debe dispararse la condición de salida.",
                )

                # Cambiar el marco temporal a evaluar de 15m -> 1h (donde está DESACELERANDO + Score 2.5 < 4.0)
                at.selectbox(key="pos_gestion_sel_id").set_value(pos_aapl["id"]).run()
                at.selectbox(key=f"pos_edit_cond_{pos_aapl['id']}_marco").set_value("1h").run()
                at.button(key=f"btn_upd_pos_{pos_aapl['id']}").click().run()
                self.assertEqual(len(at.exception), 0)

                # Debe permanecer ABIERTA esperando confirmación (nunca cierra sin confirmar) y mostrar alerta 1h
                pos_mid = {p["id"]: p for p in PositionManager.cargar_posiciones()}
                self.assertEqual(pos_mid[pos_aapl["id"]]["estado"], "ABIERTA")
                self.assertEqual(pos_mid[pos_aapl["id"]]["condiciones_cierre"]["marco_eval"], "1h")
                self.assertTrue(
                    any("cumplió tu condición de salida en **1h**" in str(w.value) for w in at.warning),
                    "Debe mostrar el banner de cierre por condición en el marco 1h seleccionado.",
                )

                # Ignorar vela actual limpia la alerta; cambiar Impulso % < 40% re-evalúa y permite confirmar cierre
                at.button(key=f"pos_alert_ignore_{pos_aapl['id']}").click().run()
                self.assertFalse(
                    any(b.key == f"pos_alert_confirm_{pos_aapl['id']}" for b in at.button)
                )
                at.checkbox(key=f"pos_edit_cond_{pos_aapl['id']}_use_imp").set_value(True).run()
                at.button(key=f"btn_upd_pos_{pos_aapl['id']}").click().run()
                self.assertTrue(
                    any(b.key == f"pos_alert_confirm_{pos_aapl['id']}" for b in at.button)
                )
                at.button(key=f"pos_alert_confirm_{pos_aapl['id']}").click().run()
                self.assertEqual(len(at.exception), 0)
                pos_fin = {p["id"]: p for p in PositionManager.cargar_posiciones()}
                self.assertEqual(pos_fin[pos_aapl["id"]]["estado"], "CERRADA")
                self.assertEqual(pos_fin[pos_aapl["id"]]["motivo_cierre"], "Condición")
                self.assertIn("1h", pos_fin[pos_aapl["id"]]["nota"])

    def test_ntfy_no_bloquea_ui_cuando_servidor_caido_y_activa_circuit_breaker(self):
        import time
        import requests

        NtfyNotifier.reiniciar_estado_red()
        self.addCleanup(NtfyNotifier.reiniciar_estado_red)
        self._ntfy_patcher.stop()

        llamadas = {"n": 0}

        def fake_post_lento(*args, **kwargs):
            llamadas["n"] += 1
            time.sleep(0.25)
            raise requests.exceptions.ConnectTimeout("ntfy caído simulado")

        with tempfile.TemporaryDirectory() as tmp:
            hist_pos = os.path.join(tmp, "ntfy_cb.json")
            # 1) Modo asíncrono (el que usa la app en vivo): retorna casi al instante aunque requests.post bloquee
            notif_async = NtfyNotifier(
                tema="tema_cb",
                base_url="https://ntfy-test-cb.local",
                alertar_posiciones=True,
                modo_async=True,
                ruta_historial_posiciones=hist_pos,
            )
            ev_fake = {
                "id": "pos_cb",
                "ticker": "NVDA",
                "direccion": "LONG",
                "precio_entrada": 140.0,
                "precio_actual": 138.63,
                "sl": 138.0,
                "sl_extremo_vela": 137.78,
                "sl_extremo": 124.50,
                "sl_tocado_ts": "2026-11-20T10:25:00-05:00",
                "sl_tocado_etq": "2026-11-20 10:25 NY",
                "reboto_tras_sl": True,
                "evento_critico": "SL_TOCADO",
                "ultima_vela_ts": "2026-12-04T15:55:00-05:00",
            }
            with patch("ui.notifications_ntfy.requests.post", side_effect=fake_post_lento):
                t0 = time.perf_counter()
                notif_async.procesar_posiciones_abiertas([ev_fake], marco="5m", estado_key="k_cb_async")
                dt_async = time.perf_counter() - t0
                self.assertLess(dt_async, 0.12, f"modo_async no debe bloquear la UI ({dt_async:.3f}s)")

                # 2) Circuit breaker en modo síncrono: tras 1 fallo de red, llamadas siguientes cortan en <0.05s
                time.sleep(0.32)  # esperar a que termine el hilo de fondo y active el cooldown
                n_prev = llamadas["n"]
                notif_sync = NtfyNotifier(
                    tema="tema_cb",
                    base_url="https://ntfy-test-cb.local",
                    alertar_posiciones=True,
                    modo_async=False,
                    ruta_historial_posiciones=hist_pos,
                )
                t1 = time.perf_counter()
                ok_cb = notif_sync.enviar("hola", titulo="test")
                dt_cb = time.perf_counter() - t1
                self.assertFalse(ok_cb)
                self.assertLess(dt_cb, 0.05)
                self.assertEqual(llamadas["n"], n_prev, "Circuit breaker debe evitar reintentos durante el cooldown.")

    def test_validacion_combinaciones_imposibles_y_redundantes_en_logica_y_y_o(self):
        from datetime import datetime
        from streamlit.testing.v1 import AppTest
        import ui.market_service as ms
        from positions_manager import TZ_NY

        # 1) Combinaciones imposibles bajo lógica Y -> bloqueadas con error
        casos_imposibles_y = [
            {"activa": True, "logica": "Y", "en_desacelerando": True, "en_neutral": True, "en_senal_contraria": False},
            {"activa": True, "logica": "Y", "en_desacelerando": True, "en_senal_contraria": True},
            {"activa": True, "logica": "Y", "en_neutral": True, "en_senal_contraria": True},
            {"activa": True, "logica": "Y", "en_quiebre_brusco": True, "en_desacelerando": True, "en_senal_contraria": False},
            {"activa": True, "logica": "Y", "en_quiebre_brusco": True, "en_senal_contraria": True},
        ]
        for cond_bad in casos_imposibles_y:
            errs = PositionManager.validar_condiciones_cierre(cond_bad)
            self.assertTrue(errs, f"Debe bloquear combinación imposible en Y: {cond_bad}")

        # 2) Impulso < 0% imposible tanto en O como en Y
        for log_i in ("O", "Y"):
            errs_imp = PositionManager.validar_condiciones_cierre(
                {"activa": True, "logica": log_i, "en_senal_contraria": False, "usar_impulso_min": True, "impulso_min": 0.0}
            )
            self.assertTrue(errs_imp, f"Impulso < 0% debe bloquearse en lógica {log_i}")

        # 3) Combinaciones válidas en Y (incluyendo la de la captura: DESACELERANDO + Confluencia < 5.0)
        for cond_ok in (
            {"activa": True, "logica": "Y", "en_desacelerando": True, "en_senal_contraria": False, "usar_confluencia_min": True, "confluencia_min": 5.0},
            {"activa": True, "logica": "Y", "en_desacelerando": True, "en_senal_contraria": False, "usar_impulso_min": True, "impulso_min": 40.0},
            {"activa": True, "logica": "Y", "en_quiebre_brusco": True, "en_senal_contraria": False, "usar_confluencia_min": True, "confluencia_min": 2.0},
        ):
            self.assertEqual(PositionManager.validar_condiciones_cierre(cond_ok), [])

        # 4) Redundancias informativas (no bloqueantes) en O y en Y
        for log_i in ("O", "Y"):
            cond_q_neu = {"activa": True, "logica": log_i, "en_quiebre_brusco": True, "en_neutral": True, "en_senal_contraria": False}
            self.assertEqual(PositionManager.validar_condiciones_cierre(cond_q_neu), [])
            self.assertTrue(PositionManager.advertencias_condiciones_cierre(cond_q_neu))

            cond_imp_neu = {"activa": True, "logica": log_i, "en_neutral": True, "en_senal_contraria": False, "usar_impulso_min": True, "impulso_min": 40.0}
            self.assertEqual(PositionManager.validar_condiciones_cierre(cond_imp_neu), [])
            self.assertTrue(PositionManager.advertencias_condiciones_cierre(cond_imp_neu))

        # 5) UI AppTest: elegir Y + DESACELERANDO + NEUTRAL muestra error y deshabilita botón; cambiar a O lo habilita
        viernes_ny = datetime(2026, 12, 4, 15, 0, tzinfo=TZ_NY)
        pool = _crear_pool_sintetico_con_rebote_sl()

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
            with patch.dict(
                os.environ,
                {
                    "TRADING_CONFIG_CSV": os.path.join(tmp, "cfg.csv"),
                    "TRADING_PRESETS_JSON": os.path.join(tmp, "presets.json"),
                    "TRADING_POSITIONS_JSON": os.path.join(tmp, "positions.json"),
                },
            ), patch.object(ms, "cargar_intradia_cacheado", side_effect=fake_intra), patch.object(
                ms, "cargar_diario_semanal_cacheado", side_effect=fake_diario
            ), patch.object(
                PositionManager, "ahora_ny", return_value=viernes_ny
            ):
                at = AppTest.from_file(os.path.join(ROOT_DIR, "ui", "app.py"), default_timeout=25)
                at.run()
                at.radio(key="pos_modo_alta_radio").set_value("Entrada manual (ticker y fecha/hora)").run()
                at.text_input(key="pos_man_ticker").set_value("NVDA").run()
                at.checkbox(key="pos_man_cond_activa").set_value(True).run()
                at.selectbox(key="pos_man_cond_logica").set_value("Y (todas a la vez)").run()
                at.checkbox(key="pos_man_cond_desac").set_value(True).run()
                at.checkbox(key="pos_man_cond_neutral").set_value(True).run()
                self.assertTrue(at.button(key="btn_abrir_pos_manual").disabled)
                self.assertTrue(
                    any("excluyentes entre sí" in str(e.value) for e in at.error),
                    "Debe explicar por qué DESACELERANDO + NEUTRAL en Y es imposible.",
                )

                # Cambiar a O -> desaparece el error y se habilita el botón
                at.selectbox(key="pos_man_cond_logica").set_value("O (la primera que se cumpla)").run()
                self.assertFalse(at.button(key="btn_abrir_pos_manual").disabled)

    def test_gestion_riesgo_capital_disponible_exposicion_maxima_y_guion_neutro(self):
        from datetime import datetime
        from streamlit.testing.v1 import AppTest
        import ui.market_service as ms
        from ui.tab_posiciones_view import TabPosicionesView
        from positions_manager import TZ_NY

        # 1) Micro-bug visual: "-" en columna R no debe estilizarse en rojo
        self.assertEqual(TabPosicionesView._estilo_pnl_col("-"), "")
        self.assertIn("#ef5350", TabPosicionesView._estilo_pnl_col("-0.34R"))
        self.assertIn("#4caf50", TabPosicionesView._estilo_pnl_col("+1.00R"))

        # 2) Cálculo de capital disponible y validaciones de exposición / capital / riesgo / fraccionadas
        pos_ab = [
            {
                "id": "p_nvda",
                "ticker": "NVDA",
                "direccion": "LONG",
                "estado": "ABIERTA",
                "precio_entrada": 138.63,
                "cantidad": 1000.0,
            }
        ]
        cap_info = PositionManager.calcular_capital_disponible(pos_ab, capital_cuenta=215000.0)
        self.assertAlmostEqual(cap_info["capital_invertido"], 138630.0, places=2)
        self.assertAlmostEqual(cap_info["capital_disponible"], 76370.0, places=2)
        self.assertAlmostEqual(cap_info["pct_disponible"], 35.5, places=1)

        # Caso de la captura: 1000 @ $138.63 = $138,630 > tope 50% ($107,500) -> bloquea
        errs_exp, _ = PositionManager.validar_riesgo_y_capital_posicion(
            direccion="LONG",
            precio_entrada=138.63,
            cantidad=1000.0,
            sl=None,
            posiciones_abiertas=[],
            gestion_riesgo_activa=True,
            capital_cuenta=215000.0,
            riesgo_pct=0.01,
            exposicion_max_pct=50.0,
            permitir_fraccionadas=True,
        )
        self.assertTrue(any("Exposición Máx." in e and "775.44" in e for e in errs_exp))

        # Capital disponible insuficiente: con $138,630 invertidos ($76,370 libres), nueva op de $90,000 (< $107,500) bloquea por capital
        errs_cap, _ = PositionManager.validar_riesgo_y_capital_posicion(
            direccion="LONG",
            precio_entrada=100.0,
            cantidad=900.0,
            sl=None,
            posiciones_abiertas=pos_ab,
            gestion_riesgo_activa=True,
            capital_cuenta=215000.0,
            riesgo_pct=0.01,
            exposicion_max_pct=50.0,
            permitir_fraccionadas=False,
        )
        self.assertTrue(any("Capital disponible insuficiente" in e and "763 acc." in e for e in errs_cap))

        # Excede riesgo máximo por operación ($3,000 > $2,150) y fraccionadas desactivadas
        errs_r, _ = PositionManager.validar_riesgo_y_capital_posicion(
            direccion="LONG",
            precio_entrada=100.0,
            cantidad=300.5,
            sl=90.0,
            posiciones_abiertas=[],
            gestion_riesgo_activa=True,
            capital_cuenta=215000.0,
            riesgo_pct=0.01,
            exposicion_max_pct=50.0,
            permitir_fraccionadas=False,
        )
        self.assertTrue(any("fraccionadas" in e.lower() for e in errs_r))
        self.assertTrue(any("Riesgo Máx." in e for e in errs_r))

        # Edición en posición heredada sobredimensionada sin aumentar cantidad -> avisa sin bloquear (permite añadir SL)
        errs_ed, avisos_ed = PositionManager.validar_riesgo_y_capital_posicion(
            direccion="LONG",
            precio_entrada=138.63,
            cantidad=1000.0,
            sl=135.0,
            posiciones_abiertas=pos_ab,
            gestion_riesgo_activa=True,
            capital_cuenta=215000.0,
            riesgo_pct=0.01,
            exposicion_max_pct=50.0,
            permitir_fraccionadas=True,
            es_edicion=True,
            pos_id_actual="p_nvda",
            cantidad_previa=1000.0,
            sl_previo=None,
        )
        self.assertEqual(errs_ed, [])
        self.assertTrue(any("Exposición Máx." in a for a in avisos_ed))

        # Con gestión de riesgo OFF no restringe
        errs_off, avisos_off = PositionManager.validar_riesgo_y_capital_posicion(
            direccion="LONG",
            precio_entrada=138.63,
            cantidad=1000.0,
            posiciones_abiertas=pos_ab,
            gestion_riesgo_activa=False,
            capital_cuenta=215000.0,
        )
        self.assertEqual(errs_off, [])
        self.assertEqual(avisos_off, [])

        # 3) UI AppTest: sidebar muestra Capital Disponible y Entrada manual bloquea exceso de exposición y falta de capital
        viernes_ny = datetime(2026, 12, 4, 15, 0, tzinfo=TZ_NY)
        pool = _crear_pool_sintetico_con_rebote_sl()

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
            with patch.dict(
                os.environ,
                {
                    "TRADING_CONFIG_CSV": os.path.join(tmp, "cfg.csv"),
                    "TRADING_PRESETS_JSON": os.path.join(tmp, "presets.json"),
                    "TRADING_POSITIONS_JSON": os.path.join(tmp, "positions.json"),
                },
            ), patch.object(ms, "cargar_intradia_cacheado", side_effect=fake_intra), patch.object(
                ms, "cargar_diario_semanal_cacheado", side_effect=fake_diario
            ), patch.object(ms, "_verificar_ticker_en_yf", side_effect=lambda tk: tk in pool), patch.object(
                PositionManager, "ahora_ny", return_value=viernes_ny
            ):
                at = AppTest.from_file(os.path.join(ROOT_DIR, "ui", "app.py"), default_timeout=25)
                at.run()
                self.assertEqual(len(at.exception), 0)

                # Capital default = $25,000, Exposición máx = 50% ($12,500)
                at.radio(key="pos_modo_alta_radio").set_value("Entrada manual (ticker y fecha/hora)").run()
                at.text_input(key="pos_man_ticker").set_value("NVDA").run()
                at.number_input(key="pos_man_px").set_value(100.0).run()
                at.number_input(key="pos_man_qty").set_value(150.0).run()  # $15,000 > $12,500
                self.assertTrue(at.button(key="btn_abrir_pos_manual").disabled)
                self.assertTrue(any("Exposición Máx." in str(w.value) for w in at.warning))

                # Bajar a 100 acc ($10,000 <= $12,500) -> habilita y registra sin forzar
                at.number_input(key="pos_man_qty").set_value(100.0).run()
                self.assertFalse(at.button(key="btn_abrir_pos_manual").disabled)
                at.button(key="btn_abrir_pos_manual").click().run()
                self.assertEqual(len(PositionManager.cargar_posiciones()), 1)

                # Sidebar debe reflejar $15,000.00 disponibles y $10,000.00 invertidos
                self.assertTrue(
                    any("15,000.00" in str(c.value) and "Disponible" in str(c.value) for c in at.sidebar.caption),
                    "El sidebar de Gestión de Riesgo debe mostrar el capital disponible actualizado.",
                )

                # Abrir otra posición en AMD de $16,000 (supera los $15,000 libres) -> bloqueada por defecto
                at.text_input(key="pos_man_ticker").set_value("AMD").run()
                at.number_input(key="pos_man_px").set_value(160.0).run()
                at.number_input(key="pos_man_qty").set_value(100.0).run()
                self.assertTrue(at.button(key="btn_abrir_pos_manual").disabled)
                self.assertTrue(any("Capital disponible insuficiente" in str(w.value) for w in at.warning))

                # Marcar casilla para forzar registro (orden ya ejecutada en bróker) -> habilita y registra
                at.checkbox(key="pos_man_forzar_riesgo").set_value(True).run()
                self.assertFalse(at.button(key="btn_abrir_pos_manual").disabled)
                at.button(key="btn_abrir_pos_manual").click().run()
                self.assertEqual(len(at.exception), 0)
                self.assertEqual(len(PositionManager.cargar_posiciones()), 2)
                # Sidebar avisa déficit de capital ($26,000 > $25,000)
                self.assertTrue(
                    any("supera tu Capital de Cuenta" in str(e.value) for e in at.sidebar.error),
                    "El sidebar debe alertar cuando el capital invertido excede el capital de cuenta.",
                )

    def test_bloqueo_precio_entrada_irreal_fuera_de_radar_y_riesgo_off(self):
        from datetime import datetime
        from streamlit.testing.v1 import AppTest
        from sync_scheduler import TZ_NY
        import ui.market_service as ms

        # 1) Unitario: validar_coherencia_precio_mercado bloquea precios irreales (>50%) y avisa entre 20% y 50%
        errs_pltr, avs_pltr = PositionManager.validar_coherencia_precio_mercado(
            precio_entrada=132_442_400.0,
            precio_ref=177.82,
            low_dia=172.10,
            high_dia=180.50,
            ticker="PLTR",
            fecha_txt="2026-12-04",
        )
        self.assertEqual(len(errs_pltr), 1)
        self.assertIn("Precio de entrada irreal", errs_pltr[0])
        self.assertIn("PLTR", errs_pltr[0])
        self.assertIn("177.82", errs_pltr[0])
        self.assertIn("172.10", errs_pltr[0])
        self.assertEqual(avs_pltr, [])

        errs_orcl, _ = PositionManager.validar_coherencia_precio_mercado(
            precio_entrada=11_090.60,
            precio_ref=97.46,
            ticker="ORCL",
        )
        self.assertEqual(len(errs_orcl), 1)

        errs_crm, _ = PositionManager.validar_coherencia_precio_mercado(
            precio_entrada=5_000.0,
            precio_ref=180.03,
            ticker="CRM",
        )
        self.assertEqual(len(errs_crm), 1)

        # Precio ridículamente bajo ($1 en activo de $177.82 -> 99% de desviación) también se bloquea
        errs_bajo, _ = PositionManager.validar_coherencia_precio_mercado(
            precio_entrada=1.0,
            precio_ref=177.82,
            ticker="PLTR",
        )
        self.assertEqual(len(errs_bajo), 1)

        # Desviación moderada (20%-50%): aviso sin bloqueo
        errs_mod, avs_mod = PositionManager.validar_coherencia_precio_mercado(
            precio_entrada=130.0,
            precio_ref=177.82,
            ticker="PLTR",
        )
        self.assertEqual(errs_mod, [])
        self.assertEqual(len(avs_mod), 1)
        self.assertIn("está alejado", avs_mod[0])

        # Precio coherente (<= 20%): limpio
        errs_ok, avs_ok = PositionManager.validar_coherencia_precio_mercado(
            precio_entrada=178.50,
            precio_ref=177.82,
            ticker="PLTR",
        )
        self.assertEqual(errs_ok, [])
        self.assertEqual(avs_ok, [])

        # 2) Referencia diaria para ticker fuera del radar (PLTR)
        idx_pltr = pd.date_range("2026-11-20", "2026-12-04", freq="B", tz="America/New_York")
        df_pltr_1d = pd.DataFrame(
            {
                "Open": [175.0] * len(idx_pltr),
                "High": [180.50] * len(idx_pltr),
                "Low": [172.10] * len(idx_pltr),
                "Close": [177.82] * len(idx_pltr),
            },
            index=idx_pltr,
        )
        viernes_ny = datetime(2026, 12, 4, 15, 55, tzinfo=TZ_NY)
        with patch.object(ms, "_verificar_ticker_en_yf", side_effect=lambda tk: tk == "PLTR"), patch.object(
            ms, "_descargar_diario_ref_yf", return_value=df_pltr_1d
        ):
            ref_pltr = ms.MarketDataService.obtener_referencia_precio_fecha(
                "PLTR", viernes_ny, datos_mtf_raw={}
            )
            self.assertIsNotNone(ref_pltr)
            self.assertAlmostEqual(ref_pltr["precio_ref"], 177.82, places=2)
            self.assertAlmostEqual(ref_pltr["low"], 172.10, places=2)
            self.assertAlmostEqual(ref_pltr["high"], 180.50, places=2)
            self.assertEqual(ref_pltr["fecha"], "2026-12-04")

            # Fecha mucho más antigua que el histórico descargado no debe devolver falso positivo
            ref_antigua = ms.MarketDataService.obtener_referencia_precio_fecha(
                "PLTR", datetime(2020, 1, 15, 10, 0, tzinfo=TZ_NY), datos_mtf_raw={}
            )
            self.assertIsNone(ref_antigua)

        # 3) UI AppTest: con Gestión de Riesgo DESACTIVADA y ticker fuera del radar (PLTR),
        #    un precio absurdo ($132,442,400) queda bloqueado sin opción de forzar, y al corregirlo permite registrar.
        pool = _crear_pool_sintetico_con_rebote_sl()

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
            with patch.dict(
                os.environ,
                {
                    "TRADING_CONFIG_CSV": os.path.join(tmp, "cfg.csv"),
                    "TRADING_PRESETS_JSON": os.path.join(tmp, "presets.json"),
                    "TRADING_POSITIONS_JSON": os.path.join(tmp, "positions.json"),
                },
            ), patch.object(ms, "cargar_intradia_cacheado", side_effect=fake_intra), patch.object(
                ms, "cargar_diario_semanal_cacheado", side_effect=fake_diario
            ), patch.object(
                ms, "_verificar_ticker_en_yf", side_effect=lambda tk: tk in pool or tk == "PLTR"
            ), patch.object(
                ms,
                "_descargar_diario_ref_yf",
                side_effect=lambda tk: df_pltr_1d if tk == "PLTR" else pd.DataFrame(),
            ), patch.object(
                PositionManager, "ahora_ny", return_value=viernes_ny
            ):
                at = AppTest.from_file(os.path.join(ROOT_DIR, "ui", "app.py"), default_timeout=25)
                at.run()
                self.assertEqual(len(at.exception), 0)

                # Desactivar Gestión de Riesgo explícitamente (escenario reportado por el usuario)
                at.sidebar.checkbox(key="chk_gestion_riesgo_activa").set_value(False).run()
                at.radio(key="pos_modo_alta_radio").set_value("Entrada manual (ticker y fecha/hora)").run()
                at.text_input(key="pos_man_ticker").set_value("PLTR").run()
                at.number_input(key="pos_man_px").set_value(132_442_400.0).run()
                at.number_input(key="pos_man_qty").set_value(10.0).run()

                self.assertTrue(
                    any("Referencia" in str(c.value) and "PLTR" in str(c.value) and "177.82" in str(c.value) for c in at.caption),
                    "Debe mostrarse la referencia real de mercado para tickers fuera del radar.",
                )
                self.assertTrue(
                    any("Precio de entrada irreal" in str(e.value) and "PLTR" in str(e.value) for e in at.error),
                    "Debe mostrarse error bloqueante por precio irreal aunque Gestión de Riesgo esté desactivada.",
                )
                self.assertTrue(
                    at.button(key="btn_abrir_pos_manual").disabled,
                    "El botón de registro manual debe quedar deshabilitado ante un precio de entrada irreal.",
                )

                # Corregir al precio real de PLTR -> habilita el botón y registra correctamente
                at.number_input(key="pos_man_px").set_value(178.0).run()
                self.assertFalse(at.button(key="btn_abrir_pos_manual").disabled)
                at.button(key="btn_abrir_pos_manual").click().run()
                self.assertEqual(len(at.exception), 0)
                guardadas = PositionManager.cargar_posiciones()
                self.assertEqual(len(guardadas), 1)
                self.assertEqual(guardadas[0]["ticker"], "PLTR")
                self.assertAlmostEqual(float(guardadas[0]["precio_entrada"]), 178.0, places=2)

    def test_sizing_tabla_y_plan_ajustados_a_capital_disponible(self):
        from datetime import datetime
        from streamlit.testing.v1 import AppTest
        from stop_loss_calculator import calcular_ejecucion_trade
        from sync_scheduler import TZ_NY
        from ui.tab_posiciones_view import extraer_plan_ticker_desde_tablero
        from ui.tab_decision_view import TabDecisionView
        import ui.market_service as ms

        # 1) Unitario: escenario exacto reportado ($215k cuenta, $100k invertidos -> $115k disponibles, Exp 100%, QQQ @$654.55)
        ejec_full = calcular_ejecucion_trade(
            precio=654.55,
            atr=1.74,
            veredicto="VENTA",
            capital=215_000.0,
            riesgo_pct=0.005,
            ratio_rr=2.0,
            exposicion_max_pct=100.0,
            permitir_fraccionadas=True,
        )
        self.assertTrue(ejec_full["accionable"])
        self.assertGreater(ejec_full["inversion_usd"], 200_000.0)
        self.assertFalse(ejec_full["limitado_por_disponible"])

        ejec_disp = calcular_ejecucion_trade(
            precio=654.55,
            atr=1.74,
            veredicto="VENTA",
            capital=215_000.0,
            riesgo_pct=0.005,
            ratio_rr=2.0,
            exposicion_max_pct=100.0,
            permitir_fraccionadas=True,
            capital_disponible=115_000.0,
        )
        self.assertTrue(ejec_disp["accionable"])
        self.assertLessEqual(ejec_disp["inversion_usd"], 115_000.0)
        self.assertGreater(ejec_disp["inversion_usd"], 114_000.0)
        self.assertAlmostEqual(ejec_disp["acciones"], 175.69, places=2)
        self.assertLess(ejec_disp["riesgo_usd"], ejec_full["riesgo_usd"])
        self.assertTrue(ejec_disp["limitado_por_disponible"])
        self.assertFalse(ejec_disp["sin_capital_disponible"])

        # Sin capital disponible ($0) -> accionable=False y sin_capital_disponible=True
        ejec_cero = calcular_ejecucion_trade(
            precio=654.55,
            atr=1.74,
            veredicto="VENTA",
            capital=215_000.0,
            riesgo_pct=0.005,
            ratio_rr=2.0,
            exposicion_max_pct=100.0,
            permitir_fraccionadas=True,
            capital_disponible=0.0,
        )
        self.assertFalse(ejec_cero["accionable"])
        self.assertIsNone(ejec_cero["acciones"])
        self.assertTrue(ejec_cero["sin_capital_disponible"])

        # Estilo de veredicto SIN CAPITAL
        self.assertIn("#f39c12", TabDecisionView._estilizar_veredicto("VENTA (SIN CAPITAL)"))

        # 2) extraer_plan_ticker_desde_tablero respeta el capital disponible real
        pool = _crear_pool_sintetico_con_rebote_sl()
        df_nvda_5m = pool["NVDA"]["5m"].copy()
        df_nvda_5m["ATR"] = 0.25
        pool["NVDA"]["5m"] = df_nvda_5m
        cuadro_fake = pd.DataFrame(
            [
                {
                    "Ticker": "NVDA",
                    "Est_Neto": 3,
                    "Ind_Neto": 4,
                    "Flujo_Inst": 2,
                    "Pct_Est": 33.3,
                    "Pct_Ind": 44.4,
                    "Pct_Flujo": 22.3,
                    "MTF_Corto": "+2",
                    "MTF_Largo": "+2",
                    "Mult_Macro": 1.0,
                    "RVOL": 1.8,
                    "Rango_ORB_%": 0.9,
                    "ATR": 0.25,
                    "Ext_ATR": 0.4,
                    "Regimen": "TENDENCIA",
                    "Setup": "PULLBACK",
                    "Espacio": "Libre",
                    "Score_Total": 8.5,
                    "Acciones": 1700.0,
                    "SL": 121.0,
                    "TP": 122.5,
                    "Riesgo_USD": 1075.0,
                    "Veredicto": "COMPRA",
                    "Desaceleracion_Txt": "Estable",
                }
            ]
        )
        params_plan = {
            "marco": "5m",
            "gestion_riesgo_activa": True,
            "capital": 215_000.0,
            "riesgo_pct": 0.005,
            "ratio_rr": 2.0,
            "exposicion_max_pct": 100.0,
            "permitir_fraccionadas": True,
            "metodo_sl": "ATR + Piso mínimo",
            "mult_atr_sl": 1.5,
            "piso_sl_pct": 0.20,
            "tipo_piso_sl": "%",
        }
        pos_100k = [{"id": "p1", "estado": "ABIERTA", "ticker": "ORCL", "precio_entrada": 100.0, "cantidad": 1000.0}]
        plan_cap = extraer_plan_ticker_desde_tablero(
            "NVDA", cuadro_fake, pool, params_plan, posiciones_abiertas=pos_100k
        )
        self.assertLessEqual(plan_cap["cantidad"] * plan_cap["precio_entrada"], 115_000.01)

        # 3) UI AppTest: Cuadro Detallado de Ejecución y Sizing ajusta Acciones e Inversión $ al capital disponible
        viernes_ny = datetime(2026, 12, 4, 15, 0, tzinfo=TZ_NY)
        cuadro_ind_fake = pd.DataFrame(
            [{"Ticker": "NVDA", "Precio": 121.50, "VWAP": "Encima", "EMA_20": "Encima"}]
        )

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
            pos_path = os.path.join(tmp, "positions.json")
            with patch.dict(
                os.environ,
                {
                    "TRADING_CONFIG_CSV": os.path.join(tmp, "cfg.csv"),
                    "TRADING_PRESETS_JSON": os.path.join(tmp, "presets.json"),
                    "TRADING_POSITIONS_JSON": pos_path,
                },
            ), patch.object(ms, "cargar_intradia_cacheado", side_effect=fake_intra), patch.object(
                ms, "cargar_diario_semanal_cacheado", side_effect=fake_diario
            ), patch.object(
                ms.MarketDataService,
                "construir_advisor_y_tableros",
                return_value=(None, cuadro_ind_fake, cuadro_fake.copy()),
            ), patch.object(
                PositionManager, "ahora_ny", return_value=viernes_ny
            ):
                # Abrir posición de $100,000 en AMD sobre cuenta de $215,000 (disponible = $115,000)
                PositionManager.abrir_posicion(
                    ticker="AMD",
                    direccion="LONG",
                    precio_entrada=100.0,
                    cantidad=1000.0,
                    entrada_ts="2026-12-04T10:00:00-05:00",
                    ignorar_limites_riesgo=True,
                )
                at = AppTest.from_file(os.path.join(ROOT_DIR, "ui", "app.py"), default_timeout=25)
                at.run()
                self.assertEqual(len(at.exception), 0)

                at.sidebar.number_input(key="num_capital_cuenta").set_value(215_000.0).run()
                at.sidebar.slider(key="slider_exposicion_max_pct").set_value(100.0).run()
                at.sidebar.checkbox(key="chk_acciones_fraccionadas").set_value(True).run()

                # Caption de sizing ajustado visible en Tab 1
                self.assertTrue(
                    any("Sizing ajustado a capital disponible" in str(c.value) and "115,000.00" in str(c.value) for c in at.caption),
                    "Tab 1 debe mostrar que el sizing está ajustado al capital disponible ($115,000.00).",
                )
                # La tabla Cuadro Detallado de Ejecución y Sizing no debe superar $115,000 en Inversión $
                dfs_con_inv = [
                    d.value for d in at.dataframe
                    if isinstance(d.value, pd.DataFrame) and "Inversion_$" in d.value.columns and "Ticker" in d.value.columns
                ]
                self.assertTrue(len(dfs_con_inv) >= 1)
                df_tab = dfs_con_inv[0]
                fila_nvda = df_tab[df_tab["Ticker"] == "NVDA"].iloc[0]
                inv_num = float(str(fila_nvda["Inversion_$"]).replace("$", "").replace(",", ""))
                self.assertLessEqual(inv_num, 115_000.01)
                self.assertGreater(inv_num, 114_000.0)
                self.assertEqual(str(fila_nvda["Veredicto"]), "COMPRA")

                # Agotar el capital restante ($115,000 más -> $0 disponible): tabla marca COMPRA (SIN CAPITAL)
                PositionManager.abrir_posicion(
                    ticker="AAPL",
                    direccion="LONG",
                    precio_entrada=230.0,
                    cantidad=500.0,
                    entrada_ts="2026-12-04T11:00:00-05:00",
                    ignorar_limites_riesgo=True,
                )
                at.run()
                self.assertEqual(len(at.exception), 0)
                self.assertTrue(
                    any("Sin capital disponible" in str(w.value) for w in at.warning),
                    "Tab 1 debe advertir cuando el capital disponible se agotó ($0.00).",
                )
                dfs_cero = [
                    d.value for d in at.dataframe
                    if isinstance(d.value, pd.DataFrame) and "Inversion_$" in d.value.columns and "Ticker" in d.value.columns
                ]
                fila_nvda_0 = dfs_cero[0][dfs_cero[0]["Ticker"] == "NVDA"].iloc[0]
                self.assertEqual(str(fila_nvda_0["Acciones"]), "-")
                self.assertEqual(str(fila_nvda_0["Inversion_$"]), "-")
                self.assertEqual(str(fila_nvda_0["Veredicto"]), "COMPRA (SIN CAPITAL)")

    def test_cierre_parcial_scale_in_editar_entrada_y_vista_motor(self):
        from datetime import datetime
        from streamlit.testing.v1 import AppTest
        from sync_scheduler import TZ_NY
        import ui.market_service as ms

        viernes_ny = datetime(2026, 12, 4, 15, 0, tzinfo=TZ_NY)
        pool = _crear_pool_sintetico_con_rebote_sl()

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
            with patch.dict(
                os.environ,
                {
                    "TRADING_CONFIG_CSV": os.path.join(tmp, "cfg.csv"),
                    "TRADING_PRESETS_JSON": os.path.join(tmp, "presets.json"),
                    "TRADING_POSITIONS_JSON": os.path.join(tmp, "positions.json"),
                },
            ), patch.object(ms, "cargar_intradia_cacheado", side_effect=fake_intra), patch.object(
                ms, "cargar_diario_semanal_cacheado", side_effect=fake_diario
            ), patch.object(
                PositionManager, "ahora_ny", return_value=viernes_ny
            ):
                # 1) Backend: Cierre parcial (scale-out) + Scale-in ponderado + validación riesgo en scale-in
                pos = PositionManager.abrir_posicion(
                    ticker="NVDA",
                    direccion="LONG",
                    precio_entrada=120.0,
                    cantidad=100.0,
                    sl=118.0,
                    tp=130.0,
                    entrada_ts="2026-12-03T10:00:00-05:00",
                    ignorar_limites_riesgo=True,
                )
                cerr_p = PositionManager.cerrar_posicion(
                    pos["id"],
                    precio_salida=124.0,
                    motivo_cierre="TP",
                    salida_ts="2026-12-04T11:00:00-05:00",
                    nota="Toma parcial 40%",
                    cantidad_cerrar=40.0,
                )
                self.assertTrue(cerr_p["es_parcial"])
                self.assertAlmostEqual(cerr_p["cantidad"], 40.0, places=2)
                self.assertAlmostEqual(cerr_p["cantidad_restante"], 60.0, places=2)
                self.assertAlmostEqual(cerr_p["pnl_usd_realizado"], 160.0, places=2)
                self.assertAlmostEqual(cerr_p["r_realizado"], 2.0, places=2)

                todas = PositionManager.cargar_posiciones()
                abiertas = [p for p in todas if p["estado"] == "ABIERTA"]
                cerradas = [p for p in todas if p["estado"] == "CERRADA"]
                self.assertEqual(len(abiertas), 1)
                self.assertEqual(len(cerradas), 1)
                self.assertAlmostEqual(abiertas[0]["cantidad"], 60.0, places=2)
                self.assertAlmostEqual(abiertas[0]["precio_entrada"], 120.0, places=2)

                # Scale-in (+40 acc @ $122.50 -> 100 acc @ promedio exacto $121.00)
                # Con límite estricto de exposición (50% de $20,000 = $10,000) debe rechazar sin forzar
                with self.assertRaises(ValueError):
                    PositionManager.anadir_a_posicion(
                        pos["id"],
                        cantidad_extra=40.0,
                        precio_extra=122.50,
                        params_riesgo={
                            "gestion_riesgo_activa": True,
                            "capital": 20_000.0,
                            "riesgo_pct": 0.01,
                            "exposicion_max_pct": 50.0,
                            "permitir_fraccionadas": True,
                        },
                        ignorar_limites_riesgo=False,
                    )

                upd_si = PositionManager.anadir_a_posicion(
                    pos["id"],
                    cantidad_extra=40.0,
                    precio_extra=122.50,
                    nota_extra="Scale-in pullback",
                    ignorar_limites_riesgo=True,
                )
                self.assertAlmostEqual(upd_si["cantidad"], 100.0, places=2)
                self.assertAlmostEqual(upd_si["precio_entrada"], 121.0, places=4)
                self.assertEqual(len(upd_si.get("historial_scale_in", [])), 1)
                self.assertIn("Scale-in pullback", upd_si["nota"])

                # 2) UI AppTest: vista rápida motor + editar precio entrada + bloqueo precio absurdo + cierre parcial 50% + scale-in UI
                at = AppTest.from_file(os.path.join(ROOT_DIR, "ui", "app.py"), default_timeout=25)
                at.run()
                self.assertEqual(len(at.exception), 0)

                # Vista rápida del motor presente en Gestionar Posición Abierta al seleccionar la posición
                at.selectbox(key="pos_gestion_sel_id").set_value(pos["id"]).run()
                self.assertTrue(
                    any("Motor (" in str(c.value) and "Confluencia:" in str(c.value) and "Impulso:" in str(c.value) for c in at.caption),
                    "Debe mostrarse la vista rápida del motor en Gestionar Posición Abierta.",
                )

                # Editar precio de entrada a precio irreal ($500,000) -> bloquea Actualizar
                at.number_input(key=f"pos_edit_px_{pos['id']}").set_value(500_000.0).run()
                self.assertTrue(at.button(key=f"btn_upd_pos_{pos['id']}").disabled)
                self.assertTrue(any("Precio de entrada irreal" in str(e.value) for e in at.error))

                # Corregir entrada a $120.50 -> actualiza correctamente
                at.number_input(key=f"pos_edit_px_{pos['id']}").set_value(120.50).run()
                at.button(key=f"btn_upd_pos_{pos['id']}").click().run()
                self.assertEqual(len(at.exception), 0)
                ab_post_ed = [p for p in PositionManager.cargar_posiciones() if p["estado"] == "ABIERTA"][0]
                self.assertAlmostEqual(ab_post_ed["precio_entrada"], 120.50, places=2)

                # Cierre parcial 50% mediante botón rápido en UI (100 -> cierra 50, quedan 50)
                at.button(key=f"btn_pct_cerr_50_{pos['id']}").click().run()
                self.assertEqual(len(at.exception), 0)
                self.assertAlmostEqual(
                    float(at.number_input(key=f"pos_cerrar_qty_{pos['id']}").value),
                    50.0,
                    places=2,
                )
                at.button(key=f"btn_cerrar_pos_{pos['id']}").click().run()
                self.assertEqual(len(at.exception), 0)
                ab_post_parc = [p for p in PositionManager.cargar_posiciones() if p["estado"] == "ABIERTA"]
                cer_post_parc = [p for p in PositionManager.cargar_posiciones() if p["estado"] == "CERRADA"]
                self.assertEqual(len(ab_post_parc), 1)
                self.assertAlmostEqual(ab_post_parc[0]["cantidad"], 50.0, places=2)
                self.assertEqual(len(cer_post_parc), 2)

                # Promediar (scale-in) integrado en ➕ Registrar Nueva Posición (sin menú separado de scale-in)
                # +10 acc @ $121.50 sobre 50 acc @ $120.50 -> 60 acc @ $120.6667
                self.assertFalse(
                    any(getattr(b, "key", "") == f"btn_scalein_pos_{pos['id']}" for b in at.button),
                    "No debe existir el menú separado de scale-in bajo Gestionar Posición Abierta.",
                )
                at.radio(key="pos_modo_alta_radio").set_value("Entrada manual (ticker y fecha/hora)").run()
                at.text_input(key="pos_man_ticker").set_value("NVDA").run()
                at.number_input(key="pos_man_px").set_value(121.50).run()
                at.number_input(key="pos_man_qty").set_value(10.0).run()
                at.radio(key="pos_man_modo_exist_NVDA_LONG").set_value(
                    "➕ Promediar con posición abierta"
                ).run()
                self.assertTrue(
                    any("Promediar" in str(c.value) and "60" in str(c.value) for c in at.caption),
                    "Debe mostrarse la vista previa del promedio ponderado en Registrar Nueva Posición.",
                )
                # Con cuenta default ($25k, riesgo 0.5% = $125) excede riesgo máximo -> bloquea hasta marcar forzar
                self.assertTrue(at.button(key="btn_abrir_pos_manual").disabled)
                at.checkbox(key="pos_man_forzar_riesgo").set_value(True).run()
                self.assertFalse(at.button(key="btn_abrir_pos_manual").disabled)
                at.button(key="btn_abrir_pos_manual").click().run()
                self.assertEqual(len(at.exception), 0)
                ab_post_si = [p for p in PositionManager.cargar_posiciones() if p["estado"] == "ABIERTA"]
                self.assertEqual(len(ab_post_si), 1)
                self.assertAlmostEqual(ab_post_si[0]["cantidad"], 60.0, places=2)
                self.assertAlmostEqual(
                    ab_post_si[0]["precio_entrada"], (50 * 120.5 + 10 * 121.5) / 60.0, places=3
                )

    def test_diario_equity_curve_filtros_edicion_limpieza_y_plantilla_chunckies(self):
        from datetime import datetime
        from streamlit.testing.v1 import AppTest
        from sync_scheduler import TZ_NY
        from ui.presets_manager import PresetManager
        from ui.state_manager import IntradayStateManager
        import ui.market_service as ms

        viernes_ny = datetime(2026, 12, 4, 15, 0, tzinfo=TZ_NY)
        pool = _crear_pool_sintetico_con_rebote_sl()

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
            with patch.dict(
                os.environ,
                {
                    "TRADING_CONFIG_CSV": os.path.join(tmp, "cfg.csv"),
                    "TRADING_PRESETS_JSON": os.path.join(tmp, "presets.json"),
                    "TRADING_POSITIONS_JSON": os.path.join(tmp, "positions.json"),
                },
            ), patch.object(ms, "cargar_intradia_cacheado", side_effect=fake_intra), patch.object(
                ms, "cargar_diario_semanal_cacheado", side_effect=fake_diario
            ), patch.object(
                PositionManager, "ahora_ny", return_value=viernes_ny
            ):
                # Sembrar 3 cerradas + 1 abierta para probar Equity Curve, filtros, edición y limpieza segura
                p_ab = PositionManager.abrir_posicion(
                    ticker="AAPL", direccion="LONG", precio_entrada=220.0, cantidad=5.0,
                    entrada_ts="2026-12-03T10:00:00-05:00", ignorar_limites_riesgo=True,
                )
                p1 = PositionManager.abrir_posicion(
                    ticker="NVDA", direccion="LONG", precio_entrada=120.0, cantidad=10.0, sl=118.0,
                    entrada_ts="2026-12-02T10:00:00-05:00", ignorar_limites_riesgo=True,
                )
                PositionManager.cerrar_posicion(
                    p1["id"], precio_salida=125.0, motivo_cierre="TP",
                    salida_ts="2026-12-02T14:00:00-05:00", nota="Buen trade",
                )
                p2 = PositionManager.abrir_posicion(
                    ticker="NVDA", direccion="LONG", precio_entrada=120.0, cantidad=10.0, sl=118.0,
                    entrada_ts="2026-12-03T10:00:00-05:00", ignorar_limites_riesgo=True,
                )
                PositionManager.cerrar_posicion(
                    p2["id"], precio_salida=118.0, motivo_cierre="SL",
                    salida_ts="2026-12-03T14:00:00-05:00", nota="Stop limpio",
                )
                p3 = PositionManager.abrir_posicion(
                    ticker="AMD", direccion="SHORT", precio_entrada=152.0, cantidad=10.0,
                    entrada_ts="2026-12-04T10:00:00-05:00", ignorar_limites_riesgo=True,
                )
                PositionManager.cerrar_posicion(
                    p3["id"], precio_salida=148.0, motivo_cierre="Condición",
                    salida_ts="2026-12-04T14:00:00-05:00", nota="Salida motor",
                )

                # 1) Equity curve cronológica: Inicio(0) -> +50 -> +30 -> +70
                cerradas_ini = [p for p in PositionManager.cargar_posiciones() if p["estado"] == "CERRADA"]
                fig_eq = IntradayChartsView.graficar_curva_ganancia_diario(cerradas_ini)
                self.assertIsNotNone(fig_eq)
                self.assertEqual(list(fig_eq.data[0].y), [0.0, 50.0, 30.0, 70.0])

                # 2) Filtros por ticker y motivo
                f_nvda = PositionManager.filtrar_cerradas(cerradas_ini, tickers=["NVDA"])
                self.assertEqual(len(f_nvda), 2)
                f_nvda_tp = PositionManager.filtrar_cerradas(cerradas_ini, tickers=["NVDA"], motivos=["TP"])
                self.assertEqual(len(f_nvda_tp), 1)
                self.assertEqual(f_nvda_tp[0]["id"], p1["id"])

                # 3) Protección: eliminar_posiciones_cerradas jamás borra una posición ABIERTA
                borr_prot = PositionManager.eliminar_posiciones_cerradas([p_ab["id"]])
                self.assertEqual(borr_prot, 0)
                self.assertEqual(
                    len([p for p in PositionManager.cargar_posiciones() if p["estado"] == "ABIERTA"]),
                    1,
                )

                # 4) UI AppTest: filtros + editar cerrada + limpiar en lote con confirmación + guardar plantilla + Chunckie
                at = AppTest.from_file(os.path.join(ROOT_DIR, "ui", "app.py"), default_timeout=25)
                at.run()
                self.assertEqual(len(at.exception), 0)

                # Filtrar diario por Ticker=AMD y Motivo=Condición
                at.multiselect(key="pos_diario_filtro_tickers").set_value(["AMD"]).run()
                self.assertTrue(
                    any("Tickers: **AMD**" in str(c.value) for c in at.caption),
                    "El diario debe mostrar el filtro de ticker activo.",
                )
                # Editar motivo y nota de la cerrada de AMD
                at.selectbox(key=f"pos_cerr_mot_{p3['id']}").set_value("Manual").run()
                at.text_input(key=f"pos_cerr_nota_{p3['id']}").set_value("Editada desde diario").run()
                at.button(key=f"btn_upd_cerr_{p3['id']}").click().run()
                self.assertEqual(len(at.exception), 0)
                p3_upd = next(p for p in PositionManager.cargar_posiciones() if p["id"] == p3["id"])
                self.assertEqual(p3_upd["motivo_cierre"], "Manual")
                self.assertEqual(p3_upd["nota"], "Editada desde diario")

                # Limpiar en lote (solo las del filtro actual: AMD) deshabilita multiselect y requiere confirmación
                self.assertFalse(at.multiselect(key="pos_diario_bulk_sel").disabled)
                at.checkbox(key="pos_diario_bulk_all").set_value(True).run()
                self.assertTrue(at.multiselect(key="pos_diario_bulk_sel").disabled)
                at.checkbox(key="pos_diario_bulk_all").set_value(False).run()
                self.assertFalse(at.multiselect(key="pos_diario_bulk_sel").disabled)
                at.checkbox(key="pos_diario_bulk_all").set_value(True).run()
                self.assertTrue(at.multiselect(key="pos_diario_bulk_sel").disabled)
                self.assertTrue(at.button(key="btn_bulk_borrar_cerradas").disabled)
                at.checkbox(key="pos_diario_bulk_confirm").set_value(True).run()
                self.assertFalse(at.button(key="btn_bulk_borrar_cerradas").disabled)
                at.button(key="btn_bulk_borrar_cerradas").click().run()
                self.assertEqual(len(at.exception), 0)
                # Quedan 2 cerradas (NVDA) y 1 abierta intacta (AAPL)
                pos_tras_bulk = PositionManager.cargar_posiciones()
                self.assertEqual(len([p for p in pos_tras_bulk if p["estado"] == "CERRADA"]), 2)
                self.assertEqual(len([p for p in pos_tras_bulk if p["estado"] == "ABIERTA"]), 1)

                # 5) Plantilla de condiciones de cierre por defecto + captura en Chunckies
                at.radio(key="pos_modo_alta_radio").set_value("Entrada manual (ticker y fecha/hora)").run()
                at.checkbox(key="pos_man_cond_activa").set_value(True).run()
                at.selectbox(key="pos_man_cond_marco").set_value("15m").run()
                at.checkbox(key="pos_man_cond_contraria").set_value(True).run()
                at.checkbox(key="pos_man_cond_use_conf").set_value(True).run()
                at.number_input(key="pos_man_cond_conf_min").set_value(4.5).run()
                at.checkbox(key="pos_man_cond_solo_gan").set_value(True).run()
                at.button(key="btn_guardar_tpl_cond_man").click().run()
                self.assertEqual(len(at.exception), 0)

                cfg_disk = IntradayStateManager.cargar_configuracion()
                tpl_disk = cfg_disk.get("condiciones_cierre_default", {})
                self.assertTrue(tpl_disk.get("activa"))
                self.assertEqual(tpl_disk.get("marco_eval"), "15m")
                self.assertTrue(tpl_disk.get("en_senal_contraria"))
                self.assertTrue(tpl_disk.get("usar_confluencia_min"))
                self.assertAlmostEqual(float(tpl_disk.get("confluencia_min")), 4.5, places=2)
                self.assertTrue(tpl_disk.get("solo_en_ganancia"))

                # Capturable y reaplicable como sección modular en Chunckies
                PresetManager.guardar_preset(
                    "Salidas Swing 15m",
                    ["condiciones_pos"],
                    cfg_disk,
                )
                parche, secs_ok, _ = PresetManager.componer_presets(["Salidas Swing 15m"])
                self.assertEqual(secs_ok, ["condiciones_pos"])
                self.assertEqual(parche["condiciones_cierre_default"]["marco_eval"], "15m")
                self.assertAlmostEqual(
                    float(parche["condiciones_cierre_default"]["confluencia_min"]), 4.5, places=2
                )

                # Regresión de video: desmarcar checkboxes, aplicar Chunckie y luego modificar Umbral Confluencia
                # debe emitir set_value=True al navegador y conservar las reglas sin revertirlas.
                at.run()
                at.checkbox(key="pos_man_cond_contraria").set_value(False).run()
                at.checkbox(key="pos_man_cond_use_conf").set_value(False).run()
                self.assertFalse(at.checkbox(key="pos_man_cond_contraria").value)
                self.assertFalse(at.checkbox(key="pos_man_cond_use_conf").value)

                at.sidebar.multiselect(key="presets_aplicar_multiselect").set_value(
                    ["Salidas Swing 15m"]
                ).run()
                _aplicar_chunckies_confirmando(at)
                self.assertEqual(len(at.exception), 0)
                self.assertTrue(at.checkbox(key="pos_man_cond_contraria").value)
                self.assertTrue(at.checkbox(key="pos_man_cond_contraria").proto.set_value)
                self.assertTrue(at.checkbox(key="pos_man_cond_use_conf").value)
                self.assertTrue(at.checkbox(key="pos_man_cond_use_conf").proto.set_value)
                self.assertAlmostEqual(
                    float(at.number_input(key="pos_man_cond_conf_min").value), 4.5, places=2
                )

                # Modificar umbral después de aplicar Chunckie no debe revertir los checkboxes
                at.number_input(key="pos_man_cond_conf_min").set_value(4.75).run()
                self.assertEqual(len(at.exception), 0)
                self.assertTrue(at.checkbox(key="pos_man_cond_contraria").value)
                self.assertTrue(at.checkbox(key="pos_man_cond_use_conf").value)
                self.assertAlmostEqual(
                    float(at.number_input(key="pos_man_cond_conf_min").value), 4.75, places=2
                )

                # Regresión video 2: guardar un Chunckie directamente desde las reglas marcadas en
                # Entrada manual (sin pulsar 'Guardar como plantilla por defecto') debe sincronizar el
                # sidebar en vivo incluso si la sección ya estaba elegida antes de marcar los checkboxes,
                # capturar activa=True y reactivar todo al aplicarlo tras desactivar el checkbox.
                at.checkbox(key="pos_man_cond_activa").set_value(False).run()
                at.sidebar.text_input(key="input_nombre_preset").set_value("Chunckie Vivo").run()
                at.sidebar.multiselect(key="presets_secciones_multiselect").set_value(
                    ["condiciones_pos"]
                ).run()
                self.assertTrue(
                    any("Capturará: **Desactivada**" in str(w.value) for w in at.sidebar.warning),
                    "Con el checkbox desmarcado, el sidebar debe advertir que capturará Desactivada.",
                )
                # Marcar el checkbox en 6️⃣ Posiciones (dentro de @st.fragment) debe refrescar el sidebar en vivo
                # y conservar el último estado editado (4.75 y use_conf=True) sin resucitar valores fantasma (4.0).
                at.checkbox(key="pos_man_cond_activa").set_value(True).run()
                self.assertTrue(at.checkbox(key="pos_man_cond_use_conf").value)
                self.assertAlmostEqual(
                    float(at.number_input(key="pos_man_cond_conf_min").value), 4.75, places=2
                )
                at.checkbox(key="pos_man_cond_desac").set_value(True).run()
                at.number_input(key="pos_man_cond_conf_min").set_value(4.75).run()
                self.assertTrue(
                    any("Capturará:" in str(c.value) and "Desac." in str(c.value) for c in at.sidebar.caption),
                    "Chunckies debe refrescar en vivo la vista previa al marcar reglas dentro de 6️⃣ Posiciones.",
                )
                at.sidebar.button(key="btn_guardar_preset_parcial").click().run()
                self.assertEqual(len(at.exception), 0)
                presets_disk = PresetManager.cargar_presets()
                self.assertTrue(
                    presets_disk["Chunckie Vivo"]["datos"]["condiciones_cierre_default"]["activa"]
                )
                self.assertTrue(
                    presets_disk["Chunckie Vivo"]["datos"]["condiciones_cierre_default"]["en_desacelerando"]
                )

                # Desactivar el checkbox manualmente y aplicar 'Chunckie Vivo' -> debe reactivar todo
                at.checkbox(key="pos_man_cond_activa").set_value(False).run()
                self.assertFalse(at.checkbox(key="pos_man_cond_activa").value)
                pid_ab = p_ab["id"]
                at.selectbox(key="pos_gestion_sel_id").set_value(pid_ab).run()
                at.sidebar.multiselect(key="presets_aplicar_multiselect").set_value(
                    ["Chunckie Vivo"]
                ).run()
                _aplicar_chunckies_confirmando(at)
                self.assertEqual(len(at.exception), 0)
                self.assertTrue(at.checkbox(key="pos_man_cond_activa").value)
                self.assertTrue(at.checkbox(key="pos_man_cond_activa").proto.set_value)
                self.assertTrue(at.checkbox(key="pos_man_cond_desac").value)
                self.assertAlmostEqual(
                    float(at.number_input(key="pos_man_cond_conf_min").value), 4.75, places=2
                )

                # Regresión Gestionar Posición Abierta: el editor de AAPL abierta también recibe el
                # Chunckie aplicado (sin modificar disco hasta pulsar 💾 Actualizar) y sus ediciones
                # vivas son capturadas al guardar un nuevo Chunckie.
                self.assertTrue(at.checkbox(key=f"pos_edit_cond_{pid_ab}_activa").value)
                self.assertTrue(at.checkbox(key=f"pos_edit_cond_{pid_ab}_desac").value)
                pos_ab_disk = next(p for p in PositionManager.cargar_posiciones() if p["id"] == pid_ab)
                self.assertFalse(
                    pos_ab_disk["condiciones_cierre"]["activa"],
                    "Aplicar un Chunckie no debe sobrescribir la posición abierta en disco hasta pulsar Actualizar.",
                )
                self.assertTrue(
                    any("Plantilla cargada en este editor" in str(c.value) for c in at.caption),
                    "Tras aplicar un Chunckie debe mostrarse el aviso de plantilla cargada en el editor.",
                )
                at.checkbox(key=f"pos_edit_cond_{pid_ab}_quiebre").set_value(True).run()
                self.assertFalse(
                    any("Plantilla cargada en este editor" in str(c.value) for c in at.caption),
                    "Al editar manualmente una casilla debe desaparecer el aviso de plantilla cargada.",
                )
                self.assertTrue(
                    any("Plantilla activa en sesión:" in str(c.value) for c in at.caption),
                    "Cuando el editor difiere de la plantilla activa debe mostrarse qué plantilla cargará el botón.",
                )
                at.number_input(key=f"pos_edit_cond_{pid_ab}_conf_min").set_value(5.25).run()
                at.sidebar.text_input(key="input_nombre_preset").set_value("Chunckie Desde Abierta").run()
                at.sidebar.multiselect(key="presets_secciones_multiselect").set_value(
                    ["condiciones_pos"]
                ).run()
                self.assertTrue(
                    any("Quiebre" in str(c.value) and "Score<5.2" in str(c.value) for c in at.sidebar.caption),
                    "Editar reglas en Gestionar Posición Abierta debe sincronizar la vista previa de Chunckies.",
                )
                at.sidebar.button(key="btn_guardar_preset_parcial").click().run()
                self.assertEqual(len(at.exception), 0)
                presets_disk2 = PresetManager.cargar_presets()
                cond_ch_ab = presets_disk2["Chunckie Desde Abierta"]["datos"]["condiciones_cierre_default"]
                self.assertTrue(cond_ch_ab["activa"])
                self.assertTrue(cond_ch_ab["en_quiebre_brusco"])
                self.assertAlmostEqual(float(cond_ch_ab["confluencia_min"]), 5.25, places=2)

                # Desactivar en ambos editores y reaplicar 'Chunckie Desde Abierta' -> reactiva ambos
                # Además: guardar Chunckie limpia presets_secciones_multiselect para evitar reruns globales
                self.assertEqual(at.session_state["presets_secciones_multiselect"], [])
                at.checkbox(key=f"pos_edit_cond_{pid_ab}_activa").set_value(False).run()
                at.checkbox(key="pos_man_cond_activa").set_value(False).run()
                at.sidebar.multiselect(key="presets_aplicar_multiselect").set_value(
                    ["Chunckie Desde Abierta"]
                ).run()
                _aplicar_chunckies_confirmando(at)
                self.assertEqual(len(at.exception), 0)
                self.assertTrue(at.checkbox(key=f"pos_edit_cond_{pid_ab}_activa").value)
                self.assertTrue(at.checkbox(key=f"pos_edit_cond_{pid_ab}_quiebre").value)
                self.assertTrue(at.checkbox(key="pos_man_cond_activa").value)
                self.assertTrue(at.checkbox(key="pos_man_cond_quiebre").value)

                # Regresión video 3: tras aplicar Chunckie y hacer múltiples reruns, ni Entrada/SL/TP/Cantidad
                # de la abierta, ni Umbral Confluencia/Impulso (incluso deshabilitados), ni Origen de la entrada
                # deben perder su estado ni caer a min_value (0.01 / -10.0 / 1) ni volver a 'Desde señal / radar'.
                at.checkbox(key="pos_man_cond_use_conf").set_value(False).run()
                at.checkbox(key="pos_man_cond_use_imp").set_value(False).run()
                at.checkbox(key="pos_man_cond_quiebre").set_value(False).run()
                self.assertEqual(
                    at.radio(key="pos_modo_alta_radio").value,
                    "Entrada manual (ticker y fecha/hora)",
                )
                self.assertTrue(at.radio(key="pos_modo_alta_radio").proto.set_value)
                self.assertAlmostEqual(
                    float(at.number_input(key=f"pos_edit_px_{pid_ab}").value), 220.0, places=2
                )
                self.assertTrue(at.number_input(key=f"pos_edit_px_{pid_ab}").proto.set_value)
                self.assertAlmostEqual(
                    float(at.number_input(key=f"pos_edit_qty_{pid_ab}").value), 5.0, places=2
                )
                self.assertTrue(at.number_input(key=f"pos_edit_qty_{pid_ab}").proto.set_value)
                self.assertAlmostEqual(
                    float(at.number_input(key="pos_man_cond_conf_min").value), 5.25, places=2
                )
                self.assertTrue(at.number_input(key="pos_man_cond_conf_min").proto.set_value)
                self.assertAlmostEqual(
                    float(at.number_input(key="pos_man_cond_imp_min").value), 40.0, places=1
                )
                self.assertTrue(at.number_input(key="pos_man_cond_imp_min").proto.set_value)

    def test_trailing_sl_sugerido_y_aplicacion_long_y_short(self):
        with tempfile.TemporaryDirectory() as tmp:
            ruta_pos = os.path.join(tmp, "pos_trailing.json")
            with patch.dict(os.environ, {"TRADING_POSITIONS_JSON": ruta_pos}):
                pos_l = PositionManager.abrir_posicion(
                    ticker="AAPL",
                    direccion="LONG",
                    precio_entrada=100.0,
                    cantidad=10.0,
                    sl=95.0,
                    tp=120.0,
                    marco="5m",
                    entrada_ts="2026-12-03T10:00:00-05:00",
                )
                idx = pd.date_range("2026-12-03 10:00", periods=3, freq="5min", tz="America/New_York")
                df_l = pd.DataFrame(
                    {
                        "Open": [100.0, 104.0, 108.0],
                        "High": [104.5, 109.0, 111.0],
                        "Low": [99.5, 103.5, 106.5],
                        "Close": [104.0, 108.5, 110.0],
                        "EMA_9": [101.0, 104.5, 107.25],
                        "EMA_21": [99.8, 101.2, 103.40],
                        "SuperTrend": [96.0, 100.5, 104.0],
                        "SuperTrend_Dir": [1, 1, 1],
                    },
                    index=idx,
                )

                # Si no está en ganancia, no sugiere trailing
                self.assertEqual(
                    PositionManager.calcular_niveles_trailing_sl(
                        pos_l, df_marco=df_l, precio_actual=99.0
                    ),
                    [],
                )

                # En ganancia (+2R en $110): sugiere +1R ($105), SuperTrend ($104), EMA 9 ($107.25), EMA 21 ($103.40), Mín. vela ($106.50)
                sugs_l = PositionManager.calcular_niveles_trailing_sl(
                    pos_l, df_marco=df_l, precio_actual=110.0
                )
                por_id_l = {s["id"]: s for s in sugs_l}
                self.assertEqual(
                    list(por_id_l.keys()),
                    ["mas_1r", "supertrend", "ema_9", "ema_21", "ultima_vela"],
                )
                self.assertAlmostEqual(por_id_l["mas_1r"]["sl"], 105.0, places=2)
                self.assertTrue(por_id_l["mas_1r"]["bloquea_ganancia"])
                self.assertAlmostEqual(por_id_l["mas_1r"]["r_protegido"], 1.0, places=2)
                self.assertAlmostEqual(por_id_l["mas_1r"]["pnl_protegido_usd"], 50.0, places=2)
                self.assertAlmostEqual(por_id_l["ema_9"]["sl"], 107.25, places=2)
                self.assertEqual(por_id_l["ultima_vela"]["etiqueta"], "Mín. vela")
                self.assertAlmostEqual(por_id_l["ultima_vela"]["sl"], 106.50, places=2)

                # Aplicar Trailing SL a EMA 9 ($107.25) conserva sl_inicial=$95 y bloquea retroceso
                upd_l = PositionManager.aplicar_trailing_sl(
                    pos_l["id"],
                    nuevo_sl=107.25,
                    precio_actual_ref=110.0,
                    ts_referencia_iso="2026-12-03T10:15:00-05:00",
                )
                self.assertAlmostEqual(float(upd_l["sl"]), 107.25, places=2)
                self.assertAlmostEqual(float(upd_l["sl_inicial"]), 95.0, places=2)
                self.assertFalse(upd_l["en_breakeven"])

                # No permite mover SL hacia atrás ni por encima del precio actual
                with self.assertRaises(ValueError):
                    PositionManager.aplicar_trailing_sl(
                        pos_l["id"], nuevo_sl=105.0, precio_actual_ref=110.0
                    )
                with self.assertRaises(ValueError):
                    PositionManager.aplicar_trailing_sl(
                        pos_l["id"], nuevo_sl=111.0, precio_actual_ref=110.0
                    )

                # Tras mover SL a 107.25, ninguno de los niveles <= 107.25 debe volver a sugerirse
                self.assertEqual(
                    PositionManager.calcular_niveles_trailing_sl(
                        upd_l, df_marco=df_l, precio_actual=110.0
                    ),
                    [],
                )

                # SHORT en ganancia: valida dirección invertida, SuperTrend bajista y Máx. vela
                pos_s = PositionManager.abrir_posicion(
                    ticker="TSLA",
                    direccion="SHORT",
                    precio_entrada=200.0,
                    cantidad=5.0,
                    sl=210.0,
                    tp=170.0,
                    marco="5m",
                    entrada_ts="2026-12-03T10:00:00-05:00",
                )
                df_s = pd.DataFrame(
                    {
                        "Open": [200.0, 192.0, 186.0],
                        "High": [201.0, 194.0, 188.5],
                        "Low": [191.0, 185.0, 181.0],
                        "Close": [192.0, 186.0, 182.0],
                        "EMA_9": [197.0, 193.0, 187.4],
                        "EMA_21": [199.0, 197.5, 195.0],
                        "SuperTrend": [206.0, 198.0, 192.0],
                        "SuperTrend_Dir": [-1, -1, -1],
                    },
                    index=idx,
                )
                sugs_s = PositionManager.calcular_niveles_trailing_sl(
                    pos_s, df_marco=df_s, precio_actual=182.0
                )
                por_id_s = {s["id"]: s for s in sugs_s}
                self.assertIn("mas_1r", por_id_s)
                self.assertAlmostEqual(por_id_s["mas_1r"]["sl"], 190.0, places=2)
                self.assertIn("supertrend", por_id_s)
                self.assertEqual(por_id_s["ultima_vela"]["etiqueta"], "Máx. vela")
                self.assertAlmostEqual(por_id_s["ultima_vela"]["sl"], 188.5, places=2)

                upd_s = PositionManager.aplicar_trailing_sl(
                    pos_s["id"],
                    nuevo_sl=190.0,
                    precio_actual_ref=182.0,
                    ts_referencia_iso="2026-12-03T10:15:00-05:00",
                )
                self.assertAlmostEqual(float(upd_s["sl"]), 190.0, places=2)
                with self.assertRaises(ValueError):
                    PositionManager.aplicar_trailing_sl(
                        pos_s["id"], nuevo_sl=195.0, precio_actual_ref=182.0
                    )

    def test_cierre_masivo_flat_eod_y_omision_sin_precio(self):
        with tempfile.TemporaryDirectory() as tmp:
            ruta_pos = os.path.join(tmp, "pos_eod.json")
            with patch.dict(os.environ, {"TRADING_POSITIONS_JSON": ruta_pos}):
                p1 = PositionManager.abrir_posicion(
                    ticker="AAPL",
                    direccion="LONG",
                    precio_entrada=100.0,
                    cantidad=10.0,
                    sl=95.0,
                    tp=115.0,
                    nota="Setup ORB",
                    entrada_ts="2026-12-03T09:45:00-05:00",
                )
                p2 = PositionManager.abrir_posicion(
                    ticker="NVDA",
                    direccion="SHORT",
                    precio_entrada=150.0,
                    cantidad=4.0,
                    sl=155.0,
                    tp=135.0,
                    entrada_ts="2026-12-03T10:00:00-05:00",
                )
                p3 = PositionManager.abrir_posicion(
                    ticker="MSFT",
                    direccion="LONG",
                    precio_entrada=400.0,
                    cantidad=2.0,
                    sl=390.0,
                    tp=420.0,
                    entrada_ts="2026-12-03T10:30:00-05:00",
                )
                evaluaciones = [
                    {**p1, "precio_actual": 106.0},  # +$60.00 (+1.2R)
                    {**p2, "precio_actual": 145.0},  # +$20.00 (+1.0R)
                    {**p3, "precio_actual": None},   # sin precio -> se omite
                ]

                res = PositionManager.cerrar_todas_posiciones_abiertas(
                    evaluaciones,
                    motivo_cierre="Cierre EOD",
                    salida_ts="2026-12-03T15:55:00-05:00",
                    nota="Flat antes cierre",
                )
                self.assertEqual(res["n_cerradas"], 2)
                self.assertEqual(res["n_omitidas"], 1)
                self.assertEqual(res["omitidas"][0]["ticker"], "MSFT")
                self.assertAlmostEqual(res["pnl_total_usd"], 80.0, places=2)

                todas = PositionManager.cargar_posiciones()
                por_tk = {p["ticker"]: p for p in todas}
                self.assertEqual(por_tk["AAPL"]["estado"], "CERRADA")
                self.assertEqual(por_tk["AAPL"]["motivo_cierre"], "Cierre EOD")
                self.assertAlmostEqual(float(por_tk["AAPL"]["pnl_usd_realizado"]), 60.0, places=2)
                self.assertAlmostEqual(float(por_tk["AAPL"]["r_realizado"]), 1.2, places=2)
                self.assertEqual(por_tk["AAPL"]["nota"], "Setup ORB | Flat antes cierre")

                self.assertEqual(por_tk["NVDA"]["estado"], "CERRADA")
                self.assertAlmostEqual(float(por_tk["NVDA"]["pnl_usd_realizado"]), 20.0, places=2)
                self.assertAlmostEqual(float(por_tk["NVDA"]["r_realizado"]), 1.0, places=2)
                self.assertEqual(por_tk["NVDA"]["nota"], "Flat antes cierre")

                # MSFT sin precio sigue abierta intacta
                self.assertEqual(por_tk["MSFT"]["estado"], "ABIERTA")

    def test_expander_registrar_nueva_posicion_no_se_cierra_sin_accion_usuario(self):
        from datetime import datetime
        from streamlit.testing.v1 import AppTest
        import ui.market_service as ms
        from positions_manager import TZ_NY
        from ui.presets_manager import PresetManager

        viernes_ny = datetime(2026, 12, 4, 15, 0, tzinfo=TZ_NY)
        pool = _crear_pool_sintetico_con_rebote_sl()

        def fake_intra(tickers_tuple, **kw):
            return (
                {
                    t: {k: v for k, v in pool[t].items() if k in ("5m", "15m", "1h", "4h")}
                    for t in tickers_tuple
                    if t in pool
                },
                1700000000.0,
            )

        def fake_diario(tickers_tuple, **kw):
            return (
                {
                    t: {k: v for k, v in pool[t].items() if k in ("1D", "1W")}
                    for t in tickers_tuple
                    if t in pool
                },
                1700000000.0,
            )

        def _toggle_expander_como_navegador(at_inst, abierto: bool):
            exp = next(e for e in at_inst.expander if "Registrar Nueva" in str(e.label))
            exp_id = exp.proto.id
            ws = at_inst._tree.get_widget_states()
            for w in ws.widgets:
                if w.id == exp_id:
                    w.bool_value = abierto
                    break
            else:
                w_new = ws.widgets.add()
                w_new.id = exp_id
                w_new.bool_value = abierto
            at_inst._run(ws, timeout=25)

        with tempfile.TemporaryDirectory() as tmp:
            env = {
                "TRADING_CONFIG_CSV": os.path.join(tmp, "cfg.csv"),
                "TRADING_PRESETS_JSON": os.path.join(tmp, "presets.json"),
                "TRADING_POSITIONS_JSON": os.path.join(tmp, "positions.json"),
            }
            with patch.dict(os.environ, env), patch.object(
                ms, "cargar_intradia_cacheado", side_effect=fake_intra
            ), patch.object(
                ms, "cargar_diario_semanal_cacheado", side_effect=fake_diario
            ), patch.object(
                PositionManager, "ahora_ny", return_value=viernes_ny
            ):
                p_ab = PositionManager.abrir_posicion(
                    ticker="AAPL",
                    direccion="LONG",
                    precio_entrada=220.0,
                    cantidad=5.0,
                    entrada_ts="2026-12-03T10:00:00-05:00",
                    ignorar_limites_riesgo=True,
                )
                PresetManager.guardar_preset(
                    "test",
                    ["condiciones_pos"],
                    {
                        "condiciones_cierre_default": {
                            "activa": True,
                            "marco_eval": "5m",
                            "accion": "confirmar",
                            "logica": "O",
                            "en_neutral": True,
                            "en_quiebre_brusco": True,
                            "en_senal_contraria": False,
                        }
                    },
                )
                at = AppTest.from_file(
                    os.path.join(ROOT_DIR, "ui", "app.py"), default_timeout=25
                )
                at.run()
                self.assertEqual(len(at.exception), 0)
                self.assertFalse(at.session_state["exp_pos_registrar_nueva"])

                # 1) Usuario abre el expander como en navegador real
                _toggle_expander_como_navegador(at, True)
                self.assertTrue(at.session_state["exp_pos_registrar_nueva"])

                # 2) Aplicar Chunckie en sidebar (dispara st.rerun() antes de tab5) -> sigue abierto
                at.sidebar.multiselect(key="presets_aplicar_multiselect").set_value(
                    ["test"]
                ).run()
                _aplicar_chunckies_confirmando(at)
                self.assertEqual(len(at.exception), 0)
                self.assertTrue(at.session_state["exp_pos_registrar_nueva"])

                # 3) Deshacer Chunckie en sidebar -> sigue abierto
                at.sidebar.button(key="btn_deshacer_preset").click().run()
                self.assertEqual(len(at.exception), 0)
                self.assertTrue(at.session_state["exp_pos_registrar_nueva"])

                # 4) Volver a aplicar Chunckie y pulsar Actualizar en posición abierta (rerun arriba del form) -> sigue abierto
                at.sidebar.multiselect(key="presets_aplicar_multiselect").set_value(
                    ["test"]
                ).run()
                _aplicar_chunckies_confirmando(at)
                at.selectbox(key="pos_gestion_sel_id").set_value(p_ab["id"]).run()
                at.button(key=f"btn_upd_pos_{p_ab['id']}").click().run()
                self.assertEqual(len(at.exception), 0)
                self.assertTrue(at.session_state["exp_pos_registrar_nueva"])

                # 5) Guardar plantilla dentro de Registrar Nueva Posición -> sigue abierto
                at.radio(key="pos_modo_alta_radio").set_value(
                    "Entrada manual (ticker y fecha/hora)"
                ).run()
                at.button(key="btn_guardar_tpl_cond_man").click().run()
                self.assertEqual(len(at.exception), 0)
                self.assertTrue(at.session_state["exp_pos_registrar_nueva"])

                # 6) Usuario cierra explícitamente el expander -> queda cerrado tras reruns
                _toggle_expander_como_navegador(at, False)
                self.assertFalse(at.session_state["exp_pos_registrar_nueva"])
                _aplicar_chunckies_confirmando(at)
                self.assertFalse(at.session_state["exp_pos_registrar_nueva"])

                # 7) Último estado de checkboxes se conserva al desactivar/reactivar (incluso todos sin marcar)
                _toggle_expander_como_navegador(at, True)
                at.checkbox(key="pos_man_cond_desac").set_value(True).run()
                at.checkbox(key="pos_man_cond_contraria").set_value(True).run()
                at.checkbox(key="pos_man_cond_neutral").set_value(False).run()
                at.checkbox(key="pos_man_cond_quiebre").set_value(False).run()
                at.checkbox(key="pos_man_cond_activa").set_value(False).run()
                at.checkbox(key="pos_man_cond_activa").set_value(True).run()
                self.assertTrue(at.checkbox(key="pos_man_cond_desac").value)
                self.assertTrue(at.checkbox(key="pos_man_cond_contraria").value)
                self.assertFalse(at.checkbox(key="pos_man_cond_neutral").value)
                self.assertFalse(at.checkbox(key="pos_man_cond_quiebre").value)

                # Dejar TODOS los checkboxes sin marcar y desactivar/reactivar -> vuelven TODOS sin marcar
                at.checkbox(key="pos_man_cond_desac").set_value(False).run()
                at.checkbox(key="pos_man_cond_contraria").set_value(False).run()
                at.checkbox(key="pos_man_cond_activa").set_value(False).run()
                at.checkbox(key="pos_man_cond_activa").set_value(True).run()
                self.assertFalse(at.checkbox(key="pos_man_cond_desac").value)
                self.assertFalse(at.checkbox(key="pos_man_cond_contraria").value)
                self.assertFalse(at.checkbox(key="pos_man_cond_neutral").value)
                self.assertFalse(at.checkbox(key="pos_man_cond_quiebre").value)
                self.assertFalse(at.checkbox(key="pos_man_cond_use_conf").value)
                self.assertFalse(at.checkbox(key="pos_man_cond_use_imp").value)
                self.assertFalse(at.checkbox(key="pos_man_cond_solo_gan").value)

                # 8) Expander de 'Registrar posición rápida desde el tablero' (Tab 1) tampoco se cierra solo
                exp_t1 = next(e for e in at.expander if "Registrar posición rápida" in str(e.label))
                ws_t1 = at._tree.get_widget_states()
                for w in ws_t1.widgets:
                    if w.id == exp_t1.proto.id:
                        w.bool_value = True
                        break
                else:
                    w_n = ws_t1.widgets.add()
                    w_n.id = exp_t1.proto.id
                    w_n.bool_value = True
                at._run(ws_t1, timeout=25)
                self.assertTrue(at.session_state["exp_tab1_pos_rapida"])
                _aplicar_chunckies_confirmando(at)
                self.assertTrue(at.session_state["exp_tab1_pos_rapida"])
                at.sidebar.button(key="btn_deshacer_preset").click().run()
                self.assertTrue(at.session_state["exp_tab1_pos_rapida"])

                # Cerrar explícitamente el expander de Tab 1 -> permanece cerrado
                exp_t1_c = next(e for e in at.expander if "Registrar posición rápida" in str(e.label))
                ws_t1_c = at._tree.get_widget_states()
                for w in ws_t1_c.widgets:
                    if w.id == exp_t1_c.proto.id:
                        w.bool_value = False
                        break
                else:
                    w_c = ws_t1_c.widgets.add()
                    w_c.id = exp_t1_c.proto.id
                    w_c.bool_value = False
                at._run(ws_t1_c, timeout=25)
                self.assertFalse(at.session_state["exp_tab1_pos_rapida"])
                _aplicar_chunckies_confirmando(at)
                self.assertFalse(at.session_state["exp_tab1_pos_rapida"])

    def test_eliminar_posiciones_abiertas_en_lote_y_cierre_masivo_sin_desplegable(self):
        with tempfile.TemporaryDirectory() as tmp:
            pos_path = os.path.join(tmp, "pos_lote_ab.json")
            with patch.dict(os.environ, {"TRADING_POSITIONS_JSON": pos_path}):
                p1 = PositionManager.abrir_posicion(
                    ticker="NVDA",
                    direccion="LONG",
                    precio_entrada=120.0,
                    cantidad=10.0,
                    entrada_ts="2026-12-04T10:00:00-05:00",
                    ignorar_limites_riesgo=True,
                )
                p2 = PositionManager.abrir_posicion(
                    ticker="PLTR",
                    direccion="LONG",
                    precio_entrada=50.0,
                    cantidad=5.0,
                    entrada_ts="2026-12-04T10:05:00-05:00",
                    ignorar_limites_riesgo=True,
                )
                p3 = PositionManager.abrir_posicion(
                    ticker="AAPL",
                    direccion="LONG",
                    precio_entrada=200.0,
                    cantidad=2.0,
                    entrada_ts="2026-12-04T10:10:00-05:00",
                    ignorar_limites_riesgo=True,
                )
                PositionManager.cerrar_posicion(
                    p3["id"],
                    precio_salida=205.0,
                    motivo_cierre="Manual",
                    salida_ts="2026-12-04T11:00:00-05:00",
                )

                # Intentar borrar p1 (abierta) y p3 (cerrada): solo borra p1, nunca toca cerradas ni p2
                n_del = PositionManager.eliminar_posiciones_abiertas([p1["id"], p3["id"]])
                self.assertEqual(n_del, 1)
                restantes = PositionManager.cargar_posiciones()
                ids_rest = {p["id"] for p in restantes}
                self.assertNotIn(p1["id"], ids_rest)
                self.assertIn(p2["id"], ids_rest)
                self.assertIn(p3["id"], ids_rest)

    def test_operaciones_ficticias_ciclo_aislamiento_riesgo_y_replay(self):
        from ui.charts_view import IntradayChartsView
        from ui.notifications_ntfy import NtfyNotifier
        from replay_engine import recortar_datos_mtf_en_instante

        pool = _crear_pool_sintetico_con_rebote_sl()
        df_5m = pool["NVDA"]["5m"]
        ts_entrada_fict = df_5m.index[-8].isoformat()
        ts_corte_replay = df_5m.index[-4].isoformat()  # Antes de la vela -3 que toca SL

        datos_replay = recortar_datos_mtf_en_instante(
            pool, ts_corte_replay, marco_activo="5m"
        )

        with tempfile.TemporaryDirectory() as tmp:
            pos_path = os.path.join(tmp, "pos_fict.json")
            with patch.dict(os.environ, {"TRADING_POSITIONS_JSON": pos_path}):
                # 1) Abrir una posición real y una ficticia sobre el mismo ticker
                p_real = PositionManager.abrir_posicion(
                    ticker="NVDA",
                    direccion="LONG",
                    precio_entrada=120.0,
                    cantidad=10.0,
                    sl=119.0,
                    tp=123.0,
                    marco="5m",
                    setup="PULLBACK",
                    entrada_ts=df_5m.index[-6].isoformat(),
                    ficticia=False,
                )
                p_fict = PositionManager.abrir_posicion(
                    ticker="NVDA",
                    direccion="LONG",
                    precio_entrada=120.0,
                    cantidad=10.0,
                    sl=119.0,
                    tp=123.0,
                    marco="5m",
                    setup="PULLBACK",
                    entrada_ts=ts_entrada_fict,
                    ficticia=True,
                )
                self.assertFalse(p_real["ficticia"])
                self.assertTrue(p_fict["ficticia"])

                # 2) Aislamiento de capital disponible entre reales y ficticias
                todas = PositionManager.cargar_posiciones()
                cap_real = PositionManager.calcular_capital_disponible(
                    todas, capital_cuenta=10000.0, solo_ficticias=False
                )
                cap_fict = PositionManager.calcular_capital_disponible(
                    todas, capital_cuenta=10000.0, solo_ficticias=True
                )
                self.assertEqual(cap_real["n_abiertas"], 1)
                self.assertEqual(cap_real["capital_invertido"], 1200.0)
                self.assertEqual(cap_fict["n_abiertas"], 1)
                self.assertEqual(cap_fict["capital_invertido"], 1200.0)

                # 3) Evaluación dual: real contra datos_mtf_raw (SL tocado en -3), ficticia contra Replay -4 (sin SL tocado aún)
                evals = PositionManager.evaluar_posiciones_abiertas(
                    todas,
                    pool,
                    datos_mtf_ficticias=datos_replay,
                )
                ev_real = next(e for e in evals if e["id"] == p_real["id"])
                ev_fict = next(e for e in evals if e["id"] == p_fict["id"])
                self.assertFalse(ev_real["ficticia"])
                self.assertTrue(ev_fict["ficticia"])
                self.assertTrue(ev_real["sl_tocado"])
                self.assertFalse(ev_fict["sl_tocado"])

                # 4) Gráfico de velas etiqueta las líneas de la posición ficticia
                fig = IntradayChartsView.graficar_velas_mtf(
                    df_5m.tail(30),
                    "NVDA",
                    "5m",
                    posiciones_ticker=[ev_fict],
                )
                anotaciones = [str(getattr(a, "text", "")) for a in (fig.layout.annotations or [])]
                self.assertTrue(
                    any("Ficticia" in txt and "Entrada" in txt for txt in anotaciones),
                    f"Falta etiqueta Ficticia en gráfico: {anotaciones}",
                )

                # 5) Notificador ntfy ignora posiciones ficticias
                notificador = NtfyNotifier(
                    tema="test_topic_fict",
                    alertar_posiciones=True,
                    modo_async=False,
                )
                ev_fict_alerta = dict(ev_fict, evento_critico="SL_TOCADO", sl_tocado=True)
                with patch.object(notificador, "enviar", return_value=True) as mock_env:
                    env_n = notificador.procesar_posiciones_abiertas(
                        [ev_fict_alerta],
                        marco="5m",
                        estado_key="test_ntfy_fict_skip",
                    )
                    self.assertEqual(env_n, 0)
                    self.assertEqual(mock_env.call_count, 0)

                # 6) Cierre parcial y cierre masivo solo_ficticias conservan ficticia=True y no tocan la real
                parc = PositionManager.cerrar_posicion(
                    p_fict["id"],
                    precio_salida=110.0,
                    motivo_cierre="SL",
                    salida_ts="2026-12-04T11:00:00-05:00",
                    cantidad_cerrar=4.0,
                )
                self.assertTrue(parc["ficticia"])
                self.assertTrue(parc["es_parcial"])

                evals_post = PositionManager.evaluar_posiciones_abiertas(
                    PositionManager.cargar_posiciones(),
                    pool,
                    datos_mtf_ficticias=datos_replay,
                )
                res_bulk = PositionManager.cerrar_todas_posiciones_abiertas(
                    evals_post,
                    motivo_cierre="Cierre EOD",
                    salida_ts=ts_corte_replay,
                    solo_ficticias=True,
                )
                self.assertEqual(res_bulk["n_cerradas"], 1)
                self.assertTrue(res_bulk["cerradas"][0]["ficticia"])

                finales = PositionManager.cargar_posiciones()
                ab_final = [p for p in finales if p["estado"] == "ABIERTA"]
                cerr_final = [p for p in finales if p["estado"] == "CERRADA"]
                self.assertEqual(len(ab_final), 1)
                self.assertEqual(ab_final[0]["id"], p_real["id"])  # La real sigue intacta
                self.assertEqual(len(cerr_final), 2)
                self.assertTrue(all(p["ficticia"] for p in cerr_final))

                # 7) Límite de pérdida diaria ignora por completo pérdidas ficticias
                lim = PositionManager.evaluar_limite_perdida_diaria(
                    [],
                    cerr_final,
                    capital_cuenta=1000.0,
                    activo=True,
                    tipo_limite="$",
                    valor_limite=10.0,
                    fecha_ref=pd.Timestamp("2026-12-04").date(),
                )
                self.assertFalse(lim["alcanzado"])
                self.assertEqual(lim["perdida_hoy_usd"], 0.0)

                # 8) Filtro del diario separa reales vs ficticias
                self.assertEqual(
                    len(PositionManager.filtrar_cerradas(cerr_final, tipo_operacion="Solo ficticias")),
                    2,
                )
                self.assertEqual(
                    len(PositionManager.filtrar_cerradas(cerr_final, tipo_operacion="Solo reales")),
                    0,
                )

    def test_flujo_ui_operaciones_ficticias_backtesting_en_replay(self):
        from streamlit.testing.v1 import AppTest
        import ui.market_service as ms

        pool = _crear_pool_sintetico_con_rebote_sl()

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
            presets_path = os.path.join(tmp, "presets.json")
            pos_path = os.path.join(tmp, "positions.json")
            # Simular fin de semana (sábado) para comprobar que Backtesting en Replay sí permite abrir ficticias
            sabado_ny = pd.Timestamp("2026-12-05 14:30", tz="America/New_York").to_pydatetime()
            with patch.dict(
                os.environ,
                {
                    "TRADING_CONFIG_CSV": csv_path,
                    "TRADING_PRESETS_JSON": presets_path,
                    "TRADING_POSITIONS_JSON": pos_path,
                },
            ), patch.object(ms, "cargar_intradia_cacheado", side_effect=fake_intra), patch.object(
                ms, "cargar_diario_semanal_cacheado", side_effect=fake_diario
            ), patch.object(ms, "_verificar_ticker_en_yf", return_value=True), patch.object(
                PositionManager, "ahora_ny", return_value=sabado_ny
            ):
                at = AppTest.from_file(os.path.join(ROOT_DIR, "ui", "app.py"), default_timeout=25)
                at.run()
                self.assertEqual(len(at.exception), 0)

                # Activar Modo Replay: debe aparecer checkbox de operaciones ficticias (apagado por defecto)
                at.sidebar.toggle(key="toggle_modo_replay").set_value(True).run()
                self.assertEqual(len(at.exception), 0)
                chk_fict = at.sidebar.checkbox(key="chk_replay_operaciones_ficticias")
                self.assertFalse(chk_fict.value)

                # Retroceder 2 velas para poder avanzar luego
                at.sidebar.button(key="btn_replay_prev").click().run()
                at.sidebar.button(key="btn_replay_prev").click().run()
                ts_replay_apertura = str(at.session_state["replay_ts_iso"])

                # Activar checkbox de operaciones ficticias (Backtesting)
                at.sidebar.checkbox(key="chk_replay_operaciones_ficticias").set_value(True).run()
                self.assertEqual(len(at.exception), 0)

                # Abrir posición ficticia desde Tab 1 (debe funcionar incluso en sábado y llevar etiqueta FICTICIA)
                btn_t1 = at.button(key="btn_tab1_tomar_posicion")
                self.assertIn("FICTICIA", str(btn_t1.label))
                btn_t1.click().run()
                self.assertEqual(len(at.exception), 0)

                pos_guardadas = PositionManager.cargar_posiciones()
                self.assertEqual(len(pos_guardadas), 1)
                pos_f = pos_guardadas[0]
                self.assertTrue(pos_f["ficticia"])
                self.assertEqual(pos_f["entrada_ts"], ts_replay_apertura)

                # Verificar marca "🧪 Ficticia" en tabla de Posiciones Abiertas, chip de Tab 1 y selector de gestión
                tbl_ab = next(
                    df.value
                    for df in at.dataframe
                    if isinstance(df.value, pd.DataFrame) and "Tipo" in df.value.columns and "Estado" in df.value.columns
                )
                self.assertEqual(tbl_ab.iloc[0]["Tipo"], "🧪 Ficticia")
                self.assertTrue(
                    any("🧪 Ficticia" in str(c.value) for c in at.caption),
                    "Falta marca 🧪 Ficticia en el chip de Tab 1.",
                )

                # Avanzar 1 vela en Replay y cerrar la posición ficticia desde Tab 6
                at.sidebar.button(key="btn_replay_next").click().run()
                self.assertEqual(len(at.exception), 0)
                ts_replay_cierre = str(at.session_state["replay_ts_iso"])
                self.assertNotEqual(ts_replay_cierre, ts_replay_apertura)

                at.selectbox(key="pos_gestion_sel_id").set_value(pos_f["id"]).run()
                self.assertEqual(len(at.exception), 0)
                at.button(key=f"btn_cerrar_pos_{pos_f['id']}").click().run()
                self.assertEqual(len(at.exception), 0)

                pos_post = PositionManager.cargar_posiciones()
                self.assertEqual(pos_post[0]["estado"], "CERRADA")
                self.assertTrue(pos_post[0]["ficticia"])
                self.assertEqual(pos_post[0]["salida_ts"], ts_replay_cierre)

                # Diario debe mostrar "🧪 Ficticia" y filtrar correctamente por tipo
                tbl_diario = next(
                    df.value
                    for df in at.dataframe
                    if isinstance(df.value, pd.DataFrame) and "Tipo" in df.value.columns and "Salida NY" in df.value.columns
                )
                self.assertEqual(tbl_diario.iloc[0]["Tipo"], "🧪 Ficticia")

                at.selectbox(key="pos_diario_filtro_tipo").set_value("Solo reales").run()
                self.assertEqual(len(at.exception), 0)
                self.assertTrue(
                    any("No hay operaciones cerradas que coincidan con el filtro" in str(i.value) for i in at.info)
                )

    def test_persistencia_global_expanders_al_refrescar_pagina(self):
        from streamlit.testing.v1 import AppTest
        import ui.market_service as ms

        pool = _crear_pool_sintetico_con_rebote_sl()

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

        def _toggle_exp(at_inst, container, label_substr: str, abierto: bool):
            exp = next(e for e in container.expander if label_substr in str(e.label))
            ws = at_inst._tree.get_widget_states()
            for w in ws.widgets:
                if w.id == exp.proto.id:
                    w.bool_value = abierto
                    break
            else:
                w_n = ws.widgets.add()
                w_n.id = exp.proto.id
                w_n.bool_value = abierto
            at_inst._run(ws, timeout=25)

        with tempfile.TemporaryDirectory() as tmp:
            csv_path = os.path.join(tmp, "cfg.csv")
            presets_path = os.path.join(tmp, "presets.json")
            pos_path = os.path.join(tmp, "positions.json")
            with patch.dict(
                os.environ,
                {
                    "TRADING_CONFIG_CSV": csv_path,
                    "TRADING_PRESETS_JSON": presets_path,
                    "TRADING_POSITIONS_JSON": pos_path,
                },
            ), patch.object(ms, "cargar_intradia_cacheado", side_effect=fake_intra), patch.object(
                ms, "cargar_diario_semanal_cacheado", side_effect=fake_diario
            ), patch.object(ms, "_verificar_ticker_en_yf", return_value=True):
                at = AppTest.from_file(os.path.join(ROOT_DIR, "ui", "app.py"), default_timeout=25)
                at.run()
                self.assertEqual(len(at.exception), 0)

                # Abrir varios expanders del sidebar y de pestañas principales
                _toggle_exp(at, at.sidebar, "Configuración", True)
                _toggle_exp(at, at.sidebar, "Historial y Replay", True)
                _toggle_exp(at, at, "Registrar posición rápida", True)
                self.assertTrue(at.session_state["exp_sb_config"])
                self.assertTrue(at.session_state["exp_sb_historial_replay"])
                self.assertTrue(at.session_state["exp_tab1_pos_rapida"])

                exp_qp = at.query_params.get("exp")
                exp_qp_str = exp_qp[0] if isinstance(exp_qp, list) else str(exp_qp or "")
                self.assertIn("cfg:1", exp_qp_str)
                self.assertIn("rep:1", exp_qp_str)
                self.assertIn("t1p:1", exp_qp_str)

                # Simular F5 (recarga completa de navegador conservando query_params)
                at_reload = AppTest.from_file(os.path.join(ROOT_DIR, "ui", "app.py"), default_timeout=25)
                at_reload.query_params["exp"] = exp_qp_str
                at_reload.run()
                self.assertEqual(len(at_reload.exception), 0)
                self.assertTrue(at_reload.session_state["exp_sb_config"])
                self.assertTrue(at_reload.session_state["exp_sb_historial_replay"])
                self.assertTrue(at_reload.session_state["exp_tab1_pos_rapida"])
                self.assertFalse(at_reload.session_state["exp_sb_riesgo"])

    def test_abrir_posicion_por_monto_usd_en_tres_formularios(self):
        from streamlit.testing.v1 import AppTest
        import ui.market_service as ms
        from ui.tab_posiciones_view import calcular_cantidad_desde_monto

        # 1) Pruebas unitarias de conversión Monto ($) -> Acciones
        c_ent = calcular_cantidad_desde_monto(
            1000.0, 60.0, permitir_fraccionadas=False, gestion_riesgo_activa=True
        )
        self.assertIsNone(c_ent["error"])
        self.assertEqual(c_ent["cantidad"], 16.0)
        self.assertEqual(c_ent["inversion_real"], 960.0)
        self.assertEqual(c_ent["sobrante_usd"], 40.0)

        c_insuf = calcular_cantidad_desde_monto(
            50.0, 60.0, permitir_fraccionadas=False, gestion_riesgo_activa=True
        )
        self.assertEqual(c_insuf["cantidad"], 0.0)
        self.assertIn("no alcanza para comprar 1 acción entera", str(c_insuf["error"]))

        c_frac = calcular_cantidad_desde_monto(
            1000.0, 60.0, permitir_fraccionadas=True, gestion_riesgo_activa=True
        )
        self.assertIsNone(c_frac["error"])
        self.assertAlmostEqual(c_frac["cantidad"], 16.6667, places=4)

        # 2) Pruebas UI en Tab 1 (rápida), Tab 6 (radar) y Tab 6 (manual)
        pool = _crear_pool_sintetico_con_rebote_sl()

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
            presets_path = os.path.join(tmp, "presets.json")
            pos_path = os.path.join(tmp, "positions.json")
            with patch.dict(
                os.environ,
                {
                    "TRADING_CONFIG_CSV": csv_path,
                    "TRADING_PRESETS_JSON": presets_path,
                    "TRADING_POSITIONS_JSON": pos_path,
                },
            ), patch.object(ms, "cargar_intradia_cacheado", side_effect=fake_intra), patch.object(
                ms, "cargar_diario_semanal_cacheado", side_effect=fake_diario
            ), patch.object(ms, "_verificar_ticker_en_yf", return_value=True), patch.object(
                PositionManager,
                "ahora_ny",
                return_value=pd.Timestamp("2026-12-04 14:30", tz="America/New_York").to_pydatetime(),
            ):
                at = AppTest.from_file(os.path.join(ROOT_DIR, "ui", "app.py"), default_timeout=25)
                at.run()
                self.assertEqual(len(at.exception), 0)

                # A) Tab 1: Registrar posición rápida usando Monto ($)
                at.radio(key="tab1_q_modo_tamano").set_value("Monto ($)").run()
                self.assertEqual(len(at.exception), 0)
                tk_t1 = str(at.selectbox(key="tab1_pos_rapida_ticker").value)
                dir_t1 = str(at.selectbox(key=f"tab1_q_dir_{tk_t1}").value)
                px_t1 = float(at.number_input(key=f"tab1_q_px_{tk_t1}").value)
                at.number_input(key=f"tab1_q_sl_{tk_t1}_{dir_t1}").set_value(0.0).run()
                at.number_input(key=f"tab1_q_monto_{tk_t1}_{dir_t1}").set_value(1000.0).run()
                at.button(key="btn_tab1_tomar_posicion").click().run()
                self.assertEqual(len(at.exception), 0)
                pos_list = PositionManager.cargar_posiciones()
                self.assertEqual(len(pos_list), 1)
                self.assertEqual(pos_list[0]["cantidad"], float(int(1000.0 // px_t1)))

                # B) Tab 6: Entrada manual usando Monto ($)
                at.radio(key="pos_modo_alta_radio").set_value("Entrada manual (ticker y fecha/hora)").run()
                at.radio(key="pos_man_modo_tamano").set_value("Monto ($)").run()
                at.text_input(key="pos_man_ticker").set_value("NVDA").run()
                at.number_input(key="pos_man_px").set_value(120.0).run()
                # Monto insuficiente (< 1 acción entera con fraccionadas OFF) -> botón deshabilitado
                at.number_input(key="pos_man_monto").set_value(50.0).run()
                self.assertTrue(at.button(key="btn_abrir_pos_manual").disabled)
                # Monto $1,000 a $120 -> 8 acciones enteras
                at.number_input(key="pos_man_monto").set_value(1000.0).run()
                self.assertFalse(at.button(key="btn_abrir_pos_manual").disabled)
                at.button(key="btn_abrir_pos_manual").click().run()
                self.assertEqual(len(at.exception), 0)
                pos_list2 = PositionManager.cargar_posiciones()
                self.assertEqual(len(pos_list2), 2)
                self.assertEqual(pos_list2[1]["ticker"], "NVDA")
                self.assertEqual(pos_list2[1]["cantidad"], 8.0)

                # C) Tab 6: Desde señal / radar usando Monto ($)
                at.radio(key="pos_modo_alta_radio").set_value("Desde señal / radar").run()
                at.radio(key="pos_rad_modo_tamano").set_value("Monto ($)").run()
                tk_r = str(at.selectbox(key="pos_alta_radar_ticker").value)
                dir_r = str(at.selectbox(key=f"pos_new_dir_{tk_r}").value)
                px_r = float(at.number_input(key=f"pos_new_px_{tk_r}").value)
                at.number_input(key=f"pos_new_sl_{tk_r}_{dir_r}").set_value(0.0).run()
                at.number_input(key=f"pos_new_monto_{tk_r}_{dir_r}").set_value(600.0).run()
                at.button(key="btn_abrir_pos_radar").click().run()
                self.assertEqual(len(at.exception), 0)
                pos_list3 = PositionManager.cargar_posiciones()
                self.assertEqual(len(pos_list3), 3)
                self.assertEqual(pos_list3[2]["cantidad"], float(int(600.0 // px_r)))

    def test_selector_activo_rapido_y_radar_no_salta_al_cambiar_veredictos_y_orden(self):
        """
        Regresión: al avanzar/retroceder velas en Replay (o en auto-refresh) y cambiar los
        veredictos/orden del radar (ej. AAPL pasa a VENTA y sube al índice 0, o cambia la
        etiqueta de AMD), el selector 'Activo a operar' (Tab 1) y 'Activo del radar' (Tab 6)
        NO deben saltar de AMD a AAPL, y deben sincronizar proto.set_value/raw_value con
        la nueva etiqueta de AMD. Además, cambiar manualmente a otro activo debe funcionar.
        """
        from streamlit.testing.v1 import AppTest

        app_src = f"""
import sys
sys.path.insert(0, {ROOT_DIR!r})
import pandas as pd
import streamlit as st
from positions_manager import PositionManager
from ui.tab_decision_view import TabDecisionView
from ui.tab_posiciones_view import TabPosicionesView

step = int(st.session_state.get("_test_step", 0))
idx = pd.date_range("2026-12-03 09:30", periods=30, freq="5min", tz="America/New_York")
def _df(px):
    return pd.DataFrame(
        {{"Open": px, "High": px + 1.0, "Low": px - 1.0, "Close": px, "Volume": 1000}},
        index=idx,
    )

datos_mtf = {{
    "AAPL": {{"5m": _df(345.0)}},
    "AMD": {{"5m": _df(210.0)}},
    "NVDA": {{"5m": _df(140.0)}},
}}
def _fila(tk, ver, px, setup="NINGUNO", score=0.0):
    return {{
        "Ticker": tk,
        "Est_Neto": 0.0,
        "Ind_Neto": 0.0,
        "Est_Pos": 0.0,
        "Est_Neg": 0.0,
        "Est_Neu": 100.0,
        "Confianza %": 50.0,
        "Alineacion": "NEUTRAL",
        "Flujo_Inst": 0.0,
        "Mult_Macro": 1.0,
        "MTF_Corto": "NEUTRAL",
        "MTF_Largo": "NEUTRAL",
        "RVOL": 1.0,
        "Rango_ORB_%": 1.0,
        "Score_Total": score,
        "Acciones": "-",
        "SL": "-",
        "TP": "-",
        "Veredicto": ver,
        "Precio": px,
        "Setup": setup,
        "Score": score,
        "Impulso %": 50.0,
    }}
if step == 0:
    filas = [
        _fila("AAPL", "ESPERAR / NEUTRAL", 345.0),
        _fila("AMD", "ESPERAR / NEUTRAL", 210.0),
        _fila("NVDA", "ESPERAR / NEUTRAL", 140.0),
    ]
elif step == 1:
    # AAPL cambia a VENTA (sube a índice 0) y AMD cambia su etiqueta a COMPRA
    filas = [
        _fila("AAPL", "VENTA", 345.21, "RUPTURA", 8.0),
        _fila("AMD", "COMPRA", 211.50, "RUPTURA", 7.5),
        _fila("NVDA", "ESPERAR / NEUTRAL", 140.0),
    ]
elif step == 2:
    # NVDA pasa a VENTA (sube a índice 0) y AMD vuelve a ESPERAR / NEUTRAL
    filas = [
        _fila("NVDA", "VENTA", 139.0, "RUPTURA", 8.5),
        _fila("AAPL", "ESPERAR / NEUTRAL", 345.0),
        _fila("AMD", "ESPERAR / NEUTRAL", 210.5),
    ]
else:
    # AAPL sale del radar -> debe caer limpiamente al primer ticker disponible
    filas = [
        _fila("NVDA", "VENTA", 139.0, "RUPTURA", 8.5),
        _fila("AMD", "ESPERAR / NEUTRAL", 210.5),
    ]

cuadro_est = pd.DataFrame(filas)
cuadro_ind = pd.DataFrame([
    {{"Ticker": f["Ticker"], "Ind_Neto": 0.0, "Precio": f["Precio"]}}
    for f in filas
])
params = {{
    "marco": "5m",
    "capital": 25000.0,
    "riesgo_pct": 0.5,
    "ratio_rr": 2.0,
    "exposicion_max_pct": 50.0,
    "permitir_fraccionadas": False,
    "metodo_sl": "ATR + Piso mínimo",
    "mult_atr_sl": 1.5,
    "piso_sl_pct": 0.2,
    "modo_replay": True,
    "replay_operaciones_ficticias": True,
    "replay_ts_iso": idx[-1].isoformat(),
    "vistas": {{"ocultar_cuadro_ejecucion": True, "ocultar_favoritos": True}},
    "favoritos_ejecucion": [],
    "tickers": [f["Ticker"] for f in filas],
}}
TabDecisionView().render(
    params=params,
    datos_mtf=datos_mtf,
    cuadro_ind=cuadro_ind,
    cuadro_est=cuadro_est,
    posiciones_abiertas=[],
    datos_mtf_raw=datos_mtf,
)
resumen_port = PositionManager.resumir_portafolio(
    [], [], capital_cuenta=25000.0
)
TabPosicionesView().render(
    params=params,
    datos_mtf_raw=datos_mtf,
    cuadro_est=cuadro_est,
    evaluaciones_abiertas=[],
    posiciones_cerradas=[],
    resumen_portafolio=resumen_port,
    modo_replay=True,
    datos_mtf=datos_mtf,
    replay_ts_iso=idx[-1].isoformat(),
)
"""
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(
                os.environ,
                {
                    "TRADING_CONFIG_CSV": os.path.join(tmp, "cfg.csv"),
                    "TRADING_PRESETS_JSON": os.path.join(tmp, "presets.json"),
                    "TRADING_POSITIONS_JSON": os.path.join(tmp, "positions.json"),
                },
            ), patch.object(
                PositionManager,
                "ahora_ny",
                return_value=pd.Timestamp("2026-12-03 10:00", tz="America/New_York").to_pydatetime(),
            ):
                at = AppTest.from_string(app_src, default_timeout=25).run()
                self.assertEqual(len(at.exception), 0, f"Excepciones init: {list(at.exception)}")
                self.assertEqual(len(at.warning), 0)

                # Usuario elige AMD en ambos selectores
                at.selectbox(key="tab1_pos_rapida_ticker").set_value("AMD")
                at.selectbox(key="pos_alta_radar_ticker").set_value("AMD").run()
                self.assertEqual(len(at.exception), 0)
                self.assertEqual(at.selectbox(key="tab1_pos_rapida_ticker").value, "AMD")
                self.assertEqual(at.selectbox(key="pos_alta_radar_ticker").value, "AMD")

                # Paso 1: AAPL -> VENTA (índice 0) y AMD -> COMPRA (cambia su etiqueta)
                at.session_state["_test_step"] = 1
                at.run()
                self.assertEqual(len(at.exception), 0)
                sb1_s1 = at.selectbox(key="tab1_pos_rapida_ticker")
                sb5_s1 = at.selectbox(key="pos_alta_radar_ticker")
                self.assertEqual(sb1_s1.value, "AMD")
                self.assertEqual(sb5_s1.value, "AMD")
                self.assertTrue(sb1_s1.proto.set_value)
                self.assertEqual(sb1_s1.proto.raw_value, "AMD — COMPRA")
                self.assertTrue(sb5_s1.proto.set_value)
                self.assertEqual(sb5_s1.proto.raw_value, "AMD — COMPRA")

                # Paso 2: NVDA -> VENTA (índice 0) y AMD vuelve a ESPERAR / NEUTRAL
                at.session_state["_test_step"] = 2
                at.run()
                self.assertEqual(len(at.exception), 0)
                sb1_s2 = at.selectbox(key="tab1_pos_rapida_ticker")
                sb5_s2 = at.selectbox(key="pos_alta_radar_ticker")
                self.assertEqual(sb1_s2.value, "AMD")
                self.assertEqual(sb5_s2.value, "AMD")
                self.assertTrue(sb1_s2.proto.set_value)
                self.assertEqual(sb1_s2.proto.raw_value, "AMD — ESPERAR / NEUTRAL")
                self.assertTrue(sb5_s2.proto.set_value)
                self.assertEqual(sb5_s2.proto.raw_value, "AMD — ESPERAR / NEUTRAL")

                # Usuario cambia manualmente a AAPL -> debe respetarse
                at.selectbox(key="tab1_pos_rapida_ticker").set_value("AAPL")
                at.selectbox(key="pos_alta_radar_ticker").set_value("AAPL").run()
                self.assertEqual(at.selectbox(key="tab1_pos_rapida_ticker").value, "AAPL")
                self.assertEqual(at.selectbox(key="pos_alta_radar_ticker").value, "AAPL")

                # Paso 3: AAPL sale del radar -> fallback limpio al primero disponible (NVDA)
                at.session_state["_test_step"] = 3
                at.run()
                self.assertEqual(len(at.exception), 0)
                self.assertEqual(at.selectbox(key="tab1_pos_rapida_ticker").value, "NVDA")
                self.assertEqual(at.selectbox(key="pos_alta_radar_ticker").value, "NVDA")

    def test_salida_ts_ficticia_fuera_de_replay_y_cierre_eod_usan_ultima_vela_no_hoy(self):
        """
        Regresión: cerrar una posición ficticia manualmente (o en lote) con Replay desactivado
        en fin de semana debe registrar la fecha/hora de la última vela del activo (ej. viernes
        15:55 NY), NO la fecha/hora del reloj actual (domingo).
        """
        from streamlit.testing.v1 import AppTest
        import ui.market_service as ms

        pool = _crear_pool_sintetico_con_rebote_sl()
        ult_vela_aapl = pool["AAPL"]["5m"].index[-1].tz_convert("America/New_York").isoformat()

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
            pos_path = os.path.join(tmp, "positions.json")
            with patch.dict(
                os.environ,
                {
                    "TRADING_CONFIG_CSV": os.path.join(tmp, "cfg.csv"),
                    "TRADING_PRESETS_JSON": os.path.join(tmp, "presets.json"),
                    "TRADING_POSITIONS_JSON": pos_path,
                },
            ), patch.object(ms, "cargar_intradia_cacheado", side_effect=fake_intra), patch.object(
                ms, "cargar_diario_semanal_cacheado", side_effect=fake_diario
            ), patch.object(ms, "_verificar_ticker_en_yf", return_value=True), patch.object(
                PositionManager,
                "ahora_ny",
                return_value=pd.Timestamp("2026-12-06 21:30", tz="America/New_York").to_pydatetime(),
            ):
                p_fict = PositionManager.abrir_posicion(
                    ticker="AAPL",
                    direccion="LONG",
                    precio_entrada=220.0,
                    cantidad=5.0,
                    sl=210.0,
                    tp=250.0,
                    marco="5m",
                    entrada_ts="2026-12-04T10:00:00-05:00",
                    ficticia=True,
                )
                # 1) Cierre manual en UI con Replay OFF en domingo -> usa ult_vela_aapl, NO 2026-12-06
                at = AppTest.from_file(os.path.join(ROOT_DIR, "ui", "app.py"), default_timeout=25).run()
                self.assertEqual(len(at.exception), 0)
                at.selectbox(key="pos_gestion_sel_id").set_value(p_fict["id"]).run()
                at.button(key=f"btn_cerrar_pos_{p_fict['id']}").click().run()
                self.assertEqual(len(at.exception), 0)
                pos_post = PositionManager.cargar_posiciones()
                self.assertEqual(pos_post[0]["estado"], "CERRADA")
                self.assertEqual(pos_post[0]["salida_ts"], ult_vela_aapl)
                self.assertNotIn("2026-12-06", pos_post[0]["salida_ts"])

                # 2) Cierre masivo EOD de ficticias con salida_ts=None -> usa ultima_vela_ts
                p_fict2 = PositionManager.abrir_posicion(
                    ticker="AAPL",
                    direccion="LONG",
                    precio_entrada=220.0,
                    cantidad=5.0,
                    sl=210.0,
                    tp=250.0,
                    marco="5m",
                    entrada_ts="2026-12-04T10:00:00-05:00",
                    ficticia=True,
                )
                evs = PositionManager.evaluar_posiciones_abiertas(
                    PositionManager.cargar_posiciones(), pool
                )
                res_eod = PositionManager.cerrar_todas_posiciones_abiertas(
                    evs,
                    motivo_cierre="Cierre EOD",
                    salida_ts=None,
                    solo_ficticias=True,
                )
                self.assertEqual(res_eod["n_cerradas"], 1)
                self.assertEqual(res_eod["cerradas"][0]["salida_ts"], ult_vela_aapl)

    def test_radios_formularios_posicion_persisten_tras_recarga_f5(self):
        """
        Regresión: los radio buttons 'Origen de la entrada' y 'Definir tamaño por'
        en Registrar Nueva Posición (radar y manual) y en Registrar posición rápida
        desde el tablero deben conservar su valor tras una recarga F5 del navegador.
        """
        from streamlit.testing.v1 import AppTest

        app_src = f"""
import sys
sys.path.insert(0, {ROOT_DIR!r})
import pandas as pd
import streamlit as st
from positions_manager import PositionManager
from ui.tab_decision_view import TabDecisionView
from ui.tab_posiciones_view import TabPosicionesView

idx = pd.date_range("2026-12-03 09:30", periods=30, freq="5min", tz="America/New_York")
datos_mtf = {{"AAPL": {{"5m": pd.DataFrame({{"Open": 220.0, "High": 221.0, "Low": 219.0, "Close": 220.5, "Volume": 1000}}, index=idx)}}}}
cuadro_est = pd.DataFrame([{{
    "Ticker": "AAPL", "Est_Neto": 0.0, "Ind_Neto": 0.0, "Est_Pos": 0.0, "Est_Neg": 0.0, "Est_Neu": 100.0,
    "Confianza %": 50.0, "Alineacion": "NEUTRAL", "Flujo_Inst": 0.0, "Mult_Macro": 1.0,
    "MTF_Corto": "NEUTRAL", "MTF_Largo": "NEUTRAL", "RVOL": 1.0, "Rango_ORB_%": 1.0,
    "Score_Total": 0.0, "Acciones": "-", "SL": "-", "TP": "-",
    "Veredicto": "ESPERAR / NEUTRAL", "Precio": 220.5, "Setup": "NINGUNO", "Score": 0.0, "Impulso %": 50.0,
}}])
cuadro_ind = pd.DataFrame([{{"Ticker": "AAPL", "Ind_Neto": 0.0, "Precio": 220.5}}])
params = {{
    "marco": "5m", "capital": 25000.0, "riesgo_pct": 0.5, "ratio_rr": 2.0,
    "exposicion_max_pct": 50.0, "permitir_fraccionadas": False, "metodo_sl": "ATR + Piso mínimo",
    "mult_atr_sl": 1.5, "piso_sl_pct": 0.2, "modo_replay": True,
    "replay_operaciones_ficticias": True, "replay_ts_iso": idx[-1].isoformat(),
    "vistas": {{"ocultar_cuadro_ejecucion": True, "ocultar_favoritos": True}},
    "favoritos_ejecucion": [], "tickers": ["AAPL"],
}}
TabDecisionView().render(
    params=params, datos_mtf=datos_mtf, cuadro_ind=cuadro_ind, cuadro_est=cuadro_est,
    posiciones_abiertas=[], datos_mtf_raw=datos_mtf,
)
res_p = PositionManager.resumir_portafolio([], [], capital_cuenta=25000.0)
TabPosicionesView().render(
    params=params, datos_mtf_raw=datos_mtf, cuadro_est=cuadro_est,
    evaluaciones_abiertas=[], posiciones_cerradas=[], resumen_portafolio=res_p,
    modo_replay=True, datos_mtf=datos_mtf, replay_ts_iso=idx[-1].isoformat(),
)
"""
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(
                os.environ,
                {
                    "TRADING_CONFIG_CSV": os.path.join(tmp, "cfg.csv"),
                    "TRADING_PRESETS_JSON": os.path.join(tmp, "presets.json"),
                    "TRADING_POSITIONS_JSON": os.path.join(tmp, "positions.json"),
                },
            ), patch.object(
                PositionManager,
                "ahora_ny",
                return_value=pd.Timestamp("2026-12-03 10:00", tz="America/New_York").to_pydatetime(),
            ):
                # Sesión 1: usuario cambia todos los radios a Monto ($) y Entrada manual
                at1 = AppTest.from_string(app_src, default_timeout=20).run()
                self.assertEqual(len(at1.exception), 0)
                at1.radio(key="tab1_q_modo_tamano").set_value("Monto ($)").run()
                at1.radio(key="pos_rad_modo_tamano").set_value("Monto ($)").run()
                at1.radio(key="pos_modo_alta_radio").set_value("Entrada manual (ticker y fecha/hora)").run()
                at1.radio(key="pos_man_modo_tamano").set_value("Monto ($)").run()
                self.assertEqual(len(at1.exception), 0)

                qp_ui = str(at1.query_params["ui"][0] if isinstance(at1.query_params["ui"], list) else at1.query_params["ui"])
                self.assertIn("pma:1", qp_ui)
                self.assertIn("pmt:1", qp_ui)
                self.assertIn("prt:1", qp_ui)
                self.assertIn("t1t:1", qp_ui)

                # Sesión 2 (simula F5 completo con session_state vacío pero conservando query_params de la URL)
                at2 = AppTest.from_string(app_src, default_timeout=20)
                at2.query_params["ui"] = qp_ui
                at2.run()
                self.assertEqual(len(at2.exception), 0)
                self.assertEqual(at2.radio(key="tab1_q_modo_tamano").value, "Monto ($)")
                self.assertEqual(at2.radio(key="pos_modo_alta_radio").value, "Entrada manual (ticker y fecha/hora)")
                self.assertEqual(at2.radio(key="pos_man_modo_tamano").value, "Monto ($)")

                # Cambiar a Desde señal / radar tras F5 también recuerda Monto ($) en radar
                at2.radio(key="pos_modo_alta_radio").set_value("Desde señal / radar").run()
                self.assertEqual(len(at2.exception), 0)
                self.assertEqual(at2.radio(key="pos_rad_modo_tamano").value, "Monto ($)")

    def test_grafico_velas_muestra_solo_precio_y_lineas_horizontales_por_defecto(self):
        from ui.charts_view import IntradayChartsView

        pool = _crear_pool_sintetico_con_rebote_sl()
        df5 = pool["AAPL"]["5m"]
        fig = IntradayChartsView.graficar_velas_mtf(
            df5,
            "AAPL",
            "5m",
            orb_high=225.0,
            orb_low=218.0,
            posiciones_ticker=[
                {
                    "ticker": "AAPL",
                    "direccion": "LONG",
                    "precio_entrada": 220.0,
                    "sl": 217.0,
                    "tp": 226.0,
                    "ficticia": False,
                }
            ],
        )
        trazas = {t.name: t.visible for t in fig.data}
        # Precio y Volumen visibles por defecto
        self.assertIn(trazas["Precio"], (None, True))
        self.assertIn(trazas["Volumen"], (None, True))
        # Overlays y osciladores ocultos en leyenda por defecto (1 clic para activar)
        for nombre in (
            "VWAP",
            "VWAP +2σ",
            "VWAP -2σ",
            "EMA 9",
            "EMA 21",
            "SuperTrend (+)",
            "SuperTrend (-)",
            "Squeeze Mom",
            "Squeeze On/Off",
        ):
            self.assertEqual(
                trazas.get(nombre),
                "legendonly",
                f"La traza {nombre!r} debe iniciar en visible='legendonly'.",
            )
        # Líneas horizontales (ORB + posición) siguen activas en layout.shapes
        self.assertGreaterEqual(len(fig.layout.shapes), 5)


if __name__ == "__main__":
    unittest.main(verbosity=2)
