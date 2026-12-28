"""🪜 Entradas por partes: qué parte toca según lo que compraste de verdad, a qué precio y en qué marco."""
from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
import pandas as pd

from api.main import app
from nucleo import entrada_escalonada, motor_estado, partes_entrada
from nucleo.posiciones_vista import extraer_plan_ticker_desde_tablero
from positions_manager import TZ_NY, PositionManager


def _velas(filas: list[tuple[str, float, float, float, float]]) -> pd.DataFrame:
    return pd.DataFrame(
        [{"Open": o, "High": h, "Low": l, "Close": c} for _, o, h, l, c in filas],
        index=pd.DatetimeIndex([pd.Timestamp(t, tz="America/New_York") for t, *_ in filas]),
    )


def _plan(acciones: float = 10, fraccionadas: bool = False) -> dict:
    """3 partes a $100 con Stop en $95: 4 ahora, 3 si retrocede a $97.50 y 3 si la siguiente vela cierra sobre $100."""
    return entrada_escalonada.sugerir_entrada(
        direccion="COMPRA", precio=100, sl=95, r=5, acciones=acciones, fraccionadas=fraccionadas, regimen="LATERAL", prob_pct=40
    )


def _pos(compradas: float, marco: str = "5m", *, plan: dict | None = None, precio=None, sl=None, entradas=(1,)) -> dict:
    guardado = partes_entrada.plan_para_posicion(plan or _plan(), "LONG", precio, sl)
    return {
        "marco": marco, "entrada_ts": "2026-12-22T10:00:00-05:00", "precio_entrada": precio or 100.0,
        "plan_entrada": {**guardado, "acciones_compradas": compradas, "entradas": list(entradas)},
    }


TOCA = _velas([("2026-12-22 10:05", 100, 100.5, 97, 97.2)])
SUBE = _velas([("2026-12-22 10:05", 100, 101.5, 99.9, 101)])


def _toca(pos: dict, *args, **kw) -> tuple | None:
    s = partes_entrada.estado_partes(pos, *args, **kw)["siguiente"]
    return (s["parte"], s["acciones"]) if s else None


class TestPartes(unittest.TestCase):
    def test_quedarse_corto_en_la_parte_1_no_tapa_las_demas(self) -> None:
        self.assertEqual(_toca(_pos(4), TOCA), (2, 3.0))
        self.assertEqual(_toca(_pos(3), TOCA), (2, 4.0))  # con lo que faltó de la primera
        self.assertEqual(_toca(_pos(4.85, plan=_plan(12.17, True)), TOCA), (2, 3.669))
        self.assertEqual(_toca(_pos(3), pd.DataFrame()), (1, 1.0))  # sin otra que toque, sigue siendo la primera

    def test_la_parte_3_antes_que_la_2_no_se_vuelve_a_pedir(self) -> None:
        self.assertEqual(_toca(_pos(4), SUBE), (3, 3.0))
        est = partes_entrada.estado_partes(_pos(7, entradas=(1, 3)), SUBE)
        self.assertEqual([t["estado"] for t in est["tramos"]], ["entrada", "esperando", "entrada"])

    def test_retroceso_dentro_de_la_vela_de_entrada(self) -> None:
        for marco, inicio in (("4h", "2026-12-22 09:30"), ("1D", "2026-12-22 00:00"), ("1W", "2026-12-21 00:00")):
            vela = _velas([(inicio, 100, 101, 97, 97.2)])
            self.assertIsNone(_toca(_pos(4, marco), vela))
            self.assertEqual(_toca(_pos(4, marco), vela, None, TOCA), (2, 3.0), marco)
            # Un mínimo anterior a tu compra no cuenta.
            antes = _velas([("2026-12-22 09:35", 98, 99, 97, 98), ("2026-12-22 10:05", 100, 100.5, 99.5, 100)])
            self.assertIsNone(_toca(_pos(4, marco), vela, None, antes))

    def test_entrada_anterior_a_las_velas_de_5m(self) -> None:
        dias = _velas([("2026-12-23 00:00", 100, 100.5, 97, 97.2), ("2026-12-24 00:00", 97.5, 99, 97.6, 98)])
        finas = _velas([("2026-12-24 09:30", 98, 99, 97.6, 98)])
        self.assertEqual(_toca(_pos(4, "1D"), dias, None, finas), (2, 3.0))


