import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig({
  plugins: [react()],
  build: {
    rollupOptions: {
      output: {
        manualChunks: {
          'vendor-mantine': ['@mantine/core', '@mantine/hooks'],
          'vendor-charts': ['lightweight-charts'],
        },
      },
    },
  },
  server: {
    host: '127.0.0.1',
    port: 5173,
    strictPort: true,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8600',
        changeOrigin: false,
      },
      '/ws': {
        target: 'ws://127.0.0.1:8600',
        ws: true,
        changeOrigin: false,
      },
    },
  },
});
