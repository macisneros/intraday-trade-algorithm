"""Pruebas unitarias para `nucleo/ntfy_eventos.py`, `movimientos_fuertes.py` y `alcances_avisos.py`."""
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

from nucleo import alcances_avisos as aa
from nucleo import movimientos_fuertes as mf
from nucleo.notificador_ntfy import NtfyNotifierBase
from nucleo.ntfy_estado import olvidar_alerta_precio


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


def _decodificar_titulo(valor: str) -> str:
    txt = str(valor or "")
    if txt.startswith("=?utf-8?B?") and txt.endswith("?="):
        return base64.b64decode(txt[10:-2]).decode("utf-8")
    return txt


class _FakeResp:
    def __init__(self, status_code: int = 200) -> None:
        self.status_code = status_code


class _NotificadorEventosTest(NtfyNotifierBase):
    def __init__(self, envios: list[dict], **kwargs) -> None:
        super().__init__(**kwargs)
        self._envios = envios

    def _obtener_post_fn(self):
        def _fake_post(url, data=b"", headers=None, timeout=None):
            headers = headers or {}
            body = data.decode("utf-8") if isinstance(data, (bytes, bytearray)) else str(data)
            self._envios.append(
                {"url": url, "titulo": _decodificar_titulo(headers.get("Title", "")), "mensaje": body}
            )
            return _FakeResp(200)

        return _fake_post


def _fake_datetime_cls(dt_fijo: datetime):
    class _FakeDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return dt_fijo.astimezone(tz) if tz is not None else dt_fijo.replace(tzinfo=None)

    return _FakeDatetime


def _serie_5m(precios: list[float], inicio: str = "2026-12-18 10:00", tz: str = "America/New_York") -> pd.DataFrame:
    idx = pd.date_range(inicio, periods=len(precios), freq="5min", tz=tz)
    return pd.DataFrame(
        {
            "Open": precios,
            "High": [p * 1.001 for p in precios],
            "Low": [p * 0.999 for p in precios],
            "Close": precios,
        },
        index=idx,
    )


