"""👻 Vela fantasma y 📏 barrido en 1D y 1W."""
from __future__ import annotations

import unittest
from datetime import time as dt_time
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import pandas as pd

from api import barrido_activos as ba
from api.rutas import grafico
from nucleo import prob_cierre, sesion_bolsa, vela_fantasma as vf

NY = "America/New_York"


def _t(txt: str) -> pd.Timestamp:
    return pd.Timestamp(txt, tz=NY)


def _velas(fechas, cierres, volumen=100.0) -> pd.DataFrame:
    c = np.asarray(cierres, dtype=float)
    return pd.DataFrame({"Open": c - 1, "High": c + 2, "Low": c - 2, "Close": c, "Volume": volumen}, index=pd.DatetimeIndex(fechas))


def _activo() -> dict:
    """Velas diarias hasta el martes 22-dic-2026 (a medias) y semanales hasta la del lunes 21."""
    dias = pd.bdate_range("2026-06-01", "2026-12-22", tz=NY)
    d1 = _velas(dias, 100 + np.arange(len(dias)) * 0.1)
    lunes = [d for d in dias if d.weekday() == 0]
    w1 = _velas(lunes, 100 + np.arange(len(lunes)) * 0.5, 500.0)
    return {"1D": d1, "1W": w1}


class _ConCalendario(unittest.TestCase):
    def setUp(self) -> None:
        # Semana de Navidad: el jueves 24 cierra a las 13:00 y el viernes 25 no abre.
        for nombre, valor in (
            ("festivo", lambda d: "Navidad" if (d.month, d.day) == (12, 25) else ""),
            ("hora_cierre", lambda d: dt_time(13) if (d.month, d.day) == (12, 24) else dt_time(16)),
        ):
            p = patch.object(sesion_bolsa, nombre, side_effect=valor)
            p.start()
            self.addCleanup(p.stop)


class TestVelaEnCurso(_ConCalendario):
    def test_cuando_hay_vela_y_cuando_cierra(self) -> None:
        def inicio(marco, ahora):
            return vf.inicio_vela(_t("2026-12-22"), marco, _t(ahora), False)[0]

        self.assertEqual(inicio("1D", "2026-12-22 11:00"), _t("2026-12-22"))
        self.assertIsNone(inicio("1D", "2026-12-22 17:00"))
        self.assertIsNone(inicio("1D", "2026-12-25 11:00"))
        # La semana sigue abierta por la noche; acaba con la última sesión, no el viernes.
        self.assertEqual(inicio("1W", "2026-12-22 20:00"), _t("2026-12-21"))
        self.assertIsNone(inicio("1W", "2026-12-24 13:00"))
        self.assertIsNone(inicio("1W", "2026-12-26 11:00"))
        self.assertEqual(vf.fin_vela(_t("2026-12-24"), "1D", False), _t("2026-12-24 13:00"))
        self.assertEqual(vf.fin_vela(_t("2026-12-21"), "1W", True), _t("2026-12-24 13:00"))
        self.assertEqual(vf.texto_horario(_t("2026-12-21"), _t("2026-12-24 13:00"), "1W"), "del 21/12 al 24/12")

    def test_en_replay_es_la_siguiente(self) -> None:
        self.assertEqual(vf.inicio_vela(_t("2026-12-24"), "1D", None, False)[0], _t("2026-12-28"))
        self.assertEqual(vf.inicio_vela(_t("2026-12-21"), "1W", None, False)[0], _t("2026-12-28"))

    def test_lo_que_falta(self) -> None:
        lunes = _t("2026-12-21")
        self.assertEqual(vf.por_delante("1W", lunes, _t("2026-12-22 11:00")), (_t("2026-12-22 16:00"), 2))
        self.assertEqual(vf.por_delante("1W", lunes, _t("2026-12-23 08:00")), (None, 2))
        self.assertEqual(vf.por_delante("1W", lunes, _t("2026-12-24 12:00")), (_t("2026-12-24 13:00"), 0))
        self.assertEqual(vf.por_delante("1D", _t("2026-12-22"), _t("2026-12-22 11:00")), (_t("2026-12-22 16:00"), 0))
        self.assertAlmostEqual(vf.parte_que_queda("1D", _t("2026-12-22"), _t("2026-12-22 12:45")), 0.5)

    def test_lleva_los_dias_publicados_y_lo_nuevo_de_hoy(self) -> None:
        datos, ahora = _activo(), _t("2026-12-22 11:00")
        hoy5 = _velas([_t("2026-12-22 10:50"), _t("2026-12-22 10:55")], [130, 131], 80.0)
        dia = vf.en_curso_dias(datos, "1D", _t("2026-12-22"), ahora, hoy5)
        pub = datos["1D"].iloc[-1]
        self.assertEqual((dia["open"], dia["high"], dia["close"], dia["volume"]), (pub["Open"], 133.0, 131.0, 160.0))
        semana = vf.en_curso_dias(datos, "1W", _t("2026-12-21"), ahora, hoy5)
        lunes = datos["1D"].iloc[-2]
        self.assertEqual((semana["open"], semana["low"], semana["close"], semana["volume"]), (lunes["Open"], lunes["Low"], 131.0, 260.0))
        # Con la bolsa cerrada manda el cierre oficial.
        self.assertEqual(vf.en_curso_dias(datos, "1W", _t("2026-12-21"), _t("2026-12-22 18:00"), hoy5)["close"], pub["Close"])

    def test_la_fantasma_ocupa_el_sitio_de_la_publicada(self) -> None:
        datos = _activo()
        vela = {"open": 110.0, "high": 125.0, "low": 109.0, "close": 124.0, "volume": 50.0}
        salida = vf.con_vela(datos, "1D", _t("2026-12-22"), vela)
        self.assertEqual((len(salida["1D"]), salida["1D"]["Close"].iloc[-1]), (len(datos["1D"]), 124.0))
        # También dentro de su semana.
        semana = salida["1W"].iloc[-1]
        self.assertEqual((len(salida["1W"]), semana["Close"], semana["High"], semana["Volume"]), (len(datos["1W"]), 124.0, 125.0, 150.0))
        self.assertEqual(datos["1D"]["Close"].iloc[-1], _activo()["1D"]["Close"].iloc[-1])  # lo publicado no se toca


