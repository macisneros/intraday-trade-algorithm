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


def _queda(antes: float, pnl: float) -> float:
    """Capital tras un cierre: una pérdida mayor que la cuenta la deja en $1 (`config_escritura.sumar_al_capital`)."""
    return max(1.0, round(antes + pnl, 2))


def despues(p: dict) -> float:
    return _queda(p[CLAVE]["antes"], _pnl(p))


def efecto(p: dict) -> float:
    """Lo que ese cierre movió de verdad el capital."""
    return round(despues(p) - p[CLAVE]["antes"], 2) if p.get(CLAVE) else _usd(p)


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


def capital_actual() -> float:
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
        antes = queda = capital_actual()
        ahora = datetime.now(TZ_NY)
        for i, p in enumerate(reales):
            p[CLAVE] = {"antes": round(queda, 2), "ts": (ahora + timedelta(microseconds=i)).isoformat(timespec="microseconds")}
            queda = max(1.0, queda + _pnl(p))
        final = _sumar_a_config(queda - antes)[1]
        PositionManager.guardar_posiciones(posiciones)
        return final


_SIN_CUENTAS = "Con esa corrección tu capital habría quedado por debajo de $1 en algún momento: revisa el número. No se ha cambiado nada."


def _reencadenar(cierres: list[dict], movido: list[float]) -> float:
    """Recalcula los cierres que siguen al primero, que es el corregido. `movido`: lo que metiste o sacaste después de cada uno,
    que no cambia. Devuelve el capital que queda; ValueError, sin tocar nada, si no salen las cuentas."""
    queda, nuevos = despues(cierres[0]), []
    for p, usd in zip(cierres[1:], movido):
        nuevos.append(round(queda + usd, 2))
        queda = _queda(nuevos[-1], _pnl(p))
    final = round(queda + movido[-1], 2)
    if min([*nuevos, final]) < 1.0:
        raise ValueError(_SIN_CUENTAS)
    for p, antes in zip(cierres[1:], nuevos):
        p[CLAVE] = {**p[CLAVE], "antes": antes}
    return final


def al_corregir_resultado(pos_id: str, pnl_anterior: float | None) -> float | None:
    """Tras corregir el precio de salida: pasa la diferencia a los cierres siguientes y al capital."""
    with PositionManager.bloqueo_posiciones():
        posiciones = PositionManager.cargar_posiciones()
        lista = anotados(posiciones)
        i = next((n for n, p in enumerate(lista) if p["id"] == pos_id), None)
        if i is None:
            return None
        quedaba = _queda(lista[i][CLAVE]["antes"], float(pnl_anterior or 0.0))
        if abs(despues(lista[i]) - quedaba) < CENTAVO:
            return None
        cierres, capital = lista[i:], capital_actual()
        quedaban = [quedaba, *(despues(p) for p in cierres[1:])]
        habia = [*(p[CLAVE]["antes"] for p in cierres[1:]), capital]
        final = _reencadenar(cierres, [round(a - q, 2) for a, q in zip(habia, quedaban)])
        PositionManager.guardar_posiciones(posiciones)
        return _sumar_a_config(final - capital)[1]


