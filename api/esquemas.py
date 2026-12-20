"""Modelos Pydantic de respuesta para la API FastAPI de Warren Strategy.

Este módulo NO importa ui/ ni streamlit.
"""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class SaludMotorResponse(BaseModel):
    activo: bool
    sano: bool
    motivo: str = ""
    pid: int | None = None
    ultimo_latido_ts: float | None = None
    edad_latido_seg: float | None = None
    ultimo_ciclo: dict[str, Any] | None = None
    datos_vivo_disponibles: bool = False
    datos_vivo_id: str | None = None
    datos_vivo_descargado_en: float | None = None
    marco_publicado: str | None = None


class ConfigResponse(BaseModel):
    marco_activo: str
    marcos_validos: list[str]
    ntfy_tema_configurado: bool
    config: dict[str, Any]


class ConfigMarcoResponse(BaseModel):
    marco: str
    es_marco_activo: bool
    tiene_ajustes_guardados: bool
    evaluacion: dict[str, Any] = Field(default_factory=dict)
    notificaciones: dict[str, Any] = Field(default_factory=dict)
    estado_ui: dict[str, Any] = Field(default_factory=dict)


class CuadroResponse(BaseModel):
    disponible: bool
    marco_solicitado: str
    marco_publicado: str | None = None
    motor_activo: bool = False
    datos_id: str | None = None
    slot: int | None = None
    descargado_en: float | None = None
    motivo: str = ""
    total: int = 0
    filas: list[dict[str, Any]] = Field(default_factory=list)
    indicadores: list[dict[str, Any]] | None = None


class VelaItem(BaseModel):
    timestamp: str
    open: float | None = None
    high: float | None = None
    low: float | None = None
    close: float | None = None
    volume: float | None = None
    indicadores: dict[str, Any] | None = None


class VelasResponse(BaseModel):
    disponible: bool
    ticker: str
    marco: str
    datos_id: str | None = None
    descargado_en: float | None = None
    motivo: str = ""
    total: int = 0
    velas: list[VelaItem] = Field(default_factory=list)


class NotificacionItem(BaseModel):
    id: int
    creada: float
    titulo: str
    mensaje: str
    canales: list[str]
    tipo: str
    activo: str
    activos: list[str]
    marco: str


class NotificacionesResponse(BaseModel):
    total_historial: int = 0
    total_filtradas: int
    devueltas: int
    offset: int
    limite: int
    no_vistas: int
    visto_id: int = 0
    ultimo_id: int
    activos_disponibles: list[str] = Field(default_factory=list)
    items: list[NotificacionItem] = Field(default_factory=list)


class PosicionesResponse(BaseModel):
    total: int
    abiertas: int
    cerradas: int
    devueltas: int
    posiciones: list[dict[str, Any]] = Field(default_factory=list)


class PresetItem(BaseModel):
    nombre: str
    secciones: list[str]
    actualizado_en: str = ""
    ntfy_tema_incluido_y_omitido: bool = False
    datos: dict[str, Any] = Field(default_factory=dict)


class PresetsResponse(BaseModel):
    total: int
    secciones_disponibles: dict[str, str] = Field(default_factory=dict)
    presets: list[PresetItem] = Field(default_factory=list)
