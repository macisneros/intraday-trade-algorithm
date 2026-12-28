"""Historial de las notificaciones enviadas (app móvil y navegador).

Lo escriben la interfaz y el motor, que son procesos distintos: por eso es una base SQLite pequeña y propia.
Nunca lanza errores: si el historial falla, las notificaciones siguen llegando.
Este módulo NO importa streamlit.
"""

from contextlib import closing
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import re
import sqlite3
import time
from zoneinfo import ZoneInfo

MAX_ENTRADAS = 5000
# La interfaz y el motor pueden enviar el mismo aviso por canales distintos: dentro de este plazo es uno solo.
SEGUNDOS_MISMO_AVISO = 15 * 60
# Canal de un aviso que el motor no pudo enviar al móvil (ntfy falló o llegó a su límite). La web lo
# muestra igual; si un reintento llega al móvil, se suma a la misma fila.
CANAL_SIN_MOVIL = "sin_movil"
# Un aviso que no llegó al móvil se reintenta en cada ciclo: en este plazo es la misma fila.
SEGUNDOS_PENDIENTE_MOVIL = 12 * 3600

TIPOS = ("Señales", "Resumen", "Desaceleración", "Posiciones", "Mov. fuertes", "Divergencia", "Precio", "Portafolio")
OTRO_DIA = "Otro día"
FECHAS = ("Hoy", "7 días", OTRO_DIA, "Todas")
_TZ_NY = ZoneInfo("America/New_York")
_RE_MOVIMIENTO = re.compile(r"^\S+ (\S+) (?:sube|cae) [\d.]+%")
_RE_POSICION_AMBOS = re.compile(r"Posición (\S+) \(\w+\) · SL y TP")
_RE_ACTIVO_FINAL = re.compile(r"· (\S+)(?: \(\w+\))?$")
# Resumen de señales vigentes: «NVDA COMPRA · +3.10» por línea, y listas «NVDA (COMPRA → ESPERAR), MU».
# Marco temporal de un aviso, según cómo lo escribe el notificador ntfy.
MARCOS = ("5m", "15m", "1h", "4h", "1D", "1W")
_M = "(5m|15m|1h|4h|1D|1W)"
_RE_MARCO_TITULO = re.compile(rf"Señales (?:vigentes(?: al abrir)?|nuevas) en {_M}\b")
_RE_MARCO_PARENTESIS = re.compile(rf"\({_M}\)")
_RE_MARCO_CORCHETES = re.compile(rf"\[{_M}\]")
_RE_MARCO_MOVIMIENTO = re.compile(rf"(?:sube|cae) [\d.]+% en {_M}\b")
_RE_RESUMEN_LINEA = re.compile(r"^(\S+) (?:COMPRA|VENTA)\b")
_GRUPOS_RESUMEN = r"(?:Terminadas en esta vela|Ya no vigentes con estos ajustes|Siguen vigentes, pero ya no se avisan)"
# «Grupo: A, B, C» (en una línea, como llega al móvil y como se guardaba antes)…
_RE_RESUMEN_LISTA = re.compile(rf"^{_GRUPOS_RESUMEN}: (.+)$")
# …o «Grupo (N):» y un activo por línea debajo, hasta la siguiente línea en blanco.
_RE_RESUMEN_GRUPO = re.compile(rf"^{_GRUPOS_RESUMEN}(?: \(\d+\))?:$")
# Texto del título → tipo. El orden importa: gana el primero.
_TIPO_POR_TITULO = (
    ("SL tocado", "Posiciones"),
    ("TP alcanzado", "Posiciones"),
    ("Condición de salida", "Posiciones"),
    ("+1R alcanzado", "Posiciones"),
    ("Posición desacelerando", "Posiciones"),
    ("Cierre automático", "Posiciones"),
    ("Desaceleración", "Desaceleración"),
    ("Quiebre de Tendencia", "Desaceleración"),
    ("Posible divergencia", "Divergencia"),
    ("Alerta Precio", "Precio"),
    # 🪜 Partes de los portafolios guardados (`nucleo/aviso_partes.py`).
    ("Toca otra parte", "Portafolio"),
)

_ESQUEMA = """
CREATE TABLE IF NOT EXISTS notificaciones (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    creada REAL NOT NULL,
    titulo TEXT NOT NULL,
    mensaje TEXT NOT NULL,
    canales TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS estado (clave TEXT PRIMARY KEY, valor INTEGER NOT NULL);
"""