def al_mover_cierre(pos_id: str, salida_ts: str) -> None:
    """📅 Tras cambiar la hora de salida de un cierre: pasa a su sitio en el orden de los cierres y se recalcula el capital
    que guardó cada uno desde ahí, con lo que movieron las operaciones y los depósitos, retiros y correcciones entre medias.
    Lo que no explicaba nada sigue con el cierre que tenía detrás (el de él pasa a su siguiente), así que el capital de
    ahora y la suma de todo no cambian. ValueError, sin tocar nada, si algún cierre quedaría por debajo de $1."""
    from nucleo import movimientos_capital

    def movs(a, b) -> float:
        return sum(movimientos_capital.con_signo(m) for m in movimientos_capital.entre(a, b))

    with PositionManager.bloqueo_posiciones():
        posiciones = PositionManager.cargar_posiciones()
        lista = anotados(posiciones)
        x = next((p for p in lista if p["id"] == pos_id), None)
        if x is None:
            return
        # Lo que no explica nada antes de cada cierre; el primero, todo su capital menos lo apuntado antes.
        sin_explicar: dict[str, float] = {}
        for k, p in enumerate(lista):
            previo = lista[k - 1] if k else None
            base = despues(previo) if previo else 0.0
            sin_explicar[p["id"]] = p[CLAVE]["antes"] - base - movs(previo[CLAVE]["ts"] if previo else None, p[CLAVE]["ts"])
        i = lista.index(x)
        if i + 1 < len(lista):
            sin_explicar[lista[i + 1]["id"]] += sin_explicar[x["id"]]
        sin_explicar[x["id"]] = 0.0
        resto = [p for p in lista if p is not x]
        nueva_ts = _instante(salida_ts)
        # Junto a otros de la misma hora, detrás de ellos.
        j = sum(1 for p in resto if _instante(p[CLAVE]["ts"]) <= nueva_ts)
        nuevo = [*resto[:j], x, *resto[j:]]
        if nuevo[0] is x and lista[0] is not x:
            # El primero lleva todo el capital de partida: pasa a él.
            sin_explicar[x["id"]], sin_explicar[lista[0]["id"]] = sin_explicar[lista[0]["id"]], 0.0
        x_ts = nueva_ts
        while any(_instante(p[CLAVE]["ts"]) == x_ts for p in resto):
            x_ts += pd.Timedelta(microseconds=1)
        antes_de = {p["id"]: p[CLAVE] for p in lista}
        x[CLAVE] = {**x[CLAVE], "ts": x_ts.isoformat()}
        nuevos, previo = [], None
        for p in nuevo:
            ts = p[CLAVE]["ts"]
            base = despues(previo) if previo else 0.0
            antes = round(base + movs(previo[CLAVE]["ts"] if previo else None, ts) + sin_explicar[p["id"]], 2)
            if antes < 1.0:
                for q in lista:
                    q[CLAVE] = antes_de[q["id"]]
                raise ValueError(_SIN_CUENTAS.replace("esa corrección", "esa hora de salida"))
            p[CLAVE] = {**p[CLAVE], "antes": antes}
            previo = p
        PositionManager.guardar_posiciones(posiciones)


def _anotar_desde(faltan: list[dict], p: dict, valor: float) -> None:
    """Pone su capital a un cierre anterior a esta función y, con él, el de los demás que tampoco lo tienen."""
    n = next(i for i, x in enumerate(faltan) if x is p)
    antes = {n: valor}
    for i in range(n - 1, -1, -1):
        antes[i] = round(antes[i + 1] - _pnl(faltan[i]), 2)
    for i in range(n + 1, len(faltan)):
        antes[i] = _queda(antes[i - 1], _pnl(faltan[i - 1]))
    if min(antes.values()) < 1.0:
        raise ValueError(_SIN_CUENTAS)
    for i, x in enumerate(faltan):
        ts = _instante(x.get("salida_ts")) + pd.Timedelta(microseconds=i)
        x[CLAVE] = {"antes": antes[i], "ts": ts.isoformat(timespec="microseconds")}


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


_CAMPOS_LIMITE = ("id", "posicion_origen_id", "ticker", "estado", "entrada_ts", "salida_ts", "pnl_usd_realizado", CLAVE)


def _ruta_borradas():
    return motor_estado.carpeta_motor() / "capital_borradas.json"


def borradas() -> list[dict]:
    """Cierres reales borrados del Diario, en el orden en que se borraron.

    `usd`: lo que movió tu capital; `pnl`: su resultado; `restada`: si se restó de tu capital; `op`: sus datos, si se cerró el
    mismo día (para el límite diario); `borrada`: cuándo se borró; `ts`: None si no guardaba su capital. `tras_anterior` y
    `hasta_siguiente`: lo que metiste o sacaste justo antes y después de ese cierre (None si no se sabe)."""
    try:
        lista = json.loads(_ruta_borradas().read_text(encoding="utf-8"))
        return [t for t in lista if isinstance(t["id"], str) and isinstance(t["usd"], (int, float))]
    except (OSError, ValueError, TypeError, KeyError):
        return []


def _guardar_borradas(lista: list[dict]) -> None:
    escribir_texto_atomico(_ruta_borradas(), json.dumps(lista[-5000:], ensure_ascii=False))


