"""Autoajuste del ancho de columnas en TODAS las tablas de la interfaz.

Envuelve `st.dataframe` y `st.data_editor` (también `col.dataframe(...)`, `with c: st.dataframe`)
para que cada columna tenga el ancho de su texto más largo, encabezado incluido, y no se corte
nada. Las tablas que se añadan en el futuro quedan cubiertas sin tocar su código.

Excepción a propósito: los `data_editor` sin `key` o con filas dinámicas (`num_rows` distinto de
"fixed"). En esos, Streamlit usa la configuración de columnas como parte de la identidad del
widget, así que cambiar anchos mientras escribes reiniciaría la edición. Se dejan como están.
"""

from __future__ import annotations

import pandas as pd

PX_POR_CARACTER = 8.6
RELLENO_PX = 34  # márgenes de celda + icono de ayuda / orden en el encabezado
MINIMO_PX = 56
MAXIMO_PX = 460
_FILAS_MUESTRA = 2000


def _largo_columna(serie: pd.Series, fmt: str | None) -> int:
    """Caracteres del valor más largo de la columna, tal como se va a mostrar."""
    s = serie.dropna()
    if s.empty:
        return 0
    if len(s) > _FILAS_MUESTRA:
        s = s.iloc[:_FILAS_MUESTRA]
    if pd.api.types.is_bool_dtype(s):
        return 5
    if pd.api.types.is_numeric_dtype(s):
        extremos = [float(s.min()), float(s.max())]
        largo = 0
        for v in extremos:
            txt = None
            if fmt and "%" in str(fmt):
                try:
                    txt = str(fmt) % v
                except (TypeError, ValueError):
                    txt = None
            if txt is None:
                txt = f"{v:,.2f}" if not float(v).is_integer() else f"{int(v):,}"
            largo = max(largo, len(txt))
        return largo
    try:
        return int(s.astype(str).str.len().max())
    except Exception:
        return 0


def ajustar_anchos_columnas(
    df: pd.DataFrame,
    config: dict | None,
    columnas: list | None = None,
) -> dict:
    """Copia de `column_config` con el ancho (px) de cada columna ajustado a su contenido."""
    cfg = dict(config or {})
    if not isinstance(df, pd.DataFrame) or df.empty and len(df.columns) == 0:
        return cfg
    for col in (columnas if columnas is not None else df.columns):
        if col not in df.columns:
            continue
        entrada = cfg.get(col)
        if entrada is None and col in cfg:
            continue  # columna oculta a propósito
        if isinstance(entrada, str):
            entrada = {"label": entrada}
        entrada = dict(entrada) if isinstance(entrada, dict) else {}
        etiqueta = str(entrada.get("label") or col)
        fmt = (entrada.get("type_config") or {}).get("format")
        largo = max(len(etiqueta) + 2, _largo_columna(df[col], fmt))
        entrada["width"] = int(min(MAXIMO_PX, max(MINIMO_PX, largo * PX_POR_CARACTER + RELLENO_PX)))
        cfg[col] = entrada
    return cfg


def _df_de(data) -> pd.DataFrame | None:
    if isinstance(data, pd.DataFrame):
        return data
    datos_styler = getattr(data, "data", None)
    if isinstance(datos_styler, pd.DataFrame) and hasattr(data, "to_html"):
        return datos_styler
    return None


def _con_anchos(data, kwargs: dict) -> dict:
    try:
        df = _df_de(data)
        if df is None or len(df.columns) == 0:
            return kwargs
        if not all(isinstance(c, str) for c in df.columns):
            return kwargs
        orden = kwargs.get("column_order")
        columnas = [c for c in orden if c in df.columns] if orden else list(df.columns)
        nuevo = dict(kwargs)
        nuevo["column_config"] = ajustar_anchos_columnas(df, kwargs.get("column_config"), columnas)
        return nuevo
    except Exception:
        return kwargs  # nunca romper una tabla por el autoajuste


def instalar_autoajuste_tablas() -> None:
    """Instala (una sola vez por proceso, idempotente ante recargas) el envoltorio de anchos."""
    from streamlit.elements.arrow import ArrowMixin
    from streamlit.elements.widgets.data_editor import DataEditorMixin

    if not hasattr(ArrowMixin, "_warren_dataframe_original"):
        ArrowMixin._warren_dataframe_original = ArrowMixin.dataframe
    if not hasattr(DataEditorMixin, "_warren_data_editor_original"):
        DataEditorMixin._warren_data_editor_original = DataEditorMixin.data_editor

    def dataframe(self, data=None, *args, **kwargs):
        return ArrowMixin._warren_dataframe_original(self, data, *args, **_con_anchos(data, kwargs))

    def data_editor(self, data, *args, **kwargs):
        if kwargs.get("key") is not None and kwargs.get("num_rows", "fixed") == "fixed":
            kwargs = _con_anchos(data, kwargs)
        return DataEditorMixin._warren_data_editor_original(self, data, *args, **kwargs)

    dataframe.__doc__ = ArrowMixin._warren_dataframe_original.__doc__
    data_editor.__doc__ = DataEditorMixin._warren_data_editor_original.__doc__
    ArrowMixin.dataframe = dataframe
    DataEditorMixin.data_editor = data_editor

    # `st.dataframe` / `st.data_editor` se enlazaron al importar streamlit: re-enlazarlos.
    import types

    import streamlit as st

    st.dataframe = types.MethodType(dataframe, st._main)
    st.data_editor = types.MethodType(data_editor, st._main)
