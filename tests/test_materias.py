"""🛢️ Materias primas (XAUUSD, USOIL, MAIZ, CAFE…): horario de cada una, tamaño, centavos y velas diarias."""
from __future__ import annotations

import re
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

import market_data
from nucleo import calendario_macro, ciclo_vivo, pares, portafolio_sectores as ps
from test_vela_fantasma_dias import _ConCalendario, _t, _velas


class TestQueSon(unittest.TestCase):
    def test_nombres_y_sector(self) -> None:
        self.assertEqual(len(pares.MATERIAS), 27)
        self.assertEqual([pares.yahoo(t) for t in ("XAUUSD", "usoil", "CAFE")], ["GC=F", "CL=F", "KC=F"])
        self.assertEqual([pares.clase(t) for t in ("GOLD", "ORO", "WTI", "CORN")], [""] * 4)  # son acciones y fondos
        self.assertTrue(all(ps.sector_fijo(t) == ps.MATERIAS_PRIMAS and not pares.en_portafolio(t) for t in pares.MATERIAS))
        self.assertIn("USOIL", calendario_macro._tickers_de(("Energía",), ["XAUUSD", "USOIL"], {}))

    def test_la_web_lleva_la_misma_tabla(self) -> None:
        ts = (Path(__file__).parent.parent / "web/src/util/pares.ts").read_text(encoding="utf-8")
        filas = re.findall(r"^  (\w+): \['(\w+)', (\d), '([^']+)', '(\w+)', '([^']*)'\],$", ts, re.M)
        self.assertEqual({f[0]: (f[5].split()[-1], f[1], int(f[2]), f[3], f[4]) for f in filas}, pares.MATERIAS)
        bloque = ts[ts.index("const SESION"):ts.index("const FUTURO_DE")]
        horas = re.findall(r"^  (\w+): \[(-?\d+), (\d+), (null|\[-?\d+, \d+\])\],$", bloque, re.M)
        self.assertEqual({c: (int(a), int(b), None if p == "null" else tuple(map(int, re.findall(r"-?\d+", p)))) for c, a, b, p in horas},
                         pares._SESION)

    def test_precios_y_dolares(self) -> None:
        self.assertEqual([pares.texto(3644.8, "XAUUSD"), pares.texto(3.121, "NATGAS"), pares.texto(445.75, "MAIZ")],
                         ["$3,644.80", "$3.121", "445.75"])
        self.assertEqual([pares.cantidad_texto(2.5, "XAUUSD"), pares.cantidad_texto(300, "UKOIL")], ["2.5 oz", "300 barriles"])
        self.assertAlmostEqual(pares.ganado("XAUUSD", 10.0, 2.0, 3644.8), 20.0)
        self.assertAlmostEqual(pares.ganado("MAIZ", 5.0, 1000.0, 445.0), 50.0)  # 5 centavos por bushel
        self.assertAlmostEqual(pares.ocupa("MAIZ", 445.0, 1000.0), 4450.0)
        self.assertEqual(pares.para_el_cambio(["MAIZ", "XAUUSD"]), [])


class TestHorario(_ConCalendario):
    def test_cuando_paran(self) -> None:
        for tk, t, para in (
            ("XAUUSD", "2026-12-22 03:00", False), ("XAUUSD", "2026-12-22 17:30", True), ("XAUUSD", "2026-12-20 18:00", False),
            ("MAIZ", "2026-12-20 19:59", True), ("MAIZ", "2026-12-20 20:00", False), ("MAIZ", "2026-12-22 08:44", False),
            ("MAIZ", "2026-12-22 08:45", True), ("MAIZ", "2026-12-22 09:30", False), ("MAIZ", "2026-12-22 14:20", True),
            ("ARROZ", "2026-12-21 21:59", False), ("ARROZ", "2026-12-21 22:00", True), ("ARROZ", "2026-12-22 03:00", True),
            ("CAFE", "2026-12-22 04:14", True), ("CAFE", "2026-12-22 04:15", False), ("CAFE", "2026-12-22 13:30", True),
            ("CAFE", "2026-12-24 13:05", True), ("ALGODON", "2026-12-21 21:00", False), ("GANADO", "2026-12-22 09:30", False),
            ("GANADO", "2026-12-19 11:00", True), ("MADERA", "2026-12-25 11:00", True),
        ):  # fmt: skip
            self.assertEqual(pares.descansa(_t(t), pares.clase(tk)), para, (tk, t))

    def test_el_dia_y_las_velas(self) -> None:
        self.assertEqual(pares.dia_de(_t("2026-12-21 20:00"), "granos"), _t("2026-12-22"))
        self.assertEqual(pares.dia_de(_t("2026-12-22 15:00"), "granos"), _t("2026-12-22"))
        self.assertEqual(pares.dia_de(_t("2026-12-22 04:15"), "cafe"), _t("2026-12-22"))
        self.assertEqual(pares.inicio_bloque(_t("2026-12-22 09:00"), 240, "cafe"), _t("2026-12-22 08:15"))
        self.assertEqual(pares.fin_bloque(_t("2026-12-22 12:15"), 240, "cafe"), _t("2026-12-22 13:30"))
        self.assertEqual(pares.fin_bloque(_t("2026-12-22 14:00"), 60, "ganado"), _t("2026-12-22 14:05"))
        self.assertIn("pausa de 08:45 a 09:30", pares.horario_texto("granos"))

    def test_el_motor_espera_a_sus_ultimas_velas(self) -> None:
        with patch.object(ciclo_vivo, "tickers_requeridos", return_value=["MAIZ", "AAPL"]):
            sigue = [ciclo_vivo.pares_en_marcha({}, None, _t(t)) for t in ("2026-12-22 08:55", "2026-12-22 09:05")]
        self.assertEqual(sigue, [["MAIZ"], []])

    def test_sin_velas_diarias_se_arman_con_las_de_1h(self) -> None:
        idx = pd.date_range(_t("2026-11-30 05:00"), _t("2026-12-23 13:00"), freq="h")
        idx = idx[[not pares.descansa(i, "cacao") for i in idx]]
        horas = _velas(idx, [5000.0 + n for n in range(len(idx))])
        with patch.object(market_data.yf, "Ticker") as tk:
            tk.return_value.history.return_value = horas
            r = market_data.YFinanceMultiTimeframeHandler.con_diarias("CACAO", pd.DataFrame(), "2y")
            tk.assert_called_once_with("CC=F")
            self.assertTrue(market_data.YFinanceMultiTimeframeHandler.con_diarias("AAPL", pd.DataFrame(), "2y").empty)
        self.assertEqual((len(r), r.index[-1]), (18, _t("2026-12-23")))
        del_dia = horas[horas.index >= _t("2026-12-23")]
        self.assertEqual((r["High"].iloc[-1], r["Close"].iloc[-1]), (del_dia["High"].max(), del_dia["Close"].iloc[-1]))


if __name__ == "__main__":
    unittest.main()
