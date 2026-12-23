"""💰 Capital de la cuenta: cada cierre real guarda el que había en 💼 Gestión de Riesgo y le suma su resultado.

En la operación cerrada queda `capital_cierre = {"antes": capital al cerrar, "ts": cuándo se anotó}`. Con eso se sabe cuánto
creció la cuenta operando: si el capital de un cierre no es el que dejó el anterior, la diferencia la metiste, la sacaste o
la ajustaste tú (comisiones, por ejemplo) y no cuenta como ganancia. Las ficticias nunca tocan el capital, y al borrar una
operación del Diario se elige si se resta. Lo borrado se apunta en `capital_borradas.json` (carpeta del motor), para saber si
hay que sumarlo si vuelve en una importación.
"""
from __future__ import annotations

import copy
from datetime import datetime, timedelta
import json

import pandas as pd

from escritura_atomica import escribir_texto_atomico
from nucleo import motor_estado
from nucleo.diario_metricas import unir_parciales
from positions_manager import TZ_NY, PositionManager

CLAVE = "capital_cierre"
CENTAVO = 0.005


def _pnl(p: dict) -> float:
    return float(p.get("pnl_usd_realizado") or 0.0)


def despues(p: dict) -> float:
    return round(p[CLAVE]["antes"] + _pnl(p), 2)


def _cuenta(p: dict) -> bool:
    """Cierre real con resultado: los únicos que mueven el capital."""
    return (
        str(p.get("estado", "")).upper() == "CERRADA" and not p.get("ficticia") and p.get("pnl_usd_realizado") is not None
    )


def _instante(texto) -> pd.Timestamp:
    ts = pd.Timestamp(str(texto or "") or "1970-01-01")
    return ts.tz_localize(TZ_NY) if ts.tzinfo is None else ts.tz_convert(TZ_NY)


def anotados(ops: list[dict] | None) -> list[dict]:
    """Cierres reales con su capital guardado, en el orden en que se anotaron."""
    return sorted((p for p in ops or [] if _cuenta(p) and p.get(CLAVE)), key=lambda p: _instante(p[CLAVE]["ts"]))


def sin_anotar(ops: list[dict] | None) -> list[dict]:
    """Cierres reales anteriores a esta función, por hora de salida."""
    return sorted((p for p in ops or [] if _cuenta(p) and not p.get(CLAVE)), key=lambda p: _instante(p.get("salida_ts")))


def _capital_config() -> float:
    from nucleo import config_persistencia

    return float((config_persistencia.cargar_configuracion() or {}).get("capital") or 0.0)


def _sumar_a_config(delta: float) -> tuple[float, float]:
    from nucleo import config_escritura

    return config_escritura.sumar_al_capital(delta)


def al_cerrar(cerradas: list[dict] | None) -> float | None:
    """Anota el capital en esos cierres y les suma el resultado. Devuelve el capital que queda; None si no cambia nada."""
    with PositionManager.bloqueo_posiciones():
        ids = [str(c.get("id")) for c in cerradas or []]
        posiciones = PositionManager.cargar_posiciones()
        por_id = {p["id"]: p for p in posiciones}
        reales = [por_id[i] for i in ids if i in por_id and _cuenta(por_id[i]) and not por_id[i].get(CLAVE)]
        if not reales:
            return None
        antes, final = _sumar_a_config(sum(_pnl(p) for p in reales))
        ahora = datetime.now(TZ_NY)
        for i, p in enumerate(reales):
            p[CLAVE] = {"antes": round(antes, 2), "ts": (ahora + timedelta(microseconds=i)).isoformat(timespec="microseconds")}
            antes = max(1.0, antes + _pnl(p))
        PositionManager.guardar_posiciones(posiciones)
        return final


