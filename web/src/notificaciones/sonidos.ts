/**
 * Síntesis de tonos suaves por Web Audio API para notificaciones en el navegador.
 * Paridad exacta con `ui/browser_notifications.py` (`_TONOS_WEB_AUDIO` e `inferir_tono`).
 */

export type TonoNotificacion = 'buy' | 'sell' | 'warning' | 'price' | 'urgent' | 'test';

type NotaAudio = readonly [freqHz: number, durSeg: number, retardoSeg: number, onda: OscillatorType];

export const TONOS_WEB_AUDIO: Record<TonoNotificacion, readonly NotaAudio[]> = {
  buy: [
    [523.25, 0.14, 0.0, 'triangle'], // C5
    [659.25, 0.14, 0.11, 'triangle'], // E5
    [783.99, 0.24, 0.22, 'sine'], // G5
  ],
  sell: [
    [783.99, 0.14, 0.0, 'triangle'], // G5
    [659.25, 0.14, 0.11, 'triangle'], // E5
    [523.25, 0.24, 0.22, 'sine'], // C5
  ],
  warning: [
    [440.0, 0.16, 0.0, 'triangle'], // A4
    [392.0, 0.22, 0.18, 'triangle'], // G4
  ],
  price: [
    [659.25, 0.15, 0.0, 'sine'], // E5
    [987.77, 0.28, 0.14, 'sine'], // B5
  ],
  urgent: [
    [880.0, 0.12, 0.0, 'sawtooth'], // A5
    [880.0, 0.12, 0.16, 'sawtooth'], // A5
    [698.46, 0.26, 0.32, 'triangle'], // F5
  ],
  test: [
    [659.25, 0.12, 0.0, 'sine'], // E5
    [830.61, 0.12, 0.11, 'sine'], // G#5
    [987.77, 0.22, 0.22, 'sine'], // B5
  ],
};

export function inferirTono(titulo = '', mensaje = '', extra = ''): TonoNotificacion {
  const tLow = `${titulo} ${mensaje} ${extra}`.toLowerCase();
  if (tLow.includes('prueba') || tLow.includes('test')) return 'test';
  if (
    tLow.includes('sl y tp') ||
    tLow.includes('cruzó sl') ||
    tLow.includes('sl tocado') ||
    tLow.includes('quiebre') ||
    tLow.includes('condición de salida') ||
    tLow.includes('cierre automático') ||
    tLow.includes('rotating_light')
  ) {
    return 'urgent';
  }
  if (tLow.includes('alerta precio') || tLow.includes('precio objetivo') || tLow.includes('dart')) {
    return 'price';
  }
  if (
    tLow.includes('desaceler') ||
    tLow.includes('+1r') ||
    tLow.includes('breakeven') ||
    tLow.includes('shield') ||
    tLow.includes('warning')
  ) {
    return 'warning';
  }
  if (
    tLow.includes('alcanzó tp') ||
    tLow.includes('tp alcanzado') ||
    tLow.includes('compra') ||
    tLow.includes('rocket')
  ) {
    return 'buy';
  }
  if (tLow.includes('venta') || tLow.includes('chart_with_downwards_trend')) {
    return 'sell';
  }
  return 'price';
}

let audioCtxGlobal: AudioContext | null = null;
let desbloqueadorRegistrado = false;

function obtenerAudioCtx(): AudioContext | null {
  if (typeof window === 'undefined') return null;
  const w = window as unknown as {
    AudioContext?: typeof AudioContext;
    webkitAudioContext?: typeof AudioContext;
  };
  const Ctx = w.AudioContext ?? w.webkitAudioContext;
  if (!Ctx) return null;
  if (!audioCtxGlobal) {
    try {
      audioCtxGlobal = new Ctx();
    } catch {
      return null;
    }
  }
  return audioCtxGlobal;
}

/** Registra un desbloqueador pasivo al primer gesto del usuario (requisito de navegadores modernos). */
export function registrarDesbloqueoAudio(): void {
  if (typeof window === 'undefined' || desbloqueadorRegistrado) return;
  desbloqueadorRegistrado = true;
  const desbloquear = () => {
    const ctx = obtenerAudioCtx();
    if (ctx && ctx.state === 'suspended') {
      ctx.resume().catch(() => {});
    }
  };
  window.addEventListener('pointerdown', desbloquear, { passive: true });
  window.addEventListener('keydown', desbloquear, { passive: true });
}

export function reproducirTono(tono: TonoNotificacion): void {
  const ctx = obtenerAudioCtx();
  if (!ctx) return;
  const notas = TONOS_WEB_AUDIO[tono] ?? TONOS_WEB_AUDIO.price;
  const ejecutar = () => {
    const ahora = ctx.currentTime + 0.02;
    for (const [freq, dur, retardo, onda] of notas) {
      try {
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.type = onda;
        osc.frequency.setValueAtTime(freq, ahora + retardo);
        const vol = onda === 'sawtooth' ? 0.08 : 0.14;
        gain.gain.setValueAtTime(0.0001, ahora + retardo);
        gain.gain.exponentialRampToValueAtTime(vol, ahora + retardo + 0.02);
        gain.gain.exponentialRampToValueAtTime(0.0001, ahora + retardo + dur);
        osc.connect(gain);
        gain.connect(ctx.destination);
        osc.start(ahora + retardo);
        osc.stop(ahora + retardo + dur + 0.02);
      } catch {
        // Ignorado en entornos sin soporte completo de Web Audio.
      }
    }
  };
  if (ctx.state === 'suspended') {
    ctx.resume().then(ejecutar).catch(() => {});
  } else {
    ejecutar();
  }
}
