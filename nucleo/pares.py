"""💱 Criptos, divisas, índices de EE. UU. y materias primas: cotizan aunque la bolsa de Nueva York esté cerrada, sin Streamlit.

Los nombres son los de Yahoo: «BTC-USD» y «EURUSD=X» (la web convierte los que se escriben de otra forma, `web/src/util/pares.ts`).
Los índices y las materias primas se llaman en toda la app como en los brókers («NAS100», «XAUUSD») o por su nombre («CAFE»), y solo al
pedir sus velas se usa el nombre de Yahoo, el de su futuro (`yahoo`).
"""
from __future__ import annotations

import json
import math
import re

import pandas as pd

from nucleo import sesion_bolsa

CRIPTO = "cripto"
DIVISA = "divisa"
INDICE = "indice"
# Índices de la bolsa de EE. UU. y su futuro en Yahoo.
INDICES = {"NAS100": "NQ=F", "US500": "ES=F", "US30": "YM=F", "US2000": "RTY=F"}
MATERIA = "materia"
# Materias primas: (futuro en Yahoo, clase, decimales del precio, lo que es 1 unidad, en qué se paga). «USX» son centavos de dólar.
# La clase dice su horario (`_SESION`). GOLD, ORO, WTI y CORN no pueden ser nombres de estas: son acciones y fondos de la bolsa.
MATERIAS = {
    "XAUUSD": ("GC=F", MATERIA, 2, "oz", "USD"),
    "XAGUSD": ("SI=F", MATERIA, 3, "oz", "USD"),
    "XPTUSD": ("PL=F", MATERIA, 2, "oz", "USD"),
    "XPDUSD": ("PA=F", MATERIA, 2, "oz", "USD"),
    "COBRE": ("HG=F", MATERIA, 4, "lb", "USD"),
    "ALUMINIO": ("ALI=F", MATERIA, 2, "t", "USD"),
    "USOIL": ("CL=F", MATERIA, 2, "barriles", "USD"),
    "UKOIL": ("BZ=F", MATERIA, 2, "barriles", "USD"),
    "NATGAS": ("NG=F", MATERIA, 3, "MMBtu", "USD"),
    "GASOLINA": ("RB=F", MATERIA, 4, "galones", "USD"),
    "GASOLEO": ("HO=F", MATERIA, 4, "galones", "USD"),
    "MAIZ": ("ZC=F", "granos", 2, "bushels", "USX"),
    "TRIGO": ("ZW=F", "granos", 2, "bushels", "USX"),
    "SOJA": ("ZS=F", "granos", 2, "bushels", "USX"),
    "ACEITESOJA": ("ZL=F", "granos", 2, "lb", "USX"),
    "HARINASOJA": ("ZM=F", "granos", 2, "t cortas", "USD"),
    "AVENA": ("ZO=F", "granos", 2, "bushels", "USX"),
    "ARROZ": ("ZR=F", "arroz", 3, "quintales", "USD"),
    "CAFE": ("KC=F", "cafe", 2, "lb", "USX"),
    "CACAO": ("CC=F", "cacao", 2, "t", "USD"),
    "AZUCAR": ("SB=F", "azucar", 2, "lb", "USX"),
    "ALGODON": ("CT=F", "algodon", 2, "lb", "USX"),
    "NARANJA": ("OJ=F", "naranja", 2, "lb", "USX"),
    "GANADO": ("LE=F", "ganado", 3, "lb", "USX"),
    "TERNEROS": ("GF=F", "ganado", 3, "lb", "USX"),
    "CERDO": ("HE=F", "ganado", 3, "lb", "USX"),
    "MADERA": ("LBR=F", "madera", 2, "mil pies", "USD"),
}
# Horario (NY) de los futuros, en minutos desde las 00:00 de su día (en negativo, la tarde anterior): (abre, cierra, pausa).
_SESION = {
    INDICE: (-360, 1020, None),
    MATERIA: (-360, 1020, None),
    "granos": (-240, 860, (525, 570)),
    "arroz": (-240, 860, (-120, 570)),
    "cafe": (255, 810, None),
    "cacao": (285, 810, None),
    "azucar": (210, 780, None),
    "algodon": (-180, 860, None),
    "naranja": (480, 840, None),
    "ganado": (570, 845, None),
    "madera": (600, 965, None),
}
_MONEDAS = (
    "USD EUR GBP JPY CHF CAD AUD NZD MXN BRL CLP COP PEN ARS UYU CNY HKD SGD KRW INR TWD THB IDR PHP MYR SEK NOK DKK PLN CZK HUF TRY ILS ZAR"
).split()
# Con la moneda detrás: «BRK-B» es una acción.
_RE_CRIPTO = re.compile(rf"^[A-Z0-9]{{2,11}}-({'|'.join([*_MONEDAS, 'BTC', 'ETH'])})$")
# El día de sus velas diarias en Yahoo.
_ZONA = {CRIPTO: "UTC", DIVISA: "Europe/London"}
_NY = "America/New_York"


