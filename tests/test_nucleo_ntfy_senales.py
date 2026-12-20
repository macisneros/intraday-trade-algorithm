"""Pruebas unitarias para `nucleo/ntfy_senales.py`, `ntfy_estado.py`, `ntfy_formato.py` y `notificador_ntfy.py`."""
from __future__ import annotations

import base64
from datetime import datetime
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pandas as pd

from nucleo import historial_notificaciones as hist_notif
from nucleo.notificador_ntfy import NtfyNotifierBase
from nucleo.ntfy_estado import _marco_retomado
from nucleo.ntfy_formato import (
    _MAX_BYTES_MENSAJE,
    _con_vela,
    _recortar_resumen_movil,
    texto_desde,
    texto_vela,
)


TZ_NY = ZoneInfo("America/New_York")


def _entorno_aislado(tmp: Path) -> dict[str, str]:
    return {
        "TRADING_CONFIG_CSV": str(tmp / "user_config.csv"),
        "TRADING_DB_PATH": str(tmp / "senales.db"),
        "TRADING_SIGNALS_CSV": str(tmp / "senales.csv"),
        "TRADING_MOTOR_DIR": str(tmp / "motor"),
        "TRADING_NTFY_DIR": str(tmp / "ntfy"),
        "TRADING_POSITIONS_JSON": str(tmp / "positions.json"),
        "TRADING_PRESETS_JSON": str(tmp / "presets.json"),
        "TRADING_TICKER_CACHE_JSON": str(tmp / "ticker_cache.json"),
    }


def _decodificar_titulo_header(valor: str) -> str:
    txt = str(valor or "")
    if txt.startswith("=?utf-8?B?") and txt.endswith("?="):
        return base64.b64decode(txt[10:-2]).decode("utf-8")
    return txt


class _FakeResp:
    def __init__(self, status_code: int = 200) -> None:
        self.status_code = status_code


class _NotificadorTest(NtfyNotifierBase):
    """Subclase de prueba que intercepta todos los POST sin acceso a red."""

    def __init__(self, envios: list[dict], status_fn=None, **kwargs) -> None:
        super().__init__(**kwargs)
        self._envios = envios
        self._status_fn = status_fn or (lambda _url, _headers, _body: 200)

    def _obtener_post_fn(self):
        def _fake_post(url, data=b"", headers=None, timeout=None):
            headers = headers or {}
            body = data.decode("utf-8") if isinstance(data, (bytes, bytearray)) else str(data)
            titulo = _decodificar_titulo_header(headers.get("Title", ""))
            code = int(self._status_fn(url, headers, body))
            self._envios.append({"url": url, "titulo": titulo, "mensaje": body, "status": code})
            return _FakeResp(code)

        return _fake_post


def _cuadro(filas: list[dict]) -> pd.DataFrame:
    return pd.DataFrame(filas)


def _datos_mtf_vela(tickers: list[str], marco: str, ts_iso: str) -> dict:
    idx = pd.DatetimeIndex([pd.Timestamp(ts_iso)])
    df = pd.DataFrame({"Close": [100.0]}, index=idx)
    return {tk: {marco: df} for tk in tickers}


def _fake_datetime_cls(dt_fijo: datetime):
    class _FakeDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return dt_fijo.astimezone(tz) if tz is not None else dt_fijo.replace(tzinfo=None)

    return _FakeDatetime


