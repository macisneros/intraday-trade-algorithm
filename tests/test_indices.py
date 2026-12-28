"""💱 Índices de EE. UU. (NAS100, US500, US30 y US2000): horario, velas, tamaño y retraso de Yahoo."""
from __future__ import annotations

import unittest
from unittest.mock import patch

import pandas as pd

import market_data
from nucleo import pares, portafolio_sectores as ps, vela_fantasma as vf
from nucleo.posiciones_logica import calcular_cantidad_desde_monto
import replay_engine as re_
from stop_loss_calculator import calcular_ejecucion_trade
from test_vela_fantasma_dias import _ConCalendario, _t, _velas

IND = pares.INDICE


def _intradia(desde: str, hasta: str) -> dict:
    idx = pd.date_range(_t(desde), _t(hasta), freq="5min")
    idx = idx[[not pares.descansa(i, IND) for i in idx]]
    df5 = _velas(idx, [28000.0 + i % 9 for i in range(len(idx))])
    return {"5m": df5, **dict(zip(("15m", "1h", "4h"), vf._Velas.velas_mayores(df5, IND)))}


class TestQueSon(unittest.TestCase):
    def test_clase_y_nombre_en_yahoo(self) -> None:
        self.assertEqual({t: pares.yahoo(t) for t in pares.INDICES}, {"NAS100": "NQ=F", "US500": "ES=F", "US30": "YM=F", "US2000": "RTY=F"})
        self.assertEqual([pares.clase(t) for t in ("nas100", "US30", "QQQ", "NQ=F")], [IND, IND, "", ""])
        self.assertEqual([pares.yahoo(t) for t in ("AAPL", "BTC-USD")], ["AAPL", "BTC-USD"])
        self.assertEqual(ps.sector_fijo("NAS100"), ps.INDICES)
        self.assertFalse(pares.en_portafolio("NAS100"))

    def test_precios_en_puntos_y_cantidades(self) -> None:
        self.assertEqual(pares.texto(28267.25, "NAS100"), "28,267.25")
        self.assertEqual(pares.cantidad_texto(0.35, "NAS100"), "0.35 NAS100")
        self.assertEqual(pares.caben(0.879, "NAS100", False), 0.87)
        self.assertEqual(pares.ganado("NAS100", -100.0, 0.5, 28000.0), -50.0)  # $1 por punto
        r = calcular_cantidad_desde_monto(10_000, 28_000, permitir_fraccionadas=False, gestion_riesgo_activa=True, ticker="US100")
        self.assertEqual(r["cantidad"], 0.0)  # «US100» no es un nombre de la app: la web lo convierte antes
        r = calcular_cantidad_desde_monto(10_000, 28_000, permitir_fraccionadas=False, gestion_riesgo_activa=True, ticker="NAS100")
        self.assertEqual((r["cantidad"], r["inversion_real"]), (0.35, 9800.0))


class TestTamano(unittest.TestCase):
    def test_lo_que_pierdes_en_el_stop_es_tu_riesgo(self) -> None:
        r = calcular_ejecucion_trade(precio=28000.0, atr=100.0, veredicto="COMPRA", capital=25_000, riesgo_pct=0.01, ratio_rr=2.0,
                                     mult_atr_sl=2.0, permitir_fraccionadas=False, ticker="NAS100")  # fmt: skip
        self.assertTrue(r["accionable"])
        self.assertAlmostEqual(r["riesgo_usd"], r["acciones"] * (28000.0 - r["sl"]), places=2)
        self.assertLessEqual(r["riesgo_usd"], 250.0)
        self.assertAlmostEqual(r["acciones"], 0.89)  # sin apalancamiento: no pasa de lo que cabe en el capital