def con_borradas_hoy(cerradas: list[dict]) -> list[dict]:
    """Las del Diario más las que borraste hoy sin restarlas: ese dinero se ganó o se perdió y el límite diario lo cuenta."""
    estan = {str(p.get("id")) for p in cerradas}
    return [*cerradas, *(t["op"] for t in borradas() if t.get("op") and not t["restada"] and t["id"] not in estan)]


def limite_diario(evaluaciones: list[dict] | None, cerradas: list[dict], params: dict) -> dict:
    """🛑 Límite diario y disciplina con los ajustes de 💼 Gestión de Riesgo: el mismo en la cabecera, el Radar y Posiciones.

    Con la gestión de riesgo apagada no hay límite, tope de operaciones ni pausa (sus controles están desactivados)."""
    gestion = bool(params.get("gestion_riesgo_activa", True))
    return PositionManager.evaluar_limite_perdida_diaria(
        evaluaciones,
        con_borradas_hoy(cerradas),
        capital_cuenta=float(params.get("capital", 25000.0) or 25000.0),
        activo=gestion and bool(params.get("limite_perdida_diaria_activo", False)),
        tipo_limite=str(params.get("limite_perdida_diaria_tipo", "%")),
        valor_limite=float(params.get("limite_perdida_diaria_valor", 2.0)),
        max_perdidas_seguidas=int(params.get("limite_perdidas_seguidas", 0)),
        max_operaciones_dia=int(params.get("limite_operaciones_dia", 0) or 0) if gestion else 0,
        pausa_perdidas_seguidas=int(params.get("pausa_perdidas_seguidas", 0) or 0) if gestion else 0,
        pausa_minutos=int(params.get("pausa_minutos", 30) or 30),
        incluir_flotante=bool(params.get("limite_perdida_incluir_flotante", True)),
    )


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
        capital = queda = capital_actual()
        apuntadas = [t for t in borradas() if t["id"] not in van]
        for p in sorted((p for p in posiciones if p["id"] in van), key=_hora_cierre):
            apunte = _quitar(posiciones, p, queda, restar)
            queda = round(queda - (apunte["usd"] if restar and apunte else 0.0), 2)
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
    lista, usd, ahora = anotados(posiciones), efecto(p), datetime.now(TZ_NY)
    apunte = {"id": p["id"], "usd": usd, "pnl": _usd(p), "restada": restar, "borrada": ahora.isoformat()}
    apunte.update(ts=None, tras_anterior=None, hasta_siguiente=None)
    if _instante(p.get("salida_ts")).date() == ahora.date():
        apunte["op"] = {c: p[c] for c in _CAMPOS_LIMITE if c in p}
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


def _aporte(p: dict, apunte: dict) -> tuple[float, float]:
    """Lo que mueve el capital un cierre borrado que vuelve, y cuánto de eso falta por sumar: todo si se restó al borrarlo, y si
    no, solo la diferencia si llega con otro resultado."""
    usd = apunte["usd"] if abs(_usd(p) - apunte.get("pnl", apunte["usd"])) < CENTAVO else _usd(p)
    return usd, round(usd - (0.0 if apunte["restada"] else apunte["usd"]), 2)


def _devolver(posiciones: list[dict], p: dict, apunte: dict, capital: float, suma: float) -> bool:
    """Lo contrario de `_quitar`: pone `p` donde estaba y encaja `posiciones` (sin él). `suma`: lo que pasa de él al capital;
    `capital`: el que queda después. False si con ese capital las cuentas no salen: `p` se queda sin capital anotado."""
    lista, usd = anotados(posiciones), _aporte(p, apunte)[0]
    p.pop(CLAVE, None)
    posiciones.append(p)
    if not apunte["ts"]:
        return _mover(lista, suma)
    ts = _instante(apunte["ts"])
    previos = [x for x in lista if _instante(x[CLAVE]["ts"]) < ts]
    siguientes = lista[len(previos) :]
    if not _mover(siguientes, suma):
        return False
    if not _mover(previos, suma - usd):
        _mover(siguientes, -suma)
        return False
    if previos and apunte["tras_anterior"] is not None:
        antes = despues(previos[-1]) + apunte["tras_anterior"]
    else:
        antes = (siguientes[0][CLAVE]["antes"] if siguientes else capital) - (apunte["hasta_siguiente"] or 0.0) - usd
    if antes < 1.0:
        _mover(siguientes, -suma)
        _mover(previos, usd - suma)
        return False
    p[CLAVE] = {"antes": round(antes, 2), "ts": apunte["ts"]}
    return True


