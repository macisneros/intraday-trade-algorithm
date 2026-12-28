"""⏳ Estrategia de entrada de un portafolio guardado: cuándo se propone la siguiente parte de cada activo.

Solo decide cuándo, nunca cuánto: las partes, los pesos y el capital siguen igual. Modos (`MODOS`):

- «libre»: cuando quieras, como siempre;
- «dias»: cada N días desde tu última compra de ese activo;
- «baja»: si el precio baja un X % desde tu última compra o, con `referencia` «maximo», desde lo más alto que llegó después;
- «atr»: lo mismo, pero N veces el ATR diario (cada activo espera según lo que se suele mover);
- «sube»: si el precio sube un X % desde tu última compra (añadir solo si te da la razón);
- «precio»: si el precio baja a uno que escribes (solo la de un activo: cada uno tiene el suyo);
- «media»: si el precio vuelve a su media (EMA de N cierres diarios);
- «soporte»: si se acerca al mínimo de los últimos N días (como mucho un X % por encima);
- «rsi»: si el RSI de 14 días baja de un valor;
- «dia_mes»: un día fijo del mes (el primero que llegue después de tu última compra);
- «resultados»: lejos de los resultados (espera si la empresa los presenta en los próximos N días);
- «senal»: solo con la señal de ahora a favor (un veredicto de COMPRA).

Se pueden combinar (`mas`, hasta `MAX_MAS` condiciones además de la primera): con `union` «o» toca cuando se cumple
cualquiera; con «y», cuando se cumplen todas. Lo que no se puede saber (sin ATR, sin cierres) cuenta como no cumplido, salvo
los resultados: sin fecha conocida no hay nada que esperar.

Todo se mide desde tus compras, no desde cuándo elegiste la estrategia: cambiarla y volver no reinicia nada. Una compra de
menos de un cuarto de parte (`FRACCION_PARTE`) no vuelve a empezar la espera: se van sumando hasta llegar. Si se cumple de
sobra (baja un 9 % con un 3 %, o pasan varios plazos), toca una sola parte: la siguiente se mide desde esa compra.
`max_espera`: con N días esperando, la parte se propone igual, para no quedarte a medias con el dinero parado (0 = nunca).
`primera`: esperar también para la primera compra; sin compras, se cuenta desde que se guardó el portafolio y su precio de
entonces. Cada cambio de estrategia se apunta con su fecha (`cambios`).

Cada activo puede llevar la suya (`activos`: {ticker: estrategia}), que en ese activo sustituye a la general; los demás
siguen la general (`de_activo`).

📏 `coste_de_esperar`: lo que pagaste de media en cada activo comprado en varias veces, frente a haberlo comprado todo en tu
primera compra. Este módulo NO importa streamlit.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
import math
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from nucleo import rentabilidad_portafolio as rp
from nucleo.frente_al_mercado import _por_dia

_TZ_NY = ZoneInfo("America/New_York")
MODOS = ("libre", "dias", "baja", "atr", "sube", "precio", "media", "soporte", "rsi", "dia_mes", "resultados", "senal")
# Solo en la estrategia de un activo: el precio es de cada uno.
SOLO_DE_ACTIVO = ("precio",)
REFERENCIAS = ("compra", "maximo")
UNIONES = ("o", "y")
MAX_DIAS = 365
PCT_MIN, PCT_MAX = 0.5, 50.0
MAX_CAMBIOS = 200
MAX_MAS = 11  # 12 en total: todas las formas de esperar a la vez, o varias del mismo modo (dos precios)
MAX_ACTIVOS = 200
# (mínimo, máximo, por defecto, entero) de cada número de una condición.
NUMEROS: dict[str, tuple[float, float, float, bool]] = {
    "dias": (1, MAX_DIAS, 7, True),
    "pct": (PCT_MIN, PCT_MAX, 3.0, False),
    "atr": (0.5, 10.0, 2.0, False),
    "sube_pct": (0.5, 100.0, 3.0, False),
    "precio": (0.0, 1e9, 0.0, False),
    "ema": (5, 200, 20, True),
    "soporte_dias": (5, 250, 20, True),
    "soporte_pct": (0.0, 10.0, 1.0, False),
    "rsi": (5.0, 50.0, 30.0, False),
    "dia_mes": (1, 28, 1, True),
    "resultados_dias": (1, 60, 7, True),
}
POR_DEFECTO = {"modo": "libre", **{k: v[2] for k, v in NUMEROS.items()}, "referencia": "compra", "max_espera": 0, "primera": False}
RSI_PERIODO = 14


def _entero(v, minimo: int, maximo: int, defecto: int) -> int:
    try:
        n = int(v)
    except (TypeError, ValueError):
        return defecto
    return min(maximo, max(minimo, n))


def _numero(v, clave: str):
    minimo, maximo, defecto, entero = NUMEROS[clave]
    try:
        x = float(v)
    except (TypeError, ValueError):
        return defecto
    if not math.isfinite(x):
        return defecto
    x = min(maximo, max(minimo, x))
    return int(x) if entero else round(x, 6 if clave == "precio" else 2)


def _ticker(t) -> str:
    t = str(t or "").strip().upper()
    return t if 0 < len(t) <= 20 else ""


def _condicion(v, de_activo: bool) -> dict:
    """Una condición: su modo y sus números (todos, para que cambiar de modo y volver no los pierda)."""
    v = v if isinstance(v, dict) else {}
    validos = MODOS if de_activo else tuple(m for m in MODOS if m not in SOLO_DE_ACTIVO)
    modo = v.get("modo") if v.get("modo") in validos else "libre"
    c = {"modo": modo, **{k: _numero(v.get(k, NUMEROS[k][2]), k) for k in NUMEROS}}
    c["referencia"] = v.get("referencia") if v.get("referencia") in REFERENCIAS else "compra"
    # Un precio sin escribir no sirve: es como «cuando quieras».
    if modo == "precio" and not c["precio"] > 0:
        c["modo"] = "libre"
    return c


def normalizar(v) -> dict:
    """La estrategia con solo lo que debe llevar; lo que no sirve, el valor por defecto. Con las de cada activo (`activos`)."""
    base = _una(v, de_activo=False)
    activos = (v or {}).get("activos") if isinstance(v, dict) else None
    if isinstance(activos, dict):
        propias = {t: _una(a, de_activo=True) for t, a in ((_ticker(k), a) for k, a in activos.items()) if t and isinstance(a, dict)}
        if propias:
            base["activos"] = dict(sorted(propias.items())[:MAX_ACTIVOS])
    return base


def de_activo(cfg, ticker: str) -> dict:
    """La estrategia que sigue ese activo: la suya o, sin ella, la general."""
    cfg = normalizar(cfg)
    propia = (cfg.get("activos") or {}).get(_ticker(ticker))
    return propia or {k: v for k, v in cfg.items() if k != "activos"}


def condiciones(cfg: dict) -> list[dict]:
    """Las condiciones de una estrategia ya normalizada (ninguna con «cuando quieras»)."""
    return [] if cfg["modo"] == "libre" else [cfg, *cfg.get("mas", [])]


def _todas(cfg) -> list[dict]:
    cfg = normalizar(cfg)
    return [cfg, *(cfg.get("activos") or {}).values()]


def activa(cfg) -> bool:
    """Si algún activo espera a algo (la general o la de alguno no es «cuando quieras»)."""
    return any(e["modo"] != "libre" for e in _todas(cfg))


def usa(cfg, modo: str) -> bool:
    """Si la general o la de algún activo tiene alguna condición de ese modo."""
    return any(c["modo"] == modo for e in _todas(cfg) for c in condiciones(e))


def usa_senal(cfg) -> bool:
    """Si la general o la de algún activo espera a la señal."""
    return usa(cfg, "senal")


def _una(v, de_activo: bool = True) -> dict:
    v = v if isinstance(v, dict) else {}
    primera = _condicion(v, de_activo)
    mas = [_condicion(x, de_activo) for x in (v.get("mas") or [])[: MAX_MAS * 2] if isinstance(x, dict)]
    mas = [x for x in mas if x["modo"] != "libre"][:MAX_MAS] if primera["modo"] != "libre" else []
    cambios = [
        {"ts": str(c["ts"])[:40], "modo": c["modo"]}
        for c in (v.get("cambios") or [])
        if isinstance(c, dict) and c.get("modo") in MODOS and c.get("ts")
    ][-MAX_CAMBIOS:]
    return {
        **primera,
        "mas": mas,
        "union": v.get("union") if v.get("union") in UNIONES else "o",
        "max_espera": _entero(v.get("max_espera"), 0, MAX_DIAS, 0),
        "primera": bool(v.get("primera")),
        "cambios": cambios,
    }


def _cambiar_una(a: dict, nueva: dict | None, ahora: datetime | None, de_activo: bool) -> dict:
    n = _una({**(nueva or {}), "cambios": []}, de_activo)
    cambios = a["cambios"]
    if n["modo"] != a["modo"]:
        cambios = [*cambios, {"ts": (ahora or datetime.now(_TZ_NY)).isoformat(), "modo": n["modo"]}][-MAX_CAMBIOS:]
    return {**n, "cambios": cambios}


def cambiar(antes, nueva: dict | None, ahora: datetime | None = None, ticker: str | None = None) -> dict:
    """La estrategia nueva, apuntando el cambio de modo con su fecha. Con `ticker`, solo la de ese activo; `nueva` None le
    quita la suya y vuelve a seguir la general (el cambio de modo, si lo hay, se apunta en su historial y se pierde con ella).
    ValueError si la general pide algo que solo puede llevar un activo (un precio)."""
    a = normalizar(antes)
    activos = dict(a.pop("activos", None) or {})
    if ticker is None:
        pide = [nueva or {}, *((nueva or {}).get("mas") or [])]
        if any(isinstance(c, dict) and c.get("modo") in SOLO_DE_ACTIVO for c in pide):
            raise ValueError("«Si llega a un precio» solo puede ser la estrategia de un activo: cada uno tiene su precio.")
        hecha = _cambiar_una(a, nueva, ahora, de_activo=False)
    else:
        t = _ticker(ticker)
        if not t:
            raise ValueError("Falta el activo.")
        hecha = a
        if nueva is None:
            activos.pop(t, None)
        else:
            # Parte de la general que seguía: si cambia de modo, su historial lo apunta.
            previa = activos.get(t) or {**a, "cambios": []}
            activos[t] = _cambiar_una(previa, nueva, ahora, de_activo=True)
    return {**hecha, **({"activos": dict(sorted(activos.items()))} if activos else {})}


def _cierres(diario) -> pd.Series:
    """Un cierre por fecha, como los quiere `rentabilidad_portafolio`."""
    if isinstance(diario, pd.DataFrame) and "Close" in diario.columns and len(diario):
        return _por_dia(diario["Close"])
    return pd.Series(dtype=float)


def _compras_de(grupos: list[list[dict]], serie: pd.Series) -> list[rp.Movimiento]:
    """Las compras de esas posiciones, en orden."""
    compras: list[rp.Movimiento] = []
    for g in grupos:
        movs = rp.movimientos(g, serie)
        if movs:
            compras += [m for m in movs if m.acciones > 0]
    return sorted(compras, key=lambda m: m.cuando)


# Una compra más pequeña que esta fracción de una parte no vuelve a empezar la espera (se van sumando hasta llegar).
FRACCION_PARTE = 0.25


def _que_cuentan(compras: list[rp.Movimiento], umbral: float) -> list[rp.Movimiento]:
    """Las compras desde las que se mide la espera: la primera siempre; las demás, cuando lo comprado desde la anterior que
    contó llega a `umbral` dólares (así, muchas compras de $1 no la reinician, pero sí si suman un trozo de parte)."""
    out: list[rp.Movimiento] = []
    suma = 0.0
    for c in compras:
        suma += c.acciones * c.precio
        if not out or suma >= umbral - 1e-9:
            out.append(c)
            suma = 0.0
    return out


def umbral_de(captura: dict, ticker: str, abiertas: list[dict] | None = None, precio: float | None = None) -> float:
    """Cuánto dinero tiene que sumar una compra (o varias seguidas) para volver a empezar la espera: una cuarta parte de lo
    que lleva cada parte de ese activo. Las partes se reparten lo que faltaba al elegirlas (`partes_desde`): sin lo que ya
    había entonces en `abiertas` (sus posiciones abiertas), a `precio`. 0 si no se sabe (cuentan todas)."""
    from nucleo import capturas_portafolio, seguimiento_portafolio  # aquí: los dos importan este módulo

    o = captura.get("optimizacion") or {}
    filas = (o.get("resultado") or {}).get("filas") or []
    peso = next((float(f.get("Peso óptimo") or 0) for f in filas if str(f.get("Ticker")) == ticker), 0.0)
    partes = int((o.get("partes_activo") or {}).get(ticker) or o.get("partes") or 1)
    try:
        capital = capturas_portafolio.capital_de(captura) or 0.0
    except Exception:
        capital = 0.0
    desde = (o.get("partes_desde") or {}).get(ticker)
    antes = 0.0
    if desde and abiertas and precio:
        for p in abiertas:
            antes += max(0.0, float(p.get("cantidad") or 0.0) - seguimiento_portafolio.acciones_desde(p, desde)) * precio
    return max(0.0, (capital * peso / 100.0 - antes) / max(1, partes) * FRACCION_PARTE)


def _cierre_hasta(serie: pd.Series, dia: date) -> float | None:
    """El último cierre de ese día o de antes (None si no hay)."""
    if serie is None or not len(serie):
        return None
    antes = serie[[pd.Timestamp(i).date() <= dia for i in serie.index]]
    return float(antes.iloc[-1]) if len(antes) else None


def _por_activo(suyas: list[dict]) -> dict[str, list[list[dict]]]:
    """Las compras (no las ventas en corto) de cada activo, agrupadas por posición."""
    out: dict[str, list[list[dict]]] = {}
    for g in rp._grupos([p for p in suyas if p.get("direccion") != "SHORT"]):
        out.setdefault(str(g[0]["ticker"]), []).append(g)
    return out


def _fecha(t: pd.Timestamp | datetime) -> str:
    return t.strftime("%d/%m/%Y")


def _dinero(x: float) -> str:
    return f"${x:,.2f}" if x >= 1 else f"${x:,.4f}"


def _maximo_desde(diario: pd.DataFrame | None, desde: pd.Timestamp, precio: float, ahora: float | None) -> float:
    """Lo más alto que llegó desde esa compra: los máximos de los días siguientes y el precio de ahora."""
    alto = max(precio, ahora or 0.0)
    if isinstance(diario, pd.DataFrame) and len(diario) and "High" in diario.columns:
        idx = pd.to_datetime(diario.index)
        dias = pd.Index([d.date() for d in idx])
        altos = pd.to_numeric(diario["High"], errors="coerce").to_numpy()[dias > desde.date()]
        altos = altos[pd.notna(altos)]
        if len(altos):
            alto = max(alto, float(altos.max()))
    return alto


def _hasta_ayer(diario: pd.DataFrame | None, hoy: date) -> pd.DataFrame | None:
    """Las velas diarias cerradas antes de hoy (la de hoy aún se mueve: el precio de ahora ya la representa)."""
    if not isinstance(diario, pd.DataFrame) or not len(diario):
        return None
    dias = np.array([d.date() for d in pd.to_datetime(diario.index)])
    d = diario[dias < hoy]
    return d if len(d) else None


def _columna(d: pd.DataFrame | None, col: str) -> np.ndarray:
    if d is None or col not in d.columns:
        return np.empty(0)
    x = pd.to_numeric(d[col], errors="coerce").to_numpy(dtype=float)
    return x[np.isfinite(x)]


def _ema(cierres: np.ndarray, n: int) -> float | None:
    if len(cierres) < n:
        return None
    return float(pd.Series(cierres).ewm(span=n, adjust=False).mean().iloc[-1])


def _rsi(cierres: np.ndarray, n: int = RSI_PERIODO) -> float | None:
    """RSI de Wilder de esos cierres (el último, el precio de ahora)."""
    if len(cierres) < n + 1:
        return None
    dif = np.diff(cierres)
    suben, bajan = np.clip(dif, 0, None), np.clip(-dif, 0, None)
    a, b = suben[:n].mean(), bajan[:n].mean()
    for s, j in zip(suben[n:], bajan[n:]):
        a, b = (a * (n - 1) + s) / n, (b * (n - 1) + j) / n
    return 100.0 if b == 0 else float(100 - 100 / (1 + a / b))


def _siguiente_dia_mes(desde: date, dia: int) -> date:
    """El primer día `dia` del mes después de `desde`."""
    if desde.day < dia:
        return desde.replace(day=dia)
    y, m = (desde.year + 1, 1) if desde.month == 12 else (desde.year, desde.month + 1)
    return date(y, m, dia)


def _evaluar(c: dict, x: dict) -> tuple[bool, str, str]:
    """(se cumple, texto de cuándo tocará si no, motivo si sí) de una condición en un activo. `x`: lo que se sabe de él."""
    precio, desde, ref, de_que, diario, ayer = x["precio"], x["desde"], x["ref"], x["de_que"], x["diario"], x["ayer"]
    modo = c["modo"]
    if modo == "dias":
        # Por días de calendario, no por horas: comprada el 19 a las 15:30, a 7 días toca desde el 26 al abrir.
        toca = desde.date() + timedelta(days=c["dias"])
        return x["ahora"].date() >= toca, f"el {toca.strftime('%d/%m/%Y')}", f"pasaron {x['dias']} días desde {de_que}"
    if modo in ("baja", "atr"):
        if not ref or ref <= 0:
            return False, "cuando haya un precio de partida", ""
        base, cual = float(ref), de_que
        if c["referencia"] == "maximo":
            alto = _maximo_desde(diario, desde, float(ref), precio)
            if alto > ref:
                base, cual = alto, f"el máximo de {_dinero(alto)}"
        if modo == "baja":
            objetivo, cuanto = base * (1 - c["pct"] / 100.0), f"−{c['pct']:g} %"
        else:
            atr = _columna(ayer, "ATR")
            if not len(atr) or atr[-1] <= 0:
                return False, "cuando haya ATR diario", ""
            objetivo, cuanto = base - c["atr"] * float(atr[-1]), f"−{c['atr']:g} ATR de {_dinero(float(atr[-1]))}"
        motivo = f"bajó a {_dinero(precio)}, {100 * (precio / base - 1):+.1f} % desde {cual}" if precio else ""
        return bool(precio) and precio <= objetivo, f"si baja a {_dinero(objetivo)} ({cuanto} desde {cual})", motivo
    if modo == "sube":
        if not ref or ref <= 0:
            return False, "cuando haya un precio de partida", ""
        objetivo = float(ref) * (1 + c["sube_pct"] / 100.0)
        motivo = f"subió a {_dinero(precio)}, {100 * (precio / ref - 1):+.1f} % desde {de_que}" if precio else ""
        return bool(precio) and precio >= objetivo, f"si sube a {_dinero(objetivo)} (+{c['sube_pct']:g} % desde {de_que})", motivo
    if modo == "precio":
        return bool(precio) and precio <= c["precio"], f"si baja a {_dinero(c['precio'])}", f"llegó a {_dinero(precio)}" if precio else ""
    if modo == "media":
        ema = _ema(_columna(ayer, "Close"), c["ema"])
        if ema is None:
            return False, f"cuando haya {c['ema']} cierres diarios", ""
        return bool(precio) and precio <= ema, f"si vuelve a su media de {c['ema']} días ({_dinero(ema)})", f"volvió a su media de {c['ema']} días ({_dinero(ema)})"
    if modo == "soporte":
        bajos = _columna(ayer, "Low")[-c["soporte_dias"] :]
        if len(bajos) < c["soporte_dias"]:
            return False, f"cuando haya {c['soporte_dias']} días de velas", ""
        suelo = float(bajos.min())
        tope = suelo * (1 + c["soporte_pct"] / 100.0)
        return (
            bool(precio) and precio <= tope,
            f"si se acerca al mínimo de {c['soporte_dias']} días ({_dinero(suelo)}; hasta {_dinero(tope)})",
            f"está a {100 * (precio / suelo - 1):+.1f} % del mínimo de {c['soporte_dias']} días" if precio else "",
        )
    if modo == "rsi":
        cierres = _columna(ayer, "Close")
        rsi = _rsi(np.append(cierres, precio)) if precio else None
        if rsi is None:
            return False, f"cuando haya {RSI_PERIODO + 1} cierres diarios", ""
        return rsi <= c["rsi"], f"si el RSI de 14 días baja de {c['rsi']:g} (ahora {rsi:.0f})", f"el RSI de 14 días está en {rsi:.0f}"
    if modo == "dia_mes":
        toca = _siguiente_dia_mes(desde.date(), c["dia_mes"])
        return x["ahora"].date() >= toca, f"el {toca.strftime('%d/%m/%Y')} (día {c['dia_mes']} del mes)", f"llegó el día {c['dia_mes']} del mes"
    if modo == "resultados":
        f = x["resultados"]
        if f is None:
            return True, "", "no tiene resultados a la vista"
        quedan = (f - x["ahora"].date()).days
        cerca = 0 <= quedan <= c["resultados_dias"]
        return not cerca, f"después de sus resultados del {f.strftime('%d/%m/%Y')}", f"no presenta resultados en los próximos {c['resultados_dias']} días"
    if modo == "senal":
        senal = str(x["senal"] or "").strip().upper()
        return senal.startswith("COMPRA"), (f"cuando la señal pase a COMPRA (ahora {senal})" if senal else "cuando haya señal (¿está en el Radar?)"), f"la señal está en {senal}"
    return True, "", ""


def estado(
    cfg,
    captura: dict,
    suyas: list[dict],
    diarios: dict[str, pd.DataFrame],
    precio_de,
    senal_de,
    ahora: datetime | None = None,
    con_toca: bool = False,
    resultados_de=None,
) -> dict[str, dict]:
    """{ticker: {espera, texto, dias, forzada}} de los activos del portafolio con compras por hacer según la estrategia.

    Con `con_toca` (el aviso del motor) salen también los que ya cumplen la condición (`toca`, con su motivo en `texto`).
    Todos llevan `desde`: la hora de la compra desde la que se mide (vacía si aún no hay ninguna).

    `espera`: aún no toca la siguiente parte, y `texto` dice cuándo tocará; `forzada`: tocaría esperar, pero ya pasó
    `max_espera` y se propone igual. Cada activo, con la suya o la general (`de_activo`); con «libre», nada. `suyas`: sus
    posiciones (también las cerradas); `diarios`: las velas de 1D de cada activo; `precio_de(ticker)` y `senal_de(ticker)`:
    su precio y su veredicto de ahora; `resultados_de(ticker)`: la fecha de sus próximos resultados, o None."""
    cfg = normalizar(cfg)
    if not activa(cfg):
        return {}
    general = cfg
    ahora_ny = pd.Timestamp(ahora or datetime.now(_TZ_NY))
    ahora_ny = ahora_ny.tz_localize(_TZ_NY) if ahora_ny.tzinfo is None else ahora_ny.tz_convert(_TZ_NY)
    creada = pd.Timestamp(datetime.fromtimestamp(float(captura["creada"]), _TZ_NY))
    filas = ((captura.get("optimizacion") or {}).get("resultado") or {}).get("filas") or []
    con_peso = {str(f.get("Ticker")) for f in filas if (f.get("Peso óptimo") or 0) >= 0.05 and str(f.get("Dirección") or "Compra") != "Venta"}
    precio_guardado = {str(f.get("Ticker")): f.get("Precio") for f in captura.get("filas") or []}
    grupos = _por_activo(suyas)
    out: dict[str, dict] = {}
    for t in sorted(con_peso):
        cfg = de_activo(general, t)
        conds = condiciones(cfg)
        if not conds:
            continue
        diario = diarios.get(t)
        serie = _cierres(diario)
        # Solo las posiciones que siguen abiertas: si saliste del todo, la siguiente compra vuelve a ser la primera.
        abiertas = [g for g in grupos.get(t, []) if any(rp.abierta(p) for p in g)]
        compras = _compras_de(abiertas, serie)
        if not compras and not cfg["primera"]:
            continue
        # Las compras muy pequeñas no vuelven a empezar la espera: se mide desde la última que contó.
        if compras:
            suyas_abiertas = [p for g in abiertas for p in g if rp.abierta(p)]
            umbral = umbral_de(captura, t, suyas_abiertas, precio_de(t) or compras[-1].precio)
            ultima = _que_cuentan(compras, umbral)[-1]
        else:
            ultima = None
        desde = ultima.cuando if ultima else creada
        dias = max(0, (ahora_ny.date() - desde.date()).days)
        x = {
            "ahora": ahora_ny, "desde": desde, "dias": dias, "precio": precio_de(t), "diario": diario,
            "ayer": _hasta_ayer(diario, ahora_ny.date()),
            # Sin compras, el precio que tenía al guardarlo o, en los guardados sin él, su cierre de ese día.
            "ref": ultima.precio if ultima else (precio_guardado.get(t) or _cierre_hasta(serie, creada.date())),
            "de_que": "tu última compra" if ultima else "que guardaste el portafolio",
            "senal": senal_de(t) if any(c["modo"] == "senal" for c in conds) else None,
            "resultados": resultados_de(t) if resultados_de and any(c["modo"] == "resultados" for c in conds) else None,
        }  # fmt: skip
        hechas = [_evaluar(c, x) for c in conds]
        y = cfg["union"] == "y"
        cumple = all(h[0] for h in hechas) if y else any(h[0] for h in hechas)
        # Lo que falta: con «y», las que aún no se cumplen; con «o», cualquiera de ellas.
        faltan = [h[1] for h in hechas if not h[0] and h[1]]
        texto = "⏳ Siguiente parte " + (" y ".join(faltan) if y else " o ".join(faltan)) if faltan else "⏳ Espera"
        motivo = " y ".join(h[2] for h in hechas if h[0] and h[2]) if y else next((h[2] for h in hechas if h[0] and h[2]), "")
        base_out = {"dias": dias, "desde": ultima.cuando.isoformat() if ultima else "", "precio": x["precio"]}
        if cumple:
            if con_toca and motivo:
                out[t] = {**base_out, "espera": False, "forzada": False, "toca": True, "texto": motivo}
            continue
        if cfg["max_espera"] and dias >= cfg["max_espera"]:
            out[t] = {**base_out, "espera": False, "forzada": True, "texto": f"⌛ Llevas {dias} días esperando: toca igual"}
        else:
            out[t] = {**base_out, "espera": True, "forzada": False, "texto": texto}
    return out


def coste_de_esperar(suyas: list[dict], diarios: dict[str, pd.DataFrame]) -> dict | None:
    """📏 Los activos comprados en varias veces: su precio medio frente al de la primera compra, y el total.

    `ahorro`: lo que te ahorraste (en negativo, lo que pagaste de más) frente a comprar todas esas acciones en tu primera
    compra; `pct`: cuánto más barato (negativo) o caro salió el precio medio. None si ningún activo se compró en varias veces."""
    activos = []
    for t, gs in _por_activo(suyas).items():
        diario = diarios.get(t)
        serie = _cierres(diario)
        compras = _compras_de(gs, serie)
        if len(compras) < 2:
            continue
        n = sum(m.acciones for m in compras)
        primera = compras[0].precio
        pagado = sum(m.acciones * m.precio for m in compras)
        if n <= 0 or primera <= 0:
            continue
        de_golpe = n * primera
        activos.append(
            {
                "ticker": t,
                "compras": len(compras),
                "primera": round(primera, 6),
                "media": round(pagado / n, 6),
                "ahorro": round(de_golpe - pagado, 2),
                "pct": round(100.0 * (pagado - de_golpe) / de_golpe, 2),
                "de_golpe": round(de_golpe, 2),
            }
        )
    if not activos:
        return None
    de_golpe = sum(a["de_golpe"] for a in activos)
    ahorro = sum(a["ahorro"] for a in activos)
    return {
        "activos": sorted(activos, key=lambda a: a["ticker"]),
        "ahorro": round(ahorro, 2),
        "pct": round(-100.0 * ahorro / de_golpe, 2) if de_golpe else 0.0,
    }