class TestNucleoNtfySenales(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)
        self._env_patch = patch.dict(os.environ, _entorno_aislado(self.tmp_dir))
        self._env_patch.start()
        NtfyNotifierBase.reiniciar_estado_red()

    def tearDown(self) -> None:
        NtfyNotifierBase.reiniciar_estado_red()
        self._env_patch.stop()
        self._tmp.cleanup()

    def _crear(self, envios: list[dict], *, status_fn=None, sesion=None, **kwargs) -> _NotificadorTest:
        base = {
            "tema": "tema-test",
            "modo_async": False,
            "registrar_historial": True,
            "ntfy_movil_senales": True,
            "browser_senales": False,
            "sesion": {} if sesion is None else sesion,
        }
        base.update(kwargs)
        return _NotificadorTest(envios, status_fn=status_fn, **base)

    def test_senal_nueva_una_sola_vez_y_sin_duplicados_en_misma_o_siguiente_vela(self) -> None:
        envios: list[dict] = []
        n = self._crear(envios)
        v1 = "2026-12-18 10:00:00-05:00"
        v2 = "2026-12-18 10:05:00-05:00"
        v3 = "2026-12-18 10:10:00-05:00"

        with patch("nucleo.ntfy_senales.time.time", return_value=1_700_000_000.0):
            # 1) Primera señal COMPRA -> avisa 1 vez
            c = _cuadro([{"Ticker": "NVDA", "Veredicto": "COMPRA", "Score_Total": 7.8, "RVOL": 1.6}])
            self.assertEqual(n.procesar_cuadro(c, marco="5m", datos_mtf=_datos_mtf_vela(["NVDA"], "5m", v1)), 1)
            self.assertEqual(len(envios), 1)
            self.assertIn("🆕", envios[0]["titulo"])
            self.assertIn("NVDA", envios[0]["titulo"])

            # 2) Misma vela -> NO repite
            self.assertEqual(n.procesar_cuadro(c, marco="5m", datos_mtf=_datos_mtf_vela(["NVDA"], "5m", v1)), 0)

            # 3) Vela siguiente manteniendo COMPRA -> NO repite
            self.assertEqual(n.procesar_cuadro(c, marco="5m", datos_mtf=_datos_mtf_vela(["NVDA"], "5m", v2)), 0)

            # 4) Rebote COMPRA -> NEUTRAL -> COMPRA dentro de la MISMA vela v1 -> bloqueado por avisadas
            c_neu = _cuadro([{"Ticker": "NVDA", "Veredicto": "NEUTRAL", "Score_Total": 0.5, "RVOL": 1.0}])
            n.alertar_desaceleracion = False
            n.procesar_cuadro(c_neu, marco="5m", datos_mtf=_datos_mtf_vela(["NVDA"], "5m", v1))
            self.assertEqual(n.procesar_cuadro(c, marco="5m", datos_mtf=_datos_mtf_vela(["NVDA"], "5m", v1)), 0)

            # 5) En una vela nueva v3, tras neutro vuelve a COMPRA -> SÍ avisa
            n.procesar_cuadro(c_neu, marco="5m", datos_mtf=_datos_mtf_vela(["NVDA"], "5m", v2))
            self.assertEqual(n.procesar_cuadro(c, marco="5m", datos_mtf=_datos_mtf_vela(["NVDA"], "5m", v3)), 1)

            # 6) Inversión directa COMPRA -> VENTA en la vela siguiente -> SÍ avisa
            v4 = "2026-12-18 10:15:00-05:00"
            c_v = _cuadro([{"Ticker": "NVDA", "Veredicto": "VENTA", "Score_Total": -8.1, "RVOL": 2.0}])
            self.assertEqual(n.procesar_cuadro(c_v, marco="5m", datos_mtf=_datos_mtf_vela(["NVDA"], "5m", v4)), 1)
            self.assertEqual(len(envios), 3)

    def test_regla_20_minutos_al_volver_a_un_marco(self) -> None:
        # Prueba unitaria directa de _marco_retomado
        hist: dict = {}
        ret, _ = _marco_retomado(hist, "5m", 1000.0)
        self.assertFalse(ret)
        ret, _ = _marco_retomado(hist, "15m", 1100.0)
        self.assertTrue(ret)  # primer cambio a 15m nunca visto mientras 5m estaba activo
        # Volver a 5m a los 10 minutos (<= 1200s): NO retomado
        ret, _ = _marco_retomado(hist, "5m", 1000.0 + 600.0)
        self.assertFalse(ret)
        # Pasar a 15m y volver a 5m tras > 20 minutos (> 1200s): SÍ retomado
        _marco_retomado(hist, "15m", 1700.0)
        ret, _ = _marco_retomado(hist, "5m", 1000.0 + 600.0 + 1201.0)
        self.assertTrue(ret)

        # Flujo integrado en procesar_cuadro: volver tras >20 min dispara resumen sin 🆕 sueltos ni 🆕 después
        envios: list[dict] = []
        n = self._crear(envios)
        v1 = "2026-12-18 10:00:00-05:00"
        v2 = "2026-12-18 10:25:00-05:00"
        c_5m = _cuadro([{"Ticker": "AAPL", "Veredicto": "COMPRA", "Score_Total": 7.5, "RVOL": 1.3}])
        c_15m = _cuadro([{"Ticker": "MSFT", "Veredicto": "NEUTRAL", "Score_Total": 0.0, "RVOL": 1.0}])

        with patch("nucleo.ntfy_senales.time.time", return_value=10_000.0):
            self.assertEqual(n.procesar_cuadro(c_5m, marco="5m", datos_mtf=_datos_mtf_vela(["AAPL"], "5m", v1)), 1)
        envios.clear()

        # Cambia a 15m
        with patch("nucleo.ntfy_senales.time.time", return_value=10_060.0):
            n.procesar_cuadro(c_15m, marco="15m", datos_mtf=_datos_mtf_vela(["MSFT"], "15m", v1))
        envios.clear()

        # Vuelve a 5m después de 25 min (> 20 min) con una señal nueva NVDA además de AAPL
        c_5m_ret = _cuadro(
            [
                {"Ticker": "AAPL", "Veredicto": "COMPRA", "Score_Total": 7.5, "RVOL": 1.3},
                {"Ticker": "NVDA", "Veredicto": "VENTA", "Score_Total": -8.2, "RVOL": 1.9},
            ]
        )
        with patch("nucleo.ntfy_senales.time.time", return_value=10_000.0 + 1500.0):
            enviados_indiv = n.procesar_cuadro(
                c_5m_ret, marco="5m", datos_mtf=_datos_mtf_vela(["AAPL", "NVDA"], "5m", v2)
            )
            self.assertEqual(enviados_indiv, 0)  # sin 🆕 sueltos al retomar
            self.assertTrue(n.ajustes_cambiados)
            self.assertTrue(n.enviar_resumen_si_toca(c_5m_ret, "5m"))

        self.assertEqual(len(envios), 1)
        self.assertIn("Señales vigentes en 5m: 2", envios[0]["titulo"])

        # En el ciclo siguiente (mismo estado) NO debe salir ningún 🆕 duplicado
        envios.clear()
        with patch("nucleo.ntfy_senales.time.time", return_value=10_000.0 + 1800.0):
            self.assertEqual(
                n.procesar_cuadro(c_5m_ret, marco="5m", datos_mtf=_datos_mtf_vela(["AAPL", "NVDA"], "5m", v2)),
                0,
            )
            self.assertFalse(n.enviar_resumen_si_toca(c_5m_ret, "5m"))
        self.assertEqual(envios, [])

    def test_resumen_al_abrir_el_mercado_en_nuevo_dia_ny(self) -> None:
        envios: list[dict] = []
        n = self._crear(envios)
        v1 = "2026-12-17 15:55:00-05:00"
        v2 = "2026-12-18 09:35:00-05:00"
        c = _cuadro([{"Ticker": "NVDA", "Veredicto": "COMPRA", "Score_Total": 7.4, "RVOL": 1.4}])

        dia1 = datetime(2026, 12, 17, 15, 56, tzinfo=TZ_NY)
        dia2 = datetime(2026, 12, 18, 9, 36, tzinfo=TZ_NY)

        # Día 1: primera vez guarda fecha pero NO envía resumen de apertura
        with patch("nucleo.ntfy_senales.time.time", return_value=1_700_000_000.0), patch(
            "nucleo.ntfy_senales.datetime", _fake_datetime_cls(dia1)
        ):
            n.procesar_cuadro(c, marco="5m", datos_mtf=_datos_mtf_vela(["NVDA"], "5m", v1), mercado_abierto=True)
            self.assertFalse(n.resumen_apertura)
            self.assertFalse(n.enviar_resumen_si_toca(c, "5m"))
        envios.clear()

        # Día 2 con mercado abierto: SÍ dispara resumen de apertura
        with patch("nucleo.ntfy_senales.time.time", return_value=1_700_060_000.0), patch(
            "nucleo.ntfy_senales.datetime", _fake_datetime_cls(dia2)
        ):
            n.procesar_cuadro(c, marco="5m", datos_mtf=_datos_mtf_vela(["NVDA"], "5m", v2), mercado_abierto=True)
            self.assertTrue(n.resumen_apertura)
            self.assertTrue(n.enviar_resumen_si_toca(c, "5m"))

        self.assertEqual(len(envios), 1)
        self.assertEqual(envios[0]["titulo"], "📋 Señales vigentes al abrir en 5m: 1")
        self.assertIn("NVDA COMPRA", envios[0]["mensaje"])

    def test_resumen_grupos_terminadas_ya_no_vigentes_y_fuera_de_alcance_sin_nuevo_duplicado(self) -> None:
        envios: list[dict] = []
        v1 = "2026-12-18 10:00:00-05:00"
        v2 = "2026-12-18 10:05:00-05:00"
        v3 = "2026-12-18 10:10:00-05:00"
        sesion: dict = {}

        # Paso 1: estado inicial con NVDA (COMPRA) y AAPL (VENTA) en firma F1
        n1 = self._crear(envios, sesion=sesion, alertar_desaceleracion=False)
        c1 = _cuadro(
            [
                {"Ticker": "NVDA", "Veredicto": "COMPRA", "Score_Total": 7.9, "RVOL": 1.7},
                {"Ticker": "AAPL", "Veredicto": "VENTA", "Score_Total": -7.5, "RVOL": 1.4},
            ]
        )
        with patch("nucleo.ntfy_senales.time.time", return_value=20_000.0):
            n1.procesar_cuadro(c1, marco="5m", datos_mtf=_datos_mtf_vela(["NVDA", "AAPL"], "5m", v1), firma_eval="F1")
            n1.enviar_resumen_si_toca(c1, "5m")
        envios.clear()

        # Paso 2 (misma firma F1): AAPL pasa a ESPERAR por el mercado -> grupo "Terminadas en esta vela"
        c2 = _cuadro(
            [
                {"Ticker": "NVDA", "Veredicto": "COMPRA", "Score_Total": 7.9, "RVOL": 1.7},
                {"Ticker": "AAPL", "Veredicto": "ESPERAR", "Score_Total": -2.0, "RVOL": 1.0},
            ]
        )
        with patch("nucleo.ntfy_senales.time.time", return_value=20_300.0):
            n1.procesar_cuadro(c2, marco="5m", datos_mtf=_datos_mtf_vela(["NVDA", "AAPL"], "5m", v2), firma_eval="F1")
            self.assertTrue(n1.enviar_resumen_si_toca(c2, "5m"))
        self.assertEqual(len(envios), 1)
        self.assertIn("Terminadas en esta vela: AAPL (VENTA → ESPERAR)", envios[0]["mensaje"])
        envios.clear()

        # Paso 3 (cambio de firma F1 -> F2): NVDA pasa a NEUTRAL por cambio de ajustes -> "Ya no vigentes con estos ajustes"
        c3 = _cuadro(
            [
                {"Ticker": "NVDA", "Veredicto": "NEUTRAL", "Score_Total": 4.0, "RVOL": 1.2},
                {"Ticker": "MSFT", "Veredicto": "COMPRA", "Score_Total": 8.0, "RVOL": 1.8},
            ]
        )
        with patch("nucleo.ntfy_senales.time.time", return_value=20_360.0):
            n1.procesar_cuadro(c3, marco="5m", datos_mtf=_datos_mtf_vela(["NVDA", "MSFT"], "5m", v2), firma_eval="F2")
            self.assertTrue(n1.enviar_resumen_si_toca(c3, "5m"))
        resumenes = [e for e in envios if "Señales vigentes" in e["titulo"]]
        self.assertEqual(len(resumenes), 1)
        self.assertIn("Ya no vigentes con estos ajustes: NVDA", resumenes[0]["mensaje"])
        envios.clear()

        # Paso 4: cambiar alcance de General -> Solo favoritos (favorito=['TSLA']):
        # MSFT sale del alcance ("Siguen vigentes, pero ya no se avisan") y TSLA entra ya vigente (sin 🆕 duplicado)
        c4 = _cuadro(
            [
                {"Ticker": "MSFT", "Veredicto": "COMPRA", "Score_Total": 8.0, "RVOL": 1.8},
                {"Ticker": "TSLA", "Veredicto": "COMPRA", "Score_Total": 7.6, "RVOL": 1.5},
            ]
        )
        # Antes de cambiar alcance, TSLA ya estaba en el tablero como COMPRA?
        # Probemos primero con un notificador nuevo que tiene Solo favoritos=['MSFT'] y luego cambia a ['TSLA']
        n_fav1 = self._crear(envios, sesion=sesion, alcance="Solo favoritos", favoritos=["MSFT"], alertar_desaceleracion=False)
        with patch("nucleo.ntfy_senales.time.time", return_value=20_400.0):
            n_fav1.procesar_cuadro(c4, marco="5m", datos_mtf=_datos_mtf_vela(["MSFT", "TSLA"], "5m", v2), firma_eval="F2")
            n_fav1.enviar_resumen_si_toca(c4, "5m")
        envios.clear()

        n_fav2 = self._crear(envios, sesion=sesion, alcance="Solo favoritos", favoritos=["TSLA"], alertar_desaceleracion=False)
        with patch("nucleo.ntfy_senales.time.time", return_value=20_460.0):
            env_indiv = n_fav2.procesar_cuadro(
                c4, marco="5m", datos_mtf=_datos_mtf_vela(["MSFT", "TSLA"], "5m", v2), firma_eval="F2"
            )
            self.assertEqual(env_indiv, 0)  # TSLA no sale como 🆕 suelta al entrar por cambio de alcance
            self.assertTrue(n_fav2.enviar_resumen_si_toca(c4, "5m"))

        self.assertEqual(len(envios), 1)
        self.assertIn("TSLA COMPRA", envios[0]["mensaje"])
        self.assertIn("Siguen vigentes, pero ya no se avisan: MSFT (COMPRA)", envios[0]["mensaje"])

        # Ciclo siguiente en vela v3: TSLA NO debe disparar 🆕 duplicado
        envios.clear()
        with patch("nucleo.ntfy_senales.time.time", return_value=20_760.0):
            self.assertEqual(
                n_fav2.procesar_cuadro(c4, marco="5m", datos_mtf=_datos_mtf_vela(["MSFT", "TSLA"], "5m", v3), firma_eval="F2"),
                0,
            )
        self.assertEqual(envios, [])

    def test_resumen_pendiente_sobrevive_a_recarga_y_reintenta(self) -> None:
        envios: list[dict] = []
        v1 = "2026-12-18 10:00:00-05:00"
        c = _cuadro([{"Ticker": "NVDA", "Veredicto": "COMPRA", "Score_Total": 7.5, "RVOL": 1.5}])

        # Ciclo 1: establece firma F1
        n1 = self._crear(envios, sesion={})
        with patch("nucleo.ntfy_senales.time.time", return_value=30_000.0):
            n1.procesar_cuadro(c, marco="5m", datos_mtf=_datos_mtf_vela(["NVDA"], "5m", v1), firma_eval="F1")
            n1.enviar_resumen_si_toca(c, "5m")
        envios.clear()

        # Ciclo 2: cambia a F2 pero el envío del resumen FALLA (HTTP 503) -> queda pendiente en disco
        n_fallo = self._crear(envios, sesion={}, status_fn=lambda *_: 503)
        with patch("nucleo.ntfy_senales.time.time", return_value=30_060.0):
            n_fallo.procesar_cuadro(c, marco="5m", datos_mtf=_datos_mtf_vela(["NVDA"], "5m", v1), firma_eval="F2")
            self.assertFalse(n_fallo.enviar_resumen_si_toca(c, "5m"))
        envios.clear()
        NtfyNotifierBase.reiniciar_estado_red()

        # Recarga: instancia NUEVA con sesion={} sobre el mismo disco y HTTP 200 -> recupera y envía el resumen
        n_recarga = self._crear(envios, sesion={})
        with patch("nucleo.ntfy_senales.time.time", return_value=30_120.0):
            n_recarga.procesar_cuadro(c, marco="5m", datos_mtf=_datos_mtf_vela(["NVDA"], "5m", v1), firma_eval="F2")
            self.assertTrue(n_recarga.enviar_resumen_si_toca(c, "5m"))
        self.assertEqual(len(envios), 1)
        self.assertIn("Señales vigentes en 5m: 1", envios[0]["titulo"])

        # Ciclo posterior tras haberse enviado: ya no queda pendiente
        envios.clear()
        n_despues = self._crear(envios, sesion={})
        with patch("nucleo.ntfy_senales.time.time", return_value=30_180.0):
            n_despues.procesar_cuadro(c, marco="5m", datos_mtf=_datos_mtf_vela(["NVDA"], "5m", v1), firma_eval="F2")
            self.assertFalse(n_despues.enviar_resumen_si_toca(c, "5m"))
        self.assertEqual(envios, [])

    def test_modo_silencioso_no_envia_ni_registra_pero_actualiza_estado(self) -> None:
        envios: list[dict] = []
        v1 = "2026-12-18 16:30:00-05:00"
        v2 = "2026-12-18 16:35:00-05:00"
        c = _cuadro([{"Ticker": "AMD", "Veredicto": "COMPRA", "Score_Total": 7.7, "RVOL": 1.8}])

        n = self._crear(envios, sesion={})
        n.silencioso = True
        with patch("nucleo.ntfy_senales.time.time", return_value=40_000.0):
            n.procesar_cuadro(c, marco="5m", datos_mtf=_datos_mtf_vela(["AMD"], "5m", v1))
            n.enviar_resumen_si_toca(c, "5m")

        # 0 envíos HTTP y 0 entradas en SQLite
        self.assertEqual(envios, [])
        self.assertEqual(hist_notif.listar(), [])

        # Al desactivar modo silencioso en el siguiente ciclo, NO debe avisar AMD porque ya quedó anotada
        n.silencioso = False
        with patch("nucleo.ntfy_senales.time.time", return_value=40_300.0):
            self.assertEqual(n.procesar_cuadro(c, marco="5m", datos_mtf=_datos_mtf_vela(["AMD"], "5m", v2)), 0)
        self.assertEqual(envios, [])

    def test_copia_movil_recortada_a_3500_bytes_y_copia_web_completa_en_sqlite(self) -> None:
        envios: list[dict] = []
        n = self._crear(envios, sesion={})
        # 120 activos vigentes con texto suficiente para superar los 3500 bytes
        filas = [
            {"Ticker": f"TK{i:03d}", "Veredicto": "COMPRA", "Score_Total": 7.0 + (i % 20) * 0.1, "RVOL": 1.5}
            for i in range(120)
        ]
        c = _cuadro(filas)
        desde = {
            f"TK{i:03d}": {"veredicto": "COMPRA", "vela": "2026-12-18 10:00:00-05:00", "conocido": True}
            for i in range(120)
        }
        ok = n.enviar_resumen_vigentes(
            c,
            marco="5m",
            terminadas=[("OLD1", "COMPRA", "NEUTRAL"), ("OLD2", "VENTA", "ESPERAR")],
            ya_no_vigentes=["ADJ1"],
            fuera_de_alcance=[("OUT1", "COMPRA")],
            desde=desde,
        )
        self.assertTrue(ok)
        self.assertEqual(len(envios), 1)

        msg_movil = envios[0]["mensaje"]
        self.assertLessEqual(len(msg_movil.encode("utf-8")), _MAX_BYTES_MENSAJE)
        self.assertIn("más (verlas en la web)", msg_movil)

        # Copia web completa guardada en SQLite: contiene los 120 activos y los encabezados con cuenta
        filas_db = hist_notif.listar()
        self.assertEqual(len(filas_db), 1)
        msg_web = filas_db[0]["mensaje"]
        self.assertGreater(len(msg_web.encode("utf-8")), _MAX_BYTES_MENSAJE)
        self.assertIn("TK000 COMPRA", msg_web)
        self.assertIn("TK119 COMPRA", msg_web)
        self.assertIn("Terminadas en esta vela (2):", msg_web)
        self.assertIn("Ya no vigentes con estos ajustes (1):", msg_web)
        self.assertIn("Siguen vigentes, pero ya no se avisan (1):", msg_web)

        # También probamos _recortar_resumen_movil directamente
        lineas_grandes = [f"ACT{i:03d} COMPRA · +8.00 · desde vie 18/12 10:00" for i in range(150)]
        rec = _recortar_resumen_movil(lineas_grandes, ["", "Terminadas en esta vela: X (COMPRA → NEUTRAL)"])
        self.assertLessEqual(len(rec.encode("utf-8")), _MAX_BYTES_MENSAJE)
        self.assertIn("… y ", rec)

    def test_texto_vela_texto_desde_y_con_vela_en_todos_los_marcos(self) -> None:
        ts_ny = "2026-12-18 15:55:00-05:00"  # viernes 18/12/2026

        self.assertEqual(texto_vela("5m", ts_ny), "Vela 5m: vie 18/12/2026 15:55 NY")
        self.assertEqual(texto_vela("1h", ts_ny), "Vela 1h: vie 18/12/2026 15:55 NY")
        self.assertEqual(texto_vela("1D", ts_ny), "Vela 1D: vie 18/12/2026")
        self.assertEqual(texto_vela("1W", ts_ny), "Vela 1W: semana del vie 18/12/2026")
        self.assertEqual(texto_vela("5m", ""), "")
        self.assertEqual(texto_vela("5m", None), "")

        self.assertEqual(texto_desde("5m", ts_ny, conocido=True), "desde vie 18/12 15:55")
        self.assertEqual(texto_desde("1h", ts_ny, conocido=False), "ya vigente el vie 18/12 15:55")
        self.assertEqual(texto_desde("1D", ts_ny, conocido=True), "desde vie 18/12")
        self.assertEqual(texto_desde("1W", ts_ny, conocido=True), "desde sem. del 18/12")
        self.assertEqual(texto_desde("1W", ts_ny, conocido=False), "ya vigente el sem. del 18/12")

        self.assertEqual(_con_vela("Hola", "5m", ts_ny), "Hola\nVela 5m: vie 18/12/2026 15:55 NY")
        self.assertEqual(_con_vela("Hola", "5m", ""), "Hola")

    def test_filtros_alcance_y_tipo_general_favoritos_y_especificos(self) -> None:
        v1 = "2026-12-18 10:00:00-05:00"
        c = _cuadro(
            [
                {"Ticker": "NVDA", "Veredicto": "COMPRA", "Score_Total": 8.0, "RVOL": 1.8},
                {"Ticker": "AAPL", "Veredicto": "VENTA", "Score_Total": -7.8, "RVOL": 1.5},
                {"Ticker": "MSFT", "Veredicto": "COMPRA", "Score_Total": 7.4, "RVOL": 1.4},
            ]
        )
        datos = _datos_mtf_vela(["NVDA", "AAPL", "MSFT"], "5m", v1)

        # 1) General + Solo COMPRA -> NVDA y MSFT (no AAPL)
        env1: list[dict] = []
        n1 = self._crear(
            env1,
            alcance="General",
            tipo_senal="Solo COMPRA",
            ruta_historial=str(self.tmp_dir / "h1.json"),
        )
        with patch("nucleo.ntfy_senales.time.time", return_value=50_000.0):
            self.assertEqual(n1.procesar_cuadro(c, marco="5m", datos_mtf=datos), 2)
        self.assertEqual({e["titulo"] for e in env1}, {"🆕 Warren Strategy · NVDA", "🆕 Warren Strategy · MSFT"})

        # 2) Solo favoritos=['AAPL'] + Solo VENTA -> solo AAPL
        env2: list[dict] = []
        n2 = self._crear(
            env2,
            alcance="Solo favoritos",
            favoritos=["AAPL"],
            tipo_senal="Solo VENTA",
            ruta_historial=str(self.tmp_dir / "h2.json"),
        )
        with patch("nucleo.ntfy_senales.time.time", return_value=50_000.0):
            self.assertEqual(n2.procesar_cuadro(c, marco="5m", datos_mtf=datos), 1)
        self.assertEqual(env2[0]["titulo"], "🆕 Warren Strategy · AAPL")

        # 3) Activos específicos con reglas por ticker: NVDA Solo VENTA (bloqueada), AAPL Solo VENTA (pasa), MSFT Ambas (pasa)
        env3: list[dict] = []
        n3 = self._crear(
            env3,
            alcance="Activos específicos",
            tickers_especificos=["NVDA", "AAPL", "MSFT"],
            reglas_tickers={"NVDA": "Solo VENTA", "AAPL": "Solo VENTA", "MSFT": "Ambas"},
            ruta_historial=str(self.tmp_dir / "h3.json"),
        )
        with patch("nucleo.ntfy_senales.time.time", return_value=50_000.0):
            self.assertEqual(n3.procesar_cuadro(c, marco="5m", datos_mtf=datos), 2)
        self.assertEqual({e["titulo"] for e in env3}, {"🆕 Warren Strategy · AAPL", "🆕 Warren Strategy · MSFT"})

    def test_desaceleracion_y_quiebre_brusco_respetan_su_alcance_y_tipo(self) -> None:
        envios: list[dict] = []
        v1 = "2026-12-18 10:00:00-05:00"
        v2 = "2026-12-18 10:05:00-05:00"
        v3 = "2026-12-18 10:10:00-05:00"

        n = self._crear(
            envios,
            alertar_desaceleracion=True,
            alcances_avisos={
                "ntfy_desac_alcance": "Activos específicos",
                "ntfy_desac_tipo": "Solo COMPRA",
                "ntfy_desac_tickers": ["NVDA", "AMD"],
            },
        )
        c1 = _cuadro(
            [
                {"Ticker": "NVDA", "Veredicto": "COMPRA", "Score_Total": 8.0, "RVOL": 1.6},
                {"Ticker": "AMD", "Veredicto": "COMPRA", "Score_Total": 7.6, "RVOL": 1.5},
                {"Ticker": "AAPL", "Veredicto": "VENTA", "Score_Total": -7.9, "RVOL": 1.5},
            ]
        )
        with patch("nucleo.ntfy_senales.time.time", return_value=60_000.0):
            n.procesar_cuadro(c1, marco="5m", datos_mtf=_datos_mtf_vela(["NVDA", "AMD", "AAPL"], "5m", v1))
        envios.clear()

        # NVDA pasa a COMPRA DESACELERANDO (avisa desaceleración),
        # AMD pasa directo a NEUTRAL (avisa quiebre brusco),
        # AAPL pasa a VENTA DESACELERANDO (fuera de alcance/tipo de desac -> NO avisa)
        c2 = _cuadro(
            [
                {"Ticker": "NVDA", "Veredicto": "COMPRA DESACELERANDO", "Score_Total": 5.0, "Impulso": "40%"},
                {"Ticker": "AMD", "Veredicto": "NEUTRAL", "Score_Total": 0.5, "RVOL": 1.1},
                {"Ticker": "AAPL", "Veredicto": "VENTA DESACELERANDO", "Score_Total": -4.0, "Impulso": "35%"},
            ]
        )
        with patch("nucleo.ntfy_senales.time.time", return_value=60_300.0):
            self.assertEqual(
                n.procesar_cuadro(c2, marco="5m", datos_mtf=_datos_mtf_vela(["NVDA", "AMD", "AAPL"], "5m", v2)),
                2,
            )
        titulos = [e["titulo"] for e in envios]
        self.assertIn("⚠️ Desaceleración · NVDA", titulos)
        self.assertIn("🚨 Quiebre de Tendencia · AMD", titulos)
        self.assertFalse(any("AAPL" in t for t in titulos))

        # Vela siguiente manteniendo NVDA en COMPRA DESACELERANDO: no duplica
        envios.clear()
        with patch("nucleo.ntfy_senales.time.time", return_value=60_600.0):
            self.assertEqual(
                n.procesar_cuadro(c2, marco="5m", datos_mtf=_datos_mtf_vela(["NVDA", "AMD", "AAPL"], "5m", v3)),
                0,
            )
        self.assertEqual(envios, [])


if __name__ == "__main__":
    unittest.main()