def al_corregir_resultado(pos_id: str, pnl_anterior: float | None) -> float | None:
    """Tras corregir el precio de salida: pasa la diferencia a los cierres siguientes y al capital."""
    with PositionManager.bloqueo_posiciones():
        posiciones = PositionManager.cargar_posiciones()
        lista = anotados(posiciones)
        i = next((n for n, p in enumerate(lista) if p["id"] == pos_id), None)
        if i is None:
            return None
        delta = round(_pnl(lista[i]) - float(pnl_anterior or 0.0), 2)
        if abs(delta) < CENTAVO:
            return None
        for p in lista[i + 1 :]:
            p[CLAVE] = {**p[CLAVE], "antes": round(p[CLAVE]["antes"] + delta, 2)}
        PositionManager.guardar_posiciones(posiciones)
        return _sumar_a_config(delta)[1]


def _usd(p: dict) -> float:
    return round(_pnl(p), 2)


def _mover(ops: list[dict], usd: float) -> bool:
    """Suma `usd` al capital que guardan esos cierres; False, sin tocar nada, si alguno quedaría por debajo de $1."""
    nuevos = [round(p[CLAVE]["antes"] + usd, 2) for p in ops]
    if min(nuevos, default=1.0) < 1.0:
        return False
    for p, antes in zip(ops, nuevos):
        p[CLAVE] = {**p[CLAVE], "antes": antes}
    return True


def _ruta_borradas():
    return motor_estado.carpeta_motor() / "capital_borradas.json"


def borradas() -> list[dict]:
    """Cierres reales borrados del Diario, en el orden en que se borraron: {id, usd, restada, borrada, ts,
    tras_anterior, hasta_siguiente}.

    `restada`: si se restó de tu capital; `borrada`: cuándo se borró; `ts`: None si no guardaba su capital. `tras_anterior` y
    `hasta_siguiente`: lo que metiste o sacaste justo antes y después de ese cierre (None si no se sabe)."""
    try:
        lista = json.loads(_ruta_borradas().read_text(encoding="utf-8"))
        return [t for t in lista if isinstance(t["id"], str) and isinstance(t["usd"], (int, float))]
    except (OSError, ValueError, TypeError, KeyError):
        return []


def _guardar_borradas(lista: list[dict]) -> None:
    escribir_texto_atomico(_ruta_borradas(), json.dumps(lista[-5000:], ensure_ascii=False))


def olvidar_borradas() -> None:
    """Al poner el capital de otra instancia ya no se sabe si las cuenta."""
    if borradas():
        _guardar_borradas([])


def eliminar_cerradas(pos_ids: list[str], *, restar: bool) -> tuple[int, float | None]:
    """🧹 Borra operaciones cerradas del Diario. Devuelve (cuántas, capital que queda si cambió).

    Con `restar`, lo que ganaron o perdieron sale de tu capital y del que guardan los cierres siguientes. Si no, tu capital lo
    sigue contando y lo que cambia es el del principio: en los dos casos la curva queda seguida."""
    with PositionManager.bloqueo_posiciones():
        posiciones = PositionManager.cargar_posiciones()
        van = {p["id"] for p in posiciones if p["id"] in set(pos_ids) and _cuenta(p)}
        capital = queda = _capital_config()
        apuntadas = [t for t in borradas() if t["id"] not in van]
        for p in sorted((p for p in posiciones if p["id"] in van), key=_hora_cierre):
            apunte = _quitar(posiciones, p, queda, restar)
            queda = round(queda - (_usd(p) if restar else 0.0), 2)
            if apunte:
                apuntadas.append(apunte)
        if queda < 1.0:
            raise ValueError(_SIN_CAPITAL)
        if van:
            PositionManager.guardar_posiciones(posiciones)
            _guardar_borradas(apuntadas)
        n = len(van) + PositionManager.eliminar_posiciones_cerradas(pos_ids)
        if abs(queda - capital) < CENTAVO:
            return n, None
        return n, _sumar_a_config(queda - capital)[1]


_SIN_CAPITAL = "Restarlas dejaría tu capital por debajo de $1: elige «No cambiar mi capital» o corrígelo en 💼 Gestión de Riesgo."


