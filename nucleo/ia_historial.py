"""🤖 Historial de «Analizar con IA», su tope de gasto y cómo acabó cada análisis (`<carpeta del motor>/ia.db`).

El gasto va en su propia tabla, por cuenta (`ia_clave.cuenta`): borrar un análisis no lo descuenta del mes. Los meses son los de Nueva York.
"""
from __future__ import annotations

from contextlib import closing
from datetime import datetime
import json
import math
from pathlib import Path
import sqlite3
import time

import pandas as pd

from nucleo import motor_estado
from positions_manager import TZ_NY, _normalizar_ts_ny

TOPE_POR_DEFECTO = 5.0
TOPE_MAXIMO = 200.0
MAX_ANALISIS = 1000
_ESQUEMA = """
CREATE TABLE IF NOT EXISTS analisis (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    creado REAL NOT NULL,
    tipo TEXT NOT NULL,
    ticker TEXT NOT NULL,
    marco TEXT NOT NULL,
    direccion TEXT NOT NULL,
    motivo TEXT NOT NULL,
    a_fondo INTEGER NOT NULL,
    firma TEXT NOT NULL,
    respuesta TEXT NOT NULL,
    datos TEXT NOT NULL,
    dialogo TEXT NOT NULL DEFAULT '[]',
    seguimiento TEXT NOT NULL DEFAULT '{}',
    modelo TEXT NOT NULL,
    coste REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS gastos (creado REAL NOT NULL, mes TEXT NOT NULL, coste REAL NOT NULL, cuenta TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS ajustes (clave TEXT PRIMARY KEY, valor TEXT NOT NULL);
"""


def ruta_db() -> Path:
    return motor_estado.carpeta_motor() / "ia.db"


def _conectar(comun: bool = False) -> sqlite3.Connection:
    """`comun`: la base de «Principal», donde van el gasto, el tope y si está activada, que son de todas las cuentas, como la clave."""
    ruta = motor_estado.carpeta_comun() / "ia.db" if comun else ruta_db()
    ruta.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(ruta, timeout=5.0)
    con.row_factory = sqlite3.Row
    con.executescript(_ESQUEMA)
    return con


def _mes(ahora: float | None = None) -> str:
    return pd.Timestamp(time.time() if ahora is None else ahora, unit="s", tz=TZ_NY).strftime("%Y-%m")


def ajustes() -> dict:
    with closing(_conectar(comun=True)) as con:
        v = {f["clave"]: f["valor"] for f in con.execute("SELECT clave, valor FROM ajustes")}
    try:
        tope = min(TOPE_MAXIMO, max(0.0, float(v.get("tope", TOPE_POR_DEFECTO))))
    except ValueError:
        tope = TOPE_POR_DEFECTO
    return {"activada": v.get("activada") == "1", "tope": tope}


def guardar_ajustes(activada: bool | None = None, tope: float | None = None) -> dict:
    cambios = {}
    if activada is not None:
        cambios["activada"] = "1" if activada else "0"
    if tope is not None:
        cambios["tope"] = str(float(tope))
    with closing(_conectar(comun=True)) as con, con:
        con.executemany("INSERT OR REPLACE INTO ajustes (clave, valor) VALUES (?, ?)", list(cambios.items()))
    return ajustes()


def gastado_mes(cuenta: str, ahora: float | None = None) -> float:
    with closing(_conectar(comun=True)) as con:
        return float(con.execute("SELECT COALESCE(SUM(coste), 0) FROM gastos WHERE mes = ? AND cuenta = ?", (_mes(ahora), cuenta)).fetchone()[0])


def apuntar_gasto(coste: float, cuenta: str) -> None:
    if coste > 0:
        with closing(_conectar(comun=True)) as con, con:
            con.execute("INSERT INTO gastos (creado, mes, coste, cuenta) VALUES (?, ?, ?, ?)", (time.time(), _mes(), float(coste), cuenta))


def _fila(f: sqlite3.Row) -> dict:
    d = dict(f)
    for k in ("respuesta", "datos", "dialogo", "seguimiento"):
        d[k] = json.loads(d[k])
    d["a_fondo"] = bool(d["a_fondo"])
    return d