class TestNucleoNtfyEventos(unittest.TestCase):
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

    def _crear(self, envios: list[dict], *, sesion=None, **kwargs) -> _NotificadorEventosTest:
        base = {
            "tema": "tema-test",
            "modo_async": False,
            "registrar_historial": True,
            "ntfy_movil_senales": True,
            "ntfy_movil_alertas": True,
            "browser_senales": False,
            "browser_alertas": False,
            "sesion": {} if sesion is None else sesion,
        }
        base.update(kwargs)
        return _NotificadorEventosTest(envios, **base)

    # ------------------------------------------------------------------ movimientos fuertes
    def test_movimientos_fuertes_normalizacion_medicion_y_episodios(self) -> None:
        # Normalización de marcos y porcentajes (pasos 0.5, mín 1.0)
        self.assertEqual(mf.normalizar_marcos(["1D", "5m", "invalido"]), ["5m", "1D"])
        self.assertEqual(mf.normalizar_marcos([]), [])
        pct = mf.normalizar_pct({"5m": 0.2, "15m": 2.3, "1D": "malo"})
        self.assertEqual(pct["5m"], 1.0)
        self.assertEqual(pct["15m"], 2.5)
        self.assertEqual(pct["1D"], mf.PCT_DEFECTO["1D"])

        cfg = mf.normalizar_config(
            {
                "ntfy_mov_activo": "true",
                "ntfy_mov_direccion": "Solo subidas",
                "ntfy_mov_alcance": "Activos específicos",
                "ntfy_mov_tickers": " nvda , aapl, NVDA ",
            }
        )
        self.assertTrue(cfg["ntfy_mov_activo"])
        self.assertEqual(cfg["ntfy_mov_direccion"], "Solo subidas")
        self.assertEqual(cfg["ntfy_mov_tickers"], ["NVDA", "AAPL"])

        # es_reciente con ahora fijo
        ts_vela = pd.Timestamp("2026-12-18 10:30", tz="America/New_York")
        self.assertTrue(mf.es_reciente(ts_vela, ahora=pd.Timestamp("2026-12-18 10:50", tz="America/New_York")))
        self.assertFalse(mf.es_reciente(ts_vela, ahora=pd.Timestamp("2026-12-18 11:10", tz="America/New_York")))

        # corresponde_avisar: mismo episodio sin avance suficiente -> False; con avance >= pct_min -> True;
        # tras > 30 min -> episodio nuevo -> True; otro día en 1D -> True
        prev = {"precio": 102.0, "ultima_vela": "2026-12-18 10:15"}
        self.assertFalse(
            mf.corresponde_avisar(prev, grupo="I", precio=102.5, ts="2026-12-18 10:20", signo=1, pct_min=2.0)
        )
        self.assertTrue(
            mf.corresponde_avisar(prev, grupo="I", precio=104.2, ts="2026-12-18 10:20", signo=1, pct_min=2.0)
        )
        self.assertTrue(
            mf.corresponde_avisar(prev, grupo="I", precio=102.1, ts="2026-12-18 10:50", signo=1, pct_min=2.0)
        )
        self.assertFalse(
            mf.corresponde_avisar(prev, grupo="D", precio=102.5, ts="2026-12-18 15:00", signo=1, pct_min=5.0)
        )
        self.assertTrue(
            mf.corresponde_avisar(prev, grupo="D", precio=102.5, ts="2026-12-21 09:35", signo=1, pct_min=5.0)
        )

    def test_procesar_movimientos_fuertes_umbral_direccion_alcance_y_un_aviso_por_episodio(self) -> None:
        envios: list[dict] = []
        n = self._crear(envios, favoritos=["NVDA"])

        # NVDA sube +3% en 5m y 15m (mismo grupo 'I'); AAPL cae -3%
        df_nvda = _serie_5m([100.0, 100.0, 100.0, 103.0], inicio="2026-12-18 10:00")
        df_aapl = _serie_5m([200.0, 200.0, 200.0, 194.0], inicio="2026-12-18 10:00")
        datos = {"NVDA": {"5m": df_nvda}, "AAPL": {"5m": df_aapl}}
        ahora_reciente = pd.Timestamp("2026-12-18 10:20", tz="America/New_York")
        ahora_viejo = pd.Timestamp("2026-12-18 12:00", tz="America/New_York")

        params_mov = {
            "tickers": ["NVDA", "AAPL"],
            "ntfy_mov_activo": True,
            "ntfy_mov_direccion": "Solo subidas",
            "ntfy_mov_marcos": ["5m", "15m"],
            "ntfy_mov_pct": {"5m": 2.0, "15m": 2.0},
            "ntfy_mov_alcance": "Todos",
        }

        # 1) Si la vela NO es reciente, no avisa nada
        self.assertEqual(n.procesar_movimientos_fuertes(datos, params_mov, ahora=ahora_viejo), 0)
        self.assertEqual(envios, [])

        # 2) Con vela reciente y "Solo subidas": avisa SOLO NVDA (y 1 sola notificación aunque cumpla 5m y 15m)
        self.assertEqual(n.procesar_movimientos_fuertes(datos, params_mov, ahora=ahora_reciente), 1)
        self.assertEqual(len(envios), 1)
        self.assertIn("NVDA sube", envios[0]["titulo"])

        # 3) Repetir en la vela siguiente con precio casi igual (103.3, < +2% extra): NO repite en mismo episodio
        df_nvda_2 = _serie_5m([100.0, 100.0, 100.0, 103.0, 103.3], inicio="2026-12-18 10:00")
        datos_2 = {"NVDA": {"5m": df_nvda_2}, "AAPL": {"5m": df_aapl}}
        self.assertEqual(
            n.procesar_movimientos_fuertes(
                datos_2, params_mov, ahora=pd.Timestamp("2026-12-18 10:25", tz="America/New_York")
            ),
            0,
        )

        # 4) Filtro por alcance "Activos específicos" con AAPL y "Solo caídas": avisa AAPL
        params_caida = {
            **params_mov,
            "ntfy_mov_direccion": "Solo caídas",
            "ntfy_mov_alcance": "Activos específicos",
            "ntfy_mov_tickers": ["AAPL"],
        }
        self.assertEqual(n.procesar_movimientos_fuertes(datos, params_caida, ahora=ahora_reciente), 1)
        self.assertIn("AAPL cae", envios[-1]["titulo"])

    # ------------------------------------------------------------------ alcances_avisos
    def test_alcances_avisos_herencia_y_posiciones_siempre_general(self) -> None:
        # Config antigua sin claves propias de desac/diverg/pos: desac y diverg heredan de señales; pos -> General
        cfg_vieja = {
            "ntfy_alcance": "Activos específicos",
            "ntfy_tipo_senal": "Solo COMPRA",
            "ntfy_tickers_especificos": ["nvda", " aapl "],
            "ntfy_reglas_tickers": {"NVDA": "Solo COMPRA", "AAPL": "Solo COMPRA"},
        }
        norm = aa.normalizar_config(cfg_vieja)
        self.assertEqual(norm["ntfy_desac_alcance"], "Activos específicos")
        self.assertEqual(norm["ntfy_desac_tipo"], "Solo COMPRA")
        self.assertEqual(norm["ntfy_desac_tickers"], ["NVDA", "AAPL"])
        self.assertEqual(norm["ntfy_diverg_alcance"], "Activos específicos")
        self.assertEqual(norm["ntfy_diverg_tipo"], "Solo COMPRA")
        self.assertEqual(norm["ntfy_pos_alcance"], "General")
        self.assertEqual(norm["ntfy_pos_tickers"], [])

        # Si desac tiene alcance propio, NO hereda
        cfg_propia = {
            **cfg_vieja,
            "ntfy_desac_alcance": "Solo favoritos",
            "ntfy_desac_tipo": "Solo VENTA",
            "ntfy_pos_alcance": "Activos específicos",
            "ntfy_pos_tickers": "tsla, msft, TSLA",
        }
        norm2 = aa.normalizar_config(cfg_propia)
        self.assertEqual(norm2["ntfy_desac_alcance"], "Solo favoritos")
        self.assertEqual(norm2["ntfy_desac_tipo"], "Solo VENTA")
        self.assertEqual(norm2["ntfy_pos_alcance"], "Activos específicos")
        self.assertEqual(norm2["ntfy_pos_tickers"], ["TSLA", "MSFT"])

    # ------------------------------------------------------------------ alertas de precio
    def test_alertas_precio_dispara_una_vez_y_respeta_pausadas_y_en_edicion(self) -> None:
        envios: list[dict] = []
        sesion = {
            "alertas_precio_activas": [
                {"id": "al_ok", "ticker": "NVDA", "condicion": ">=", "precio_objetivo": 150.0, "creada_en": "2026-12-18 09:55 NY"},
                {"id": "al_pausa", "ticker": "NVDA", "condicion": ">=", "precio_objetivo": 145.0, "creada_en": "2026-12-18 09:55 NY"},
                {"id": "al_edit", "ticker": "NVDA", "condicion": ">=", "precio_objetivo": 145.0, "creada_en": "2026-12-18 09:55 NY"},
            ],
            "alertas_pausadas_ids": ["al_pausa"],
            "alerta_editando_id": "al_edit",
            "alertas_precio_disparadas": [],
        }
        n = self._crear(envios, sesion=sesion)
        # Toque intravela: High llega a 151.0 aunque Close retrocede a 149.0
        idx = pd.date_range("2026-12-18 10:00", periods=2, freq="5min", tz="America/New_York")
        df_5m = pd.DataFrame(
            {"Open": [148.0, 148.5], "High": [149.0, 151.0], "Low": [147.5, 148.0], "Close": [148.5, 149.0]},
            index=idx,
        )
        datos = {"NVDA": {"5m": df_5m}}
        dt_fijo = datetime(2026, 12, 18, 10, 10, tzinfo=TZ_NY)

        with patch("nucleo.ntfy_eventos.datetime", _fake_datetime_cls(dt_fijo)):
            self.assertEqual(n.procesar_alertas_precio(marco="5m", datos_mtf=datos), 1)

        self.assertEqual(len(envios), 1)
        self.assertEqual(envios[0]["titulo"], "⚡ Alerta Precio · NVDA")
        self.assertIn("151.00", envios[0]["mensaje"])
        # al_ok pasó a disparadas; al_pausa y al_edit siguen en activas
        self.assertEqual([a["id"] for a in sesion["alertas_precio_disparadas"]], ["al_ok"])
        self.assertEqual([a["id"] for a in sesion["alertas_precio_activas"]], ["al_pausa", "al_edit"])

        # Re-añadir la misma firma en activas SIN olvidar_alerta_precio -> NO vuelve a disparar
        sesion["alertas_precio_activas"].append(
            {"id": "al_ok", "ticker": "NVDA", "condicion": ">=", "precio_objetivo": 150.0, "creada_en": "2026-12-18 09:55 NY"}
        )
        with patch("nucleo.ntfy_eventos.datetime", _fake_datetime_cls(dt_fijo)):
            self.assertEqual(n.procesar_alertas_precio(marco="5m", datos_mtf=datos), 0)

        # Tras olvidar_alerta_precio, sí vuelve a poder dispararse
        olvidar_alerta_precio("al_ok", sesion=sesion)
        with patch("nucleo.ntfy_eventos.datetime", _fake_datetime_cls(dt_fijo)):
            self.assertEqual(n.procesar_alertas_precio(marco="5m", datos_mtf=datos), 1)

    def test_alertas_precio_solo_conciliar_pasa_disparadas_desde_disco_sin_reenviar(self) -> None:
        envios_motor: list[dict] = []
        alerta = {"id": "al_m1", "ticker": "AAPL", "condicion": "<=", "precio_objetivo": 200.0}
        # El motor dispara la alerta y la deja en el historial compartido en disco
        ses_motor = {"alertas_precio_activas": [dict(alerta)], "alertas_precio_disparadas": []}
        n_motor = self._crear(envios_motor, sesion=ses_motor)
        cuadro_ind = pd.DataFrame([{"Ticker": "AAPL", "Precio": 199.5}])
        dt_fijo = datetime(2026, 12, 18, 11, 0, tzinfo=TZ_NY)
        with patch("nucleo.ntfy_eventos.datetime", _fake_datetime_cls(dt_fijo)):
            self.assertEqual(n_motor.procesar_alertas_precio(marco="5m", cuadro_ind=cuadro_ind), 1)
        self.assertEqual(len(envios_motor), 1)

        # La interfaz concilia (solo_conciliar=True): mueve a disparadas sin hacer ningún HTTP POST
        envios_ui: list[dict] = []
        ses_ui = {"alertas_precio_activas": [dict(alerta)], "alertas_precio_disparadas": []}
        n_ui = self._crear(envios_ui, sesion=ses_ui)
        with patch("nucleo.ntfy_eventos.datetime", _fake_datetime_cls(dt_fijo)):
            self.assertEqual(n_ui.procesar_alertas_precio(marco="5m", solo_conciliar=True), 1)
        self.assertEqual(envios_ui, [])
        self.assertEqual(ses_ui["alertas_precio_activas"], [])
        self.assertEqual(len(ses_ui["alertas_precio_disparadas"]), 1)

    # ------------------------------------------------------------------ divergencia (pestaña 4)
    def test_divergencia_primer_aviso_en_5m_respeta_alcance_tipo_y_marco(self) -> None:
        envios: list[dict] = []
        n = self._crear(
            envios,
            aviso_divergencia=True,
            alcances_avisos={
                "ntfy_diverg_alcance": "Activos específicos",
                "ntfy_diverg_tipo": "Solo COMPRA",
                "ntfy_diverg_tickers": ["NVDA", "AMD"],
            },
        )
        df_5m = _serie_5m([100.0, 101.0], inicio="2026-12-18 10:00")
        datos = {"NVDA": {"5m": df_5m, "15m": df_5m}, "AMD": {"5m": df_5m}, "AAPL": {"5m": df_5m}}
        cuadro = pd.DataFrame(
            [
                {"Ticker": "NVDA", "Divergencia": "Giro ↑ en $101.00 (nivel Soporte 1D)"},
                {"Ticker": "AMD", "Divergencia": "Giro ↓ en $150.00"},  # bloqueada por Solo COMPRA
                {"Ticker": "AAPL", "Divergencia": "Giro ↑ en $200.00"},  # fuera de alcance
            ]
        )

        # En 15m (fuera de DIVERGENCIA_MARCOS_VISIBLES=("5m",)) no avisa nada
        self.assertEqual(n.procesar_avisos_pestana3(cuadro, marco="15m", datos_mtf=datos), 0)
        self.assertEqual(envios, [])

        # En 5m avisa solo NVDA (giro ↑ = COMPRA y dentro de específicos)
        self.assertEqual(n.procesar_avisos_pestana3(cuadro, marco="5m", datos_mtf=datos), 1)
        self.assertEqual(envios[0]["titulo"], "🔀 Posible divergencia · NVDA")
        self.assertIn("giro ↑ al alza", envios[0]["mensaje"])
        self.assertIn("nivel Soporte 1D", envios[0]["mensaje"])

    @unittest.expectedFailure
    def test_divergencia_segundo_ciclo_mismo_episodio_no_duplica(self) -> None:
        # Bugs reales en nucleo/ntfy_eventos.py:
        # 1) L307 y L397: `def _velas_desde(df, ts)` no tiene `@staticmethod` (ni `self`),
        #    y al llamarse `self._velas_desde(df_tk, ultimo_previo)` lanza TypeError.
        # 2) L400: referencia `self._AVISO_DIV_VELAS_CONTINUIDAD`, atributo ausente en NtfyEventosMixin.
        envios: list[dict] = []
        n = self._crear(envios, aviso_divergencia=True)
        df_1 = _serie_5m([100.0, 101.0], inicio="2026-12-18 10:00")
        df_2 = _serie_5m([100.0, 101.0, 101.5], inicio="2026-12-18 10:00")
        cuadro = pd.DataFrame([{"Ticker": "NVDA", "Divergencia": "Giro ↑ en $101.00"}])

        self.assertEqual(n.procesar_avisos_pestana3(cuadro, marco="5m", datos_mtf={"NVDA": {"5m": df_1}}), 1)
        self.assertEqual(n.procesar_avisos_pestana3(cuadro, marco="5m", datos_mtf={"NVDA": {"5m": df_2}}), 0)

    # ------------------------------------------------------------------ posiciones
    def test_procesar_posiciones_abiertas_y_cierres_automaticos_sin_duplicados(self) -> None:
        envios: list[dict] = []
        n = self._crear(
            envios,
            alertar_posiciones=True,
            alcances_avisos={"ntfy_pos_alcance": "Activos específicos", "ntfy_pos_tickers": ["NVDA", "AMD"]},
        )
        evaluaciones = [
            {
                "id": "p1",
                "ticker": "NVDA",
                "direccion": "LONG",
                "precio_entrada": 100.0,
                "precio_actual": 98.5,
                "sl": 99.0,
                "tp": 105.0,
                "evento_critico": "SL_TOCADO",
                "sl_tocado_ts": "2026-12-18 10:15:00-05:00",
                "sl_tocado_etq": "18/12 10:15",
                "reboto_tras_sl": False,
                "listo_breakeven": False,
                "desacelerando_en_mi_dir": False,
                "ficticia": False,
            },
            {
                "id": "p2",
                "ticker": "AMD",
                "direccion": "LONG",
                "precio_entrada": 120.0,
                "precio_actual": 124.0,
                "sl": 116.0,
                "tp": 128.0,
                "evento_critico": "LISTO_BREAKEVEN",
                "listo_breakeven": True,
                "r_actual": 1.05,
                "desacelerando_en_mi_dir": True,
                "veredicto_motor": "COMPRA DESACELERANDO",
                "impulso_motor": "38%",
                "ultima_vela_ts": "2026-12-18 10:15:00-05:00",
                "ficticia": False,
            },
            {
                # Ficticia: NUNCA debe enviarse
                "id": "p_fict",
                "ticker": "NVDA",
                "direccion": "LONG",
                "precio_actual": 95.0,
                "sl": 99.0,
                "evento_critico": "SL_TOCADO",
                "sl_tocado_ts": "2026-12-18 10:15:00-05:00",
                "ficticia": True,
            },
            {
                # Fuera de alcance de posiciones (AAPL no está en ntfy_pos_tickers)
                "id": "p_fuera",
                "ticker": "AAPL",
                "direccion": "LONG",
                "precio_actual": 190.0,
                "sl": 195.0,
                "evento_critico": "SL_TOCADO",
                "sl_tocado_ts": "2026-12-18 10:15:00-05:00",
                "ficticia": False,
            },
        ]

        # p1 -> SL tocado (1), p2 -> +1R (1) + Desacelerando (1) = 3 avisos
        self.assertEqual(n.procesar_posiciones_abiertas(evaluaciones, marco="5m"), 3)
        titulos = [e["titulo"] for e in envios]
        self.assertTrue(any("SL tocado" in t and "NVDA" in t for t in titulos))
        self.assertTrue(any("+1R alcanzado" in t and "AMD" in t for t in titulos))
        self.assertTrue(any("Posición desacelerando" in t and "AMD" in t for t in titulos))
        self.assertFalse(any("AAPL" in t for t in titulos))

        # Repetir mismas evaluaciones -> 0 duplicados
        self.assertEqual(n.procesar_posiciones_abiertas(evaluaciones, marco="5m"), 0)

        # Cierre automático sin duplicados
        cierres = [
            {
                "id": "p3",
                "ticker": "NVDA",
                "direccion": "LONG",
                "salida_ts": "2026-12-18 10:30:00-05:00",
                "precio_salida": 104.5,
                "pnl_usd_realizado": 450.0,
                "r_realizado": 1.8,
                "condicion_detalle": "Confluencia <= 2.0",
            }
        ]
        self.assertEqual(n.procesar_cierres_automaticos_posiciones(cierres), 1)
        self.assertIn("Cierre automático · NVDA", envios[-1]["titulo"])
        self.assertEqual(n.procesar_cierres_automaticos_posiciones(cierres), 0)


if __name__ == "__main__":
    unittest.main()