class TestRiesgoDeLaParte(unittest.TestCase):
    """🪜 La parte que se propone cabe en tu riesgo máximo con el Stop de la posición, para no rechazarla al confirmarla."""

    POS = {"ticker": "CSCO", "direccion": "LONG", "cantidad": 25.91, "precio_entrada": 131.645, "sl": 128.89}

    def test_solo_propone_las_que_caben(self) -> None:
        # Arriesga 25.91 × 2.755 = $71.38; con un tope de $112.19 caben (112.19 − 71.38) / (130.07 − 128.89) = 34.58.
        self.assertEqual(partes_entrada.caben_por_riesgo(self.POS, 50, 130.07, 112.19), 34.58)
        self.assertEqual(partes_entrada.caben_por_riesgo(self.POS, 12.955, 130.07, 112.19), 12.955)
        # Con las fraccionadas apagadas y acciones enteras, enteras.
        self.assertEqual(partes_entrada.caben_por_riesgo({**self.POS, "cantidad": 26}, 50, 130.07, 112.19), 34.0)
        # Sin Stop o sin tope, las del plan.
        self.assertEqual(partes_entrada.caben_por_riesgo({**self.POS, "sl": None}, 50, 130.07, 112.19), 50)
        self.assertEqual(partes_entrada.caben_por_riesgo(self.POS, 50, 130.07, 0), 50)
        # En corto, al revés.
        corto = {"ticker": "CSCO", "direccion": "SHORT", "cantidad": 10, "precio_entrada": 100, "sl": 105}
        self.assertEqual(partes_entrada.caben_por_riesgo(corto, 50, 102, 80), 10)

    def test_si_ya_no_cabe_ninguna_lo_dice(self) -> None:
        pos = {**self.POS, "cantidad": 38.865, "precio_entrada": 132.17}
        sig = {"parte": 4, "tipo": "retroceso", "acciones": 12.955, "precio": 130.07, "cuando": "Si retrocede a $130.07"}
        hay = partes_entrada.con_riesgo(pos, sig, 130.07, 112.19, True)
        self.assertEqual((hay["acciones"], hay["por_riesgo"], hay["del_plan"]), (0.0, True, 12.955))
        texto = partes_entrada.texto_parte_pendiente(hay, True, "CSCO", sl=128.89)
        self.assertIn("ya no cabe ninguna acción más", texto)
        # Dice lo que pedía el plan, no «0 acc.».
        self.assertTrue(texto.startswith("Parte 4 pendiente: 12.955 acc. según el plan · si retrocede"), texto)
        self.assertNotIn(" 0 acc", partes_entrada.texto_parte_pendiente({**hay, "parcial": True}, True, "CSCO", sl=128.89))
        self.assertIs(partes_entrada.con_riesgo(pos, sig, 130.07, 200, True), sig)
        algo = partes_entrada.con_riesgo(self.POS, {**sig, "acciones": 50}, 130.07, 112.19, True)
        self.assertIn("el plan pedía 50", partes_entrada.texto_parte_lista("CSCO", algo, True, sl=128.89))


