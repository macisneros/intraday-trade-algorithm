"""Pruebas de nucleo/diario_metricas.py (estadísticas del Diario) con operaciones inventadas."""

import unittest

import pandas as pd

from nucleo import diario_metricas as dm


def _op(i, pnl, *, entrada="2026-12-14T09:45:00-05:00", salida="2026-12-14T10:15:00-05:00", direccion="LONG",
        ent=100.0, sal=None, sl=99.0, qty=10, ticker="AAPL", marco="5m", motivo="Manual", ctx=None):
    sal = sal if sal is not None else ent + pnl / qty * (1 if direccion == "LONG" else -1)
    p = {
        "id": f"p{i}",
        "ticker": ticker,
        "direccion": direccion,
        "marco": marco,
        "precio_entrada": ent,
        "precio_salida": sal,
        "sl_inicial": sl,
        "cantidad": qty,
        "entrada_ts": entrada,
        "salida_ts": salida,
        "motivo_cierre": motivo,
        "pnl_usd_realizado": pnl,
        "r_realizado": None,
    }
    if ctx:
        p["contexto_entrada"] = ctx
    return p


class TestTotales(unittest.TestCase):
    def test_expectativa_payoff_y_rachas(self):
        ops = [
            _op(1, 20, salida="2026-12-14T10:00:00-05:00"),
            _op(2, -10, salida="2026-12-14T11:00:00-05:00"),
            _op(3, -10, salida="2026-12-14T12:00:00-05:00"),
            _op(4, 30, salida="2026-12-14T13:00:00-05:00"),
        ]
        t = dm.totales(ops, capital=1000)
        self.assertEqual(t["n"], 4)
        self.assertTrue(t["pocas_operaciones"])
        self.assertAlmostEqual(t["expectativa_usd"], 7.5)
        self.assertAlmostEqual(t["ganancia_media"], 25.0)
        self.assertAlmostEqual(t["perdida_media"], -10.0)
        self.assertAlmostEqual(t["payoff"], 2.5)
        # Cada una invierte $1,000: +7.5 $ de media es +0.75 %, las ganadoras +2.5 % y las perdedoras −1 %.
        self.assertAlmostEqual(t["expectativa_pct"], 0.75)
        self.assertAlmostEqual(t["ganancia_media_pct"], 2.5)
        self.assertAlmostEqual(t["perdida_media_pct"], -1.0)
        self.assertEqual(t["rachas"], {"ganadoras": 1, "perdedoras": 2})
        # R con Stop a 1 $: +2R, -1R, -1R, +3R → media 0.75R.
        self.assertAlmostEqual(t["expectativa_r"], 0.75)
        self.assertEqual(t["pct_con_sl"], 100.0)

    def test_drawdown_desde_el_maximo(self):
        ops = [
            _op(1, 50, salida="2026-12-14T10:00:00-05:00"),
            _op(2, -30, salida="2026-12-14T11:00:00-05:00"),
            _op(3, -40, salida="2026-12-14T12:00:00-05:00"),
            _op(4, 100, salida="2026-12-14T13:00:00-05:00"),
        ]
        dd = dm.totales(ops, capital=1000)["drawdown"]
        self.assertAlmostEqual(dd["usd"], 70.0)
        # Sobre capital + pico (1000 + 50).
        self.assertAlmostEqual(dd["pct"], round(100 * 70 / 1050, 2))
        self.assertTrue(dd["fecha"].startswith("2026-12-14 12:00"))

    def test_sin_stop_no_hay_r(self):
        t = dm.totales([_op(1, 10, sl=None)], capital=1000)
        self.assertIsNone(t["expectativa_r"])
        self.assertEqual(t["pct_con_sl"], 0.0)

    def test_duraciones(self):
        ops = [
            _op(1, 10, entrada="2026-12-14T10:00:00-05:00", salida="2026-12-14T10:30:00-05:00"),
            _op(2, -10, entrada="2026-12-14T10:00:00-05:00", salida="2026-12-14T11:30:00-05:00"),
        ]
        t = dm.totales(ops)
        self.assertEqual(t["duracion_ganadoras_min"], 30.0)
        self.assertEqual(t["duracion_perdedoras_min"], 90.0)


class TestGrupos(unittest.TestCase):
    def test_tramos_hora_y_dia(self):
        ops = [
            _op(1, 10, entrada="2026-12-14T09:35:00-05:00"),  # lunes, apertura
            _op(2, -5, entrada="2026-12-15T15:20:00-05:00"),  # martes, última hora
            _op(3, 5, entrada="2026-12-15T17:00:00-05:00"),  # fuera de horario
        ]
        g = dm.grupos(ops)
        horas = {f["grupo"]: f for f in g["hora"]}
        self.assertEqual(horas["09:30–10:30 · Apertura"]["n"], 1)
        self.assertEqual(horas["15:00–16:00 · Última hora"]["win_rate"], 0.0)
        self.assertIn(dm.FUERA_DE_HORARIO, horas)
        dias = [f["grupo"] for f in g["dia"]]
        self.assertEqual(dias, ["Lunes", "Martes"])
        self.assertIn("fiabilidad", g["dia"][0])

    def test_direccion_y_stop(self):
        ops = [_op(1, 10), _op(2, 10, direccion="SHORT", sl=None)]
        g = dm.grupos(ops)
        self.assertEqual([f["grupo"] for f in g["direccion"]], ["Compra (LONG)", "Venta (SHORT)"])
        self.assertEqual({f["grupo"]: f["n"] for f in g["stop"]}, {"Con Stop": 1, "Sin Stop": 1})


