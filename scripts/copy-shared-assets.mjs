import { cpSync } from 'node:fs';
import { resolve } from 'node:path';

/** @returns {import('vite').Plugin} */
export function sharedAssets() {
  let source;
  return {
    name: 'copy-shared-assets',
    apply: 'build',
    configResolved(config) {
      source = config.publicDir;
    },
    writeBundle({ dir }) {
      for (const folder of ['areas', 'objects', 'terrain']) {
        cpSync(resolve(source, folder), resolve(dir, folder), { recursive: true });
      }
    },
  };
}