def clase(ticker: str) -> str:
    """«cripto», «divisa», «indice», la de una materia prima (`MATERIAS`) o "" (cotiza en la bolsa)."""
    tk = str(ticker or "").strip().upper()
    if tk in INDICES:
        return INDICE
    if tk in MATERIAS:
        return MATERIAS[tk][1]
    if tk.endswith("=X"):
        return DIVISA
    return CRIPTO if _RE_CRIPTO.match(tk) else ""


def yahoo(ticker: str) -> str:
    """El nombre con el que se piden sus datos a Yahoo: el mismo, menos en los índices y las materias primas."""
    tk = str(ticker or "").strip().upper()
    return MATERIAS[tk][0] if tk in MATERIAS else INDICES.get(tk, ticker)


def es_futuro(cls: str) -> bool:
    """¿Son índices o materias primas? Sus velas son las de un futuro: con su propio horario y con retraso."""
    return cls in _SESION


# --- 🧮 Confluencia por clase ---------------------------------------------------------------------------------------
# Lo que en criptos y divisas se calcula de otra forma, porque no tienen la sesión de la bolsa (y las divisas, ni volumen).
# Las acciones, como siempre (`confluencia("")`). Los índices conservan la ruptura de las 09:30, que también es su apertura clave.
#  - `ruptura_canal`: E1 es la ruptura de las 20 velas anteriores en todos los marcos, no la del rango de 09:30–09:44 NY.
#  - `vwap_dia_propio`: el VWAP de 5m, 15m y 1h vuelve a empezar con el día de su vela diaria (00:00 UTC en criptos,
#    00:00 de Londres en divisas, la apertura de su sesión en índices y materias primas: las 18:00 NY del día anterior en
#    índices, metales y energía), no a medianoche de NY.
#  - `sesion_dia_propio`: lo que se movió en la sesión (parte del flujo) se cuenta desde que empieza ese mismo día.
#  - `rvol_por_tipo_dia`: el volumen relativo compara cada vela con las del mismo tipo de día (entre semana o fin de semana).
#  - `voto_volumen`: E5 vota (sin volumen real, solo repetiría el impulso que ya mira E2).
#  - `flujo_cmf`: el CMF entra en el flujo (sin volumen real solo dice dónde cierran las velas, como el RSI y el %B).
_CONFLUENCIA_BASE = {
    "ruptura_canal": False, "vwap_dia_propio": False, "sesion_dia_propio": False, "rvol_por_tipo_dia": False, "voto_volumen": True, "flujo_cmf": True,
}
_CONFLUENCIA = {
    CRIPTO: {"ruptura_canal": True, "vwap_dia_propio": True, "sesion_dia_propio": True, "rvol_por_tipo_dia": True},
    DIVISA: {"ruptura_canal": True, "vwap_dia_propio": True, "sesion_dia_propio": True, "voto_volumen": False, "flujo_cmf": False},
    INDICE: {"vwap_dia_propio": True, "sesion_dia_propio": True},
}
# Materias primas (todas sus clases): a las 09:30 no abren, así que su ruptura es la del canal.
_CONFLUENCIA_MATERIA = {"ruptura_canal": True, "vwap_dia_propio": True, "sesion_dia_propio": True}


