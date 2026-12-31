import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import { sharedAssets } from './scripts/copy-shared-assets.mjs';

export default defineConfig({
  plugins: [react(), sharedAssets()],
  // Only ship the asset folders copied by scripts/copy-shared-assets.mjs.
  // The development server still serves locally imported portraits.
  build: { copyPublicDir: false },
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