def ruta_db() -> Path:
    # Con los datos redirigidos (pruebas, copias) el historial va con ellos, nunca al archivo real.
    carpeta = os.environ.get("TRADING_NTFY_DIR", "").strip()
    if not carpeta:
        csv = os.environ.get("TRADING_CONFIG_CSV", "").strip()
        carpeta = str(Path(csv).parent) if csv else str(Path(__file__).resolve().parent.parent)
    return Path(carpeta) / ".notificaciones.db"


def _conectar() -> sqlite3.Connection:
    ruta = ruta_db()
    ruta.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(ruta, timeout=3.0)
    con.row_factory = sqlite3.Row
    con.executescript(_ESQUEMA)
    return con


def registrar(titulo: str, mensaje: str, canal: str, ahora: float | None = None) -> None:
    """Guarda una notificación ya enviada por `canal` ('movil' o 'navegador')."""
    ahora = time.time() if ahora is None else float(ahora)
    titulo, mensaje = str(titulo or "").strip(), str(mensaje or "").strip()
    try:
        with closing(_conectar()) as con, con:
            con.execute("BEGIN IMMEDIATE")
            igual = con.execute(
                "SELECT id, creada, canales FROM notificaciones WHERE titulo = ? AND mensaje = ? AND creada >= ? "
                "ORDER BY id DESC LIMIT 1",
                (titulo, mensaje, ahora - SEGUNDOS_PENDIENTE_MOVIL),
            ).fetchone()
            if igual is not None:
                canales = igual["canales"].split(",")
                reciente = float(igual["creada"]) >= ahora - SEGUNDOS_MISMO_AVISO
                pendiente_movil = CANAL_SIN_MOVIL in canales and "movil" not in canales
                if pendiente_movil or (reciente and canal not in canales):
                    # El mismo aviso por otro canal (móvil + navegador) o reintento de uno sin móvil:
                    # se suma el canal a su fila en lugar de duplicarla. Si vuelve a dispararse por el
                    # mismo canal (p. ej. al cambiar ajustes ida y vuelta en la misma vela), se inserta
                    # como aviso nuevo para que el navegador lo vuelva a mostrar.
                    if canal not in canales:
                        con.execute(
                            "UPDATE notificaciones SET canales = ? WHERE id = ?",
                            (f"{igual['canales']},{canal}", igual["id"]),
                        )
                    return
            con.execute(
                "INSERT INTO notificaciones (creada, titulo, mensaje, canales) VALUES (?, ?, ?, ?)",
                (ahora, titulo, mensaje, canal),
            )
            con.execute(
                "DELETE FROM notificaciones WHERE id NOT IN "
                "(SELECT id FROM notificaciones ORDER BY id DESC LIMIT ?)",
                (MAX_ENTRADAS,),
            )
    except (sqlite3.Error, OSError):
        pass


def es_resumen(titulo: str) -> bool:
    return "Señales vigentes" in str(titulo or "")


def es_agrupada(titulo: str) -> bool:
    """Varias señales nuevas de un mismo ciclo en un solo aviso."""
    return "Señales nuevas en" in str(titulo or "")


def activos_resumen(mensaje: str) -> list[str]:
    """Activos que nombra un resumen: vigentes, terminados y ya no vigentes."""
    activos: list[str] = []
    en_grupo = False
    for linea in str(mensaje or "").splitlines():
        linea = linea.strip()
        if not linea:
            en_grupo = False
            continue
        if _RE_RESUMEN_GRUPO.match(linea):
            en_grupo = True
            continue
        if en_grupo:
            tk = linea.split(" ")[0]
            if tk and tk != "…":
                activos.append(tk)
            continue
        m = _RE_RESUMEN_LISTA.match(linea)
        if m:
            for parte in m.group(1).split(","):
                tk = parte.strip().split(" ")[0]
                if tk and tk != "…":
                    activos.append(tk)
            continue
        m = _RE_RESUMEN_LINEA.match(linea)
        if m:
            activos.append(m.group(1))
    return list(dict.fromkeys(activos))


