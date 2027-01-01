"""🗓️ Calendario macro automático: descarga las fechas importantes y las escribe en la tabla de 🌐 Contexto Macro.

Una vez al día (hora NY), en un hilo y solo en la app real (`iniciar`, desde la API), se consultan:
- **NYSE** (nyse.com): festivos y cierres tempranos.
- **Reserva Federal** (federalreserve.gov): días de decisión de tasas (14:00 NY del último día de cada reunión)
  y las actas de cada una, que publica tres semanas después de decidir, también a las 14:00.
- **Yahoo Finance** (calendario económico de EE. UU.): inflación, empleo, PIB, ventas, ISM, confianza y petróleo.
Se guardan en `<carpeta del motor>/calendario_macro.json`; si una fuente falla se sigue con lo último que dio y se
reintenta a los 30 minutos.

En la tabla (`eventos_macro`) entran los de los próximos 45 días, con los activos a los que afectan (todo el mercado
o los de tu Radar del sector). Las filas siguen siendo tuyas:
- si editas una, no se vuelve a tocar; si la quitas, no vuelve a aparecer salvo que la recuperes
  (`calendario_macro_tabla.json`);
- si no la tocas, se corrige sola cuando cambia la fecha o tu Radar;
- las que ya pasaron se retiran; las que escribiste tú (sin `auto_id`) no se tocan nunca.

Solo se reescribe la fila `eventos_macro` de `user_config.csv` (y de la foto del motor, sin contarlo como un cambio de
ajustes: no provoca resúmenes ni avisos).
"""
from __future__ import annotations

import csv
import html
import io
import json
import os
import re
import threading
import time
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from escritura_atomica import escribir_texto_atomico
from nucleo import eventos_macro as em
from nucleo import motor_estado, sesion_bolsa
from nucleo.contexto_macro import MAX_TEXTO_ACTIVOS

_TZ_NY = "America/New_York"
_URL_NYSE = "https://www.nyse.com/markets/hours-calendars"
_URL_FED = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"
_NAVEGADOR = {"User-Agent": "Mozilla/5.0 (compatible; calendar-reader/1.0)"}
_ARCHIVO_TABLA = "calendario_macro_tabla.json"
_ESPERA_REINTENTO_S = 30 * 60
# La página de la Fed solo dice cuándo salieron las actas cuando ya se han publicado.
_DIAS_ACTAS = 21
_SEG_REVISION = 30
HORIZONTE_DIAS = 45

_MESES = {
    m: i
    for i, m in enumerate(
        ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november",
         "december"),
        start=1,
    )
}
_DIAS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_RE_MES = "|".join(_MESES)

_FESTIVOS_ES = (
    ("new year", "Año Nuevo"),
    ("martin luther king", "Día de Martin Luther King"),
    ("washington", "Día de los Presidentes"),
    ("good friday", "Viernes Santo"),
    ("memorial", "Memorial Day"),
    ("juneteenth", "Juneteenth"),
    ("independence", "Día de la Independencia"),
    ("labor", "Día del Trabajo"),
    ("thanksgiving", "Acción de Gracias"),
    ("christmas", "Navidad"),
)