def confluencia(cls: str) -> dict[str, bool]:
    """Cómo se calcula la confluencia en esa clase (ver arriba)."""
    propia = _CONFLUENCIA_MATERIA if es_futuro(cls) and cls != INDICE else _CONFLUENCIA.get(cls, {})
    return {**_CONFLUENCIA_BASE, **propia}


def dias_de(indice: pd.DatetimeIndex, cls: str):
    """El día de la vela diaria de cada vela, como `dia_de`: en su zona en criptos (UTC) y divisas (Londres); en índices y
    materias primas, desde que abre su sesión (la tarde anterior en algunos); en las acciones, el de NY."""
    if not isinstance(indice, pd.DatetimeIndex) or not (es_futuro(cls) or cls in _ZONA):
        return indice.date
    con_zona = indice if indice.tz is not None else indice.tz_localize(_NY)
    if es_futuro(cls):
        antes = pd.Timedelta(minutes=min(0, _SESION[cls][0]))
        return (con_zona.tz_convert(_NY).tz_localize(None) - antes).date
    return con_zona.tz_convert(_ZONA[cls]).date


def es_materia(ticker: str) -> bool:
    return str(ticker or "").strip().upper() in MATERIAS


def abre(dia: pd.Timestamp, cls: str) -> bool:
    """¿Se mueve ese día? Las criptos, siempre; las divisas, de lunes a viernes; los futuros, además, menos los festivos de la bolsa."""
    if es_futuro(cls):
        return dia.weekday() < 5 and not sesion_bolsa.festivo(dia)
    return cls == CRIPTO or dia.weekday() < 5


def dia_de(ahora, cls: str) -> pd.Timestamp:
    """El día de la vela diaria que se está formando, con la hora 00:00 de NY que llevan las publicadas."""
    if es_futuro(cls):  # El de algunos empieza la tarde anterior.
        antes = pd.Timedelta(minutes=min(0, _SESION[cls][0]))
        return pd.Timestamp((pd.Timestamp(ahora).tz_convert(_NY).tz_localize(None) - antes).date(), tz=_NY)
    return pd.Timestamp(pd.Timestamp(ahora).tz_convert(_ZONA[cls]).date(), tz=_NY)


def sesion_dia(dia: pd.Timestamp, cls: str) -> tuple[pd.Timestamp, pd.Timestamp]:
    """Cuándo empieza y acaba (hora NY) la vela diaria de ese día."""
    if es_futuro(cls):
        # Si la bolsa cierra antes, como mucho hasta esa hora.
        d, cierra = pd.Timestamp(dia.date()), sesion_bolsa.hora_cierre(dia)
        abre_min, cierra_min, _ = _SESION[cls]
        if cierra < sesion_bolsa.CIERRE_NORMAL:
            cierra_min = min(cierra_min, cierra.hour * 60 + cierra.minute)
        return (d + pd.Timedelta(minutes=abre_min)).tz_localize(_NY), (d + pd.Timedelta(minutes=cierra_min)).tz_localize(_NY)
    ini = pd.Timestamp(dia.date(), tz=_ZONA[cls])
    return ini.tz_convert(_NY), (ini + pd.DateOffset(days=1)).tz_convert(_NY)