def guardar(**campos) -> int:
    fila = {"creado": time.time(), **campos}
    for k in ("respuesta", "datos", "seguimiento"):
        fila[k] = json.dumps(fila.get(k) or {}, ensure_ascii=False)
    with closing(_conectar()) as con, con:
        cur = con.execute(
            f"INSERT INTO analisis ({', '.join(fila)}) VALUES ({', '.join('?' * len(fila))})", tuple(fila.values())
        )
        con.execute("DELETE FROM analisis WHERE id NOT IN (SELECT id FROM analisis ORDER BY creado DESC, id DESC LIMIT ?)", (MAX_ANALISIS,))
        return int(cur.lastrowid)


def leer(ident: int) -> dict | None:
    with closing(_conectar()) as con:
        f = con.execute("SELECT * FROM analisis WHERE id = ?", (ident,)).fetchone()
    return _fila(f) if f else None


def repetido(firma: str) -> dict | None:
    """El último análisis idéntico: mismas velas, misma pregunta. No hace falta pagarlo otra vez."""
    with closing(_conectar()) as con:
        f = con.execute("SELECT * FROM analisis WHERE firma = ? ORDER BY id DESC LIMIT 1", (firma,)).fetchone()
    return _fila(f) if f else None


def _activos_de(f: sqlite3.Row) -> dict[str, tuple[str, str]]:
    """Cada activo del análisis con su dirección y su conclusión. Una comparación tiene varios («ORCL,SNDK») y la dirección y la
    conclusión de cada uno van en la respuesta; el Diario no tiene ninguno."""
    if f["tipo"] == "diario":
        return {}
    r = json.loads(f["respuesta"])
    if f["tipo"] != "comparar":
        return {f["ticker"]: (f["direccion"], r.get("conclusion") or "")}
    de = {t: ("", "") for t in f["ticker"].split(",") if t}
    for p in [*(r.get("demas") or []), *(r.get("orden") or [])]:
        de[p["activo"]] = (p.get("direccion") or "", p.get("conclusion") or "")
    return de


def _momento(texto: str) -> pd.Timestamp:
    """«2026-12-30T09:30», hora de Nueva York (también en las horas que se saltan o se repiten al cambiar la hora)."""
    return pd.Timestamp(datetime.strptime(texto, "%Y-%m-%dT%H:%M")).tz_localize(TZ_NY, ambiguous=True, nonexistent="shift_forward")


def rango_fecha(fecha: str, ahora: float | None = None) -> tuple[float, float]:
    """(desde, hasta) en segundos de «hoy», «ayer», «7d» o «30d» (hoy incluido), en días de Nueva York."""
    hoy = pd.Timestamp(time.time() if ahora is None else ahora, unit="s", tz=TZ_NY).normalize()
    dia = pd.DateOffset(days=1)
    if fecha in ("hoy", "ayer"):
        desde = hoy if fecha == "hoy" else hoy - dia
        return desde.timestamp(), (desde + dia).timestamp()
    return (hoy - pd.DateOffset(days=int(fecha[:-1]) - 1)).timestamp(), (hoy + dia).timestamp()


def listar(
    ticker: str = "", tipo: str = "", limite: int = 30, antes_de: int = 0,
    conclusion: str = "", fecha: str = "", marco: str = "", direccion: str = "",
    desde: str = "", hasta: str = "",
) -> tuple[list[dict], int]:
    """(los más nuevos primero, cuántos hay en total con esos filtros). El activo, la dirección y la conclusión tienen que ser del
    mismo activo: con «SMCI» y «A favor», una comparación solo sale si lo que salió a favor fue SMCI. `desde` y `hasta`: «2026-12-30T09:30» (NY), los dos incluidos."""
    donde, args = ["1 = 1"], []
    if tipo:
        donde.append("tipo = ?")
        args.append(tipo)
    if marco:
        # El Diario mezcla operaciones de todos los marcos.
        donde.append("marco = ? AND tipo <> 'diario'")
        args.append(marco)
    if fecha:
        donde.append("creado >= ? AND creado < ?")
        args.extend(rango_fecha(fecha))
    if desde:
        donde.append("creado >= ?")
        args.append(_momento(desde).timestamp())
    if hasta:
        donde.append("creado < ?")
        args.append(_momento(hasta).timestamp() + 60)
    ticker = ticker.upper()

    def vale(f: sqlite3.Row) -> bool:
        return any(
            (not ticker or t == ticker) and (not direccion or d == direccion) and (not conclusion or c == conclusion)
            for t, (d, c) in _activos_de(f).items()
        )

    with closing(_conectar()) as con:
        filas = con.execute(
            f"SELECT id, tipo, ticker, direccion, respuesta FROM analisis WHERE {' AND '.join(donde)} ORDER BY creado DESC, id DESC", args
        ).fetchall()
        ids = [f["id"] for f in filas if not (ticker or direccion or conclusion) or vale(f)]
        # Por fecha y no por id: los importados pueden ser más viejos que los de aquí.
        salta = ids.index(antes_de) + 1 if antes_de in ids else 0
        pagina = ids[salta : salta + limite]
        completas = con.execute(
            f"SELECT * FROM analisis WHERE id IN ({', '.join('?' * len(pagina))}) ORDER BY creado DESC, id DESC", pagina
        ).fetchall()
    return [_fila(f) for f in completas], len(ids)