_CONSUMO = ("Consumo discrecional", "Consumo básico")
_PETROLEO_ETF = {"DBC", "USO", "BNO", "UCO", "SCO", "XLE", "XOP", "OIH", "USOIL", "UKOIL", "GASOLINA", "GASOLEO"}
# tipo: (nombre en la tabla, impacto, sectores afectados o None = todo el mercado, sectores más sensibles)
TIPOS: dict[str, tuple[str, str, tuple[str, ...] | None, tuple[str, ...]]] = {
    "fed": ("Decisión de tasas de la Fed", "ALTO", None, ("Finanzas", "Tecnología", "Inmobiliario")),
    "actas": ("Actas de la Fed", "MEDIO", None, ("Finanzas", "Tecnología", "Inmobiliario")),
    "ipc": ("Inflación (IPC)", "ALTO", None, ("Tecnología", "Finanzas", "Consumo discrecional")),
    "empleo": ("Empleo (nóminas y paro)", "ALTO", None, ("Finanzas", "Industria", "Consumo discrecional")),
    "pce": ("Inflación PCE", "ALTO", None, ("Tecnología", "Finanzas", "Consumo discrecional")),
    "pib": ("PIB", "MEDIO", None, ("Finanzas", "Industria", "Consumo discrecional")),
    "ipp": ("Inflación mayorista (IPP)", "MEDIO", None, ("Industria", "Materiales", "Consumo básico")),
    "ism_serv": ("ISM de servicios", "MEDIO", None, ("Finanzas", "Consumo discrecional")),
    "ism_manuf": ("ISM manufacturero", "MEDIO", None, ("Industria", "Materiales", "Tecnología")),
    "ventas": ("Ventas minoristas", "MEDIO", _CONSUMO, ()),
    "confianza": ("Confianza del consumidor", "BAJO", _CONSUMO, ()),
    "petroleo": ("Inventarios de petróleo", "BAJO", ("Energía",), ()),
    "festivo": ("Bolsa cerrada", "BAJO", None, ()),
    "cierre": ("La bolsa cierra antes", "BAJO", None, ()),
}
_YAHOO = (
    ("fed", re.compile(r"^FOMC Decision", re.I)),
    ("ipc", re.compile(r"^(Core )?CPI (MM|YY)", re.I)),
    ("empleo", re.compile(r"^(Non-?Farm Payrolls|Unemployment Rate)", re.I)),
    ("pce", re.compile(r"^(Core )?PCE Price Index", re.I)),
    ("pib", re.compile(r"^GDP\b(?!.*(Cons|Deflator|Sales|Now))", re.I)),
    ("ipp", re.compile(r"^PPI Final Demand", re.I)),
    ("ism_serv", re.compile(r"^ISM N-Mfg PMI", re.I)),
    ("ism_manuf", re.compile(r"^ISM Manufacturing PMI", re.I)),
    ("ventas", re.compile(r"^Retail Sales MM", re.I)),
    ("confianza", re.compile(r"^(Consumer Confidence|U Mich Sentiment)", re.I)),
    ("petroleo", re.compile(r"^EIA Wkly Crude Stk", re.I)),
)

_hilo: threading.Thread | None = None
_ultimo_intento = 0.0
_sincronizado: tuple = ()
_primer_ciclo_hecho = False


