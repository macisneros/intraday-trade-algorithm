from __future__ import annotations

import json
import time
import uuid
import streamlit as st
import streamlit.components.v1 as components


_BROWSER_NOTIF_REV = 4
_QUEUE_KEY = "_browser_notif_queue"
_UNLOCKER_KEY = "_browser_audio_unlocker_rendered"
# Avisos ya enviados a la página hace poco. Se reenvían en cada refresco durante este plazo por si la página
# se redibujó antes de mostrarlos; el navegador ignora los que ya mostró (por su uid).
_RECIENTES_KEY = "_browser_notif_recientes"
SEGUNDOS_RECIENTES = 120
# Tarjetas largas (p. ej. un resumen de señales): se muestran colapsadas, como en el historial.
_LINEAS_SIN_COLAPSAR = 8
_LINEAS_VISIBLES = 6
# Con el motor activo, último id del historial ya repetido en el navegador (ver `espejar_movil`).
ESPEJO_DESDE_KEY = "_browser_notif_espejo_desde_id"

# Melodías suaves en Hz (frecuencia, duración_seg, retardo_seg, tipo_onda)
_TONOS_WEB_AUDIO: dict[str, list[tuple[float, float, float, str]]] = {
    "buy": [
        (523.25, 0.14, 0.00, "triangle"),   # C5
        (659.25, 0.14, 0.11, "triangle"),   # E5
        (783.99, 0.24, 0.22, "sine"),       # G5
    ],
    "sell": [
        (783.99, 0.14, 0.00, "triangle"),   # G5
        (659.25, 0.14, 0.11, "triangle"),   # E5
        (523.25, 0.24, 0.22, "sine"),       # C5
    ],
    "warning": [
        (440.00, 0.16, 0.00, "triangle"),   # A4
        (392.00, 0.22, 0.18, "triangle"),   # G4
    ],
    "price": [
        (659.25, 0.15, 0.00, "sine"),       # E5
        (987.77, 0.28, 0.14, "sine"),       # B5
    ],
    "urgent": [
        (880.00, 0.12, 0.00, "sawtooth"),   # A5
        (880.00, 0.12, 0.16, "sawtooth"),   # A5
        (698.46, 0.26, 0.32, "triangle"),   # F5
    ],
    "test": [
        (659.25, 0.12, 0.00, "sine"),       # E5
        (830.61, 0.12, 0.11, "sine"),       # G#5
        (987.77, 0.22, 0.22, "sine"),       # B5
    ],
}