def _quitar(posiciones: list[dict], p: dict, capital: float, restar: bool) -> dict | None:
    """Saca un cierre de la lista y encaja los demás. Devuelve lo que hay que recordar de él."""
    lista, usd = anotados(posiciones), _usd(p)
    apunte = {"id": p["id"], "usd": usd, "restada": restar, "borrada": datetime.now(TZ_NY).isoformat()}
    apunte.update(ts=None, tras_anterior=None, hasta_siguiente=None)
    posiciones.remove(p)
    if not p.get(CLAVE):  # Anterior a esta función: todos los anotados son posteriores.
        if restar and not _mover(lista, -usd):
            raise ValueError(_SIN_CAPITAL)
        return apunte
    i = next(n for n, x in enumerate(lista) if x is p)
    apunte["ts"] = p[CLAVE]["ts"]
    if i:
        apunte["tras_anterior"] = round(p[CLAVE]["antes"] - despues(lista[i - 1]), 2)
    siguiente = lista[i + 1][CLAVE]["antes"] if i + 1 < len(lista) else capital
    apunte["hasta_siguiente"] = round(siguiente - despues(p), 2)
    if restar:
        if not _mover(lista[i + 1 :], -usd):
            raise ValueError(_SIN_CAPITAL)
    elif not _mover(lista[:i], usd):
        return None
    return apunte


def _devolver(posiciones: list[dict], p: dict, apunte: dict, capital: float, sumar: bool) -> bool:
    """Lo contrario de `_quitar`: pone `p` donde estaba y encaja `posiciones` (sin él). `capital`: el que queda después.

    False si con ese capital las cuentas no salen: `p` se queda sin capital anotado."""
    lista, usd = anotados(posiciones), _usd(p)
    p.pop(CLAVE, None)
    posiciones.append(p)
    if not apunte["ts"]:
        return not sumar or _mover(lista, usd)
    ts = _instante(apunte["ts"])
    previos = [x for x in lista if _instante(x[CLAVE]["ts"]) < ts]
    siguientes = lista[len(previos) :]
    if not (_mover(siguientes, usd) if sumar else _mover(previos, -usd)):
        return False
    if previos and apunte["tras_anterior"] is not None:
        antes = despues(previos[-1]) + apunte["tras_anterior"]
    else:
        antes = (siguientes[0][CLAVE]["antes"] if siguientes else capital) - (apunte["hasta_siguiente"] or 0.0) - usd
    if antes < 1.0:
        _mover(siguientes, -usd) if sumar else _mover(previos, usd)
        return False
    p[CLAVE] = {"antes": round(antes, 2), "ts": apunte["ts"]}
    return True


def recordadas(llegan: list[dict]) -> list[dict]:
    """De las que borraste del Diario, las que llegan con el mismo resultado."""
    suyos = {p["id"]: _usd(p) for p in llegan if _cuenta(p)}
    return [t for t in borradas() if t["id"] in suyos and abs(suyos[t["id"]] - t["usd"]) < CENTAVO]


def con_las_recordadas(propias: list[dict], llegan: list[dict], apuntes: list[dict], capital: float) -> tuple[list[dict], float]:
    """Cómo quedarían las de aquí y el capital con las borradas de vuelta en su sitio (en copia)."""
    base, por_id = copy.deepcopy(propias), {p["id"]: p for p in llegan}
    for t in reversed(apuntes):
        capital += t["usd"] if t["restada"] else 0.0
        _devolver(base, copy.deepcopy(por_id[t["id"]]), t, capital, t["restada"])
    return base, round(capital, 2)


def cierres_que_entran(llegan: dict[str, dict], mias: dict[str, dict]) -> list[dict]:
    """📦 De una operación importada, los cierres reales que aquí aún no estaban cerrados."""
    return [p for i, p in llegan.items() if _cuenta(p) and (mias.get(i) or {}).get("estado") != "CERRADA"]


def _hora_cierre(p: dict) -> pd.Timestamp:
    return _instante((p.get(CLAVE) or {}).get("ts") or p.get("salida_ts"))


