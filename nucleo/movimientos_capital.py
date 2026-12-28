"""💵 Depósitos, retiros y ajustes de la cuenta (`<carpeta del motor>/movimientos_capital.json`).

El capital ya no se escribe a mano: un ajuste («✏️ Corregir») apunta la diferencia con el que había (`monto`, siempre
positivo, y `baja` si lo bajó), para que todo cambio que no venga de una operación quede en el registro.

Se hacen desde 💼 Gestión de Riesgo: cambian el capital al momento (`config_escritura.sumar_al_capital`) y quedan apuntados
con su fecha, para el Diario y para la curva del capital, que los nombra en vez de «metiste o ajustaste». No cuentan como
ganancia: `capital_cuenta.crecimiento` ya deja fuera todo lo que cambia el capital entre dos cierres. Borrar uno lo deshace
(devuelve o quita ese dinero). Sin Streamlit.

📝 Lo que cambió el capital sin que nadie lo apuntara (de antes de esta función, o una comisión) sale en `sin_apuntar`, y
`apuntar` lo deja escrito como depósito, retiro o corrección sin tocar el capital (`apuntado`: borrarlo tampoco lo toca).

🔄 Un reinicio (`reiniciar`, `tipo: reinicio`, con el `capital` que se puso) empieza la cuenta de cero: desde el último, la
curva del Diario, su tarjeta «Capital», el SPY, el capital inicial y lo que falta por apuntar solo cuentan los cierres de
después (`reinicio`, `tras_reinicio`). Las operaciones de antes siguen en el Diario. Borrarlo lo deshace, como los demás.
Puede ser desde un momento del pasado (`desde`; `ts` es cuándo se hizo): la diferencia con el capital que había entonces
(`capital_en`) mueve el de ahora y, en la curva, cuenta desde el principio, como una corrección.
"""
from __future__ import annotations

from datetime import datetime
import json
import threading
import uuid

import pandas as pd

from escritura_atomica import escribir_texto_atomico
from nucleo import motor_estado
from positions_manager import TZ_NY

TIPOS = ("deposito", "retiro", "ajuste", "reinicio")
_LOCK = threading.Lock()


def _ruta():
    return motor_estado.carpeta_motor() / "movimientos_capital.json"


def _instante(texto) -> pd.Timestamp | None:
    try:
        ts = pd.Timestamp(str(texto or ""))
    except (ValueError, TypeError):
        return None
    if pd.isna(ts):
        return None
    return ts.tz_localize(TZ_NY) if ts.tzinfo is None else ts.tz_convert(TZ_NY)


def valido(m) -> bool:
    try:
        return (
            isinstance(m, dict)
            and bool(str(m.get("id") or ""))
            and m.get("tipo") in TIPOS
            # Un reinicio puede dejar el capital como estaba.
            and (float(m.get("monto")) > 0 or (m.get("tipo") == "reinicio" and float(m.get("monto")) == 0))
            and _instante(m.get("ts")) is not None
        )
    except (TypeError, ValueError):
        return False


