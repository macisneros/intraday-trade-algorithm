"""🧮 Confluencia de criptos y divisas: su E1, su VWAP, su volumen relativo, E5 y el CMF; las acciones, como siempre."""
import unittest

import numpy as np
import pandas as pd

from intraday_advisor import MultiTimeframeIntradayAdvisor
from market_data import YFinanceMultiTimeframeHandler as H
from nucleo import pares


def _velas(inicio: str, n: int, freq: str, volumen=1.0, tz="America/New_York") -> pd.DataFrame:
    idx = pd.date_range(inicio, periods=n, freq=freq, tz=tz)
    base = 100 + np.sin(np.arange(n) / 5.0)
    vol = volumen(idx) if callable(volumen) else np.full(n, float(volumen))
    return pd.DataFrame({"Open": base, "High": base + 0.5, "Low": base - 0.5, "Close": base + 0.1, "Volume": vol}, index=idx)


class TestConfluenciaPares(unittest.TestCase):
    def test_ajustes_por_clase(self):
        base = {"ruptura_canal": False, "vwap_dia_propio": False, "sesion_dia_propio": False, "rvol_por_tipo_dia": False, "voto_volumen": True, "flujo_cmf": True}
        self.assertEqual(pares.confluencia(""), base)
        # Índices: la ruptura de las 09:30, pero su VWAP y su sesión empiezan con su día.
        self.assertEqual(pares.confluencia(pares.INDICE), {**base, "vwap_dia_propio": True, "sesion_dia_propio": True})
        # Materias primas, todas sus clases: además, la ruptura del canal.
        for cls in (pares.MATERIA, "granos", "cafe", "ganado"):
            self.assertEqual(pares.confluencia(cls), {**base, "ruptura_canal": True, "vwap_dia_propio": True, "sesion_dia_propio": True})
        self.assertTrue(all(pares.confluencia(pares.CRIPTO)[k] for k in ("ruptura_canal", "vwap_dia_propio", "rvol_por_tipo_dia", "voto_volumen", "flujo_cmf")))
        div = pares.confluencia(pares.DIVISA)
        self.assertEqual((div["ruptura_canal"], div["vwap_dia_propio"], div["rvol_por_tipo_dia"], div["voto_volumen"], div["flujo_cmf"]), (True, True, False, False, False))

    def test_el_asesor_de_cada_activo(self):
        a = MultiTimeframeIntradayAdvisor()
        self.assertIs(a.para("AAPL"), a)
        eur, btc, nas = a.para("EURUSD=X"), a.para("BTC-USD"), a.para("NAS100")
        self.assertEqual((eur.ruptura_por_canal, eur.voto_volumen, eur.flujo_cmf), (True, False, False))
        self.assertEqual((btc.ruptura_por_canal, btc.voto_volumen, btc.flujo_cmf), (True, True, True))
        self.assertEqual((nas.ruptura_por_canal, nas.voto_volumen, nas.flujo_cmf), (False, True, True))
        oro = a.para("XAUUSD")
        self.assertEqual((oro.ruptura_por_canal, oro.voto_volumen, oro.flujo_cmf), (True, True, True))

    def test_vwap_de_una_divisa_empieza_con_su_dia(self):
        # De las 17:00 a las 21:00 NY: el día de Londres empieza a las 19:00 NY (en invierno).
        df = _velas("2026-12-21 17:00", 48, "5min")
        divisa = H._calcular_indicadores(df, 78, True, clase=pares.DIVISA)
        accion = H._calcular_indicadores(df, 78, True)
        tp = (df["High"] + df["Low"] + df["Close"]) / 3.0
        t = pd.Timestamp("2026-12-21 19:00", tz="America/New_York")
        self.assertAlmostEqual(divisa.loc[t, "VWAP"], tp.loc[t])
        self.assertNotAlmostEqual(accion.loc[t, "VWAP"], tp.loc[t])
        # Lo demás no cambia.
        pd.testing.assert_series_equal(divisa["EMA_9"], accion["EMA_9"])

    def test_un_indice_empieza_su_dia_a_las_18(self):
        df = _velas("2026-12-21 16:00", 72, "5min", volumen=lambda i: 1000 + np.arange(len(i)))
        nas = H._calcular_indicadores(df, 78, True, clase=pares.INDICE)
        tp = (df["High"] + df["Low"] + df["Close"]) / 3.0
        t = pd.Timestamp("2026-12-21 18:00", tz="America/New_York")
        self.assertAlmostEqual(nas.loc[t, "VWAP"], tp.loc[t])
        self.assertEqual(nas.loc[t, "Dia_Propio"], pd.Timestamp("2026-12-22").date())
        self.assertEqual(nas.attrs["clase"], pares.INDICE)
        # Lo que se movió en la sesión, desde las 18:00.
        desde_18 = nas[nas.index >= t]
        esperado = desde_18["Close"].iloc[-1] / desde_18["Open"].iloc[0] - 1
        self.assertAlmostEqual(MultiTimeframeIntradayAdvisor._retorno_sesion_hoy(nas), esperado)

    def test_las_acciones_salen_igual(self):
        df = _velas("2026-12-14 09:30", 400, "5min", volumen=lambda i: 1000 + 10 * np.arange(len(i)))
        pd.testing.assert_frame_equal(H._calcular_indicadores(df, 78, True), H._calcular_indicadores(df, 78, True, clase=""))
        self.assertNotIn("Dia_Propio", H._calcular_indicadores(df, 78, True).columns)

    def test_cripto_compara_el_fin_de_semana_con_el_fin_de_semana(self):
        # Velas diarias: el fin de semana se mueve la mitad.
        df = _velas("2026-09-07", 120, "D", volumen=lambda i: np.where(i.weekday >= 5, 500.0, 1000.0))
        cripto = H._calcular_indicadores(df, 20, False, clase=pares.CRIPTO)
        accion = H._calcular_indicadores(df, 20, False)
        sabado = cripto.index[(cripto.index.weekday == 5)][-1]
        self.assertAlmostEqual(cripto.loc[sabado, "RVOL"], 1.0)
        self.assertLess(accion.loc[sabado, "RVOL"], 0.7)


if __name__ == "__main__":
    unittest.main()