def descansa(ahora, cls: str) -> bool:
    """¿Está parado ese mercado? Las divisas, del viernes a las 17:00 al domingo a las 17:00 (NY); los futuros,
    además, fuera de su horario de cada día y los festivos; las criptos, nunca."""
    if es_futuro(cls):
        dia = dia_de(ahora, cls)
        ini, fin = sesion_dia(dia, cls)
        t = pd.Timestamp(ahora)
        if not abre(dia, cls) or not ini <= t < fin:
            return True
        pausa = _SESION[cls][2]
        if pausa is None:
            return False
        d = pd.Timestamp(dia.date())
        a, b = ((d + pd.Timedelta(minutes=m)).tz_localize(_NY) for m in pausa)
        return bool(a <= t < b)
    if cls != DIVISA:
        return False
    t = pd.Timestamp(ahora).tz_convert(_NY)
    d, h = t.weekday(), t.hour
    return d == 5 or (d == 4 and h >= 17) or (d == 6 and h < 17)


def ultimo_abierto(ahora, cls: str) -> pd.Timestamp:
    """Ahora mismo, o el último momento en que ese mercado estuvo abierto (las divisas, el viernes a las 16:55)."""
    t = pd.Timestamp(ahora).tz_convert(_NY)
    if not descansa(t, cls):
        return t
    viernes = t.normalize() - pd.DateOffset(days=(t.weekday() - 4) % 7)
    return viernes + pd.Timedelta(hours=16, minutes=55)


def _hhmm(minutos: int) -> str:
    return f"{minutos % 1440 // 60:02d}:{minutos % 60:02d}"


def horario_texto(cls: str) -> str:
    """Cuándo para ese mercado."""
    if es_futuro(cls) and cls != INDICE:
        a, c, pausa = _SESION[cls]
        if cls == MATERIA:
            return "Los metales y la energía paran cada día de 17:00 a 18:00 (hora NY), del viernes a las 17:00 al domingo a las 18:00 y los festivos de la bolsa."
        tramo = f"de {_hhmm(a)} a {_hhmm(c)}" + (f", con una pausa de {_hhmm(pausa[0])} a {_hhmm(pausa[1])}" if pausa else "")
        dias = "de domingo a viernes" if a < 0 else "de lunes a viernes"
        return f"Este mercado abre {tramo} (hora NY), {dias}, menos los festivos de la bolsa."
    if cls == INDICE:
        return "Los índices paran cada día de 17:00 a 18:00 (hora NY), del viernes a las 17:00 al domingo a las 18:00 y los festivos de la bolsa."
    return "Las divisas cierran del viernes a las 17:00 al domingo a las 17:00 (hora NY)."


def parado_texto(cls: str) -> str:
    """Por qué no hay vela en curso."""
    return "Este mercado está cerrado hasta el domingo por la tarde." if not es_futuro(cls) else f"Mercado cerrado. {horario_texto(cls)}"


# --- Velas -------------------------------------------------------------------------------------------------------------

_HASTA_LAS_24 = {DIVISA: pd.Timedelta(hours=7), **{c: pd.Timedelta(minutes=-s[0]) for c, s in _SESION.items()}}
_RETRASO = pd.Timedelta(minutes=10)
_CINCO = pd.Timedelta(minutes=5)


def hora_de_datos(df_5m: pd.DataFrame, ahora, cls: str):
    """La hora a la que van sus velas de Yahoo: la de ahora, menos en los futuros, que llegan con hasta 10 minutos de retraso.

    Sin esto, una vela de 15m que por reloj ya cerró se evaluaría con solo sus primeros minutos."""
    if not es_futuro(cls) or ahora is None or df_5m is None or df_5m.empty:
        return ahora
    t, ultima = pd.Timestamp(ahora).tz_convert(_NY), df_5m.index[-1].tz_convert(_NY)
    return t if t < ultima + _CINCO else max(ultima, t - _RETRASO)


def _a_reloj(idx, cls: str):
    """Hora sin zona en la que empiezan sus velas de 4h a las 00:00: la de UTC en criptos y, en los demás, la de NY contada
    desde que empieza su día: las 17:00 en divisas y, en los futuros, su apertura (como en TradingView)."""
    if cls == CRIPTO:
        return idx.tz_convert("UTC").tz_localize(None)
    return idx.tz_convert(_NY).tz_localize(None) + _HASTA_LAS_24[cls]