def ya_contados(
    propias: list[dict], llegan: list[dict], archivo: list[dict], capital: float, *, misma_cuenta: bool
) -> dict[str, float | None]:
    """📦 De los cierres que llegan, los que tu capital ya cuenta: borrarlos del Diario no lo baja, así que al recuperarlos no
    hay que sumarlos ni mover la curva. {id: capital que tenían al cerrar, o None si es el que dejó el anterior}.

    Se reconocen porque el archivo trae el mismo capital que hay aquí (`misma_cuenta`), porque en el `archivo` van antes de un
    cierre que aquí sigue con el mismo capital, porque llenan justo el hueco que dejaron, o porque terminan en el capital con
    el que empieza el siguiente (el último, en el de ahora)."""
    propios, viejos = anotados(propias), sin_anotar(propias)
    tope = _instante(viejos[-1].get("salida_ts")) if viejos else None
    faltan = sorted((p for p in llegan if _cuenta(p) and (tope is None or _hora_cierre(p) > tope)), key=_hora_cierre)
    aqui = {p["id"]: (p[CLAVE]["antes"], _usd(p)) for p in propios}
    comunes = [_hora_cierre(p) for p in anotados(archivo) if aqui.get(p["id"]) == (p[CLAVE]["antes"], _usd(p))]
    contados: dict[str, float | None] = {
        p["id"]: p[CLAVE]["antes"]
        for p in faltan
        if p.get(CLAVE) and (misma_cuenta or (comunes and _hora_cierre(p) < max(comunes)))
    }
    faltan = [p for p in faltan if p["id"] not in contados]
    izq = None
    for propio in [*propios, None]:
        n = len(faltan) if propio is None else sum(_hora_cierre(p) < _hora_cierre(propio) for p in faltan)
        tramo, faltan = faltan[:n], faltan[n:]
        der = capital if propio is None else propio[CLAVE]["antes"]
        if tramo and (izq is None or abs(der - izq) >= CENTAVO):
            contados.update(_contados_en(tramo, izq, der))
        izq = None if propio is None else despues(propio)
    return contados


def quiza_contados(propias: list[dict], llegan: list[dict], archivo: list[dict]) -> set[str]:
    """📦 De los que llegan, los que en el archivo van antes de un cierre que también está aquí: casi seguro los borraste del
    Diario, aunque los capitales ya no coincidan. No se propone sumarlos."""
    aqui = {p["id"] for p in propias if _cuenta(p)}
    comunes = [_hora_cierre(p) for p in archivo if p["id"] in aqui and _cuenta(p)]
    return {p["id"] for p in llegan if comunes and _cuenta(p) and _hora_cierre(p) < max(comunes)}


def _contados_en(tramo: list[dict], izq: float | None, der: float) -> dict[str, float | None]:
    """Los de ese hueco, entre el capital que dejó el cierre anterior (None si no hay) y el del siguiente."""
    suyo = {p["id"]: p[CLAVE]["antes"] for p in tramo if p.get(CLAVE)}
    enlaza = len(suyo) == len(tramo) and abs(despues(tramo[-1]) - der) < CENTAVO
    if enlaza and (izq is None or abs(suyo[tramo[0]["id"]] - izq) < CENTAVO):
        return dict(suyo)  # Los mismos de aquí, con lo que metiste o sacaste entre ellos.
    for n in range(len(tramo), 0, -1) if izq is not None else ():
        if abs(der - izq - sum(_usd(p) for p in tramo[:n])) < CENTAVO:
            return dict.fromkeys(p["id"] for p in tramo[:n])
    contados: dict[str, float | None] = {}
    for p in reversed(tramo):
        if p["id"] not in suyo or abs(despues(p) - der) >= CENTAVO:
            break
        contados[p["id"]] = der = suyo[p["id"]]
    return contados