class TestHorario(_ConCalendario):
    def test_cuando_paran(self) -> None:
        for t, para in (
            ("2026-12-22 03:00", False), ("2026-12-22 16:59", False), ("2026-12-22 17:00", True), ("2026-12-22 18:00", False),
            ("2026-12-18 17:00", True), ("2026-12-19 12:00", True), ("2026-12-20 17:59", True), ("2026-12-20 18:00", False),
            ("2026-12-24 12:59", False), ("2026-12-24 13:00", True), ("2026-12-24 19:00", True), ("2026-12-25 12:00", True),
        ):  # fmt: skip
            self.assertEqual(pares.descansa(_t(t), IND), para, t)

    def test_el_dia_y_la_semana(self) -> None:
        self.assertEqual(pares.dia_de(_t("2026-12-20 18:00"), IND), _t("2026-12-21"))
        self.assertEqual(pares.sesion_dia(_t("2026-12-21"), IND), (_t("2026-12-20 18:00"), _t("2026-12-21 17:00")))
        self.assertEqual(vf.inicio_vela(_t("2026-12-18"), "1W", _t("2026-12-20 18:05"), False, IND)[0], _t("2026-12-21"))
        self.assertEqual(vf.fin_vela(_t("2026-12-21"), "1W", False, IND), _t("2026-12-24 13:00"))
        inicio, motivo = vf.inicio_vela(_t("2026-12-22 16:55"), "5m", _t("2026-12-22 17:20"), False, IND)
        self.assertIsNone(inicio)
        self.assertIn("de 17:00 a 18:00", motivo)

    def test_velas_de_4h_desde_las_18(self) -> None:
        v4 = _intradia("2026-12-20 18:00", "2026-12-22 20:00")["4h"]
        lunes = [i.strftime("%H:%M") for i in v4.index if _t("2026-12-20 18:00") <= i < _t("2026-12-21 18:00")]
        self.assertEqual(lunes, ["18:00", "22:00", "02:00", "06:00", "10:00", "14:00"])
        self.assertEqual(pares.fin_bloque(_t("2026-12-21 14:00"), 240, IND), _t("2026-12-21 17:00"))
        self.assertEqual(pares.fin_bloque(_t("2026-12-21 10:00"), 240, IND), _t("2026-12-21 14:00"))


class TestRetraso(_ConCalendario):
    def _hora(self, ultima: str, ahora: str, cls: str = IND):
        return pares.hora_de_datos(_velas([_t(ultima)], [1.0]), _t(ahora), cls)

    def test_hora_de_datos(self) -> None:
        self.assertEqual(self._hora("2026-12-22 10:15", "2026-12-22 10:16"), _t("2026-12-22 10:16"))  # al momento
        self.assertEqual(self._hora("2026-12-22 10:05", "2026-12-22 10:15"), _t("2026-12-22 10:05"))  # con retraso
        self.assertEqual(self._hora("2026-12-22 16:55", "2026-12-22 17:10"), _t("2026-12-22 17:00"))  # la última del día
        self.assertEqual(self._hora("2026-12-22 10:05", "2026-12-22 10:15", pares.CRIPTO), _t("2026-12-22 10:15"))

    def _descarga(self, tickers, ahora, velas):
        pedidos = []

        def _yf(**kw):
            pedidos.append(kw["tickers"])
            return pd.concat({t: velas for t in kw["tickers"]}, axis=1)

        with patch.object(market_data.yf, "download", side_effect=_yf):
            r = market_data.YFinanceMultiTimeframeHandler().descargar_intradia_mtf(
                tickers, solo_velas_cerradas=True, ahora_ny=_t(ahora), incluir_spy=False
            )
        return r, pedidos

    def test_se_piden_con_el_nombre_de_yahoo_y_sin_velas_a_medias(self) -> None:
        velas = _intradia("2026-12-21 18:00", "2026-12-22 10:05")["5m"]  # a las 10:15 Yahoo va por la de las 10:05
        r, pedidos = self._descarga(["NAS100", "BTC-USD"], "2026-12-22 10:15:15", velas)
        self.assertEqual(sorted(pedidos[0]), ["BTC-USD", "NQ=F"])
        self.assertEqual(set(r), {"NAS100", "BTC-USD"})
        self.assertEqual({m: r["NAS100"][m].index[-1] for m in ("5m", "15m", "1h")},
                         {"5m": _t("2026-12-22 10:00"), "15m": _t("2026-12-22 09:45"), "1h": _t("2026-12-22 09:00")})
        r, _ = self._descarga(["US30"], "2026-12-22 10:15:15", velas)
        self.assertEqual(r["US30"]["5m"].index[-1], _t("2026-12-22 10:00"))


class TestReplay(_ConCalendario):
    def test_horas_y_velas_del_indice(self) -> None:
        datos = {"NAS100": {**_intradia("2026-12-13 18:00", "2026-12-23 16:55"),
                            "1D": _velas(pd.bdate_range("2026-11-02", "2026-12-23", tz=re_.TZ_NY), 28000.0)}}  # fmt: skip
        horas = [t.strftime("%H") for t in re_.obtener_instantes_disponibles(datos, "1h", ["NAS100"]) if f"{t:%d}" == "22"]
        self.assertEqual(horas, [f"{h:02d}" for h in range(24) if h != 17])
        corte = re_.recortar_datos_mtf_en_instante(datos, _t("2026-12-22 16:55"), "5m")["NAS100"]
        self.assertEqual((corte["4h"].index[-1], corte["1D"].index[-1]), (_t("2026-12-22 14:00"), _t("2026-12-22")))


if __name__ == "__main__":
    unittest.main()
