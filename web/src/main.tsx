import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { MantineProvider } from '@mantine/core';
import '@mantine/core/styles.css';
import './styles/notificaciones.css';
import './styles/radar.css';
import { prepararAlmacen, vigilarCuenta, type CuentasResponse } from './cuentas/cuentaActual';
import { tema } from './tema';

const raiz = document.getElementById('root')!;

/** Con qué cuenta está la app. Espera si aún arranca; con una API anterior a las cuentas, la de siempre. */
async function preguntarCuenta(): Promise<string> {
  for (;;) {
    try {
      const r = await fetch('/api/cuentas', { headers: { Accept: 'application/json' } });
      if (r.ok) return ((await r.json()) as CuentasResponse).actual;
      if (r.status < 500) return 'principal';
    } catch {
      // Sin respuesta todavía.
    }
    raiz.textContent = 'Esperando a que arranque Warren Strategy…';
    await new Promise((listo) => window.setTimeout(listo, 1000));
  }
}

async function arrancar() {
  prepararAlmacen(await preguntarCuenta());
  vigilarCuenta();
  // Después de poner lo que recordaba esta cuenta: las pantallas lo leen al cargarse.
  const { App } = await import('./App');
  raiz.textContent = '';
  createRoot(raiz).render(
    <StrictMode>
      <MantineProvider theme={tema} defaultColorScheme="dark" forceColorScheme="dark">
        <App />
      </MantineProvider>
    </StrictMode>,
  );
}

void arrancar();
