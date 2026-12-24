"""Fallos encontrados en la auditoría del 23-dic-2026: cada prueba falla sin su arreglo."""
import json
import os
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

import pandas as pd
from fastapi.testclient import TestClient

from api.main import crear_app
from nucleo import ciclo_vivo, diario_metricas, partes_entrada
from positions_manager import PositionManager
from sync_scheduler import calcular_fin_vela_ny, filtrar_velas_cerradas_intradia

NY = "America/New_York"


def _velas(inicio: str, cierres: list[float]) -> pd.DataFrame:
    idx = pd.date_range(inicio, periods=len(cierres), freq="5min", tz=NY)
    return pd.DataFrame({"Open": cierres, "High": cierres, "Low": cierres, "Close": cierres, "Volume": 1.0}, index=idx)


def _pos(**extra) -> dict:
    return {
        "id": "p1", "ticker": "AAPL", "direccion": "LONG", "estado": "ABIERTA", "marco": "5m", "setup": "-", "cantidad": 20.0,
        "precio_entrada": 100.0, "sl": 98.0, "sl_inicial": 98.0, "tp": None, "entrada_ts": "2026-12-22T09:59:00-05:00",
        **extra,
    }


def _cerrada(pid: str, pnl: float, r: float, origen: str = "", **extra) -> dict:
    p = _pos(id=pid, estado="CERRADA", cantidad=10.0, pnl_usd_realizado=pnl, r_realizado=r, precio_salida=101.0,
             pnl_pct_realizado=1.0, entrada_ts="2026-12-23T10:00:00-05:00", salida_ts="2026-12-23T11:00:00-05:00")
    if origen:
        p.update(es_parcial=True, posicion_origen_id=origen)
    return {**p, **extra}