class TestProbabilidad(_ConCalendario):
    def _mercado(self) -> dict:
        rng = np.random.default_rng(3)
        dias = pd.bdate_range("2024-12-02", "2026-12-21", tz=NY)
        return {f"T{i}": {"1D": pd.DataFrame({"Close": 500 + np.cumsum(rng.normal(0, 1, len(dias))), "ATR": 1.0}, index=dias)} for i in range(20)}

    def test_mas_dias_mas_recorrido_y_sin_direccion(self) -> None:
        muestra = prob_cierre.preparar_dias(self._mercado(), _t("2026-12-22"))
        for n, otra in ((1, None), (3, False), (5, True)):
            z = prob_cierre.movimientos_dias(muestra, n, otra)
            self.assertAlmostEqual(float(z.std()), n**0.5, delta=0.12)
            self.assertAlmostEqual(float(z.mean()), 0.0, places=6)
        # En una misma semana no caben cinco sesiones después de la primera.
        self.assertIsNone(prob_cierre.movimientos_dias(muestra, 5, False))

    def test_suma_lo_que_queda_de_hoy(self) -> None:
        normal = np.sort(np.random.default_rng(1).normal(0, 1, 20000))
        z, encoge = prob_cierre.sumar((normal, 3.0), 0.5, normal)  # hoy 1.5 y después 1, en ATR diario
        self.assertAlmostEqual(float(z.std()) * encoge, (1.5**2 + 1) ** 0.5, delta=0.05)
        self.assertEqual(prob_cierre.sumar((normal, 3.0), 0.5, None)[1], 1.5)

    def test_el_barrido_semanal_trae_porcentajes(self) -> None:
        mercado = self._mercado()
        ctx = SimpleNamespace(tk="SPY", marco="1W", inicio=_t("2026-12-21"), fin=_t("2026-12-24 13:00"), ahora=_t("2026-12-22 20:00"),
                              datos_mtf=mercado, datos_tk=mercado["T0"], real={"close": 500.0})
        b = ba.base(ctx, ctx.inicio, None)
        # Quedan dos sesiones: el 99 % cabe en ±2.58·√2 ATR.
        self.assertAlmostEqual(b.precios[-1] - 500.0, 3.65, delta=0.4)
        # Los campos del barrido se ponen al día con ese mismo rango, sin barrer.
        ctx.viva, ctx.df = None, mercado["T0"]["1D"]
        r = grafico._rango_automatico(SimpleNamespace(**{**vars(ctx), "datos_tk": {**ctx.datos_tk, "5m": None}}))
        self.assertEqual((r.desde, r.hasta, r.paso), (b.precios[0], b.precios[-1], b.paso))
        partes, fuera = ba.tramos(b, b.precios, ["ESPERAR"] * len(b.precios), {})
        self.assertAlmostEqual(partes[0].prob + fuera, 1.0)
        self.assertLess(fuera, 0.02)

    def test_la_semana_de_una_cripto_trae_porcentajes_tambien_el_lunes(self) -> None:
        """Una cripto cotiza los 7 días: un lunes le quedan 6 enteros, que no caben en una semana de bolsa."""
        rng = np.random.default_rng(5)
        dias = pd.date_range("2024-12-01", "2026-12-27", tz=NY)
        velas = pd.date_range("2026-12-17", "2026-12-28", freq="5min", tz=NY, inclusive="left")
        btc = {
            "1D": pd.DataFrame({"Close": 90000 + np.cumsum(rng.normal(0, 1000, len(dias))), "ATR": 1000.0}, index=dias),
            "5m": pd.DataFrame({"Open": 90000.0, "Close": 90000 + rng.normal(0, 50, len(velas)), "ATR": 50.0}, index=velas),
        }
        mercado = {**self._mercado(), "BTC-USD": btc}
        ctx = SimpleNamespace(tk="BTC-USD", marco="1W", inicio=_t("2026-12-28"), fin=_t("2027-01-04"), ahora=_t("2026-12-28 10:00"),
                              datos_mtf=mercado, datos_tk=btc, real={"close": 90000.0})
        b = ba.base(ctx, ctx.ahora, 50.0)
        self.assertIsNotNone(b.rec)
        partes, fuera = ba.tramos(b, b.precios, ["ESPERAR"] * len(b.precios), {})
        self.assertAlmostEqual(partes[0].prob + fuera, 1.0)


if __name__ == "__main__":
    unittest.main()