# ── Lectura de las fuentes (puras: reciben el texto) ───────────────────────────────────────────────────────
def _texto(trozo: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", trozo))).strip()


def leer_nyse(pagina: str) -> tuple[dict[str, str], dict[str, str]]:
    """({fecha: festivo}, {fecha: hora de cierre}) de la página de horarios de la NYSE.

    Cada festivo trae su día de la semana: si no cuadra con la fecha, se descarta."""
    festivos: dict[str, str] = {}
    for tabla in re.findall(r"<table.*?</table>", pagina, re.S):
        filas = [
            [_texto(c) for c in re.findall(r"<t[hd]\b.*?</t[hd]>", fila, re.S)]
            for fila in re.findall(r"<tr.*?</tr>", tabla, re.S)
        ]
        if not filas or not filas[0] or not filas[0][0].lower().startswith("holiday"):
            continue
        anios = [int(a) if re.fullmatch(r"\d{4}", a) else 0 for a in filas[0]]
        for fila in filas[1:]:
            nombre = next((es for en, es in _FESTIVOS_ES if en in fila[0].lower()), fila[0][:40])
            for anio, celda in zip(anios[1:], fila[1:]):
                m = re.search(rf"\b({'|'.join(_DIAS)}),?\s+({_RE_MES})\s+(\d{{1,2}})\b", celda, re.I)
                if not anio or not m:
                    continue
                try:
                    d = date(anio, _MESES[m.group(2).lower()], int(m.group(3)))
                except ValueError:
                    continue
                if _DIAS[d.weekday()] == m.group(1).lower():
                    festivos[d.isoformat()] = nombre
        break
    cierres: dict[str, str] = {}
    for m in re.finditer(r"close early at (\d{1,2}):(\d{2}) p\.m\.(.{0,400}?)NYSE", pagina, re.S):
        hora = f"{int(m.group(1)) % 12 + 12:02d}:{m.group(2)}"
        for mes, dia, anio in re.findall(rf"\b({_RE_MES})\s+(\d{{1,2}}),\s+(\d{{4}})", m.group(3), re.I):
            try:
                d = date(int(anio), _MESES[mes.lower()], int(dia))
            except ValueError:
                continue
            if d.weekday() < 5 and d.isoformat() not in festivos:
                cierres[d.isoformat()] = hora
    return festivos, cierres


def leer_fed(pagina: str) -> list[str]:
    """Días de decisión (el último de cada reunión programada) del calendario del FOMC."""
    cortes = [(m.start(), int(m.group(1))) for m in re.finditer(r"(\d{4}) FOMC Meetings", pagina)]
    dias: set[str] = set()
    for i, (ini, anio) in enumerate(cortes):
        bloque = pagina[ini : cortes[i + 1][0] if i + 1 < len(cortes) else None]
        for mes_txt, dia_txt in re.findall(
            r"fomc-meeting__month[^>]*>\s*<strong>([^<]+)</strong>.*?fomc-meeting__date[^>]*>([^<]+)<", bloque, re.S
        ):
            # Solo reuniones de dos días («26-27», «16-17*», «30-1»): ni votos por escrito ni otras reuniones.
            m = re.fullmatch(r"\s*(\d{1,2})\s*-\s*(\d{1,2})\*?\s*", dia_txt)
            if not m:
                continue
            ini_mes = mes_txt.strip().split("/")
            corto = ini_mes[-1].strip().lower()[:3]
            mes = next((n for nombre, n in _MESES.items() if nombre.startswith(corto)), 0)
            if len(ini_mes) == 1 and int(m.group(2)) < int(m.group(1)):
                mes = mes % 12 + 1
            try:
                dias.add(date(anio, mes, int(m.group(2))).isoformat())
            except ValueError:
                continue
    return sorted(dias)


def leer_yahoo(tabla: pd.DataFrame) -> list[dict]:
    """[{tipo, fecha, hora}] de los datos que interesan; varias filas del mismo dato cuentan como una."""
    salida: dict[tuple[str, str], str] = {}
    for nombre, momento in zip(tabla["Event"], pd.to_datetime(tabla["Event Time"], utc=True, errors="coerce")):
        tipo = next((t for t, rx in _YAHOO if rx.search(str(nombre))), "")
        if not tipo or pd.isna(momento):
            continue
        ny = momento.tz_convert(_TZ_NY)
        clave, hora = (tipo, ny.date().isoformat()), ny.strftime("%H:%M")
        salida[clave] = min(hora, salida.get(clave, hora))
    return [{"tipo": t, "fecha": f, "hora": h} for (t, f), h in sorted(salida.items(), key=lambda x: (x[0][1], x[1]))]


# ── Descarga ───────────────────────────────────────────────────────────────────────────────────────────────
def _pagina(url: str) -> str:
    import requests

    r = requests.get(url, headers=_NAVEGADOR, timeout=20)
    r.raise_for_status()
    return r.text


def _bajar_nyse(_hoy: date) -> dict:
    festivos, cierres = leer_nyse(_pagina(_URL_NYSE))
    if not festivos:
        raise ValueError("la página de la NYSE no trae festivos")
    return {"festivos": festivos, "cierres": cierres}


def _bajar_fed(hoy: date) -> dict:
    reuniones = leer_fed(_pagina(_URL_FED))
    dias = [d for d in reuniones if d >= hoy.isoformat()]
    if not dias:
        raise ValueError("la página de la Fed no trae reuniones")
    actas = [(date.fromisoformat(d) + timedelta(days=_DIAS_ACTAS)).isoformat() for d in reuniones]
    return {"fed": dias, "actas": [d for d in actas if d >= hoy.isoformat()]}


def _bajar_yahoo(hoy: date) -> dict:
    import yfinance as yf
    from yfinance.calendars import CalendarQuery as Q

    desde, hasta = hoy.isoformat(), (hoy + timedelta(days=HORIZONTE_DIAS + 1)).isoformat()
    consulta = Q("and", [
        Q("gte", ["startdatetime", desde]), Q("lte", ["startdatetime", hasta]), Q("eq", ["country_code", "US"]),
    ])
    cal = yf.Calendars(start=desde, end=hasta)
    partes = []
    for inicio in range(0, 1500, 100):
        d = cal._get_data("economic_event", consulta, limit=100, offset=inicio, force=True)
        if d is None or d.empty:
            break
        partes.append(d.reset_index())
        if len(d) < 100:
            break
    if not partes:
        raise ValueError("Yahoo no trae datos económicos")
    return {"yahoo": leer_yahoo(pd.concat(partes, ignore_index=True))}


_FUENTES = {"nyse": _bajar_nyse, "fed": _bajar_fed, "yahoo": _bajar_yahoo}


def _hoy_ny() -> date:
    return pd.Timestamp.now(tz=_TZ_NY).date()


def _leida(datos: dict, nombre: str, hoy: date) -> bool:
    """Si esa fuente ya se leyó hoy. La de la Fed sin las actas es de una versión anterior: se vuelve a leer."""
    return (datos.get("leidas") or {}).get(nombre) == hoy.isoformat() and (nombre != "fed" or "actas" in datos)


def descargar(hoy: date) -> dict:
    """Actualiza el archivo con las fuentes que aún no se han leído hoy; la que falle conserva lo anterior."""
    datos = dict(sesion_bolsa.leer_archivo())
    leidas = dict(datos.get("leidas") or {})
    for nombre, bajar in _FUENTES.items():
        if _leida(datos, nombre, hoy):
            continue
        try:
            datos.update(bajar(hoy))
            leidas[nombre] = hoy.isoformat()
        except Exception:
            continue
    datos["leidas"] = leidas
    ruta = sesion_bolsa.ruta_archivo()
    ruta.parent.mkdir(parents=True, exist_ok=True)
    escribir_texto_atomico(str(ruta), json.dumps(datos, ensure_ascii=False, sort_keys=True))
    return datos


def _al_dia(hoy: date) -> bool:
    datos = sesion_bolsa.leer_archivo()
    return all(_leida(datos, n, hoy) for n in _FUENTES)


# ── De fechas a filas de la tabla ──────────────────────────────────────────────────────────────────────────
def _tickers_de(sectores_ev: tuple[str, ...], tickers: list[str], sectores: dict[str, str]) -> list[str]:
    return [
        t for t in tickers
        if sectores.get(t) in sectores_ev or ("Energía" in sectores_ev and t in _PETROLEO_ETF)
    ]


def filas_sugeridas(datos: dict, tickers: list[str], sectores: dict[str, str], hoy: date) -> list[dict]:
    """Filas para la tabla de hoy a 45 días, con los activos afectados. Un dato de un sector que no está en tu
    Radar no se agrega."""
    crudos = [("fed", d, "14:00", "") for d in datos.get("fed") or []]
    crudos += [("actas", d, "14:00", "") for d in datos.get("actas") or []]
    crudos += [(e["tipo"], e["fecha"], e["hora"], "") for e in datos.get("yahoo") or [] if e.get("tipo") in TIPOS]
    crudos += [("festivo", d, "09:30", str(n)) for d, n in (datos.get("festivos") or {}).items()]
    crudos += [("cierre", d, str(h), str(h)) for d, h in (datos.get("cierres") or {}).items()]
    fin = (hoy + timedelta(days=HORIZONTE_DIAS)).isoformat()
    salida: dict[str, dict] = {}
    for tipo, fecha, hora, detalle in crudos:
        if not hoy.isoformat() <= fecha <= fin or f"{tipo}|{fecha}" in salida:
            continue
        nombre, impacto, sectores_ev, _ = TIPOS[tipo]
        activos = "TODOS"
        if sectores_ev is not None:
            lista = _tickers_de(sectores_ev, tickers, sectores)
            if not lista:
                continue
            while len(", ".join(lista)) > MAX_TEXTO_ACTIVOS:  # tope del campo «Activos» de la tabla
                lista.pop()
            activos = ", ".join(lista)
        salida[f"{tipo}|{fecha}"] = {
            "activo": True,
            "fecha": fecha,
            "hora_ny": hora,
            "evento": f"{nombre}: {detalle}" if tipo == "festivo" else nombre,
            "impacto": impacto,
            "activos": activos,
            "todo_el_dia": tipo == "festivo",
            "auto_id": f"{tipo}|{fecha}",
        }
    return sorted(salida.values(), key=lambda f: (f["fecha"], f["hora_ny"], f["auto_id"]))


def fusionar(tabla: list[dict], sugeridas: list[dict], registro: dict, hoy: date) -> tuple[list[dict], dict]:
    """(tabla nueva, registro nuevo) sin pisar lo editado ni traer de vuelta lo quitado.

    `registro`: {"grabados": {auto_id: fila tal como la escribió la app}, "borrados": [auto_id]}."""
    from nucleo.contexto_macro import MAX_EVENTOS
    from nucleo.esquema_heatmaps_macro import normalizar_df_eventos

    grabados = dict(registro.get("grabados") or {})
    borrados = {str(b) for b in registro.get("borrados") or []}
    hoy_iso = hoy.isoformat()
    por_id = {f["auto_id"]: f for f in sugeridas}

    def _igual(a: dict, b: dict | None) -> bool:
        return isinstance(b, dict) and all(a.get(k) == v for k, v in b.items())

    mias, automaticas, vistos = [], [], set()
    for f in tabla:
        aid = str(f.get("auto_id") or "")
        if not aid:
            mias.append(f)
            continue
        if aid in vistos:
            continue
        if str(f.get("fecha") or hoy_iso) < hoy_iso:
            # Ya pasó. Si tú lo adelantaste, su fecha original aún no ha llegado: que no vuelva a aparecer.
            if aid.split("|")[-1] >= hoy_iso:
                borrados.add(aid)
            continue
        vistos.add(aid)
        if not _igual(f, grabados.get(aid)):
            automaticas.append(f)  # la editaste tú: se queda como está
        elif aid in por_id:
            automaticas.append(por_id[aid])
        elif str(f.get("fecha") or "") == hoy_iso:
            automaticas.append(f)
    nuevas = [f for aid, f in por_id.items() if aid not in vistos and aid not in borrados]
    hueco = max(0, MAX_EVENTOS - len(mias) - len(automaticas))
    automaticas += nuevas[:hueco]
    presentes = {str(f.get("auto_id")) for f in automaticas}
    for aid, f in por_id.items():
        if aid in presentes:
            grabados[aid] = f if (aid not in vistos or f in automaticas) else grabados.get(aid, f)
    registro_n = {
        "grabados": {a: f for a, f in sorted(grabados.items()) if a in presentes},
        "borrados": sorted(b for b in borrados if b.split("|")[-1] >= hoy_iso),
    }
    # Por fecha, los tuyos en su sitio; primero los que cuentan todos los días.
    todas = normalizar_df_eventos(mias + automaticas).to_dict(orient="records") if mias or automaticas else []
    return sorted(todas, key=lambda f: (str(f.get("fecha") or ""), str(f.get("hora_ny") or "") if f.get("fecha") else "")), registro_n


# ── Guardado en la tabla ───────────────────────────────────────────────────────────────────────────────────
def _ruta_registro() -> Path:
    return motor_estado.carpeta_motor() / _ARCHIVO_TABLA


def _leer_registro() -> dict:
    try:
        d = json.loads(_ruta_registro().read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _guardar_registro(registro: dict) -> None:
    ruta = _ruta_registro()
    ruta.parent.mkdir(parents=True, exist_ok=True)
    escribir_texto_atomico(str(ruta), json.dumps(registro, ensure_ascii=False, sort_keys=True))


def anotar_quitados(antes, despues) -> None:
    """Recuerda los eventos automáticos que quitaste de la tabla, para no volver a agregarlos."""
    quedan = {str(e.get("auto_id") or "") for e in em.filas(despues)}
    quitados = {str(e.get("auto_id") or "") for e in em.filas(antes)} - quedan - {""}
    if quitados:
        registro = _leer_registro()
        registro["borrados"] = sorted({*(registro.get("borrados") or []), *quitados})
        _guardar_registro(registro)


def _leer_csv(ruta: Path) -> list[list[str]] | None:
    try:
        filas = list(csv.reader(io.StringIO(ruta.read_text(encoding="utf-8"))))
    except (OSError, ValueError):
        return None
    return filas if filas and filas[0][:2] == ["parametro", "valor"] and len(filas) > 1 else None


def sincronizar(hoy: date | None = None) -> bool:
    """Pone al día la tabla guardada. True si cambió algo."""
    from nucleo import config_escritura, config_persistencia
    from nucleo import riesgo_correlacionado as rc
    from nucleo.config_schema import _valores_por_defecto
    from nucleo.esquema_heatmaps_macro import normalizar_df_eventos

    hoy = hoy or _hoy_ny()
    datos = sesion_bolsa.leer_archivo()
    if not datos:
        return False
    ruta = Path(config_persistencia.ruta_csv())
    with config_escritura._LOCK:
        # Solo se cambia la fila de los eventos: nunca se reescribe el resto de tu configuración.
        filas = _leer_csv(ruta)
        if filas is None:
            return False
        valores = {f[0]: (i, f[1]) for i, f in enumerate(filas) if len(f) >= 2}
        try:
            guardados = json.loads(valores["eventos_macro"][1]) if "eventos_macro" in valores else None
        except ValueError:
            return False
        if not isinstance(guardados, list):
            guardados = _valores_por_defecto()["eventos_macro"]
        tickers = list(config_persistencia.cargar_configuracion().get("tickers") or [])
        tickers = [str(t).strip().upper() for t in tickers if str(t).strip()]
        registro = _leer_registro()
        sugeridas = filas_sugeridas(datos, tickers, rc.sectores_conocidos(tickers), hoy)
        tabla = normalizar_df_eventos(guardados).to_dict(orient="records") if guardados else []
        nueva, registro_n = fusionar(tabla, sugeridas, registro, hoy)
        if registro_n != registro:
            _guardar_registro(registro_n)
        if nueva == tabla:
            return False
        fila = ["eventos_macro", json.dumps(nueva, ensure_ascii=False)]
        if "eventos_macro" in valores:
            i = valores["eventos_macro"][0]
            filas[i] = fila + filas[i][2:]
        else:
            filas.append(fila)
        salida = io.StringIO()
        csv.writer(salida, lineterminator="\n").writerows(filas)
        escribir_texto_atomico(str(ruta), salida.getvalue())
        foto = motor_estado.leer_foto_config()
        if isinstance(foto, dict) and isinstance(foto.get("params"), dict):
            motor_estado.guardar_foto_config({**foto, "params": {**foto["params"], "eventos_macro": nueva}})
        motor_estado.marcar_config_externa("api")
    return True


def quitados(tickers: list[str], hoy: date | None = None) -> list[dict]:
    """Los eventos de la app que quitaste y aún no han pasado, para poder recuperarlos."""
    from nucleo import riesgo_correlacionado as rc

    borrados = {str(b) for b in _leer_registro().get("borrados") or []}
    if not borrados:
        return []
    filas = filas_sugeridas(sesion_bolsa.leer_archivo(), tickers, rc.sectores_conocidos(tickers), hoy or _hoy_ny())
    return [f for f in filas if f["auto_id"] in borrados]


def recuperar(auto_id: str) -> bool:
    """Vuelve a poner en la tabla un evento de la app que quitaste. False si no estaba quitado."""
    from nucleo import config_escritura

    with config_escritura._LOCK:
        registro = _leer_registro()
        borrados = list(registro.get("borrados") or [])
        if auto_id not in borrados:
            return False
        _guardar_registro({**registro, "borrados": [b for b in borrados if b != auto_id]})
    sincronizar()
    return True


def mas_sensibles(tabla, tickers: list[str]) -> dict[str, str]:
    """{auto_id: «JPM, BAC, NVDA…»}: en los eventos de todo el mercado, los de tu Radar que más suelen moverse."""
    from nucleo import riesgo_correlacionado as rc

    sectores = rc.sectores_conocidos(tickers)
    salida = {}
    for e in em.filas(tabla):
        aid = str(e.get("auto_id") or "")
        sens = TIPOS.get(aid.split("|")[0], ("", "", None, ()))[3]
        lista = [t for s in sens for t in tickers if sectores.get(t) == s]
        if lista:
            salida[aid] = ", ".join(lista[:10]) + ("…" if len(lista) > 10 else "")
    return salida


# ── Hilo en segundo plano (solo la app real) ───────────────────────────────────────────────────────────────
def cargando() -> bool:
    """True mientras se hace la primera descarga del día (la barra de Ajustes espera a que terminen de llegar)."""
    return _hilo is not None and not _primer_ciclo_hecho


def _ciclo(bajar: bool = True) -> None:
    global _ultimo_intento, _sincronizado
    from nucleo import config_persistencia
    from nucleo import riesgo_correlacionado as rc

    hoy = _hoy_ny()
    if bajar and not _al_dia(hoy) and (not _ultimo_intento or time.time() - _ultimo_intento >= _ESPERA_REINTENTO_S):
        _ultimo_intento = time.time()
        descargar(hoy)

    def _mtime(ruta) -> int:
        try:
            return Path(ruta).stat().st_mtime_ns
        except OSError:
            return 0

    def _firma() -> tuple:
        return (hoy.isoformat(), _mtime(config_persistencia.ruta_csv()), _mtime(sesion_bolsa.ruta_archivo()), sectores)

    tickers = [str(t).strip().upper() for t in config_persistencia.cargar_configuracion().get("tickers") or []]
    rc.pedir_sectores_en_fondo(tickers)
    sectores = tuple(sorted(rc.sectores_conocidos(tickers).items()))
    if _firma() != _sincronizado:
        sincronizar(hoy)
        _sincronizado = _firma()


def _bucle() -> None:
    global _primer_ciclo_hecho
    while True:
        try:
            _ciclo()
        except Exception:
            pass
        _primer_ciclo_hecho = True
        time.sleep(_SEG_REVISION)


def _revisar_sin_abrir(seguidas: int) -> int:
    """Una revisión desde el motor: pone al día la tabla si esta cuenta no es la que está abierta, cuyos ajustes solo los escribe la
    app. Espera a verla cerrada dos veces seguidas: al cambiar de cuenta, la app tarda unos segundos en soltar la anterior."""
    from nucleo import cuentas

    if cuentas.activa() == cuentas.actual():
        return 0
    if seguidas >= 1:
        _ciclo(bajar=False)  # las fechas las descarga la app, y son comunes a todas las cuentas
    return seguidas + 1


def iniciar_en_motor() -> None:
    """💼 Eventos de las cuentas que no tienes abiertas. Solo con el lanzador, que es quien arranca un motor por cuenta."""
    if os.environ.get("WARREN_LANZADOR") != "1":
        return

    def bucle() -> None:
        seguidas = 0
        while True:
            try:
                seguidas = _revisar_sin_abrir(seguidas)
            except Exception:
                pass
            time.sleep(_SEG_REVISION)

    threading.Thread(target=bucle, name="eventos-sin-abrir", daemon=True).start()


def iniciar() -> None:
    """Arranca el hilo (lo llama la API al servir la app real; las pruebas nunca salen a la red)."""
    global _hilo
    if _hilo is None:
        _hilo = threading.Thread(target=_bucle, name="calendario-macro", daemon=True)
        _hilo.start()
