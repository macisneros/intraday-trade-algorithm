"""Procesamiento de alertas de precio, divergencia, movimientos fuertes y posiciones.

Este módulo NO importa streamlit.
"""
from __future__ import annotations

from datetime import datetime
import json
import time
from zoneinfo import ZoneInfo
import pandas as pd

from nucleo import movimientos_fuertes, pares
from nucleo.ntfy_estado import leer_historial_alertas_precio
from nucleo.ntfy_formato import _con_vela, texto_vela


def _nivel(precio, ticker: str) -> str:
    """El nivel tal como está guardado; en criptos y divisas, con sus decimales."""
    return pares.texto(precio, ticker) if precio is not None and pares.clase(ticker) else f"${precio}"


class NtfyEventosMixin:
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

    def _persistir_estado_alertas(
        self,
        aun_activas: list[dict],
        disparadas: list[dict],
        params_guardar: dict | None = None,
    ) -> None:
        ss = self._sesion()
        ss["alertas_precio_activas"] = aun_activas
        ss["alertas_precio_disparadas"] = disparadas
        if not isinstance(params_guardar, dict):
            return

        try:
            from nucleo.config_persistencia import guardar_claves

            # Solo las alertas: no escribe ajustes de la sesión que aún no se guardaron.
            guardar_claves(
                {"alertas_precio_activas": list(aun_activas), "alertas_precio_disparadas": list(disparadas)},
                session_state=ss,
            )
        except Exception as exc:
            ss["ntfy_ultimo_diagnostico"] = (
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
        activas = list(self._sesion().get("alertas_precio_activas", []))
        if not activas:
            return 0

        editando_id = self._sesion().get("alerta_editando_id")
        pausadas_ids = set(self._sesion().get("alertas_pausadas_ids", []))
        disparadas = list(self._sesion().get("alertas_precio_disparadas", []))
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
                        f"Precio alcanzado: {pares.texto(precio_toque, ticker)} · actual {pares.texto(precio_actual, ticker)} [{marco}]"
                        if abs(precio_toque - precio_actual) > 1e-12
                        else f"Precio actual: {pares.texto(precio_actual, ticker)} [{marco}]"
                    )
                    mensaje_alerta = (
                        f"🎯 PRECIO OBJETIVO ALCANZADO ({ticker})\n"
                        f"Condición: {condicion} {pares.texto(precio_obj, ticker)}\n"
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
                            "precio_disparo": pares.exacto(precio_toque, ticker),
                            "titulo": titulo_alerta,
                            "mensaje": mensaje_alerta,
                        }
                        hubo_cambios_hist = True
                        disparadas.append(
                            {
                                **alerta,
                                "disparada_en": ahora_ny,
                                "precio_disparo": pares.exacto(precio_toque, ticker),
                            }
                        )
                        hubo_cambios_estado = True
                    else:
                        aun_activas.append(alerta)
                else:
                    self._sesion()["ntfy_ultimo_diagnostico"] = (
                        "Sin tema configurado ni alertas en navegador: alerta no enviada"
                    )
                    aun_activas.append(alerta)
            else:
                aun_activas.append(alerta)

        if hubo_cambios_hist and not solo_conciliar:
            self._sesion()["ntfy_historial_alertas_precio"] = historial_alertas
            self._guardar_historial_archivo(self.ruta_historial_alertas, historial_alertas)

        if hubo_cambios_estado:
            self._persistir_estado_alertas(
                aun_activas=aun_activas,
                disparadas=disparadas,
                params_guardar=params_guardar,
            )

        return enviados

    @staticmethod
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
            self._sesion()[estado_key] = historial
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
        from nucleo import alcance_sector, movimientos_fuertes as mf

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
        elif cfg["ntfy_mov_alcance"] == alcance_sector.POR_SECTOR:
            activos = set(alcance_sector.filtrar((params or {}).get("tickers"), cfg["ntfy_mov_sectores"]))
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
        # Solo los marcos cuyos ajustes de movimiento cambiaron vuelven a avisar en esta vela,
        # sin resetear ni volver a disparar los demás marcos del mismo grupo (p. ej. cambiar 5m no reevalúa 15m).
        marcos_cambiados: set[str] = set()
        for m in marcos:
            k_firma_m = f"__firma_mov__{m}"
            firma_m = json.dumps(
                {
                    "pct": umbrales[m],
                    "dir": cfg["ntfy_mov_direccion"],
                    "alc": cfg["ntfy_mov_alcance"],
                    "tks": sorted(cfg["ntfy_mov_tickers"]),
                    # Solo con ese alcance: en los demás la firma guardada sigue valiendo.
                    **({"sec": sorted(cfg["ntfy_mov_sectores"])} if cfg["ntfy_mov_alcance"] == alcance_sector.POR_SECTOR else {}),
                },
                sort_keys=True,
            )
            prev_firma_m = historial.get(k_firma_m)
            if prev_firma_m != firma_m:
                if prev_firma_m is not None:
                    marcos_cambiados.add(m)
                historial[k_firma_m] = firma_m
                hubo_cambios = True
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
                nuevos_por_grupo: dict[str, list[str]] = {}
                for k, ms in grupos.items():
                    ms_cambiados = [m for m in ms if m in marcos_cambiados]
                    if ms_cambiados:
                        nuevos_por_grupo[k] = ms_cambiados
                    elif mf.corresponde_avisar(
                        historial.get(k),
                        grupo=k[0],
                        precio=precio,
                        ts=ts,
                        signo=signo,
                        pct_min=min(umbrales[m] for m in ms),
                    ):
                        nuevos_por_grupo[k] = ms
                nuevos = list(nuevos_por_grupo.keys())
                if nuevos:
                    principal = max(
                        (m for ms in nuevos_por_grupo.values() for m in ms),
                        key=lambda m: abs(cambios[m]["pct"]),
                    )
                    c = cambios[principal]
                    icono, verbo = ("📈", "sube") if signo > 0 else ("📉", "cae")
                    if principal == "1D":
                        en_marco = "en el día"
                    elif principal == "1W":
                        en_marco = "en la semana"
                    else:
                        # Con el marco delante: así el historial sabe en qué marco se midió.
                        en_marco = f"en {principal} (desde el cierre anterior)" if c["desde_cierre"] else f"en {principal}"
                    linea = f"{pares.texto(c['ref'], tk)} → {pares.texto(precio, tk)}"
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
            self._sesion()[estado_key] = historial
            self._guardar_historial_archivo(self.ruta_historial_movimientos, historial)
        return enviados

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
            p_act_txt = pares.texto(p_act, tk) if p_act is not None else "-"
            crit = str(ev.get("evento_critico", "OK"))

            # Veredicto y condición de salida son del marco de la posición, no del que está a la vista.
            marco_c = str(ev.get("condicion_marco") or ev.get("marco") or marco)
            vela_c = str(ev.get("vela_motor_ts") or ev.get("ultima_vela_ts") or "")

            # ⚡ La condición de salida se avisa una vez y no se repite mientras se siga cumpliendo; vuelve a avisar si
            # deja de cumplirse («|fin») y reaparece en otra vela, o si cambias las reglas.
            clave_cond, base_cond = f"{pid}|COND", f"COND:{marco_c}:{ev.get('condicion_resumen')}|"
            previo_cond = str(historial.get(clave_cond) or "")
            avisar_cond = True
            if previo_cond.startswith(base_cond):
                if not previo_cond.endswith("|fin"):
                    avisar_cond = False
                elif crit == "CONDICION_CIERRE" and previo_cond == f"{base_cond}{vela_c}|fin":
                    avisar_cond = False
                    historial[clave_cond] = f"{base_cond}{vela_c}"
                    hubo_cambios = True
            if (
                previo_cond
                and not previo_cond.endswith("|fin")
                and not ev.get("condicion_cumplida_bruta")
                and crit != "CONDICION_CIERRE"
                and str(ev.get("veredicto_motor") or "-") != "-"
            ):
                historial[clave_cond] = f"{base_cond}{vela_c}|fin"
                hubo_cambios = True

            eventos_enviar: list[tuple[str, str, str, str, str, str]] = []
            if crit == "SL_Y_TP_MISMA_VELA":
                fp = f"AMBOS:{ev.get('sl')}:{ev.get('tp')}:{ev.get('sl_tocado_ts')}"
                eventos_enviar.append(
                    (
                        f"{pid}|SL_TP",
                        fp,
                        f"🚨 Posición {tk} ({dir_txt}) · SL y TP tocados",
                        (
                            f"⚠️ {tk} ({dir_txt}) cruzó SL ({_nivel(ev.get('sl'), tk)}) y TP ({_nivel(ev.get('tp'), tk)}) "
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
                if sl_v is not None and sl_g is not None and abs(float(sl_v) - float(sl_g)) >= pares.tolerancia(sl_v, tk, 0.005):
                    ext_txt = f"Vela: {pares.texto(sl_v, tk)} · Extremo posterior: {pares.texto(sl_g, tk)}"
                else:
                    ext_val = sl_v if sl_v is not None else (sl_g or 0.0)
                    ext_txt = f"Extremo vela: {pares.texto(ext_val, tk)}"
                eventos_enviar.append(
                    (
                        f"{pid}|SL",
                        fp,
                        f"🚨 SL tocado · {tk} ({dir_txt})",
                        (
                            f"🚨 {tk} ({dir_txt}) cruzó tu SL ({pares.texto(ev.get('sl') or 0, tk)}) "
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
                if tp_v is not None and tp_g is not None and abs(float(tp_v) - float(tp_g)) >= pares.tolerancia(tp_v, tk, 0.005):
                    ext_txt = f"Vela: {pares.texto(tp_v, tk)} · Extremo posterior: {pares.texto(tp_g, tk)}"
                else:
                    ext_val = tp_v if tp_v is not None else (tp_g or 0.0)
                    ext_txt = f"Extremo vela: {pares.texto(ext_val, tk)}"
                eventos_enviar.append(
                    (
                        f"{pid}|TP",
                        fp,
                        f"🎯 TP alcanzado · {tk} ({dir_txt})",
                        (
                            f"🎯 {tk} ({dir_txt}) alcanzó tu TP ({pares.texto(ev.get('tp') or 0, tk)}) "
                            f"en vela {ev.get('tp_tocado_etq')}\n"
                            f"{ext_txt} | Actual: {p_act_txt}{ret}"
                        ),
                        "high",
                        "dart,moneybag",
                    )
                )
            elif crit == "CONDICION_CIERRE" and avisar_cond:
                motivos_c = list(ev.get("condicion_motivos") or [])
                detalle_c = " · ".join(motivos_c) if motivos_c else str(ev.get("condicion_resumen", "Condición"))
                fp = f"{base_cond}{vela_c}"
                eventos_enviar.append(
                    (
                        f"{pid}|COND",
                        fp,
                        f"⚡ Condición de salida · {tk} ({dir_txt})",
                        (
                            f"⚡ {tk} ({dir_txt}) cumplió tu condición de salida en {marco_c} "
                            f"({ev.get('condicion_logica', 'O')}): {detalle_c}\n"
                            f"Precio actual: {p_act_txt} · Confirma cierre o mantén abierta en Posiciones y Diario"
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
                            + (
                                str(ev.get("aviso_salida_escalonada"))
                                if ev.get("aviso_salida_escalonada")
                                else f"Considera mover SL a Breakeven ({pares.texto(ev.get('precio_entrada') or 0, tk)})."
                            )
                        ),
                        "default",
                        "shield",
                    )
                )

            if ev.get("desacelerando_en_mi_dir"):
                eventos_enviar.append(
                    (
                        f"{pid}|DESAC",
                        f"DESAC:{marco_c}:{vela_c[:13]}",
                        f"⚠️ Posición desacelerando · {tk} ({dir_txt})",
                        _con_vela(
                            f"⚠️ {tk} ({dir_txt}) entró en {ev.get('veredicto_motor')} ({marco_c})\n"
                            f"Actual: {p_act_txt} | Impulso: {ev.get('impulso_motor', '-')} · Revisar salida/SL",
                            marco_c,
                            vela_c or None,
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
            self._sesion()[estado_key] = historial
            self._guardar_historial_archivo(self.ruta_historial_posiciones, historial)

        return enviados

    def procesar_partes_portafolio(self, avisos: list[dict] | None) -> int:
        """🪜 «Toca otra parte» de los portafolios guardados (`nucleo/aviso_partes.py`): cada uno una sola vez por
        `firma` (la compra desde la que se mide), por los mismos canales que los avisos de posiciones."""
        if not self.puede_entregar_senales or not avisos:
            return 0
        ruta = self.ruta_historial_posiciones.with_name(".ntfy_partes_portafolio_historial.json")
        historial = self._cargar_historial_archivo(ruta, "ntfy_partes_portafolio")
        enviados = 0
        hubo_cambios = False
        for a in avisos:
            clave, firma = str(a.get("clave") or ""), str(a.get("firma") or "")
            if not clave or historial.get(clave) == firma:
                continue
            entregado, persistir = self._despachar_evento_canal(
                ruta_hist=ruta,
                historial=historial,
                clave_hist=clave,
                valor_hist=firma,
                firma_dedup=f"PARTE:{clave}:{firma}",
                mensaje=str(a.get("mensaje") or ""),
                titulo=str(a.get("titulo") or "🪜 Toca otra parte"),
                prioridad="default",
                tags="ladder,moneybag",
            )
            if entregado:
                enviados += 1
                if persistir:
                    historial[clave] = firma
                    hubo_cambios = True
        if self.modo_async:
            self._sincronizar_diagnostico_sesion()
        if hubo_cambios:
            self._sesion()["ntfy_partes_portafolio"] = historial
            self._guardar_historial_archivo(ruta, historial)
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
                f"⚡ {tk} ({dir_txt}) cerrada automáticamente a {pares.texto(px_sal, tk)}\n"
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
            self._sesion()[estado_key] = historial
            self._guardar_historial_archivo(self.ruta_historial_posiciones, historial)
        return enviados