class _ConCarpeta(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        d = Path(self._tmp.name)
        (d / "motor").mkdir()
        nombres = {
            "CONFIG_CSV": "user_config.csv", "SIGNALS_CSV": "senales.csv", "MOTOR_DIR": "motor", "NTFY_DIR": "ntfy",
            "POSITIONS_JSON": "positions.json", "PRESETS_JSON": "presets.json", "TICKER_CACHE_JSON": "cache.json",
        }
        entorno = patch.dict(os.environ, {f"TRADING_{k}": str(d / v) for k, v in nombres.items()})
        entorno.start()
        self.addCleanup(entorno.stop)
        self.dir = d


class TestCierreTemprano(_ConCarpeta):
    def setUp(self) -> None:
        super().setUp()
        (self.dir / "motor" / "calendario_macro.json").write_text(json.dumps({"cierres": {"2026-12-24": "13:00"}}))

    def test_velas_1h_y_4h_terminan_con_la_bolsa(self) -> None:
        for marco, inicio in (("1h", "12:30"), ("4h", "09:30")):
            t = pd.Timestamp(f"2026-12-24 {inicio}", tz=NY)
            self.assertEqual(calcular_fin_vela_ny(t, marco), pd.Timestamp("2026-12-24 13:00", tz=NY))
            df = pd.DataFrame({"Close": [1.0, 2.0]}, index=pd.DatetimeIndex([t - pd.Timedelta(days=1), t]))
            for hora, cerradas in (("12:59:59", 1), ("13:00:15", 2)):
                res, _ = filtrar_velas_cerradas_intradia(df, marco, pd.Timestamp(f"2026-12-24 {hora}", tz=NY))
                self.assertEqual(len(res), cerradas, (marco, hora))

    def test_horario_extendido_y_dia_normal(self) -> None:
        t = pd.Timestamp("2026-12-24 13:30", tz=NY)
        self.assertEqual(calcular_fin_vela_ny(t, "4h", incluir_extendido=True), pd.Timestamp("2026-12-24 17:00", tz=NY))
        t = pd.Timestamp("2026-12-23 13:30", tz=NY)
        self.assertEqual(calcular_fin_vela_ny(t, "4h"), pd.Timestamp("2026-12-23 16:00", tz=NY))


class TestPromediar(_ConCarpeta):
    VELAS = {"AAPL": {"5m": _velas("2026-12-22 10:00", [100, 101, 101.4, 101, 100, 99.2, 99, 99.2, 99.5, 99.4, 99.3, 99.3])}}

    def _promediada(self) -> dict:
        PositionManager.guardar_posiciones([_pos(cantidad=10.0)])
        PositionManager.anadir_a_posicion("p1", cantidad_extra=10, precio_extra=99.2, ts_referencia_iso="2026-12-22T10:26:00-05:00")
        return PositionManager.cargar_posiciones()[0]

    def test_no_inventa_un_1r_con_lo_recorrido_antes(self) -> None:
        antes = PositionManager.evaluar_posicion_con_velas(_pos(cantidad=10.0), self.VELAS)
        self.assertEqual(antes["mfe_r"], 0.7)
        pos = self._promediada()
        self.assertEqual([h["precio"] for h in pos["historial_scale_in"]], [99.2])  # se conserva en el archivo
        ev = PositionManager.evaluar_posicion_con_velas(pos, self.VELAS)
        self.assertLess(ev["mfe_r"], 1.0)
        self.assertFalse(ev["alcanzo_1r"])
        plan = {
            "direccion": "COMPRA", "acciones_compradas": 20,
            "tramos": [
                {"parte": 1, "tipo": "ahora", "acciones": 10, "precio": 100},
                {"parte": 2, "tipo": "retroceso", "acciones": 10, "precio": 99.2},
                {"parte": 3, "tipo": "retroceso", "acciones": 10, "precio": 98.8},
            ],
        }
        est = partes_entrada.estado_partes(
            {**pos, "plan_entrada": plan}, self.VELAS["AAPL"]["5m"], {**ev, "ahora_replay": "2026-12-22T11:00:00-05:00"}
        )
        self.assertEqual(est["tramos"][2]["estado"], "esperando")

    def test_un_1r_alcanzado_despues_de_promediar_si_cuenta(self) -> None:
        velas = {"AAPL": {"5m": _velas("2026-12-22 10:00", [100, 101, 101.4, 101, 100, 99.2, 99, 99.2, 100.5, 101.6, 101, 100.8])}}
        self.assertTrue(PositionManager.evaluar_posicion_con_velas(self._promediada(), velas)["alcanzo_1r"])


class TestVelaDeEntrada(_ConCarpeta):
    def test_solo_las_entradas_a_mano_cuentan_la_vela_de_su_hora(self) -> None:
        velas = {"AAPL": {"5m": _velas("2026-12-22 10:00", [100, 100, 100])}}
        velas["AAPL"]["5m"].iloc[1, 2] = 97.0  # el mínimo de las 10:05 toca el Stop
        for a_mano in (True, False):
            pos = PositionManager.abrir_posicion(
                ticker="AAPL", direccion="LONG", precio_entrada=100, cantidad=10, sl=98, permitir_duplicado=True,
                entrada_ts="2026-12-22T10:05:00-05:00", contar_vela_de_entrada=a_mano, nota=str(a_mano),
            ) if a_mano else {**_pos(entrada_ts="2026-12-22T10:05:00-05:00")}
            self.assertEqual(PositionManager.evaluar_posicion_con_velas(pos, velas)["sl_tocado"], a_mano)


class TestDiario(unittest.TestCase):
    OPS = [
        _cerrada("a1", 10.0, 1.0, "a"), _cerrada("a2", 20.0, 2.0, "a"),
        _cerrada("a", 30.0, 3.0, salida_ts="2026-12-23T12:00:00-05:00"), _cerrada("b", -10.0, -1.0),
    ]

    def test_las_partes_de_una_posicion_son_una_operacion(self) -> None:
        res = PositionManager.resumir_portafolio([], self.OPS)
        self.assertEqual((res["n_cerradas"], res["win_rate_pct"], res["r_promedio"]), (2, 50.0, 0.5))
        self.assertEqual(res["pnl_realizado_total_usd"], 50.0)
        tot = diario_metricas.estadisticas(self.OPS)["totales"]
        self.assertEqual((tot["n"], tot["expectativa_usd"], tot["rachas"]["ganadoras"]), (2, 25.0, 1))
        self.assertEqual(int(PositionManager.resumen_cerradas_por_setup(self.OPS)["Ops"].sum()), 2)

    def test_partes_antiguas_sin_posicion_de_origen(self) -> None:
        viejas = [_cerrada(i, 5.0, 1.0, entrada_ts="2026-12-15T10:00:07-05:00") for i in ("x", "y")]
        self.assertEqual(len(diario_metricas.unir_parciales(viejas)), 1)
        self.assertEqual(len(diario_metricas.unir_parciales([_cerrada("x", 5.0, 1.0), _cerrada("y", 5.0, 1.0)])), 2)


class TestLimiteDiario(_ConCarpeta):
    def test_solo_cuenta_lo_de_hoy(self) -> None:
        velas = pd.concat([_velas("2026-12-21 15:45", [150, 150, 150]), _velas("2026-12-22 10:00", [149, 148, 148])])
        ev = PositionManager.evaluar_posicion_con_velas(
            _pos(entrada_ts="2026-12-10T10:00:00-05:00"), {"AAPL": {"5m": velas}}
        )
        self.assertEqual((ev["pnl_usd"], ev["pnl_hoy_usd"]), (960.0, -40.0))
        perdida = _cerrada("z", -900.0, -1.0, salida_ts="2026-12-22T11:00:00-05:00")
        lim = PositionManager.evaluar_limite_perdida_diaria(
            [ev], [perdida], capital_cuenta=25000, activo=True, valor_limite=2.0, fecha_ref=date(2026, 12, 22)
        )
        self.assertTrue(lim["alcanzado"])
        self.assertEqual(lim["perdida_hoy_usd"], 940.0)


class TestAlertasFueraDelRadar(_ConCarpeta):
    def test_se_siguen_descargando(self) -> None:
        params = {"tickers": ["NVDA"], "alertas_precio_activas": [{"ticker": "aapl", "precio_objetivo": 400}]}
        self.assertEqual(ciclo_vivo.tickers_requeridos(params), ["NVDA", "AAPL", "SPY"])


class TestApi(_ConCarpeta):
    def setUp(self) -> None:
        super().setUp()
        self.api = TestClient(crear_app(), raise_server_exceptions=False)
        self.cab = {"origin": "http://127.0.0.1:8600"}
        PositionManager.guardar_posiciones([_pos()])

    def _post(self, ruta: str, **cuerpo):
        return self.api.post(f"/api{ruta}", json=cuerpo, headers=self.cab)

    def test_cerrar_rechaza_precios_y_fechas_imposibles(self) -> None:
        paquete = (None, {"tickers": ["AAPL"], "intra": TestPromediar.VELAS, "diario": {}})
        with patch("api.lectura_segura.leer_paquete_datos_vivo_seguro", return_value=paquete):
            for cuerpo in (
                {"precio_salida": 1, "salida_ts": "2026-12-22T10:30:00-05:00"},
                {"precio_salida": 100, "salida_ts": "2020-01-01T10:00:00-05:00"},
                {"precio_salida": 100, "salida_ts": "2035-01-01T10:00:00-05:00"},
                {"precio_salida": 100, "salida_ts": "basura"},
                {"precio_salida": 0},
                {"precio_salida": 100, "cantidad_cerrar": 0.00001},
            ):
                r = self._post("/posiciones/p1/cerrar", **cuerpo)
                self.assertEqual(r.status_code, 422, cuerpo)
                self.assertIsInstance(r.json()["detail"], str)
            # Los avisos mandan la hora de la última vela, que puede ser anterior a la entrada.
            r = self._post("/posiciones/p1/cerrar", precio_salida=101, salida_ts="2026-12-22T09:55:00-05:00")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["cerrada"]["salida_ts"], "2026-12-22T09:59:00-05:00")

    def test_corregir_el_precio_de_salida(self) -> None:
        PositionManager.cerrar_posicion("p1", precio_salida=101)
        with patch("nucleo.market_service._descargar_diario_ref_yf_puro", return_value=pd.DataFrame()):
            r = self.api.patch("/api/posiciones/cerradas/p1", json={"precio_salida": 103}, headers=self.cab)
        p = r.json()["posicion"]
        self.assertEqual((p["precio_salida"], p["pnl_usd_realizado"], p["r_realizado"]), (103.0, 60.0, 1.5))

    def test_no_promedia_otro_activo_ni_direccion(self) -> None:
        base = {"precio_entrada": 100, "cantidad": 1, "promediar_pos_id": "p1", "entrada_ts": "2026-12-22T10:30:00-05:00"}
        with patch("nucleo.market_service.MarketDataService.obtener_referencia_precio_fecha", return_value=None):
            for otro in ({"ticker": "NVDA", "direccion": "LONG"}, {"ticker": "AAPL", "direccion": "SHORT"}):
                self.assertEqual(self._post("/posiciones", **base, **otro).status_code, 422)
            self.assertEqual(self._post("/posiciones", **base, ticker="AAPL", direccion="LONG").status_code, 201)

    def test_valores_absurdos_y_datos_no_numericos(self) -> None:
        base = {"ticker": "AAPL", "direccion": "LONG", "precio_entrada": 100, "cantidad": 1}
        for malo in ({"marco": "99x"}, {"cantidad": 1e308}, {"nota": "x" * 2001}):
            self.assertEqual(self._post("/posiciones", **{**base, **malo}).status_code, 422, list(malo))
        r = self.api.post("/api/senales/eliminar", content=b'{"ids": NaN}', headers={**self.cab, "content-type": "application/json"})
        self.assertEqual(r.status_code, 422)

    def test_solo_responde_por_la_direccion_local(self) -> None:
        self.assertEqual(self.api.get("/api/posiciones", headers={"host": "evil.com"}).status_code, 400)
        for host in ("127.0.0.1:8600", "localhost:5173"):
            self.assertEqual(self.api.get("/api/posiciones", headers={"host": host}).status_code, 200)


if __name__ == "__main__":
    unittest.main()
