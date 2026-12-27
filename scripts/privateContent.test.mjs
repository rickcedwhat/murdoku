import { existsSync } from 'node:fs';
import { execFileSync } from 'node:child_process';
import { expect, it } from 'vitest';

it.skipIf(!existsSync('.git'))('keeps local libraries and book captures out of the shared checkout', () => {
  const tracked = execFileSync('git', ['ls-files', '-z', '--', 'local-cases', 'public/people',
    'async-pipeline/fixtures', 'authoring/library', 'authoring/runs', 'async-pipeline/runs', ':(glob)public/*.json'],
    { encoding: 'utf8' });
  expect(tracked.split('\0').filter(Boolean)).toEqual([]);
});
