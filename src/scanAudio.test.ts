import { afterEach, expect, it, vi } from 'vitest';
import { startScanAudio } from './scanAudio';

function simulateOutput() {
  vi.useFakeTimers();
  vi.stubGlobal('window', globalThis);
  const notes: number[] = [];
  const output = {
    resume: vi.fn().mockResolvedValue(undefined),
    close: vi.fn().mockResolvedValue(undefined),
    currentTime: 1,
    createGain: () => ({
      gain: { setValueAtTime() {}, linearRampToValueAtTime() {}, exponentialRampToValueAtTime() {} },
      connect() {},
    }),
    createOscillator: () => ({
      frequency: { value: 0 },
      connect: (node: GainNode) => node,
      start(at: number) { notes.push(at); },
      stop() {},
    }),
  };
  vi.stubGlobal('AudioContext', class { constructor() { return output; } });
  return { output, notes };
}

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

it('opens audio synchronously and plays one cue to move and two notes to finish', () => {
  const { output, notes } = simulateOutput();
  const sound = startScanAudio()!;
  expect(output.resume).toHaveBeenCalledOnce();
  sound.play(false);
  expect(notes).toHaveLength(1);
  output.currentTime += 3;
  sound.play(true);
  expect(notes).toHaveLength(3);
  expect(notes[2]).toBeGreaterThan(notes[1]);
  sound.release();
  vi.advanceTimersByTime(800);
  expect(output.close).not.toHaveBeenCalled();
  vi.runAllTimers();
  expect(output.close).toHaveBeenCalledOnce();
});

it('keeps audio open across a viewfinder remount and releases it after cancel', () => {
  const { output } = simulateOutput();
  const sound = startScanAudio()!;
  sound.release();
  sound.retain();
  vi.runAllTimers();
  expect(output.close).not.toHaveBeenCalled();
  sound.release();
  vi.runAllTimers();
  expect(output.close).toHaveBeenCalledOnce();
});

it('keeps capture available without browser audio support', () => {
  vi.stubGlobal('AudioContext', undefined);
  expect(startScanAudio()).toBeUndefined();
});
