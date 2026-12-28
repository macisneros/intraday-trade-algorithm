"""🌱 Operaciones por partes del modo básico: escenarios complicados que antes fallaban."""
from __future__ import annotations

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
import pandas as pd

from api.main import app
from api.rutas.grafico import _posiciones
from api.rutas.radar import _posiciones_basico
from nucleo import entrada_escalonada, motor_estado, partes_entrada, salida_escalonada
from positions_manager import PositionManager

NY = "America/New_York"


def _velas(filas: list[tuple[str, float, float, float, float]]) -> pd.DataFrame:
    return pd.DataFrame(
        [{"Open": o, "High": h, "Low": l, "Close": c} for _, o, h, l, c in filas],
        index=pd.DatetimeIndex([pd.Timestamp(t, tz=NY) for t, *_ in filas]),
    )


def _plan(acciones: float = 10, fraccionadas: bool = True) -> dict:
    """3 partes a $100 con Stop en $95 y riesgo total de $5 por acción."""
    return entrada_escalonada.sugerir_entrada(
        direccion="COMPRA", precio=100, sl=95, r=5, acciones=acciones, fraccionadas=fraccionadas, regimen="LATERAL", prob_pct=40
    )


TOCA = _velas([("2026-12-22 10:05", 99, 99.5, 97, 97.2)])


class TestReparto(unittest.TestCase):
    def test_con_pocas_acciones_enteras_ninguna_parte_se_queda_en_cero(self) -> None:
        for n in range(1, 30):
            entrada = [t["acciones"] for t in _plan(n, False)["tramos"]]
            plan_s = salida_escalonada.sugerir_salida(direccion="COMPRA", precio=100, sl=95, acciones=n, tp=115)
            for partes in (entrada, [t["acciones"] for t in plan_s["tramos"]]):
                self.assertEqual(sum(partes), n)
                self.assertGreater(min(partes), 0, (n, partes))
        self.assertEqual([t["acciones"] for t in _plan(3, False)["tramos"]], [1, 1, 1])
        self.assertEqual([t["acciones"] for t in _plan(4, False)["tramos"]], [2, 1, 1])

    def test_cantidades_diminutas_no_dan_por_hecha_una_parte_sin_comprar(self) -> None:
        plan = partes_entrada.plan_para_posicion(_plan(0.03), "LONG", 100, 95)
        pos = {"marco": "5m", "entrada_ts": "2026-12-22T10:00:00-05:00", "precio_entrada": 100.0}
        est = partes_entrada.estado_partes({**pos, "plan_entrada": {**plan, "acciones_compradas": 0.012}}, TOCA)
        self.assertEqual([t["estado"] for t in est["tramos"]][:2], ["entrada", "lista"])
        # Con cantidades normales, el redondeo del bróker a centésimas sigue contando como completa.
        plan = partes_entrada.plan_para_posicion(_plan(11.815), "LONG", 100, 95)
        est = partes_entrada.estado_partes({**pos, "plan_entrada": {**plan, "acciones_compradas": 11.81}}, TOCA)
        self.assertIn("entraste con todo", est["en_curso_texto"])

    def test_en_1d_antes_de_abrir_la_vela_siguiente_es_la_de_hoy(self) -> None:
        plan = {**partes_entrada.plan_para_posicion(_plan(), "LONG", 100, 95), "acciones_compradas": 4.0}
        hoy = _velas([("2026-12-22 00:00", 100, 102, 99.9, 101.5)])

        def parte_3(entrada: str, marco: str = "1D") -> str:
            pos = {"marco": marco, "entrada_ts": entrada, "precio_entrada": 100.0, "plan_entrada": plan}
            return partes_entrada.estado_partes(pos, hoy)["tramos"][2]["estado"]

        self.assertEqual(parte_3("2026-12-22T08:00:00-05:00"), "lista")
        self.assertEqual(parte_3("2026-12-22T10:00:00-05:00"), "esperando")
        self.assertEqual(parte_3("2026-12-22T00:00:00-05:00"), "esperando")  # En Replay: la vela en la que entraste.


