import os
import tempfile
import unittest
from datetime import datetime
from unittest.mock import patch

import numpy as np
import pandas as pd

from positions_manager import PositionManager, TZ_NY
from signal_history import SignalHistoryManager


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

if __name__ == "__main__":
    unittest.main()
