"""Pruebas unitarias para `nucleo/historial_notificaciones.py`."""
from __future__ import annotations

from datetime import datetime
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

from nucleo import historial_notificaciones as hn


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


class TestNucleoHistorialNotificaciones(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)
        self._env_patch = patch.dict(os.environ, _entorno_aislado(self.tmp_dir))
        self._env_patch.start()

    def tearDown(self) -> None:
        self._env_patch.stop()
        self._tmp.cleanup()

    def test_registrar_listar_vistas_y_borrado(self) -> None:
        t0 = datetime(2026, 12, 18, 10, 0, tzinfo=TZ_NY).timestamp()
        self.assertEqual(hn.ultimo_id(), 0)
        self.assertEqual(hn.resumen(), {"total": 0, "nuevas": 0, "visto": 0})

        hn.registrar("🆕 Warren Strategy · NVDA", "COMPRA en NVDA (5m)", "movil", ahora=t0)
        hn.registrar("🆕 Warren Strategy · AAPL", "VENTA en AAPL (15m)", "navegador", ahora=t0 + 60)
        hn.registrar("⚡ Alerta Precio · MSFT", "Precio actual: $400 [5m]", "movil", ahora=t0 + 120)

        filas = hn.listar()
        self.assertEqual(len(filas), 3)
        # Más reciente primero
        self.assertEqual(filas[0]["activo"], "MSFT")
        self.assertEqual(hn.ultimo_id(), filas[0]["id"])
        self.assertEqual(hn.resumen()["nuevas"], 3)

        # Marcar vistas -> nuevas=0; registrar otra -> nuevas=1 y listar_desde devuelve solo esa
        hn.marcar_vistas()
        self.assertEqual(hn.resumen()["nuevas"], 0)
        id_prev = hn.ultimo_id()
        hn.registrar("🔀 Posible divergencia · AMD", "Giro ↑ (5m)", "movil", ahora=t0 + 180)
        self.assertEqual(hn.resumen()["nuevas"], 1)
        nuevas = hn.listar_desde(id_prev)
        self.assertEqual(len(nuevas), 1)
        self.assertEqual(nuevas[0]["activo"], "AMD")

        # Borrar una individual y borrar_hasta
        hn.borrar(nuevas[0]["id"])
        self.assertEqual(len(hn.listar()), 3)
        hn.borrar_hasta(filas[1]["id"])  # borra las 2 más antiguas, deja MSFT
        restantes = hn.listar()
        self.assertEqual(len(restantes), 1)
        self.assertEqual(restantes[0]["activo"], "MSFT")

    def test_fusion_de_canales_en_ventana_y_sin_movil(self) -> None:
        t0 = datetime(2026, 12, 18, 10, 0, tzinfo=TZ_NY).timestamp()

        # 1) Mismo aviso por movil y navegador en <= 15 min -> se fusionan en 1 sola fila
        hn.registrar("🆕 Warren Strategy · NVDA", "COMPRA en NVDA (5m)", "movil", ahora=t0)
        hn.registrar("🆕 Warren Strategy · NVDA", "COMPRA en NVDA (5m)", "navegador", ahora=t0 + 300)
        filas = hn.listar()
        self.assertEqual(len(filas), 1)
        self.assertEqual(filas[0]["canales"], "movil,navegador")
        hn.registrar("🆕 Warren Strategy · NVDA", "COMPRA en NVDA (5m)", "navegador", ahora=t0 + 305)
        # Si vuelve a dispararse por un canal que ya lo tenía, es un aviso nuevo: el navegador lo muestra otra vez
        self.assertEqual(sorted(f["canales"] for f in hn.listar()), ["movil,navegador", "navegador"])

        # 2) Fuera de 15 min (> 900s) crea una fila nueva
        hn.registrar("🆕 Warren Strategy · NVDA", "COMPRA en NVDA (5m)", "movil", ahora=t0 + 305 + 901)
        self.assertEqual(len(hn.listar()), 3)

        # 3) Aviso con sin_movil fusiona si el móvil logra entregar dentro de 12 horas
        hn.registrar("📋 Señales vigentes en 5m: 1", "AMD COMPRA · +7.50", hn.CANAL_SIN_MOVIL, ahora=t0)
        hn.registrar("📋 Señales vigentes en 5m: 1", "AMD COMPRA · +7.50", "movil", ahora=t0 + 3600)
        resumenes = [f for f in hn.listar() if f["tipo"] == "Resumen"]
        self.assertEqual(len(resumenes), 1)
        self.assertEqual(resumenes[0]["canales"], f"{hn.CANAL_SIN_MOVIL},movil")

        # 4) agregar_canal es idempotente
        rid = resumenes[0]["id"]
        hn.agregar_canal(rid, "navegador")
        hn.agregar_canal(rid, "navegador")
        ref = [f for f in hn.listar() if f["id"] == rid][0]
        self.assertEqual(ref["canales"], f"{hn.CANAL_SIN_MOVIL},movil,navegador")

    def test_clasificar_y_deducir_marco_todos_los_tipos(self) -> None:
        casos = [
            ("🆕 Warren Strategy · NVDA", "COMPRA en NVDA (5m)", "Señales", "NVDA", "5m"),
            ("📋 Señales vigentes en 15m: 2", "NVDA COMPRA · +7.50", "Resumen", "", "15m"),
            ("📋 Señales vigentes al abrir en 1h: 0", "Ninguna señal vigente.", "Resumen", "", "1h"),
            ("⚠️ Desaceleración · AMD", "COMPRA DESACELERANDO (4h)", "Desaceleración", "AMD", "4h"),
            ("🚨 Quiebre de Tendencia · MSFT", "QUIEBRE COMPRA → NEUTRAL (5m)", "Desaceleración", "MSFT", "5m"),
            ("🚨 SL tocado · TSLA (LONG)", "Stop alcanzado", "Posiciones", "TSLA", ""),
            ("⚠️ Posición AAPL (LONG) · SL y TP", "Misma vela", "Posiciones", "AAPL", ""),
            ("🎯 TP alcanzado · TSLA (SHORT)", "x", "Posiciones", "TSLA", ""),
            ("⚡ Condición de salida · BRK-B (LONG)", "x", "Posiciones", "BRK-B", ""),
            ("🛡️ +1R alcanzado · GE (LONG)", "x", "Posiciones", "GE", ""),
            ("⚠️ Posición desacelerando · GE (LONG)", "x", "Posiciones", "GE", ""),
            ("⚡ Cierre automático · GE (LONG)", "x", "Posiciones", "GE", ""),
            ("📈 NVDA sube 3.2% en 15m", "Detalle", "Mov. fuertes", "NVDA", "15m"),
            ("📉 TSLA cae 5.5% en el día", "Detalle", "Mov. fuertes", "TSLA", "1D"),
            ("📈 AMD sube 9.0% en la semana", "Detalle", "Mov. fuertes", "AMD", "1W"),
            ("🔀 Posible divergencia · META", "Giro ↑ (5m)", "Divergencia", "META", "5m"),
            ("⚡ Alerta Precio · QQQ", "Precio actual: $500 [1D]", "Precio", "QQQ", "1D"),
            ("🪜 Toca otra parte · NVDA", "🪜 Mi portafolio (1D): toca la siguiente parte de NVDA (bajó un 3 %).", "Portafolio", "NVDA", "1D"),
        ]
        for titulo, msg, tipo_esp, activo_esp, marco_esp in casos:
            self.assertEqual(hn.clasificar(titulo, msg), (tipo_esp, activo_esp), titulo)
            self.assertEqual(hn.deducir_marco(titulo, msg), marco_esp, titulo)

    def test_activos_resumen_formato_nuevo_con_grupos_y_antiguo_en_linea(self) -> None:
        # Formato nuevo: encabezados con cuenta y un activo por línea
        msg_nuevo = "\n".join(
            [
                "NVDA COMPRA · +8.10 · desde vie 18/12 10:00",
                "MSFT VENTA · -7.50 · ya vigente el vie 18/12 09:35",
                "",
                "Terminadas en esta vela (2):",
                "AAPL (COMPRA → ESPERAR)",
                "AMD (VENTA → NEUTRAL)",
                "",
                "Ya no vigentes con estos ajustes (1):",
                "META",
                "",
                "Siguen vigentes, pero ya no se avisan (1):",
                "TSLA (COMPRA)",
            ]
        )
        self.assertEqual(hn.activos_resumen(msg_nuevo), ["NVDA", "MSFT", "AAPL", "AMD", "META", "TSLA"])

        # Formato antiguo: "Grupo: A, B, … y 2 más" en una sola línea
        msg_antiguo = "\n".join(
            [
                "NVDA COMPRA · +7.90",
                "",
                "Terminadas en esta vela: AAPL (COMPRA → NEUTRAL), AMD (VENTA → ESPERAR)",
                "Ya no vigentes con estos ajustes: META, … y 2 más",
                "Siguen vigentes, pero ya no se avisan: TSLA (COMPRA)",
            ]
        )
        self.assertEqual(hn.activos_resumen(msg_antiguo), ["NVDA", "AAPL", "AMD", "META", "TSLA"])

    def test_filtrar_por_marco_tipo_activo_y_fecha_con_ahora_fijo(self) -> None:
        ahora_fijo = datetime(2026, 12, 18, 15, 0, tzinfo=TZ_NY).timestamp()
        hace_3_dias = datetime(2026, 12, 15, 11, 0, tzinfo=TZ_NY).timestamp()
        hace_10_dias = datetime(2026, 12, 8, 11, 0, tzinfo=TZ_NY).timestamp()

        hn.registrar("🆕 Warren Strategy · NVDA", "COMPRA en NVDA (5m)", "movil", ahora=ahora_fijo - 600)
        hn.registrar(
            "📋 Señales vigentes en 15m: 1",
            "MSFT COMPRA · +7.50\n\nTerminadas en esta vela (1):\nAAPL (COMPRA → NEUTRAL)",
            "movil",
            ahora=hace_3_dias,
        )
        hn.registrar("🚨 SL tocado · TSLA (LONG)", "SL tocado", "movil", ahora=hace_10_dias)

        todas = hn.listar()
        self.assertEqual(len(todas), 3)

        # Filtro por fecha Hoy
        hoy = hn.filtrar(todas, fecha="Hoy", ahora=ahora_fijo)
        self.assertEqual([f["activo"] for f in hoy], ["NVDA"])

        # Filtro por fecha 7 días
        siete = hn.filtrar(todas, fecha="7 días", ahora=ahora_fijo)
        self.assertEqual(len(siete), 2)

        # Filtro por marco 15m
        m15 = hn.filtrar(todas, marcos=["15m"], ahora=ahora_fijo)
        self.assertEqual(len(m15), 1)
        self.assertEqual(m15[0]["tipo"], "Resumen")

        # Filtro por activo AAPL encuentra el resumen donde AAPL aparece en "Terminadas en esta vela"
        por_aapl = hn.filtrar(todas, activos=["AAPL"], ahora=ahora_fijo)
        self.assertEqual(len(por_aapl), 1)
        self.assertEqual(por_aapl[0]["tipo"], "Resumen")

        # Filtro por tipo Posiciones
        pos = hn.filtrar(todas, tipos=["Posiciones"], ahora=ahora_fijo)
        self.assertEqual([f["activo"] for f in pos], ["TSLA"])

    def test_enviadas_movil_hoy_cuenta_solo_movil_del_dia_ny(self) -> None:
        ahora_fijo = datetime(2026, 12, 18, 14, 0, tzinfo=TZ_NY).timestamp()
        ayer = datetime(2026, 12, 17, 15, 0, tzinfo=TZ_NY).timestamp()

        hn.registrar("🆕 Warren Strategy · NVDA", "COMPRA (5m)", "movil", ahora=ahora_fijo - 300)
        hn.registrar("🆕 Warren Strategy · AAPL", "VENTA (5m)", "movil", ahora=ahora_fijo - 200)
        hn.registrar("🆕 Warren Strategy · AMD", "COMPRA (5m)", "navegador", ahora=ahora_fijo - 100)
        hn.registrar("🆕 Warren Strategy · META", "COMPRA (5m)", hn.CANAL_SIN_MOVIL, ahora=ahora_fijo - 50)
        hn.registrar("🆕 Warren Strategy · MSFT", "COMPRA (5m)", "movil", ahora=ayer)

        self.assertEqual(hn.enviadas_movil_hoy(ahora=ahora_fijo), 2)


if __name__ == "__main__":
    unittest.main()