def listar() -> list[dict]:
    """Todos, del más antiguo al más reciente."""
    try:
        datos = json.loads(_ruta().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    lista = [m for m in datos if valido(m)] if isinstance(datos, list) else []
    return sorted(lista, key=lambda m: _instante(m["ts"]))


def _guardar(lista: list[dict]) -> None:
    escribir_texto_atomico(_ruta(), json.dumps(lista, ensure_ascii=False, indent=1))


def con_signo(m: dict) -> float:
    """Lo que movió el capital: positivo un depósito o un ajuste hacia arriba, negativo un retiro o un ajuste hacia abajo.
    Un reinicio encadenado, nada: lo que cambió ya está en el capital que guardaron los cierres."""
    if m.get("tipo") == "reinicio" and m.get("encadenado"):
        return 0.0
    sube = m["tipo"] == "deposito" or (m["tipo"] in ("ajuste", "reinicio") and not m.get("baja"))
    return round(float(m["monto"]) * (1 if sube else -1), 2)


def _mover(delta: float) -> tuple[float, float]:
    from nucleo import capital_cuenta, config_escritura

    if capital_cuenta.capital_actual() + delta < 1.0:
        raise ValueError("El capital no puede quedar por debajo de $1.")
    return config_escritura.sumar_al_capital(delta)


def registrar(tipo: str, monto: float, nota: str = "") -> dict:
    """Mete o saca ese dinero del capital y lo apunta. ValueError si no se puede."""
    if tipo not in ("deposito", "retiro"):
        raise ValueError("Elige depósito o retiro.")
    monto = round(float(monto), 2)
    if not monto > 0:
        raise ValueError("Escribe una cantidad mayor que 0.")
    with _LOCK:
        try:
            antes, despues = _mover(monto if tipo == "deposito" else -monto)
        except ValueError as exc:
            raise ValueError("No puedes sacar más de lo que tienes: el capital no puede quedar por debajo de $1.") from exc
        m = {
            "id": uuid.uuid4().hex[:12],
            "ts": datetime.now(TZ_NY).isoformat(timespec="seconds"),
            "tipo": tipo,
            "monto": monto,
            "nota": str(nota or "").strip()[:200],
            "antes": antes,
            "despues": despues,
        }
        _guardar([*listar(), m])
    return m


def corregir(capital: float, nota: str = "", inicial: bool = False) -> dict:
    """✏️ Pone el capital en ese valor y apunta la diferencia como ajuste. ValueError si no se puede o ya es ese.
    `inicial`: cambia con cuánto empezó la cuenta (`fijar_inicial`), así que cuenta desde el principio (`al_principio`)."""
    capital = round(float(capital), 2)
    if capital < 1.0:
        raise ValueError("El capital tiene que ser de al menos $1.")
    with _LOCK:
        from nucleo import config_escritura

        delta = round(capital - _capital(), 2)
        if abs(delta) < 0.005:
            raise ValueError("Tu capital ya es ese.")
        antes, despues = config_escritura.sumar_al_capital(delta)
        m = {
            "id": uuid.uuid4().hex[:12],
            "ts": datetime.now(TZ_NY).isoformat(timespec="seconds"),
            "tipo": "ajuste",
            "monto": abs(delta),
            "baja": delta < 0,
            "nota": str(nota or "").strip()[:200],
            "antes": antes,
            "despues": despues,
            **({"inicial": True} if inicial else {}),
        }
        _guardar([*listar(), m])
    return m


def capital_en(instante) -> float:
    """💰 El capital que había en ese momento: el de tras el último cierre real de antes más lo movido hasta entonces (sin
    cierres antes, el de antes del primero menos lo movido después). No sabe de cambios que nadie apuntó."""
    from nucleo import capital_cuenta
    from positions_manager import PositionManager

    t = _instante(instante)
    if t is None:
        raise ValueError("Esa fecha y hora no se entiende.")
    lista = capital_cuenta.anotados(PositionManager.cargar_posiciones())
    previos = [p for p in lista if _instante(p[capital_cuenta.CLAVE]["ts"]) <= t]
    if previos:
        desde = previos[-1][capital_cuenta.CLAVE]["ts"]
        return round(capital_cuenta.despues(previos[-1]) + sum(con_signo(m) for m in entre(desde, t)), 2)
    siguiente = lista[0][capital_cuenta.CLAVE] if lista else None
    base = float(siguiente["antes"]) if siguiente else capital_cuenta.capital_actual()
    return round(base - sum(con_signo(m) for m in entre(t, siguiente["ts"] if siguiente else None)), 2)


def _encadenar(corte: pd.Timestamp, capital: float, movs: list[dict], posiciones: list[dict]) -> float:
    """Pone `capital` en `corte` y recalcula desde ahí el capital que guardó cada cierre de después, con lo que dejó cada uno
    y los movimientos apuntados entre medias. Devuelve el capital que queda ahora; ValueError si alguno baja de $1."""
    from nucleo import capital_cuenta

    clave = capital_cuenta.CLAVE

    def entre_movs(a, b) -> float:
        return sum(con_signo(m) for m in movs if (t := _instante(m["ts"])) is not None and t > a and (b is None or t <= b))

    valor, previo = round(float(capital), 2), corte
    for p in capital_cuenta.anotados(posiciones):
        ts = _instante(p[clave]["ts"])
        if ts is None or ts <= corte:
            continue
        antes = round(valor + entre_movs(previo, ts), 2)
        if antes < 1.0:
            raise ValueError("Con ese capital, alguno de tus cierres de después habría quedado por debajo de $1.")
        p[clave] = {**p[clave], "antes": antes}
        valor, previo = capital_cuenta.despues(p), ts
    return round(valor + entre_movs(previo, None), 2)


def lo_de_despues(instante) -> float:
    """🔄 Lo que cambió la cuenta desde ese momento hasta ahora (cierres y movimientos apuntados, sin los reinicios): con un
    reinicio desde ahí con X, el capital de ahora queda en X más esto."""
    from positions_manager import PositionManager

    corte = _instante(instante)
    if corte is None:
        raise ValueError("Esa fecha y hora no se entiende.")
    posiciones = PositionManager.cargar_posiciones()
    return round(_encadenar(corte, 1_000_000.0, [m for m in listar() if m["tipo"] != "reinicio"], posiciones) - 1_000_000.0, 2)


def reiniciar(capital: float, nota: str = "", desde: str | None = None) -> dict:
    """🔄 Empieza la cuenta de cero con ese capital, ahora o desde un momento del pasado (`desde`). Desde el pasado, ese es el
    capital que había entonces (el «Inicio» de la curva): el que guardó cada cierre de después se recalcula a partir de él,
    con lo que dejaron y los movimientos apuntados, y el de ahora queda en lo que sale. Sustituye a los reinicios de antes,
    que no dejan fila (solo aplican sus cambios). ValueError, sin tocar nada, si no se puede."""
    from nucleo import capital_cuenta, config_escritura
    from positions_manager import PositionManager

    capital = round(float(capital), 2)
    if capital < 1.0:
        raise ValueError("El capital tiene que ser de al menos $1.")
    ahora = datetime.now(TZ_NY)
    corte = _instante(desde) if desde else None
    if desde and corte is None:
        raise ValueError("Esa fecha y hora no se entiende.")
    if corte is not None and corte >= pd.Timestamp(ahora):
        raise ValueError("El punto de reinicio tiene que ser del pasado.")
    with PositionManager.bloqueo_posiciones(), _LOCK:
        movs = [m for m in listar() if m["tipo"] != "reinicio"]
        posiciones = PositionManager.cargar_posiciones()
        nuevo = _encadenar(corte, capital, movs, posiciones) if corte is not None else capital
        if nuevo < 1.0:
            raise ValueError(f"Con ese capital te quedarían ${nuevo:,.2f} ahora: tiene que ser al menos $1.")
        delta = round(nuevo - capital_cuenta.capital_actual(), 2)
        antes, despues = config_escritura.sumar_al_capital(delta) if abs(delta) >= 0.005 else (_capital(), _capital())
        if corte is not None:
            PositionManager.guardar_posiciones(posiciones)
        m = {
            "id": uuid.uuid4().hex[:12],
            "ts": ahora.isoformat(timespec="seconds"),
            **({"desde": corte.isoformat(timespec="seconds")} if corte is not None else {}),
            "tipo": "reinicio",
            "monto": abs(delta) if abs(delta) >= 0.005 else 0.0,
            "baja": delta < 0,
            "capital": capital,
            "nota": str(nota or "").strip()[:200],
            "antes": antes,
            "despues": despues,
            # Los cierres ya parten de su capital: no se suma a la curva desde el principio.
            "encadenado": True,
        }
        _guardar([*movs, m])
    return m


def reinicio() -> dict | None:
    """🔄 El último reinicio de la cuenta, o None."""
    return next((m for m in reversed(listar()) if m["tipo"] == "reinicio"), None)


def tras_reinicio(ops: list[dict] | None) -> list[dict]:
    """🔄 Los cierres de después del último reinicio (todos si no hubo): por la hora a la que guardaron su capital o, si no
    la tienen, por la de salida."""
    m = reinicio()
    if m is None:
        return list(ops or [])
    from nucleo import capital_cuenta

    corte = _instante(m.get("desde") or m["ts"])
    salida = []
    for p in ops or []:
        ts = _instante((p.get(capital_cuenta.CLAVE) or {}).get("ts") or p.get("salida_ts"))
        if ts is not None and ts > corte:
            salida.append(p)
    return salida


def al_principio(m: dict) -> bool:
    """Si el movimiento cuenta desde el principio en la curva del Diario y en el SPY (sin salto en su fecha): un reinicio
    desde el pasado o un cambio del capital inicial. Un depósito, un retiro o una corrección mueven el capital en su fecha."""
    return (m.get("tipo") == "reinicio" and not m.get("encadenado")) or (m.get("tipo") == "ajuste" and bool(m.get("inicial")))


def capital_inicial() -> float:
    """🏁 Con cuánto empezó la cuenta: el «Inicio» de la curva del Diario sin filtros, el capital que había antes del primer
    cierre real más lo que cuenta desde el principio (`al_principio`: un reinicio desde el pasado o un cambio del capital
    inicial); las demás correcciones mueven el capital en su fecha. Sin cierres, el de ahora."""
    from nucleo import capital_cuenta
    from positions_manager import PositionManager

    lista = capital_cuenta.anotados(tras_reinicio(PositionManager.cargar_posiciones()))
    if not lista:
        return round(capital_cuenta.capital_actual(), 2)
    primero = lista[0][capital_cuenta.CLAVE]
    correcciones = sum(con_signo(m) for m in entre(primero["ts"], None) if al_principio(m))
    return round(float(primero["antes"]) + correcciones, 2)


def fijar_inicial(inicial: float, nota: str = "") -> dict:
    """🏁 Cambia con cuánto empezó la cuenta: apunta una corrección («✏️ Corregir») por la diferencia, que mueve igual el
    capital de ahora y toda la curva. ValueError si ya es ese o el de ahora quedaría por debajo de $1."""
    inicial = round(float(inicial), 2)
    if inicial < 1.0:
        raise ValueError("El capital inicial tiene que ser de al menos $1.")
    delta = round(inicial - capital_inicial(), 2)
    if abs(delta) < 0.005:
        raise ValueError("La cuenta ya empezó con ese capital.")
    ahora = round(_capital() + delta, 2)
    if ahora < 1.0:
        raise ValueError(f"Con ese capital inicial te quedarían ${ahora:,.2f} ahora: tiene que ser al menos $1.")
    return corregir(ahora, nota or f"Capital inicial: ${inicial:,.2f}", inicial=True)


def sin_apuntar() -> list[dict]:
    """📝 Cada vez que el capital cambió sin que lo explique una operación ni un movimiento apuntado.

    [{desde, hasta, monto, fecha}]: entre dos cierres reales (`desde`, la hora del anterior; `hasta`, la del siguiente, o None
    tras el último, hasta el capital de ahora) y `monto`, lo que falta por explicar (con signo)."""
    from nucleo import capital_cuenta
    from positions_manager import PositionManager

    # 🔄 Desde el último reinicio: lo de antes ya no cuenta para la cuenta nueva.
    lista = capital_cuenta.anotados(tras_reinicio(PositionManager.cargar_posiciones()))
    huecos = []
    for i, p in enumerate(lista):
        desde = p[capital_cuenta.CLAVE]["ts"]
        siguiente = lista[i + 1] if i + 1 < len(lista) else None
        hasta = siguiente[capital_cuenta.CLAVE]["ts"] if siguiente else None
        llega = siguiente[capital_cuenta.CLAVE]["antes"] if siguiente else capital_cuenta.capital_actual()
        movido = float(llega) - capital_cuenta.despues(p) - sum(con_signo(m) for m in entre(desde, hasta))
        if abs(movido) >= 0.005 and _hueco_ts(desde, hasta) is not None:
            huecos.append({"desde": str(desde), "hasta": str(hasta) if hasta else None, "monto": round(movido, 2), "fecha": str(desde)[:10]})
    return huecos


def _hueco_ts(desde, hasta) -> str | None:
    """Dónde se apunta lo de un hueco: justo después del cierre anterior (no se sabe cuándo fue), si cabe antes del siguiente."""
    a = _instante(desde)
    if a is None:
        return None
    ts = a + pd.Timedelta(milliseconds=1)
    b = _instante(hasta) if hasta else None
    if b is not None and ts > b:
        return None
    return ts.isoformat()


def apuntar(desde: str, tipo: str, nota: str = "") -> dict:
    """📝 Apunta lo que falta por explicar tras el cierre de `desde` como depósito, retiro o corrección, sin tocar el capital.

    ValueError si ya no falta nada ahí o el tipo no encaja con el signo (un depósito sube, un retiro baja).
    `tipo` «nada»: no pasó nada (`descartar`)."""
    if tipo == "nada":
        return descartar(desde)
    if tipo not in ("deposito", "retiro", "ajuste"):
        raise ValueError("Elige depósito, retiro o corrección.")
    with _LOCK:
        hueco = next((h for h in sin_apuntar() if h["desde"] == str(desde)), None)
        if hueco is None:
            raise ValueError("Ese cambio del capital ya está explicado.")
        monto = hueco["monto"]
        if (tipo == "deposito" and monto < 0) or (tipo == "retiro" and monto > 0):
            raise ValueError("El capital bajó: apúntalo como retiro o corrección." if monto < 0 else "El capital subió: apúntalo como depósito o corrección.")
        m = {
            "id": uuid.uuid4().hex[:12],
            "ts": _hueco_ts(hueco["desde"], hueco["hasta"]),
            "tipo": tipo,
            "monto": abs(monto),
            **({"baja": monto < 0} if tipo == "ajuste" else {}),
            "nota": str(nota or "").strip()[:200],
            # Ya estaba en el capital: ni apuntarlo ni borrarlo lo mueve.
            "apuntado": True,
        }
        _guardar([*listar(), m])
    return m


def descartar(desde: str) -> dict:
    """🧹 Lo que falta por explicar entre dos cierres no pasó (un capital mal guardado en los cierres de después): se quita
    del capital que guardaron esos cierres, sin tocar el capital de ahora. Lo que deje sin explicar tras el último cierre
    sale como su propio hueco (o se anula con el que ya había). Tras el último cierre, en cambio, lo que no pasó es el
    cambio del capital de ahora: se deshace (el capital vuelve a lo que dejó ese cierre). ValueError si ya no está."""
    from nucleo import capital_cuenta
    from positions_manager import PositionManager

    clave = capital_cuenta.CLAVE
    with PositionManager.bloqueo_posiciones(), _LOCK:
        hueco = next((h for h in sin_apuntar() if h["desde"] == str(desde)), None)
        if hueco is None:
            raise ValueError("Ese cambio del capital ya está explicado.")
        if not hueco["hasta"]:
            _mover(-hueco["monto"])
            return {"tipo": "nada", "monto": hueco["monto"], "desde": hueco["desde"]}
        posiciones = PositionManager.cargar_posiciones()
        corte = _instante(hueco["hasta"])
        despues = [p for p in capital_cuenta.anotados(posiciones) if (_instante(p[clave]["ts"]) or corte) >= corte]
        if any(round(float(p[clave]["antes"]) - hueco["monto"], 2) < 1.0 for p in despues):
            raise ValueError("Quitarlo dejaría el capital de algún cierre por debajo de $1.")
        for p in despues:
            p[clave] = {**p[clave], "antes": round(float(p[clave]["antes"]) - hueco["monto"], 2)}
        PositionManager.guardar_posiciones(posiciones)
    return {"tipo": "nada", "monto": hueco["monto"], "desde": hueco["desde"]}


def borrar(ident: str) -> dict:
    """Lo quita y deshace lo que movió del capital, como si no hubiera pasado: también en el capital que guardaron los
    cierres de después (`capital_cierre`), para que no quede un hueco sin explicar entre ellos (`sin_apuntar`). KeyError
    si no está; ValueError si dejaría el capital sin dinero."""
    from nucleo import capital_cuenta
    from positions_manager import PositionManager

    clave = capital_cuenta.CLAVE
    # Primero las posiciones y luego los movimientos, en el mismo orden que al deshacer una importación.
    with PositionManager.bloqueo_posiciones(), _LOCK:
        lista = listar()
        m = next((x for x in lista if x["id"] == ident), None)
        if m is None:
            raise KeyError(ident)
        sin_dinero = ValueError(
            f"No se puede borrar: deshacerlo dejaría el capital por debajo de $1 (te quedan ${_capital():,.2f})."
        )
        posiciones, despues, delta = PositionManager.cargar_posiciones(), [], -con_signo(m)
        if not m.get("apuntado") and (cuando := _instante(m["ts"])) is not None:
            despues = [p for p in capital_cuenta.anotados(posiciones) if (_instante(p[clave]["ts"]) or cuando) > cuando]
        if any(round(float(p[clave]["antes"]) + delta, 2) < 1.0 for p in despues):
            raise sin_dinero
        try:
            if not m.get("apuntado"):
                _mover(delta)
        except ValueError as exc:
            raise sin_dinero from exc
        for p in despues:
            p[clave] = {**p[clave], "antes": round(float(p[clave]["antes"]) + delta, 2)}
        if despues:
            PositionManager.guardar_posiciones(posiciones)
        _guardar([x for x in lista if x["id"] != ident])
    return m


def _capital() -> float:
    from nucleo import capital_cuenta

    return capital_cuenta.capital_actual()


def nota(ident: str, texto: str) -> dict:
    with _LOCK:
        lista = listar()
        m = next((x for x in lista if x["id"] == ident), None)
        if m is None:
            raise KeyError(ident)
        m["nota"] = str(texto or "").strip()[:200]
        _guardar(lista)
    return m


def importar(llegan: list[dict]) -> list[str]:
    """Añade los que no estén (por id) sin tocar el capital: el capital viaja aparte. Devuelve los ids añadidos."""
    with _LOCK:
        lista = listar()
        hay = {m["id"] for m in lista}
        nuevos = [dict(m) for m in llegan if valido(m) and m["id"] not in hay]
        if nuevos:
            _guardar([*lista, *nuevos])
    return [m["id"] for m in nuevos]


def quitar(*ids: str) -> None:
    """Los quita sin tocar el capital (deshacer una importación)."""
    if not ids:
        return
    with _LOCK:
        quedan = [m for m in listar() if m["id"] not in set(ids)]
        _guardar(quedan)


def entre(desde, hasta) -> list[dict]:
    """Los de después de `desde` (sin él; None = desde siempre) hasta `hasta` (incluido; None = hasta ahora)."""
    a, b = _instante(desde) if desde else None, _instante(hasta) if hasta else None
    return [m for m in listar() if (a is None or _instante(m["ts"]) > a) and (b is None or _instante(m["ts"]) <= b)]
