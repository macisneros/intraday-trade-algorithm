"""⚡ Cierre por condiciones: con qué marco y ajustes se evalúa, cuándo avisa y qué posiciones llevan la plantilla."""

import os
import tempfile
import unittest
from unittest import mock

import numpy as np
import pandas as pd

from nucleo.market_service import MarketDataService
from nucleo.notificador_ntfy import NtfyNotifierBase
from positions_manager import PositionManager, normalizar_condiciones_cierre, resumir_condiciones_cierre

_H = {"Origin": "http://127.0.0.1:8600"}


def _velas(fin: str, freq: str = "5min", n: int = 30) -> pd.DataFrame:
    c = np.full(n, 102.0)
    return pd.DataFrame(
        {"Open": c, "High": c + 0.3, "Low": c - 0.3, "Close": c, "Volume": 1000},
        index=pd.date_range(end=pd.Timestamp(fin, tz="America/New_York"), periods=n, freq=freq),
    )


def _pos(marco="5m", direccion="LONG", **cond) -> dict:
    return {
        "id": "p1", "ticker": "AAA", "direccion": direccion, "precio_entrada": 100.0, "cantidad": 10.0,
        "sl": 50.0 if direccion == "LONG" else 200.0, "tp": 200.0 if direccion == "LONG" else 50.0, "marco": marco,
        "estado": "ABIERTA", "entrada_ts": "2026-12-22T10:00:00-05:00",
        "condiciones_cierre": normalizar_condiciones_cierre({"activa": True, **cond}),
    }


def _fila(veredicto: str, score: float, impulso=None, **extra) -> dict:
    return {"Ticker": "AAA", "Veredicto": veredicto, "Score_Total": score, "Impulso_%": impulso, "Impulso": "-",
            "Quiebre_Brusco": False, "Estado_Previo": "COMPRA", **extra}


def _evaluar(pos: dict, fila: dict, fin: str = "2026-12-23 11:00", fin_marco: str | None = None) -> dict:
    datos = {"5m": _velas(fin)}
    if fin_marco:
        datos[pos["marco"]] = _velas(fin_marco, {"1h": "1h", "1D": "1D"}[pos["marco"]])
    return PositionManager.evaluar_posicion_con_velas(
        pos, {"AAA": datos}, motor_por_tk_marco={("AAA", pos["marco"]): fila}
    )