def _de_reloj(idx, cls: str):
    if cls == CRIPTO:
        return idx.tz_localize("UTC").tz_convert(_NY)
    return (idx - _HASTA_LAS_24[cls]).tz_localize(_NY, ambiguous=True, nonexistent="shift_forward") \
        if isinstance(idx, pd.Timestamp) else \
        (idx - _HASTA_LAS_24[cls]).tz_localize(_NY, ambiguous=[True] * len(idx), nonexistent="shift_forward")


def inicio_bloque(t, minutos: int, cls: str) -> pd.Timestamp:
    """Cuándo empezó la vela de esa duración que contiene ese momento: a las horas en punto, las 24 horas."""
    t = pd.Timestamp(t).tz_convert(_NY)
    if minutos < 240:
        return t.tz_convert("UTC").floor(f"{minutos}min").tz_convert(_NY)
    return _de_reloj(_a_reloj(t, cls).floor("240min"), cls)


def fin_bloque(inicio, minutos: int, cls: str) -> pd.Timestamp:
    """Cuándo cierra la vela que empieza ahí."""
    ini = pd.Timestamp(inicio).tz_convert(_NY)
    fin = ini + pd.Timedelta(minutes=minutos) if minutos < 240 else _de_reloj(_a_reloj(ini, cls) + pd.Timedelta(hours=4), cls)
    if es_futuro(cls):  # La última del día acaba cuando paran.
        cierra = sesion_dia(dia_de(ini, cls), cls)[1]
        return cierra if ini < cierra < fin else fin
    return fin


def remuestrear(df: pd.DataFrame, minutos: int, cls: str) -> pd.DataFrame:
    """Velas más largas a partir de las de 5m, alineadas con `inicio_bloque`."""
    if df is None or df.empty:
        return pd.DataFrame()
    if minutos < 240:
        grupos = df.index.tz_convert("UTC").floor(f"{minutos}min").tz_convert(_NY)
    else:
        grupos = _de_reloj(_a_reloj(df.index, cls).floor("240min"), cls)
    res = df.groupby(grupos).agg({"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"})
    res.index.name = df.index.name
    return res.dropna(subset=["Open", "High", "Low", "Close"])


def diarias(df: pd.DataFrame, cls: str) -> pd.DataFrame:
    """Velas diarias a partir de otras más cortas, para el futuro del que Yahoo no da las suyas (el cacao)."""
    if df is None or df.empty:
        return pd.DataFrame()
    res = df.groupby([dia_de(t, cls) for t in df.index]).agg({"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"})
    return res[[abre(d, cls) for d in res.index]].dropna(subset=["Open", "High", "Low", "Close"])


def con_volumen(df: pd.DataFrame, cls: str) -> pd.DataFrame:
    """Yahoo no da volumen de las divisas: cada vela cuenta igual, y así el VWAP es el precio medio y no el de ahora."""
    return df.assign(Volume=1.0) if cls == DIVISA and not df.empty else df


# --- Precios y cantidades ----------------------------------------------------------------------------------------------

LOTE = 100_000
MICRO = 1_000  # 0.01 lotes, lo mínimo que se opera
APALANCAMIENTO = 30.0  # si no se ha elegido otro en 💼 Gestión de Riesgo


def monedas(ticker: str) -> tuple[str, str]:
    """(lo que compras, en qué se paga). «USDJPY=X» y «JPY=X» → ("USD", "JPY"); una acción → (ella, "USD"); «MAIZ» → en "USX", centavos."""
    tk = str(ticker or "").strip().upper()
    cls = clase(tk)
    if cls == CRIPTO:
        base, _, paga = tk.rpartition("-")
        return base, paga
    if cls == DIVISA:
        par = tk[:-2]
        return (par[:3], par[3:]) if len(par) == 6 else ("USD", par)
    return tk, MATERIAS[tk][4] if tk in MATERIAS else "USD"


