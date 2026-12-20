"""CSS global, estilos de Modo Replay y script JS de persistencia de pestaña principal."""
from __future__ import annotations

import streamlit as st


def inyectar_css_global() -> None:
        st.markdown(
            """
            <style>
            [data-testid="stDeployButton"],
            .stDeployButton,
            [data-testid="stToolbarActionButton"],
            [data-testid="stMainMenu"] {
                display: none !important;
                visibility: hidden !important;
            }
            /* Mostrar todas las etiquetas de Activos en Radar sin recorte de 4.5 filas */
            .st-key-radar_tickers_multiselect [data-testid="stMultiSelect"] :has(> [data-testid="stMultiSelectTagsContainer"]),
            .st-key-radar_tickers_multiselect [data-testid="stMultiSelectTagsContainer"],
            .st-key-radar_tickers_multiselect [data-baseweb="select"] > div {
                max-height: none !important;
                overflow-y: visible !important;
            }
            /* Campos de entrada libre de tickers: sin flecha desplegable ni popup "No results" */
            .st-key-pos_diario_filtro_tickers [data-baseweb="select"] svg[title="open"],
            .st-key-tc_flt_val_cat_hist_senales_ticker [data-baseweb="select"] svg[title="open"],
            .st-key-tc_flt_val_cat_hist_senales_Ticker [data-baseweb="select"] svg[title="open"],
            .st-key-tc_flt_val_cat_pos_abiertas_Ticker [data-baseweb="select"] svg[title="open"],
            .st-key-tc_flt_val_cat_pos_abiertas_ticker [data-baseweb="select"] svg[title="open"],
            .st-key-tc_flt_val_cat_premarket_scan_Ticker [data-baseweb="select"] svg[title="open"],
            .st-key-tc_flt_val_cat_premarket_scan_ticker [data-baseweb="select"] svg[title="open"] {
                display: none !important;
            }
            body:has(
                .st-key-pos_diario_filtro_tickers:focus-within,
                .st-key-pos_diario_filtro_tickers [aria-expanded="true"],
                .st-key-tc_flt_val_cat_hist_senales_ticker:focus-within,
                .st-key-tc_flt_val_cat_hist_senales_ticker [aria-expanded="true"],
                .st-key-tc_flt_val_cat_hist_senales_Ticker:focus-within,
                .st-key-tc_flt_val_cat_hist_senales_Ticker [aria-expanded="true"],
                .st-key-tc_flt_val_cat_pos_abiertas_Ticker:focus-within,
                .st-key-tc_flt_val_cat_pos_abiertas_Ticker [aria-expanded="true"],
                .st-key-tc_flt_val_cat_pos_abiertas_ticker:focus-within,
                .st-key-tc_flt_val_cat_pos_abiertas_ticker [aria-expanded="true"],
                .st-key-tc_flt_val_cat_premarket_scan_Ticker:focus-within,
                .st-key-tc_flt_val_cat_premarket_scan_Ticker [aria-expanded="true"],
                .st-key-tc_flt_val_cat_premarket_scan_ticker:focus-within,
                .st-key-tc_flt_val_cat_premarket_scan_ticker [aria-expanded="true"]
            ) div[data-baseweb="popover"]:has([data-testid="stSelectboxVirtualDropdownEmpty"]) {
                display: none !important;
            }
            </style>
            """,
            unsafe_allow_html=True,
        )



def inyectar_css_replay(activo: bool) -> None:
    """Dibuja siempre el <style> (vacío fuera de Replay) para no desmontar la página al alternar."""
    css_replay = (
        """
            [data-testid="stSidebar"] > div:first-child,
            [data-testid="stSidebar"] {
                background-color: #1e1533 !important;
            }
            [data-testid="stSidebar"] {
                border-right: 3px solid #8b5cf6 !important;
            }
        """
        if activo
        else ""
    )
    st.markdown(f"<style>{css_replay}</style>", unsafe_allow_html=True)


