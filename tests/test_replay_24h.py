"""⏪ Horas del Replay con criptos y divisas: también las de la bolsa cerrada, sin cambiar las de las acciones."""
from __future__ import annotations

from functools import lru_cache
import os
from pathlib import Path
import random
import tempfile
from unittest.mock import patch

import pandas as pd

from nucleo import pares, vela_fantasma as vf
import replay_engine as re_
from signal_history import SignalHistoryManager
from test_vela_fantasma_dias import _ConCalendario, _t, _velas
from tests.test_api_lectura import _env_aislado

BTC, EUR = "BTC-USD", "EURUSD=X"
MARCOS = ("15m", "1h", "4h")


def _activo(idx, clase: str = "") -> dict:
    df5 = _velas(idx, [100.0 + i % 7 for i in range(len(idx))])
    return {"5m": df5, **dict(zip(MARCOS, vf._Velas.velas_mayores(df5, clase)))}


def _bolsa(desde: str, hasta: str) -> pd.DatetimeIndex:
    """Las velas de 5m de la bolsa: el jueves 24 cierra a las 13:00 y el viernes 25 no abre."""
    idx = pd.date_range(_t(desde), _t(hasta), freq="5min")
    return idx[[
        i.weekday() < 5 and (i.month, i.day) != (12, 25) and 570 <= i.hour * 60 + i.minute < (780 if (i.month, i.day) == (12, 24) else 960)
        for i in idx
    ]]  # fmt: skip


def _datos(*hasta: str) -> dict:
    return {t: dict(v) for t, v in _construir(*hasta).items()}


@lru_cache
def _construir(hasta: str = "2026-12-28 16:00", hasta_bolsa: str | None = None) -> dict:
    todas = pd.date_range(_t("2026-12-09"), _t(hasta), freq="5min")
    dias = pd.date_range("2026-11-02", "2026-12-28", tz=re_.TZ_NY)
    accion, cripto = _activo(_bolsa("2026-12-09", hasta_bolsa or hasta)), _activo(todas, pares.CRIPTO)
    de_bolsa = [d for d in dias if d.weekday() < 5 and d.day != 25]
    accion["1D"], cripto["1D"] = _velas(de_bolsa, [100.0] * len(de_bolsa)), _velas(dias, [100.0] * len(dias))
    accion["1W"] = cripto["1W"] = _velas([d for d in dias if d.weekday() == 0], 100.0 + pd.RangeIndex(9).to_numpy())
    return {"SPY": accion, "AAPL": {k: v.copy() for k, v in accion.items()}, BTC: cripto}