def decimales(precio, ticker: str) -> int:
    """Con cuántos decimales van los precios: 2 en la bolsa; en criptos y divisas, los que hacen falta."""
    cls = clase(ticker)
    if not cls:
        return 2
    p = abs(float(precio or 0.0))
    if es_futuro(cls):
        return MATERIAS[str(ticker).strip().upper()][2] if cls != INDICE else 2
    if cls == DIVISA:
        return 3 if p >= 20 else 5
    if p >= 1000 or p == 0 or not math.isfinite(p):
        return 2
    return 4 if p >= 1 else min(12, 4 - math.floor(math.log10(p)))


def redondear(precio, ticker: str) -> float:
    return round(float(precio), decimales(precio, ticker))


def exacto(precio, ticker: str) -> float:
    """Un precio tal como se guarda: 4 decimales en la bolsa; en criptos y divisas, sin perder los que tenga."""
    return round(float(precio), 12 if clase(ticker) else 4)


def paso_precio(precio, ticker: str) -> float:
    """Lo mínimo que puede cambiar su precio (un centavo en la bolsa)."""
    return 10.0 ** -decimales(precio, ticker)


def tolerancia(precio, ticker: str, bolsa: float = 1e-4) -> float:
    """Hasta cuánto se consideran iguales dos precios de ese activo."""
    return paso_precio(precio, ticker) / 2 if clase(ticker) else bolsa


def texto(precio, ticker: str, como=None) -> str:
    """«$123.45»; las divisas, los índices y lo que va en centavos, sin «$»: su precio no son dólares. `como`: con los decimales de ese precio (una distancia)."""
    d = decimales(precio if como is None else como, ticker)
    signo = "" if clase(ticker) in (DIVISA, INDICE) or monedas(ticker)[1] != "USD" else "$"
    return f"{signo}{float(precio):,.{d}f}"


def con_fracciones(ticker: str, permitir: bool) -> bool:
    """¿Se puede comprar menos de una unidad? Las criptos y los futuros, siempre; las divisas van por lotes; las acciones, si lo permites."""
    cls = clase(ticker)
    return cls == CRIPTO or es_futuro(cls) or (bool(permitir) and not cls)


def redondear_cantidad(cantidad, ticker: str) -> float:
    return round(float(cantidad), 8 if clase(ticker) == CRIPTO else 4)


def caben(cantidad: float, ticker: str, permitir: bool) -> float:
    """La mayor cantidad que se puede comprar sin pasar de esa: micro lotes, fracciones o acciones enteras.

    En los índices, 1 unidad gana o pierde $1 por punto, como 1 contrato de los CFD; en las materias primas es 1 onza, 1 barril…
    Van de 0.01 en 0.01."""
    if es_futuro(clase(ticker)):
        return math.floor(cantidad * 100.0 + 1e-9) / 100.0
    if clase(ticker) == DIVISA:
        return float(math.floor(cantidad / MICRO + 1e-9) * MICRO)
    if clase(ticker) == CRIPTO:
        paso = 100.0 if cantidad >= 100.0 else 1e4 if cantidad >= 1.0 else 1e6
        return math.floor(cantidad * paso + 1e-9) / paso
    if permitir:
        paso = 100.0 if cantidad >= 1.0 else 10000.0
        return math.floor(cantidad * paso + 1e-9) / paso
    return float(math.floor(cantidad + 1e-9))


def tolerancia_cantidad(ticker: str) -> float:
    """Hasta cuánto se consideran iguales dos cantidades de ese activo (0.001 BTC no es un redondeo)."""
    return 1e-9 if clase(ticker) == CRIPTO else 1e-3