class TestSenal(unittest.TestCase):
    def test_leer_prob_exito(self):
        self.assertEqual(dm.leer_prob_exito("42% (N=87 · 🟡 media) · EV -0.16R"), (42.0, -0.16))
        self.assertEqual(dm.leer_prob_exito("61% (N=5) · EV +0.83R"), (61.0, 0.83))
        self.assertEqual(dm.leer_prob_exito("⏳ Muestra baja (7/20)"), (None, None))

    def test_contexto_desde_fila(self):
        ctx = dm.contexto_desde_fila_radar({"Prob_1R": "55% (N=40) · EV +0.10R", "Veredicto": "COMPRA", "Confluencia": 7.5})
        self.assertEqual(ctx["prob_exito_pct"], 55.0)
        self.assertEqual(ctx["ev_r"], 0.10)
        self.assertEqual(ctx["veredicto"], "COMPRA")
        self.assertEqual(dm.contexto_desde_fila_radar(None), {})

    def test_comparacion_por_tramos(self):
        ops = [
            _op(1, 20, ctx={"prob_exito_pct": 62, "ev_r": 0.3}),  # +2R
            _op(2, -10, ctx={"prob_exito_pct": 65, "ev_r": 0.4}),
            _op(3, 5, ctx={"prob_exito_pct": 35, "ev_r": -0.2}),
            _op(4, 5),  # sin dato
        ]
        s = dm.senal_vs_resultado(ops)
        self.assertEqual(s["n_con_dato"], 3)
        self.assertEqual(s["n_sin_dato"], 1)
        alto = next(f for f in s["por_prob"] if f["grupo"] == "≥ 60 %")
        self.assertEqual(alto["n"], 2)
        self.assertEqual(alto["prob_media"], 63.5)
        self.assertEqual(alto["pct_llego_1r"], 50.0)
        self.assertEqual([g["n"] for g in s["por_ev"]], [2, 1])


class TestMfeMae(unittest.TestCase):
    def _velas(self):
        idx = pd.date_range("2026-12-14 09:30", periods=12, freq="5min", tz="America/New_York")
        altos = [100.5, 101.0, 103.0, 102.0, 101.0, 100.8, 100.5, 100.2, 100.0, 99.8, 99.5, 99.0]
        bajos = [99.5, 99.8, 100.5, 100.0, 98.5, 99.0, 99.5, 99.2, 99.0, 98.8, 98.5, 98.0]
        return pd.DataFrame({"High": altos, "Low": bajos}, index=idx)

    def test_largo(self):
        p = _op(1, 5, entrada="2026-12-14T09:35:00-05:00", salida="2026-12-14T09:55:00-05:00", ent=100.0, sal=100.5, sl=99.0)
        e = dm.excursion(p, self._velas())
        # Velas 09:35–09:55: máximo 103.0, mínimo 98.5.
        self.assertAlmostEqual(e["mfe_usd_accion"], 3.0)
        self.assertAlmostEqual(e["mae_usd_accion"], 1.5)
        self.assertAlmostEqual(e["mfe_r"], 3.0)
        self.assertAlmostEqual(e["mae_r"], 1.5)
        self.assertAlmostEqual(e["resultado_r"], 0.5)
        self.assertAlmostEqual(e["dejado_usd"], 25.0)  # (3.0 - 0.5) × 10

    def test_corto(self):
        p = _op(1, 5, direccion="SHORT", entrada="2026-12-14T09:50:00-05:00", salida="2026-12-14T10:10:00-05:00",
                ent=100.5, sal=100.0, sl=101.5)
        e = dm.excursion(p, self._velas())
        # Velas 09:50–10:10: máximo 101.0 (en contra), mínimo 98.5 (a favor).
        self.assertAlmostEqual(e["mfe_usd_accion"], 2.0)
        self.assertAlmostEqual(e["mae_usd_accion"], 0.5)

    def test_fuera_de_velas(self):
        p = _op(1, 5, entrada="2026-11-01T09:35:00-04:00", salida="2026-11-01T09:55:00-04:00")
        self.assertIsNone(dm.excursion(p, self._velas()))
        self.assertIsNone(dm.excursion(_op(2, 5), None))

    def test_resumen_y_devueltas(self):
        ganadora = _op(1, 5, entrada="2026-12-14T09:35:00-05:00", salida="2026-12-14T09:55:00-05:00", ent=100.0, sal=100.5)
        devuelta = _op(2, -5, entrada="2026-12-14T09:40:00-05:00", salida="2026-12-14T09:50:00-05:00", ent=100.0, sal=99.5)
        r = dm.mfe_mae([ganadora, devuelta, _op(3, 1, ticker="ZZZ")], lambda tk: self._velas() if tk == "AAPL" else None)
        self.assertEqual(r["n_con_velas"], 2)
        self.assertEqual(r["n_sin_velas"], 1)
        self.assertEqual(r["n_devueltas"], 1)
        self.assertEqual(r["pct_devueltas"], 50.0)


class TestEstadisticas(unittest.TestCase):
    def test_bloque_completo_ignora_abiertas(self):
        abierta = _op(9, 0)
        abierta["pnl_usd_realizado"] = None
        e = dm.estadisticas([_op(1, 10), abierta], capital=1000)
        self.assertEqual(e["totales"]["n"], 1)
        self.assertIn("hora", e["grupos"])
        self.assertEqual(e["mfe_mae"]["n_con_velas"], 0)
        self.assertEqual(e["min_fiables"], dm.MIN_OPERACIONES_FIABLES)


if __name__ == "__main__":
    unittest.main()