def activos() -> list[str]:
    """Los activos que hay en el historial, para elegir por cuál filtrar."""
    with closing(_conectar()) as con:
        filas = con.execute("SELECT DISTINCT ticker FROM analisis WHERE ticker <> ''").fetchall()
    return sorted({t for f in filas for t in f["ticker"].split(",") if t})


def anadir_dialogo(ident: int, pregunta: str, respuesta: str, coste: float) -> None:
    with closing(_conectar()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        f = con.execute("SELECT dialogo FROM analisis WHERE id = ?", (ident,)).fetchone()
        if f is None:
            return
        dialogo = [*json.loads(f["dialogo"]), {"quien": "yo", "texto": pregunta}, {"quien": "ia", "texto": respuesta}]
        con.execute(
            "UPDATE analisis SET dialogo = ?, coste = coste + ? WHERE id = ?",
            (json.dumps(dialogo, ensure_ascii=False), coste, ident),
        )


def guardar_seguimiento(ident: int, seguimiento: dict) -> None:
    with closing(_conectar()) as con, con:
        con.execute("UPDATE analisis SET seguimiento = ? WHERE id = ?", (json.dumps(seguimiento, ensure_ascii=False), ident))


def borrar(ident: int) -> bool:
    with closing(_conectar()) as con, con:
        return con.execute("DELETE FROM analisis WHERE id = ?", (ident,)).rowcount > 0


# ── 📦 Exportar e importar ─────────────────────────────────────────────────────────────────────────────────
_TEXTOS = ("tipo", "ticker", "marco", "direccion", "motivo", "firma", "modelo")
_LISTAS = ("razones", "falta", "bien", "se_repite", "corregir", "sin_datos")
_CONCLUSIONES = (None, "a_favor", "dudosa", "en_contra")


def exportar() -> list[dict]:
    """Todos, del más viejo al más nuevo (sin el id, que es de cada instancia). El gasto del mes, el tope y la clave no viajan:
    son de cada cuenta."""
    with closing(_conectar()) as con:
        filas = [_fila(f) for f in con.execute("SELECT * FROM analisis ORDER BY creado, id")]
    return [{k: v for k, v in f.items() if k != "id"} for f in filas]


def valido(f) -> dict | None:
    """El análisis de un archivo, si se puede enseñar entero; si no, None."""
    try:
        r, dialogo = f["respuesta"], f.get("dialogo") or []
        limpio = {k: str(f.get(k) or "") for k in _TEXTOS}
        limpio.update(creado=float(f["creado"]), coste=float(f.get("coste") or 0.0), a_fondo=int(bool(f.get("a_fondo"))))
        datetime.fromtimestamp(limpio["creado"], TZ_NY)
        bien = (
            limpio["creado"] > 0
            and math.isfinite(limpio["coste"])
            and limpio["tipo"] in ("entrada", "posicion", "diario", "comparar")
            and isinstance(r["resumen"], str)
            and r.get("conclusion") in _CONCLUSIONES
            and all(isinstance(r.get(k) or "", str) for k in ("seguridad", "en_contra", "invalida", "mejor", "aviso"))
            and all(isinstance(x, str) for k in _LISTAS for x in r.get(k) or [])
            and all(isinstance(p["activo"], str) and isinstance(p.get("direccion") or "", str) for k in ("orden", "demas") for p in r.get(k) or [])
            and all(p.get("conclusion") in _CONCLUSIONES and isinstance(p.get("motivo") or "", str) for p in r.get("orden") or [])
            and all(d["quien"] in ("yo", "ia") and isinstance(d["texto"], str) for d in dialogo)
            and all(isinstance(f.get(k) or {}, dict) for k in ("datos", "seguimiento"))
        )
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError, OSError):
        return None
    return {**limpio, "respuesta": r, "dialogo": dialogo, "datos": f.get("datos") or {}, "seguimiento": f.get("seguimiento") or {}} if bien else None


