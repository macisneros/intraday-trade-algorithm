import copy
import os
from datetime import datetime
import json
from pathlib import Path
import threading
import time
from zoneinfo import ZoneInfo
import base64
import pandas as pd
import requests
import streamlit as st
from escritura_atomica import escribir_texto_atomico
from ui import alcances_avisos as alcances_avisos_mod
from ui import historial_notificaciones
from ui.browser_notifications import BrowserNotifier


_NTFY_RED_LOCK = threading.Lock()
_NTFY_HIST_LOCK = threading.Lock()
_NTFY_COOLDOWN_HASTA: dict[str, float] = {}
_NTFY_ULTIMO_DIAG: dict[str, str] = {}
_NTFY_ENVIOS_EN_CURSO: set[tuple[str, str, str]] = set()
_NTFY_COOLDOWN_SEG = 60.0
_NTFY_TIMEOUT = (2.0, 4.0)


# Clave del historial de señales con el último marco vigilado y cuándo se vio cada marco.
_CLAVE_MARCOS_VISTOS = "__marcos_vistos__"
# Al volver a un marco que no se vigila desde hace más de esto, lo guardado de ese marco
# está viejo: se avisa de las señales vigentes como si fueran nuevas.
_SEG_MARCO_RETOMADO = 20 * 60
# Clave del historial de señales con la última señal avisada por activo y marco: "VEREDICTO|vela".
_CLAVE_AVISADAS = "__avisadas__"
# Ajustes de evaluación con los que se registraron esas señales: si cambian, se pueden volver a avisar.
_CLAVE_FIRMA_AVISADAS = "__firma_avisadas__"
# Marca de que «Alertar señales» estuvo apagado: al volver a encenderlo se envía el resumen.
_CLAVE_SENALES_PAUSADAS = "__senales_pausadas__"
# Día (NY) del último resumen de apertura enviado.
_CLAVE_APERTURA = "__resumen_apertura__"
# Resumen que no se pudo enviar (ntfy falló): se reintenta en el siguiente ciclo.
_CLAVE_RESUMEN_PENDIENTE = "__resumen_pendiente__"
# Vela en que cada activo entró en su veredicto actual, por marco ({ticker: {veredicto, vela, conocido}}).
# «conocido» es False si ya estaba así cuando se empezó a vigilar (no se vio el cambio).
_CLAVE_DESDE = "__desde__"
# A quién y qué se avisa de las señales (alcance, tipo, activos), por marco: si cambia, va el resumen.
_CLAVE_ALCANCE_SENALES = "__alcance_senales__"
# Desde cuántas señales nuevas en un mismo ciclo se juntan en un solo mensaje (solo cerca del límite).
_MIN_AGRUPAR = 3
# ntfy.sh gratis admite 250 mensajes al día por IP. Desde este número de envíos al móvil en el día se
# empiezan a agrupar las señales nuevas, para no llegar al límite.
_AGRUPAR_DESDE = 200
# Tamaño máximo de un mensaje agrupado (ntfy admite 4096 bytes; se deja margen).
_MAX_BYTES_MENSAJE = 3500


def _cerca_limite_ntfy() -> bool:
    try:
        from ui import historial_notificaciones

        return historial_notificaciones.enviadas_movil_hoy() >= _AGRUPAR_DESDE
    except Exception:
        return False


def _orden_importancia(fila) -> tuple:
    """Clave para ordenar señales: primero la confluencia más fuerte (en valor absoluto), luego el RVOL."""
    def _num(v) -> float:
        try:
            x = float(v)
            return x if pd.notna(x) else 0.0
        except (TypeError, ValueError):
            return 0.0

    return (-abs(_num(fila.get("Score_Total", fila.get("Confluencia", 0.0)))), -_num(fila.get("RVOL", 0.0)))


_DIAS_CORTOS = ("lun", "mar", "mié", "jue", "vie", "sáb", "dom")


def texto_vela(marco: str, vela) -> str:
    """Línea con la vela en que ocurrió el evento (no la hora en que llega el aviso). "" si no se sabe."""
    if vela is None or str(vela).strip() == "":
        return ""
    try:
        ts = pd.Timestamp(vela)
        if ts.tzinfo is not None:
            ts = ts.tz_convert("America/New_York")
    except (TypeError, ValueError):
        return ""
    dia = _DIAS_CORTOS[ts.weekday()]
    if str(marco) == "1W":
        return f"Vela 1W: semana del {dia} {ts.strftime('%d/%m/%Y')}"
    if str(marco) == "1D":
        return f"Vela 1D: {dia} {ts.strftime('%d/%m/%Y')}"
    return f"Vela {marco}: {dia} {ts.strftime('%d/%m/%Y %H:%M')} NY"


def _recortar_resumen_movil(lineas_senales: list[str], resto: list[str]) -> str:
    """Resumen para ntfy (máx. 4096 bytes): las señales que quepan, «… y N más» y el resto entero."""
    def _bytes(ls: list[str]) -> int:
        return len("\n".join(ls).encode("utf-8"))

    if _bytes(lineas_senales + resto) <= _MAX_BYTES_MENSAJE:
        return "\n".join(lineas_senales + resto)
    n = len(lineas_senales)
    while n > 0 and _bytes(lineas_senales[:n] + [f"… y {len(lineas_senales) - n} más (verlas en la web)"] + resto) > _MAX_BYTES_MENSAJE:
        n -= 1
    texto = "\n".join(lineas_senales[:n] + [f"… y {len(lineas_senales) - n} más (verlas en la web)"] + resto)
    return texto.encode("utf-8")[:_MAX_BYTES_MENSAJE].decode("utf-8", "ignore")


def texto_desde(marco: str, vela, conocido: bool = True) -> str:
    """«desde vie 18/12 15:55» (o «ya vigente el …» si no se vio cuándo empezó). "" si no se sabe."""
    linea = texto_vela(marco, vela)
    if not linea:
        return ""
    ts = pd.Timestamp(vela)
    if ts.tzinfo is not None:
        ts = ts.tz_convert("America/New_York")
    dia = _DIAS_CORTOS[ts.weekday()]
    if str(marco) == "1W":
        cuando = f"sem. del {ts.strftime('%d/%m')}"
    elif str(marco) == "1D":
        cuando = f"{dia} {ts.strftime('%d/%m')}"
    else:
        cuando = f"{dia} {ts.strftime('%d/%m %H:%M')}"
    return f"desde {cuando}" if conocido else f"ya vigente el {cuando}"


def _con_vela(texto: str, marco: str, vela) -> str:
    linea = texto_vela(marco, vela)
    return f"{texto}\n{linea}" if linea else texto


def _clave_de_marco(base: str, marco: str) -> str:
    """Clave de estado propia de un marco: cada marco vigilado lleva su propio estado."""
    return f"{base}{marco}"


def _marco_retomado(
    historial: dict, marco: str, ahora: float, vigilados: list[str] | None = None
) -> tuple[bool, bool]:
    """(retomado, hay_que_guardar). Registra que `marco` se está vigilando ahora. `vigilados`: todos los
    marcos que se vigilan a la vez (None: solo este)."""
    info = historial.get(_CLAVE_MARCOS_VISTOS)
    info = dict(info) if isinstance(info, dict) else {}
    vistos = dict(info.get("visto") or {}) if isinstance(info.get("visto"), dict) else {}
    ultimo = info.get("ultimo")
    activos = info.get("activos")
    if not isinstance(activos, list):
        activos = [ultimo] if ultimo else []
    try:
        visto = float(vistos.get(marco)) if vistos.get(marco) is not None else None
    except (TypeError, ValueError):
        visto = None
    # Solo al empezar a vigilar el marco: si se vuelve rápido a uno anterior, sus señales ya estaban avisadas.
    retomado = bool(activos) and marco not in activos and (visto is None or ahora - visto > _SEG_MARCO_RETOMADO)
    vigilados_set = set(vigilados) if vigilados else {marco}
    nuevos_activos = [m for m in activos if m in vigilados_set and m != marco] + [marco]
    guardar = (
        ultimo != marco
        or sorted(nuevos_activos) != sorted(activos)
        or visto is None
        or ahora - visto >= 60
    )
    if guardar:
        vistos[marco] = ahora
        historial[_CLAVE_MARCOS_VISTOS] = {"ultimo": marco, "visto": vistos, "activos": nuevos_activos}
    return retomado, guardar


def ruta_historial_alertas_precio(ruta: str | Path = ".ntfy_alertas_precio_historial.json") -> Path:
    """Historial de alertas de precio disparadas, compartido por la interfaz y el motor."""
    pr = Path(ruta)
    dir_ntfy = os.environ.get("TRADING_NTFY_DIR", "").strip()
    return Path(dir_ntfy) / pr.name if (dir_ntfy and not pr.is_absolute()) else pr


def leer_historial_alertas_precio(ruta: Path | None = None) -> dict:
    ruta = Path(ruta) if ruta is not None else ruta_historial_alertas_precio()
    with _NTFY_HIST_LOCK:
        try:
            raw = json.loads(ruta.read_text(encoding="utf-8")) if ruta.exists() else {}
        except Exception:
            raw = {}
    return raw if isinstance(raw, dict) else {}


def olvidar_alerta_precio(aid: str) -> None:
    """Al reactivar o borrar una alerta: se olvida que se disparó, en memoria y en disco (el motor
    lee el disco), para que pueda volver a dispararse."""
    aid = str(aid or "").strip()
    if not aid:
        return
    claves = (aid, f"{aid}|hasta", f"{aid}|info")
    hist = st.session_state.get("ntfy_historial_alertas_precio")
    if isinstance(hist, dict):
        for k in claves:
            hist.pop(k, None)
    ruta = ruta_historial_alertas_precio()
    with _NTFY_HIST_LOCK:
        try:
            raw = json.loads(ruta.read_text(encoding="utf-8")) if ruta.exists() else {}
            if isinstance(raw, dict) and any(k in raw for k in claves):
                for k in claves:
                    raw.pop(k, None)
                escribir_texto_atomico(ruta, json.dumps(raw, ensure_ascii=False, indent=2))
        except Exception:
            pass


def _es_estado_neutro_senal(veredicto: str) -> bool:
    """Devuelve True si el veredicto representa estado neutro (habilita una nueva notificación)."""
    ver_u = str(veredicto or "").strip().upper()
    return ver_u not in (
        "COMPRA",
        "VENTA",
        "COMPRA DESACELERANDO",
        "VENTA DESACELERANDO",
    )


def _limpiar_bloqueo_browser_clave(clave_estado: str) -> None:
    """Rearma el canal navegador para `clave_estado` cuando el activo vuelve a estado neutro."""
    enviadas_nav = st.session_state.get("_browser_notif_enviadas")
    if isinstance(enviadas_nav, dict):
        enviadas_nav.pop(f"warren-{clave_estado}", None)


def _codificar_header_ntfy(valor: str) -> str:
    """Codifica títulos con emojis/Unicode en RFC 2047 UTF-8 para evitar UnicodeEncodeError en latin-1."""
    texto = str(valor or "")
    try:
        texto.encode("latin-1")
        return texto
    except UnicodeEncodeError:
        b64 = base64.b64encode(texto.encode("utf-8")).decode("ascii")
        return f"=?utf-8?B?{b64}?="


