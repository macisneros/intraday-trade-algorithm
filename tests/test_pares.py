"""💱 Criptos y divisas: su vela en curso y las velas que faltan con la bolsa cerrada."""
from __future__ import annotations

import unittest
from unittest.mock import patch

import pandas as pd

from nucleo import pares, vela_fantasma as vf
from test_vela_fantasma_dias import _ConCalendario, _activo, _t, _velas

BTC, EUR = pares.CRIPTO, pares.DIVISA


def _intradia(desde: str, hasta: str, precio: float = 100.0) -> dict:
    """Velas de 5m de una cripto, a todas horas, y las de los otros marcos que salen de ellas."""
    idx = pd.date_range(_t(desde), _t(hasta), freq="5min")
    df5 = _velas(idx, [precio] * len(idx))
    return {"5m": df5, **dict(zip(("15m", "1h", "4h"), vf._Velas.velas_mayores(df5, BTC)))}


class TestClase(unittest.TestCase):
    def test_que_es_cada_activo(self) -> None:
        for tk, espera in (("BTC-USD", BTC), ("eth-btc", BTC), ("EURUSD=X", EUR), ("JPY=X", EUR),
                           ("BRK-B", ""), ("SPY", ""), ("IBIT", ""), ("GC=F", ""), ("", "")):
            self.assertEqual(pares.clase(tk), espera, tk)


class TestVelaEnCurso(_ConCalendario):
    def _inicio(self, marco, ahora, clase, extendido=False):
        return vf.inicio_vela(_t("2026-12-22"), marco, _t(ahora), extendido, clase)

    def test_en_festivo_y_tras_un_cierre_temprano(self) -> None:
        self.assertEqual(self._inicio("5m", "2026-12-25 11:57", BTC)[0], _t("2026-12-25 11:55"))
        # Sus velas empiezan a las horas en punto, no a las y media.
        self.assertEqual(self._inicio("1h", "2026-12-24 14:40", BTC)[0], _t("2026-12-24 14:00"))
        self.assertEqual(self._inicio("4h", "2026-12-25 03:10", BTC)[0], _t("2026-12-25 03:00"))
        self.assertIsNone(self._inicio("5m", "2026-12-25 11:57", "")[0])
        self.assertIsNone(self._inicio("1h", "2026-12-24 14:40", "")[0])
        # El cierre temprano de la bolsa no le corta la vela.
        self.assertEqual(vf.fin_vela(_t("2026-12-24 12:00"), "1h", False, BTC), _t("2026-12-24 13:00"))
        self.assertEqual(vf.fin_vela(_t("2026-12-24 12:30"), "1h", False), _t("2026-12-24 13:00"))
        self.assertEqual(vf.fin_vela(_t("2026-12-24 15:00"), "1h", False, BTC), _t("2026-12-24 16:00"))

    def test_fin_de_semana_y_de_noche(self) -> None:
        sabado = "2026-12-26 11:02"
        self.assertEqual(self._inicio("15m", sabado, BTC)[0], _t("2026-12-26 11:00"))
        self.assertIsNone(self._inicio("15m", sabado, EUR)[0])
        self.assertEqual(self._inicio("5m", "2026-12-25 21:02", BTC)[0], _t("2026-12-25 21:00"))
        # Las divisas paran del viernes al domingo a las 17:00.
        self.assertIsNotNone(self._inicio("5m", "2026-12-18 16:58", EUR)[0])
        self.assertIsNone(self._inicio("5m", "2026-12-18 17:02", EUR)[0])
        self.assertIsNotNone(self._inicio("5m", "2026-12-20 17:02", EUR)[0])
        self.assertEqual(self._inicio("5m", "2026-12-25 19:02", BTC, True)[0], _t("2026-12-25 19:00"))

    def test_1d_y_1w_a_cualquier_hora(self) -> None:
        # Su vela diaria en Yahoo va por el día UTC: a las 19:00 de Nueva York empieza la siguiente.
        self.assertEqual(self._inicio("1D", "2026-12-25 03:00", BTC)[0], _t("2026-12-25"))
        self.assertEqual(self._inicio("1D", "2026-12-25 18:59", BTC)[0], _t("2026-12-25"))
        self.assertEqual(self._inicio("1D", "2026-12-25 19:00", BTC)[0], _t("2026-12-26"))
        self.assertEqual(self._inicio("1W", "2026-12-26 12:00", BTC)[0], _t("2026-12-21"))
        self.assertEqual(self._inicio("1W", "2026-12-27 19:00", BTC)[0], _t("2026-12-28"))
        self.assertEqual(vf.fin_vela(_t("2026-12-21"), "1W", False, BTC), _t("2026-12-27 19:00"))
        self.assertEqual(vf.por_delante("1W", _t("2026-12-21"), _t("2026-12-25 12:00"), BTC), (_t("2026-12-25 19:00"), 2))
        self.assertAlmostEqual(vf.parte_que_queda("1D", _t("2026-12-25"), _t("2026-12-25 13:00"), BTC), 0.25)
        for marco in ("1D", "1W"):
            self.assertEqual(self._inicio(marco, "2026-12-26 12:00", EUR), (None, "Este mercado está cerrado hasta el domingo por la tarde."))

    def test_la_vela_del_dia_cuenta_las_24_horas(self) -> None:
        hoy5 = _velas([_t("2026-12-24 18:55"), _t("2026-12-24 19:00"), _t("2026-12-25 03:00")], [500, 130, 140], 10.0)
        v = vf.en_curso_dias(_activo(), "1D", _t("2026-12-25"), _t("2026-12-25 03:02"), hoy5, BTC)
        self.assertEqual((v["open"], v["high"], v["close"]), (129, 142, 140))
        self.assertTrue(vf.se_mueve(hoy5, _t("2026-12-25 03:02"), BTC))
        # Dentro de su horario, pero parada desde hace rato.
        self.assertFalse(vf.se_mueve(hoy5, _t("2026-12-25 04:00"), EUR))


