import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig({
  plugins: [react()],
  build: { rollupOptions: { input: { main: new URL('./index.html', import.meta.url).pathname, tablePlayground: new URL('./table-playground.html', import.meta.url).pathname } } },
  server: { port: 5180, strictPort: true },
});