class NtfyNotifier:
    """Envía alertas de señales y alertas de precio (1x) a un tema de ntfy evitando duplicados."""

    ALCANCES_VALIDOS = ("General", "Solo favoritos", "Activos específicos")
    TIPOS_SENAL_VALIDOS = ("Ambas", "Solo COMPRA", "Solo VENTA")

    def __init__(
        self,
        tema: str,
        base_url: str = "https://ntfy.sh",
        alcance: str = "General",
        favoritos: set[str] | list[str] | None = None,
        tickers_especificos: set[str] | list[str] | None = None,
        tipo_senal: str = "Ambas",
        reglas_tickers: dict[str, str] | None = None,
        alertar_desaceleracion: bool = True,
        alertar_posiciones: bool = True,
        aviso_divergencia: bool = False,
        alertar_senales: bool = True,
        alcances_avisos: dict | None = None,
        registrar_historial: bool = False,
        modo_async: bool = False,
        ntfy_movil_senales: bool = True,
        ntfy_movil_alertas: bool = True,
        browser_senales: bool = False,
        browser_sonido_senales: bool = True,
        browser_alertas: bool = False,
        browser_sonido_alertas: bool = True,
        ruta_historial: str = ".ntfy_historial.json",
        ruta_historial_alertas: str = ".ntfy_alertas_precio_historial.json",
        ruta_historial_posiciones: str = ".ntfy_posiciones_historial.json",
    ):
        self.tema = (tema or "").strip()
        self.base_url = base_url.rstrip("/")
        alcance_limpio = (alcance or "General").strip()
        self.alcance = (
            alcance_limpio if alcance_limpio in self.ALCANCES_VALIDOS else "General"
        )
        self.favoritos = {
            str(t).strip().upper() for t in (favoritos or []) if str(t).strip()
        }
        self.tickers_especificos = {
            str(t).strip().upper()
            for t in (tickers_especificos or [])
            if str(t).strip()
        }
        tipo_limpio = (tipo_senal or "Ambas").strip()
        self.tipo_senal = (
            tipo_limpio if tipo_limpio in self.TIPOS_SENAL_VALIDOS else "Ambas"
        )
        self.reglas_tickers: dict[str, str] = {}
        if isinstance(reglas_tickers, dict):
            for k, v in reglas_tickers.items():
                tk = str(k).strip().upper()
                reg = str(v).strip()
                if tk and reg in self.TIPOS_SENAL_VALIDOS:
                    self.reglas_tickers[tk] = reg
                    self.tickers_especificos.add(tk)
        # Señales nuevas de COMPRA/VENTA (desaceleración, divergencia y posiciones tienen su propia casilla).
        self.alertar_senales = bool(alertar_senales)
        self.alertar_desaceleracion = bool(alertar_desaceleracion)
        # Activos y tipo propios de desaceleración, divergencia y posiciones (sin ellos, heredan los de las señales).
        self.alcances_avisos = alcances_avisos_mod.normalizar_config(
            {
                "ntfy_alcance": self.alcance,
                "ntfy_tipo_senal": self.tipo_senal,
                "ntfy_tickers_especificos": sorted(self.tickers_especificos),
                "ntfy_reglas_tickers": self.reglas_tickers,
                **{
                    k: v
                    for k, v in (alcances_avisos or {}).items()
                    if k in alcances_avisos_mod.CLAVES_CFG
                },
            }
        )
        self.alertar_posiciones = bool(alertar_posiciones)
        # Aviso 🔀 de posible divergencia de la pestaña 4 (los de quiebre y desaceleración ya los cubre alertar_desaceleracion).
        self.aviso_divergencia = bool(aviso_divergencia)
        # Guarda cada notificación enviada en el panel derecho «Notificaciones» (lo piden la app y el motor).
        self.registrar_historial = bool(registrar_historial)
        # Fuera del horario que ve el usuario: se evalúa y se anota el estado como si se hubiera avisado,
        # pero no se envía nada (ni web ni móvil) ni se guarda en el historial.
        self.silencioso = False
        self.modo_async = bool(modo_async)
        self.ntfy_movil_senales = bool(ntfy_movil_senales)
        self.ntfy_movil_alertas = bool(ntfy_movil_alertas)
        self.browser_senales = bool(browser_senales)
        self.browser_sonido_senales = bool(browser_sonido_senales)
        self.browser_alertas = bool(browser_alertas)
        self.browser_sonido_alertas = bool(browser_sonido_alertas)
        # TRADING_NTFY_DIR permite aislar los historiales de ntfy (p. ej. en las pruebas).
        dir_ntfy = os.environ.get("TRADING_NTFY_DIR", "").strip()

        def _ruta(r: str) -> Path:
            pr = Path(r)
            return Path(dir_ntfy) / pr.name if (dir_ntfy and not pr.is_absolute()) else pr

        self.ruta_historial = _ruta(ruta_historial)
        self.ruta_historial_alertas = _ruta(ruta_historial_alertas)
        self.ruta_historial_posiciones = _ruta(ruta_historial_posiciones)
        # Historial propio de los avisos de la pestaña 4, junto al de señales (p. ej. el del motor).
        self.ruta_historial_avisos = self.ruta_historial.with_name(
            f"{self.ruta_historial.stem}_avisos.json"
        )
        # Historial de los avisos de movimientos fuertes de precio.
        self.ruta_historial_movimientos = self.ruta_historial.with_name(
            f"{self.ruta_historial.stem}_movimientos.json"
        )

    @classmethod
    def reiniciar_estado_red(cls) -> None:
        """Limpia cooldowns y tokens en curso (útil en pruebas unitarias)."""
        with _NTFY_RED_LOCK:
            _NTFY_COOLDOWN_HASTA.clear()
            _NTFY_ULTIMO_DIAG.clear()
            _NTFY_ENVIOS_EN_CURSO.clear()

    def _registrar_en_historial(self, titulo: str, mensaje: str, canal: str) -> None:
        if self.registrar_historial and not self.silencioso:
            historial_notificaciones.registrar(titulo, mensaje, canal)

    def _registrar_sin_movil(self, titulo: str, mensaje: str) -> None:
        """El motor no pudo enviar al móvil: queda en el historial para que la web lo muestre (con 🌐) y no
        se pierda. En la interfaz no hace falta: ella misma lo muestra en la web y lo registra."""
        if not self.modo_async:
            self._registrar_en_historial(titulo, mensaje, historial_notificaciones.CANAL_SIN_MOVIL)

    def _segundos_cooldown_restantes(self) -> float:
        with _NTFY_RED_LOCK:
            hasta = _NTFY_COOLDOWN_HASTA.get(self.base_url, 0.0)
        return max(0.0, hasta - time.monotonic())

    def _registrar_fallo_red(self, detalle: str) -> None:
        with _NTFY_RED_LOCK:
            _NTFY_COOLDOWN_HASTA[self.base_url] = time.monotonic() + _NTFY_COOLDOWN_SEG
            _NTFY_ULTIMO_DIAG[self.base_url] = detalle

    def _registrar_exito_red(self, detalle: str) -> None:
        with _NTFY_RED_LOCK:
            _NTFY_COOLDOWN_HASTA.pop(self.base_url, None)
            _NTFY_ULTIMO_DIAG[self.base_url] = detalle

    def _sincronizar_diagnostico_sesion(self) -> None:
        with _NTFY_RED_LOCK:
            diag = _NTFY_ULTIMO_DIAG.get(self.base_url)
        if diag:
            try:
                st.session_state["ntfy_ultimo_diagnostico"] = diag
            except Exception:
                pass

    def _persistir_entrada_historial_hilo(self, ruta: Path, clave: str, valor) -> None:
        with _NTFY_HIST_LOCK:
            data = {}
            if ruta.exists():
                try:
                    raw = json.loads(ruta.read_text(encoding="utf-8"))
                    if isinstance(raw, dict):
                        data = raw
                except Exception:
                    data = {}
            data[clave] = valor
            try:
                escribir_texto_atomico(ruta, json.dumps(data, ensure_ascii=False, indent=2))
            except Exception:
                pass

    def _despachar_async(
        self,
        *,
        ruta_hist: Path,
        clave_hist: str,
        valor_hist,
        firma_dedup: str,
        mensaje: str,
        titulo: str,
        prioridad: str = "default",
        tags: str | None = None,
    ) -> bool:
        """Envía una notificación ntfy en segundo plano sin bloquear el hilo de UI de Streamlit."""
        if not mensaje or not self.esta_configurado:
            return False
        if getattr(self.enviar, "__func__", None) is not NtfyNotifier.enviar:
            return bool(
                self.enviar(
                    mensaje=mensaje,
                    titulo=titulo,
                    prioridad=prioridad,
                    tags=tags,
                )
            )
        rest = self._segundos_cooldown_restantes()
        if rest > 0.0:
            self._sincronizar_diagnostico_sesion()
            return False

        token = (str(ruta_hist), str(clave_hist), str(firma_dedup))
        with _NTFY_RED_LOCK:
            if token in _NTFY_ENVIOS_EN_CURSO:
                return False
            _NTFY_ENVIOS_EN_CURSO.add(token)

        url = f"{self.base_url}/{self.tema}"
        headers = {
            "Title": _codificar_header_ntfy(titulo),
            "Priority": prioridad,
        }
        if tags:
            headers["Tags"] = _codificar_header_ntfy(tags)
        payload = mensaje.encode("utf-8")

        def _worker():
            try:
                if self._segundos_cooldown_restantes() > 0.0:
                    return
                resp = requests.post(
                    url,
                    data=payload,
                    headers=headers,
                    timeout=_NTFY_TIMEOUT,
                )
                if 200 <= resp.status_code < 300:
                    self._registrar_exito_red(f"HTTP {resp.status_code} -> {url}")
                    self._registrar_en_historial(titulo, mensaje, "movil")
                    self._persistir_entrada_historial_hilo(ruta_hist, clave_hist, valor_hist)
                else:
                    self._registrar_fallo_red(f"HTTP {resp.status_code} -> {url}")
            except Exception as exc:
                self._registrar_fallo_red(f"Error red ntfy (pausa {int(_NTFY_COOLDOWN_SEG)}s): {exc}")
            finally:
                with _NTFY_RED_LOCK:
                    _NTFY_ENVIOS_EN_CURSO.discard(token)

        threading.Thread(target=_worker, daemon=True, name="ntfy-dispatch").start()
        return True

    def _enviar_no_bloqueante(
        self,
        *,
        mensaje: str,
        titulo: str,
        prioridad: str = "default",
        tags: str | None = None,
    ) -> bool:
        """
        Envía a ntfy en un hilo aparte y devuelve de inmediato (la UI no espera a la red).
        Devuelve False sin enviar si ntfy está en pausa por un fallo reciente (se reintenta
        en el siguiente ciclo) o si ese mismo mensaje ya está en camino.
        """
        if not self.modo_async:
            return self.enviar(mensaje=mensaje, titulo=titulo, prioridad=prioridad, tags=tags)
        if not mensaje or not self.esta_configurado:
            return False
        if self._segundos_cooldown_restantes() > 0.0:
            self._sincronizar_diagnostico_sesion()
            return False
        token = ("directo", str(titulo), str(mensaje))
        with _NTFY_RED_LOCK:
            if token in _NTFY_ENVIOS_EN_CURSO:
                return False
            _NTFY_ENVIOS_EN_CURSO.add(token)
        url = f"{self.base_url}/{self.tema}"
        headers = {"Title": _codificar_header_ntfy(titulo), "Priority": prioridad}
        if tags:
            headers["Tags"] = _codificar_header_ntfy(tags)
        payload = mensaje.encode("utf-8")

        def _worker():
            try:
                resp = requests.post(url, data=payload, headers=headers, timeout=_NTFY_TIMEOUT)
                if 200 <= resp.status_code < 300:
                    self._registrar_exito_red(f"HTTP {resp.status_code} -> {url}")
                    self._registrar_en_historial(titulo, mensaje, "movil")
                else:
                    self._registrar_fallo_red(f"HTTP {resp.status_code} -> {url}")
            except Exception as exc:
                self._registrar_fallo_red(f"Error red ntfy (pausa {int(_NTFY_COOLDOWN_SEG)}s): {exc}")
            finally:
                with _NTFY_RED_LOCK:
                    _NTFY_ENVIOS_EN_CURSO.discard(token)

        threading.Thread(target=_worker, daemon=True, name="ntfy-dispatch-directo").start()
        return True

    @property
    def esta_configurado(self) -> bool:
        return bool(self.tema)

    @property
    def ntfy_senales_activo(self) -> bool:
        return bool(self.esta_configurado and self.ntfy_movil_senales)

    @property
    def ntfy_alertas_activo(self) -> bool:
        return bool(self.esta_configurado and self.ntfy_movil_alertas)

    @property
    def puede_entregar_senales(self) -> bool:
        return bool(self.ntfy_senales_activo or self.browser_senales)

    @property
    def puede_entregar_alertas(self) -> bool:
        return bool(self.ntfy_alertas_activo or self.browser_alertas)

    def _notificar_navegador(
        self,
        *,
        titulo: str,
        mensaje: str,
        tags: str | None = None,
        es_alerta_precio: bool = False,
        tag_id: str = "",
        firma_dedup: str = "",
    ) -> bool:
        if self.silencioso:
            return True
        clave_nav = str(tag_id or f"warren-{'alerta' if es_alerta_precio else 'notif'}-{titulo}").strip()
        firma_nav = str(firma_dedup or f"{titulo}|{mensaje}").strip()
        enviadas_nav = st.session_state.get("_browser_notif_enviadas")
        if not isinstance(enviadas_nav, dict):
            enviadas_nav = {}
            st.session_state["_browser_notif_enviadas"] = enviadas_nav

        if es_alerta_precio:
            if not self.browser_alertas:
                return False
            if enviadas_nav.get(clave_nav) == firma_nav:
                return False
            BrowserNotifier.encolar_evento(
                titulo=titulo,
                cuerpo=mensaje,
                tono="price",
                sonido=self.browser_sonido_alertas,
                tag=clave_nav,
            )
            enviadas_nav[clave_nav] = firma_nav
            self._registrar_en_historial(titulo, mensaje, "navegador")
            return True
        if not self.browser_senales:
            return False
        if enviadas_nav.get(clave_nav) == firma_nav:
            return False
        BrowserNotifier.encolar_evento(
            titulo=titulo,
            cuerpo=mensaje,
            tono=BrowserNotifier.inferir_tono(titulo, mensaje, tags or ""),
            sonido=self.browser_sonido_senales,
            tag=clave_nav,
        )
        enviadas_nav[clave_nav] = firma_nav
        self._registrar_en_historial(titulo, mensaje, "navegador")
        return True

    def enviar_resumen_si_toca(self, cuadro_est, marco: str, estado_key: str = "ntfy_ultimo_veredicto") -> bool:
        """Tras `procesar_cuadro`: envía el resumen de señales vigentes si cambiaron los ajustes, se volvió
        al marco, se reactivaron las señales, es la apertura o alguna señal dejó de estar vigente. Si ntfy
        falla, queda pendiente y se reintenta en el siguiente ciclo."""
        ajustes = bool(getattr(self, "ajustes_cambiados", False))
        apertura = bool(getattr(self, "resumen_apertura", False)) and not ajustes
        terminadas = list(getattr(self, "senales_terminadas", []) or [])
        ya_no = list(getattr(self, "ya_no_vigentes", []) or [])
        fuera = [tuple(x) for x in getattr(self, "fuera_de_alcance", []) or []]
        if not (ajustes or apertura or terminadas or ya_no):
            return False
        ok = self.enviar_resumen_vigentes(
            cuadro_est,
            marco,
            getattr(self, "senales_nuevas", []),
            apertura=apertura,
            terminadas=terminadas,
            ya_no_vigentes=ya_no,
            por_ajustes=ajustes,
            desde=getattr(self, "desde_senales", None),
            fuera_de_alcance=fuera,
        )
        historial = self._cargar_historial(estado_key)
        clave_pend = _clave_de_marco(_CLAVE_RESUMEN_PENDIENTE, marco)
        legado = historial.get(_CLAVE_RESUMEN_PENDIENTE)
        if isinstance(legado, dict) and legado.get("marco") == marco:
            # Pendiente guardado antes de que cada marco tuviera el suyo.
            historial.pop(_CLAVE_RESUMEN_PENDIENTE, None)
            historial.setdefault(clave_pend, legado)
        previo = historial.get(clave_pend)
        nuevo = (
            {
                "marco": marco,
                "ajustes": ajustes,
                "apertura": apertura,
                "terminadas": [list(x) for x in terminadas],
                "ya_no": ya_no,
                "fuera": [list(x) for x in fuera],
            }
            if ok is False
            else None
        )
        if previo != nuevo:
            if nuevo is None:
                historial.pop(clave_pend, None)
            else:
                historial[clave_pend] = nuevo
            st.session_state[estado_key] = historial
            self._guardar_historial(historial)
        return bool(ok)

    @staticmethod
    def _lista_corta(items: list[str], maximo: int = 30) -> str:
        texto = ", ".join(items[:maximo])
        return texto + (f" … y {len(items) - maximo} más" if len(items) > maximo else "")

    def enviar_resumen_vigentes(
        self,
        cuadro_est,
        marco: str,
        nuevas=(),
        apertura: bool = False,
        terminadas=(),
        ya_no_vigentes=(),
        por_ajustes: bool = True,
        desde: dict | None = None,
        fuera_de_alcance=(),
    ) -> bool | None:
        """Un solo mensaje con todas las señales vigentes (COMPRA/VENTA, también desacelerando) del alcance
        de las señales, y las que dejaron de estarlo. Las nuevas ya llegan aparte, marcadas con 🆕."""
        if not self.alertar_senales or not self.puede_entregar_senales or cuadro_est is None:
            return None
        filas = []
        for _, fila in cuadro_est.iterrows():
            ticker = str(fila.get("Ticker", "")).strip().upper()
            veredicto = str(fila.get("Veredicto", "")).strip().upper()
            if not ticker or _es_estado_neutro_senal(veredicto):
                continue
            direccion = "COMPRA" if veredicto.startswith("COMPRA") else "VENTA"
            if not self._permitido_por_alcance(ticker) or not self._senal_permitida(ticker, direccion):
                continue
            try:
                score = float(fila.get("Score_Total", fila.get("Confluencia", 0.0)))
            except (TypeError, ValueError):
                score = 0.0
            filas.append((-abs(score) if pd.notna(score) else 0.0, ticker, veredicto, score))
        filas.sort()
        desde = desde if isinstance(desde, dict) else {}

        def _linea(t: str, v: str, s) -> str:
            linea = f"{t} {v} · {s:+.2f}" if pd.notna(s) else f"{t} {v}"
            reg = desde.get(t)
            if isinstance(reg, dict) and reg.get("veredicto") == v:
                cuando = texto_desde(marco, reg.get("vela"), bool(reg.get("conocido", True)))
                if cuando:
                    linea += f" · {cuando}"
            return linea

        # En la web y en el historial van todas; al móvil, las que quepan en un mensaje de ntfy.
        lineas_senales = [_linea(t, v, s) for _, t, v, s in filas]
        if not lineas_senales:
            lineas_senales = ["Ninguna señal vigente con estos ajustes." if por_ajustes else "Ninguna señal vigente."]
        # Grupos de activos tras las señales: en la web, un encabezado («… (N):») y un activo por línea, sin
        # recortar; al móvil, en una sola línea separada por comas (recortada si es muy larga).
        terminadas = [tuple(x) for x in terminadas or ()]
        fuera_de_alcance = [tuple(x) for x in fuera_de_alcance or ()]
        grupos = [
            ("Terminadas en esta vela", [f"{t} ({p} → {a})" for t, p, a in terminadas]),
            ("Ya no vigentes con estos ajustes", [str(t) for t in ya_no_vigentes or ()]),
            ("Siguen vigentes, pero ya no se avisan", [f"{t} ({v})" for t, v in fuera_de_alcance]),
        ]
        lineas = []
        lineas_movil = []
        for encabezado, items in grupos:
            if items:
                lineas += ["", f"{encabezado} ({len(items)}):", *items]
                lineas_movil += ["", f"{encabezado}: " + self._lista_corta(items)]
        # Sin « · X» al final: el historial lo tomaría por el nombre de un activo.
        titulo = (
            f"📋 Señales vigentes al abrir en {marco}: {len(filas)}"
            if apertura
            else f"📋 Señales vigentes en {marco}: {len(filas)}"
        )
        mensaje = "\n".join(lineas_senales + lineas)
        self._notificar_navegador(
            titulo=titulo,
            mensaje=mensaje,
            tags="clipboard",
            tag_id=f"warren-resumen-{marco}",
            firma_dedup=mensaje,
        )
        if self.ntfy_senales_activo:
            mensaje_movil = _recortar_resumen_movil(lineas_senales, lineas_movil)
            # El móvil manda: si ntfy falla, devuelve False y quien llama lo reintenta. En el historial
            # queda el resumen completo (el mismo que en la web, así se juntan en una sola fila).
            ok = bool(self.enviar(mensaje=mensaje_movil, titulo=titulo, prioridad="low", tags="clipboard", registrar=False))
            if ok:
                self._registrar_en_historial(titulo, mensaje, "movil")
            else:
                self._registrar_sin_movil(titulo, mensaje)
            return ok
        return None

    def _despachar_evento_canal(
        self,
        *,
        ruta_hist: Path,
        historial: dict,
        clave_hist: str,
        valor_hist,
        firma_dedup: str,
        mensaje: str,
        titulo: str,
        prioridad: str = "default",
        tags: str | None = None,
    ) -> tuple[bool, bool]:
        """Despacha a ntfy y/o navegador. Devuelve (entregado_alguno, persistir_hist_sync)."""
        nav_ok = self._notificar_navegador(
            titulo=titulo,
            mensaje=mensaje,
            tags=tags,
            es_alerta_precio=False,
            tag_id=f"warren-{clave_hist}",
            firma_dedup=firma_dedup,
        )
        ntfy_ok = False
        persistir_sync = False
        if self.ntfy_senales_activo:
            if self.modo_async:
                ntfy_ok = self._despachar_async(
                    ruta_hist=ruta_hist,
                    clave_hist=clave_hist,
                    valor_hist=valor_hist,
                    firma_dedup=firma_dedup,
                    mensaje=mensaje,
                    titulo=titulo,
                    prioridad=prioridad,
                    tags=tags,
                )
            else:
                ntfy_ok = self.enviar(
                    mensaje=mensaje,
                    titulo=titulo,
                    prioridad=prioridad,
                    tags=tags,
                )
                if ntfy_ok:
                    persistir_sync = True
        if nav_ok and not persistir_sync:
            # Si solo despachó al navegador (o ntfy corre en segundo plano), marcar en memoria
            # para evitar repetir el sonido en el siguiente refresco inmediato.
            historial[clave_hist] = valor_hist
            persistir_sync = not self.ntfy_senales_activo
        return bool(ntfy_ok or nav_ok), persistir_sync

    def _cargar_historial_archivo(self, ruta: Path, estado_key: str) -> dict:
        data_disco = {}
        with _NTFY_HIST_LOCK:
            if ruta.exists():
                try:
                    raw = json.loads(ruta.read_text(encoding="utf-8"))
                    if isinstance(raw, dict):
                        data_disco = raw
                except Exception:
                    data_disco = {}

        if estado_key in st.session_state and isinstance(
            st.session_state[estado_key], dict
        ):
            if self.modo_async and data_disco:
                mem = st.session_state[estado_key]
                for k_d, v_d in data_disco.items():
                    if k_d not in mem:
                        mem[k_d] = v_d
                    elif isinstance(v_d, dict) and isinstance(mem.get(k_d), dict):
                        vela_d = str(v_d.get("ultima_vela", "") or "")
                        vela_m = str(mem[k_d].get("ultima_vela", "") or "")
                        if vela_d and (not vela_m or vela_d > vela_m):
                            mem[k_d] = v_d
            return st.session_state[estado_key]

        st.session_state[estado_key] = data_disco
        return data_disco

    def _guardar_historial_archivo(self, ruta: Path, historial: dict) -> None:
        with _NTFY_HIST_LOCK:
            try:
                escribir_texto_atomico(ruta, json.dumps(historial, ensure_ascii=False, indent=2))
            except Exception:
                pass

    def _cargar_historial(self, estado_key: str) -> dict:
        return self._cargar_historial_archivo(self.ruta_historial, estado_key)

    def _guardar_historial(self, historial: dict) -> None:
        self._guardar_historial_archivo(self.ruta_historial, historial)

    def _permitido_por_alcance(self, ticker: str) -> bool:
        if self.alcance == "Solo favoritos":
            return ticker in self.favoritos
        if self.alcance == "Activos específicos":
            return ticker in self.tickers_especificos
        return True

    def _permitido_para_aviso(self, aviso: str, ticker: str) -> bool:
        """Si el ticker está entre los activos propios de ese aviso ('desac', 'diverg' o 'pos')."""
        alcance = self.alcances_avisos[f"ntfy_{aviso}_alcance"]
        if alcance == "Solo favoritos":
            return ticker in self.favoritos
        if alcance == "Activos específicos":
            return ticker in self.alcances_avisos[f"ntfy_{aviso}_tickers"]
        return True

    def _tipo_permitido_para_aviso(self, aviso: str, direccion: str) -> bool:
        tipo = self.alcances_avisos[f"ntfy_{aviso}_tipo"]
        return tipo == "Ambas" or tipo == f"Solo {direccion}"

    def _tipo_senal_permitido_para_ticker(self, ticker: str) -> str:
        if self.alcance == "Activos específicos":
            return self.reglas_tickers.get(ticker, "Ambas")
        return self.tipo_senal

    def _alcance_senales(self) -> dict:
        """Lo que decide de qué señales se avisa: alcance, tipo y, según el alcance, sus activos."""
        d = {"alcance": self.alcance, "tipo": self.tipo_senal}
        if self.alcance == "Solo favoritos":
            d["favoritos"] = sorted(self.favoritos)
        elif self.alcance == "Activos específicos":
            d["reglas"] = {t: self.reglas_tickers.get(t, "Ambas") for t in sorted(self.tickers_especificos)}
        return d

    @staticmethod
    def _alcance_permite(alc: dict, ticker: str, direccion: str) -> bool:
        """Como `_permitido_por_alcance` + `_senal_permitida`, pero con un alcance guardado."""
        tipo = str(alc.get("tipo", "Ambas"))
        if alc.get("alcance") == "Solo favoritos" and ticker not in (alc.get("favoritos") or []):
            return False
        if alc.get("alcance") == "Activos específicos":
            reglas = alc.get("reglas") or {}
            if ticker not in reglas:
                return False
            tipo = str(reglas.get(ticker, "Ambas"))
        return tipo == "Ambas" or tipo == f"Solo {direccion}"

    def _senal_permitida(self, ticker: str, veredicto: str) -> bool:
        regla = self._tipo_senal_permitido_para_ticker(ticker)
        if regla == "Solo COMPRA":
            return veredicto == "COMPRA"
        if regla == "Solo VENTA":
            return veredicto == "VENTA"
        return veredicto in ("COMPRA", "VENTA")

    def enviar(
        self,
        mensaje: str,
        titulo: str = "Alerta Trading",
        prioridad: str = "default",
        tags: str | None = None,
        ignorar_cooldown: bool = False,
        registrar: bool = True,
    ) -> bool:
        """Envía a ntfy. Con `registrar` en False no lo anota en el historial (lo hace quien llama)."""
        if self.silencioso:
            return True
        if not mensaje:
            st.session_state["ntfy_ultimo_diagnostico"] = "Mensaje vacío"
            return False

        if not self.esta_configurado:
            st.session_state["ntfy_ultimo_diagnostico"] = (
                "Sin tema configurado (revisa ntfy_tema o NTFY_TOPIC)"
            )
            return False

        if not ignorar_cooldown:
            rest = self._segundos_cooldown_restantes()
            if rest > 0.0:
                st.session_state["ntfy_ultimo_diagnostico"] = (
                    f"ntfy temporalmente inaccesible (reintento en {int(rest) + 1}s)"
                )
                if registrar:
                    self._registrar_sin_movil(titulo, mensaje)
                return False

        url = f"{self.base_url}/{self.tema}"
        headers = {
            "Title": _codificar_header_ntfy(titulo),
            "Priority": prioridad,
        }
        if tags:
            headers["Tags"] = _codificar_header_ntfy(tags)
        try:
            resp = requests.post(
                url,
                data=mensaje.encode("utf-8"),
                headers=headers,
                timeout=_NTFY_TIMEOUT,
            )
            ok = 200 <= resp.status_code < 300
            diag = f"HTTP {resp.status_code} -> {url}"
            if ok:
                self._registrar_exito_red(diag)
                if registrar:
                    self._registrar_en_historial(titulo, mensaje, "movil")
            else:
                self._registrar_fallo_red(diag)
                if registrar:
                    self._registrar_sin_movil(titulo, mensaje)
            st.session_state["ntfy_ultimo_diagnostico"] = diag
            return ok
        except Exception as exc:
            diag = f"Error red ntfy: {exc}"
            self._registrar_fallo_red(diag)
            if registrar:
                self._registrar_sin_movil(titulo, mensaje)
            st.session_state["ntfy_ultimo_diagnostico"] = diag
            return False

    @staticmethod
    def _obtener_precio_actual(
        ticker: str,
        marco: str,
        datos_mtf: dict | None = None,
        cuadro_ind: pd.DataFrame | None = None,
    ) -> float | None:
        if isinstance(cuadro_ind, pd.DataFrame) and not cuadro_ind.empty:
            if "Ticker" in cuadro_ind.columns and "Precio" in cuadro_ind.columns:
                sub = cuadro_ind[
                    cuadro_ind["Ticker"].astype(str).str.strip().str.upper() == ticker
                ]
                if not sub.empty:
                    try:
                        val = float(sub.iloc[-1]["Precio"])
                        if pd.notna(val) and val > 0:
                            return val
                    except (TypeError, ValueError):
                        pass

        if isinstance(datos_mtf, dict):
            info_tk = datos_mtf.get(ticker)
            if isinstance(info_tk, dict):
                orden_marcos = [marco, "5m", "15m", "1h", "4h", "1D", "1W"]
                for m in orden_marcos:
                    df_m = info_tk.get(m)
                    if (
                        isinstance(df_m, pd.DataFrame)
                        and not df_m.empty
                        and "Close" in df_m.columns
                    ):
                        try:
                            val = float(df_m["Close"].dropna().iloc[-1])
                            if pd.notna(val) and val > 0:
                                return val
                        except (TypeError, ValueError, IndexError):
                            pass

        return None

    @staticmethod
    def _persistir_estado_alertas(
        aun_activas: list[dict],
        disparadas: list[dict],
        params_guardar: dict | None = None,
    ) -> None:
        st.session_state["alertas_precio_activas"] = aun_activas
        st.session_state["alertas_precio_disparadas"] = disparadas
        if not isinstance(params_guardar, dict):
            return

        try:
            from ui.state_manager import IntradayStateManager

            # Solo las alertas: no escribe ajustes de la sesión que aún no se guardaron.
            IntradayStateManager.guardar_claves(
                {"alertas_precio_activas": list(aun_activas), "alertas_precio_disparadas": list(disparadas)}
            )
        except Exception as exc:
            st.session_state["ntfy_ultimo_diagnostico"] = (
                f"Aviso al guardar estado: {exc}"
            )

    @staticmethod
    def _rango_precio_velas(ticker: str, datos_mtf: dict | None, desde, hasta) -> dict | None:
        """Máximo, mínimo y cierre de las velas 5m posteriores a `hasta` (la última ya revisada) y
        desde `desde` (inicio de la vela en que se creó la alerta). Sin ninguna de las dos, solo la
        última vela. None si no hay velas nuevas."""
        if not isinstance(datos_mtf, dict):
            return None
        df = (datos_mtf.get(ticker) or {}).get("5m")
        if not isinstance(df, pd.DataFrame) or df.empty or not {"High", "Low", "Close"} <= set(df.columns):
            return None
        sub = df
        try:
            if hasta is not None:
                sub = sub[sub.index > hasta]
            if desde is not None:
                sub = sub[sub.index >= desde]
            if hasta is None and desde is None:
                sub = sub.iloc[-1:]
        except TypeError:
            sub = df.iloc[-1:]
        sub = sub.dropna(subset=["High", "Low", "Close"])
        if sub.empty:
            return None
        return {
            "max": float(sub["High"].max()),
            "min": float(sub["Low"].min()),
            "cierre": float(sub["Close"].iloc[-1]),
            "ultima": sub.index[-1],
        }

    @staticmethod
    def _ts_ny(texto):
        """'2026-12-18 10:02 NY' (o una marca de vela) → Timestamp de NY; None si no se entiende."""
        t = str(texto or "").replace(" NY", "").strip()
        if not t:
            return None
        try:
            ts = pd.Timestamp(t)
        except (TypeError, ValueError):
            return None
        if ts.tzinfo is None:
            ts = ts.tz_localize("America/New_York")
        return ts.tz_convert("America/New_York")

    def procesar_alertas_precio(
        self,
        marco: str,
        datos_mtf: dict | None = None,
        cuadro_ind: pd.DataFrame | None = None,
        params_guardar: dict | None = None,
        solo_conciliar: bool = False,
    ) -> int:
        """Dispara las alertas de precio cumplidas. Compara el máximo/mínimo de las velas 5m desde la
        última revisión (no solo el cierre), así un toque dentro de la vela no se pierde.
        Con `solo_conciliar` (el motor es quien las envía) no dispara: solo pasa a «disparadas» las
        que el motor ya avisó, según el historial compartido en disco."""
        activas = list(st.session_state.get("alertas_precio_activas", []))
        if not activas:
            return 0

        editando_id = st.session_state.get("alerta_editando_id")
        pausadas_ids = set(st.session_state.get("alertas_pausadas_ids", []))
        disparadas = list(st.session_state.get("alertas_precio_disparadas", []))
        if solo_conciliar:
            historial_alertas = leer_historial_alertas_precio(self.ruta_historial_alertas)
        else:
            historial_alertas = self._cargar_historial_archivo(
                self.ruta_historial_alertas, "ntfy_historial_alertas_precio"
            )

        aun_activas: list[dict] = []
        hubo_cambios_estado = False
        hubo_cambios_hist = False
        enviados = 0
        ahora_ny = datetime.now(ZoneInfo("America/New_York")).strftime("%Y-%m-%d %H:%M NY")

        for alerta in activas:
            aid = str(alerta.get("id", "")).strip()
            ticker = str(alerta.get("ticker", "")).strip().upper()
            condicion = str(alerta.get("condicion", ">=")).strip()
            try:
                precio_obj = float(alerta.get("precio_objetivo", 0.0))
            except (TypeError, ValueError):
                continue

            if not ticker or precio_obj <= 0 or condicion not in (">=", "<="):
                continue

            firma_disparo = f"{aid}:{ticker}:{condicion}:{precio_obj:.4f}"
            ya_notificada_esta_firma = historial_alertas.get(aid) == firma_disparo

            if solo_conciliar:
                if ya_notificada_esta_firma:
                    info = historial_alertas.get(f"{aid}|info") or {}
                    if info.get("mensaje"):
                        # El motor la envió al móvil; aquí se muestra también en la web.
                        self._notificar_navegador(
                            titulo=str(info.get("titulo") or f"⚡ Alerta Precio · {ticker}"),
                            mensaje=str(info["mensaje"]),
                            tags="bell,dart",
                            es_alerta_precio=True,
                            tag_id=f"warren-alerta-{aid}",
                        )
                    disparadas.append(
                        {
                            **alerta,
                            "disparada_en": str(info.get("disparada_en") or ahora_ny),
                            "precio_disparo": info.get("precio_disparo"),
                        }
                    )
                    hubo_cambios_estado = True
                    enviados += 1
                else:
                    aun_activas.append(alerta)
                continue

            if (editando_id and aid == editando_id) or (aid in pausadas_ids):
                aun_activas.append(alerta)
                continue

            desde = self._ts_ny(alerta.get("creada_en"))
            if desde is not None:
                desde = desde.floor("5min")
            hasta_txt = historial_alertas.get(f"{aid}|hasta")
            hasta = self._ts_ny(hasta_txt) if hasta_txt else None
            rango = self._rango_precio_velas(ticker, datos_mtf, desde, hasta)
            if rango is not None:
                precio_actual = rango["cierre"]
                precio_toque = rango["max"] if condicion == ">=" else rango["min"]
            else:
                precio_actual = self._obtener_precio_actual(
                    ticker=ticker,
                    marco=marco,
                    datos_mtf=datos_mtf,
                    cuadro_ind=cuadro_ind,
                )
                precio_toque = precio_actual
            if precio_actual is None:
                aun_activas.append(alerta)
                continue

            cumplida = (
                (precio_toque >= precio_obj)
                if condicion == ">="
                else (precio_toque <= precio_obj)
            )
            if rango is not None and not cumplida and str(rango["ultima"]) != str(hasta_txt or ""):
                # Velas ya revisadas sin toque: la próxima vez solo se miran las nuevas.
                historial_alertas[f"{aid}|hasta"] = str(rango["ultima"])
                hubo_cambios_hist = True

            if cumplida and not ya_notificada_esta_firma:
                if self.puede_entregar_alertas:
                    linea_precio = (
                        f"Precio alcanzado: ${precio_toque:,.2f} · actual ${precio_actual:,.2f} [{marco}]"
                        if abs(precio_toque - precio_actual) > 1e-9
                        else f"Precio actual: ${precio_actual:,.2f} [{marco}]"
                    )
                    mensaje_alerta = (
                        f"🎯 PRECIO OBJETIVO ALCANZADO ({ticker})\n"
                        f"Condición: {condicion} ${precio_obj:,.2f}\n"
                        f"{linea_precio}\n"
                        f"Hora NY: {ahora_ny}"
                    )
                    titulo_alerta = f"⚡ Alerta Precio · {ticker}"
                    ntfy_ok = (
                        self._enviar_no_bloqueante(
                            mensaje=mensaje_alerta,
                            titulo=titulo_alerta,
                            prioridad="high",
                            tags="bell,dart",
                        )
                        if self.ntfy_alertas_activo
                        else False
                    )
                    nav_ok = self._notificar_navegador(
                        titulo=titulo_alerta,
                        mensaje=mensaje_alerta,
                        tags="bell,dart",
                        es_alerta_precio=True,
                        tag_id=f"warren-alerta-{aid}",
                    )
                    notifico_ok = bool(ntfy_ok or nav_ok)
                    if notifico_ok:
                        enviados += 1
                        historial_alertas[aid] = firma_disparo
                        historial_alertas[f"{aid}|info"] = {
                            "disparada_en": ahora_ny,
                            "precio_disparo": round(float(precio_toque), 4),
                            "titulo": titulo_alerta,
                            "mensaje": mensaje_alerta,
                        }
                        hubo_cambios_hist = True
                        disparadas.append(
                            {
                                **alerta,
                                "disparada_en": ahora_ny,
                                "precio_disparo": round(float(precio_toque), 4),
                            }
                        )
                        hubo_cambios_estado = True
                    else:
                        aun_activas.append(alerta)
                else:
                    st.session_state["ntfy_ultimo_diagnostico"] = (
                        "Sin tema configurado ni alertas en navegador: alerta no enviada"
                    )
                    aun_activas.append(alerta)
            else:
                aun_activas.append(alerta)

        if hubo_cambios_hist and not solo_conciliar:
            st.session_state["ntfy_historial_alertas_precio"] = historial_alertas
            self._guardar_historial_archivo(self.ruta_historial_alertas, historial_alertas)

        if hubo_cambios_estado:
            self._persistir_estado_alertas(
                aun_activas=aun_activas,
                disparadas=disparadas,
                params_guardar=params_guardar,
            )

        return enviados

    def procesar_cuadro(
        self,
        cuadro_est,
        marco: str,
        datos_mtf: dict | None = None,
        estado_key: str = "ntfy_ultimo_veredicto",
        firma_eval: str | None = None,
        mercado_abierto: bool = False,
        marcos_vigilados: list[str] | None = None,
    ) -> int:
        # Para el resumen de señales vigentes: si hay que enviarlo y qué señales se avisaron ahora.
        self.ajustes_cambiados = False
        self.resumen_apertura = False
        self.senales_nuevas = []
        # Señales que dejaron de estar vigentes en este ciclo: por el mercado o por un cambio de ajustes.
        self.senales_terminadas = []
        self.ya_no_vigentes = []
        # Vigentes que dejaron de avisarse porque cambiaste a quién o qué se avisa: (ticker, veredicto).
        self.fuera_de_alcance = []
        if not self.puede_entregar_senales or cuadro_est is None or cuadro_est.empty:
            return 0

        historial = self._cargar_historial(estado_key)
        enviados = 0
        marco_retomado, hubo_cambios = _marco_retomado(historial, marco, time.time(), marcos_vigilados)
        # Estado propio de este marco. Lo guardado antes con una sola clave se toma como de este marco.
        k_pausadas = _clave_de_marco(_CLAVE_SENALES_PAUSADAS, marco)
        k_pendiente = _clave_de_marco(_CLAVE_RESUMEN_PENDIENTE, marco)
        k_apertura = _clave_de_marco(_CLAVE_APERTURA, marco)
        k_avisadas = _clave_de_marco(_CLAVE_AVISADAS, marco)
        k_firma = _clave_de_marco(_CLAVE_FIRMA_AVISADAS, marco)
        k_desde = _clave_de_marco(_CLAVE_DESDE, marco)
        desde_prev = historial.get(k_desde) if isinstance(historial.get(k_desde), dict) else {}
        desde = copy.deepcopy(desde_prev)
        if historial.pop(_CLAVE_SENALES_PAUSADAS, None):
            historial[k_pausadas] = True
            hubo_cambios = True
        legado_pend = historial.get(_CLAVE_RESUMEN_PENDIENTE)
        if isinstance(legado_pend, dict) and legado_pend.get("marco") == marco:
            historial.pop(_CLAVE_RESUMEN_PENDIENTE, None)
            historial.setdefault(k_pendiente, legado_pend)
            hubo_cambios = True
        if k_apertura not in historial and historial.get(_CLAVE_APERTURA) is not None:
            historial[k_apertura] = historial[_CLAVE_APERTURA]
            hubo_cambios = True
        if k_avisadas not in historial and isinstance(historial.get(_CLAVE_AVISADAS), dict):
            historial[k_avisadas] = {
                k: v for k, v in historial[_CLAVE_AVISADAS].items() if str(k).startswith(f"{marco}:")
            }
            hubo_cambios = True
        if marco_retomado:
            # Al volver a un marco que no se vigilaba: lo vigente llega en el resumen, sin avisos sueltos.
            self.ajustes_cambiados = True
        if not self.alertar_senales:
            if not historial.get(k_pausadas):
                historial[k_pausadas] = True
                hubo_cambios = True
        elif historial.pop(k_pausadas, None):
            # Se volvió a encender «Alertar señales»: lo que apareció mientras estaba apagado va en el resumen.
            self.ajustes_cambiados = True
            hubo_cambios = True
        pendiente = historial.get(k_pendiente)
        if isinstance(pendiente, dict) and pendiente.get("marco") == marco:
            self.ajustes_cambiados = self.ajustes_cambiados or bool(pendiente.get("ajustes"))
            self.resumen_apertura = bool(pendiente.get("apertura"))
            self.senales_terminadas = [tuple(x) for x in pendiente.get("terminadas") or []]
            self.ya_no_vigentes = list(pendiente.get("ya_no") or [])
            self.fuera_de_alcance = [tuple(x) for x in pendiente.get("fuera") or []]
        # ¿Cambiaste a quién o qué se avisa (tipo de señal, alcance, activos)? La primera vez no cuenta.
        k_alcance = _clave_de_marco(_CLAVE_ALCANCE_SENALES, marco)
        alcance_ahora = self._alcance_senales()
        alcance_prev = historial.get(k_alcance)
        alcance_cambiado = False
        if alcance_prev != alcance_ahora:
            alcance_cambiado = isinstance(alcance_prev, dict) and self.alertar_senales and not marco_retomado
            historial[k_alcance] = alcance_ahora
            hubo_cambios = True
        if alcance_cambiado:
            # Lo vigente con el nuevo alcance llega en el resumen.
            self.ajustes_cambiados = True
        if mercado_abierto:
            hoy_ny = datetime.now(ZoneInfo("America/New_York")).strftime("%Y-%m-%d")
            if historial.get(k_apertura) != hoy_ny:
                # Primera evaluación del día con el mercado abierto: resumen de lo que sigue vigente.
                self.resumen_apertura = historial.get(k_apertura) is not None
                historial[k_apertura] = hoy_ny
                hubo_cambios = True
        avisadas = historial.get(k_avisadas)
        avisadas = dict(avisadas) if isinstance(avisadas, dict) else {}
        cambio_ajustes = False
        if firma_eval is not None and historial.get(k_firma) != firma_eval:
            # La primera vez (sin ajustes previos guardados) no cuenta como cambio.
            cambio_ajustes = historial.get(k_firma) is not None
            self.ajustes_cambiados = self.ajustes_cambiados or cambio_ajustes
            # Cambiaste la confluencia, los pesos o los filtros: una señal que vuelve por ese cambio
            # es una decisión tuya y se avisa aunque ya se hubiera avisado en esta vela.
            if avisadas:
                avisadas = {}
                historial[k_avisadas] = avisadas
            historial[k_firma] = firma_eval
            hubo_cambios = True

        # Cerca del límite diario de ntfy, en el motor (envío directo) las señales nuevas de un ciclo se
        # juntan en un mensaje si son varias. Lo normal, y en la interfaz siempre, es una por una.
        agrupar = not self.modo_async and self.ntfy_senales_activo and _cerca_limite_ntfy()
        nuevas_ciclo: list[dict] = []

        def _marcar_avisada(c: dict) -> None:
            historial[c["clave"]] = {"veredicto": c["veredicto"], "ultima_vela": c["vela"], "habilitado_notificar": False}
            self.senales_nuevas.append(c["ticker"])
            if c["vela"]:
                # Se guarda junto con el resto del historial (en segundo plano lo guarda el envío).
                avisadas[c["clave"]] = f"{c['veredicto']}|{c['vela']}"
                historial[k_avisadas] = avisadas

        def _enviar_nueva(c: dict) -> bool:
            """Aviso individual de una señal nueva. Devuelve si hay que guardar el historial."""
            nonlocal enviados
            texto = _con_vela(
                f"{c['veredicto']} en {c['ticker']} ({marco})\n"
                f"Confluencia: {c['confluencia']} | RVOL: {c['rvol']}",
                marco,
                c["vela"],
            )
            nuevo_val_hist = {"veredicto": c["veredicto"], "ultima_vela": c["vela"], "habilitado_notificar": False}
            entregado_s, persistir_s = self._despachar_evento_canal(
                ruta_hist=self.ruta_historial,
                historial=historial,
                clave_hist=c["clave"],
                valor_hist=nuevo_val_hist,
                # Con la dirección: un paso directo COMPRA → VENTA también se muestra en la web.
                firma_dedup=f"BLOQUEADO_HASTA_NEUTRAL:{c['veredicto']}",
                mensaje=texto,
                titulo=f"🆕 Warren Strategy · {c['ticker']}",
                tags="chart_with_downwards_trend" if c["veredicto"] == "VENTA" else "rocket",
            )
            if not entregado_s:
                return False
            enviados += 1
            _marcar_avisada(c)
            return bool(persistir_s)

        for _, fila in cuadro_est.iterrows():
            ticker = str(fila.get("Ticker", "")).strip().upper()
            veredicto = str(fila.get("Veredicto", "")).strip().upper()
            if not ticker:
                continue

            clave_estado = f"{marco}:{ticker}"
            vela_actual = ""
            if isinstance(datos_mtf, dict):
                df_m = datos_mtf.get(ticker, {}).get(marco)
                if isinstance(df_m, pd.DataFrame) and not df_m.empty:
                    vela_actual = str(df_m.index[-1])
            # Cuándo entró en su veredicto actual (para el resumen de señales vigentes).
            if _es_estado_neutro_senal(veredicto):
                desde.pop(ticker, None)
            else:
                reg_d = desde.get(ticker)
                if not isinstance(reg_d, dict) or reg_d.get("veredicto") != veredicto:
                    previo_d = historial.get(clave_estado)
                    previo_ver = str(previo_d.get("veredicto", "") if isinstance(previo_d, dict) else previo_d or "")
                    # Se vio el cambio si ya se seguía este activo en otro estado (y no se retoma el marco).
                    conocido = not marco_retomado and (
                        isinstance(reg_d, dict) or (bool(previo_ver) and previo_ver.strip().upper() != veredicto)
                    )
                    desde[ticker] = {"veredicto": veredicto, "vela": vela_actual, "conocido": conocido}
            if marco_retomado:
                # Lo guardado de este marco es de otro momento: el estado actual pasa a ser el punto de
                # partida, sin avisos (ni quiebres falsos por comparar con un veredicto viejo).
                historial[clave_estado] = {
                    "veredicto": veredicto,
                    "ultima_vela": vela_actual,
                    "habilitado_notificar": _es_estado_neutro_senal(veredicto),
                }
                hubo_cambios = True
                continue
            if alcance_cambiado and not _es_estado_neutro_senal(veredicto):
                direccion_v = "COMPRA" if veredicto.startswith("COMPRA") else "VENTA"
                antes_si = self._alcance_permite(alcance_prev, ticker, direccion_v)
                ahora_si = self._permitido_por_alcance(ticker) and self._senal_permitida(ticker, direccion_v)
                if antes_si and not ahora_si:
                    if ticker not in [t for t, _ in self.fuera_de_alcance]:
                        self.fuera_de_alcance.append((ticker, veredicto))
                elif ahora_si and not antes_si:
                    # Entra con el nuevo alcance ya vigente: va en el resumen, no como señal nueva luego.
                    historial[clave_estado] = {
                        "veredicto": veredicto,
                        "ultima_vela": vela_actual,
                        "habilitado_notificar": False,
                    }
                    hubo_cambios = True
                    continue
            registro_previo = historial.get(clave_estado, {})
            if isinstance(registro_previo, str):
                registro_previo = {"veredicto": registro_previo, "ultima_vela": ""}

            previo_veredicto = str(registro_previo.get("veredicto", "")).strip().upper()
            previa_vela = str(registro_previo.get("ultima_vela", "")).strip()
            if "habilitado_notificar" in registro_previo:
                habilitado_notificar = bool(registro_previo.get("habilitado_notificar"))
            else:
                habilitado_notificar = _es_estado_neutro_senal(previo_veredicto)
            es_neutro_actual = _es_estado_neutro_senal(veredicto)
            if es_neutro_actual:
                _limpiar_bloqueo_browser_clave(clave_estado)
            direccion_previa = (
                "COMPRA" if previo_veredicto.startswith("COMPRA") else "VENTA" if previo_veredicto.startswith("VENTA") else ""
            )
            if veredicto in ("COMPRA", "VENTA") and direccion_previa and direccion_previa != veredicto:
                # Cambio directo de dirección (COMPRA → VENTA o al revés): es una señal nueva.
                habilitado_notificar = True

            en_alcance_senales = self._permitido_por_alcance(ticker)
            en_alcance_desac = self.alertar_desaceleracion and self._permitido_para_aviso("desac", ticker)
            if (
                direccion_previa
                and es_neutro_actual
                and en_alcance_senales
                and self.alertar_senales
                and self._senal_permitida(ticker, direccion_previa)
            ):
                # Dejó de estar vigente: va en el resumen (por tus ajustes o por el mercado).
                if cambio_ajustes:
                    if ticker not in self.ya_no_vigentes:
                        self.ya_no_vigentes.append(ticker)
                elif ticker not in [t for t, _, _ in self.senales_terminadas]:
                    self.senales_terminadas.append((ticker, previo_veredicto, veredicto or "NEUTRAL"))
            if cambio_ajustes:
                # El cambio viene de tus ajustes, no del mercado: sin desaceleraciones ni quiebres.
                en_alcance_desac = False
            # Una señal nueva solo mira los activos de las señales; el resto, también los de desaceleración.
            if not en_alcance_senales and (not en_alcance_desac or veredicto in ("COMPRA", "VENTA")):
                nuevo_hab_alc = True if es_neutro_actual else habilitado_notificar
                if (
                    previo_veredicto != veredicto
                    or nuevo_hab_alc != habilitado_notificar
                    or (vela_actual and vela_actual != previa_vela)
                ):
                    historial[clave_estado] = {
                        "veredicto": veredicto,
                        "ultima_vela": vela_actual,
                        "habilitado_notificar": nuevo_hab_alc,
                    }
                    hubo_cambios = True
                continue

            misma_vela_misma_senal = (
                veredicto
                in ("COMPRA", "VENTA", "COMPRA DESACELERANDO", "VENTA DESACELERANDO")
                and veredicto == previo_veredicto
                and bool(vela_actual)
                and vela_actual == previa_vela
            )

            def _formatear_metricas_fila(row) -> tuple[str, str, str]:
                conf_raw = row.get("Score_Total", row.get("Confluencia", "-"))
                try:
                    conf_txt = (
                        f"{float(conf_raw):+.2f}" if pd.notna(conf_raw) else "-"
                    )
                except (TypeError, ValueError):
                    conf_txt = str(conf_raw)

                rvol_raw_v = row.get("RVOL", "-")
                try:
                    rvol_txt_v = (
                        f"{float(rvol_raw_v):.2f}x"
                        if pd.notna(rvol_raw_v)
                        else "-"
                    )
                except (TypeError, ValueError):
                    rvol_txt_v = str(rvol_raw_v)

                impulso_v = str(row.get("Impulso", "") or "").strip()
                if not impulso_v or impulso_v == "-":
                    motivos_v = str(row.get("Motivos_Desac", "") or "").strip()
                    impulso_v = motivos_v or "-"
                return conf_txt, rvol_txt_v, impulso_v

            es_desaceleracion = (
                en_alcance_desac
                and not misma_vela_misma_senal
                and (
                    (
                        veredicto == "COMPRA DESACELERANDO"
                        and previo_veredicto == "COMPRA"
                    )
                    or (
                        veredicto == "VENTA DESACELERANDO"
                        and previo_veredicto == "VENTA"
                    )
                )
            )
            es_quiebre_brusco = (
                en_alcance_desac
                and previo_veredicto in ("COMPRA", "VENTA")
                and veredicto
                not in (
                    "COMPRA",
                    "VENTA",
                    "COMPRA DESACELERANDO",
                    "VENTA DESACELERANDO",
                )
            )

            # Una señal se avisa una vez por vela: si en la misma vela el veredicto va y viene
            # (p. ej. Yahoo corrige datos tras el cierre), no se repite. Al retomar un marco, sí.
            ya_avisada_en_vela = bool(
                vela_actual
                and not marco_retomado
                and avisadas.get(clave_estado) == f"{veredicto}|{vela_actual}"
            )
            if ya_avisada_en_vela and veredicto in ("COMPRA", "VENTA") and habilitado_notificar:
                historial[clave_estado] = {
                    "veredicto": veredicto,
                    "ultima_vela": vela_actual,
                    "habilitado_notificar": False,
                }
                hubo_cambios = True
                continue

            if (
                veredicto in ("COMPRA", "VENTA")
                and habilitado_notificar
                and not misma_vela_misma_senal
            ):
                if not self.alertar_senales:
                    # Cuenta como vista: al volver a activar la casilla solo avisan las señales nuevas.
                    historial[clave_estado] = {
                        "veredicto": veredicto,
                        "ultima_vela": vela_actual,
                        "habilitado_notificar": False,
                    }
                    hubo_cambios = True
                    continue
                if not self._senal_permitida(ticker, veredicto):
                    historial[clave_estado] = {
                        "veredicto": veredicto,
                        "ultima_vela": vela_actual,
                        "habilitado_notificar": habilitado_notificar,
                    }
                    hubo_cambios = True
                    continue

                confluencia_txt, rvol_txt, _ = _formatear_metricas_fila(fila)
                candidata = {
                    "ticker": ticker,
                    "veredicto": veredicto,
                    "clave": clave_estado,
                    "vela": vela_actual,
                    "confluencia": confluencia_txt,
                    "rvol": rvol_txt,
                    "orden": _orden_importancia(fila),
                }
                if agrupar:
                    # Se envían al final del ciclo, juntas si son varias.
                    nuevas_ciclo.append(candidata)
                    continue
                if _enviar_nueva(candidata):
                    hubo_cambios = True
            elif es_desaceleracion:
                dir_base = "COMPRA" if veredicto.startswith("COMPRA") else "VENTA"
                if not self._tipo_permitido_para_aviso("desac", dir_base):
                    historial[clave_estado] = {
                        "veredicto": veredicto,
                        "ultima_vela": vela_actual,
                        "habilitado_notificar": False,
                    }
                    hubo_cambios = True
                    continue

                confluencia_txt, _, impulso_txt = _formatear_metricas_fila(fila)
                texto = _con_vela(
                    f"⚠️ {veredicto} en {ticker} ({marco})\n"
                    f"Confluencia: {confluencia_txt} | Impulso: {impulso_txt}\n"
                    f"Revisar salida / ajustar SL",
                    marco,
                    vela_actual,
                )
                nuevo_val_hist = {
                    "veredicto": veredicto,
                    "ultima_vela": vela_actual,
                    "habilitado_notificar": False,
                }
                tags_des = (
                    "warning,chart_with_downwards_trend"
                    if dir_base == "COMPRA"
                    else "warning,chart_with_upwards_trend"
                )
                entregado_d, persistir_d = self._despachar_evento_canal(
                    ruta_hist=self.ruta_historial,
                    historial=historial,
                    clave_hist=clave_estado,
                    valor_hist=nuevo_val_hist,
                    firma_dedup=f"{veredicto}:{vela_actual}",
                    mensaje=texto,
                    titulo=f"⚠️ Desaceleración · {ticker}",
                    tags=tags_des,
                )
                if entregado_d:
                    enviados += 1
                    historial[clave_estado] = nuevo_val_hist
                    if persistir_d:
                        hubo_cambios = True
            elif es_quiebre_brusco:
                if not self._tipo_permitido_para_aviso("desac", previo_veredicto):
                    historial[clave_estado] = {
                        "veredicto": veredicto,
                        "ultima_vela": vela_actual,
                        "habilitado_notificar": True,
                    }
                    hubo_cambios = True
                    continue

                confluencia_txt, rvol_txt, _ = _formatear_metricas_fila(fila)
                texto = _con_vela(
                    f"🚨 QUIEBRE {previo_veredicto} → {veredicto} en {ticker} ({marco})\n"
                    f"Confluencia: {confluencia_txt} | RVOL: {rvol_txt}\n"
                    f"Cambio brusco sin desaceleración previa — revisar salida inmediata",
                    marco,
                    vela_actual,
                )
                nuevo_val_hist = {
                    "veredicto": veredicto,
                    "ultima_vela": vela_actual,
                    "habilitado_notificar": True,
                }
                entregado_q, persistir_q = self._despachar_evento_canal(
                    ruta_hist=self.ruta_historial,
                    historial=historial,
                    clave_hist=clave_estado,
                    valor_hist=nuevo_val_hist,
                    firma_dedup=f"QUIEBRE:{veredicto}:{vela_actual}",
                    mensaje=texto,
                    titulo=f"🚨 Quiebre de Tendencia · {ticker}",
                    prioridad="high",
                    tags="rotating_light",
                )
                if entregado_q:
                    enviados += 1
                    historial[clave_estado] = nuevo_val_hist
                    if persistir_q:
                        hubo_cambios = True
            else:
                nuevo_hab_def = True if es_neutro_actual else habilitado_notificar
                if (
                    previo_veredicto != veredicto
                    or nuevo_hab_def != habilitado_notificar
                    or (vela_actual and vela_actual != previa_vela)
                ):
                    historial[clave_estado] = {
                        "veredicto": veredicto,
                        "ultima_vela": vela_actual,
                        "habilitado_notificar": nuevo_hab_def,
                    }
                    hubo_cambios = True

        if nuevas_ciclo:
            if len(nuevas_ciclo) < _MIN_AGRUPAR:
                for c in nuevas_ciclo:
                    if _enviar_nueva(c):
                        hubo_cambios = True
            else:
                for c in self._enviar_nuevas_agrupadas(nuevas_ciclo, marco):
                    enviados += 1
                    _marcar_avisada(c)
                    hubo_cambios = True

        self.desde_senales = desde
        if desde != desde_prev:
            historial[k_desde] = desde
            hubo_cambios = True
        # Si toca resumen, queda pendiente junto con este estado: si la página se recarga antes de
        # enviarlo, sale en la siguiente evaluación. `enviar_resumen_si_toca` lo borra al enviarlo.
        if self.ajustes_cambiados or self.resumen_apertura or self.senales_terminadas or self.ya_no_vigentes:
            pend_ahora = {
                "marco": marco,
                "ajustes": bool(self.ajustes_cambiados),
                "apertura": bool(self.resumen_apertura) and not self.ajustes_cambiados,
                "terminadas": [list(x) for x in self.senales_terminadas],
                "ya_no": list(self.ya_no_vigentes),
                "fuera": [list(x) for x in self.fuera_de_alcance],
            }
            if historial.get(k_pendiente) != pend_ahora:
                historial[k_pendiente] = pend_ahora
                hubo_cambios = True
        if self.modo_async:
            self._sincronizar_diagnostico_sesion()
        if hubo_cambios:
            st.session_state[estado_key] = historial
            self._guardar_historial(historial)

        return enviados

    def _enviar_nuevas_agrupadas(self, nuevas: list[dict], marco: str) -> list[dict]:
        """Cerca del límite de ntfy: varias señales nuevas en un solo mensaje al móvil, las más fuertes
        arriba (|confluencia|, luego RVOL). Si no caben en un mensaje se parten en varios, sin cortar
        ninguna. Solo se agrupa el móvil: en el historial (y por tanto en la web) cada señal queda como su
        aviso individual. Devuelve las que llegaron; las de un mensaje que falló se reintentan."""
        ordenadas = sorted(nuevas, key=lambda c: c["orden"])
        lineas = [f"{c['ticker']} {c['veredicto']} · {c['confluencia']} | RVOL {c['rvol']}" for c in ordenadas]
        partes: list[list[int]] = [[]]
        tam = 0
        for i, linea in enumerate(lineas):
            n = len(linea.encode("utf-8")) + 1
            if partes[-1] and tam + n > _MAX_BYTES_MENSAJE:
                partes.append([])
                tam = 0
            partes[-1].append(i)
            tam += n
        entregadas: list[dict] = []
        total = len(ordenadas)
        for num, idxs in enumerate(partes, start=1):
            titulo = f"🆕 Señales nuevas en {marco}: {total}" + (f" ({num}/{len(partes)})" if len(partes) > 1 else "")
            ok = self.enviar(
                mensaje="\n".join(lineas[i] for i in idxs), titulo=titulo, tags="rocket", registrar=False
            )
            for i in idxs:
                c = ordenadas[i]
                titulo_ind = f"🆕 Warren Strategy · {c['ticker']}"
                texto_ind = _con_vela(
                    f"{c['veredicto']} en {c['ticker']} ({marco})\n"
                    f"Confluencia: {c['confluencia']} | RVOL: {c['rvol']}",
                    marco,
                    c["vela"],
                )
                if ok:
                    self._registrar_en_historial(titulo_ind, texto_ind, "movil")
                    entregadas.append(c)
                else:
                    self._registrar_sin_movil(titulo_ind, texto_ind)
        return entregadas

    def _velas_desde(df, ts) -> int | None:
        """Velas de `df` transcurridas desde `ts` (0 = `ts` es la última vela)."""
        if not isinstance(df, pd.DataFrame) or df.empty or not isinstance(df.index, pd.DatetimeIndex):
            return None
        try:
            ts_cmp = pd.Timestamp(ts)
        except (TypeError, ValueError):
            return None
        idx = df.index
        if idx.tz is not None and ts_cmp.tzinfo is None:
            ts_cmp = ts_cmp.tz_localize(idx.tz)
        elif idx.tz is None and ts_cmp.tzinfo is not None:
            ts_cmp = ts_cmp.tz_localize(None)
        pos = int(idx.searchsorted(ts_cmp, side="left"))
        if pos >= len(idx):
            return None
        return len(idx) - 1 - pos

    # Velas sin ver la divergencia tras las que una nueva aparición cuenta como otro aviso.
    _AVISO_DIV_VELAS_CONTINUIDAD = 3

    def procesar_avisos_pestana3(
        self,
        cuadro_est,
        marco: str,
        datos_mtf: dict | None = None,
        estado_key: str = "ntfy_avisos_pestana3",
    ) -> int:
        """Envía como notificación (app móvil y/o navegador) el aviso 🔀 de posible divergencia de la
        pestaña 4 (solo 5m), según su casilla del menú 🔔 Notificaciones. Uno por episodio y activo;
        respeta los activos y el tipo elegidos para este aviso (giro ↑ cuenta como COMPRA; giro ↓ como VENTA)."""
        if not self.aviso_divergencia:
            return 0
        if not self.puede_entregar_senales or cuadro_est is None or getattr(cuadro_est, "empty", True):
            return 0
        if "Ticker" not in cuadro_est.columns:
            return 0

        import re

        import config

        historial = self._cargar_historial_archivo(self.ruta_historial_avisos, estado_key)
        enviados = 0
        hubo_cambios = False
        marco = str(marco)
        marcos_div = tuple(getattr(config, "DIVERGENCIA_MARCOS_VISIBLES", ("5m",)))
        re_div = re.compile(r"Giro\s*([↑↓])(?:\s*en\s*\$([\d,]+(?:\.\d+)?))?")

        def _df(tk: str):
            if not isinstance(datos_mtf, dict):
                return None
            return (datos_mtf.get(tk) or {}).get(marco)

        def _txt(v) -> str:
            t = str(v if v is not None else "").strip()
            return "" if t.lower() in ("nan", "none") else t

        def _enviar(clave: str, valor, titulo: str, mensaje: str, tags: str, prioridad="default") -> bool:
            entregado, _ = self._despachar_evento_canal(
                ruta_hist=self.ruta_historial_avisos,
                historial=historial,
                clave_hist=clave,
                valor_hist=valor,
                firma_dedup=f"{clave}:{valor}",
                mensaje=mensaje,
                titulo=titulo,
                prioridad=prioridad,
                tags=tags,
            )
            if entregado:
                historial[clave] = valor
            return bool(entregado)

        for _, fila in cuadro_est.iterrows():
            tk = str(fila.get("Ticker", "")).strip().upper()
            if not tk or not self._permitido_para_aviso("diverg", tk):
                continue
            df_tk = _df(tk)
            if not isinstance(df_tk, pd.DataFrame) or df_tk.empty:
                continue
            ts_ultima = pd.Timestamp(df_tk.index[-1])
            ts_ultima_txt = ts_ultima.strftime("%Y-%m-%d %H:%M")

            # 🔀 Posible divergencia (solo en los marcos donde se muestra, 5m)
            if self.aviso_divergencia and marco in marcos_div:
                m = re_div.search(_txt(fila.get("Divergencia", "")))
                if m:
                    direccion = m.group(1)
                    dir_base = "COMPRA" if direccion == "↑" else "VENTA"
                    clave = f"D|{tk}|{marco}|{direccion}"
                    previo = historial.get(clave)
                    ultimo_previo = previo.get("ultimo") if isinstance(previo, dict) else None
                    va_prev = self._velas_desde(df_tk, ultimo_previo) if ultimo_previo else None
                    mismo_episodio = (
                        ultimo_previo is not None
                        and (va_prev is None or va_prev <= self._AVISO_DIV_VELAS_CONTINUIDAD)
                    )
                    if mismo_episodio:
                        # Sigue el mismo episodio: solo se actualiza la última vela vista.
                        if ultimo_previo != ts_ultima_txt:
                            historial[clave] = {"ultimo": ts_ultima_txt}
                            hubo_cambios = True
                    elif self._tipo_permitido_para_aviso("diverg", dir_base):
                        nivel_txt = f" en ${m.group(2)}" if m.group(2) else ""
                        m_niv = re.search(r"\(nivel ([^)]*)\)", _txt(fila.get("Divergencia", "")))
                        if m_niv:
                            nivel_txt += f" (nivel {m_niv.group(1)})"
                        sentido = "al alza" if direccion == "↑" else "a la baja"
                        if _enviar(
                            clave,
                            {"ultimo": ts_ultima_txt},
                            f"🔀 Posible divergencia · {tk}",
                            _con_vela(
                                f"🔀 {tk} ({marco}) · Posible divergencia: giro {direccion} {sentido}{nivel_txt}",
                                marco,
                                ts_ultima,
                            ),
                            "twisted_rightwards_arrows",
                        ):
                            enviados += 1
                            hubo_cambios = True


        if self.modo_async:
            self._sincronizar_diagnostico_sesion()
        if hubo_cambios:
            # Se poda lo viejo para que el archivo no crezca sin límite.
            if len(historial) > 1500:
                for k in list(historial.keys())[: len(historial) - 1000]:
                    historial.pop(k, None)
            st.session_state[estado_key] = historial
            self._guardar_historial_archivo(self.ruta_historial_avisos, historial)
        return enviados

    def procesar_movimientos_fuertes(
        self,
        datos_mtf: dict | None,
        params: dict | None,
        estado_key: str = "ntfy_movimientos_fuertes",
        ahora=None,
    ) -> int:
        """Avisa (app móvil y/o navegador) de subidas y caídas fuertes según su casilla del menú
        🔔 Notificaciones. Tiene sus propios activos: no usa el alcance ni el tipo de señal."""
        from ui import movimientos_fuertes as mf

        cfg = mf.normalizar_config(params)
        marcos = cfg["ntfy_mov_marcos"]
        if not cfg["ntfy_mov_activo"] or not marcos:
            return 0
        if not self.puede_entregar_senales or not isinstance(datos_mtf, dict):
            return 0

        if cfg["ntfy_mov_alcance"] == "Solo favoritos":
            activos = self.favoritos
        elif cfg["ntfy_mov_alcance"] == "Activos específicos":
            activos = set(cfg["ntfy_mov_tickers"])
        else:
            activos = {str(t).strip().upper() for t in ((params or {}).get("tickers") or [])}
        signos = {"Solo subidas": (1,), "Solo caídas": (-1,)}.get(cfg["ntfy_mov_direccion"], (1, -1))
        umbrales = cfg["ntfy_mov_pct"]

        def _medir(tk: str, lista) -> dict | None:
            info = datos_mtf.get(tk) or {}
            return mf.medir_movimientos(info.get("5m"), info.get("1D"), lista)

        med_spy = _medir("SPY", ["1D"])
        dia_spy = ((med_spy or {}).get("cambios") or {}).get("1D")

        historial = self._cargar_historial_archivo(self.ruta_historial_movimientos, estado_key)
        enviados = 0
        hubo_cambios = False
        for tk in datos_mtf:
            if tk not in activos:
                continue
            med = _medir(tk, list(dict.fromkeys([*marcos, "1D"])))
            if med is None or not mf.es_reciente(med["ts"], ahora):
                continue
            precio, ts, cambios = med["precio"], med["ts"], med["cambios"]
            ts_txt = pd.Timestamp(ts).strftime("%Y-%m-%d %H:%M")
            for signo in signos:
                cumplen = [
                    m for m in marcos
                    if m in cambios and signo * cambios[m]["pct"] >= umbrales[m] - 1e-9
                ]
                if not cumplen:
                    continue
                # Cada grupo (5m–1h, 4h, 1D, 1W) lleva su propia cuenta; si coinciden sale una sola notificación.
                grupos: dict[str, list[str]] = {}
                for m in cumplen:
                    grupos.setdefault(f"{mf.GRUPO_MARCO[m]}|{tk}|{signo}", []).append(m)
                nuevos = [
                    k for k, ms in grupos.items()
                    if mf.corresponde_avisar(
                        historial.get(k),
                        grupo=k[0],
                        precio=precio,
                        ts=ts,
                        signo=signo,
                        pct_min=min(umbrales[m] for m in ms),
                    )
                ]
                if nuevos:
                    principal = max((m for k in nuevos for m in grupos[k]), key=lambda m: abs(cambios[m]["pct"]))
                    c = cambios[principal]
                    icono, verbo = ("📈", "sube") if signo > 0 else ("📉", "cae")
                    if principal == "1D":
                        en_marco = "en el día"
                    elif principal == "1W":
                        en_marco = "en la semana"
                    else:
                        # Con el marco delante: así el historial sabe en qué marco se midió.
                        en_marco = f"en {principal} (desde el cierre anterior)" if c["desde_cierre"] else f"en {principal}"
                    linea = f"${c['ref']:,.2f} → ${precio:,.2f}"
                    if c["veces"] is not None:
                        linea += f" · {c['veces']:.1f}× su movimiento habitual"
                    lineas = [linea]
                    otros = [m for m in cumplen if m != principal]
                    nombres = {"1D": "Día", "1W": "Semana"}
                    if principal != "1D" and "1D" in cambios and "1D" not in otros:
                        otros.append("1D")
                    detalle = [f"{nombres.get(m, m)}: {cambios[m]['pct']:+.1f}%" for m in otros]
                    if dia_spy and tk != "SPY":
                        detalle.append(f"SPY en el día: {dia_spy['pct']:+.1f}%")
                    if detalle:
                        lineas.append(" · ".join(detalle))
                    lineas.append(f"Vela 5m: {ts_txt} NY")
                    valor = {"precio": precio, "ultima_vela": ts_txt}
                    entregado, _ = self._despachar_evento_canal(
                        ruta_hist=self.ruta_historial_movimientos,
                        historial=historial,
                        clave_hist=nuevos[0],
                        valor_hist=valor,
                        firma_dedup=f"{nuevos[0]}:{ts_txt}:{precio}",
                        mensaje="\n".join(lineas),
                        titulo=f"{icono} {tk} {verbo} {abs(c['pct']):.1f}% {en_marco}",
                        prioridad="high",
                        tags="chart_with_upwards_trend" if signo > 0 else "chart_with_downwards_trend",
                    )
                    if not entregado:
                        continue
                    enviados += 1
                    for k in nuevos:
                        historial[k] = dict(valor)
                        if k[0] in "IH":
                            # Se dio la vuelta: un nuevo movimiento contrario vuelve a avisar.
                            historial.pop(f"{k[0]}|{tk}|{-signo}", None)
                    hubo_cambios = True
                for k in grupos:
                    previo = historial.get(k)
                    if k not in nuevos and isinstance(previo, dict) and previo.get("ultima_vela") != ts_txt:
                        # Sigue el mismo movimiento: se actualiza la última vela, no el precio avisado.
                        historial[k] = {**previo, "ultima_vela": ts_txt}
                        hubo_cambios = True

        if self.modo_async:
            self._sincronizar_diagnostico_sesion()
        if hubo_cambios:
            st.session_state[estado_key] = historial
            self._guardar_historial_archivo(self.ruta_historial_movimientos, historial)
        return enviados

    def emitir_senales_vigentes_browser(
        self,
        cuadro_est,
        marco: str,
        datos_mtf: dict | None = None,
    ) -> int:
        """
        Cuando el usuario recién activa las notificaciones del navegador, emite una tarjeta
        por cada activo que ya tenga una señal vigente permitida por su alcance y tipo.
        """
        if not self.browser_senales or cuadro_est is None or cuadro_est.empty:
            return 0

        emitidos = 0
        for _, fila in cuadro_est.iterrows():
            ticker = str(fila.get("Ticker", "")).strip().upper()
            veredicto = str(fila.get("Veredicto", "")).strip().upper()
            if not ticker:
                continue
            es_accionable = (
                self.alertar_senales
                and veredicto in ("COMPRA", "VENTA")
                and self._permitido_por_alcance(ticker)
            )
            es_desac = (
                self.alertar_desaceleracion
                and veredicto in ("COMPRA DESACELERANDO", "VENTA DESACELERANDO")
                and self._permitido_para_aviso("desac", ticker)
            )
            if not (es_accionable or es_desac):
                continue
            dir_base = "COMPRA" if veredicto.startswith("COMPRA") else "VENTA"
            tipo_ok = (
                self._tipo_permitido_para_aviso("desac", dir_base)
                if es_desac
                else self._senal_permitida(ticker, dir_base)
            )
            if not tipo_ok:
                continue

            vela_actual = ""
            if isinstance(datos_mtf, dict):
                df_m = datos_mtf.get(ticker, {}).get(marco)
                if isinstance(df_m, pd.DataFrame) and not df_m.empty:
                    vela_actual = str(df_m.index[-1])

            conf_raw = fila.get("Score_Total", fila.get("Confluencia", "-"))
            try:
                conf_txt = f"{float(conf_raw):+.2f}" if pd.notna(conf_raw) else "-"
            except (TypeError, ValueError):
                conf_txt = str(conf_raw)
            rvol_raw = fila.get("RVOL", "-")
            try:
                rvol_txt = f"{float(rvol_raw):.2f}x" if pd.notna(rvol_raw) else "-"
            except (TypeError, ValueError):
                rvol_txt = str(rvol_raw)

            texto = _con_vela(
                f"{veredicto} en {ticker} ({marco})\nConfluencia: {conf_txt} | RVOL: {rvol_txt}", marco, vela_actual
            )
            tags_sig = (
                "warning"
                if es_desac
                else ("chart_with_downwards_trend" if dir_base == "VENTA" else "rocket")
            )
            clave_estado = f"{marco}:{ticker}"
            enviado_b = self._notificar_navegador(
                titulo=f"Warren Strategy · {ticker}",
                mensaje=texto,
                tags=tags_sig,
                es_alerta_precio=False,
                tag_id=f"warren-{clave_estado}",
                firma_dedup=f"BLOQUEADO_HASTA_NEUTRAL:{dir_base}",
            )
            if enviado_b:
                emitidos += 1
                hist_vig = self._cargar_historial("ntfy_ultimo_veredicto")
                hist_vig[clave_estado] = {
                    "veredicto": veredicto,
                    "ultima_vela": vela_actual,
                    "habilitado_notificar": False,
                }
                st.session_state["ntfy_ultimo_veredicto"] = hist_vig
                self._guardar_historial(hist_vig)
        return emitidos

    def procesar_posiciones_abiertas(
        self,
        evaluaciones_abiertas: list[dict] | None,
        marco: str = "5m",
        estado_key: str = "ntfy_posiciones_enviadas",
    ) -> int:
        """Envía alertas prioritarias de SL, TP, +1R y desaceleración para posiciones abiertas sin duplicados."""
        if (
            not self.puede_entregar_senales
            or not self.alertar_posiciones
            or not evaluaciones_abiertas
        ):
            return 0

        historial = self._cargar_historial_archivo(
            self.ruta_historial_posiciones, estado_key
        )
        enviados = 0
        hubo_cambios = False

        for ev in evaluaciones_abiertas:
            if not isinstance(ev, dict):
                continue
            if bool(ev.get("ficticia", False)):
                continue
            pid = str(ev.get("id", "")).strip()
            tk = str(ev.get("ticker", "")).strip().upper()
            dir_txt = str(ev.get("direccion", "LONG")).strip().upper()
            if not pid or not tk or not self._permitido_para_aviso("pos", tk):
                continue

            p_act = ev.get("precio_actual")
            p_act_txt = f"${float(p_act):,.2f}" if p_act is not None else "-"
            crit = str(ev.get("evento_critico", "OK"))

            eventos_enviar: list[tuple[str, str, str, str, str, str]] = []
            if crit == "SL_Y_TP_MISMA_VELA":
                fp = f"AMBOS:{ev.get('sl')}:{ev.get('tp')}:{ev.get('sl_tocado_ts')}"
                eventos_enviar.append(
                    (
                        f"{pid}|SL_TP",
                        fp,
                        f"🚨 Posición {tk} ({dir_txt}) · SL y TP tocados",
                        (
                            f"⚠️ {tk} ({dir_txt}) cruzó SL (${ev.get('sl')}) y TP (${ev.get('tp')}) "
                            f"en la vela {ev.get('sl_tocado_etq')}\n"
                            f"Precio actual: {p_act_txt} · Revisa tu ejecución en el bróker"
                        ),
                        "high",
                        "rotating_light",
                    )
                )
            elif crit == "SL_TOCADO":
                fp = f"SL:{ev.get('sl')}:{ev.get('sl_tocado_ts')}"
                reb = " (rebotó después)" if ev.get("reboto_tras_sl") else ""
                sl_v = ev.get("sl_extremo_vela")
                sl_g = ev.get("sl_extremo")
                if sl_v is not None and sl_g is not None and abs(float(sl_v) - float(sl_g)) >= 0.005:
                    ext_txt = f"Vela: ${float(sl_v):,.2f} · Extremo posterior: ${float(sl_g):,.2f}"
                else:
                    ext_val = sl_v if sl_v is not None else (sl_g or 0.0)
                    ext_txt = f"Extremo vela: ${float(ext_val):,.2f}"
                eventos_enviar.append(
                    (
                        f"{pid}|SL",
                        fp,
                        f"🚨 SL tocado · {tk} ({dir_txt})",
                        (
                            f"🚨 {tk} ({dir_txt}) cruzó tu SL (${float(ev.get('sl') or 0):,.2f}) "
                            f"en vela {ev.get('sl_tocado_etq')}\n"
                            f"{ext_txt} | Actual: {p_act_txt}{reb}"
                        ),
                        "high",
                        "rotating_light,octagonal_sign",
                    )
                )
            elif crit == "TP_TOCADO":
                fp = f"TP:{ev.get('tp')}:{ev.get('tp_tocado_ts')}"
                ret = " (retrocedió después)" if ev.get("retrocedio_tras_tp") else ""
                tp_v = ev.get("tp_extremo_vela")
                tp_g = ev.get("tp_extremo")
                if tp_v is not None and tp_g is not None and abs(float(tp_v) - float(tp_g)) >= 0.005:
                    ext_txt = f"Vela: ${float(tp_v):,.2f} · Extremo posterior: ${float(tp_g):,.2f}"
                else:
                    ext_val = tp_v if tp_v is not None else (tp_g or 0.0)
                    ext_txt = f"Extremo vela: ${float(ext_val):,.2f}"
                eventos_enviar.append(
                    (
                        f"{pid}|TP",
                        fp,
                        f"🎯 TP alcanzado · {tk} ({dir_txt})",
                        (
                            f"🎯 {tk} ({dir_txt}) alcanzó tu TP (${float(ev.get('tp') or 0):,.2f}) "
                            f"en vela {ev.get('tp_tocado_etq')}\n"
                            f"{ext_txt} | Actual: {p_act_txt}{ret}"
                        ),
                        "high",
                        "dart,moneybag",
                    )
                )
            elif crit == "CONDICION_CIERRE":
                motivos_c = list(ev.get("condicion_motivos") or [])
                detalle_c = " · ".join(motivos_c) if motivos_c else str(ev.get("condicion_resumen", "Condición"))
                marco_c = ev.get("condicion_marco") or ev.get("marco", marco)
                fp = f"COND:{marco_c}:{ev.get('ultima_vela_ts')}:{detalle_c}"
                eventos_enviar.append(
                    (
                        f"{pid}|COND",
                        fp,
                        f"⚡ Condición de salida · {tk} ({dir_txt})",
                        (
                            f"⚡ {tk} ({dir_txt}) cumplió tu condición de salida en {marco_c} "
                            f"({ev.get('condicion_logica', 'O')}): {detalle_c}\n"
                            f"Precio actual: {p_act_txt} · Confirma cierre o mantén abierta en 6️⃣ Posiciones y Diario"
                        ),
                        "high",
                        "zap,rotating_light",
                    )
                )

            if ev.get("listo_breakeven"):
                r_txt = f"{float(ev.get('r_actual') or 0):+.2f}R"
                eventos_enviar.append(
                    (
                        f"{pid}|1R",
                        "1R_REACHED",
                        f"🛡️ +1R alcanzado · {tk} ({dir_txt})",
                        (
                            f"🛡️ Tu posición en {tk} ({dir_txt}) alcanzó +1R (actual {r_txt}, {p_act_txt}).\n"
                            f"Considera mover SL a Breakeven (${float(ev.get('precio_entrada') or 0):,.2f})."
                        ),
                        "default",
                        "shield",
                    )
                )

            if ev.get("desacelerando_en_mi_dir"):
                dia_vela = str(ev.get("ultima_vela_ts") or "")[:13]
                eventos_enviar.append(
                    (
                        f"{pid}|DESAC",
                        f"DESAC:{marco}:{dia_vela}",
                        f"⚠️ Posición desacelerando · {tk} ({dir_txt})",
                        _con_vela(
                            f"⚠️ {tk} ({dir_txt}) entró en {ev.get('veredicto_motor')} ({marco})\n"
                            f"Actual: {p_act_txt} | Impulso: {ev.get('impulso_motor', '-')} · Revisar salida/SL",
                            marco,
                            ev.get("ultima_vela_ts"),
                        ),
                        "default",
                        "warning",
                    )
                )

            for clave_ev, fp_ev, titulo_ev, msg_ev, prio_ev, tags_ev in eventos_enviar:
                if historial.get(clave_ev) == fp_ev:
                    continue
                entregado_p, persistir_p = self._despachar_evento_canal(
                    ruta_hist=self.ruta_historial_posiciones,
                    historial=historial,
                    clave_hist=clave_ev,
                    valor_hist=fp_ev,
                    firma_dedup=fp_ev,
                    mensaje=msg_ev,
                    titulo=titulo_ev,
                    prioridad=prio_ev,
                    tags=tags_ev,
                )
                if entregado_p:
                    enviados += 1
                    if persistir_p:
                        historial[clave_ev] = fp_ev
                        hubo_cambios = True

        if self.modo_async:
            self._sincronizar_diagnostico_sesion()
        if hubo_cambios:
            st.session_state[estado_key] = historial
            self._guardar_historial_archivo(self.ruta_historial_posiciones, historial)

        return enviados

    def procesar_cierres_automaticos_posiciones(
        self,
        cierres_auto: list[dict] | None,
        *,
        estado_key: str = "ntfy_historial_posiciones",
    ) -> int:
        """Envía alertas ntfy deduplicadas cuando una posición se cierra automáticamente por condición."""
        if not self.puede_entregar_senales or not self.alertar_posiciones or not cierres_auto:
            return 0
        historial = self._cargar_historial_archivo(
            self.ruta_historial_posiciones, estado_key
        )
        enviados = 0
        hubo_cambios = False
        for c in cierres_auto:
            if not isinstance(c, dict):
                continue
            pid = str(c.get("id", "")).strip()
            tk = str(c.get("ticker", "")).strip().upper()
            dir_txt = str(c.get("direccion", "LONG")).strip().upper()
            if not pid or not tk or not self._permitido_para_aviso("pos", tk):
                continue
            clave = f"{pid}|AUTO_COND"
            fp = f"AUTO:{c.get('salida_ts')}:{c.get('precio_salida')}"
            if historial.get(clave) == fp:
                continue
            px_sal = float(c.get("precio_salida") or 0.0)
            pnl_u = float(c.get("pnl_usd_realizado") or 0.0)
            r_v = c.get("r_realizado")
            r_txt = f" ({float(r_v):+.2f}R)" if r_v is not None else ""
            detalle = str(c.get("condicion_detalle") or c.get("nota") or "Condición motor Warren")
            msg_auto_c = (
                f"⚡ {tk} ({dir_txt}) cerrada automáticamente a ${px_sal:,.2f}\n"
                f"Motivo: {detalle}\n"
                f"PnL: {pnl_u:+,.2f} USD{r_txt}"
            )
            tit_auto_c = f"⚡ Cierre automático · {tk} ({dir_txt})"
            ntfy_auto_ok = (
                self._enviar_no_bloqueante(
                    mensaje=msg_auto_c,
                    titulo=tit_auto_c,
                    prioridad="high",
                    tags="zap,white_check_mark",
                )
                if self.ntfy_senales_activo
                else False
            )
            nav_auto_ok = self._notificar_navegador(
                titulo=tit_auto_c,
                mensaje=msg_auto_c,
                tags="zap,white_check_mark",
                es_alerta_precio=False,
                tag_id=f"warren-{clave}",
            )
            if ntfy_auto_ok or nav_auto_ok:
                historial[clave] = fp
                enviados += 1
                hubo_cambios = True
        if hubo_cambios:
            st.session_state[estado_key] = historial
            self._guardar_historial_archivo(self.ruta_historial_posiciones, historial)
        return enviados