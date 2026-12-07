from __future__ import annotations

import json
import uuid
import streamlit as st
import streamlit.components.v1 as components


_QUEUE_KEY = "_browser_notif_queue"
_UNLOCKER_KEY = "_browser_audio_unlocker_rendered"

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
    def _emitir_html(cls, html: str) -> None:
        if hasattr(st, "iframe"):
            st.iframe(html, width=1, height=1)
        else:
            components.html(html, height=0, width=0)

    @classmethod
    def render_pendientes(cls, *, habilitado_en_ui: bool = False) -> int:
        """Drena y dispara en el navegador las notificaciones y sonidos pendientes."""
        cola = st.session_state.pop(_QUEUE_KEY, None)
        eventos = [e for e in cola if isinstance(e, dict)] if isinstance(cola, list) else []
        if eventos:
            html = cls._construir_html_js(eventos, solo_desbloqueo=False)
            cls._emitir_html(html)
            st.session_state[_UNLOCKER_KEY] = True
            return len(eventos)

        if habilitado_en_ui and not st.session_state.get(_UNLOCKER_KEY, False):
            html = cls._construir_html_js([], solo_desbloqueo=True)
            cls._emitir_html(html)
            st.session_state[_UNLOCKER_KEY] = True
        return 0