def deducir_marco(titulo: str, mensaje: str = "") -> str:
    """Marco temporal que nombra el aviso; "" si no tiene (p. ej. SL/TP de una posición)."""
    titulo, mensaje = str(titulo or ""), str(mensaje or "")
    m = _RE_MARCO_TITULO.search(titulo)
    if m:
        return m.group(1)
    m = _RE_MARCO_MOVIMIENTO.search(titulo)
    if m:
        return m.group(1)
    if _RE_MOVIMIENTO.match(titulo):
        if titulo.endswith("en el día"):
            return "1D"
        if titulo.endswith("en la semana"):
            return "1W"
    for regex in (_RE_MARCO_PARENTESIS, _RE_MARCO_CORCHETES):
        m = regex.search(mensaje) or regex.search(titulo)
        if m:
            return m.group(1)
    return ""


def _fila(f) -> dict:
    fila = dict(f)
    fila["tipo"], fila["activo"] = clasificar(fila["titulo"], fila["mensaje"])
    fila["marco"] = deducir_marco(fila["titulo"], fila["mensaje"])
    # Todos los activos de la fila: uno, o los que nombra un resumen (para filtrar por activo).
    fila["activos"] = (
        activos_resumen(fila["mensaje"])
        if fila["tipo"] == "Resumen" or es_agrupada(fila["titulo"])
        else ([fila["activo"]] if fila["activo"] else [])
    )
    return fila


def clasificar(titulo: str, mensaje: str = "") -> tuple[str, str]:
    """(tipo, activo) de una notificación según su título; sirve también para las ya guardadas."""
    if es_resumen(titulo):
        return "Resumen", ""
    m = _RE_MOVIMIENTO.match(titulo)
    if m:
        return "Mov. fuertes", m.group(1)
    m = _RE_POSICION_AMBOS.search(titulo)
    if m:
        return "Posiciones", m.group(1)
    m = _RE_ACTIVO_FINAL.search(titulo)
    activo = m.group(1) if m else ""
    for texto, tipo in _TIPO_POR_TITULO:
        if texto in titulo:
            return tipo, activo
    # «Warren Strategy · X»: señal nueva, o una desaceleración ya vigente al activar el navegador.
    return ("Desaceleración" if "DESACELERANDO" in mensaje else "Señales"), activo


def filtrar(
    filas: list[dict],
    tipos=(),
    activos=(),
    fecha: str = "Todas",
    ahora: float | None = None,
    marcos=(),
    dia: str = "",
    hora_desde: str = "",
    hora_hasta: str = "",
) -> list[dict]:
    """Filtra filas de `listar`. Sin tipos, activos o marcos elegidos no se filtra por ellos. Los días y horas son de NY.

    `dia` (AAAA-MM-DD) y las horas (HH:MM, las dos incluidas; vacías, el día entero) solo cuentan con «Otro día»."""
    tipos, activos, marcos = set(tipos or ()), set(activos or ()), set(marcos or ())
    desde = None
    if fecha in ("Hoy", "7 días"):
        hoy = datetime.fromtimestamp(time.time() if ahora is None else ahora, _TZ_NY).date()
        desde = hoy - timedelta(days=0 if fecha == "Hoy" else 6)

    def en_su_dia(creada: float) -> bool:
        momento = datetime.fromtimestamp(creada, _TZ_NY)
        return momento.date().isoformat() == dia and (hora_desde or "00:00") <= f"{momento:%H:%M}" <= (hora_hasta or "23:59")

    return [
        f
        for f in filas
        if (not tipos or f["tipo"] in tipos)
        and (not activos or bool(activos & set(f.get("activos") or [f["activo"]])))
        and (desde is None or datetime.fromtimestamp(f["creada"], _TZ_NY).date() >= desde)
        and (fecha != OTRO_DIA or en_su_dia(f["creada"]))
        and (not marcos or f.get("marco", deducir_marco(f.get("titulo"), f.get("mensaje"))) in marcos)
    ]


def listar(limite: int = MAX_ENTRADAS) -> list[dict]:
    """Las más recientes primero, con su 'tipo' y su 'activo'."""
    try:
        with closing(_conectar()) as con:
            filas = con.execute("SELECT * FROM notificaciones ORDER BY id DESC LIMIT ?", (int(limite),))
            return [_fila(f) for f in filas]
    except (sqlite3.Error, OSError):
        return []