def encajar_importados(
    posiciones: list[dict], ids: set[str], *, sumar: bool, contados: dict[str, float | None], apuntes: list[dict]
) -> set[str]:
    """📦 Cierres de otra instancia: de allí solo cuenta lo que ganaron o perdieron, y el capital se calcula con el de aquí.

    Cada uno entra en su fecha y mueve el que guardaron los de después. Con `sumar` su resultado pasa a tu capital; si no, el
    capital de hoy ya los contaba y lo que baja es el del principio. Los `contados` (`ya_contados`) vuelven a su sitio sin mover
    nada, y los que borraste del Diario (`apuntes` de `recordadas`), deshaciendo lo que hizo el borrado: solo suman si se
    restaron. Si aquí quedan cierres antiguos sin capital anotado, los que llegan de esas fechas esperan con ellos a la pregunta
    del Diario (`rellenar`). Cambia `posiciones` (las guarda quien llama). Devuelve los que encajan: si con ese capital las
    cuentas no salen, los demás se quedan sin capital anotado."""
    por_id = {p["id"]: p for p in posiciones if p["id"] in ids and _cuenta(p)}
    encajan: set[str] = set()
    if apuntes:
        base, capital, extra = [p for p in posiciones if p["id"] not in ids], _capital_config(), 0.0
        for t in reversed(apuntes):
            suma = sumar and t["restada"]
            extra += t["usd"] if suma else 0.0
            if _devolver(base, por_id[t["id"]], t, capital + extra, suma):
                encajan.add(t["id"])
        ids = ids - {t["id"] for t in apuntes}
        if abs(extra) >= CENTAVO:
            _sumar_a_config(extra)
    llegan = [p for i, p in por_id.items() if i in ids]
    if not llegan:
        return encajan
    propios = anotados([p for p in posiciones if p["id"] not in ids])
    viejos = sin_anotar([p for p in posiciones if p["id"] not in ids])
    total = round(sum(_usd(p) for p in llegan if p["id"] not in contados), 2)
    cuando = {p["id"]: _hora_cierre(p) for p in llegan}
    corrido = 0.0 if sumar else -total
    if viejos:
        tope = _instante(viejos[-1].get("salida_ts"))
        for p in llegan:
            if cuando[p["id"]] <= tope:
                p.pop(CLAVE, None)
                cuando.pop(p["id"])
                corrido += _usd(p)
    con_capital = [p for p in llegan if p["id"] in cuando]
    orden = sorted([*propios, *con_capital], key=lambda p: cuando.get(p["id"]) or _instante(p[CLAVE]["ts"]))
    fijos = {**{p["id"]: p[CLAVE]["antes"] for p in propios}, **{i: v for i, v in contados.items() if v is not None}}
    previo = next((fijos[p["id"]] for p in orden if p["id"] in fijos), _capital_config()) + corrido
    antes: list[float] = []
    for p in orden:
        antes.append(round(fijos[p["id"]] + corrido if p["id"] in fijos else previo, 2))
        if p["id"] in cuando and p["id"] not in contados:
            corrido += _usd(p)
        previo = antes[-1] + _usd(p)
    cuadra = min(antes, default=1.0) >= 1.0
    for p, valor in zip(orden, antes):
        if cuadra:
            p[CLAVE] = {"antes": valor, "ts": (p.get(CLAVE) or {}).get("ts") or cuando[p["id"]].isoformat()}
        elif p["id"] in cuando:
            p.pop(CLAVE, None)
    if sumar and abs(total) >= CENTAVO:
        _sumar_a_config(total)
    return encajan | ({p["id"] for p in llegan} if cuadra else set())


def descuadre(posiciones: list[dict]) -> float | None:
    """Capital de hoy menos el que dejó el último cierre anotado: no cambia al cerrar ni al corregir, solo si lo tocas a mano."""
    lista = anotados(posiciones)
    return round(_capital_config() - despues(lista[-1]), 2) if lista else None


def cambiado_a_mano(posiciones: list[dict], datos: dict) -> bool:
    """📦 Si tocaste el capital después de importar, sin contar lo que lo movieron los cierres y los borrados del Diario."""
    if datos["descuadre"] is not None and descuadre(posiciones) == datos["descuadre"]:
        return False
    corte = _instante(datos["desde"])
    esperado = datos["queda"] + sum(_usd(p) for p in anotados(posiciones) if _instante(p[CLAVE]["ts"]) > corte)
    for t in borradas():
        if _instante(t["borrada"]) > corte:
            de_despues = bool(t["ts"]) and _instante(t["ts"]) > corte
            esperado += t["usd"] * (de_despues - t["restada"])
    return abs(_capital_config() - esperado) >= CENTAVO


