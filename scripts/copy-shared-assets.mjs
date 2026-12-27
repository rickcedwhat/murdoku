import { cpSync } from 'node:fs';

for (const directory of ['areas', 'objects', 'terrain']) {
  cpSync(`public/${directory}`, `dist/${directory}`, { recursive: true });
}
