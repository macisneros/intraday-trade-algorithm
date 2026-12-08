import os
import tempfile
import unittest
from datetime import datetime
from unittest.mock import patch

import numpy as np
import pandas as pd
from streamlit.testing.v1 import AppTest

from positions_manager import PositionManager, TZ_NY
from signal_history import SignalHistoryManager
from ui.ticker_cache import (
    extraer_tickers_tabla,
    guardar_tickers_en_cache,
    obtener_tickers_cache,
)


def _df_velas_5m_sintetico(
    fecha: str = "2026-12-04",
    n_velas: int = 30,
    precio_base: float = 100.0,
    pendiente: float = 0.25,
) -> pd.DataFrame:
    idx = pd.date_range(
        f"{fecha} 09:30",
        periods=n_velas,
        freq="5min",
        tz="America/New_York",
    )
    closes = [round(precio_base + i * pendiente, 2) for i in range(n_velas)]
    df = pd.DataFrame(
        {
            "Open": [round(c - 0.1, 2) for c in closes],
            "High": [round(c + 0.3, 2) for c in closes],
            "Low": [round(c - 0.3, 2) for c in closes],
            "Close": closes,
            "Volume": [100_000 + i * 2_000 for i in range(n_velas)],
            "ATR": [1.2] * n_velas,
            "ATR_14": [1.2] * n_velas,
            "VWAP": [round(c - 0.2, 2) for c in closes],
            "EMA_9": [round(c - 0.1, 2) for c in closes],
            "EMA_21": [round(c - 0.2, 2) for c in closes],
        },
        index=idx,
    )
    df["Fecha"] = df.index.date
    return df


def _datos_mtf_demo(tickers=("SPY", "NVDA", "AAPL", "MSFT")) -> dict:
    datos = {}
    for i, tk in enumerate(tickers):
        df5 = _df_velas_5m_sintetico(
            fecha="2026-12-04",
            n_velas=30,
            precio_base=100.0 + i * 50.0,
            pendiente=0.35 if i % 2 == 0 else -0.25,
        )
        datos[tk] = {
            "5m": df5,
            "15m": df5.iloc[::3].copy(),
            "1h": df5.iloc[::12].copy(),
            "4h": df5.iloc[::12].copy(),
            "1D": df5.iloc[[-1]].copy(),
            "1W": df5.iloc[[-1]].copy(),
        }
    return datos


def _esperar_grabacion_retro_fondo(at, limite_seg: float = 30.0):
    """La grabación al salir de Replay corre en segundo plano: esperar a que termine y redibujar."""
    import time as _t
    from ui import retro_background

    fin = _t.time() + limite_seg
    while retro_background.hay_trabajo_en_curso() and _t.time() < fin:
        _t.sleep(0.1)
    return at.run()