def unidades(cantidad, ticker: str) -> float:
    """Cuántos trozos mínimos son: micro lotes en divisas, acciones en la bolsa."""
    return float(cantidad) / MICRO if clase(ticker) == DIVISA else float(cantidad)


def repartir(total: float, pcts, ticker: str, resto: int = 0) -> list[float]:
    """Una cantidad de criptos en partes; lo que sobra al redondear va a la parte `resto`."""
    partes = [caben(total * p / 100.0, ticker, True) for p in pcts]
    partes[resto] = redondear_cantidad(partes[resto] + total - sum(partes), ticker)
    return partes


def unidad(ticker: str) -> str:
    """Cómo se llama lo que se compra: «oz», «barriles» o el propio nombre («BTC», «NAS100»)."""
    tk = str(ticker or "").strip().upper()
    return MATERIAS[tk][3] if tk in MATERIAS else monedas(tk)[0]


def acciones_texto(cantidad, ticker: str, numero: str) -> str:
    """«12 acc.» (con ese número ya escrito), «0.10 lotes» o «0.0571 BTC»."""
    return cantidad_texto(cantidad, ticker) if clase(ticker) else f"{numero} acc."


def cantidad_texto(cantidad, ticker: str) -> str:
    """«0.10 lotes», «0.0571 BTC» o «2.5 oz»."""
    n = float(cantidad)
    if clase(ticker) == DIVISA:
        lotes = f"{n / LOTE:,.4f}".rstrip("0")
        entero, _, dec = lotes.partition(".")
        return f"{entero}.{dec.ljust(2, '0')} lotes"
    return f"{n:,.{8 if abs(n) < 1e4 else 2}f}".rstrip("0").rstrip(".") + f" {unidad(ticker)}"


def sin_montos_fijos(cfg: dict, ticker: str) -> dict:
    """Los ajustes del Stop para ese activo: el piso y el delta puestos en «$» son dólares por acción, que en una cripto o una
    divisa no tienen sentido ($0.10 en el EURUSD son 1.000 pips), así que ahí no cuentan."""
    if not clase(ticker):
        return cfg
    cfg = dict(cfg)
    if cfg.get("tipo_piso_sl") == "$":
        cfg.update({k: 0.0 for k in ("piso_sl_pct", "piso_sl_valor") if k in cfg}, tipo_piso_sl="%")
    if cfg.get("tipo_delta_sl") == "$":
        cfg.update(tipo_delta_sl="%", delta_sl_valor=0.0, delta_sl_pct=0.0)
    return cfg


# --- Dinero ------------------------------------------------------------------------------------------------------------

def _ruta_cambios():
    from nucleo import motor_estado

    return motor_estado.carpeta_comun() / "cambio_monedas.json"


_CAMBIOS: dict = {"firma": None, "valores": {}}


def _leer_cambios() -> dict[str, float]:
    """Cuántos dólares vale cada moneda, según las últimas velas descargadas."""
    ruta = _ruta_cambios()
    try:
        firma = (str(ruta), ruta.stat().st_mtime_ns)
    except OSError:
        return {}
    if _CAMBIOS["firma"] != firma:
        try:
            datos = json.loads(ruta.read_text(encoding="utf-8"))
            _CAMBIOS["valores"] = {str(k): float(v) for k, v in datos.items() if float(v) > 0}
            _CAMBIOS["firma"] = firma
        except (OSError, ValueError, AttributeError, TypeError):
            return dict(_CAMBIOS["valores"])
    return _CAMBIOS["valores"]


def cambios() -> dict[str, float]:
    return dict(_leer_cambios())


def en_portafolio(ticker: str) -> bool:
    """¿Puede ir en un portafolio? Ahí los pesos son dinero puesto en cada activo, y en una divisa solo se pone el margen."""
    return not clase(ticker) or (clase(ticker) == CRIPTO and monedas(ticker)[1] == "USD")


