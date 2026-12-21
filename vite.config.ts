import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5180,
    strictPort: true,
    proxy: {
      '/authoring-api': {
        target: 'http://127.0.0.1:5181',
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/authoring-api/, ''),
      },
    },
  },
});