def recordadas(llegan: list[dict]) -> tuple[list[dict], dict[str, float]]:
    """De las que borraste del Diario, las que llegan, y cuánto falta por sumar a tu capital de cada una."""
    por_id = {p["id"]: p for p in llegan if _cuenta(p)}
    apuntes = [t for t in borradas() if t["id"] in por_id]
    return apuntes, {t["id"]: _aporte(por_id[t["id"]], t)[1] for t in apuntes}


def con_las_recordadas(propias: list[dict], llegan: list[dict], apuntes: list[dict], capital: float) -> tuple[list[dict], float]:
    """Cómo quedarían las de aquí y el capital con las borradas de vuelta en su sitio (en copia)."""
    base, por_id = copy.deepcopy(propias), {p["id"]: p for p in llegan}
    for t in reversed(apuntes):
        p = copy.deepcopy(por_id[t["id"]])
        suma = _aporte(p, t)[1]
        capital += suma
        _devolver(base, p, t, capital, suma)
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
    posiciones: list[dict], ids: set[str], *, sumar: bool | None, contados: dict[str, float | None], apuntes: list[dict]
) -> dict[str, tuple[float, float]]:
    """📦 Cierres de otra instancia: de allí solo cuenta lo que ganaron o perdieron, y el capital se calcula con el de aquí.

    Cada uno entra en su fecha y mueve el que guardaron los de después. Con `sumar` su resultado pasa a tu capital; si no, el
    capital de hoy ya los contaba y lo que baja es el del principio. Los `contados` (`ya_contados`) vuelven a su sitio sin mover
    nada, y los que borraste del Diario (`apuntes` de `recordadas`), deshaciendo lo que hizo el borrado: solo suman si se
    restaron. Con `sumar` None se va a poner el capital del archivo: solo se colocan esos. Si aquí quedan cierres antiguos sin capital anotado, los que llegan de esas fechas esperan con ellos a la pregunta
    del Diario (`rellenar`). Cambia `posiciones` (las guarda quien llama). Devuelve los que encajan, con lo que mueven el capital
    y lo que pasaron al de aquí: si las cuentas no salen, los demás se quedan sin capital anotado."""
    por_id = {p["id"]: p for p in posiciones if p["id"] in ids and _cuenta(p)}
    encajan: dict[str, tuple[float, float]] = {}
    if apuntes:
        base, capital, extra = [p for p in posiciones if p["id"] not in ids], capital_actual(), 0.0
        for t in reversed(apuntes):
            usd, falta = _aporte(por_id[t["id"]], t)
            suma = 0.0 if sumar is False else falta
            extra += suma
            if _devolver(base, por_id[t["id"]], t, capital + extra, suma):
                encajan[t["id"]] = (usd, suma)
        ids = ids - {t["id"] for t in apuntes}
        if sumar and abs(extra) >= CENTAVO:
            _sumar_a_config(extra)
    llegan = [p for i, p in por_id.items() if i in ids]
    if not llegan or sumar is None:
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
    previo = next((fijos[p["id"]] for p in orden if p["id"] in fijos), capital_actual()) + corrido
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
    if cuadra:
        encajan.update({p["id"]: (_usd(p), _usd(p) if sumar else 0.0) for p in llegan if p["id"] not in contados})
    return encajan


def descuadre(posiciones: list[dict]) -> float | None:
    """Capital de hoy menos el que dejó el último cierre anotado: no cambia al cerrar ni al corregir, solo si lo tocas a mano."""
    lista = anotados(posiciones)
    return round(capital_actual() - despues(lista[-1]), 2) if lista else None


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
    return abs(capital_actual() - esperado) >= CENTAVO