def _clave(f: dict) -> tuple:
    return round(f["creado"], 3), f["tipo"], f["ticker"], f["direccion"]


def las_que_faltan(filas: list[dict]) -> tuple[list[dict], list[str]]:
    """De estos análisis de otra instancia, (los que no están aquí, los que están con otras preguntas: se queda el de aquí)."""
    mios = {_clave(f): len(f["dialogo"]) for f in exportar()}
    nuevos, distintos = [], []
    for f in filter(None, map(valido, filas)):
        if _clave(f) not in mios:
            mios[_clave(f)] = len(f["dialogo"])
            nuevos.append(f)
        elif len(f["dialogo"]) != mios[_clave(f)]:
            distintos.append(f["ticker"].split(",")[0] or "Diario")
    return nuevos, distintos


def importar(filas: list[dict]) -> dict[str, int]:
    """Añade esos análisis (los más nuevos que quepan), sin contar como gasto. Devuelve {id: cuántos mensajes traía}."""
    hecho: dict[str, int] = {}
    if not filas:
        return hecho
    with closing(_conectar()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        caben = max(0, MAX_ANALISIS - int(con.execute("SELECT COUNT(*) FROM analisis").fetchone()[0]))
        for f in sorted(filas, key=lambda x: -x["creado"])[:caben]:
            fila = {k: json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v for k, v in f.items()}
            cur = con.execute(f"INSERT INTO analisis ({', '.join(fila)}) VALUES ({', '.join('?' * len(fila))})", tuple(fila.values()))
            hecho[str(cur.lastrowid)] = len(f["dialogo"])
    return hecho


def quitar_importados(hecho: dict[str, int]) -> None:
    """Deshace `importar`. Uno en el que preguntaste después se queda."""
    if hecho:
        with closing(_conectar()) as con, con:
            con.executemany("DELETE FROM analisis WHERE id = ? AND json_array_length(dialogo) = ?", [(int(i), n) for i, n in hecho.items()])


# ── Cómo acabó ─────────────────────────────────────────────────────────────────────────────────────────────
def que_paso(seg: dict, direccion: str, velas: pd.DataFrame | None) -> dict:
    """Pone al día `seg` ({precio, sl, tp, desde}) con las velas de 5m que empiezan después del análisis: cuánto se ha movido a
    favor de esa dirección y qué tocó antes, el objetivo o el Stop que proponía la app. Tocar uno lo deja cerrado. Si una misma
    vela toca los dos cuenta el Stop, como en el historial de señales."""
    if seg.get("final") or not seg.get("precio") or not isinstance(velas, pd.DataFrame) or velas.empty:
        return seg
    desde = _normalizar_ts_ny(seg.get("desde"))
    if desde is None:
        return seg
    indice = velas.index.tz_localize(TZ_NY) if velas.index.tz is None else velas.index.tz_convert(TZ_NY)
    tras = velas[indice >= desde]
    if tras.empty:
        return seg
    signo, precio = (-1 if direccion == "SHORT" else 1), float(seg["precio"])

    def pct(v: float) -> float:
        return round((v / precio - 1) * 100 * signo, 2)

    salida = {**seg, "pct": pct(float(tras["Close"].iloc[-1])), "resultado": "abierto"}
    sl, tp = seg.get("sl"), seg.get("tp")
    if sl and tp:
        a_favor, en_contra = (tras["High"], tras["Low"]) if signo > 0 else (tras["Low"], tras["High"])
        for fav, con in zip(a_favor, en_contra):
            if (con - sl) * signo <= 0:
                return {**salida, "resultado": "stop", "pct": pct(float(sl)), "final": True}
            if (fav - tp) * signo >= 0:
                return {**salida, "resultado": "objetivo", "pct": pct(float(tp)), "final": True}
    return salida


def aciertos() -> dict:
    """De los análisis de entrada ya resueltos: cuántos llegaron al objetivo, según lo que dijo la IA."""
    cuenta = {c: {"objetivo": 0, "stop": 0} for c in ("a_favor", "dudosa", "en_contra")}
    with closing(_conectar()) as con:
        for f in con.execute("SELECT respuesta, seguimiento FROM analisis WHERE tipo = 'entrada'"):
            c, r = json.loads(f["respuesta"]).get("conclusion"), json.loads(f["seguimiento"]).get("resultado")
            if c in cuenta and r in cuenta[c]:
                cuenta[c][r] += 1
    return cuenta