class BrowserNotifier:
    """Gestiona la cola y el despacho de notificaciones nativas del navegador + sonido Web Audio."""

    @staticmethod
    def inferir_tono(titulo: str = "", mensaje: str = "", tags: str = "") -> str:
        t_low = f"{titulo} {mensaje} {tags}".lower()
        if "prueba" in t_low or "test" in t_low:
            return "test"
        if (
            "sl y tp" in t_low
            or "cruzó sl" in t_low
            or "sl tocado" in t_low
            or "quiebre" in t_low
            or "condición de salida" in t_low
            or "cierre automático" in t_low
            or "rotating_light" in t_low
        ):
            return "urgent"
        if "alerta precio" in t_low or "precio objetivo" in t_low or "dart" in t_low:
            return "price"
        if (
            "desaceler" in t_low
            or "+1r" in t_low
            or "breakeven" in t_low
            or "shield" in t_low
            or "warning" in t_low
        ):
            return "warning"
        if (
            "alcanzó tp" in t_low
            or "tp alcanzado" in t_low
            or "compra" in t_low
            or "rocket" in t_low
        ):
            return "buy"
        if "venta" in t_low or "chart_with_downwards_trend" in t_low:
            return "sell"
        return "price"

    @classmethod
    def encolar_evento(
        cls,
        *,
        titulo: str,
        cuerpo: str,
        tono: str | None = None,
        sonido: bool = True,
        tag: str = "",
        solicitar_permiso: bool = True,
    ) -> dict:
        """Agrega un evento a la cola de sesión para ser disparado en el navegador."""
        titulo_limpio = str(titulo or "Warren Strategy").strip() or "Warren Strategy"
        cuerpo_limpio = str(cuerpo or "").strip()
        tono_final = str(tono or "").strip().lower()
        if tono_final not in _TONOS_WEB_AUDIO:
            tono_final = cls.inferir_tono(titulo_limpio, cuerpo_limpio)

        cola = st.session_state.get(_QUEUE_KEY)
        if not isinstance(cola, list):
            cola = []

        # Evitar duplicados idénticos dentro de la misma pasada
        for prev in cola:
            if (
                isinstance(prev, dict)
                and prev.get("title") == titulo_limpio
                and prev.get("body") == cuerpo_limpio
                and prev.get("tone") == tono_final
            ):
                return prev

        evento = {
            "uid": f"bn_{uuid.uuid4().hex[:10]}",
            "title": titulo_limpio,
            "body": cuerpo_limpio,
            "tone": tono_final,
            "sound": bool(sonido),
            "tag": str(tag or f"warren-{tono_final}").strip()[:64],
            "askPermission": bool(solicitar_permiso),
        }
        cola.append(evento)
        st.session_state[_QUEUE_KEY] = cola
        return evento

    @classmethod
    def obtener_cola_pendiente(cls) -> list[dict]:
        cola = st.session_state.get(_QUEUE_KEY)
        return list(cola) if isinstance(cola, list) else []

    @classmethod
    def _recientes(cls) -> list[tuple[float, dict]]:
        limite = time.time() - SEGUNDOS_RECIENTES
        guardados = st.session_state.get(_RECIENTES_KEY)
        return [(t, e) for t, e in guardados if t >= limite] if isinstance(guardados, list) else []

    @classmethod
    def recuperar_perdidos(cls, notificaciones: list[dict], *, sonido: bool = True) -> int:
        """Encola los avisos de navegador del historial que esta ventana no ha mostrado: los generó otra que se
        recargó o se cerró antes de enseñarlos. `notificaciones` viene de más nueva a más vieja."""
        eventos = cls.obtener_cola_pendiente() + [e for _, e in cls._recientes()]
        conocidos = {(e.get("title"), e.get("body")) for e in eventos}
        n = 0
        for f in reversed(notificaciones):
            if "navegador" in f["canales"].split(",") and (f["titulo"], f["mensaje"]) not in conocidos:
                cls.encolar_evento(
                    titulo=f["titulo"], cuerpo=f["mensaje"], sonido=sonido, tag=f"warren-hist-{f['id']}"
                )
                n += 1
        return n

    @classmethod
    def espejar_movil(cls, notificaciones: list[dict], *, sonido: bool = True) -> int:
        """Con el motor activo, él decide los avisos y los envía al móvil; el navegador muestra esos mismos.
        `notificaciones` viene del historial, de más nueva a más vieja. La primera vez solo repite los de los
        últimos SEGUNDOS_RECIENTES, para no soltar de golpe los antiguos al abrir la página. Las alertas de
        precio no se repiten: la interfaz ya las manda a los dos canales a la vez."""
        from ui import historial_notificaciones

        desde = st.session_state.get(ESPEJO_DESDE_KEY)
        if desde is None:
            limite = time.time() - SEGUNDOS_RECIENTES
            candidatas = [f for f in notificaciones if f["creada"] >= limite]
        else:
            candidatas = [f for f in notificaciones if f["id"] > int(desde)]
        eventos = cls.obtener_cola_pendiente() + [e for _, e in cls._recientes()]
        conocidos = {(e.get("title"), e.get("body")) for e in eventos}
        n = 0
        for f in reversed(candidatas):
            canales = f["canales"].split(",")
            # Lo que llegó al móvil, y también lo que el motor no pudo enviarle (ntfy falló o llegó al límite).
            enviada_por_motor = "movil" in canales or historial_notificaciones.CANAL_SIN_MOVIL in canales
            if not enviada_por_motor or "navegador" in canales or f.get("tipo") == "Precio":
                continue
            if (f["titulo"], f["mensaje"]) in conocidos:
                continue
            cls.encolar_evento(titulo=f["titulo"], cuerpo=f["mensaje"], sonido=sonido, tag=f"warren-movil-{f['id']}")
            # También salió por la web: el historial lo muestra con su icono.
            historial_notificaciones.agregar_canal(f["id"], "navegador")
            n += 1
        ids = [int(f["id"]) for f in notificaciones]
        st.session_state[ESPEJO_DESDE_KEY] = max(ids + [int(desde or 0)])
        return n

    @classmethod
    def _construir_html_js(cls, eventos: list[dict], solo_desbloqueo: bool = False) -> str:
        eventos_json = json.dumps(eventos, ensure_ascii=False).replace("</", "<\\/")
        tonos_json = json.dumps(_TONOS_WEB_AUDIO, ensure_ascii=False)
        solo_unlock_js = "true" if solo_desbloqueo else "false"
        return f"""
<script>
(function() {{
  const hostWin = (function() {{
    try {{
      if (window.parent && window.parent.document) return window.parent;
    }} catch (e) {{}}
    return window;
  }})();

  function getAudioCtx() {{
    const Ctx = hostWin.AudioContext || hostWin.webkitAudioContext || window.AudioContext || window.webkitAudioContext;
    if (!Ctx) return null;
    if (!hostWin.__warrenAudioCtx) {{
      try {{
        hostWin.__warrenAudioCtx = new Ctx();
      }} catch (e) {{
        return null;
      }}
    }}
    return hostWin.__warrenAudioCtx;
  }}

  function bindAudioUnlocker() {{
    if (hostWin.__warrenAudioUnlockBound) return;
    hostWin.__warrenAudioUnlockBound = true;
    const unlock = function() {{
      const ctx = getAudioCtx();
      if (ctx && ctx.state === "suspended") {{
        try {{ ctx.resume(); }} catch (e) {{}}
      }}
    }};
    try {{
      hostWin.document.addEventListener("pointerdown", unlock, {{ passive: true }});
      hostWin.document.addEventListener("keydown", unlock, {{ passive: true }});
    }} catch (e) {{}}
  }}

  bindAudioUnlocker();

  if ({solo_unlock_js}) {{
    return;
  }}

  const TONOS = {tonos_json};
  const EVENTOS = {eventos_json};

  if (!hostWin.__warrenNotifSeen) {{
    hostWin.__warrenNotifSeen = new Set();
  }}

  const ESTILOS_TONO = {{
    buy:     {{ accent: "#00e676", icon: "🚀", badge: "COMPRA" }},
    sell:    {{ accent: "#ff5252", icon: "📉", badge: "VENTA" }},
    price:   {{ accent: "#29b6f6", icon: "🎯", badge: "ALERTA" }},
    warning: {{ accent: "#ffb300", icon: "⚠️", badge: "AVISO" }},
    urgent:  {{ accent: "#ff1744", icon: "🚨", badge: "URGENTE" }},
    test:    {{ accent: "#7c4dff", icon: "🔔", badge: "PRUEBA" }}
  }};

  function ensureToastRuntime() {{
    const doc = hostWin.document;
    if (!doc || !doc.body || !doc.head) return null;
    if (hostWin.__warrenToastRuntimeRev !== 3) {{
      const oldStyle = doc.getElementById("warren-toast-styles");
      if (oldStyle) oldStyle.remove();
      const oldScript = doc.getElementById("warren-toast-runtime");
      if (oldScript) oldScript.remove();

      const style = doc.createElement("style");
      style.id = "warren-toast-styles";
      style.textContent = `
        #warren-toast-stack {{
          position: fixed;
          top: 64px;
          right: 18px;
          z-index: 999999;
          width: 340px;
          max-width: calc(100vw - 28px);
          max-height: calc(100vh - 84px);
          overflow-y: auto;
          display: flex;
          flex-direction: column;
          gap: 10px;
          pointer-events: none;
          font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
        }}
        #warren-toast-clear-all {{
          pointer-events: auto;
          align-self: flex-end;
          background: rgba(24, 28, 38, 0.94);
          color: #cfd8dc;
          border: 1px solid rgba(255, 255, 255, 0.16);
          border-radius: 6px;
          padding: 4px 10px;
          font-size: 11px;
          cursor: pointer;
          box-shadow: 0 4px 12px rgba(0, 0, 0, 0.35);
          display: none;
        }}
        #warren-toast-clear-all:hover {{
          background: rgba(45, 52, 68, 0.98);
          color: #ffffff;
        }}
        .warren-toast-card {{
          pointer-events: auto;
          background: rgba(19, 23, 34, 0.96);
          color: #f1f5f9;
          border: 1px solid rgba(255, 255, 255, 0.14);
          border-left: 4px solid #29b6f6;
          border-radius: 8px;
          padding: 11px 12px 11px 13px;
          box-shadow: 0 8px 24px rgba(0, 0, 0, 0.45);
          backdrop-filter: blur(8px);
          animation: warrenToastIn 0.2s ease-out;
        }}
        .warren-toast-header {{
          display: flex;
          align-items: flex-start;
          justify-content: space-between;
          gap: 8px;
          margin-bottom: 5px;
        }}
        .warren-toast-title {{
          font-size: 13px;
          font-weight: 700;
          line-height: 1.3;
          color: #ffffff;
          word-break: break-word;
        }}
        .warren-toast-time {{
          font-size: 10px;
          color: #94a3b8;
          font-weight: 500;
          margin-left: 6px;
          white-space: nowrap;
        }}
        .warren-toast-close {{
          background: transparent;
          border: none;
          color: #94a3b8;
          font-size: 15px;
          line-height: 1;
          padding: 2px 5px;
          border-radius: 4px;
          cursor: pointer;
          flex-shrink: 0;
        }}
        .warren-toast-close:hover {{
          background: rgba(255, 255, 255, 0.12);
          color: #ffffff;
        }}
        .warren-toast-body {{
          font-size: 12px;
          line-height: 1.4;
          color: #cbd5e1;
          white-space: pre-line;
          word-break: break-word;
        }}
        /* Avisos largos: las primeras líneas y un desplegable con el resto. */
        .warren-toast-mas summary {{
          cursor: pointer; list-style: none; color: #8ab4f8; margin: 2px 0;
        }}
        .warren-toast-mas summary::-webkit-details-marker {{ display: none; }}
        .warren-toast-mas summary:hover {{ text-decoration: underline; }}
        .warren-toast-mas .ver-menos, .warren-toast-mas[open] .ver-mas {{ display: none; }}
        .warren-toast-mas[open] .ver-menos {{ display: inline; }}
        .warren-toast-bloque + .warren-toast-bloque {{ margin-top: 8px; }}
        /* Encabezados que agrupan activos («Terminadas en esta vela (2):»…): resaltados. */
        .warren-toast-grupo {{
          display: block; font-weight: 700; color: #fcd34d;
          border-left: 3px solid #fcd34d; padding-left: 6px; margin-bottom: 2px;
        }}
        @keyframes warrenToastIn {{
          from {{ opacity: 0; transform: translateX(20px); }}
          to {{ opacity: 1; transform: translateX(0); }}
        }}
      `;
      doc.head.appendChild(style);

      // Instalar el manejador en el Realm de la ventana principal (hostWin),
      // para que los botones ✕ y 'Cerrar todas' sigan funcionando aunque Streamlit destruya el iframe.
      const rt = doc.createElement("script");
      rt.id = "warren-toast-runtime";
      rt.textContent = `
        (function() {{
          window.__warrenToastRuntimeRev = 3;
          if (window.__warrenToastClickHandler) {{
            try {{ document.removeEventListener("click", window.__warrenToastClickHandler, true); }} catch (e) {{}}
          }}
          function updateClearBtn(stack) {{
            if (!stack) return;
            var btn = stack.querySelector("#warren-toast-clear-all");
            if (!btn) return;
            var cards = stack.querySelectorAll(".warren-toast-card");
            if (cards.length >= 2) {{
              btn.style.display = "inline-block";
              btn.textContent = "Cerrar todas (" + cards.length + ") ✕";
            }} else {{
              btn.style.display = "none";
            }}
          }}
          function ensureStack() {{
            var stack = document.getElementById("warren-toast-stack");
            if (!stack) {{
              stack = document.createElement("div");
              stack.id = "warren-toast-stack";
              var btnClear = document.createElement("button");
              btnClear.id = "warren-toast-clear-all";
              btnClear.type = "button";
              btnClear.textContent = "Cerrar todas ✕";
              stack.appendChild(btnClear);
              document.body.appendChild(stack);
            }}
            return stack;
          }}
          window.__warrenToastClickHandler = function(e) {{
            var target = e.target;
            if (!target || typeof target.closest !== "function") return;
            var btnClear = target.closest("#warren-toast-clear-all");
            if (btnClear) {{
              e.preventDefault();
              e.stopPropagation();
              var stack = document.getElementById("warren-toast-stack");
              if (stack) {{
                stack.querySelectorAll(".warren-toast-card").forEach(function(el) {{ el.remove(); }});
                updateClearBtn(stack);
              }}
              return;
            }}
            var btnClose = target.closest(".warren-toast-close");
            if (btnClose) {{
              e.preventDefault();
              e.stopPropagation();
              var card = btnClose.closest(".warren-toast-card");
              var stack2 = document.getElementById("warren-toast-stack");
              if (card) card.remove();
              updateClearBtn(stack2);
            }}
          }};
          document.addEventListener("click", window.__warrenToastClickHandler, true);
          window.__warrenToastEnsureStack = ensureStack;
          window.__warrenToastUpdateClear = updateClearBtn;
        }})();
      `;
      doc.head.appendChild(rt);
    }}
    return hostWin.__warrenToastEnsureStack ? hostWin.__warrenToastEnsureStack() : null;
  }}

  function showToastCard(ev) {{
    const doc = hostWin.document;
    const stack = ensureToastRuntime();
    if (!doc || !stack) return;

    const tagKey = String(ev.tag || ev.uid || "");
    if (tagKey) {{
      stack.querySelectorAll(".warren-toast-card").forEach(function(prev) {{
        if (prev.getAttribute("data-warren-tag") === tagKey) {{
          prev.remove();
        }}
      }});
    }}

    const meta = ESTILOS_TONO[ev.tone] || ESTILOS_TONO.price;
    const card = doc.createElement("div");
    card.className = "warren-toast-card";
    card.style.borderLeftColor = meta.accent;
    if (tagKey) {{
      card.setAttribute("data-warren-tag", tagKey);
    }}

    const header = doc.createElement("div");
    header.className = "warren-toast-header";

    const titleWrap = doc.createElement("div");
    titleWrap.className = "warren-toast-title";
    const now = new Date();
    const hhmm = now.toTimeString().slice(0, 5);
    titleWrap.textContent = meta.icon + " " + String(ev.title || "Warren Strategy");
    const timeSpan = doc.createElement("span");
    timeSpan.className = "warren-toast-time";
    timeSpan.textContent = hhmm;
    titleWrap.appendChild(timeSpan);

    const closeBtn = doc.createElement("button");
    closeBtn.className = "warren-toast-close";
    closeBtn.type = "button";
    closeBtn.title = "Cerrar notificación";
    closeBtn.setAttribute("aria-label", "Cerrar notificación");
    closeBtn.textContent = "✕";

    header.appendChild(titleWrap);
    header.appendChild(closeBtn);
    card.appendChild(header);

    if (ev.body) {{
      const body = doc.createElement("div");
      body.className = "warren-toast-body";
      // Por bloques (separados por una línea en blanco). Un bloque puede empezar con un encabezado que
      // agrupa activos («Terminadas en esta vela (2):»), que se resalta; si tiene muchas líneas, se ven
      // las primeras y el resto va en un desplegable.
      const RE_ENCABEZADO = /^.{{3,80}}:$/;
      const RE_GRUPO_LINEA = /^(Terminadas en esta vela:|Ya no vigentes con estos ajustes:|Siguen vigentes, pero ya no se avisan:) (.+)$/;
      const bloques = [[]];
      String(ev.body).split("\\n").forEach(function(l) {{
        if (l.trim()) bloques[bloques.length - 1].push(l);
        else if (bloques[bloques.length - 1].length) bloques.push([]);
      }});
      bloques.filter(function(b) {{ return b.length; }}).forEach(function(bloque) {{
        const div = doc.createElement("div");
        div.className = "warren-toast-bloque";
        let lineas = bloque;
        const enLinea = RE_GRUPO_LINEA.exec(bloque[0]);
        if ((bloque.length > 1 && RE_ENCABEZADO.test(bloque[0])) || enLinea) {{
          const g = doc.createElement("span");
          g.className = "warren-toast-grupo";
          g.textContent = enLinea ? enLinea[1] : bloque[0];
          div.appendChild(g);
          lineas = enLinea ? [enLinea[2]].concat(bloque.slice(1)) : bloque.slice(1);
        }}
        if (lineas.length > {_LINEAS_SIN_COLAPSAR}) {{
          const ocultas = lineas.slice({_LINEAS_VISIBLES});
          div.appendChild(doc.createTextNode(lineas.slice(0, {_LINEAS_VISIBLES}).join("\\n")));
          const det = doc.createElement("details");
          det.className = "warren-toast-mas";
          const sum = doc.createElement("summary");
          const mas = doc.createElement("span");
          mas.className = "ver-mas";
          mas.textContent = "▾ Ver " + ocultas.length + " más";
          const menos = doc.createElement("span");
          menos.className = "ver-menos";
          menos.textContent = "▴ Ver menos";
          sum.appendChild(mas);
          sum.appendChild(menos);
          det.appendChild(sum);
          det.appendChild(doc.createTextNode(ocultas.join("\\n")));
          div.appendChild(det);
        }} else {{
          div.appendChild(doc.createTextNode(lineas.join("\\n")));
        }}
        body.appendChild(div);
      }});
      card.appendChild(body);
    }}

    const btnClear = stack.querySelector("#warren-toast-clear-all");
    if (btnClear && btnClear.nextSibling) {{
      stack.insertBefore(card, btnClear.nextSibling);
    }} else {{
      stack.appendChild(card);
    }}
    if (hostWin.__warrenToastUpdateClear) {{
      hostWin.__warrenToastUpdateClear(stack);
    }}
  }}

  function playTone(toneName) {{
    const ctx = getAudioCtx();
    if (!ctx) return;
    const notes = TONOS[toneName] || TONOS.price;
    const run = function() {{
      const now = ctx.currentTime + 0.02;
      notes.forEach(function(item) {{
        const freq = item[0], dur = item[1], delay = item[2], wave = item[3];
        try {{
          const osc = ctx.createOscillator();
          const gain = ctx.createGain();
          osc.type = wave || "sine";
          osc.frequency.setValueAtTime(freq, now + delay);
          const vol = wave === "sawtooth" ? 0.14 : 0.22;
          gain.gain.setValueAtTime(0.0001, now + delay);
          gain.gain.exponentialRampToValueAtTime(vol, now + delay + 0.015);
          gain.gain.exponentialRampToValueAtTime(0.0001, now + delay + dur);
          osc.connect(gain);
          gain.connect(ctx.destination);
          osc.start(now + delay);
          osc.stop(now + delay + dur + 0.02);
        }} catch (e) {{}}
      }});
    }};
    if (ctx.state === "suspended") {{
      try {{
        ctx.resume().then(run).catch(function() {{}});
      }} catch (e) {{}}
    }} else {{
      run();
    }}
  }}

  function showNotification(ev) {{
    const Notif = hostWin.Notification || window.Notification;
    if (!Notif) return;
    const emit = function() {{
      try {{
        const n = new Notif(ev.title, {{
          body: ev.body || "",
          tag: ev.tag || ev.uid,
          silent: false
        }});
        n.onclick = function() {{
          try {{ hostWin.focus(); }} catch (e) {{}}
          try {{ n.close(); }} catch (e) {{}}
        }};
      }} catch (e) {{}}
    }};
    if (Notif.permission === "granted") {{
      emit();
    }} else if (Notif.permission === "default" && ev.askPermission) {{
      try {{
        const res = Notif.requestPermission();
        if (res && typeof res.then === "function") {{
          res.then(function(perm) {{ if (perm === "granted") emit(); }}).catch(function() {{}});
        }}
      }} catch (e) {{}}
    }}
  }}

  let soundPlayed = false;
  EVENTOS.forEach(function(ev, idx) {{
    if (!ev || !ev.uid || hostWin.__warrenNotifSeen.has(ev.uid)) return;
    hostWin.__warrenNotifSeen.add(ev.uid);
    if (hostWin.__warrenNotifSeen.size > 200) {{
      const first = hostWin.__warrenNotifSeen.values().next().value;
      hostWin.__warrenNotifSeen.delete(first);
    }}
    showToastCard(ev);
    showNotification(ev);
    if (ev.sound && !soundPlayed) {{
      soundPlayed = true;
      setTimeout(function() {{ playTone(ev.tone); }}, idx * 80);
    }}
  }});
}})();
</script>
"""

    @classmethod
    def _emitir_html(cls, html: str, contenedor=None) -> None:
        if contenedor is not None:
            with contenedor:
                if hasattr(st, "iframe"):
                    st.iframe(html, width=1, height=1)
                else:
                    components.html(html, height=0, width=0)
            return
        if hasattr(st, "iframe"):
            st.iframe(html, width=1, height=1)
        else:
            components.html(html, height=0, width=0)

    @classmethod
    def render_pendientes(cls, *, habilitado_en_ui: bool = False, contenedor=None) -> int:
        """Drena y dispara en el navegador las notificaciones y sonidos pendientes."""
        cola = st.session_state.pop(_QUEUE_KEY, None)
        eventos = [e for e in cola if isinstance(e, dict)] if isinstance(cola, list) else []
        recientes = cls._recientes() + [(time.time(), e) for e in eventos]
        st.session_state[_RECIENTES_KEY] = recientes
        if recientes:
            html = cls._construir_html_js([e for _, e in recientes], solo_desbloqueo=False)
            cls._emitir_html(html, contenedor=contenedor)
            st.session_state[_UNLOCKER_KEY] = True
            return len(eventos)

        if habilitado_en_ui and not st.session_state.get(_UNLOCKER_KEY, False):
            html = cls._construir_html_js([], solo_desbloqueo=True)
            cls._emitir_html(html, contenedor=contenedor)
            st.session_state[_UNLOCKER_KEY] = True
            return 0
        if contenedor is not None:
            contenedor.empty()
        return 0