def al_deshacer_importacion(
    posiciones: list[dict], cierres: list[tuple[str, float, bool]], sumado: float, datos: dict, *, a_mano: bool
) -> bool:
    """📦 Quita del capital lo que trajo una importación; lo que dejaron los cierres de después se queda.

    `cierres`: (ts, resultado, si se sumó) de los que se van; `sumado`: lo que pasaron al capital; `datos`: capital que dejó la
    importación (`queda`), cuándo (`desde`) y lo que hay que devolver si se puso el del archivo (`vuelve`). False
    si lo cambiaste tú después (`a_mano`): el de hoy no se toca."""
    corte, ya_contaban = _instante(datos["desde"]), sum(usd for _, usd, suma in cierres if not suma)
    delta = round(datos["vuelve"] - sumado, 2)
    lista = [(p, _instante(p[CLAVE]["ts"])) for p in anotados(posiciones)]
    movido = abs(delta) < CENTAVO or not a_mano
    for p, ts in lista:
        if ts > corte:
            cambio = delta if movido else 0.0
        else:
            cambio = ya_contaban - sum(usd for t, usd, _ in cierres if _instante(t) < ts)
        if abs(cambio) >= CENTAVO:
            p[CLAVE] = {**p[CLAVE], "antes": round(max(1.0, p[CLAVE]["antes"] + cambio), 2)}
    if movido and abs(delta) >= CENTAVO:
        _sumar_a_config(delta)
    return movido


def deshacer_borradas(cierres: list[tuple[str, str, float, bool]]) -> tuple[list[tuple[str, float, bool]], float]:
    """📦 De una operación importada que borraste después: lo que hay que quitar al deshacer, como en `al_deshacer_importacion`,
    y cuánto del capital. Si se restó al borrarla, o no se había sumado, ya no queda nada suyo."""
    apuntadas = borradas()
    por_id = {t["id"]: t for t in apuntadas}
    fuera, sumado = [], 0.0
    for pid, ts, usd, suma in cierres:
        t = por_id.get(pid)
        if t and (t["restada"] or not suma):
            continue
        if t:
            ts, t["restada"] = "1970-01-01", True  # Al borrarla, los de antes pasaron a contarla también.
        fuera.append((ts, usd, suma))
        sumado += usd if suma else 0.0
    if any(pid in por_id for pid, *_ in cierres):
        _guardar_borradas(apuntadas)
    return fuera, sumado


def corregir_capital(pos_id: str, valor: float) -> float | None:
    """✏️ Corrige el capital que había en un cierre.

    El mismo error lo arrastran los cierres siguientes que partían de él, y el capital actual si también viene de ahí: se
    corrigen juntos. Un cierre posterior con otro capital puesto a mano corta la cadena. Devuelve el capital actual si cambió."""
    valor = round(float(valor), 2)
    if not 1.0 <= valor <= 50_000_000.0:
        raise ValueError("El capital al cerrar debe estar entre $1 y $50,000,000.")
    with PositionManager.bloqueo_posiciones():
        posiciones = PositionManager.cargar_posiciones()
        p = next((x for x in posiciones if x["id"] == pos_id), None)
        if p is None or not _cuenta(p):
            raise ValueError("Solo las operaciones reales cerradas guardan el capital.")
        if not p.get(CLAVE):
            p[CLAVE] = {"antes": valor, "ts": _instante(p.get("salida_ts")).isoformat()}
            PositionManager.guardar_posiciones(posiciones)
            return None
        delta = round(valor - p[CLAVE]["antes"], 2)
        if abs(delta) < CENTAVO:
            return None
        lista = anotados(posiciones)
        esperado = despues(p)
        p[CLAVE] = {**p[CLAVE], "antes": valor}
        for q in lista[next(n for n, x in enumerate(lista) if x is p) + 1 :]:
            if abs(q[CLAVE]["antes"] - esperado) >= CENTAVO:
                esperado = None
                break
            esperado = despues(q)
            q[CLAVE] = {**q[CLAVE], "antes": round(q[CLAVE]["antes"] + delta, 2)}
        PositionManager.guardar_posiciones(posiciones)
        if esperado is None or abs(_capital_config() - esperado) >= CENTAVO:
            return None
        return _sumar_a_config(delta)[1]