# La lógica se instala en la PÁGINA PRINCIPAL (no en el iframe): cuando Streamlit vuelve a
# montar las pestañas (p. ej. al entrar/salir de Modo Replay) el iframe se recrea y todo lo
# que viviera en él (listeners, temporizadores) deja de funcionar.
_JS_MEMORIA_TAB_PRINCIPAL = """<html><body><script>
(function() {
  try {
    const hostWin = window.parent;
    const doc = hostWin.document;
    const VERSION = 3;
    if (hostWin.__warrenTabMemV === VERSION) { return; }
    hostWin.__warrenTabMemV = VERSION;

    const logica = function() {
      const hostWin = window;
      const doc = document;
      const LS_KEY = "warren_tab_principal_idx";
      // La pestaña se recuerda por su nombre: así sobrevive a que se añadan o reordenen pestañas.
      // LS_KEY guarda además su posición, para la URL cuando las pestañas aún no se han dibujado.
      const LS_NOMBRE = "warren_tab_principal_nombre";
      // Orden de las pestañas antes de existir 2️⃣ Portafolio: traduce una posición guardada por la versión anterior.
      const NOMBRES_ANTIGUOS = ["Radar y Decisión", "Volumen e Indicadores", "Gráfico y Estructura",
                                "Señales y Calibración", "Posiciones y Diario"];
      const QP = "tab";
      const MARCA = "Radar y Decisi";
      const SEL_TAB = '[data-testid="stTab"], [data-baseweb="tab"], button[role="tab"]';
      const SEL_CONT = '[data-testid="stTabs"], [data-baseweb="tab-list"]';

      const tabsPrincipales = function() {
        const contenedores = doc.querySelectorAll(SEL_CONT);
        for (const cont of contenedores) {
          const tabs = Array.from(cont.querySelectorAll(SEL_TAB)).filter(function(t) {
            return t.closest(SEL_CONT) === cont;
          });
          for (const t of tabs) {
            if ((t.innerText || "").indexOf(MARCA) !== -1) { return tabs; }
          }
        }
        return null;
      };
      const nombreDe = function(tab) {
        return (tab.innerText || "").replace(/^[^A-Za-zÁÉÍÓÚÑáéíóúñ]+/, "").trim();
      };
      const leerNombre = function() {
        try { return hostWin.localStorage.getItem(LS_NOMBRE) || ""; } catch (err) { return ""; }
      };
      const leerGuardada = function() {
        // Con las pestañas dibujadas, la posición sale del nombre (y se actualiza la guardada).
        const nombre = leerNombre();
        const tabs = nombre ? tabsPrincipales() : null;
        if (tabs) {
          const pos = tabs.findIndex(function(t) { return nombreDe(t) === nombre; });
          if (pos !== -1) {
            try { hostWin.localStorage.setItem(LS_KEY, String(pos + 1)); } catch (err) {}
            return pos + 1;
          }
        }
        try {
          const v = parseInt(hostWin.localStorage.getItem(LS_KEY) || "", 10);
          return (v >= 1 && v <= 9) ? v : null;
        } catch (err) { return null; }
      };
      try {
        if (!leerNombre()) {
          const v = parseInt(hostWin.localStorage.getItem(LS_KEY) || "", 10);
          if (v >= 1 && v <= NOMBRES_ANTIGUOS.length) {
            // Memoria de la versión anterior (solo posición): se traduce a nombre y a su posición nueva.
            hostWin.localStorage.setItem(LS_NOMBRE, NOMBRES_ANTIGUOS[v - 1]);
            hostWin.localStorage.setItem(LS_KEY, String(v === 1 ? 1 : v + 1));
          } else {
            // Si aún no hay nada guardado, se toma la pestaña de la URL (?tab=N).
            const u = parseInt(new hostWin.URL(hostWin.location.href).searchParams.get(QP) || "", 10);
            if (u >= 1 && u <= 9) { hostWin.localStorage.setItem(LS_KEY, String(u)); }
          }
        }
      } catch (err) {}

      // Mantener ?tab=N en la URL: Streamlit reescribe la URL al cambiar sus query params.
      const conTab = function(url) {
        const idx = leerGuardada();
        if (!idx) { return url; }
        try {
          const u = new hostWin.URL(url == null ? hostWin.location.href : String(url), hostWin.location.href);
          u.searchParams.set(QP, String(idx));
          return u.toString();
        } catch (err) { return url; }
      };
      const origReplace = hostWin.history.replaceState.bind(hostWin.history);
      const origPush = hostWin.history.pushState.bind(hostWin.history);
      hostWin.history.replaceState = function(state, title, url) { return origReplace(state, title, conTab(url)); };
      hostWin.history.pushState = function(state, title, url) { return origPush(state, title, conTab(url)); };
      const fijarUrl = function() { try { origReplace(hostWin.history.state, "", conTab(null)); } catch (err) {} };

      const guardar = function(pos) {
        try {
          hostWin.localStorage.setItem(LS_KEY, String(pos + 1));
          const tabs = tabsPrincipales();
          if (tabs && tabs[pos]) { hostWin.localStorage.setItem(LS_NOMBRE, nombreDe(tabs[pos])); }
        } catch (err) {}
        fijarUrl();
      };

      // Guardar la pestaña que elige el usuario (clic o teclado).
      doc.addEventListener("click", function(e) {
        if (!e.isTrusted) { return; }
        const tab = e.target && e.target.closest ? e.target.closest(SEL_TAB) : null;
        if (!tab) { return; }
        const tabs = tabsPrincipales();
        const pos = tabs ? tabs.indexOf(tab) : -1;
        if (pos !== -1) { guardar(pos); }
      }, true);
      doc.addEventListener("keyup", function(e) {
        if (!e.isTrusted) { return; }
        if (!e.target || !e.target.closest || !e.target.closest(SEL_TAB)) { return; }
        const tabs = tabsPrincipales();
        if (!tabs) { return; }
        const pos = tabs.findIndex(function(t) { return t.getAttribute("aria-selected") === "true"; });
        if (pos !== -1) { guardar(pos); }
      }, true);

      // Vigilante: si las pestañas se vuelven a montar (Replay, re-ejecuciones, F5) y Streamlit
      // abre otra pestaña sin que el usuario la haya elegido, se reabre la guardada.
      let pendiente = false;
      let pausaHasta = 0;
      doc.addEventListener("keydown", function(e) {
        if (e.isTrusted && e.target && e.target.closest && e.target.closest(SEL_TAB)) {
          pausaHasta = Date.now() + 800;
        }
      }, true);
      const restaurar = function() {
        pendiente = false;
        if (Date.now() < pausaHasta) { return; }
        const guardada = leerGuardada();
        if (!guardada) { return; }
        const tabs = tabsPrincipales();
        if (!tabs) { return; }
        const objetivo = tabs[guardada - 1];
        if (objetivo && objetivo.getAttribute("aria-selected") !== "true") {
          objetivo.click();
        }
      };
      const programar = function() {
        if (pendiente) { return; }
        pendiente = true;
        hostWin.requestAnimationFrame(restaurar);
      };
      try {
        new hostWin.MutationObserver(programar).observe(doc.body, {
          childList: true, subtree: true, attributes: true, attributeFilter: ["aria-selected"],
        });
      } catch (err) {}
      hostWin.setInterval(restaurar, 400);
      fijarUrl();
      restaurar();
    };

    const s = doc.createElement("script");
    s.textContent = "(" + logica.toString() + ")();";
    doc.head.appendChild(s);
  } catch (err) {}
})();
</script></body></html>"""



def inyectar_memoria_tab_principal() -> None:
    """Recuerda la pestaña principal activa (localStorage) y la reabre al recargar la página (F5)."""
    try:
        if hasattr(st, "iframe"):
            st.iframe(_JS_MEMORIA_TAB_PRINCIPAL, width=1, height=1)
        else:
            import streamlit.components.v1 as components

            components.html(_JS_MEMORIA_TAB_PRINCIPAL, height=0, width=0)
    except Exception:
        pass