def _cuadros_sinteticos(tickers=("SPY", "NVDA", "AAPL", "MSFT"), veredicto_map=None):
    veredicto_map = veredicto_map or {
        "SPY": "NEUTRAL",
        "NVDA": "COMPRA",
        "AAPL": "VENTA",
        "MSFT": "NEUTRAL",
    }
    filas_est = []
    filas_ind = []
    for i, tk in enumerate(tickers):
        px = 100.0 + i * 50.0
        ver = veredicto_map.get(tk, "NEUTRAL")
        filas_est.append(
            {
                "Ticker": tk,
                "Marco": "5m",
                "E1_ORB": "LONG" if ver == "COMPRA" else "NEUTRAL",
                "E2_VWAP": "LONG" if ver == "COMPRA" else "SHORT",
                "E3_ST": "NEUTRAL",
                "E4_SQZ": "NEUTRAL",
                "E5_VOL": "NEUTRAL",
                "E6_PB": "NEUTRAL",
                "Est_Neto": 3 if ver == "COMPRA" else (-3 if ver == "VENTA" else 0),
                "Ind_Neto": 2 if ver == "COMPRA" else (-2 if ver == "VENTA" else 0),
                "Flujo_Inst": 1.0,
                "Sesgo": 1.0 if ver == "COMPRA" else 0.0,
                "Score_Total": 7.5 if ver == "COMPRA" else (-7.5 if ver == "VENTA" else 1.0),
                "Confluencia": 7.5 if ver == "COMPRA" else (-7.5 if ver == "VENTA" else 1.0),
                "Regimen": "TENDENCIA",
                "Setup": "Pullback VWAP",
                "Ext_ATR": 0.4,
                "Espacio": "Libre",
                "Impulso": "Fuerte",
                "RVOL": 1.8,
                "Rango_ORB_%": 0.6,
                "ATR": 1.5,
                "MTF_Corto": "Alineado",
                "MTF_Largo": "Alineado",
                "Mult_Macro": 1.0,
                "Acciones": 10,
                "Inversion_USD": px * 10,
                "SL": round(px - 2.0, 2) if ver != "VENTA" else round(px + 2.0, 2),
                "TP": round(px + 4.0, 2) if ver != "VENTA" else round(px - 4.0, 2),
                "Riesgo_USD": 20.0,
                "Veredicto": ver,
            }
        )
        filas_ind.append(
            {
                "Ticker": tk,
                "Marco": "5m",
                "Hora_NY": "10:00",
                "Precio": px,
                "Volumen": 150000,
                "VWAP": px - 0.5,
                "ATR": 1.5,
                "Ext_ATR": 0.4,
                "EMA_9": px - 0.2,
                "EMA_21": px - 0.4,
                "SuperTrend": "ALCISTA",
                "I1_EMA": "ALCISTA",
                "I2_ADX": "ALCISTA",
                "I3_RSI": "NEUTRAL",
                "I4_BB": "NEUTRAL",
                "BB_%B": 0.5,
                "RSI_Val": 55.0,
                "ADX_Val": 24.0,
                "Plus_DI": 26.0,
                "Minus_DI": 14.0,
                "CHOP_14": 42.0,
                "ER_10": 0.65,
                "Cierre_Vela_%": 80.0,
                "CMF_Val": 0.12,
                "Alpha_%": 0.4,
                "Ind_Neto": 2,
                "Impulso": "Fuerte",
                "Regimen": "TENDENCIA",
                "Espacio": "Libre",
            }
        )
    return pd.DataFrame(filas_ind), pd.DataFrame(filas_est)