class TestPrecioReal(unittest.TestCase):
    def _precios(self, precio, sl, direccion="LONG", plan=None) -> list[float]:
        return [t["precio"] for t in partes_entrada.plan_para_posicion(plan or _plan(), direccion, precio, sl)["tramos"]]

    def test_los_niveles_se_cuentan_desde_tu_precio(self) -> None:
        self.assertEqual(self._precios(100, 95), [100, 97.5, 100])
        self.assertEqual(self._precios(100.4, 95), [100.4, 97.5, 100.4])  # el nivel sigue valiendo
        self.assertEqual(self._precios(97, 95), [97, 96, 97])  # compraste por debajo: medio R de tu precio
        self.assertEqual(self._precios(100, 98), [100, 99, 100])  # el nivel quedaba detrás del Stop
        self.assertEqual(self._precios(97, None), [97, 94.5, 97])  # sin Stop, la misma distancia
        self.assertEqual(self._precios(None, None), [100, 97.5, 100])
        venta = entrada_escalonada.sugerir_entrada(
            direccion="VENTA", precio=100, sl=105, r=5, acciones=10, regimen="LATERAL", prob_pct=40
        )
        self.assertEqual(self._precios(103, 105, "SHORT", venta), [103, 104, 103])
        self.assertIn("por debajo de $103.00", partes_entrada.plan_para_posicion(venta, "SHORT", 103, 105)["tramos"][2]["cuando"])

    def test_ni_mejora_mas_cara_ni_a_favor_perdiendo(self) -> None:
        barata = _velas([("2026-12-22 10:05", 96.9, 97.2, 96.8, 97.1)])
        self.assertEqual(_toca(_pos(4, precio=96.9, sl=95), barata), (3, 3.0))
        cara = _velas([("2026-12-22 10:05", 103, 103.2, 100.8, 101)])
        self.assertIsNone(_toca(_pos(4, precio=103, sl=95), cara))