class BaseBasico(unittest.TestCase):
    """Altas y partes desde las tarjetas, con archivos de mentira. Riesgo máximo: $50, justo el del plan."""

    PARAMS = {
        "marco": "5m", "capital": 25000.0, "riesgo_pct": 0.002, "exposicion_max_pct": 100.0,
        "permitir_fraccionadas": True, "gestion_riesgo_activa": True, "tickers": ["PG"],
    }

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = {
            "TRADING_CONFIG_CSV": "user_config.csv", "TRADING_DB_PATH": "senales.db", "TRADING_SIGNALS_CSV": "senales.csv",
            "TRADING_MOTOR_DIR": ".motor", "TRADING_NTFY_DIR": ".ntfy", "TRADING_POSITIONS_JSON": "user_positions.json",
            "TRADING_PRESETS_JSON": "user_presets.json", "TRADING_TICKER_CACHE_JSON": ".ticker_cache.json",
        }
        for p in (
            patch.dict(os.environ, {k: str(Path(tmp.name) / v) for k, v in env.items()}),
            patch("api.lectura_segura.leer_paquete_datos_vivo_seguro", return_value=(None, None)),
            patch("nucleo.market_service.MarketDataService.obtener_referencia_precio_fecha", return_value=None),
            patch("api.rutas.posiciones._contexto_radar", return_value={}),
        ):
            p.start()
            self.addCleanup(p.stop)
        motor_estado.guardar_foto_config({"params": self.PARAMS, "estado_ui": {}, "ntfy_tema": ""})
        self.cliente = TestClient(app)

    def enviar(self, **campos):
        return self.cliente.post("/api/posiciones", json={
            "origen": "basico", "ticker": "PG", "direccion": "LONG", "precio_entrada": 100, "cantidad": 4, "sl": 95, "tp": 115,
            "marco": "5m", "permitir_fuera_mercado": True, "entrada_ts": "2026-12-22T10:00:00-05:00", **campos,
        })

    def alta(self, **campos) -> str:
        r = self.enviar(plan_entrada=_plan(), **campos)
        self.assertEqual(r.status_code, 201, r.text)
        return r.json()["posicion"]["id"]

    def tarjeta(self, df: pd.DataFrame = TOCA, senal: str = "", **params) -> dict:
        todas = PositionManager.cargar_posiciones()
        datos = {"PG": {"5m": df}}
        evs = PositionManager.evaluar_posiciones_abiertas(todas, datos)
        for ev in evs:
            ev.update(senal_marco=senal, ahora_replay="2026-12-22T11:00:00-05:00")
        return _posiciones_basico(todas, evs, datos, {**self.PARAMS, **params})[0]


class TestBasico(BaseBasico):
    def test_la_misma_parte_no_se_suma_dos_veces(self) -> None:
        pid = self.alta()
        parte = {"promediar_pos_id": pid, "parte_plan": 2, "cantidad": 3, "precio_entrada": 97.5, "tenia": 4}
        self.assertEqual(self.enviar(**parte).status_code, 201)
        for forzar in (False, True):
            r = self.enviar(**parte, ignorar_limites_riesgo=forzar)
            self.assertEqual(r.status_code, 409)
            self.assertIn("ahora tienes 7 acc", r.json()["detail"])
        self.assertEqual(PositionManager.cargar_posiciones()[0]["cantidad"], 7)
        # En dos trozos sí: el segundo ya sabe lo que llevas.
        self.assertEqual(self.enviar(**{**parte, "parte_plan": 3, "cantidad": 1, "tenia": 7}).status_code, 201)

    def test_unos_centavos_mas_caro_no_es_un_error_pero_pasarse_de_verdad_si(self) -> None:
        self.assertEqual(self.enviar(cantidad=10, precio_entrada=100.2).status_code, 201)
        r = self.enviar(cantidad=10, precio_entrada=100.4)
        self.assertEqual(r.status_code, 422)
        self.assertIn("Riesgo Máx.", r.json()["detail"])
        # Al registrar en Posiciones, donde eliges tú las acciones, el límite sigue siendo exacto.
        self.assertEqual(self.enviar(origen="manual", cantidad=10, precio_entrada=100.1).status_code, 422)

    def test_sin_gestion_de_riesgo_no_se_proponen_partes(self) -> None:
        self.alta()
        self.assertEqual(self.tarjeta()["siguiente"]["parte"], 2)
        sin = self.tarjeta(gestion_riesgo_activa=False)
        self.assertIsNone(sin["siguiente"])
        self.assertEqual(sin["en_curso_texto"], "✅ En curso")

    def test_no_ofrece_anadir_acciones_cuando_no_conviene(self) -> None:
        self.alta()
        self.assertTrue(self.tarjeta()["puede_anadir"])
        self.assertFalse(self.tarjeta(senal="VENTA")["puede_anadir"])
        for precio in (94.5, 105.5, 116):  # Stop tocado, +1R y objetivo.
            vela = _velas([("2026-12-22 10:05", 99, max(99, precio), min(99, precio), precio)])
            self.assertFalse(self.tarjeta(vela)["puede_anadir"], precio)

    def test_la_tarjeta_sabe_de_que_marco_y_portafolio_es(self) -> None:
        self.alta(marco="1D")
        t = self.tarjeta()
        self.assertEqual((t["marco"], t["de_portafolio"]), ("1D", False))

    def test_el_grafico_mide_la_r_con_el_stop_inicial(self) -> None:
        pid = self.alta()
        PositionManager.actualizar_posicion(pid, sl=101.0)
        self.assertEqual((_posiciones("PG")[0]["sl"], _posiciones("PG")[0]["riesgo_unitario"]), (101.0, 5.0))


if __name__ == "__main__":
    unittest.main()
