import { beforeEach, expect, it, vi } from 'vitest';
import { prepararAlmacen, vigilarCuenta } from './cuentaActual';

beforeEach(() => {
  window.localStorage.clear();
  window.sessionStorage.clear();
});

it('cada cuenta recuerda lo suyo en el navegador, y lo de antes de las cuentas es de la principal', () => {
  window.localStorage.setItem('warren.pestana', 'grafico');
  window.sessionStorage.setItem('warren.pagina', '3');
  prepararAlmacen('principal');
  expect(window.localStorage.getItem('warren.pestana')).toBe('grafico');
  expect(window.sessionStorage.getItem('warren.pagina')).toBe('3');

  prepararAlmacen('c12345678');
  expect(window.localStorage.getItem('warren.pestana')).toBeNull();
  expect(window.sessionStorage.getItem('warren.pagina')).toBeNull();
  window.localStorage.setItem('warren.pestana', 'posiciones');

  prepararAlmacen('principal');
  expect(window.localStorage.getItem('warren.pestana')).toBe('grafico');
  prepararAlmacen('c12345678');
  expect(window.localStorage.getItem('warren.pestana')).toBe('posiciones');
});

it('dice en cada petición de qué cuenta es y recarga si la app ya está con otra', async () => {
  const falso = vi.fn().mockResolvedValue(new Response('{}', { status: 409, headers: { 'X-Motivo': 'cuenta' } }));
  vi.stubGlobal('fetch', falso);
  prepararAlmacen('c12345678');
  const recargar = vi.fn();
  vigilarCuenta(recargar);
  await window.fetch('/api/posiciones', { method: 'POST', headers: { 'Content-Type': 'application/json' } });
  const cabeceras = new Headers(falso.mock.calls[0][1].headers);
  expect(cabeceras.get('X-Cuenta')).toBe('c12345678');
  expect(cabeceras.get('Content-Type')).toBe('application/json');
  expect(recargar).toHaveBeenCalledOnce();
  vi.unstubAllGlobals();
});