def guardar_cambios(datos_mtf: dict) -> None:
    """Apunta el cambio a dólares de las monedas que hay entre los activos descargados."""
    nuevos: dict[str, float] = {}
    for tk, marcos in (datos_mtf or {}).items():
        if clase(tk) != DIVISA or not isinstance(marcos, dict):
            continue
        df = next((d for d in (marcos.get("5m"), marcos.get("1D")) if isinstance(d, pd.DataFrame) and not d.empty), None)
        base, paga = monedas(tk)
        if df is None or "USD" not in (base, paga):
            continue
        cierre = float(df["Close"].iloc[-1])
        if cierre > 0 and math.isfinite(cierre):
            nuevos[paga if base == "USD" else base] = 1.0 / cierre if base == "USD" else cierre
    if not nuevos:
        return
    from escritura_atomica import escribir_texto_atomico

    antes = _leer_cambios()
    if any(antes.get(k) != v for k, v in nuevos.items()):
        escribir_texto_atomico(_ruta_cambios(), json.dumps({**antes, **nuevos}))


def para_el_cambio(tickers) -> list[str]:
    """Las divisas que hay que descargar para pasar a dólares lo que se gana en esos activos (EURGBP necesita GBPUSD)."""
    salida = []
    for tk in tickers:
        if not clase(tk):
            continue
        base, paga = monedas(tk)
        if "USD" not in (base, paga) and paga != "USX":
            salida.append(f"{paga}USD=X" if paga in ("EUR", "GBP", "AUD", "NZD") else f"USD{paga}=X")
    return list(dict.fromkeys(salida))


def cambio(ticker: str, precio) -> float | None:
    """Cuántos dólares es 1 de la moneda en la que se paga ese activo. None si aún no se sabe."""
    if not clase(ticker):
        return 1.0
    base, paga = monedas(ticker)
    if paga in ("USD", "USX"):
        return 1.0 if paga == "USD" else 0.01
    p = float(precio or 0.0)
    if base == "USD":
        return 1.0 / p if p > 0 else None
    return _leer_cambios().get(paga)


def ganado(ticker: str, diferencia: float, cantidad: float, precio) -> float:
    """Los dólares que son esa diferencia de precio (ya con su signo) en esa cantidad, al cambio de ahora."""
    c = cambio(ticker, precio)
    if c is None:
        raise ValueError(f"Aún no se sabe a cuánto está el {monedas(ticker)[1]} en dólares. Espera un minuto y vuelve a probar.")
    return diferencia * cantidad * c


def ocupa(ticker: str, precio, cantidad, apalancamiento=None, *, orden=None) -> float:
    """Los dólares de tu capital que retiene esa posición: su valor o, con apalancamiento, el margen.
    `apalancamiento`: el de 💼 Gestión de Riesgo para las divisas (las demás no lo usan); `orden`: el elegido para esta
    operación, que vale para cualquier activo y manda sobre el otro."""
    valor = float(precio) * float(cantidad) * (cambio(ticker, precio) or 1.0)
    if orden:
        return valor / max(1.0, float(orden))
    return valor / max(1.0, float(apalancamiento or APALANCAMIENTO)) if clase(ticker) == DIVISA else valor


def apalancamiento_de(ticker: str, elegido=None, divisas=None) -> float:
    """⚖️ El apalancamiento de una orden: el elegido o, si no, el de las divisas en ellas y ×1 en lo demás."""
    try:
        v = float(elegido) if elegido is not None else 0.0
    except (TypeError, ValueError):
        v = 0.0
    if v >= 1.0:
        return v
    return float(divisas or APALANCAMIENTO) if clase(ticker) == DIVISA else 1.0


def ocupa_posicion(pos: dict) -> float:
    # Una divisa siempre lleva el suyo guardado; lo demás, solo si se abrió con apalancamiento.
    return ocupa(pos.get("ticker"), pos.get("precio_entrada") or 0.0, pos.get("cantidad") or 0.0, pos.get("apalancamiento"), orden=pos.get("apalancamiento"))
