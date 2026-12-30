"""Escenarios complejos de 🌐 Contexto Macro y Eventos: eventos que coinciden con otros o con la escena, pausas,
calendario automático editado a mano y Cuadros del motor calculados en otro momento. Datos temporales aislados."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pandas as pd
from fastapi.testclient import TestClient

from api.main import app
from api.rutas import radar
from intraday_advisor import MultiTimeframeIntradayAdvisor as Asesor
from nucleo import calendario_macro as cal
from nucleo import config_persistencia, contexto_macro, macro_automatico, motor_estado
from nucleo import eventos_macro as em
from signal_history import SignalHistoryManager
from tests.test_api_ajustes_macro import _H, _env_aislado

NY = ZoneInfo("America/New_York")
HOY = "2027-01-13"


def _ev(evento="IPC", hora="08:30", impacto="ALTO", **extra) -> dict:
    return {
        "activo": True, "hora_ny": hora, "evento": evento, "impacto": impacto, "activos": "TODOS",
        "todo_el_dia": False, "fecha": HOY, "auto_id": "", **extra,
    }


def _asesor(**extra) -> Asesor:
    return Asesor(capital=25000.0, riesgo_pct=0.01, ratio_rr=2.0, **{"contexto_macro_activo": True, **extra})


def _mult(asesor: Asesor, score: float, hora: str, ticker: str = "AAPL"):
    return asesor._calcular_multiplicador_macro(score, hora, ticker, HOY)


def _banner(eventos, hora: str, **extra) -> str:
    base = dict(
        contexto_macro_activo=True, pausa_inmediata_noticia=False, alcance_pausa_noticia="Todos los activos",
        tickers_pausa_noticia="", eventos_macro=eventos, ventana_macro_min=15, hora_ref_hhmm=hora, fecha_ref=HOY,
    )
    return Asesor.evaluar_aviso_macro_banner(**{**base, **extra})


def _a_las(hora: str, dia: str = HOY) -> datetime:
    return datetime.fromisoformat(f"{dia}T{hora}:00").replace(tzinfo=NY)


class TestFuerzaDeLaSenal(unittest.TestCase):
    def test_un_evento_nunca_mejora_una_senal_que_la_escena_ya_frenaba(self):
        evento = [_ev("Confianza", "10:00", "BAJO")]
        a = _asesor(modo_macro="RIESGO_OFF", sesgo_macro="BAJISTA", mult_evento_macro=0.65, eventos_macro=evento)
        self.assertEqual(_mult(a, 7.0, "11:00")[0], 0.65)  # compra contra un mercado defensivo
        mult, en_ventana, etiqueta = _mult(a, 7.0, "10:00")
        self.assertEqual((mult, en_ventana, etiqueta), (0.65, True, "Confianza (BAJO)"))
        # A favor de la escena el evento sí frena.
        a = _asesor(modo_macro="RIESGO_ON", sesgo_macro="ALCISTA", mult_evento_macro=0.65, eventos_macro=evento)
        self.assertEqual(_mult(a, 7.0, "10:00")[0], 0.91)

    def test_fuerza_normal_o_reforzada_en_el_evento(self):
        evento = [_ev(hora="10:00")]
        normal = _asesor(modo_macro="RIESGO_OFF", sesgo_macro="BAJISTA", mult_evento_macro=1.0, eventos_macro=evento)
        self.assertEqual(_mult(normal, 7.0, "10:00")[0], 0.65)
        fuerte = _asesor(mult_evento_macro=1.2, eventos_macro=evento)
        self.assertEqual(_mult(fuerte, 7.0, "10:00")[0], 1.2)

    def test_pausa_por_noticia_de_unos_activos(self):
        a = _asesor(pausa_inmediata_noticia=True, alcance_pausa_noticia="Solo activos indicados", tickers_pausa_noticia="NVDA")
        self.assertEqual(_mult(a, 7.0, "11:00", "NVDA")[2], "PAUSA NOTICIA")
        self.assertEqual(_mult(a, 7.0, "11:00", "AAPL")[0], 1.0)
        # Sin elegir ninguno todavía no se para nada (antes se paraban todos).
        a = _asesor(pausa_inmediata_noticia=True, alcance_pausa_noticia="Solo activos indicados", tickers_pausa_noticia="")
        self.assertEqual(_mult(a, 7.0, "11:00")[0], 1.0)
        self.assertEqual(
            _banner([], "11:00", pausa_inmediata_noticia=True, alcance_pausa_noticia="Solo activos indicados"), ""
        )
        a = _asesor(pausa_inmediata_noticia=True)
        self.assertEqual(_mult(a, 7.0, "11:00")[2], "PAUSA NOTICIA")

    def test_la_bolsa_cerrada_no_toca_la_confluencia(self):
        festivo = _ev("Bolsa cerrada: Navidad", "09:30", "BAJO", todo_el_dia=True, auto_id=f"festivo|{HOY}")
        a = _asesor(mult_evento_macro=0.2, bloquear_evento_macro=True, eventos_macro=[festivo])
        self.assertEqual(_mult(a, 7.0, "11:00")[:2], (1.0, False))
        self.assertEqual(_banner([festivo], "11:00", bloquear_evento_macro=True), "")


class TestAvisos(unittest.TestCase):
    def test_uno_de_todo_el_dia_no_tapa_a_los_demas(self):
        evs = [_ev("Jackson Hole", todo_el_dia=True, impacto="BAJO"), _ev("Fed", "14:00")]
        self.assertIn("Fed", _banner(evs, "13:40"))
        self.assertIn("Jackson Hole", _banner(evs, "13:40"))
        p = {"contexto_macro_activo": True, "eventos_macro": evs}
        with patch.object(em, "momento", return_value=_a_las("10:00")):
            banner = _banner(evs, "10:00")
            self.assertNotIn("Fed", banner)
            self.assertEqual(em.aviso_del_dia(p, banner), "📅 **Hoy:** Fed (14:00 NY).")

    def test_dos_a_la_misma_hora_y_antes_de_que_salga(self):
        evs = [_ev("Inflación PCE"), _ev("PIB", impacto="MEDIO")]
        en_curso = _banner(evs, "08:32")
        self.assertIn("en curso", en_curso)
        self.assertIn("Inflación PCE", en_curso)
        self.assertIn("PIB", en_curso)
        # Diez minutos antes la ventana ya frena las señales, pero el dato no ha salido.
        antes = _banner(evs[:1], "08:20", bloquear_evento_macro=True)
        self.assertIn("en 10 min", antes)
        self.assertIn("señales pausadas", antes)
        self.assertNotIn("en curso", antes)

    def test_motivo_con_tres_horas(self):
        p = {"eventos_macro": [_ev("A", "08:30"), _ev("B", "10:00"), _ev("C", "14:00")]}
        self.assertEqual(em.motivo_cautela(p, "AAPL", _a_las("08:00")), "hoy a las 08:30, 10:00 y 14:00: A, B y C")

    def test_con_las_senales_en_pausa_no_se_pide_comprar_otra_parte(self):
        p = {"contexto_macro_activo": True, "pausa_inmediata_noticia": True}
        self.assertEqual(em.pausa_partes(p, "AAPL", _a_las("11:00")), "hay una pausa por noticia")
        p.update(alcance_pausa_noticia="Solo activos indicados", tickers_pausa_noticia="NVDA, TSLA")
        self.assertEqual(em.pausa_partes(p, "AAPL", _a_las("11:00")), "")
        self.assertTrue(em.pausa_partes(p, "TSLA", _a_las("11:00")))
        self.assertEqual(em.pausa_partes({**p, "contexto_macro_activo": False}, "TSLA", _a_las("11:00")), "")
        escena = {"modo_macro": "EVENTO_PROXIMO", "bloquear_evento_macro": True}
        self.assertTrue(em.pausa_partes(escena, "AAPL", _a_las("11:00")))


class TestCuadroDelMotor(unittest.TestCase):
    """El Cuadro que publicó el motor deja de valer si se calculó con un evento que ya no cuenta."""

    def _hechos(self, calculado: str, ahora: str, eventos: list, antes: list | None = None):
        params = {
            "marco": "5m", "tickers": ["AAPL"], "contexto_macro_activo": True, "ventana_macro_min": 15,
            "eventos_macro": eventos,
        }
        dia, hora = calculado.split(" ")
        asesor = SimpleNamespace(
            contexto_macro_activo=True, eventos_macro=eventos if antes is None else antes, ventana_macro_min=15,
            fecha_ref_macro=dia, hora_ref_macro=hora,
        )
        paquete = {"id": "x", "firma_eval": "f", "estado_ui": {}, "cuadros": (asesor, None, pd.DataFrame({"Ticker": ["AAPL"]}))}
        foto = {"params": params, "firma_eval": "f", "estado_ui": {}}
        with patch.object(em, "momento", return_value=_a_las(*reversed(ahora.split(" ")))):
            return radar._tableros_hechos(paquete, foto, params, {}, "5m")[0]

    def test_calculado_dentro_de_la_ventana_y_visto_despues(self):
        cierre = [_ev("La bolsa cierra antes", "13:00", "BAJO")]
        self.assertIsNone(self._hechos(f"{HOY} 13:05", f"{HOY} 18:00", cierre))
        self.assertIsNotNone(self._hechos(f"{HOY} 12:30", f"{HOY} 18:00", cierre))

    def test_evento_de_todo_el_dia_de_ayer_o_de_hoy(self):
        ev = [_ev("Aranceles", todo_el_dia=True)]
        self.assertIsNone(self._hechos(f"{HOY} 16:05", "2027-01-14 08:00", ev))
        self.assertIsNone(self._hechos("2027-01-12 16:05", f"{HOY} 08:00", ev))
        self.assertIsNotNone(self._hechos(f"{HOY} 11:00", f"{HOY} 11:04", ev))
        # Agregado o recuperado después de que el motor calculara.
        self.assertIsNone(self._hechos(f"{HOY} 11:00", f"{HOY} 11:04", ev, antes=[]))

    def test_un_dia_normal_se_reutiliza(self):
        self.assertIsNotNone(self._hechos("2027-01-12 16:05", f"{HOY} 07:00", [_ev(hora="14:00")]))
        festivo = [_ev("Bolsa cerrada", todo_el_dia=True, impacto="BAJO", auto_id=f"festivo|{HOY}")]
        self.assertIsNotNone(self._hechos("2027-01-12 16:05", f"{HOY} 11:00", festivo))


class TestCalendario(unittest.TestCase):
    AYER = date(2027, 1, 12)

    def _auto(self, tipo="ipc", fecha=HOY, **extra) -> dict:
        nombre, impacto, *_ = cal.TIPOS[tipo]
        return _ev(nombre, impacto=impacto, fecha=fecha, auto_id=f"{tipo}|{fecha}", **extra)

    def test_pasados_todos_la_tabla_queda_vacia(self):
        viejo = self._auto(fecha="2027-01-10")
        tabla, registro = cal.fusionar([viejo], [], {"grabados": {viejo["auto_id"]: viejo}}, self.AYER)
        self.assertEqual((tabla, registro["grabados"]), ([], {}))

    def test_adelantar_un_evento_no_lo_duplica_al_dia_siguiente(self):
        ev = self._auto()
        mio = {**ev, "fecha": "2027-01-12"}
        tabla, reg = cal.fusionar([mio], [ev], {"grabados": {ev["auto_id"]: ev}}, self.AYER)
        self.assertEqual([f["fecha"] for f in tabla], ["2027-01-12"])
        for _ in range(2):
            tabla, reg = cal.fusionar(tabla, [ev], reg, date(2027, 1, 13))
            self.assertEqual(tabla, [])

    def test_los_tuyos_van_en_su_fecha(self):
        apps = [self._auto(), self._auto("fed", "2027-01-27", hora="14:00")]
        mios = [_ev("Mío con fecha", "9:30", fecha="2027-01-20"), _ev("Mío de cada día", fecha="")]
        tabla, _ = cal.fusionar(mios, apps, {}, self.AYER)
        self.assertEqual(
            [f["evento"] for f in tabla],
            ["Mío de cada día", "Inflación (IPC)", "Mío con fecha", "Decisión de tasas de la Fed"],
        )
        self.assertEqual(tabla[2]["hora_ny"], "09:30")

    def test_editado_y_quitado_se_respetan(self):
        ev, otro = self._auto(), self._auto("fed", "2027-01-27", hora="14:00")
        reg = {"grabados": {ev["auto_id"]: ev}, "borrados": [otro["auto_id"]]}
        tabla, reg = cal.fusionar([{**ev, "activo": False}], [{**ev, "hora_ny": "09:00"}, otro], reg, self.AYER)
        self.assertEqual([(f["auto_id"], f["activo"], f["hora_ny"]) for f in tabla], [(ev["auto_id"], False, "08:30")])
        self.assertEqual(reg["borrados"], [otro["auto_id"]])


class TestMacroApi(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._env = patch.dict(os.environ, _env_aislado(Path(self._tmp.name)), clear=False)
        self._env.start()
        self.client = TestClient(app)
        cfg = config_persistencia.cargar_configuracion()
        config_persistencia.guardar_configuracion(cfg)

    def tearDown(self):
        self._env.stop()
        self._tmp.cleanup()

    def _guardar(self, eventos: list):
        return self.client.put("/api/ajustes", json={"compartidos": {"eventos_macro": eventos}}, headers=_H)

    def _leer(self) -> list:
        return self.client.get("/api/ajustes/macro").json()["valores"]["eventos_macro"]

    def test_quitar_el_ultimo_no_hace_aparecer_otro(self):
        self.assertEqual(self._guardar([_ev()]).status_code, 200)
        self.assertEqual(self._guardar([]).status_code, 200)
        self.assertEqual(config_persistencia.cargar_configuracion()["eventos_macro"], [])
        self.assertEqual(self._leer(), [])

    def test_activos_escritos_de_varias_formas(self):
        for texto, esperado in (
            ("spy qqq", "SPY, QQQ"), ("SPY;QQQ,, spy", "SPY, QQQ"), ("brk.b\n^vix", "BRK.B, ^VIX"),
            ("todos", "TODOS"), ("ALL", "TODOS"), ("AAPL, todos", "TODOS"), ("", "TODOS"),
        ):
            r = self._guardar([_ev(activos=texto)])
            self.assertEqual(r.status_code, 200, f"{texto}: {r.text}")
            self.assertEqual(self._leer()[0]["activos"], esperado, texto)
        r = self._guardar([_ev(activos="AAPL, ¿MSFT?")])
        self.assertEqual(r.status_code, 422)
        self.assertIn("¿MSFT?", r.json()["detail"]["errores"]["eventos_macro"])

    def test_borrar_la_hora_no_pone_otra_sin_avisar(self):
        r = self._guardar([_ev(hora="")])
        self.assertEqual(r.status_code, 422)
        self.assertIn("hora", r.json()["detail"]["errores"]["eventos_macro"])
        self.assertEqual(self._guardar([_ev(hora="", todo_el_dia=True)]).status_code, 200)
        self.assertEqual(self._guardar([_ev(hora="9:05")]).status_code, 200)
        self.assertEqual(self._leer()[0]["hora_ny"], "09:05")

    def test_fecha_a_medio_escribir(self):
        self.assertEqual(self._guardar([_ev(fecha="0202-01-13")]).status_code, 422)

    def test_con_mas_del_maximo_se_pueden_ir_quitando(self):
        cfg = config_persistencia.cargar_configuracion()
        muchos = [_ev(f"E{i}") for i in range(contexto_macro.MAX_EVENTOS + 5)]
        config_persistencia.guardar_configuracion({**cfg, "eventos_macro": muchos})
        self.assertEqual(self._guardar(muchos[1:]).status_code, 200)
        self.assertEqual(self._guardar([*muchos, _ev("otro")]).status_code, 422)

    def test_actas_de_la_fed_tres_semanas_despues(self):
        from datetime import date

        hoy = date(2026, 12, 30)
        with patch.object(cal, "_pagina", return_value=""), patch.object(cal, "leer_fed", return_value=["2026-10-28", "2026-12-09", "2027-01-27"]):
            datos = cal._bajar_fed(hoy)
        self.assertEqual(datos, {"fed": ["2027-01-27"], "actas": ["2026-12-30", "2027-02-17"]})
        filas = {f["auto_id"]: f for f in cal.filas_sugeridas(datos, [], {}, hoy)}
        self.assertEqual((filas["actas|2026-12-30"]["hora_ny"], filas["actas|2026-12-30"]["impacto"]), ("14:00", "MEDIO"))
        # Lo descargado hoy por una versión sin las actas se vuelve a leer.
        self.assertFalse(cal._leida({"leidas": {"fed": "2026-12-30"}, "fed": []}, "fed", hoy))
        self.assertTrue(cal._leida({"leidas": {"fed": "2026-12-30"}, **datos}, "fed", hoy))

    def test_sincronizar_quitar_recuperar(self):
        ruta = Path(self._tmp.name) / ".motor" / "calendario_macro.json"
        ruta.parent.mkdir(parents=True, exist_ok=True)
        hoy = cal._hoy_ny()
        ruta.write_text(json.dumps({"fed": [hoy.isoformat()]}))
        self._guardar([_ev("Mío", fecha="")])
        self.assertTrue(cal.sincronizar())
        self.assertFalse(cal.sincronizar())
        self.assertEqual([e["evento"] for e in self._leer()], ["Mío", "Decisión de tasas de la Fed"])
        self.assertEqual(self._guardar([e for e in self._leer() if not e.get("auto_id")]).status_code, 200)
        self.assertFalse(cal.sincronizar())
        aid = f"fed|{hoy.isoformat()}"
        self.assertEqual([e["auto_id"] for e in self.client.get("/api/ajustes/macro").json()["eventos_quitados"]], [aid])
        r = self.client.post("/api/ajustes/macro/recuperar-evento", json={"auto_id": aid}, headers=_H)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(self._leer()), 2)


class TestAutomatico(unittest.TestCase):
    REGIMEN = {
        "regimen": "TENDENCIA_ALCISTA", "titulo": "📈 Día de tendencia alcista", "modo_macro": "RIESGO_ON",
        "sesgo_macro": "ALCISTA",
    }

    def test_las_senales_grabadas_dicen_que_mercado_habia(self):
        params = {"escena_macro": "Automático", "modo_macro": "NORMAL", "sesgo_macro": "NEUTRAL", "eventos_macro": []}
        with patch.object(macro_automatico, "detectar", return_value=dict(self.REGIMEN)):
            aplicado = macro_automatico.aplicar(params, {"SPY": {}})
        antes, _, foto_antes = SignalHistoryManager.construir_snapshot_config(params, "5m", mult_macro=1.1)
        texto, _, foto = SignalHistoryManager.construir_snapshot_config(aplicado, "5m", mult_macro=1.1)
        self.assertIn("Apetito de riesgo / Alcista (1.10x)", texto)
        self.assertEqual(json.loads(foto)["contexto_macro"]["regimen"], "TENDENCIA_ALCISTA")
        # Siguen contando como los mismos ajustes que las ya grabadas.
        firma = SignalHistoryManager._firma_config_desde_snapshot
        self.assertEqual(firma(foto), firma(foto_antes))
        self.assertIn("Normal / Neutral", antes)

    def test_un_vix_de_hace_semanas_no_cuenta(self):
        with patch.object(macro_automatico, "_cargar_vix", return_value={"cierres": {"2026-12-01": 40.0}}):
            self.assertEqual(macro_automatico.vix_cierre_anterior(HOY), (None, ""))
            self.assertEqual(macro_automatico.vix_cierre_anterior("2026-12-07"), (40.0, "2026-12-01"))


if __name__ == "__main__":
    unittest.main()
