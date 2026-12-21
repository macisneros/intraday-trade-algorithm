"""
Cola de trabajos entre la interfaz y el motor en segundo plano.

La interfaz encarga un trabajo (p. ej. una grabación retrospectiva) y el motor lo procesa.
El estado y el avance viven en una base SQLite (`.motor/cola_trabajos.db`), así que el trabajo
no se pierde aunque se recargue la página o se reinicie Streamlit. Los datos de entrada
(velas, parámetros) se guardan aparte en `.motor/trabajos/<id>.pkl` y se borran al terminar.

Este módulo NO importa streamlit.
"""
from __future__ import annotations

import json
import os
import pickle
import sqlite3
import time
import uuid
from pathlib import Path

from nucleo import motor_estado

_COLA_TRABAJOS_REV = 1

ESTADOS_ACTIVOS = ("pendiente", "preparando", "en_curso")
ESTADOS_FINALES = ("completado", "cancelado", "error")


def _ruta_db() -> Path:
    return motor_estado.carpeta_motor() / "cola_trabajos.db"


def _carpeta_datos() -> Path:
    c = motor_estado.carpeta_motor() / "trabajos"
    c.mkdir(parents=True, exist_ok=True)
    return c


def _ruta_datos(id_trabajo: str) -> Path:
    return _carpeta_datos() / f"{id_trabajo}.pkl"


def _conectar() -> sqlite3.Connection:
    con = sqlite3.connect(str(_ruta_db()), timeout=30)
    try:
        con.execute("PRAGMA journal_mode=WAL")
    except sqlite3.DatabaseError:
        pass
    con.execute(
        """CREATE TABLE IF NOT EXISTS trabajos (
            id TEXT PRIMARY KEY,
            tipo TEXT NOT NULL,
            estado TEXT NOT NULL,
            info TEXT NOT NULL DEFAULT '{}',
            cancelar INTEGER NOT NULL DEFAULT 0,
            consumido INTEGER NOT NULL DEFAULT 0,
            creado REAL NOT NULL,
            actualizado REAL NOT NULL
        )"""
    )
    con.commit()
    return con


def _fila_a_dict(fila) -> dict:
    id_t, tipo, estado, info, cancelar, consumido, creado, actualizado = fila
    try:
        d = json.loads(info or "{}")
    except Exception:
        d = {}
    if not isinstance(d, dict):
        d = {}
    d.update(
        {
            "id": id_t,
            "tipo": tipo,
            "estado": estado,
            "cancelar": bool(cancelar),
            "consumido": bool(consumido),
            "creado": creado,
            "actualizado": actualizado,
        }
    )
    return d


_COLS = "id, tipo, estado, info, cancelar, consumido, creado, actualizado"


# ------------------------------------------------------------------ lado de la interfaz
def encolar(tipo: str, datos: dict, info: dict, *, clave_unica: str | None = None) -> str | None:
    """
    Encola un trabajo si no hay otro activo en conflicto. Devuelve su id (o None si ya hay uno).
    - Sin `clave_unica`: a lo sumo un trabajo activo de ese `tipo`.
    - Con `clave_unica` (p. ej. el marco temporal `"5m"`, `"15m"`…): permite varios trabajos activos
      en simultáneo siempre que tengan distinta `clave_unica` (guardada en `info["marco"]`).
    `datos` se guarda en un archivo aparte (puede ser grande); `info` es el estado visible (JSON).
    """
    id_t = uuid.uuid4().hex
    ahora = time.time()
    ruta = _ruta_datos(id_t)
    tmp = ruta.with_name(ruta.name + ".tmp")
    tmp.write_bytes(pickle.dumps(datos, protocol=pickle.HIGHEST_PROTOCOL))
    os.replace(tmp, ruta)
    con = _conectar()
    try:
        con.execute("BEGIN IMMEDIATE")
        filas_act = con.execute(
            f"SELECT info FROM trabajos WHERE tipo=? AND estado IN ({','.join('?' * len(ESTADOS_ACTIVOS))})",
            (tipo, *ESTADOS_ACTIVOS),
        ).fetchall()
        conflicto = False
        if clave_unica is None:
            conflicto = bool(filas_act)
        else:
            clave_norm = str(clave_unica).strip()
            for (info_raw,) in filas_act:
                try:
                    d_act = json.loads(info_raw or "{}")
                except Exception:
                    d_act = {}
                if str((d_act or {}).get("marco", "")).strip() == clave_norm:
                    conflicto = True
                    break
        if conflicto:
            con.execute("ROLLBACK")
            ruta.unlink(missing_ok=True)
            return None
        con.execute(
            "INSERT INTO trabajos (id, tipo, estado, info, creado, actualizado) VALUES (?,?,?,?,?,?)",
            (id_t, tipo, "pendiente", json.dumps(info, default=str), ahora, ahora),
        )
        con.execute("COMMIT")
    finally:
        con.close()
    return id_t


def listar_no_consumidos(tipo: str) -> list[dict]:
    """Todos los trabajos de ese tipo aún no recogidos (activos y terminados), del más nuevo al más viejo."""
    try:
        con = _conectar()
    except Exception:
        return []
    try:
        filas = con.execute(
            f"SELECT {_COLS} FROM trabajos WHERE tipo=? AND consumido=0 ORDER BY creado DESC",
            (tipo,),
        ).fetchall()
    finally:
        con.close()
    if not filas:
        return []
    motor_vivo: bool | None = None
    salida: list[dict] = []
    for fila in filas:
        t = _fila_a_dict(fila)
        if t["estado"] in ESTADOS_ACTIVOS:
            if motor_vivo is None:
                motor_vivo = motor_estado.motor_activo()
            if not motor_vivo:
                actualizar(
                    t["id"],
                    estado="error",
                    error="El motor en segundo plano se detuvo antes de terminar.",
                    fin_epoch=time.time(),
                )
                t["estado"] = "error"
                t["error"] = "El motor en segundo plano se detuvo antes de terminar."
        salida.append(t)
    return salida