def listar_desde(id_minimo: int, limite: int = 500) -> list[dict]:
    """Las posteriores a `id_minimo`, de más nueva a más vieja (todas, aunque lleguen muchas de golpe)."""
    try:
        with closing(_conectar()) as con:
            filas = con.execute(
                "SELECT * FROM notificaciones WHERE id > ? ORDER BY id DESC LIMIT ?", (int(id_minimo), int(limite))
            )
            return [_fila(f) for f in filas]
    except (sqlite3.Error, OSError):
        return []


def enviadas_movil_hoy(ahora: float | None = None) -> int:
    """Notificaciones enviadas al móvil hoy (día de NY): para saber si se acerca el límite diario de ntfy.

    Sin las importadas de otra instancia (ids negativos): esas no las envió esta."""
    ahora = time.time() if ahora is None else float(ahora)
    inicio = datetime.fromtimestamp(ahora, _TZ_NY).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    try:
        with closing(_conectar()) as con:
            fila = con.execute(
                "SELECT COUNT(*) FROM notificaciones WHERE id > 0 AND creada >= ? AND (',' || canales || ',') LIKE '%,movil,%'",
                (inicio,),
            ).fetchone()
            return int(fila[0] or 0)
    except (sqlite3.Error, OSError):
        return 0


def ultimo_id() -> int:
    """Id de la notificación más reciente (0 si no hay). Barato: se consulta cada pocos segundos."""
    try:
        with closing(_conectar()) as con:
            fila = con.execute("SELECT COALESCE(MAX(id), 0) FROM notificaciones").fetchone()
            return int(fila[0] or 0)
    except (sqlite3.Error, OSError):
        return 0


def recientes(segundos: float) -> list[dict]:
    """Las de los últimos `segundos`, de más nueva a más vieja (pocas: se consulta en cada refresco)."""
    limite = time.time() - float(segundos)
    return [f for f in listar(20) if f["creada"] >= limite]


def _sueltas(con: sqlite3.Connection, visto: int) -> set[int]:
    """Las vistas una a una (al cerrar su aviso flotante) que aún quedan por encima de `visto`."""
    fila = con.execute("SELECT valor FROM estado WHERE clave = 'vistas_sueltas'").fetchone()
    try:
        ids = json.loads(str(fila["valor"])) if fila else []
    except (TypeError, ValueError):
        ids = []
    return {int(i) for i in ids if isinstance(i, (int, float)) and int(i) > visto}


def resumen() -> dict:
    """{'total', 'nuevas', 'visto'}: nuevas son las llegadas desde la última vez que se abrió el panel,
    sin las que ya viste al cerrar su aviso flotante."""
    try:
        with closing(_conectar()) as con:
            fila = con.execute("SELECT valor FROM estado WHERE clave = 'visto'").fetchone()
            visto = int(fila["valor"]) if fila else 0
            total, nuevas = con.execute(
                "SELECT COUNT(*), COALESCE(SUM(id > ?), 0) FROM notificaciones", (visto,)
            ).fetchone()
            sueltas = _sueltas(con, visto)
            if sueltas:
                marcas = ",".join("?" * len(sueltas))
                ya = con.execute(f"SELECT COUNT(*) FROM notificaciones WHERE id IN ({marcas})", tuple(sueltas)).fetchone()[0]
                nuevas = max(0, int(nuevas) - int(ya))
            return {"total": int(total), "nuevas": int(nuevas), "visto": visto}
    except (sqlite3.Error, OSError):
        return {"total": 0, "nuevas": 0, "visto": 0}


def _ejecutar(sql: str, args: tuple = ()) -> None:
    try:
        with closing(_conectar()) as con, con:
            con.execute(sql, args)
    except (sqlite3.Error, OSError):
        pass


def agregar_canal(id_notif: int, canal: str) -> None:
    """Anota que la notificación `id_notif` también salió por `canal` (si no lo tenía ya)."""
    _ejecutar(
        "UPDATE notificaciones SET canales = canales || ',' || ? "
        "WHERE id = ? AND (',' || canales || ',') NOT LIKE ('%,' || ? || ',%')",
        (str(canal), int(id_notif), str(canal)),
    )


def marcar_vistas() -> None:
    _ejecutar(
        "INSERT OR REPLACE INTO estado (clave, valor) "
        "SELECT 'visto', MAX(COALESCE((SELECT MAX(id) FROM notificaciones), 0), "
        "COALESCE((SELECT valor FROM estado WHERE clave = 'visto'), 0))"
    )
    _ejecutar("DELETE FROM estado WHERE clave = 'vistas_sueltas'")


