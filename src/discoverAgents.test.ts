import { afterEach, expect, it, vi } from 'vitest';
import { discoverAgents } from './discoverAgents';

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

it('retries discovery after offline and legacy responses until manual mode is safe', async () => {
  vi.useFakeTimers();
  const fetch = vi.fn().mockRejectedValueOnce(new Error('offline'))
    .mockResolvedValueOnce(Response.json({ hasAgent: true }))
    .mockResolvedValueOnce(Response.json({ agents: [] }));
  vi.stubGlobal('fetch', fetch);
  const ready = vi.fn();
  const stop = discoverAgents(ready);
  await vi.advanceTimersByTimeAsync(3000);
  expect(ready).not.toHaveBeenCalled();
  await vi.advanceTimersByTimeAsync(6000);
  expect(ready).toHaveBeenCalledWith([]);
  expect(fetch).toHaveBeenCalledTimes(3);
  stop();
});

it('stops discovery when the scanner closes or the people photo changes', async () => {
  vi.useFakeTimers();
  const fetch = vi.fn().mockResolvedValue(Response.json({ agents: ['codex'] }));
  vi.stubGlobal('fetch', fetch);
  const ready = vi.fn();
  const stop = discoverAgents(ready);
  stop();
  await vi.advanceTimersByTimeAsync(10000);
  expect(ready).not.toHaveBeenCalled();
  expect(fetch).toHaveBeenCalledTimes(1);
});
