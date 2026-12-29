import copy
from datetime import datetime
from zoneinfo import ZoneInfo
import numpy as np
import pandas as pd
import config
from nucleo import pares
from stop_loss_calculator import (
    calcular_distancia_stop_loss,
    calcular_ejecucion_trade,
    normalizar_metodo_sl,
)
from advisor.contexto_evaluador import ContextoMercadoMixin
from advisor.desaceleracion import (
    ESTADO_COMPRA,
    ESTADO_COMPRA_DESAC,
    ESTADO_VENTA,
    ESTADO_VENTA_DESAC,
    VEREDICTO_NEUTRAL_LATERAL,
    VEREDICTOS_NEUTRALES,
    MARCOS_REINICIO_SESION,
    _construir_series_historicas,
    _velas_confirmacion,
    estado_senal_simple,
    evaluar_maquina_estados_tendencia,
    normalizar_sensibilidad_desaceleracion,
)
from advisor.indicadores_estrategias import IndicadoresEstrategiasMixin


class MultiTimeframeIntradayAdvisor(
    ContextoMercadoMixin, IndicadoresEstrategiasMixin
):
    """Evalúa confluencia técnica bidireccional ponderada (rango estrictamente [-10.0, +10.0])."""

    MARCOS_INTRADIA = ("5m", "15m", "1h")
    MARCOS_SWING = ("4h", "1D", "1W")
    MARCOS_VALIDOS = ("5m", "15m", "1h", "4h", "1D", "1W")
    MODOS_BUSQUEDA_1D_VALIDOS = ("Solo compras", "Solo ventas", "A favor de 1D")

    def __init__(
        self,
        capital: float = 25000.0,
        riesgo_pct: float = 0.01,
        ratio_rr: float = 2.0,
        umbral_veredicto: float = 7.00,
        filtros_combustible_activos: bool = False,
        rvol_min_senal: float = getattr(config, "RVOL_MIN_SENAL", 1.10),
        rvol_min_ruptura: float = getattr(config, "RVOL_MIN_RUPTURA", 1.25),
        rango_orb_min_pct: float = getattr(config, "RANGO_ORB_MIN_PCT", 0.25),
        exigir_alineacion_mtf: bool = getattr(config, "EXIGIR_ALINEACION_MTF", True),
        mtf_modo_seleccion: str = getattr(config, "MTF_MODO_SELECCION", "Automático"),
        marcos_consenso_mtf: list[str] | tuple[str, ...] | None = getattr(
            config, "MARCOS_CONSENSO_MTF", ["5m", "15m", "1h"]
        ),
        busqueda_direccional_1d: bool = getattr(
            config, "BUSQUEDA_DIRECCIONAL_1D", False
        ),
        modo_busqueda_1d: str = getattr(config, "MODO_BUSQUEDA_1D", "Solo compras"),
        consenso_mtf_estricto: bool = getattr(config, "CONSENSO_MTF_ESTRICTO", True),
        ponderacion_personalizada_activa: bool = getattr(
            config, "PONDERACION_PERSONALIZADA_ACTIVA", False
        ),
        peso_estrategias: float = getattr(config, "PESO_ESTRATEGIAS", 0.50),
        peso_indicadores: float = getattr(config, "PESO_INDICADORES", 0.30),
        peso_flujo: float = getattr(config, "PESO_FLUJO", 0.20),
        modo_macro: str = getattr(config, "MODO_MACRO", "NORMAL"),
        sesgo_macro: str = getattr(config, "SESGO_MACRO", "NEUTRAL"),
        contexto_macro_activo: bool = getattr(config, "CONTEXTO_MACRO_ACTIVO", True),
        bloquear_evento_macro: bool = getattr(
            config, "BLOQUEAR_EVENTO_MACRO", False
        ),
        ventana_macro_min: int = getattr(config, "VENTANA_MACRO_MIN", 15),
        mult_evento_macro: float = getattr(config, "MULT_EVENTO_MACRO", 0.65),
        eventos_macro: list[dict] | pd.DataFrame | None = None,
        pausa_inmediata_noticia: bool = False,
        alcance_pausa_noticia: str = "Todos los activos",
        tickers_pausa_noticia: str = "",
        hora_ref_macro: str | None = None,
        fecha_ref_macro: str | None = None,
        metodo_sl: str = getattr(config, "METODO_SL", "ATR + Piso mínimo"),
        mult_atr_sl: float = getattr(config, "MULT_ATR_SL", 1.50),
        piso_sl_pct: float = getattr(config, "PISO_SL_PCT", 0.20),
        tipo_piso_sl: str = getattr(config, "TIPO_PISO_SL", "%"),
        sl_pct_fijo: float = getattr(config, "SL_PCT_FIJO", 0.50),
        lookback_estructura_sl: int = getattr(
            config, "LOOKBACK_ESTRUCTURA_SL", 20
        ),
        mult_rango_sl: float = getattr(config, "MULT_RANGO_SL", 1.00),
        delta_sl_valor: float | None = None,
        tipo_delta_sl: str = getattr(config, "TIPO_DELTA_SL", "%"),
        delta_sl_pct: float = getattr(config, "DELTA_SL_PCT", 0.10),
        exposicion_max_pct: float = getattr(config, "EXPOSICION_MAX_TRADE_PCT", 50.0),
        permitir_fraccionadas: bool = getattr(config, "PERMITIR_ACCIONES_FRACCIONADAS", False),
        apalancamiento: float = pares.APALANCAMIENTO,
        gestion_riesgo_activa: bool = getattr(config, "GESTION_RIESGO_ACTIVA", True),
        filtro_anti_chasing: bool = getattr(config, "FILTRO_ANTI_CHASING", True),
        max_ext_vwap_atr: float = getattr(config, "MAX_EXT_VWAP_ATR", 2.50),
        filtro_regimen_chop: bool = getattr(config, "FILTRO_REGIMEN_CHOP", True),
        mod_confluencia_regimen: bool | None = None,
        mod_confluencia_setup: bool | None = None,
        mod_confluencia_rvol: bool = getattr(config, "MOD_CONFLUENCIA_RVOL", True),
        mod_confluencia_ext_espacio: bool = getattr(
            config, "MOD_CONFLUENCIA_EXT_ESPACIO", True
        ),
        mult_estructura_activo: bool | None = None,
        filtro_calidad_vela: bool = getattr(config, "FILTRO_CALIDAD_VELA", True),
        filtro_espacio_niveles: bool = getattr(config, "FILTRO_ESPACIO_NIVELES", True),
        espacio_min_tp_pct: float = getattr(config, "ESPACIO_MIN_TP_PCT", 50.0),
        espacio_min_atr: float = getattr(config, "ESPACIO_MIN_ATR", 1.50),
        objetivo_r_calibracion: float = 1.0,
        sl_cfg_calibracion: dict | None = None,
        espacio_solo_con_veredicto: bool = getattr(
            config, "ESPACIO_SOLO_CON_VEREDICTO", False
        ),
        espacio_incluir_orb: bool = getattr(config, "ESPACIO_INCLUIR_ORB", True),
        deteccion_desaceleracion_activa: bool = getattr(
            config, "DETECCION_DESACELERACION_ACTIVA", True
        ),
        sensibilidad_desaceleracion: str = getattr(
            config, "SENSIBILIDAD_DESACELERACION", "Balanceada"
        ),
        desac_al_bajar_umbral: bool = getattr(
            config, "DESAC_AL_BAJAR_UMBRAL", False
        ),
        absorcion_impulso_activa: bool = getattr(
            config, "ABSORCION_IMPULSO_ACTIVA", True
        ),
        absorcion_en_ventas: bool = getattr(
            config, "ABSORCION_EN_VENTAS", False
        ),
        pausa_sana_impulso_activa: bool = getattr(
            config, "PAUSA_SANA_IMPULSO_ACTIVA", True
        ),
        desac_umbral_bajar: float = getattr(
            config, "DESAC_UMBRAL_BAJAR", 7.0
        ),
        confirmacion_entrada_activa: bool = getattr(
            config, "CONFIRMACION_ENTRADA_ACTIVA", False
        ),
        confirmacion_entrada_velas: int = getattr(
            config, "CONFIRMACION_ENTRADA_VELAS", 2
        ),
        confirmacion_quiebre_activa: bool = getattr(
            config, "CONFIRMACION_QUIEBRE_ACTIVA", False
        ),
        confirmacion_quiebre_velas: int = getattr(
            config, "CONFIRMACION_QUIEBRE_VELAS", 2
        ),
        etiqueta_neutral_lateral: bool = getattr(
            config, "ETIQUETA_NEUTRAL_LATERAL", False
        ),
        ignorar_saltos_indicadores: bool = getattr(
            config, "IGNORAR_SALTOS_INDICADORES", False
        ),
        histeresis_activa: bool = getattr(config, "HISTERESIS_ACTIVA", False),
        histeresis_umbral_mantener: float = getattr(
            config, "HISTERESIS_UMBRAL_MANTENER", 4.0
        ),
        desac_salida_personalizada_activa: bool = getattr(
            config, "DESAC_SALIDA_PERSONALIZADA_ACTIVA", False
        ),
        desac_salida_por_confluencia: bool = getattr(
            config, "DESAC_SALIDA_POR_CONFLUENCIA", True
        ),
        desac_umbral_confluencia_salida: float = getattr(
            config, "DESAC_UMBRAL_CONFLUENCIA_SALIDA", 2.0
        ),
        desac_salida_por_impulso: bool = getattr(
            config, "DESAC_SALIDA_POR_IMPULSO", True
        ),
        desac_umbral_impulso_salida: float = getattr(
            config, "DESAC_UMBRAL_IMPULSO_SALIDA", 20.0
        ),
    ):
        self.capital = float(capital)
        self.riesgo_pct = float(riesgo_pct)
        self.ratio_rr = float(ratio_rr)
        self.umbral_veredicto = float(umbral_veredicto)
        self.filtros_combustible_activos = bool(filtros_combustible_activos)
        self.rvol_min_senal = float(rvol_min_senal)
        self.rvol_min_ruptura = float(rvol_min_ruptura)
        self.rango_orb_min_pct = float(rango_orb_min_pct)
        self.exigir_alineacion_mtf = bool(exigir_alineacion_mtf)
        modo_mtf_limpio = str(mtf_modo_seleccion or "Automático").strip()
        self.mtf_modo_seleccion = (
            modo_mtf_limpio if modo_mtf_limpio in ("Automático", "Manual") else "Automático"
        )
        self.marcos_consenso_mtf = self._normalizar_marcos_consenso(
            marcos_consenso_mtf
        )
        self.consenso_mtf_estricto = bool(consenso_mtf_estricto)
        self.ponderacion_personalizada_activa = bool(
            ponderacion_personalizada_activa
        )
        self.peso_estrategias = float(peso_estrategias)
        self.peso_indicadores = float(peso_indicadores)
        self.peso_flujo = float(peso_flujo)
        self.modo_macro = str(modo_macro).strip().upper()
        self.sesgo_macro = str(sesgo_macro).strip().upper()
        self.contexto_macro_activo = bool(contexto_macro_activo)
        self.bloquear_evento_macro = bool(bloquear_evento_macro)
        self.ventana_macro_min = max(1, int(ventana_macro_min))
        self.mult_evento_macro = float(np.clip(mult_evento_macro, 0.20, 1.25))
        self.eventos_macro = eventos_macro
        self.pausa_inmediata_noticia = bool(pausa_inmediata_noticia)
        self.alcance_pausa_noticia = str(alcance_pausa_noticia).strip()
        self.tickers_pausa_noticia = str(tickers_pausa_noticia).strip().upper()
        self.hora_ref_macro = str(hora_ref_macro).strip() if hora_ref_macro else None
        # Día NY de esa hora, para los eventos con fecha.
        self.fecha_ref_macro = str(fecha_ref_macro).strip() if fecha_ref_macro else None
        self.busqueda_direccional_1d = bool(busqueda_direccional_1d)
        modo_limpio = str(modo_busqueda_1d).strip()
        self.modo_busqueda_1d = (
            modo_limpio
            if modo_limpio in self.MODOS_BUSQUEDA_1D_VALIDOS
            else "Solo compras"
        )
        self.metodo_sl = normalizar_metodo_sl(metodo_sl)
        self.mult_atr_sl = float(mult_atr_sl)
        self.piso_sl_pct = float(piso_sl_pct)
        tipo_piso_limpio = str(tipo_piso_sl or "%").strip()
        self.tipo_piso_sl = tipo_piso_limpio if tipo_piso_limpio in ("%", "$") else "%"
        self.sl_pct_fijo = float(sl_pct_fijo)
        self.lookback_estructura_sl = int(lookback_estructura_sl)
        self.mult_rango_sl = float(mult_rango_sl)
        tipo_delta_limpio = str(tipo_delta_sl or "%").strip()
        self.tipo_delta_sl = tipo_delta_limpio if tipo_delta_limpio in ("%", "$") else "%"
        self.delta_sl_pct = float(delta_sl_pct)
        self.delta_sl_valor = (
            float(delta_sl_valor)
            if delta_sl_valor is not None
            else float(delta_sl_pct)
        )
        self.exposicion_max_pct = float(np.clip(exposicion_max_pct, 5.0, 100.0))
        self.permitir_fraccionadas = bool(permitir_fraccionadas)
        self.apalancamiento = float(apalancamiento)
        self.gestion_riesgo_activa = bool(gestion_riesgo_activa)
        self.filtro_anti_chasing = bool(filtro_anti_chasing)
        self.max_ext_vwap_atr = max(0.5, float(max_ext_vwap_atr))
        self.filtro_regimen_chop = bool(filtro_regimen_chop)
        if mod_confluencia_regimen is None:
            self.mod_confluencia_regimen = (
                bool(mult_estructura_activo)
                if mult_estructura_activo is not None
                else bool(getattr(config, "MOD_CONFLUENCIA_REGIMEN", True))
            )
        else:
            self.mod_confluencia_regimen = bool(mod_confluencia_regimen)

        if mod_confluencia_setup is None:
            self.mod_confluencia_setup = (
                bool(mult_estructura_activo)
                if mult_estructura_activo is not None
                else bool(getattr(config, "MOD_CONFLUENCIA_SETUP", True))
            )
        else:
            self.mod_confluencia_setup = bool(mod_confluencia_setup)

        self.mult_estructura_activo = bool(
            self.mod_confluencia_regimen or self.mod_confluencia_setup
        )
        self.mod_confluencia_rvol = bool(mod_confluencia_rvol)
        self.mod_confluencia_ext_espacio = bool(mod_confluencia_ext_espacio)
        self.filtro_calidad_vela = bool(filtro_calidad_vela)
        self.filtro_espacio_niveles = bool(filtro_espacio_niveles)
        self.espacio_min_tp_pct = float(np.clip(espacio_min_tp_pct, 10.0, 95.0))
        self.espacio_min_atr = float(np.clip(espacio_min_atr, 0.25, 5.0))
        try:
            _obj_r_cal = float(objetivo_r_calibracion)
            if not np.isfinite(_obj_r_cal):
                _obj_r_cal = 1.0
        except (TypeError, ValueError):
            _obj_r_cal = 1.0
        self.objetivo_r_calibracion = round(
            round(float(np.clip(_obj_r_cal, 0.5, 10.0)) * 2.0) / 2.0, 1
        )
        _sl_cal_src = sl_cfg_calibracion if isinstance(sl_cfg_calibracion, dict) else {}
        _tipo_piso_cal = str(
            _sl_cal_src.get("tipo_piso_sl", getattr(config, "TIPO_PISO_SL", "%"))
        ).strip()
        if _tipo_piso_cal not in ("%", "$"):
            _tipo_piso_cal = "%"
        _tipo_delta_cal = str(
            _sl_cal_src.get("tipo_delta_sl", getattr(config, "TIPO_DELTA_SL", "%"))
        ).strip()
        if _tipo_delta_cal not in ("%", "$"):
            _tipo_delta_cal = "%"
        _delta_val_cal = max(
            0.0,
            float(
                _sl_cal_src.get(
                    "delta_sl_valor",
                    _sl_cal_src.get("delta_sl_pct", getattr(config, "DELTA_SL_PCT", 0.10)),
                )
            ),
        )
        self.sl_cfg_calibracion = {
            "metodo_sl": normalizar_metodo_sl(
                _sl_cal_src.get("metodo_sl", "ATR + Piso mínimo")
            ),
            "mult_atr_sl": float(
                np.clip(
                    float(_sl_cal_src.get("mult_atr_sl", getattr(config, "MULT_ATR_SL", 1.50))),
                    0.25,
                    6.00,
                )
            ),
            "piso_sl_pct": max(
                0.0,
                float(
                    _sl_cal_src.get(
                        "piso_sl_valor",
                        _sl_cal_src.get("piso_sl_pct", getattr(config, "PISO_SL_PCT", 0.20)),
                    )
                ),
            ),
            "tipo_piso_sl": _tipo_piso_cal,
            "sl_pct_fijo": float(
                np.clip(
                    float(_sl_cal_src.get("sl_pct_fijo", getattr(config, "SL_PCT_FIJO", 0.50))),
                    0.05,
                    10.00,
                )
            ),
            "lookback_estructura_sl": int(
                np.clip(
                    int(
                        round(
                            float(
                                _sl_cal_src.get(
                                    "lookback_estructura_sl",
                                    getattr(config, "LOOKBACK_ESTRUCTURA_SL", 20),
                                )
                            )
                        )
                    ),
                    5,
                    100,
                )
            ),
            "mult_rango_sl": float(
                np.clip(
                    float(_sl_cal_src.get("mult_rango_sl", getattr(config, "MULT_RANGO_SL", 1.00))),
                    0.25,
                    4.00,
                )
            ),
            "delta_sl_valor": _delta_val_cal,
            "tipo_delta_sl": _tipo_delta_cal,
            "delta_sl_pct": float(_delta_val_cal) if _tipo_delta_cal == "%" else 0.0,
        }
        self.espacio_solo_con_veredicto = bool(espacio_solo_con_veredicto)
        self.espacio_incluir_orb = bool(espacio_incluir_orb)
        self.deteccion_desaceleracion_activa = bool(deteccion_desaceleracion_activa)
        self.sensibilidad_desaceleracion = normalizar_sensibilidad_desaceleracion(
            sensibilidad_desaceleracion
        )
        self.desac_al_bajar_umbral = bool(desac_al_bajar_umbral)
        self.absorcion_impulso_activa = bool(absorcion_impulso_activa)
        self.absorcion_en_ventas = bool(absorcion_en_ventas)
        self.pausa_sana_impulso_activa = bool(pausa_sana_impulso_activa)
        self.desac_umbral_bajar = float(
            np.clip(float(desac_umbral_bajar), 2.0, 9.5)
        )
        self.confirmacion_entrada_activa = bool(confirmacion_entrada_activa)
        self.confirmacion_entrada_velas = int(np.clip(int(confirmacion_entrada_velas), 2, 5))
        self.confirmacion_quiebre_activa = bool(confirmacion_quiebre_activa)
        self.confirmacion_quiebre_velas = int(np.clip(int(confirmacion_quiebre_velas), 2, 5))
        self.etiqueta_neutral_lateral = bool(etiqueta_neutral_lateral)
        self.ignorar_saltos_indicadores = bool(ignorar_saltos_indicadores)
        self.histeresis_activa = bool(histeresis_activa)
        self.histeresis_umbral_mantener = float(
            np.clip(float(histeresis_umbral_mantener), 1.0, 9.5)
        )
        self.desac_salida_personalizada_activa = bool(
            desac_salida_personalizada_activa
        )
        self.desac_salida_por_confluencia = bool(desac_salida_por_confluencia)
        self.desac_umbral_confluencia_salida = float(
            np.clip(float(desac_umbral_confluencia_salida), 0.0, 10.0)
        )
        self.desac_salida_por_impulso = bool(desac_salida_por_impulso)
        self.desac_umbral_impulso_salida = float(
            np.clip(float(desac_umbral_impulso_salida), 0.0, 100.0)
        )

    @classmethod
    def estilo_de_marco(cls, marco: str) -> str:
        return "Swing Trading" if str(marco) in cls.MARCOS_SWING else "Day Trading"

    @classmethod
    def _normalizar_marcos_consenso(
        cls, marcos: list[str] | tuple[str, ...] | None
    ) -> list[str]:
        if marcos is None:
            return list(cls.MARCOS_INTRADIA)
        return [m for m in cls.MARCOS_VALIDOS if m in set(marcos)]

    def _obtener_pesos_efectivos(self) -> tuple[float, float, float]:
        if not self.ponderacion_personalizada_activa:
            return 0.50, 0.30, 0.20

        w_est = max(0.0, self.peso_estrategias)
        w_ind = max(0.0, self.peso_indicadores)
        w_flujo = max(0.0, self.peso_flujo)
        suma = w_est + w_ind + w_flujo

        if suma <= 0.0:
            return 0.50, 0.30, 0.20

        return w_est / suma, w_ind / suma, w_flujo / suma

    def _calcular_1r_y_objetivo_espacio(
        self,
        *,
        precio: float,
        atr: float,
        direccion: str,
        df_marco: pd.DataFrame | None,
        orb_high: float | None,
        orb_low: float | None,
    ) -> tuple[float, float]:
        """
        Devuelve (1R en dólares, objetivo +R) para evaluar Espacio en múltiplos de R:
        - Con Gestión de Riesgo activa: 1R = Stop Loss configurado y +R = ratio_rr.
        - Sin Gestión de Riesgo: 1R = ATR + Piso mínimo (defaults) y +R = objetivo_r_calibracion.
        """
        if self.gestion_riesgo_activa:
            stop_dist = calcular_distancia_stop_loss(
                precio=precio,
                atr=atr,
                veredicto=direccion,
                df_marco=df_marco,
                orb_high=orb_high,
                orb_low=orb_low,
                metodo_sl=self.metodo_sl,
                mult_atr_sl=self.mult_atr_sl,
                piso_sl_pct=self.piso_sl_pct,
                tipo_piso_sl=self.tipo_piso_sl,
                sl_pct_fijo=self.sl_pct_fijo,
                lookback_estructura_sl=self.lookback_estructura_sl,
                mult_rango_sl=self.mult_rango_sl,
                delta_sl_valor=self.delta_sl_valor,
                tipo_delta_sl=self.tipo_delta_sl,
                delta_sl_pct=self.delta_sl_pct,
            )
            rr_obj = float(self.ratio_rr)
        else:
            sl_cal = self.sl_cfg_calibracion
            stop_dist = calcular_distancia_stop_loss(
                precio=precio,
                atr=atr,
                veredicto=direccion,
                df_marco=df_marco,
                orb_high=orb_high,
                orb_low=orb_low,
                metodo_sl=sl_cal["metodo_sl"],
                mult_atr_sl=sl_cal["mult_atr_sl"],
                piso_sl_pct=sl_cal["piso_sl_pct"],
                tipo_piso_sl=sl_cal["tipo_piso_sl"],
                sl_pct_fijo=sl_cal["sl_pct_fijo"],
                lookback_estructura_sl=sl_cal["lookback_estructura_sl"],
                mult_rango_sl=sl_cal["mult_rango_sl"],
                delta_sl_valor=sl_cal["delta_sl_valor"],
                tipo_delta_sl=sl_cal["tipo_delta_sl"],
                delta_sl_pct=sl_cal["delta_sl_pct"],
            )
            rr_obj = float(self.objetivo_r_calibracion)
        return float(stop_dist), float(rr_obj)

    def _etiquetas_objetivo_espacio(self) -> tuple[str, str]:
        """Etiquetas (+R objetivo, método de 1R) usadas para medir Espacio en múltiplos de R."""
        if self.gestion_riesgo_activa:
            rr_obj = float(self.ratio_rr)
            metodo = str(self.metodo_sl)
        else:
            rr_obj = float(self.objetivo_r_calibracion)
            metodo = str(self.sl_cfg_calibracion.get("metodo_sl", "ATR + Piso mínimo"))
        return f"+{rr_obj:g}R", metodo

    def _detectar_divergencia_votos(
        self,
        df_m: pd.DataFrame,
        df_5m: pd.DataFrame | None,
        es_swing: bool,
        atr: float,
        ticker: str = "",
    ) -> dict:
        """Agotamiento: muchos votos de un lado pero velas de cuerpo pequeño → posible giro.

        1) Activación: una vela con al menos DIVERGENCIA_MIN_EST estrategias y
           DIVERGENCIA_MIN_IND indicadores del MISMO lado (p. ej. 2 LONG + 2 ALCISTA).
           Si después aparece una vela que cumple lo mismo del lado contrario, se reinicia.
        2) Desde la vela SIGUIENTE a la activación se empieza a medir el cuerpo de las velas.
        3) Con al menos DIVERGENCIA_VELAS velas medidas, se miran las últimas N: si el neto
           medio de votos sigue del lado activado (≥ DIVERGENCIA_MIN_VOTOS) y el cuerpo medio
           es ≤ DIVERGENCIA_CUERPO_MAX_ATR, se marca el giro al lado contrario.

        Usa solo datos hasta el cierre de cada vela (sin mirar al futuro). Es informativo:
        no cambia Confluencia, Sesgo ni Veredicto."""
        vacio = {"Divergencia": "-", "Div_Votos": None, "Div_Cuerpo_ATR": None}
        n = max(2, int(getattr(config, "DIVERGENCIA_VELAS", 3)))
        min_votos = float(getattr(config, "DIVERGENCIA_MIN_VOTOS", 4.0))
        cuerpo_max = float(getattr(config, "DIVERGENCIA_CUERPO_MAX_ATR", 0.30))
        min_est = int(getattr(config, "DIVERGENCIA_MIN_EST", 2))
        min_ind = int(getattr(config, "DIVERGENCIA_MIN_IND", 2))
        lookback = max(n + 1, int(getattr(config, "DIVERGENCIA_LOOKBACK", 12)))
        if (
            df_m is None or len(df_m) < lookback + 12 or not atr or atr <= 0.0
            or not isinstance(df_m.index, pd.DatetimeIndex)
        ):
            return vacio
        cols_est = ("E1_ORB", "E2_VWAP", "E3_ST", "E4_SQZ", "E5_VOL", "E6_PB")
        cols_ind = ("I1_EMA", "I2_ADX", "I3_RSI", "I4_BB")
        idx = df_m.index

        lado = 0            # +1 activado alcista, −1 activado bajista, 0 sin activar
        medidas: list[tuple[int, float, float, float]] = []  # (neto de votos, cuerpo, máx., mín.) desde la activación
        try:
            for k in range(lookback, 0, -1):
                pos = len(df_m) - k + 1  # velas hasta la k-ésima desde el final (incluida)
                sub_m = df_m.iloc[:pos]
                sub_5 = None
                orb_h = orb_l = None
                rango_orb = 0.0
                if isinstance(df_5m, pd.DataFrame) and not df_5m.empty:
                    corte = idx[pos] if pos < len(idx) else None
                    if corte is None:
                        sub_5 = df_5m
                    elif df_5m.index.is_monotonic_increasing:
                        # Mismo resultado que la máscara index < corte, sin recorrer todo el 5m.
                        sub_5 = df_5m.iloc[: df_5m.index.searchsorted(corte, side="left")]
                    else:
                        sub_5 = df_5m[df_5m.index < corte]
                    if not es_swing and not sub_5.empty:
                        orb_h, orb_l, rango_orb = self._metricas_orb_5m(sub_5)
                ind_k = self._evaluar_indicadores(sub_m, es_swing=es_swing) or {}
                est_k = self._evaluar_estrategias(
                    sub_m, sub_5, orb_h, orb_l, rango_orb, es_swing=es_swing
                ) or {}
                e_long = sum(est_k.get(c) == "LONG" for c in cols_est)
                e_short = sum(est_k.get(c) == "SHORT" for c in cols_est)
                i_alc = sum(ind_k.get(c) == "ALCISTA" for c in cols_ind)
                i_baj = sum(ind_k.get(c) == "BAJISTA" for c in cols_ind)
                activa_alc = e_long >= min_est and i_alc >= min_ind
                activa_baj = e_short >= min_est and i_baj >= min_ind

                if lado == 0 or (lado == 1 and activa_baj) or (lado == -1 and activa_alc):
                    # (Re)activación: esta vela solo dispara; se mide desde la siguiente.
                    if activa_alc and not activa_baj:
                        lado, medidas = 1, []
                    elif activa_baj and not activa_alc:
                        lado, medidas = -1, []
                    continue
                vela = sub_m.iloc[-1]
                medidas.append((
                    (e_long + i_alc) - (e_short + i_baj),
                    abs(float(vela["Close"]) - float(vela["Open"])),
                    float(vela["High"]),
                    float(vela["Low"]),
                ))
        except Exception:
            return vacio

        if lado == 0 or len(medidas) < n:
            return vacio
        ultimas = medidas[-n:]
        neto_medio = float(np.mean([m[0] for m in ultimas]))
        cuerpo_atr = float(np.mean([m[1] for m in ultimas])) / float(atr)
        info = {
            "Divergencia": "-",
            "Div_Votos": round(neto_medio, 1),
            "Div_Cuerpo_ATR": round(cuerpo_atr, 2),
        }
        # Nivel del giro: el techo (máximo) de las velas sin empuje si el giro es a la baja, o el piso
        # (mínimo) si es al alza. Es donde el precio se atascó pese a los votos.
        if cuerpo_atr <= cuerpo_max:
            if lado == 1 and neto_medio >= min_votos:
                techo = max(m[2] for m in ultimas)
                info["Divergencia"] = (
                    f"Posible Giro ↓ en {pares.texto(techo, ticker)} ({neto_medio:+.1f} · {cuerpo_atr:.2f} ATR)"
                )
            elif lado == -1 and neto_medio <= -min_votos:
                piso = min(m[3] for m in ultimas)
                info["Divergencia"] = (
                    f"Posible Giro ↑ en {pares.texto(piso, ticker)} ({neto_medio:+.1f} · {cuerpo_atr:.2f} ATR)"
                )
        return info

    @staticmethod
    def _combinar_divergencias(div_votos: dict, div_nivel: dict) -> dict:
        """Una sola columna Divergencia: primero la de nivel (la que mostró más ventaja) y luego la de votos."""
        out = dict(div_votos)
        txt_n = str(div_nivel.get("Div_Nivel", "-"))
        out["Div_Nivel"] = txt_n
        txt_v = str(div_votos.get("Divergencia", "-"))
        if txt_n not in ("", "-"):
            out["Divergencia"] = txt_n if txt_v in ("", "-") else f"{txt_n} · {txt_v}"
        return out

    def _detectar_divergencia_nivel(
        self,
        df_m: pd.DataFrame,
        df_spy: pd.DataFrame | None,
        marco: str,
        ticker: str,
        atr: float,
        df_5m: pd.DataFrame | None = None,
    ) -> dict:
        """Divergencia en nivel (probada en 5m): la última vela toca una RESISTENCIA (máx. de ayer, ORB High,
        VWAP+2σ o máximo de la sesión) llegando desde abajo con >= 3 indicadores BAJISTAS y ninguno alcista
        → posible giro ↓; o toca un SOPORTE (mín. de ayer, ORB Low, VWAP−2σ, mínimo de la sesión) llegando
        desde arriba con >= 3 indicadores ALCISTAS y ninguno bajista → posible giro ↑.
        Fuerza: +confluencia si otro nivel está a ≤ 0.3 ATR; +SPY si SPY tiene también >= 3 indicadores en
        ese sentido. Validación 5m: base 49% (no se muestra por defecto) · media 58% · fuerte 69%.
        Solo informativo."""
        vacio = {"Div_Nivel": "-"}
        if (
            not bool(getattr(config, "DIV_NIVEL_ACTIVA", True))
            or marco not in tuple(getattr(config, "DIV_NIVEL_MARCOS", ("5m",)))
            or df_m is None or len(df_m) < 20 or not atr or atr <= 0.0
            or not isinstance(df_m.index, pd.DatetimeIndex)
        ):
            return vacio
        try:
            toque = float(getattr(config, "DIV_NIVEL_TOQUE_ATR", 0.15)) * atr
            cierre_tol = float(getattr(config, "DIV_NIVEL_CIERRE_ATR", 0.10)) * atr
            llegada = max(1, int(getattr(config, "DIV_NIVEL_LLEGADA_VELAS", 3)))
            min_ind = int(getattr(config, "DIV_NIVEL_MIN_IND", 3))
            conf_tol = float(getattr(config, "DIV_NIVEL_CONFLUENCIA_ATR", 0.30)) * atr

            idx = df_m.index
            ts = idx[-1]
            if len(df_m) <= llegada + 1:
                return vacio
            h = float(df_m["High"].iloc[-1])
            l = float(df_m["Low"].iloc[-1])
            c = float(df_m["Close"].iloc[-1])
            c_prev = float(df_m["Close"].iloc[-1 - llegada])
            vu = float(df_m["VWAP_Upper_2"].iloc[-1]) if "VWAP_Upper_2" in df_m.columns else np.nan
            vl = float(df_m["VWAP_Lower_2"].iloc[-1]) if "VWAP_Lower_2" in df_m.columns else np.nan

            if marco in ("5m", "15m", "1h"):
                # Intradía: niveles de la sesión. La llegada (3 velas antes) debe ser de la misma sesión.
                if ts.strftime("%H:%M") < ("00:50" if pares.clase(ticker) else "09:50"):
                    return vacio
                fechas = idx.date
                hoy = fechas[-1]
                if fechas[-1 - llegada] != hoy:
                    return vacio
                sesion = df_m[fechas == hoy]
                previas = df_m[fechas < hoy]
                pdh = pdl = np.nan
                if not previas.empty:
                    ayer = previas[previas.index.date == previas.index.date[-1]]
                    pdh, pdl = float(ayer["High"].max()), float(ayer["Low"].min())
                # ORB: de las velas de 5m de hoy (en 15m/1h la primera vela ya es más larga que el ORB).
                base_orb = sesion
                if marco != "5m" and isinstance(df_5m, pd.DataFrame) and not df_5m.empty:
                    base_orb = df_5m[df_5m.index.date == hoy]
                orb = base_orb.between_time("09:30", "09:44") if not base_orb.empty else base_orb
                orbh = float(orb["High"].max()) if not orb.empty else np.nan
                orbl = float(orb["Low"].min()) if not orb.empty else np.nan
                antes = sesion.iloc[:-1]
                s_hi = float(antes["High"].max()) if not antes.empty else np.nan
                s_lo = float(antes["Low"].min()) if not antes.empty else np.nan
                resist = {"Máx. ayer": pdh, "ORB High": orbh, "VWAP+2σ": vu, "Máx. sesión": s_hi}
                soporte = {"Mín. ayer": pdl, "ORB Low": orbl, "VWAP−2σ": vl, "Mín. sesión": s_lo}
            else:
                # 4h / 1D / 1W: máximo/mínimo de la vela anterior y de las 20 velas anteriores.
                nom_ant = {"4h": "vela 4h anterior", "1D": "ayer", "1W": "semana anterior"}.get(marco, "vela anterior")
                previas = df_m.iloc[:-1]
                ult20 = previas.tail(20)
                resist = {
                    f"Máx. {nom_ant}": float(previas["High"].iloc[-1]),
                    "Máx. 20 velas": float(ult20["High"].max()),
                    "VWAP+2σ": vu,
                }
                soporte = {
                    f"Mín. {nom_ant}": float(previas["Low"].iloc[-1]),
                    "Mín. 20 velas": float(ult20["Low"].min()),
                    "VWAP−2σ": vl,
                }

            # Toques primero (barato); los indicadores solo se calculan si hay algún toque.
            toques_res = [
                (nom, R) for nom, R in resist.items()
                if np.isfinite(R) and h >= R - toque and c <= R + cierre_tol and c_prev < R - cierre_tol
            ]
            toques_sop = [
                (nom, R) for nom, R in soporte.items()
                if np.isfinite(R) and l <= R + toque and c >= R - cierre_tol and c_prev > R + cierre_tol
            ]
            if not toques_res and not toques_sop:
                return vacio

            cols_ind = ("I1_EMA", "I2_ADX", "I3_RSI", "I4_BB")
            es_swing_m = self.estilo_de_marco(marco) == "Swing Trading"
            ind = self._evaluar_indicadores(df_m, es_swing=es_swing_m) or {}
            ia = sum(ind.get(k) == "ALCISTA" for k in cols_ind)
            ib = sum(ind.get(k) == "BAJISTA" for k in cols_ind)

            def _spy_votos() -> tuple[int, int]:
                if str(ticker).upper() == "SPY" or not isinstance(df_spy, pd.DataFrame) or df_spy.empty:
                    return 0, 0
                spy = df_spy[df_spy.index <= ts]
                if spy.empty or spy.index[-1] != ts:
                    return 0, 0
                spy = self._asegurar_indicadores(spy)
                ind_s = self._evaluar_indicadores(spy, es_swing=es_swing_m) or {}
                return (
                    sum(ind_s.get(k) == "ALCISTA" for k in cols_ind),
                    sum(ind_s.get(k) == "BAJISTA" for k in cols_ind),
                )

            candidatos = []
            if ib >= min_ind and ia == 0:
                candidatos += [("↓", nom, R, resist) for nom, R in toques_res]
            if ia >= min_ind and ib == 0:
                candidatos += [("↑", nom, R, soporte) for nom, R in toques_sop]
            if not candidatos:
                return vacio

            spy_ia, spy_ib = _spy_votos()
            mejor = None
            for direc, nom, R, grupo in candidatos:
                otros = [x for k, x in grupo.items() if k != nom and np.isfinite(x)]
                confl = any(abs(x - R) <= conf_tol for x in otros)
                spy_ok = (spy_ib >= min_ind) if direc == "↓" else (spy_ia >= min_ind)
                puntos = int(confl) + int(spy_ok)
                if mejor is None or puntos > mejor[0]:
                    mejor = (puntos, direc, nom, R, confl, spy_ok)
            puntos, direc, nom, R, confl, spy_ok = mejor
            if puntos < int(getattr(config, "DIV_NIVEL_MIN_FUERZA", 1)):
                return vacio
            extras = [t for t, ok in (("confluencia", confl), ("SPY", spy_ok)) if ok]
            fuerza = ("fuerte" if puntos == 2 else ("media" if puntos == 1 else "base"))
            detalle = f"{nom}" + (f" + {' + '.join(extras)}" if extras else "")
            return {
                "Div_Nivel": f"Posible Giro {direc} en {pares.texto(R, ticker)} (nivel {detalle} · {fuerza})",
            }
        except Exception:
            return vacio

    def _extraer_atr(self, df_m: pd.DataFrame) -> float:
        for col_candidata in ("ATR", "ATR_14"):
            if col_candidata in df_m.columns:
                s_atr = pd.to_numeric(df_m[col_candidata], errors="coerce").dropna()
                if not s_atr.empty and float(s_atr.iloc[-1]) > 0.0:
                    return float(s_atr.iloc[-1])

        if len(df_m) >= 2 and {"High", "Low", "Close"}.issubset(df_m.columns):
            h_s = pd.to_numeric(df_m["High"], errors="coerce")
            l_s = pd.to_numeric(df_m["Low"], errors="coerce")
            c_prev = pd.to_numeric(df_m["Close"], errors="coerce").shift(1)
            tr_fb = pd.concat(
                [(h_s - l_s), (h_s - c_prev).abs(), (l_s - c_prev).abs()],
                axis=1,
            ).max(axis=1)
            atr_fb = (
                tr_fb.ewm(alpha=1 / 14, min_periods=1, adjust=False)
                .mean()
                .bfill()
                .ffill()
                .dropna()
            )
            if not atr_fb.empty:
                return float(atr_fb.iloc[-1])

        col_atr = (
            "ATR"
            if "ATR" in df_m.columns
            else ("ATR_14" if "ATR_14" in df_m.columns else None)
        )
        if col_atr is not None:
            serie_atr = pd.to_numeric(df_m[col_atr], errors="coerce").dropna()
            return float(serie_atr.iloc[-1]) if not serie_atr.empty else 0.0
        return 0.0

    @staticmethod
    def _ema_confluencia(serie) -> float | None:
        """EMA de la Confluencia por vela (periodo config.CONFLUENCIA_EMA_PERIODO); None si no hay serie
        (p. ej. con la detección de desaceleración desactivada, que es la que reconstruye las velas)."""
        valores = pd.to_numeric(pd.Series(list(serie or []), dtype=float), errors="coerce").dropna()
        if valores.empty:
            return None
        periodo = max(2, int(getattr(config, "CONFLUENCIA_EMA_PERIODO", 9)))
        return round(float(valores.ewm(span=periodo, adjust=False).mean().iloc[-1]), 2)

    def para(self, ticker: str) -> "MultiTimeframeIntradayAdvisor":
        """El asesor con el que se evalúa ese activo: él mismo o, en criptos y divisas, uno igual sin lo que solo vale en la bolsa."""
        clase = pares.clase(ticker)
        if not clase or getattr(self, "_de_par", False):
            return self
        otro = copy.copy(self)
        otro._de_par = True
        if clase == pares.DIVISA:  # Yahoo no da su volumen: no puede frenar la señal ni reforzarla.
            otro.filtros_combustible_activos = False
            otro.mod_confluencia_rvol = False
        if clase == pares.CRIPTO:
            otro.ignorar_saltos_indicadores = False
        # 🧮 Lo que su confluencia calcula de otra forma (`pares.confluencia`).
        cfg = pares.confluencia(clase)
        otro.ruptura_por_canal = cfg["ruptura_canal"]
        otro.voto_volumen = cfg["voto_volumen"]
        otro.flujo_cmf = cfg["flujo_cmf"]
        claves = ("tipo_piso_sl", "piso_sl_pct", "tipo_delta_sl", "delta_sl_valor", "delta_sl_pct")
        for k, v in pares.sin_montos_fijos({k: getattr(self, k) for k in claves}, ticker).items():
            setattr(otro, k, v)
        otro.sl_cfg_calibracion = pares.sin_montos_fijos(self.sl_cfg_calibracion, ticker)
        return otro

    def _evaluar_fila_ticker(
        self,
        ticker: str,
        datos_mtf: dict,
        marco: str,
        es_swing: bool,
        min_velas_marco: int,
        w_est: float,
        w_ind: float,
        w_flujo: float,
        ret_spy: float,
        df_spy: pd.DataFrame | None = None,
    ) -> tuple[dict | None, dict | None]:
        if ticker not in datos_mtf or marco not in datos_mtf[ticker]:
            return None, None
        self = self.para(ticker)  # noqa: PLW0642

        df_raw = datos_mtf[ticker][marco]
        if df_raw is None or df_raw.empty or len(df_raw) < min_velas_marco:
            return None, None

        df_m = self._asegurar_indicadores(df_raw)
        dfs_prep: dict[str, pd.DataFrame | None] = {}
        for m in self.MARCOS_VALIDOS:
            if m == marco:
                dfs_prep[m] = df_m  # ya preparado arriba (antes se preparaba dos veces)
            elif (
                m in datos_mtf[ticker]
                and datos_mtf[ticker][m] is not None
                and not datos_mtf[ticker][m].empty
            ):
                dfs_prep[m] = self._asegurar_indicadores(datos_mtf[ticker][m])
            else:
                dfs_prep[m] = None

        df_5m = dfs_prep.get("5m") if dfs_prep.get("5m") is not None else df_m
        orb_h, orb_l, rango_orb_pct = self._metricas_orb_5m(df_5m)

        if self.exigir_alineacion_mtf:
            marcos_a_evaluar = (
                self.marcos_superiores_para(marco)
                if self.mtf_modo_seleccion == "Automático"
                else self.marcos_consenso_mtf
            )
        else:
            marcos_a_evaluar = list(self.MARCOS_VALIDOS)
        mtf_info = self._evaluar_alineacion_mtf(dfs_prep, marcos_a_evaluar)

        ret_tk = self._retorno_sesion_hoy(df_m, es_swing=es_swing)
        alpha_pct = round(
            (ret_tk * 100) if ticker == "SPY" or pares.clase(ticker) else ((ret_tk - ret_spy) * 100), 2
        )

        ind = self._evaluar_indicadores(df_m, es_swing=es_swing, ticker=ticker)
        if not ind:
            return None, None
        est = self._evaluar_estrategias(
            df_m, df_5m, orb_h, orb_l, rango_orb_pct, es_swing=es_swing
        )

        est_escala_10 = float(np.clip((est["Est_Neto"] / 5.0) * 10.0, -10.0, 10.0))
        ind_escala_10 = float(np.clip((ind["Ind_Neto"] / 4.0) * 10.0, -10.0, 10.0))

        comp_cmf = float(np.clip(ind["CMF_Val"] / 0.12, -1.0, 1.0))
        comp_alp = float(np.clip(alpha_pct / 0.60, -1.0, 1.0))
        # Sin volumen real (divisas) el CMF no mide flujo: el flujo es solo lo que se movió en la sesión.
        flujo_continuo = (0.60 * comp_cmf + 0.40 * comp_alp) if getattr(self, "flujo_cmf", True) else comp_alp
        flujo_inst = (
            1 if flujo_continuo >= 0.25 else (-1 if flujo_continuo <= -0.25 else 0)
        )

        est_aporte = round(w_est * est_escala_10, 2)
        ind_aporte = round(w_ind * ind_escala_10, 2)
        flujo_aporte = round(w_flujo * (flujo_continuo * 10.0), 2)

        desglose_info = self.construir_desglose_bloques(
            est_aporte, ind_aporte, flujo_aporte
        )

        score_ponderado = est_aporte + ind_aporte + flujo_aporte
        score_base = round(float(np.clip(score_ponderado, -10.0, 10.0)), 2)
        mult_mtf = self._calcular_multiplicador_mtf(
            score_base, mtf_info["Dirs_MTF"], marcos_mtf=mtf_info["Marcos_MTF"]
        )
        factor_mtf = mult_mtf if self.exigir_alineacion_mtf else 1.0

        fecha_ref = None
        if self.hora_ref_macro:
            hora_ref = self.hora_ref_macro
            fecha_ref = getattr(self, "fecha_ref_macro", None)
        elif marco == "4h" and isinstance(df_m.index, pd.DatetimeIndex):
            hora_ref = df_m.index[-1].strftime("%H:%M")
        elif es_swing:
            hora_ref = datetime.now(ZoneInfo("America/New_York")).strftime("%H:%M")
        else:
            hora_ref = ind["Hora_NY"]
        if fecha_ref is None and not es_swing and isinstance(df_m.index, pd.DatetimeIndex):
            fecha_ref = df_m.index[-1].strftime("%Y-%m-%d")
        mult_macro, en_ventana_macro, etiqueta_macro = (
            self._calcular_multiplicador_macro(
                score_base=score_base,
                hora_ny_str=hora_ref,
                ticker=ticker,
                fecha_ny=fecha_ref,
            )
        )
        rvol_actual = (
            float(ind["RVOL"])
            if es_swing
            else (
                float(df_5m["RVOL_Vela"].iloc[-1])
                if "RVOL_Vela" in df_5m.columns
                else float(ind["RVOL"])
            )
        )

        if self.filtros_combustible_activos and not es_swing:
            rvol_insuficiente = rvol_actual < self.rvol_min_senal
            orb_estrecho = (orb_h is not None) and (
                rango_orb_pct < self.rango_orb_min_pct
            )
            falta_combustible = rvol_insuficiente or orb_estrecho
        elif self.filtros_combustible_activos and es_swing:
            falta_combustible = rvol_actual < self.rvol_min_senal
        else:
            falta_combustible = False

        serie_close = pd.to_numeric(df_m["Close"], errors="coerce").dropna()
        precio = float(serie_close.iloc[-1]) if not serie_close.empty else 0.0
        atr = self._extraer_atr(df_m)

        regimen = str(ind.get("Regimen", "TRANSICIÓN"))
        ext_vwap_atr = float(ind.get("Ext_ATR", 0.0))
        ext_vwap_sigma = float(ind.get("Ext_Sigma", 0.0))
        vwap_std = float(ind.get("VWAP_Std", 0.0))
        dir_base = (
            "COMPRA" if score_base > 0 else ("VENTA" if score_base < 0 else None)
        )

        niveles_clave = self.extraer_niveles_clave(dfs_prep, marco, ticker=ticker)
        if self.espacio_incluir_orb and not es_swing:
            # ORB High / Low como obstáculos del Espacio (solo existen tras el rango inicial).
            niveles_clave = dict(niveles_clave or {})
            for nombre_orb, val_orb in (("ORB High", orb_h), ("ORB Low", orb_l)):
                try:
                    v = float(val_orb) if val_orb is not None else float("nan")
                except (TypeError, ValueError):
                    v = float("nan")
                if np.isfinite(v) and v > 0.0:
                    niveles_clave[nombre_orb] = pares.exacto(v, ticker)
        if dir_base in ("COMPRA", "VENTA"):
            stop_dist_ref, rr_obj_esp = self._calcular_1r_y_objetivo_espacio(
                precio=precio,
                atr=atr,
                direccion=dir_base,
                df_marco=df_m,
                orb_high=orb_h,
                orb_low=orb_l,
            )
            espacio_info_base = self.evaluar_espacio_niveles(
                precio=precio,
                direccion=dir_base,
                stop_dist=stop_dist_ref,
                niveles=niveles_clave,
                ratio_rr=rr_obj_esp,
                modo_atr=False,
                atr=atr,
                espacio_min_tp_pct=self.espacio_min_tp_pct,
                ticker=ticker,
            )
        else:
            espacio_info_base = self.evaluar_espacio_niveles(
                precio=precio,
                direccion=dir_base,
                stop_dist=0.0,
                niveles=niveles_clave,
                ratio_rr=self.ratio_rr if self.gestion_riesgo_activa else self.objetivo_r_calibracion,
                modo_atr=False,
                atr=atr,
                espacio_min_tp_pct=self.espacio_min_tp_pct,
                ticker=ticker,
            )

        factor_estructura = self._calcular_multiplicador_estructura(
            score_base=score_base,
            regimen=regimen,
            setup=est.get("Setup", "-"),
            est_neto=est.get("Est_Neto", 0),
            e4_sqz=est.get("E4_SQZ", "NEUTRAL"),
            usar_regimen=self.mod_confluencia_regimen,
            usar_setup=self.mod_confluencia_setup,
        )
        mult_rvol = (
            self._calcular_multiplicador_rvol(
                score_base=score_base,
                rvol=rvol_actual,
                setup=est.get("Setup", "-"),
                marco=marco,
            )
            if self.mod_confluencia_rvol
            else 1.0
        )
        mult_ext = (
            self._calcular_multiplicador_extension(
                score_base=score_base,
                ext_vwap_atr=ext_vwap_atr,
                max_ext_vwap_atr=self.max_ext_vwap_atr,
                ext_vwap_sigma=ext_vwap_sigma,
                vwap_std=vwap_std,
            )
            if self.mod_confluencia_ext_espacio
            else 1.0
        )
        mult_espacio = (
            self._calcular_multiplicador_espacio(
                score_base=score_base,
                espacio_info=espacio_info_base,
                gestion_riesgo_activa=self.gestion_riesgo_activa,
                espacio_min_tp_pct=self.espacio_min_tp_pct,
                espacio_min_atr=self.espacio_min_atr,
            )
            if self.mod_confluencia_ext_espacio
            else 1.0
        )
        factor_entrada = self._combinar_multiplicador_entrada(
            mult_rvol=mult_rvol,
            mult_ext=mult_ext,
            mult_espacio=mult_espacio,
        )

        sesgo_pct = self._calcular_pct_sesgo_sin_tope(
            score_base, factor_mtf, mult_macro, factor_estructura, factor_entrada
        )
        score_total = round(
            float(
                np.clip(
                    score_base
                    * factor_mtf
                    * mult_macro
                    * factor_estructura
                    * factor_entrada,
                    -10.0,
                    10.0,
                )
            ),
            2,
        )

        e4_alineada_base = (
            (dir_base == "COMPRA" and est.get("E4_SQZ") == "LONG")
            or (dir_base == "VENTA" and est.get("E4_SQZ") == "SHORT")
        )
        lateral_bloqueable_base = bool(
            self.filtro_regimen_chop
            and dir_base in ("COMPRA", "VENTA")
            and regimen == "LATERAL"
            and not e4_alineada_base
        )
        extendido_base = False
        if self.filtro_anti_chasing and dir_base in ("COMPRA", "VENTA"):
            if dir_base == "COMPRA":
                extendido_base = (ext_vwap_atr > self.max_ext_vwap_atr) or (
                    vwap_std > 0.0 and ext_vwap_sigma > 2.2 and ext_vwap_atr > 1.5
                )
            else:
                extendido_base = (ext_vwap_atr < -self.max_ext_vwap_atr) or (
                    vwap_std > 0.0 and ext_vwap_sigma < -2.2 and ext_vwap_atr < -1.5
                )
        cerca_nivel_base = bool(
            self.filtro_espacio_niveles
            and dir_base in ("COMPRA", "VENTA")
            and espacio_info_base["room_pct_tp"] is not None
            and espacio_info_base["room_pct_tp"] < self.espacio_min_tp_pct
        )

        def _score_diagnostico(
            f_mtf: float, f_est: float, m_ext: float, m_esp: float
        ) -> float:
            f_ent = self._combinar_multiplicador_entrada(mult_rvol, m_ext, m_esp)
            return round(
                float(np.clip(score_base * f_mtf * mult_macro * f_est * f_ent, -10.0, 10.0)),
                2,
            )

        candidato = None
        if score_total >= self.umbral_veredicto:
            candidato = "COMPRA"
        elif score_total <= -self.umbral_veredicto:
            candidato = "VENTA"

        bloqueo_mtf_por_castigo = False
        bloqueo_chop_por_castigo = False
        bloqueo_ext_por_castigo = False
        bloqueo_nivel_por_castigo = False

        if candidato is None and dir_base in ("COMPRA", "VENTA"):
            m_ext_sin_gate = 1.0 if (extendido_base and mult_ext < 1.0) else mult_ext
            m_esp_sin_gate = (
                1.0 if (cerca_nivel_base and mult_espacio < 1.0) else mult_espacio
            )
            f_est_sin_gate = (
                1.0
                if (lateral_bloqueable_base and factor_estructura < 1.0)
                else factor_estructura
            )

            if self.exigir_alineacion_mtf and factor_mtf < 1.0:
                sc_ref = _score_diagnostico(
                    1.0, f_est_sin_gate, m_ext_sin_gate, m_esp_sin_gate
                )
                if abs(sc_ref) >= self.umbral_veredicto:
                    candidato = dir_base
                    bloqueo_mtf_por_castigo = True
            elif lateral_bloqueable_base and factor_estructura < 1.0:
                sc_ref = _score_diagnostico(
                    factor_mtf, 1.0, m_ext_sin_gate, m_esp_sin_gate
                )
                if abs(sc_ref) >= self.umbral_veredicto:
                    candidato = dir_base
                    bloqueo_chop_por_castigo = True
            elif extendido_base and mult_ext < 1.0:
                sc_ref = _score_diagnostico(
                    factor_mtf, factor_estructura, 1.0, m_esp_sin_gate
                )
                if abs(sc_ref) >= self.umbral_veredicto:
                    candidato = dir_base
                    bloqueo_ext_por_castigo = True
            elif cerca_nivel_base and mult_espacio < 1.0:
                sc_ref = _score_diagnostico(
                    factor_mtf, factor_estructura, mult_ext, 1.0
                )
                if abs(sc_ref) >= self.umbral_veredicto:
                    candidato = dir_base
                    bloqueo_nivel_por_castigo = True

        acuerdo_ok = True
        if self.exigir_alineacion_mtf:
            if bloqueo_mtf_por_castigo:
                acuerdo_ok = False
            elif candidato == "COMPRA":
                acuerdo_ok = mtf_info["Acuerdo_Long"]
            elif candidato == "VENTA":
                acuerdo_ok = mtf_info["Acuerdo_Short"]

        entorno_macro_bloqueado = self.contexto_macro_activo and (
            (
                self.pausa_inmediata_noticia
                and self._pausa_activa_para_ticker(ticker)
            )
            or (
                self.bloquear_evento_macro
                and (en_ventana_macro or self.modo_macro == "EVENTO_PROXIMO")
            )
        )
        if (
            candidato is None
            and entorno_macro_bloqueado
            and mult_macro < 1.0
            and dir_base in ("COMPRA", "VENTA")
        ):
            sc_sin_macro = round(
                float(
                    np.clip(
                        score_base * factor_mtf * factor_estructura * factor_entrada,
                        -10.0,
                        10.0,
                    )
                ),
                2,
            )
            if abs(sc_sin_macro) >= self.umbral_veredicto:
                candidato = dir_base
        bloqueo_macro_activo = (
            candidato in ("COMPRA", "VENTA") and entorno_macro_bloqueado
        )

        bloqueo_1d_activo = False
        if self.busqueda_direccional_1d and candidato in ("COMPRA", "VENTA"):
            df_1d_ref = dfs_prep.get("1D")
            senal_1d, _ = self.aplicar_filtro_1d_a_senal(candidato, df_1d_ref)
            if senal_1d != candidato:
                bloqueo_1d_activo = True

        precio_extendido = bloqueo_ext_por_castigo or (
            candidato in ("COMPRA", "VENTA") and extendido_base
        )

        cierre_vela_pct = float(ind.get("Cierre_Vela_%", 50.0))
        mecha_sup_pct = float(ind.get("Mecha_Sup_%", 0.0))
        mecha_inf_pct = float(ind.get("Mecha_Inf_%", 0.0))

        bloqueo_chop_activo = bloqueo_chop_por_castigo or (
            candidato in ("COMPRA", "VENTA") and lateral_bloqueable_base
        )

        bloqueo_vela_activo = False
        if self.filtro_calidad_vela and candidato in ("COMPRA", "VENTA"):
            if candidato == "COMPRA":
                bloqueo_vela_activo = (mecha_sup_pct > 55.0) or (cierre_vela_pct < 35.0)
            else:
                bloqueo_vela_activo = (mecha_inf_pct > 55.0) or (cierre_vela_pct > 65.0)

        if self.espacio_solo_con_veredicto and candidato not in ("COMPRA", "VENTA"):
            dir_espacio = None
            espacio_info = {
                "obstaculo": "",
                "nivel_precio": None,
                "room_r": None,
                "room_pct_tp": None,
                "room_atr": None,
                "texto_espacio": "-",
            }
            bloqueo_nivel_activo = False
        else:
            dir_espacio = dir_base
            espacio_info = espacio_info_base
            bloqueo_nivel_activo = bloqueo_nivel_por_castigo or (
                candidato in ("COMPRA", "VENTA") and cerca_nivel_base
            )

        entrada_habilitada = (
            candidato in ("COMPRA", "VENTA")
            and not falta_combustible
            and acuerdo_ok
            and not bloqueo_macro_activo
            and not bloqueo_1d_activo
            and not precio_extendido
            and not bloqueo_chop_activo
            and not bloqueo_vela_activo
            and not bloqueo_nivel_activo
        )
        ultimo_buy_ok = bool(entrada_habilitada and candidato == "COMPRA")
        ultimo_sell_ok = bool(entrada_habilitada and candidato == "VENTA")

        fsm_info = {
            "estado_actual": "NEUTRAL",
            "estado_previo": "NEUTRAL",
            "desaceleracion_pct": 0.0,
            "senales_desaceleracion": 0,
            "motivos_desaceleracion": "",
            "estado_impulso": "-",
            "quiebre_brusco": False,
            "quiebres_recientes": [],
            "desac_recientes": [],
            "serie_confluencia": [],
        }
        estado_simple_calculado = False
        direccion_simple = None
        if self.deteccion_desaceleracion_activa:
            fsm_info = evaluar_maquina_estados_tendencia(
                advisor=self,
                ticker=ticker,
                marco=marco,
                df_m=df_m,
                dfs_prep=dfs_prep,
                df_spy=df_spy,
                es_swing=es_swing,
                ultimo_score_total=score_total,
                ultimo_buy_ok=ultimo_buy_ok,
                ultimo_sell_ok=ultimo_sell_ok,
                sensibilidad=self.sensibilidad_desaceleracion,
                salida_personalizada_activa=self.desac_salida_personalizada_activa,
                salida_por_confluencia=self.desac_salida_por_confluencia,
                umbral_confluencia_salida=self.desac_umbral_confluencia_salida,
                salida_por_impulso=self.desac_salida_por_impulso,
                umbral_impulso_salida=self.desac_umbral_impulso_salida,
                desac_al_bajar_umbral=self.desac_al_bajar_umbral,
                umbral_confluencia_bajar=self.desac_umbral_bajar,
            )

        else:
            # Sin Impulso no se reconstruye la Confluencia de las velas anteriores: se calcula aquí
            # para la columna "Confluencia (EMA)" y, si está activa, para la confirmación por velas.
            periodo_ema = int(getattr(config, "CONFLUENCIA_EMA_PERIODO", 9))
            n_conf_entrada = _velas_confirmacion(
                self.confirmacion_entrada_activa, self.confirmacion_entrada_velas
            )
            n_conf_salida = _velas_confirmacion(
                self.confirmacion_quiebre_activa, self.confirmacion_quiebre_velas
            )
            # Histéresis: mantener la señal mientras la Confluencia a favor no baje de este nivel
            # (nunca por encima del umbral de entrada, que ya la sostiene).
            umbral_mantener = (
                min(self.histeresis_umbral_mantener, float(self.umbral_veredicto))
                if self.histeresis_activa
                else None
            )
            usa_estado_simple = (
                n_conf_entrada > 1 or n_conf_salida > 1 or umbral_mantener is not None
            )
            if periodo_ema > 0 or usa_estado_simple:
                try:
                    series_conf = _construir_series_historicas(
                        advisor=self,
                        ticker=ticker,
                        marco=marco,
                        df_m=df_m,
                        dfs_prep=dfs_prep,
                        df_spy=df_spy,
                        es_swing=es_swing,
                        max_velas=max(30, 4 * periodo_ema, 10 * max(n_conf_entrada, n_conf_salida)),
                    )
                    if periodo_ema > 0:
                        serie_c = [float(v) for v in series_conf.get("score_total", [])]
                        if serie_c:
                            serie_c[-1] = float(score_total)
                        fsm_info["serie_confluencia"] = serie_c
                    if usa_estado_simple:
                        est_simple = estado_senal_simple(
                            series_conf,
                            ultimo_buy_ok,
                            ultimo_sell_ok,
                            n_conf_entrada,
                            n_conf_salida,
                            marco in MARCOS_REINICIO_SESION,
                            umbral_mantener=umbral_mantener,
                            ultimo_score=float(score_total),
                        )
                        direccion_simple = {1: "COMPRA", -1: "VENTA"}.get(est_simple)
                        estado_simple_calculado = True
                except Exception:
                    if periodo_ema > 0:
                        fsm_info["serie_confluencia"] = []

        estado_fsm = fsm_info["estado_actual"]
        bloqueo_1d_fsm = False
        if self.deteccion_desaceleracion_activa and self.busqueda_direccional_1d and estado_fsm in (
            ESTADO_COMPRA,
            ESTADO_VENTA,
            ESTADO_COMPRA_DESAC,
            ESTADO_VENTA_DESAC,
        ):
            senal_1d_fsm, _ = self.aplicar_filtro_1d_a_senal(
                estado_fsm, dfs_prep.get("1D")
            )
            if senal_1d_fsm != estado_fsm:
                bloqueo_1d_fsm = True

        direccion_accionable = None
        if self.deteccion_desaceleracion_activa:
            if (
                estado_fsm in (ESTADO_COMPRA, ESTADO_VENTA)
                and not entorno_macro_bloqueado
                and not bloqueo_1d_fsm
            ):
                direccion_accionable = estado_fsm
        elif estado_simple_calculado:
            # Confirmación por velas sin DESACELERANDO: la señal se mantiene entre velas.
            if direccion_simple in ("COMPRA", "VENTA") and not entorno_macro_bloqueado:
                bloqueo_1d_simple = False
                if self.busqueda_direccional_1d:
                    senal_1d_s, _ = self.aplicar_filtro_1d_a_senal(
                        direccion_simple, dfs_prep.get("1D")
                    )
                    bloqueo_1d_simple = senal_1d_s != direccion_simple
                if not bloqueo_1d_simple:
                    direccion_accionable = direccion_simple
        else:
            if entrada_habilitada:
                direccion_accionable = candidato

        if direccion_accionable in ("COMPRA", "VENTA"):
            if not self.gestion_riesgo_activa:
                veredicto = direccion_accionable
                acciones = 0
                inversion_usd = np.nan
                riesgo_usd = np.nan
                sl = np.nan
                tp = np.nan
            else:
                ejec = calcular_ejecucion_trade(
                    precio=precio,
                    atr=atr,
                    veredicto=direccion_accionable,
                    capital=self.capital,
                    riesgo_pct=self.riesgo_pct,
                    ratio_rr=self.ratio_rr,
                    df_marco=df_m,
                    orb_high=orb_h,
                    orb_low=orb_l,
                    metodo_sl=self.metodo_sl,
                    mult_atr_sl=self.mult_atr_sl,
                    piso_sl_pct=self.piso_sl_pct,
                    tipo_piso_sl=self.tipo_piso_sl,
                    sl_pct_fijo=self.sl_pct_fijo,
                    lookback_estructura_sl=self.lookback_estructura_sl,
                    mult_rango_sl=self.mult_rango_sl,
                    delta_sl_valor=self.delta_sl_valor,
                    tipo_delta_sl=self.tipo_delta_sl,
                    delta_sl_pct=self.delta_sl_pct,
                    exposicion_max_pct=self.exposicion_max_pct,
                    permitir_fraccionadas=self.permitir_fraccionadas,
                    ticker=ticker,
                    apalancamiento=self.apalancamiento,
                )
                if ejec["accionable"]:
                    veredicto = direccion_accionable
                    acciones = (
                        float(ejec["acciones"])
                        if self.permitir_fraccionadas or pares.clase(ticker)
                        else int(ejec["acciones"])
                    )
                    inversion_usd = ejec["inversion_usd"]
                    riesgo_usd = ejec["riesgo_usd"]
                    sl = ejec["sl"]
                    tp = ejec["tp"]
                else:
                    veredicto = "ESPERAR / NEUTRAL"
                    acciones = 0
                    inversion_usd = np.nan
                    riesgo_usd = np.nan
                    sl = np.nan
                    tp = np.nan
        elif (
            self.deteccion_desaceleracion_activa
            and estado_fsm in (ESTADO_COMPRA_DESAC, ESTADO_VENTA_DESAC)
            and not bloqueo_1d_fsm
        ):
            veredicto = estado_fsm
            acciones = 0
            inversion_usd = np.nan
            riesgo_usd = np.nan
            sl = np.nan
            tp = np.nan
        else:
            if (
                (candidato in ("COMPRA", "VENTA") and bloqueo_macro_activo)
                or (
                    self.deteccion_desaceleracion_activa
                    and estado_fsm in (ESTADO_COMPRA, ESTADO_VENTA)
                    and entorno_macro_bloqueado
                )
            ):
                veredicto = "ESPERAR (EVENTO MACRO)"
            elif candidato in ("COMPRA", "VENTA") and falta_combustible:
                veredicto = "ESPERAR (SIN RVOL/ORB)"
            elif candidato in ("COMPRA", "VENTA") and not acuerdo_ok:
                veredicto = "ESPERAR (CONTRA MTF)"
            elif (
                (candidato in ("COMPRA", "VENTA") and bloqueo_1d_activo)
                or bloqueo_1d_fsm
            ):
                veredicto = "ESPERAR (FILTRO 1D)"
            elif candidato in ("COMPRA", "VENTA") and bloqueo_chop_activo:
                veredicto = "ESPERAR (MERCADO LATERAL)"
            elif candidato in ("COMPRA", "VENTA") and precio_extendido:
                veredicto = "ESPERAR (EXTENDIDO)"
            elif candidato in ("COMPRA", "VENTA") and bloqueo_vela_activo:
                veredicto = "ESPERAR (RECHAZO VELA)"
            elif candidato in ("COMPRA", "VENTA") and bloqueo_nivel_activo:
                etq_obs = (espacio_info["obstaculo"] or "NIVEL").upper()
                veredicto = f"ESPERAR (CERCA {etq_obs})"
            elif self.etiqueta_neutral_lateral and regimen == "LATERAL":
                # Sin dirección por el mercado (régimen lateral), no por falta de datos.
                veredicto = VEREDICTO_NEUTRAL_LATERAL
            else:
                veredicto = "ESPERAR / NEUTRAL"
            acciones = 0
            inversion_usd = np.nan
            riesgo_usd = np.nan
            sl = np.nan
            tp = np.nan

        if (
            self.espacio_solo_con_veredicto
            and dir_espacio is None
            and veredicto in (ESTADO_COMPRA, ESTADO_VENTA, ESTADO_COMPRA_DESAC, ESTADO_VENTA_DESAC)
        ):
            dir_espacio_fsm = "COMPRA" if veredicto.startswith("COMPRA") else "VENTA"
            stop_dist_fsm, rr_obj_fsm = self._calcular_1r_y_objetivo_espacio(
                precio=precio,
                atr=atr,
                direccion=dir_espacio_fsm,
                df_marco=df_m,
                orb_high=orb_h,
                orb_low=orb_l,
            )
            espacio_info = self.evaluar_espacio_niveles(
                precio=precio,
                direccion=dir_espacio_fsm,
                stop_dist=stop_dist_fsm,
                niveles=niveles_clave,
                ratio_rr=rr_obj_fsm,
                modo_atr=False,
                atr=atr,
                espacio_min_tp_pct=self.espacio_min_tp_pct,
                ticker=ticker,
            )

        texto_espacio_final = (
            "-"
            if (
                self.espacio_solo_con_veredicto
                and veredicto in VEREDICTOS_NEUTRALES
            )
            else espacio_info["texto_espacio"]
        )
        # 1R ($/acción) usado para medir el Espacio y la distancia en $ hasta el obstáculo.
        r_espacio_usd = espacio_info.get("stop_dist")
        espacio_usd = espacio_info.get("dist_usd")
        # Si es "Libre" sin ningún obstáculo delante, no hay monto. El ORB solo cuenta cuando
        # está activada "Incluir ORB High/Low como obstáculos" (entonces ya entra como nivel).
        if texto_espacio_final == "-":
            r_espacio_usd = None
            espacio_usd = None

        fila_ind = {
            "Ticker": ticker,
            "Marco": marco,
            "Alineacion_MTF": mtf_info["Alineacion_MTF"],
            "MTF_Corto": mtf_info["MTF_Corto"],
            "MTF_Largo": mtf_info["MTF_Largo"],
            **ind,
            "Espacio": texto_espacio_final,
            "Alpha_%": alpha_pct,
            "Desaceleracion_%": fsm_info["desaceleracion_pct"],
            "Impulso": fsm_info["estado_impulso"],
        }

        fila_est = {
            "Ticker": ticker,
            "Marco": marco,
            "Alineacion_MTF": mtf_info["Alineacion_MTF"],
            "MTF_Corto": mtf_info["MTF_Corto"],
            "MTF_Largo": mtf_info["MTF_Largo"],
            "Mult_MTF": factor_mtf,
            "Contexto_Macro": etiqueta_macro,
            "Mult_Macro": mult_macro,
            "Mult_Estructura": factor_estructura,
            "Mult_RVOL": mult_rvol,
            "Mult_Ext": mult_ext,
            "Mult_Espacio": mult_espacio,
            "Mult_Entrada": factor_entrada,
            "RVOL": round(rvol_actual, 2),
            "Rango_ORB_%": round(rango_orb_pct, 2),
            "ATR": pares.exacto(atr, ticker),
            "Ext_ATR": round(ext_vwap_atr, 2),
            "Regimen": regimen,
            # Dirección de la tendencia según el ADX: +1 si +DI > −DI, −1 si −DI > +DI, 0 si empatan.
            "Dir_Tendencia": (
                1 if float(ind.get("Plus_DI", 0.0)) > float(ind.get("Minus_DI", 0.0))
                else (-1 if float(ind.get("Minus_DI", 0.0)) > float(ind.get("Plus_DI", 0.0)) else 0)
            ),
            **self._combinar_divergencias(
                self._detectar_divergencia_votos(df_m, df_5m, es_swing, atr, ticker),
                self._detectar_divergencia_nivel(df_m, df_spy, marco, ticker, atr, df_5m),
            ),
            "Espacio": texto_espacio_final,
            "Room_R": espacio_info["room_r"],
            "R_Espacio": r_espacio_usd,
            "Espacio_USD": espacio_usd,
            "Objetivo_R": self._etiquetas_objetivo_espacio()[0],
            "Metodo_R": self._etiquetas_objetivo_espacio()[1],
            **est,
            "Ind_Neto": ind["Ind_Neto"],
            "Flujo_Inst": flujo_inst,
            "Est_Aporte": est_aporte,
            "Ind_Aporte": ind_aporte,
            "Flujo_Aporte": flujo_aporte,
            "Pct_Est": desglose_info["pct_estrategias"],
            "Pct_Ind": desglose_info["pct_indicadores"],
            "Pct_Flujo": desglose_info["pct_flujo"],
            "Desglose_Base": desglose_info["desglose_texto"],
            "Score_Base": score_base,
            "Score_Total": score_total,
            "Confluencia_EMA": self._ema_confluencia(fsm_info.get("serie_confluencia")),
            "Sesgo": sesgo_pct,
            "Desaceleracion_%": fsm_info["desaceleracion_pct"],
            "Impulso_%": (
                round(float(fsm_info["impulso_pct"]), 1)
                if "impulso_pct" in fsm_info and self.deteccion_desaceleracion_activa
                else None
            ),
            "Estado_Previo": str(fsm_info.get("estado_previo", "NEUTRAL")),
            "Motivos_Desac": fsm_info["motivos_desaceleracion"],
            "Impulso": fsm_info["estado_impulso"],
            "Quiebre_Brusco": bool(fsm_info["quiebre_brusco"]),
            # Quiebres bruscos de las últimas 30 velas: "AAAA-MM-DD HH:MM|COMPRA;..." (aviso en pestaña 4).
            "Quiebres_Impulso": ";".join(
                f"{pd.Timestamp(q['hora']).strftime('%Y-%m-%d %H:%M')}|{q['desde']}"
                for q in fsm_info.get("quiebres_recientes", [])
                if q.get("hora") is not None
            ),
            # Tramos DESACELERANDO de las últimas 30 velas: "inicio|fin|ESTADO|precio|1/0 activa|1/0 estructura rota;..."
            "Desac_Impulso": ";".join(
                f"{pd.Timestamp(e['inicio']).strftime('%Y-%m-%d %H:%M')}|"
                f"{pd.Timestamp(e['fin']).strftime('%Y-%m-%d %H:%M')}|{e['estado']}|"
                f"{(e['precio'] if e.get('precio') is not None else float('nan')):.4f}|{1 if e.get('activa') else 0}|"
                f"{1 if e.get('estructura') else 0}"
                for e in fsm_info.get("desac_recientes", [])
                if e.get("inicio") is not None
            ),
            "Acciones": pares.redondear_cantidad(acciones, ticker) if self.permitir_fraccionadas or pares.clase(ticker) else int(acciones),
            "Inversion_$": inversion_usd,
            "SL": sl,
            "TP": tp,
            "Riesgo_USD": riesgo_usd,
            "Veredicto": veredicto,
        }

        return fila_ind, fila_est

    def generar_tableros(
        self,
        datos_mtf: dict,
        tickers: list[str] | None = None,
        marco: str = "5m",
    ) -> tuple[pd.DataFrame, pd.DataFrame]:
        filas = self.filas_tableros(datos_mtf, tickers, marco=marco)
        return self.tableros_desde_filas([f[1] for f in filas], [f[2] for f in filas])

    def filas_tableros(
        self,
        datos_mtf: dict,
        tickers: list[str] | None = None,
        marco: str = "5m",
    ) -> list[tuple[str, dict, dict]]:
        """Filas `(ticker, fila_ind, fila_est)` de los activos evaluables, en el orden de `tickers`.

        Cada activo se evalúa por separado (solo comparte la referencia de SPY), así que se puede
        repartir por grupos de activos y unir después en el mismo orden con `tableros_desde_filas`.
        """
        filas: list[tuple[str, dict, dict]] = []

        es_swing = self.estilo_de_marco(marco) == "Swing Trading"
        min_velas_marco = 4 if marco == "4h" else (3 if marco == "1W" else 10)

        w_est, w_ind, w_flujo = self._obtener_pesos_efectivos()
        lista_tickers = (
            tickers
            if tickers is not None
            else [k for k in datos_mtf.keys() if k != "SPY"]
        )
        df_spy_marco = (
            datos_mtf["SPY"][marco]
            if (
                "SPY" in datos_mtf
                and marco in datos_mtf["SPY"]
                and datos_mtf["SPY"][marco] is not None
                and not datos_mtf["SPY"][marco].empty
            )
            else None
        )
        ret_spy = (
            self._retorno_sesion_hoy(df_spy_marco, es_swing=es_swing)
            if df_spy_marco is not None
            else 0.0
        )

        for ticker in lista_tickers:
            fila_ind, fila_est = self._evaluar_fila_ticker(
                ticker=ticker,
                datos_mtf=datos_mtf,
                marco=marco,
                es_swing=es_swing,
                min_velas_marco=min_velas_marco,
                w_est=w_est,
                w_ind=w_ind,
                w_flujo=w_flujo,
                ret_spy=ret_spy,
                df_spy=df_spy_marco,
            )
            if fila_ind is not None and fila_est is not None:
                filas.append((ticker, fila_ind, fila_est))
        return filas

    def tableros_desde_filas(self, filas_ind: list[dict], filas_est: list[dict]) -> tuple[pd.DataFrame, pd.DataFrame]:
        """Cuadro de indicadores y de estrategias a partir de las filas de `filas_tableros`."""
        df_ind = pd.DataFrame(filas_ind)
        df_est = pd.DataFrame(filas_est)
        if not df_est.empty and "Acciones" in df_est.columns:
            serie_acc = pd.to_numeric(df_est["Acciones"], errors="coerce").fillna(0)
            if any(pares.clase(tk) for tk in df_est["Ticker"]):
                df_est["Acciones"] = serie_acc.round(8)
            else:
                df_est["Acciones"] = serie_acc.round(4) if self.permitir_fraccionadas else serie_acc.astype("Int64")
        return df_ind, df_est