def marcar_vista(ids: list[int]) -> None:
    """Las de `ids` como vistas (al cerrar su aviso flotante), sin tocar las demás que no has visto.
    Si ya no queda ninguna sin ver por debajo, avanza la marca de vistas y las olvida."""
    try:
        with closing(_conectar()) as con, con:
            con.execute("BEGIN IMMEDIATE")
            fila = con.execute("SELECT valor FROM estado WHERE clave = 'visto'").fetchone()
            visto = int(fila["valor"]) if fila else 0
            sueltas = _sueltas(con, visto) | {int(i) for i in ids if int(i) > visto}
            for (id_notif,) in con.execute("SELECT id FROM notificaciones WHERE id > ? ORDER BY id", (visto,)).fetchall():
                if int(id_notif) not in sueltas:
                    break
                visto = int(id_notif)
            sueltas = sorted(i for i in sueltas if i > visto)
            con.execute("INSERT OR REPLACE INTO estado (clave, valor) VALUES ('visto', ?)", (visto,))
            if sueltas:
                con.execute("INSERT OR REPLACE INTO estado (clave, valor) VALUES ('vistas_sueltas', ?)", (json.dumps(sueltas),))
            else:
                con.execute("DELETE FROM estado WHERE clave = 'vistas_sueltas'")
    except (sqlite3.Error, OSError):
        pass


def exportar() -> list[dict]:
    """Todas, de más vieja a más nueva, tal como están guardadas (sin el id, que es de cada instancia)."""
    try:
        with closing(_conectar()) as con:
            filas = con.execute("SELECT creada, titulo, mensaje, canales FROM notificaciones ORDER BY creada, id")
            return [dict(f) for f in filas]
    except (sqlite3.Error, OSError):
        return []


def las_que_faltan(filas: list[dict]) -> list[dict]:
    """De estas notificaciones de otra instancia, las que no están aquí (y son válidas)."""

    def clave(f: dict) -> tuple:
        # Solo letras sin acento y números: si el archivo se guardó con Excel, perdió los emojis.
        return round(float(f["creada"]), 3), re.sub(r"[^A-Za-z0-9]", "", f"{f['titulo']}{f['mensaje']}")

    vistas = {clave(f) for f in exportar()}
    salida = []
    for f in filas:
        try:
            limpia = {k: str(f.get(k) or "").strip() for k in ("titulo", "mensaje", "canales")}
            limpia["creada"] = float(f["creada"])
            datetime.fromtimestamp(limpia["creada"], _TZ_NY)
        except (KeyError, TypeError, ValueError, OverflowError, OSError):
            continue
        if limpia["titulo"] and clave(limpia) not in vistas:
            vistas.add(clave(limpia))
            salida.append(limpia)
    return salida


def importar(filas: list[dict]) -> list[int]:
    """Añade notificaciones de otra instancia y devuelve sus ids.

    Llevan ids negativos: quedan detrás de las de aquí y ya vistas, así que no suenan ni salen como nuevas."""
    if not filas:
        return []
    try:
        with closing(_conectar()) as con, con:
            con.execute("BEGIN IMMEDIATE")
            total, menor = con.execute("SELECT COUNT(*), COALESCE(MIN(id), 0) FROM notificaciones").fetchone()
            caben = sorted(filas, key=lambda f: f["creada"], reverse=True)[: max(0, MAX_ENTRADAS - int(total))]
            ids = [min(0, int(menor)) - n for n in range(1, len(caben) + 1)]
            con.executemany(
                "INSERT INTO notificaciones (id, creada, titulo, mensaje, canales) VALUES (?, ?, ?, ?, ?)",
                [(i, f["creada"], f["titulo"], f["mensaje"], f["canales"]) for i, f in zip(ids, caben)],
            )
            return ids
    except (sqlite3.Error, OSError):
        return []


def borrar(*ids: int) -> None:
    if ids:
        marcas = ",".join("?" * len(ids))
        _ejecutar(f"DELETE FROM notificaciones WHERE id IN ({marcas})", tuple(int(i) for i in ids))


def borrar_hasta(id_maximo: int) -> None:
    """Borra todas hasta `id_maximo`: una que llegue justo al hacer clic no se pierde sin verse."""
    _ejecutar("DELETE FROM notificaciones WHERE id <= ?", (int(id_maximo),))