def al_deshacer_importacion(
    posiciones: list[dict], cierres: list[tuple[str, float, float]], sumado: float, datos: dict, *, a_mano: bool
) -> bool:
    """📦 Quita del capital lo que trajo una importación; lo que dejaron los cierres de después se queda.

    `cierres`: (ts, lo que mueven, lo que se sumó de eso) de los que se van; `sumado`: lo que pasaron al capital; `datos`: capital que dejó la
    importación (`queda`), cuándo (`desde`) y lo que hay que devolver si se puso el del archivo (`vuelve`). False
    si lo cambiaste tú después (`a_mano`): el de hoy no se toca."""
    corte, ya_contaban = _instante(datos["desde"]), sum(usd - suma for _, usd, suma in cierres)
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


def revertir_borrados(posiciones: list[dict], ids: set[str], desde: str) -> float:
    """📦 Deja los demás cierres como antes de borrar esos (importados y borrados después de `desde`). Devuelve lo que se restó
    del capital al borrarlos, que hay que devolverle."""
    resto = 0.0
    for t in reversed(borradas()):
        if t["id"] not in ids or _instante(t["borrada"]) <= _instante(desde):
            continue
        lista = anotados(posiciones)
        previos = [p for p in lista if t["ts"] and _instante(p[CLAVE]["ts"]) < _instante(t["ts"])]
        if t["restada"]:
            _mover(lista[len(previos) :], t["usd"])
            resto += t["usd"]
        else:
            _mover(previos, -t["usd"])
    return round(resto, 2)


def recuperar_borradas(antes: list[dict], deshechas: set[str], *, olvidadas: bool) -> None:
    """📦 Al deshacer: lo apuntado antes de importar más lo que borraste después. `olvidadas`: si vuelve tu capital de antes,
    vuelven también las que se olvidaron al poner el del archivo."""
    ahora = {t["id"]: t for t in borradas()}
    lista = []
    for t in antes:
        nueva = ahora.pop(t["id"], None)
        if t["id"] in deshechas:
            lista.append(t)
        elif nueva or olvidadas:
            lista.append(nueva or t)
    lista += [t for i, t in ahora.items() if i not in deshechas]
    if lista != borradas():
        _guardar_borradas(lista)


def corregir_capital(pos_id: str, valor: float) -> float | None:
    """✏️ Corrige el capital que había en un cierre.

    El mismo error lo arrastran los cierres siguientes que partían de él, y el capital actual si también viene de ahí: se
    corrigen juntos. Si aún no tenía ninguno guardado, sale también el de los demás que no lo tienen. Un cierre posterior con otro capital puesto a mano corta la cadena. Devuelve el capital actual si cambió."""
    valor = round(float(valor), 2)
    if not 1.0 <= valor <= 50_000_000.0:
        raise ValueError("El capital al cerrar debe estar entre $1 y $50,000,000.")
    with PositionManager.bloqueo_posiciones():
        posiciones = PositionManager.cargar_posiciones()
        p = next((x for x in posiciones if x["id"] == pos_id), None)
        if p is None or not _cuenta(p):
            raise ValueError("Solo las operaciones reales cerradas guardan el capital.")
        if not p.get(CLAVE):
            _anotar_desde(sin_anotar(posiciones), p, valor)
            PositionManager.guardar_posiciones(posiciones)
            return None
        if abs(valor - p[CLAVE]["antes"]) < CENTAVO:
            return None
        lista, capital = anotados(posiciones), capital_actual()
        cadena, esperado, seguidos = [p], despues(p), True
        for q in lista[next(n for n, x in enumerate(lista) if x is p) + 1 :]:
            seguidos = abs(q[CLAVE]["antes"] - esperado) < CENTAVO
            if not seguidos:
                break
            cadena.append(q)
            esperado = despues(q)
        p[CLAVE] = {**p[CLAVE], "antes": valor}
        final = _reencadenar(cadena, [0.0] * len(cadena))
        PositionManager.guardar_posiciones(posiciones)
        if not seguidos or abs(capital - esperado) >= CENTAVO:
            return None
        return _sumar_a_config(final - capital)[1]


def como_estaba(posiciones: list[dict], capital: float) -> None:
    """Deshace una corrección que falló a medias."""
    PositionManager.guardar_posiciones(posiciones)
    if abs(capital - capital_actual()) >= CENTAVO:
        _sumar_a_config(capital - capital_actual())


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
        capital = capital_actual()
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
            factor *= max(0.0, 1.0 + _pnl(p) / antes)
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