class TestReglas(unittest.TestCase):
    def test_esperar_por_un_filtro_cuenta_como_sin_direccion(self):
        for ver in ("ESPERAR / NEUTRAL", "ESPERAR (CONTRA MTF)", "ESPERAR (EVENTO MACRO)"):
            self.assertTrue(_evaluar(_pos(en_neutral=True), _fila(ver, 1.0))["condicion_cumplida"], ver)
            ev = _evaluar(_pos(usar_impulso_min=True), _fila(ver, -1.0))
            self.assertEqual((ev["condicion_cumplida"], ev["impulso_pct_motor"]), (True, 0.0), ver)
        # Frenada por un filtro, pero aún a tu favor: conserva su impulso.
        self.assertFalse(_evaluar(_pos(usar_impulso_min=True), _fila("ESPERAR (EXTENDIDO)", 6.0, 80))["condicion_cumplida"])
        self.assertFalse(_evaluar(_pos(en_neutral=True), _fila("COMPRA", 6.0))["condicion_cumplida"])

    def test_umbral_de_confluencia(self):
        def con(n):
            return {"activa": True, "usar_confluencia_min": True, "confluencia_min": n}

        # Los mismos casos que en web/src/posiciones/EditorCondicionesCierre.test.tsx.
        self.assertEqual(
            [resumir_condiciones_cierre(con(n)) for n in (4, 3.25, -0.5, 10)],
            ["Score<4.0", "Score<3.25", "Score<-0.5", "Score<10.0"],
        )
        self.assertEqual(len(PositionManager.validar_condiciones_cierre(con(-10))), 1)
        self.assertEqual(normalizar_condiciones_cierre(con(20))["confluencia_min"], 10.0)

    def test_mantener_abierta_dura_hasta_la_siguiente_vela_de_su_marco(self):
        fila = _fila("VENTA", -5.0)
        pos = _pos("1h", en_senal_contraria=True)
        ev = _evaluar(pos, fila, "2026-12-23 11:00", "2026-12-23 10:30")
        self.assertTrue(ev["condicion_cumplida"])
        pos["condicion_ignorada_ts"] = ev["vela_motor_ts"]
        self.assertFalse(_evaluar(pos, fila, "2026-12-23 11:25", "2026-12-23 10:30")["condicion_cumplida"])
        self.assertTrue(_evaluar(pos, fila, "2026-12-23 11:30", "2026-12-23 11:30")["condicion_cumplida"])

    def test_el_veredicto_de_otro_marco_no_vale(self):
        cuadro = pd.DataFrame([_fila("VENTA", -5.0)])
        for marco, cumplida in (("5m", True), ("1D", False)):
            ev = PositionManager.evaluar_posiciones_abiertas(
                [_pos(marco, en_senal_contraria=True)], {"AAA": {"5m": _velas("2026-12-23 11:00")}},
                cuadro_est=cuadro, marco_cuadro="5m",
            )[0]
            self.assertEqual(ev["condicion_cumplida"], cumplida, marco)

    def test_cada_posicion_se_evalua_con_los_ajustes_de_su_marco(self):
        def asesor(nombre):
            a = mock.Mock()
            a.generar_tableros.side_effect = lambda d, tks, marco: (None, pd.DataFrame([{"Ticker": t, "Veredicto": nombre} for t in tks]))
            return a

        propios = {"1D": asesor("de 1D")}
        r = MarketDataService.evaluar_motor_para_posiciones(
            advisor=asesor("a la vista"), posiciones=[_pos("5m"), _pos("1D"), _pos("4h")], datos_mtf_raw={"AAA": {}},
            marco_activo="5m", asesor_de_marco=propios.get,
        )
        # 4h aún no tiene ajustes propios: los del marco a la vista.
        self.assertEqual({k[1]: v["Veredicto"] for k, v in r.items()}, {"5m": "a la vista", "1D": "de 1D", "4h": "a la vista"})