def ultimo_no_consumido(tipo: str) -> dict | None:
    """El trabajo más reciente de ese tipo que la interfaz aún no ha recogido."""
    todos = listar_no_consumidos(tipo)
    return todos[0] if todos else None


def pedir_cancelacion(id_trabajo: str) -> None:
    """Cancela al instante (libera el bloqueo); el motor se detiene en el siguiente bloque."""
    con = _conectar()
    try:
        con.execute("BEGIN IMMEDIATE")
        fila = con.execute(f"SELECT {_COLS} FROM trabajos WHERE id=?", (id_trabajo,)).fetchone()
        if fila and fila[2] in ESTADOS_ACTIVOS:
            t = _fila_a_dict(fila)
            info = {k: v for k, v in t.items() if k not in ("id", "tipo", "estado", "cancelar", "consumido", "creado", "actualizado")}
            info["fin_epoch"] = time.time()
            con.execute(
                "UPDATE trabajos SET estado='cancelado', cancelar=1, info=?, actualizado=? WHERE id=?",
                (json.dumps(info, default=str), time.time(), id_trabajo),
            )
        con.execute("COMMIT")
    finally:
        con.close()


def marcar_consumido(id_trabajo: str) -> bool:
    """Marca el trabajo como recogido. Devuelve True solo para quien lo marcó primero."""
    con = _conectar()
    try:
        cur = con.execute(
            "UPDATE trabajos SET consumido=1, actualizado=? WHERE id=? AND consumido=0",
            (time.time(), id_trabajo),
        )
        con.commit()
        return cur.rowcount > 0
    finally:
        con.close()


# ------------------------------------------------------------------ lado del motor
def tomar_siguiente() -> tuple[dict, dict] | None:
    """Reserva el trabajo pendiente más antiguo. Devuelve (info, datos) o None."""
    con = _conectar()
    try:
        con.execute("BEGIN IMMEDIATE")
        fila = con.execute(
            f"SELECT {_COLS} FROM trabajos WHERE estado='pendiente' ORDER BY creado LIMIT 1"
        ).fetchone()
        if not fila:
            con.execute("ROLLBACK")
            return None
        con.execute(
            "UPDATE trabajos SET estado='preparando', actualizado=? WHERE id=?",
            (time.time(), fila[0]),
        )
        con.execute("COMMIT")
    finally:
        con.close()
    t = _fila_a_dict(fila)
    t["estado"] = "preparando"
    try:
        datos = pickle.loads(_ruta_datos(t["id"]).read_bytes())
    except Exception as exc:
        actualizar(t["id"], estado="error", error=f"No se pudieron leer los datos del trabajo: {exc}",
                   fin_epoch=time.time())
        return None
    return t, datos


def actualizar(id_trabajo: str, **cambios) -> bool:
    """
    Actualiza estado/avance. Nunca pisa una cancelación. Devuelve True si se pidió cancelar
    (el motor debe detenerse).
    """
    con = _conectar()
    try:
        con.execute("BEGIN IMMEDIATE")
        fila = con.execute(f"SELECT {_COLS} FROM trabajos WHERE id=?", (id_trabajo,)).fetchone()
        if not fila:
            con.execute("ROLLBACK")
            return True
        t = _fila_a_dict(fila)
        cancelado = t["estado"] == "cancelado" or t["cancelar"]
        estado_nuevo = cambios.pop("estado", None)
        if cancelado:
            estado_nuevo = "cancelado"
        elif t["estado"] in ESTADOS_FINALES and estado_nuevo not in ESTADOS_FINALES:
            # Ya se dio por terminado (p. ej. la interfaz lo marcó como error porque el latido caducó):
            # no se reabre, y se pide al motor que deje de trabajar en él.
            estado_nuevo = t["estado"]
            cancelado = True
        info = {k: v for k, v in t.items() if k not in ("id", "tipo", "estado", "cancelar", "consumido", "creado", "actualizado")}
        info.update(cambios)
        con.execute(
            "UPDATE trabajos SET estado=?, info=?, actualizado=? WHERE id=?",
            (estado_nuevo or t["estado"], json.dumps(info, default=str), time.time(), id_trabajo),
        )
        con.execute("COMMIT")
    finally:
        con.close()
    if (estado_nuevo or t["estado"]) in ESTADOS_FINALES:
        _ruta_datos(id_trabajo).unlink(missing_ok=True)
    return cancelado


def reencolar_interrumpidos() -> int:
    """Al arrancar el motor: trabajos que quedaron a medias vuelven a la cola (la grabación no duplica)."""
    con = _conectar()
    try:
        cur = con.execute(
            "UPDATE trabajos SET estado='pendiente', actualizado=? WHERE estado IN ('preparando','en_curso') AND cancelar=0",
            (time.time(),),
        )
        con.commit()
        return cur.rowcount
    finally:
        con.close()


def limpiar_viejos(dias: float = 7.0) -> None:
    limite = time.time() - dias * 86400
    con = _conectar()
    try:
        ids = [r[0] for r in con.execute(
            "SELECT id FROM trabajos WHERE actualizado < ? AND estado IN ('completado','cancelado','error')",
            (limite,),
        )]
        con.execute(
            "DELETE FROM trabajos WHERE actualizado < ? AND estado IN ('completado','cancelado','error')",
            (limite,),
        )
        con.commit()
    finally:
        con.close()
    for i in ids:
        _ruta_datos(i).unlink(missing_ok=True)
