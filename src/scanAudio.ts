// Open and resume audio during the click, before camera permissions or CV.
// A fresh context at capture time can be suspended or miss a short cue.
export function startScanAudio() {
  try {
    const audio = new AudioContext();
    void audio.resume().catch(() => { /* The visual prompts remain available. */ });
    let cleanup: number | undefined;
    return {
      audio,
      retain() {
        window.clearTimeout(cleanup);
      },
      release() {
        // Let the completion cue ring out past the switch to review. A
        // viewfinder remount (including a camera change) cancels this timer.
        window.clearTimeout(cleanup);
        cleanup = window.setTimeout(() => void audio.close().catch(() => {}), 1100);
      },
      play(finished: boolean) {
        try {
          const start = audio.currentTime + .045;
          const notes = finished ? [740, 988] : [660];
          notes.forEach((frequency, i) => {
            const at = start + .28 * i;
            const tone = audio.createOscillator();
            const level = audio.createGain();
            tone.frequency.value = frequency;
            level.gain.setValueAtTime(0, at);
            level.gain.linearRampToValueAtTime(.22, at + .012);
            level.gain.setValueAtTime(.22, at + .15);
            level.gain.exponentialRampToValueAtTime(.001, at + .48);
            tone.connect(level).connect(audio.destination);
            tone.start(at);
            tone.stop(at + .5);
          });
        } catch { /* Never lose a captured frame because audio failed. */ }
      },
    };
  } catch {
    return undefined;
  }
}

export type ScanAudio = ReturnType<typeof startScanAudio>;
