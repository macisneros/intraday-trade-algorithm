"""Transporte HTTP síncrono/asíncrono, circuit breaker y locks de red para ntfy.

Este módulo NO importa streamlit.
"""
from __future__ import annotations

import base64
from pathlib import Path
import threading
import time
import requests

from nucleo import cuentas, historial_notificaciones


_NTFY_RED_LOCK = threading.Lock()
_NTFY_COOLDOWN_HASTA: dict[str, float] = {}
_NTFY_ULTIMO_DIAG: dict[str, str] = {}
_NTFY_ENVIOS_EN_CURSO: set[tuple[str, str, str]] = set()
_NTFY_COOLDOWN_SEG = 60.0
_NTFY_TIMEOUT = (2.0, 4.0)


def reiniciar_estado_red() -> None:
    """Limpia cooldowns y tokens en curso (útil en pruebas unitarias)."""
    with _NTFY_RED_LOCK:
        _NTFY_COOLDOWN_HASTA.clear()
        _NTFY_ULTIMO_DIAG.clear()
        _NTFY_ENVIOS_EN_CURSO.clear()


def _codificar_header_ntfy(valor: str) -> str:
    """Codifica títulos con emojis/Unicode en RFC 2047 UTF-8 para evitar UnicodeEncodeError en latin-1."""
    texto = str(valor or "")
    try:
        texto.encode("latin-1")
        return texto
    except UnicodeEncodeError:
        b64 = base64.b64encode(texto.encode("utf-8")).decode("ascii")
        return f"=?utf-8?B?{b64}?="


class NtfyTransporteMixin:
    def _obtener_post_fn(self):
        return requests.post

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
                self._sesion()["ntfy_ultimo_diagnostico"] = diag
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
        if getattr(self.enviar, "__func__", None) is not NtfyTransporteMixin.enviar:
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
            "Title": _codificar_header_ntfy(cuentas.titulo_movil(titulo)),
            "Priority": prioridad,
        }
        if tags:
            headers["Tags"] = _codificar_header_ntfy(tags)
        payload = mensaje.encode("utf-8")

        def _worker():
            try:
                if self._segundos_cooldown_restantes() > 0.0:
                    return
                resp = self._obtener_post_fn()(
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
        headers = {"Title": _codificar_header_ntfy(cuentas.titulo_movil(titulo)), "Priority": prioridad}
        if tags:
            headers["Tags"] = _codificar_header_ntfy(tags)
        payload = mensaje.encode("utf-8")

        def _worker():
            try:
                resp = self._obtener_post_fn()(url, data=payload, headers=headers, timeout=_NTFY_TIMEOUT)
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
            self._sesion()["ntfy_ultimo_diagnostico"] = "Mensaje vacío"
            return False

        if not self.esta_configurado:
            self._sesion()["ntfy_ultimo_diagnostico"] = (
                "Sin tema configurado (revisa ntfy_tema o NTFY_TOPIC)"
            )
            return False

        if not ignorar_cooldown:
            rest = self._segundos_cooldown_restantes()
            if rest > 0.0:
                self._sesion()["ntfy_ultimo_diagnostico"] = (
                    f"ntfy temporalmente inaccesible (reintento en {int(rest) + 1}s)"
                )
                if registrar:
                    self._registrar_sin_movil(titulo, mensaje)
                return False

        url = f"{self.base_url}/{self.tema}"
        headers = {
            "Title": _codificar_header_ntfy(cuentas.titulo_movil(titulo)),
            "Priority": prioridad,
        }
        if tags:
            headers["Tags"] = _codificar_header_ntfy(tags)
        try:
            resp = self._obtener_post_fn()(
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
            self._sesion()["ntfy_ultimo_diagnostico"] = diag
            return ok
        except Exception as exc:
            diag = f"Error red ntfy: {exc}"
            self._registrar_fallo_red(diag)
            if registrar:
                self._registrar_sin_movil(titulo, mensaje)
            self._sesion()["ntfy_ultimo_diagnostico"] = diag
            return False

