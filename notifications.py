import requests
import streamlit as st


class NtfyNotifier:
    """Envía alertas de señales filtradas por 1D a un tema de ntfy evitando duplicados."""

    def __init__(
        self,
        tema: str,
        base_url: str = "https://ntfy.sh",
        solo_favoritos: bool = False,
        favoritos: set[str] | list[str] | None = None,
    ):
        self.tema = (tema or "").strip()
        self.base_url = base_url.rstrip("/")
        self.solo_favoritos = bool(solo_favoritos)
        self.favoritos = {str(t).strip().upper() for t in (favoritos or []) if str(t).strip()}

    @property
    def esta_configurado(self) -> bool:
        return bool(self.tema)

    def enviar(self, mensaje: str, titulo: str = "Alerta Trading", prioridad: str = "default") -> bool:
        if not self.esta_configurado or not mensaje:
            return False

        url = f"{self.base_url}/{self.tema}"
        headers = {
            "Title": titulo,
            "Priority": prioridad,
        }
        try:
            resp = requests.post(
                url,
                data=mensaje.encode("utf-8"),
                headers=headers,
                timeout=5,
            )
            return 200 <= resp.status_code < 300
        except Exception:
            return False

    def procesar_cuadro(self, cuadro_est, marco: str, estado_key: str = "ntfy_ultimo_veredicto") -> int:
        if not self.esta_configurado or cuadro_est is None or cuadro_est.empty:
            return 0

        if estado_key not in st.session_state:
            st.session_state[estado_key] = {}

        historial = st.session_state[estado_key]
        enviados = 0

        for _, fila in cuadro_est.iterrows():
            ticker = str(fila.get("Ticker", "")).strip().upper()
            veredicto = str(fila.get("Veredicto", "")).strip().upper()
            if not ticker:
                continue

            clave_estado = f"{marco}:{ticker}"

            if self.solo_favoritos and ticker not in self.favoritos:
                historial[clave_estado] = veredicto
                continue

            previo = historial.get(clave_estado)
            if veredicto in ("COMPRA", "VENTA") and veredicto != previo:
                acciones = fila.get("Acciones", 0)
                sl = fila.get("SL", "-")
                tp = fila.get("TP", "-")
                texto = (
                    f"{veredicto} en {ticker} ({marco})\n"
                    f"Acciones: {acciones} | SL: {sl} | TP: {tp}"
                )
                if self.enviar(mensaje=texto, titulo=f"Warren Strategy · {ticker}"):
                    enviados += 1
                    historial[clave_estado] = veredicto
            else:
                historial[clave_estado] = veredicto

        return enviados