class TestHoras(_ConCalendario):
    def _horas(self, datos, marco, dia, tickers=("AAPL", BTC)):
        return [t.strftime("%H:%M") for t in re_.obtener_instantes_disponibles(datos, marco, list(tickers)) if t.strftime("%Y-%m-%d") == dia]

    def test_con_una_cripto_en_el_radar_salen_las_24_horas(self) -> None:
        datos = _datos()
        for dia in ("2026-12-22", "2026-12-25", "2026-12-26"):
            self.assertEqual((len(self._horas(datos, "5m", dia)), len(self._horas(datos, "15m", dia))), (288, 96), dia)
        # Sin ella (aunque esté descargada por otra cosa), las de siempre.
        for marco in ("5m", *MARCOS, "1D", "1W"):
            sin = re_.obtener_instantes_disponibles({"SPY": datos["SPY"], "AAPL": datos["AAPL"]}, marco, ["AAPL"])
            self.assertEqual(re_.obtener_instantes_disponibles(datos, marco, ["AAPL"]), sin, marco)
            con = re_.obtener_instantes_disponibles(datos, marco, ["AAPL", BTC])
            self.assertLessEqual(set(sin), set(con))
            self.assertEqual(con, sorted(set(con)))

    def test_en_1h_y_4h_no_se_parte_ninguna_vela_de_la_bolsa(self) -> None:
        datos = _datos()
        noche = [f"{h:02d}:00" for h in range(9)]
        sesion = ["09:30", "10:30", "11:30", "12:30", "13:30", "14:30", "15:30"]
        self.assertEqual(self._horas(datos, "1h", "2026-12-22"), [*noche, *sesion, *(f"{h}:00" for h in range(16, 24))])
        self.assertEqual(self._horas(datos, "1h", "2026-12-24"), [*noche, *sesion[:4], *(f"{h}:00" for h in range(13, 24))])
        self.assertEqual(self._horas(datos, "1h", "2026-12-26"), [f"{h:02d}:00" for h in range(24)])
        self.assertEqual(self._horas(datos, "4h", "2026-12-22"), ["03:00", "09:30", "13:30", "15:00", "19:00", "23:00"])

    def test_se_ven_todas_las_velas_de_la_cripto_y_las_acciones_enteras(self) -> None:
        datos = _datos()
        for marco, minutos in (("1h", 60), ("4h", 240)):
            vistas = []
            for t in re_.obtener_instantes_disponibles(datos, marco, ["AAPL", BTC]):
                if not _t("2026-12-23") <= t < _t("2026-12-25"):
                    continue
                corte = re_.recortar_datos_mtf_en_instante(datos, t, marco)
                fin = re_._fin_vela_intradia(t, marco) + pd.Timedelta(minutes=5)
                vistas.append(corte[BTC][marco].index[-1])
                self.assertLessEqual(pares.fin_bloque(vistas[-1], minutos, pares.CRIPTO), fin)
                ultima = corte["AAPL"][marco].iloc[-1]
                self.assertEqual(ultima["Volume"], datos["AAPL"][marco].loc[ultima.name, "Volume"], (marco, t))
            todas = datos[BTC][marco].index
            self.assertEqual(vistas, [i for i in todas if vistas[0] <= i <= vistas[-1]])

    def test_con_la_sesion_de_hoy_a_medias_no_se_para_dentro_de_ella(self) -> None:
        # Son las 11:55 del lunes: la última vela de 1h cerrada es la de las 10:30.
        datos = _datos("2026-12-28 11:55")
        datos["SPY"]["1h"] = datos["AAPL"]["1h"] = datos["SPY"]["1h"].iloc[:-1]
        self.assertEqual(self._horas(datos, "1h", "2026-12-28")[-3:], ["08:00", "09:30", "10:30"])
        # Antes de que lleguen las de hoy, tampoco a las 09:00.
        datos["SPY"]["1h"] = datos["AAPL"]["1h"] = datos["SPY"]["1h"].iloc[:-2]
        self.assertEqual(self._horas(datos, "1h", "2026-12-28")[-1], "08:00")
        # Un cierre temprano al que Yahoo le quita la última vela no esconde la noche.
        datos = _datos("2026-12-24 20:00", "2026-12-24 12:45")
        self.assertEqual(self._horas(datos, "5m", "2026-12-24")[-86:-84], ["12:45", "13:00"])

    def test_dias_semanas_y_radar_solo_de_pares(self) -> None:
        datos = _datos()
        dias = [t.strftime("%d") for t in re_.obtener_instantes_disponibles(datos, "1D", ["AAPL", BTC])]
        self.assertEqual(dias[-7:], ["22", "23", "24", "25", "26", "27", "28"])
        self.assertEqual(re_.obtener_instantes_disponibles(datos, "1W", ["AAPL", BTC]), re_.obtener_instantes_disponibles(datos, "1W", ["AAPL"]))
        # Sin acciones en el Radar no manda el reloj de la bolsa.
        self.assertEqual(self._horas(datos, "1h", "2026-12-22", [BTC]), [f"{h:02d}:00" for h in range(24)])
        # Las divisas paran el fin de semana.
        divisa = datos[BTC]["5m"]
        datos[EUR] = _activo(divisa.index[[not pares.descansa(i, pares.DIVISA) for i in divisa.index]], pares.DIVISA)
        self.assertEqual(self._horas(datos, "5m", "2026-12-26", ["AAPL", EUR]), [])
        self.assertEqual(self._horas(datos, "5m", "2026-12-27", ["AAPL", EUR])[0], "17:00")

    def test_el_domingo_por_la_noche_la_cripto_ya_esta_en_la_semana_nueva(self) -> None:
        corte = re_.recortar_datos_mtf_en_instante(_datos(), "2026-12-20T21:00:00-05:00", "5m")
        self.assertEqual([corte[BTC][m].index[-1] for m in ("1D", "1W")], [_t("2026-12-21")] * 2)
        self.assertEqual(corte["AAPL"]["1D"].index[-1], _t("2026-12-18"))

    def test_buscar_el_instante_mas_cercano(self) -> None:
        def como_antes(instantes, ts):
            del_dia = [i for i, t in enumerate(instantes) if t.date() == ts.date()]
            if del_dia and ts < instantes[del_dia[0]]:
                return del_dia[0]
            return max((i for i, t in enumerate(instantes) if t <= ts), default=0)

        rng = random.Random(1)
        for tickers in (["AAPL"], ["AAPL", BTC]):
            instantes = re_.obtener_instantes_disponibles(_datos(), "1h", tickers)
            for _ in range(200):
                ts = _t("2026-12-08") + pd.Timedelta(minutes=rng.randint(0, 22 * 1440))
                self.assertEqual(re_.buscar_indice_instante(instantes, ts), como_antes(instantes, ts), ts)


class TestGrabacion(_ConCalendario):
    def test_de_noche_solo_se_evaluan_las_criptos(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, _env_aislado(Path(tmp.name)))
        env.start()
        self.addCleanup(env.stop)
        datos, visto = _datos(), {}

        def evaluar(params, datos_mtf):
            visto[params["replay_ts_iso"][11:16]] = params["tickers"]
            return None, pd.DataFrame(), pd.DataFrame()

        radar = ["AAPL", BTC]
        r = SignalHistoryManager.ejecutar_barrido_retrospectivo(
            instantes=re_.obtener_instantes_disponibles(datos, "1h", radar), datos_mtf_raw=datos, marco="1h", params={"tickers": radar},
            desde_ts_iso="2026-12-22T14:30:00-05:00", hasta_ts_iso="2026-12-22T17:00:00-05:00", incluir_desde=True, evaluador_fn=evaluar,
        )  # fmt: skip
        self.assertEqual(visto, {"14:30": radar, "15:30": radar, "16:00": [BTC], "17:00": [BTC]})
        self.assertEqual((r["velas_evaluadas"], r["completado"]), (4, True))

    def test_si_solo_se_graban_acciones_no_hay_horas_de_noche(self) -> None:
        from api.rutas.replay import _tickers_a_grabar

        params = {"tickers": ["AAPL", BTC]}
        self.assertEqual([_tickers_a_grabar(params, p) for p in (None, {"AAPL"}, {BTC})], [["AAPL", BTC], ["AAPL"], [BTC]])