class TestNuevosRequerimientosRetroHorarioCache(unittest.TestCase):
    def test_grabacion_retrospectiva_logica_pura_y_dedup_compartida(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            csv_path = os.path.join(tmpdir, "senales.csv")
            datos_raw = _datos_mtf_demo(("SPY", "NVDA", "AAPL"))
            instantes = list(datos_raw["NVDA"]["5m"].index)

            def fake_recortar(d_raw, ts_iso, marco_activo="5m"):
                ts_c = pd.Timestamp(ts_iso).tz_convert("America/New_York")
                out = {}
                for tk, info in d_raw.items():
                    df5 = info["5m"]
                    sub = df5[df5.index <= ts_c]
                    if not sub.empty:
                        out[tk] = {"5m": sub}
                return out

            def fake_eval(params, datos_mtf):
                ts_ult = datos_mtf["NVDA"]["5m"].index[-1]
                # NVDA da COMPRA a las 09:40; AAPL da VENTA a las 09:50; SPY da COMPRA a las 10:05
                v_map = {"SPY": "NEUTRAL", "NVDA": "NEUTRAL", "AAPL": "NEUTRAL"}
                hhmm = ts_ult.strftime("%H:%M")
                if hhmm == "09:40":
                    v_map["NVDA"] = "COMPRA"
                elif hhmm == "09:50":
                    v_map["AAPL"] = "VENTA"
                elif hhmm == "10:05":
                    v_map["SPY"] = "COMPRA"
                ind, est = _cuadros_sinteticos(("SPY", "NVDA", "AAPL"), v_map)
                return None, ind, est

            with patch.dict(os.environ, {"TRADING_SIGNALS_CSV": csv_path}):
                # 1) Seleccionar instantes con límite de fin (09:35 a 09:55)
                res = SignalHistoryManager.ejecutar_barrido_retrospectivo(
                    instantes=instantes,
                    datos_mtf_raw=datos_raw,
                    marco="5m",
                    params={},
                    desde_ts_iso=instantes[1].isoformat(),  # 09:35
                    hasta_ts_iso=instantes[5].isoformat(),  # 09:55
                    incluir_desde=True,
                    recortador_fn=fake_recortar,
                    evaluador_fn=fake_eval,
                )
                self.assertEqual(res["velas_evaluadas"], 5)
                self.assertEqual(res["senales_nuevas"], 2)

                hist = SignalHistoryManager.cargar_historial()
                self.assertEqual(len(hist), 2)
                self.assertTrue((hist["origen"] == "Retrospectiva").all())
                self.assertEqual(set(hist["ticker"]), {"NVDA", "AAPL"})
                # SPY (10:05) NO debió grabarse porque fin era 09:55
                self.assertNotIn("SPY", set(hist["ticker"]))

                # 2) Deduplicación compartida: intentar grabar NVDA COMPRA "En vivo" mismo día -> NO duplica
                ind_dup, est_dup = _cuadros_sinteticos(
                    ("SPY", "NVDA", "AAPL"),
                    {"SPY": "NEUTRAL", "NVDA": "COMPRA", "AAPL": "NEUTRAL"},
                )
                n_dup = SignalHistoryManager.registrar_senales_desde_cuadro(
                    cuadro_est=est_dup,
                    marco="5m",
                    datos_mtf=fake_recortar(datos_raw, instantes[2].isoformat()),
                    cuadro_ind=ind_dup,
                    grabar_activo=True,
                    origen="En vivo",
                )
                self.assertEqual(n_dup, 0)
                self.assertEqual(len(SignalHistoryManager.cargar_historial()), 2)

                # 3) Continuar barrido sin fin desde 09:55 (exclusivo) hasta el presente -> captura SPY a las 10:05
                res2 = SignalHistoryManager.ejecutar_barrido_retrospectivo(
                    instantes=instantes,
                    datos_mtf_raw=datos_raw,
                    marco="5m",
                    params={},
                    desde_ts_iso=instantes[5].isoformat(),
                    hasta_ts_iso=None,
                    incluir_desde=False,
                    recortador_fn=fake_recortar,
                    evaluador_fn=fake_eval,
                )
                self.assertEqual(res2["senales_nuevas"], 1)
                hist2 = SignalHistoryManager.cargar_historial()
                self.assertEqual(set(hist2["ticker"]), {"NVDA", "AAPL", "SPY"})
                self.assertTrue((hist2["origen"] == "Retrospectiva").all())

    def test_validacion_horario_mercado_backend(self):
        # Sábado -> fuera de mercado
        st_sab = PositionManager.evaluar_horario_mercado_ny("2026-12-05T11:00:00-05:00")
        self.assertFalse(st_sab["en_horario_regular"])
        self.assertTrue(st_sab["es_fin_de_semana"])

        # Viernes pre-market 08:00 NY -> fuera de horario regular
        st_pre = PositionManager.evaluar_horario_mercado_ny("2026-12-04T08:00:00-05:00")
        self.assertFalse(st_pre["en_horario_regular"])
        self.assertFalse(st_pre["es_fin_de_semana"])

        # Viernes sesión regular 10:30 NY -> dentro de horario regular
        st_ok = PositionManager.evaluar_horario_mercado_ny("2026-12-04T10:30:00-05:00")
        self.assertTrue(st_ok["en_horario_regular"])

        with tempfile.TemporaryDirectory() as tmpdir:
            pos_path = os.path.join(tmpdir, "pos.json")
            with patch.dict(os.environ, {"TRADING_POSITIONS_JSON": pos_path}):
                # Sin permitir_fuera_mercado rechaza sábado y pre-market con horario_extendido=False
                with self.assertRaises(ValueError):
                    PositionManager.abrir_posicion(
                        ticker="NVDA",
                        direccion="LONG",
                        precio_entrada=100.0,
                        cantidad=5,
                        entrada_ts="2026-12-05T11:00:00-05:00",
                        horario_extendido=False,
                        permitir_fuera_mercado=False,
                    )
                with self.assertRaises(ValueError):
                    PositionManager.abrir_posicion(
                        ticker="NVDA",
                        direccion="LONG",
                        precio_entrada=100.0,
                        cantidad=5,
                        entrada_ts="2026-12-04T08:00:00-05:00",
                        horario_extendido=False,
                        permitir_fuera_mercado=False,
                    )
                # Con permitir_fuera_mercado=True permite sábado y pre/post-market
                p_sab = PositionManager.abrir_posicion(
                    ticker="NVDA",
                    direccion="LONG",
                    precio_entrada=100.0,
                    cantidad=5,
                    entrada_ts="2026-12-05T11:00:00-05:00",
                    horario_extendido=False,
                    permitir_fuera_mercado=True,
                )
                self.assertEqual(p_sab["ticker"], "NVDA")

    def test_ticker_cache_helpers(self):
        df = pd.DataFrame({"Ticker": ["nvda", "AAPL", "NVDA", "MSFT", "TSLA"]})
        self.assertEqual(extraer_tickers_tabla(df), ["NVDA", "AAPL", "MSFT", "TSLA"])
        self.assertEqual(extraer_tickers_tabla(df, limite_n=2), ["NVDA", "AAPL"])
        ss = {}
        guardar_tickers_en_cache(["aapl", "msft", "AAPL"], origen="test", session_state=ss)
        self.assertEqual(obtener_tickers_cache(ss), ["AAPL", "MSFT"])

    def test_flujo_ui_completo_retro_horario_scanner_tab3_y_cache(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg_path = os.path.join(tmpdir, "cfg.csv")
            pres_path = os.path.join(tmpdir, "presets.json")
            pos_path = os.path.join(tmpdir, "pos.json")
            sig_path = os.path.join(tmpdir, "senales.csv")

            from replay_engine import obtener_instantes_disponibles

            datos_raw = _datos_mtf_demo(("SPY", "NVDA", "AAPL", "MSFT"))
            instantes = obtener_instantes_disponibles(
                datos_raw, marco="5m", tickers=["SPY", "NVDA", "AAPL", "MSFT"]
            )
            # instantes[0]=10:45, [1]=10:50, [2]=10:55, [3]=11:00, [4]=11:05, [5]=11:10, [6]=11:15, [8]=11:25
            h_antes = instantes[0].strftime("%H:%M")     # 10:45 (antes del inicio)
            h_inicio = instantes[2].strftime("%H:%M")    # 10:55 (inicio grabación)
            h_fut_ok = instantes[5].strftime("%H:%M")    # 11:10 (dentro del límite fin)
            h_fin_lim = instantes[6].strftime("%H:%M")   # 11:15 (límite fin opcional)
            h_post_fin = instantes[8].strftime("%H:%M")  # 11:25 (después del límite fin)

            def fake_obtener_datos(params, extra_tickers=None):
                import time as _time
                from sync_scheduler import calcular_slot_sincronizacion

                ahora_ep = _time.time()
                tks_req = list(
                    dict.fromkeys(
                        ["SPY", "NVDA", "AAPL", "MSFT"]
                        + [str(t).strip().upper() for t in (params.get("tickers") or []) if str(t).strip()]
                        + [str(t).strip().upper() for t in (extra_tickers or []) if str(t).strip()]
                    )
                )
                return _datos_mtf_demo(tuple(tks_req)), {
                    "descargado_en_epoch": ahora_ep,
                    "ultima_vela_spy": "2026-12-04 11:55 NY",
                    "slot_sync": calcular_slot_sincronizacion(ahora_ep, intervalo_seg=300, buffer_seg=15),
                    "intervalo_seg": 300,
                    "buffer_seg": 15,
                    "intento_sync": 0,
                    "max_reintentos": 3,
                    "proximo_reintento_ts": None,
                    "frescura": {"mercado_abierto": True, "datos_retrasados": False},
                    "solo_velas_cerradas": True,
                }

            def fake_construir_tableros(params, datos_mtf):
                tks_en_d = tuple(datos_mtf.keys()) if isinstance(datos_mtf, dict) else ("SPY", "NVDA", "AAPL", "MSFT")
                tk_ref = "NVDA" if "NVDA" in datos_mtf else tks_en_d[0]
                ts_ult = datos_mtf[tk_ref]["5m"].index[-1]
                hhmm = ts_ult.strftime("%H:%M")
                v_map = {tk: "NEUTRAL" for tk in tks_en_d}
                if hhmm == h_antes and "NVDA" in v_map:
                    v_map["NVDA"] = "COMPRA"
                elif hhmm == h_inicio and "AAPL" in v_map:
                    v_map["AAPL"] = "VENTA"
                elif hhmm == h_fut_ok and "MSFT" in v_map:
                    v_map["MSFT"] = "COMPRA"
                elif hhmm == h_post_fin and "SPY" in v_map:
                    v_map["SPY"] = "COMPRA"
                ind, est = _cuadros_sinteticos(tks_en_d, v_map)
                return None, ind, est

            # Simular sábado fuera de mercado para validar el checkbox de operación fuera de mercado
            sabado_ny = datetime(2026, 12, 5, 11, 0, tzinfo=TZ_NY)

            env_patch = {
                "TRADING_CONFIG_CSV": cfg_path,
                "TRADING_PRESETS_JSON": pres_path,
                "TRADING_POSITIONS_JSON": pos_path,
                "TRADING_SIGNALS_CSV": sig_path,
            }
            import ui.market_service as ms
            from ui.notifications_ntfy import NtfyNotifier
            from ui.state_manager import IntradayStateManager

            with (
                patch.dict(os.environ, env_patch),
                patch.object(
                    ms.MarketDataService,
                    "obtener_datos_mtf_con_meta",
                    side_effect=fake_obtener_datos,
                ),
                patch.object(
                    ms.MarketDataService,
                    "construir_advisor_y_tableros",
                    side_effect=fake_construir_tableros,
                ),
                patch.object(ms, "_verificar_ticker_en_yf", return_value=True),
                patch.object(NtfyNotifier, "enviar", return_value=False),
                patch.object(PositionManager, "ahora_ny", return_value=sabado_ny),
            ):
                cfg_base = IntradayStateManager._valores_por_defecto()
                cfg_base["tickers"] = ["SPY", "NVDA", "AAPL", "MSFT"]
                IntradayStateManager.guardar_configuracion(cfg_base)

                app_path = os.path.abspath(
                    os.path.join(os.path.dirname(__file__), "..", "ui", "app.py")
                )
                at = AppTest.from_file(app_path, default_timeout=45).run()
                self.assertEqual(len(at.exception), 0, f"Excepciones: {at.exception}")

                # --- A) Toggle retrospectiva deshabilitado fuera de Replay ---
                self.assertTrue(at.sidebar.toggle(key="toggle_grabar_retrospectiva").disabled)
                self.assertFalse(at.sidebar.toggle(key="toggle_grabar_retrospectiva").value)

                # --- B) Validación fuera de horario de mercado en Tab 1 (sábado) ---
                self.assertTrue(
                    at.button(key="btn_tab1_tomar_posicion").disabled,
                    "Fuera de horario de mercado el botón de tomar posición debe estar deshabilitado.",
                )
                tk_tab1 = str(at.session_state["tab1_pos_rapida_ticker"])
                at.checkbox(key=f"tab1_fuera_mercado_{tk_tab1}").set_value(True).run()
                self.assertFalse(
                    at.button(key="btn_tab1_tomar_posicion").disabled,
                    "Al marcar Habilitar operación fuera de mercado debe habilitarse el botón.",
                )

                # --- C) Memoria caché de tickers: guardar Primeros 2 desde Cuadro Detallado y cargar en inputs ---
                btn_save = at.button(key="btn_cache_save_tab1_ejecucion")
                self.assertIn("cargar tickers a memoria cach", btn_save.help.lower())
                at.selectbox(key="tc_cache_modo_tab1_ejecucion").set_value("Primeros N").run()
                at.number_input(key="tc_cache_n_tab1_ejecucion").set_value(2).run()
                at.button(key="btn_cache_save_tab1_ejecucion").click().run()
                self.assertEqual(len(at.exception), 0)
                self.assertEqual(len(at.session_state["tickers_memoria_cache"]), 2)
                cache_esp = list(at.session_state["tickers_memoria_cache"])

                # Cargar desde caché en Favoritos y Pre-Market
                btn_load_fav = at.button(key="btn_cache_load_favoritos")
                self.assertIn("cargar tickers desde cach", btn_load_fav.help.lower())
                btn_load_fav.click().run()
                self.assertEqual(
                    list(at.session_state["multiselect_favoritos_ejecucion"]),
                    cache_esp,
                )

                at.button(key="btn_cache_load_premarket_extra").click().run()
                self.assertEqual(
                    at.session_state["premarket_tickers_extra"],
                    ", ".join(cache_esp),
                )

                # --- D) Grabación retrospectiva en Replay + aviso scanner horario de mercado ---
                # Dejar 'Grabar señales en vivo' encendido antes de entrar a Replay para verificar que se conserva
                at.sidebar.toggle(key="toggle_grabar_senales").set_value(True).run()
                self.assertTrue(at.session_state["toggle_grabar_senales"])

                # Entrar a Modo Replay en h_inicio (10:55 NY, horario regular de mercado!)
                at.session_state["replay_ts_iso"] = instantes[2].isoformat()
                at.sidebar.toggle(key="toggle_modo_replay").set_value(True).run()
                self.assertEqual(len(at.exception), 0)
                self.assertFalse(at.sidebar.toggle(key="toggle_grabar_retrospectiva").disabled)

                # Aviso en scanner de horario de mercado + incluir pre y post market (horario_extendido=False)
                warns_main = [str(w.value) for w in at.main.warning]
                self.assertTrue(
                    any("horario de mercado" in w.lower() and "pre y post-market" in w.lower() for w in warns_main),
                    f"Debe mostrar aviso de horario de mercado y pre/post-market en el escáner. Avisos: {warns_main}",
                )

                # Activar grabación retrospectiva en h_inicio -> graba AAPL VENTA (vela inicial)
                at.sidebar.toggle(key="toggle_grabar_retrospectiva").set_value(True).run()
                self.assertEqual(len(at.exception), 0)
                hist_ini = SignalHistoryManager.cargar_historial()
                self.assertEqual(set(hist_ini["ticker"]), {"AAPL"})
                self.assertTrue((hist_ini["origen"] == "Retrospectiva").all())

                # Definir fin de grabación en h_fin_lim (11:15)
                at.sidebar.checkbox(key="chk_retro_definir_fin").set_value(True).run()
                at.sidebar.selectbox(key="retro_fin_hora_sel").set_value(h_fin_lim).run()

                # Retroceder a h_antes (10:45, anterior al inicio 10:55, donde NVDA daría COMPRA) -> NO debe grabar NVDA!
                at.sidebar.selectbox(key="replay_hora_sel").set_value(h_antes).run()
                self.assertEqual(len(at.exception), 0)
                self.assertNotIn("NVDA", set(SignalHistoryManager.cargar_historial()["ticker"]))

                # Salir de Modo Replay estando en h_antes (anterior al inicio):
                # debe barrer desde max_ts (10:55) hasta fin definido (11:15) -> graba MSFT (11:10),
                # NO graba NVDA (10:45) ni SPY (11:25), apaga toggle retrospectivo y conserva toggle en vivo ON!
                at.sidebar.button(key="btn_replay_live").click().run()
                _esperar_grabacion_retro_fondo(at)
                self.assertEqual(len(at.exception), 0)
                hist_fin = SignalHistoryManager.cargar_historial()
                self.assertEqual(set(hist_fin["ticker"]), {"AAPL", "MSFT"})
                self.assertTrue((hist_fin["origen"] == "Retrospectiva").all())
                self.assertFalse(at.sidebar.toggle(key="toggle_grabar_retrospectiva").value)
                self.assertTrue(
                    at.sidebar.toggle(key="toggle_grabar_senales").value,
                    "Debe conservar el estado previo de 'Grabar señales en vivo' al salir de Replay.",
                )

                # --- E) Detener grabación retrospectiva en Replay y luego salir -> NO barre hasta el presente ---
                at.session_state["replay_ts_iso"] = instantes[6].isoformat()  # 11:15
                at.sidebar.toggle(key="toggle_modo_replay").set_value(True).run()
                at.sidebar.toggle(key="toggle_grabar_retrospectiva").set_value(True).run()
                # Apagar grabación retrospectiva antes de salir de Replay
                at.sidebar.toggle(key="toggle_grabar_retrospectiva").set_value(False).run()
                # Apagar también en vivo para que al salir a vivo no grabe la última vela en vivo
                at.session_state["toggle_grabar_senales"] = False
                at.sidebar.button(key="btn_replay_live").click().run()
                _esperar_grabacion_retro_fondo(at)
                self.assertEqual(len(at.exception), 0)
                # SPY (11:25) NO debió grabarse porque se detuvo la grabación retrospectiva en Replay
                self.assertNotIn("SPY", set(SignalHistoryManager.cargar_historial()["ticker"]))

                # --- F) Salir de Replay SIN fin definido -> barre hasta el presente y captura SPY (11:25) ---
                at.session_state["replay_ts_iso"] = instantes[6].isoformat()  # 11:15
                at.sidebar.toggle(key="toggle_modo_replay").set_value(True).run()
                at.sidebar.toggle(key="toggle_grabar_retrospectiva").set_value(True).run()
                at.sidebar.button(key="btn_replay_live").click().run()
                _esperar_grabacion_retro_fondo(at)
                self.assertEqual(len(at.exception), 0)
                self.assertIn("SPY", set(SignalHistoryManager.cargar_historial()["ticker"]))


if __name__ == "__main__":
    unittest.main()