def pendiente_de_rellenar(ops: list[dict] | None, capital: float) -> dict | None:
    """Datos para preguntar una sola vez por los cierres anteriores a esta función; None si no hay."""
    faltan = sin_anotar(ops)
    if not faltan:
        return None
    ultima = max(unir_parciales(faltan), key=lambda p: _instante(p.get("salida_ts")))
    con = anotados(ops)
    return {
        "n": len(faltan),
        "capital": round(con[0][CLAVE]["antes"] if con else float(capital), 2),
        "ticker": str(ultima.get("ticker", "")).upper(),
        "pnl": round(_pnl(ultima), 2),
    }


def rellenar(incluye_ultimo: bool) -> tuple[int, float]:
    """Deduce hacia atrás el capital de los cierres anteriores a esta función. Devuelve (cuántos, capital actual).

    `incluye_ultimo`: si tu capital ya cuenta el resultado de la última de esas operaciones; si no, se le suma ahora."""
    with PositionManager.bloqueo_posiciones():
        posiciones = PositionManager.cargar_posiciones()
        capital = _capital_config()
        datos = pendiente_de_rellenar(posiciones, capital)
        if datos is None:
            raise ValueError("Todos tus cierres ya tienen su capital guardado.")
        extra = 0.0 if incluye_ultimo else datos["pnl"]
        queda = datos["capital"] + extra
        faltan = sin_anotar(posiciones)
        if any(queda - sum(_pnl(p) for p in faltan[n:]) < 1.0 for n in range(len(faltan))):
            raise ValueError("Con ese capital las cuentas no cuadran: corrige primero tu capital en Gestión de Riesgo.")
        for p in anotados(posiciones):
            p[CLAVE] = {**p[CLAVE], "antes": round(p[CLAVE]["antes"] + extra, 2)}
        for n in range(len(faltan) - 1, -1, -1):
            p = faltan[n]
            antes = round(queda - _pnl(p), 2)
            ts = _instante(p.get("salida_ts")) + pd.Timedelta(microseconds=n)
            p[CLAVE] = {"antes": antes, "ts": ts.isoformat(timespec="microseconds")}
            queda = antes
        PositionManager.guardar_posiciones(posiciones)
        if abs(extra) >= CENTAVO:
            capital = _sumar_a_config(extra)[1]
        return len(faltan), capital


def crecimiento(ops: list[dict] | None, periodo: list[dict] | None, capital_actual: float | None = None) -> dict | None:
    """Cómo creció la cuenta con los cierres de `periodo` (parte de `ops`); None si ninguno guarda su capital.

    {inicio, fin, pct, movimientos, puntos}: `movimientos` es el dinero que metiste, sacaste o ajustaste, y `puntos`, cada
    cierre con lo que moviste desde el anterior de la lista. `capital_actual`: el de ahora, si el periodo llega hasta hoy."""
    ids = {p["id"] for p in periodo or []}
    puntos, factor, previo, movido = [], 1.0, None, 0.0
    for p in anotados(ops):
        antes = p[CLAVE]["antes"]
        if puntos:
            movido += antes - previo
        if p["id"] in ids:
            puntos.append((p, round(movido, 2)))
            movido = 0.0
            factor *= 1.0 + _pnl(p) / antes
        previo = despues(p)
    if not puntos:
        return None
    movimientos = sum(m for _, m in puntos)
    fin = despues(puntos[-1][0])
    if capital_actual is not None:
        fin = round(float(capital_actual), 2)
        movimientos += fin - previo
    return {
        "inicio": puntos[0][0][CLAVE]["antes"],
        "fin": fin,
        "pct": (factor - 1.0) * 100.0,
        "movimientos": round(movimientos, 2),
        "puntos": puntos,
    }
