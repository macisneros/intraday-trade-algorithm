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
from nucleo.notificador_ntfy import NtfyNotifierBase as NtfyNotifier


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

    def test_ntfy_posiciones_deduplicado(self):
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
            with patch("nucleo.ntfy_transporte.requests.post", side_effect=fake_post_lento):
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

                # 4) Notificador ntfy ignora posiciones ficticias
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

if __name__ == "__main__":
    unittest.main(verbosity=2)