class TestVelasQueFaltan(_ConCalendario):
    def setUp(self) -> None:
        super().setUp()
        self.pub = _intradia("2026-12-21 09:30", "2026-12-24 13:00")
        idx = pd.date_range(_t("2026-12-24 00:00"), _t("2026-12-25 11:55"), freq="5min")
        self.hoy = _velas(idx, [110.0] * len(idx))

    def _al_dia(self, tk, marco, ahora, datos=None):
        with patch.object(vf, "leer_hoy", return_value=(self.hoy, 1.0)) as leer:
            return vf.al_dia(tk, datos or self.pub, marco, _t(ahora) if ahora else None, False), leer

    def test_se_completan_las_cerradas_hasta_ahora(self) -> None:
        r, _ = self._al_dia("BTC-USD", "5m", "2026-12-25 11:57")
        self.assertEqual({m: r[m].index[-1] for m in r}, {
            "5m": _t("2026-12-25 11:50"), "15m": _t("2026-12-25 11:30"), "1h": _t("2026-12-25 10:00"), "4h": _t("2026-12-25 07:00"),
        })
        self.assertTrue(r["5m"].index.is_unique and r["5m"].index.is_monotonic_increasing)
        # También la tarde del 24 (la bolsa cerró a las 13:00) y la madrugada.
        for hora in ("2026-12-24 15:55", "2026-12-24 22:00", "2026-12-25 04:05"):
            self.assertIn(_t(hora), r["5m"].index)
        self.assertIn("ATR", r["5m"].columns)
        self.assertEqual(self.pub["5m"].index[-1], _t("2026-12-24 13:00"))

    def test_no_toca_lo_demas(self) -> None:
        for tk, ahora in (("SPY", "2026-12-25 11:57"), ("BTC-USD", "2026-12-24 11:57"), ("BTC-USD", None)):
            r, leer = self._al_dia(tk, "5m", ahora)
            self.assertIs(r, self.pub)
            leer.assert_not_called()

    def test_sin_yahoo_se_queda_con_lo_publicado(self) -> None:
        self.hoy = pd.DataFrame()
        self.assertIs(self._al_dia("BTC-USD", "5m", "2026-12-25 11:57")[0], self.pub)

    def test_los_dias_que_faltan(self) -> None:
        nuevas = _velas([_t(f"2026-12-{d}") for d in (21, 22, 23, 24, 25)], [1, 200, 201, 202, 203])
        datos = _activo()
        with patch.object(vf, "_leer_dias", return_value=nuevas):
            r = vf.al_dia("BTC-USD", datos, "1D", _t("2026-12-25 11:57"), False)
        self.assertEqual(list(r["1D"]["Close"].tail(4)), [200, 201, 202, 203])
        self.assertEqual(r["1D"]["Close"].iloc[-5], datos["1D"]["Close"].iloc[-2])


if __name__ == "__main__":
    unittest.main()