class TestRegistro(unittest.TestCase):
    """El alta desde el Radar y a mano, con archivos y precios de mentira."""

    PARAMS = {
        "marco": "5m", "capital": 25000.0, "riesgo_pct": 0.05, "exposicion_max_pct": 100.0,
        "permitir_fraccionadas": True, "gestion_riesgo_activa": True, "tickers": ["PG"],
    }

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.ahora = datetime(2026, 12, 23, 11, 6, tzinfo=TZ_NY)
        env = {
            "TRADING_CONFIG_CSV": "user_config.csv", "TRADING_DB_PATH": "senales.db", "TRADING_SIGNALS_CSV": "senales.csv",
            "TRADING_MOTOR_DIR": ".motor", "TRADING_NTFY_DIR": ".ntfy", "TRADING_POSITIONS_JSON": "user_positions.json",
            "TRADING_PRESETS_JSON": "user_presets.json", "TRADING_TICKER_CACHE_JSON": ".ticker_cache.json",
        }
        velas = _velas([("2026-12-23 11:00", 100, 100.5, 99.5, 100)])
        paquete = {"tickers": ["PG"], "intra": {"PG": {"5m": velas}}, "diario": {}}
        for p in (
            patch.dict(os.environ, {k: str(self.base / v) for k, v in env.items()}),
            patch("api.lectura_segura.leer_paquete_datos_vivo_seguro", return_value=(None, paquete)),
            patch("nucleo.market_service.MarketDataService.obtener_referencia_precio_fecha", return_value=None),
            patch("api.rutas.posiciones._contexto_radar", return_value={"veredicto": "COMPRA"}),
            patch.object(PositionManager, "ahora_ny", side_effect=lambda: self.ahora),
        ):
            p.start()
            self.addCleanup(p.stop)
        self.ajustes()
        self.cliente = TestClient(app)

    def ajustes(self, **cambios) -> None:
        motor_estado.guardar_foto_config({"params": {**self.PARAMS, **cambios}, "estado_ui": {}, "ntfy_tema": ""})

    def alta(self, **campos) -> dict:
        r = self.cliente.post("/api/posiciones", json={
            "origen": "radar", "ticker": "PG", "direccion": "LONG", "precio_entrada": 100, "cantidad": 4, "sl": 95,
            "marco": "5m", "permitir_fuera_mercado": True, "permitir_duplicado": True, **campos,
        })
        self.assertEqual(r.status_code, 201, r.text)
        return PositionManager.cargar_posiciones()[-1]

    def niveles(self, pos: dict) -> list[float]:
        return [t["precio"] for t in pos["plan_entrada"]["tramos"]]

    def test_desde_el_radar_cuenta_desde_ahora_y_a_tu_precio(self) -> None:
        pos = self.alta(entrada_ts="2026-12-23T10:00:00-05:00", precio_entrada=97, plan_entrada=_plan())
        self.assertEqual(pos["entrada_ts"], "2026-12-23T11:00:00-05:00")
        self.assertEqual(self.niveles(pos), [97, 96, 97])
        self.assertEqual(pos["contexto_entrada"]["veredicto"], "COMPRA")

    def test_una_entrada_antigua_a_mano_no_lleva_la_senal_de_hoy(self) -> None:
        self.assertFalse(self.alta(origen="manual", entrada_ts="2026-12-21T10:00:00").get("contexto_entrada"))
        self.assertTrue(self.alta(origen="manual", entrada_ts="2026-12-23T10:55:00").get("contexto_entrada"))

    def test_corregir_precio_o_stop_mueve_las_partes_que_faltan(self) -> None:
        pid = self.alta(plan_entrada=_plan())["id"]
        self.assertEqual(self.niveles(PositionManager.actualizar_posicion(pid, precio_entrada=97)), [97, 96, 97])
        pid = self.alta(plan_entrada=_plan())["id"]
        self.assertEqual(self.niveles(PositionManager.actualizar_posicion(pid, sl=98)), [100, 99, 100])
        self.assertEqual(self.niveles(PositionManager.actualizar_posicion(pid, nota="x")), [100, 99, 100])

    def test_completar_una_entrada_fraccionada_con_las_fraccionadas_apagadas(self) -> None:
        pid = self.alta(cantidad=4.87, plan_entrada=_plan(12.17, True))["id"]
        self.ajustes(permitir_fraccionadas=False)
        for acciones, parte in ((3.65, 2), (3, 3)):
            r = self.cliente.post("/api/posiciones", json={
                "origen": "radar", "ticker": "PG", "direccion": "LONG", "precio_entrada": 100, "cantidad": acciones,
                "permitir_fuera_mercado": True, "promediar_pos_id": pid, "parte_plan": parte,
            })
            self.assertEqual(r.status_code, 201, r.text)
        self.assertEqual(PositionManager.cargar_posiciones()[-1]["cantidad"], 11.52)
        # Una que es de acciones enteras sigue sin admitir fracciones.
        entera = self.alta()["id"]
        r = self.cliente.post("/api/posiciones", json={
            "origen": "radar", "ticker": "PG", "direccion": "LONG", "precio_entrada": 100, "cantidad": 1.5,
            "permitir_fuera_mercado": True, "promediar_pos_id": entera,
        })
        self.assertEqual(r.status_code, 422)

    def test_la_vista_dice_los_festivos_y_los_cierres_tempranos(self) -> None:
        (self.base / ".motor").mkdir(exist_ok=True)
        (self.base / ".motor" / "calendario_macro.json").write_text(
            json.dumps({"festivos": {"2026-12-25": "Navidad"}, "cierres": {"2026-12-24": "13:00"}}), encoding="utf-8"
        )
        horario = self.cliente.get("/api/posiciones/vista").json()["horario_mercado"]
        self.assertEqual((horario["festivos"], horario["cierres"]), (["2026-12-25"], {"2026-12-24": "13:00"}))

    def test_sin_capital_libre_no_propone_acciones(self) -> None:
        velas = _velas([(f"2026-12-23 {h}:{m:02d}", 100, 101, 99, 100) for h in (10, 11) for m in range(0, 60, 5)])
        velas["ATR"] = 1.0
        datos = {"PG": {"5m": velas}}
        ocupa = {"id": "x", "ticker": "KO", "estado": "ABIERTA", "direccion": "LONG", "precio_entrada": 100.0, "cantidad": 250.0}
        for abiertas, params in (([ocupa], self.PARAMS), ([{**ocupa, "cantidad": 249.5}], {**self.PARAMS, "permitir_fraccionadas": False})):
            plan = extraer_plan_ticker_desde_tablero("PG", None, datos, params, posiciones_abiertas=abiertas)
            self.assertEqual(plan["cantidad"], 0.0)
            self.assertGreater(plan["sl"], 0)
        self.assertGreater(extraer_plan_ticker_desde_tablero("PG", None, datos, self.PARAMS, posiciones_abiertas=[])["cantidad"], 0)

    def test_antes_de_abrir_la_operacion_es_de_hoy(self) -> None:
        self.ahora = datetime(2026, 12, 24, 9, 29, tzinfo=TZ_NY)
        campos = {"entrada_ts": "2026-12-23T11:00:00-05:00"}
        self.assertEqual(self.alta(**campos)["entrada_ts"], "2026-12-24T09:29:00-05:00")
        r = self.cliente.post("/api/posiciones", json={
            "origen": "radar", "ticker": "PG", "direccion": "LONG", "precio_entrada": 100, "cantidad": 3, "sl": 95,
            "marco": "5m", **campos,
        })
        self.assertEqual(r.status_code, 422, r.text)  # Sin «Habilitar operación fuera de mercado».

    def sumar(self, pid: str, **campos) -> dict:
        self.alta(promediar_pos_id=pid, **campos)
        return next(p for p in PositionManager.cargar_posiciones() if p["id"] == pid)

    def test_la_comision_se_resta_al_cerrar_en_proporcion_a_lo_vendido(self) -> None:
        pid = self.alta(cantidad=4, comision=2)["id"]
        pos = self.sumar(pid, cantidad=4, comision=1.5)
        self.assertEqual((pos["comision"], pos["historial_scale_in"][-1]["comision"]), (3.5, 1.5))
        # Vender la mitad a $101: +$4 menos la mitad de la comisión.
        parcial = PositionManager.cerrar_posicion(pid, precio_salida=101, cantidad_cerrar=4)
        self.assertEqual((parcial["pnl_usd_realizado"], parcial["comision"]), (2.25, 1.75))
        abierta = next(p for p in PositionManager.cargar_posiciones() if p["id"] == pid)
        self.assertEqual(abierta["comision"], 1.75)
        # El resto, con lo que le quedaba; corregir el precio después la sigue restando.
        final = PositionManager.cerrar_posicion(pid, precio_salida=99)
        self.assertEqual(final["pnl_usd_realizado"], -5.75)
        cerrada = PositionManager.actualizar_posicion_cerrada(pid, precio_salida=102)
        self.assertEqual(cerrada["pnl_usd_realizado"], 6.25)
        # En una abierta se cambia (o se quita con 0) desde Gestionar Posición Abierta.
        otra = self.alta(cantidad=4)["id"]
        r = self.cliente.patch(f"/api/posiciones/{otra}", json={"comision": 0.15})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["posicion"]["comision"], 0.15)
        self.assertEqual(self.cliente.get("/api/posiciones/vista").json()["abiertas"][-1]["detalle"]["comision"], 0.15)
        self.assertNotIn("comision", self.cliente.patch(f"/api/posiciones/{otra}", json={"comision": 0}).json()["posicion"])
        # Sin comisión, todo como siempre.
        sin = self.alta(cantidad=3)
        self.assertNotIn("comision", sin)
        self.assertEqual(PositionManager.cerrar_posicion(sin["id"], precio_salida=101)["pnl_usd_realizado"], 3.0)

    def test_unir_dos_posiciones_abiertas_con_su_precio_medio(self) -> None:
        a = self.alta(cantidad=4, comision=1)["id"]
        b = self.alta(cantidad=6, precio_entrada=102, comision=0.5)["id"]
        otra_dir = self.alta(ticker="MSFT", cantidad=2)["id"]
        r = self.cliente.post("/api/posiciones/abiertas/unir", json={"ids": [a, otra_dir]})
        self.assertEqual(r.status_code, 422)
        self.assertIn("mismo activo", r.json()["detail"])
        r = self.cliente.post("/api/posiciones/abiertas/unir", json={"ids": [b, a]})
        self.assertEqual(r.status_code, 200, r.text)
        abiertas = {p["id"]: p for p in PositionManager.cargar_posiciones() if p["estado"] == "ABIERTA"}
        self.assertNotIn(b, abiertas, "la que entró después pasa a ser una compra de la primera")
        u = abiertas[a]
        self.assertEqual((u["cantidad"], u["precio_entrada"], u["comision"]), (10.0, 101.2, 1.5))
        self.assertEqual([(h["cantidad"], h["precio"]) for h in u["historial_scale_in"]], [(6.0, 102.0)])

    def test_la_comision_de_cierre_y_corregir_las_dos_en_una_cerrada(self) -> None:
        from nucleo import capital_cuenta

        pid = self.alta(cantidad=4, comision=1)["id"]
        r = self.cliente.post(f"/api/posiciones/{pid}/cerrar", json={"precio_salida": 101, "comision_cierre": 0.5})
        self.assertEqual(r.status_code, 200, r.text)
        cerrada = next(p for p in PositionManager.cargar_posiciones() if p["id"] == pid)
        self.assertEqual((cerrada["pnl_usd_realizado"], cerrada["comision"], cerrada["comision_cierre"]), (2.5, 1.0, 0.5))
        capital = capital_cuenta.capital_actual()
        # Corregir las comisiones recalcula la ganancia y el capital; 0 quita la de apertura.
        r = self.cliente.patch(f"/api/posiciones/cerradas/{pid}", json={"comision": 0, "comision_cierre": 1.5})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual((r.json()["detalle"]["comision"], r.json()["detalle"]["comision_cierre"]), (0.0, 1.5))
        self.assertEqual(r.json()["posicion"]["pnl_usd_realizado"], 2.5)
        r = self.cliente.patch(f"/api/posiciones/cerradas/{pid}", json={"comision_cierre": 3})
        self.assertEqual(r.json()["posicion"]["pnl_usd_realizado"], 1.0)
        self.assertAlmostEqual(capital_cuenta.capital_actual(), capital - 1.5, places=2)
        # El cierre masivo del día resta la de cierre de cada una.
        otra = self.alta(cantidad=3, comision=0.3)["id"]
        res = PositionManager.cerrar_todas_posiciones_abiertas(
            [{"id": otra, "precio_actual": 101.0}], salida_ts=self.ahora.isoformat(), comision_cierre=0.2
        )
        self.assertEqual(res["cerradas"][0]["pnl_usd_realizado"], 2.5)
        self.assertEqual(res["cerradas"][0]["comision_cierre"], 0.2)

    def test_al_promediar_una_operacion_nueva_se_anaden_sus_partes(self) -> None:
        # La primera operación ya entró entera (10 de 10); la nueva, por partes, empieza con su parte 1.
        pid = self.alta(origen="manual", entrada_ts="2026-12-23T10:00:00", cantidad=10, plan_entrada=_plan())["id"]
        pos = self.sumar(pid, cantidad=4, plan_entrada=_plan())
        plan = pos["plan_entrada"]
        self.assertEqual((plan["partes"], plan["entradas"], plan["acciones_compradas"]), (6, [1, 2, 3, 4], 14.0))
        self.assertEqual([t.get("desde", "") for t in plan["tramos"]][3:], [pos["historial_scale_in"][-1]["ts"]] * 3)
        # Su retroceso se mira desde esta compra: un mínimo de antes no cuenta.
        antes = _velas([("2026-12-23 10:30", 100, 100.5, 97, 97.2), ("2026-12-23 11:05", 100, 100.5, 99.5, 100)])
        despues = _velas([("2026-12-23 11:10", 100, 100.5, 97, 97.2)])
        self.assertEqual(partes_entrada.estado_partes(pos, antes)["proxima"]["parte"], 5)
        self.assertEqual(partes_entrada.estado_partes(pos, antes)["proxima"]["estado"], "esperando")
        self.assertEqual(_toca(pos, despues), (5, 3.0))
        # Corregir el Stop no mueve las partes de la operación nueva, que se cuentan desde su compra.
        self.assertEqual(self.niveles(PositionManager.actualizar_posicion(pid, sl=98))[3:], self.niveles(pos)[3:])

    def test_al_promediar_el_stop_y_el_objetivo_nuevos_pasan_a_la_posicion(self) -> None:
        pid = self.alta(tp=120)["id"]
        pos = self.sumar(pid, cantidad=4, precio_entrada=104, sl=97, tp=122, cambia_niveles=True)
        self.assertEqual((pos["sl"], pos["tp"], pos["sl_inicial"], pos["precio_entrada"]), (97.0, 122.0, 95.0, 102.0))
        # Sin `cambia_niveles` se quedan los de la posición, aunque se manden otros.
        pos = self.sumar(pid, cantidad=2, precio_entrada=102, sl=80, tp=200)
        self.assertEqual((pos["sl"], pos["tp"]), (97.0, 122.0))
        # Un Stop más lejano que el inicial pasa a ser el riesgo de verdad.
        self.assertEqual(self.sumar(pid, cantidad=1, sl=90, tp=122, cambia_niveles=True, ignorar_limites_riesgo=True)["sl_inicial"], 90.0)

    def test_si_aun_le_faltan_partes_la_compra_es_la_que_falta(self) -> None:
        pid = self.alta(plan_entrada=_plan())["id"]
        plan = self.sumar(pid, cantidad=3, plan_entrada=_plan())["plan_entrada"]
        self.assertEqual((plan["partes"], plan["acciones_compradas"]), (3, 7.0))

    def test_sin_plan_lo_que_habia_cuenta_como_una_parte_hecha(self) -> None:
        pid = self.alta(cantidad=5)["id"]
        plan = self.sumar(pid, cantidad=4, plan_entrada=_plan())["plan_entrada"]
        self.assertEqual([t["acciones"] for t in plan["tramos"]], [5.0, 4.0, 3.0, 3.0])
        self.assertEqual((plan["entradas"], plan["acciones_compradas"]), ([1, 2], 9.0))
        # Una operación nueva de una sola parte no cambia nada.
        otra = self.alta(cantidad=5)["id"]
        una = {"partes": 1, "direccion": "COMPRA", "tramos": [{"parte": 1, "tipo": "ahora", "pct": 100, "acciones": 4, "precio": 100}]}
        self.assertNotIn("plan_entrada", self.sumar(otra, cantidad=4, plan_entrada=una))

    def test_la_misma_suma_no_se_apunta_dos_veces(self) -> None:
        pos = self.alta()
        self.alta(cantidad=3, promediar_pos_id=pos["id"], tenia=4)
        r = self.cliente.post("/api/posiciones", json={
            "origen": "radar", "ticker": "PG", "direccion": "LONG", "precio_entrada": 100, "cantidad": 3, "marco": "5m",
            "promediar_pos_id": pos["id"], "tenia": 4,
        })
        self.assertEqual((r.status_code, PositionManager.cargar_posiciones()[0]["cantidad"]), (409, 7.0))

    def test_la_propuesta_cabe_siempre_en_tu_riesgo(self) -> None:
        for precio, atr in ((0.35, 0.001), (1.0853, 0.003), (93.6, 0.8), (69.91, 0.27), (461.81, 7.9)):
            velas = _velas([("2026-12-23 11:00", precio, precio, precio, precio)])
            velas["ATR"] = atr
            for fraccionadas in (True, False):
                params = {**self.PARAMS, "capital": 22792.72, "riesgo_pct": 0.005, "permitir_fraccionadas": fraccionadas}
                for direccion in ("LONG", "SHORT"):
                    with self.subTest(precio=precio, fraccionadas=fraccionadas, direccion=direccion):
                        p = extraer_plan_ticker_desde_tablero(
                            "PG", None, {"PG": {"5m": velas}}, params, direccion_override=direccion, posiciones_abiertas=[]
                        )
                        datos = {"direccion": direccion, "precio_entrada": p["precio_entrada"], "cantidad": p["cantidad"], "sl": p["sl"]}
                        self.assertGreater(p["cantidad"], 0)
                        self.assertEqual(PositionManager.validar_niveles_posicion(**datos, tp=p["tp"]), [])
                        errores, _ = PositionManager.validar_riesgo_y_capital_posicion(
                            **datos, posiciones_abiertas=[], capital_cuenta=22792.72, riesgo_pct=0.005,
                            exposicion_max_pct=100.0, permitir_fraccionadas=fraccionadas,
                        )
                        self.assertEqual(errores, [])


if __name__ == "__main__":
    unittest.main()
