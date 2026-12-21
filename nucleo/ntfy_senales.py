"""Procesamiento de señales del Cuadro, desaceleración, quiebre brusco y resúmenes de vigentes.

Este módulo NO importa streamlit.
"""
from __future__ import annotations

import copy
from datetime import datetime
import time
from zoneinfo import ZoneInfo
import pandas as pd

from nucleo.ntfy_estado import (
    _CLAVE_ALCANCE_SENALES,
    _CLAVE_APERTURA,
    _CLAVE_AVISADAS,
    _CLAVE_DESDE,
    _CLAVE_FIRMA_AVISADAS,
    _CLAVE_RESUMEN_PENDIENTE,
    _CLAVE_SENALES_PAUSADAS,
    _clave_de_marco,
    _marco_retomado,
)
from nucleo.ntfy_formato import (
    _MAX_BYTES_MENSAJE,
    _MIN_AGRUPAR,
    _cerca_limite_ntfy,
    _con_vela,
    _es_estado_neutro_senal,
    _orden_importancia,
    _recortar_resumen_movil,
    texto_desde,
    texto_vela,
)


class NtfySenalesMixin:
    def enviar_resumen_si_toca(self, cuadro_est, marco: str, estado_key: str = "ntfy_ultimo_veredicto") -> bool:
        """Tras `procesar_cuadro`: envía el resumen de señales vigentes si cambiaron los ajustes, se volvió
        al marco, se reactivaron las señales, es la apertura o alguna señal dejó de estar vigente. Si ntfy
        falla, queda pendiente y se reintenta en el siguiente ciclo."""
        if not getattr(self, "alertar_resumen", True):
            return False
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
            self._sesion()[estado_key] = historial
            self._guardar_historial(historial)
        return bool(ok)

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
        """Un solo mensaje con las señales que ya estaban vigentes (COMPRA/VENTA, también desacelerando)
        del alcance de las señales —excluyendo las nuevas que ya llegaron aparte marcadas con 🆕— y las
        que dejaron de estarlo."""
        if not self.alertar_senales or not getattr(self, "alertar_resumen", True) or not self.puede_entregar_senales or cuadro_est is None:
            return None
        nuevas_set = {str(t).strip().upper() for t in (nuevas or ()) if str(t).strip()}
        filas = []
        for _, fila in cuadro_est.iterrows():
            ticker = str(fila.get("Ticker", "")).strip().upper()
            veredicto = str(fila.get("Veredicto", "")).strip().upper()
            if not ticker or ticker in nuevas_set or _es_estado_neutro_senal(veredicto):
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
        terminadas = [tuple(x) for x in terminadas or ()]
        ya_no_lista = [str(t) for t in ya_no_vigentes or ()]
        fuera_de_alcance = [tuple(x) for x in fuera_de_alcance or ()]
        if not filas and not terminadas and not ya_no_lista and not fuera_de_alcance and nuevas_set:
            # Todas las señales vigentes ya llegaron aparte como 🆕 y no hay bajas ni salidas de alcance.
            return None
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
            if nuevas_set:
                lineas_senales = ["Sin otras señales vigentes aparte de las nuevas."]
            else:
                lineas_senales = ["Ninguna señal vigente con estos ajustes." if por_ajustes else "Ninguna señal vigente."]
        # Grupos de activos tras las señales: en la web, un encabezado («… (N):») y un activo por línea, sin
        # recortar; al móvil, en una sola línea separada por comas (recortada si es muy larga).
        grupos = [
            ("Terminadas en esta vela", [f"{t} ({p} → {a})" for t, p, a in terminadas]),
            ("Ya no vigentes con estos ajustes", ya_no_lista),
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
                self._limpiar_bloqueo_browser_clave(clave_estado)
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
        if not getattr(self, "alertar_resumen", True):
            if historial.pop(k_pendiente, None) is not None:
                hubo_cambios = True
        elif self.ajustes_cambiados or self.resumen_apertura or self.senales_terminadas or self.ya_no_vigentes:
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
            self._sesion()[estado_key] = historial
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