class TestAvisos(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        red = mock.patch("nucleo.ntfy_transporte.requests.post", side_effect=AssertionError("sin red"))
        red.start()
        self.addCleanup(red.stop)
        self.n = NtfyNotifierBase(
            tema="t", alertar_posiciones=True, modo_async=False, sesion={}, registrar_historial=False,
            ruta_historial=os.path.join(tmp.name, "h.json"), ruta_historial_posiciones=os.path.join(tmp.name, "p.json"),
        )
        self.enviados: list[dict] = []
        env = mock.patch.object(self.n, "enviar", side_effect=lambda **k: self.enviados.append(k) or True)
        env.start()
        self.addCleanup(env.stop)

    def _ciclo(self, pos, veredicto, hora, dia="2026-12-23"):
        fin_marco = {"1h": f"{dia} {hora[:2]}:30", "1D": dia}.get(pos["marco"])
        ev = _evaluar(pos, _fila(veredicto, -5.0 if "VENTA" in veredicto else 5.0, 30), f"{dia} {hora}", fin_marco)
        return self.n.procesar_posiciones_abiertas([ev], marco="5m")

    def test_la_condicion_se_avisa_una_vez_por_episodio(self):
        pos = _pos("1D", en_senal_contraria=True)
        horas = [f"{h}:{m:02d}" for h in range(10, 16) for m in range(0, 60, 5)]
        self.assertEqual(sum(self._ciclo(pos, "VENTA", h) for h in horas), 1)
        self.assertIn("en 1D", self.enviados[0]["mensaje"])
        # Va y viene dentro de la misma vela: no se repite. Al día siguiente, tras haber dejado de cumplirse, sí.
        self.assertEqual(self._ciclo(pos, "COMPRA", "15:55"), 0)
        self.assertEqual(self._ciclo(pos, "VENTA", "15:55"), 0)
        self.assertEqual(self._ciclo(pos, "COMPRA", "10:00", "2026-12-24"), 0)
        self.assertEqual(self._ciclo(pos, "VENTA", "10:00", "2026-12-28"), 1)

    def test_otra_regla_vuelve_a_avisar_y_un_ciclo_sin_datos_no(self):
        pos = _pos("5m", en_senal_contraria=True)
        self.assertEqual(self._ciclo(pos, "VENTA", "11:00"), 1)
        self.assertEqual(self._ciclo(pos, "-", "11:05"), 0)
        self.assertEqual(self._ciclo(pos, "VENTA", "11:10"), 0)
        pos["condiciones_cierre"]["en_neutral"] = True
        self.assertEqual(self._ciclo(pos, "VENTA", "11:15"), 1)

    def test_desacelerando_dice_el_marco_de_la_posicion(self):
        pos = {**_pos("1D"), "condiciones_cierre": {}}
        self.assertEqual(sum(self._ciclo(pos, "COMPRA DESACELERANDO", h) for h in ("10:00", "11:00", "14:00")), 1)
        self.assertIn("(1D)", self.enviados[0]["mensaje"])


class TestPlantilla(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        rutas = {
            "TRADING_CONFIG_CSV": "c.csv", "TRADING_SIGNALS_CSV": "s.csv", "TRADING_MOTOR_DIR": "motor", "TRADING_NTFY_DIR": "ntfy",
            "TRADING_POSITIONS_JSON": "p.json", "TRADING_PRESETS_JSON": "pr.json", "TRADING_TICKER_CACHE_JSON": "t.json",
        }
        env = mock.patch.dict(os.environ, {k: os.path.join(tmp.name, v) for k, v in rutas.items()})
        env.start()
        self.addCleanup(env.stop)
        # Sin pedir precios a Yahoo.
        ref = mock.patch.object(MarketDataService, "obtener_referencia_precio_fecha", return_value=None)
        ref.start()
        self.addCleanup(ref.stop)
        from fastapi.testclient import TestClient

        from api.main import crear_app

        self.cl = TestClient(crear_app(), base_url="http://127.0.0.1:8600")

    def _plantilla(self, **cond):
        return self.cl.put("/api/posiciones/plantilla-condiciones", json={"condiciones": cond}, headers=_H)

    def _abrir(self, ticker, **extra):
        cuerpo = {"ticker": ticker, "direccion": "LONG", "precio_entrada": 100, "cantidad": 1, "marco": "1D",
                  "ignorar_limites_riesgo": True, "permitir_fuera_mercado": True, **extra}
        r = self.cl.post("/api/posiciones", json=cuerpo, headers=_H)
        self.assertEqual(r.status_code, 201, r.text)
        return r.json()

    def test_la_llevan_las_que_se_registran_sin_editor(self):
        self.assertFalse(self._abrir("AAA", origen="radar")["posicion"]["condiciones_cierre"]["activa"])
        self.assertEqual(self._plantilla(activa=True, en_senal_contraria=True).status_code, 200)
        for tk, origen in (("BBB", "radar"), ("CCC", "basico")):
            r = self._abrir(tk, origen=origen)
            self.assertTrue(r["posicion"]["condiciones_cierre"]["activa"], origen)
            self.assertIn("cierre por condiciones: Contraria", r["mensaje"])
        # En «Registrar Nueva Posición» manda lo que diga su editor.
        r = self._abrir("DDD", origen="manual", condiciones_cierre={"activa": False})
        self.assertFalse(r["posicion"]["condiciones_cierre"]["activa"])

    def test_no_guarda_una_plantilla_imposible(self):
        r = self._plantilla(activa=True, logica="Y", en_neutral=True, en_senal_contraria=True)
        self.assertEqual(r.status_code, 422)


if __name__ == "__main__":
    unittest.main()
