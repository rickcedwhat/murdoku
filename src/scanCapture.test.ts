import { describe, expect, it, vi } from 'vitest';
import {
  boardFeedback, cameraConstraints, captureWindow, initialPreviewRotation, preferredCamera, previewLayout,
  textWindow, widenCamera, type BoardScan,
} from './scanCapture';

function reading(delta = 0, quality = 5): BoardScan {
  return {
    rows: 4, cols: 5, issue: null, rotation: 0, quality,
    map: '', diagram: '', rooms: [], walls: [], uncertain: [], disagreements: [], bars: [],
    outlines: [.1, .6].map(y => [[.1 + delta, y], [.9, y], [.9, y + .3], [.1, y + .3]]),
  };
}

describe('automatic capture', () => {
  it('retains the last repeated yellow frame when the book moves away, then clears it on green', () => {
    const feedback = boardFeedback();
    const miss = { issue: 'Dim diagram', outlines: reading().outlines };
    const lost = { issue: 'Fit both panels' };
    const blob = new Blob(['board']);
    expect(feedback(lost, new Blob())).toBeUndefined();
    expect(feedback(miss, new Blob())).toBeUndefined();
    expect(feedback(miss, new Blob())).toBeUndefined();
    expect(feedback(miss, blob)?.blob).toBe(blob);
    const previous = feedback(lost, new Blob());
    expect(previous?.issue).toBe('Dim diagram');
    expect(previous?.blob).toBe(blob);
    expect(feedback(reading(), new Blob())).toBeUndefined();
    expect(feedback(lost, new Blob())).toBeUndefined();
  });

  it('keeps the sharpest frame and its own fit after three steady readings', () => {
    const observe = captureWindow();
    const best = { blob: new Blob(['winner']), scan: reading(.005, 9) };
    expect(observe(reading(), new Blob(), 0).captured).toBeUndefined();
    expect(observe(best.scan, best.blob, 400).captured).toBeUndefined();
    const result = observe(reading(.01, 8), new Blob(), 800);
    expect(result.captured?.blob).toBe(best.blob);
    expect(result.captured?.scan).toBe(best.scan);
  });

  it('discards the earlier winner after a bad frame or a delay', () => {
    const observe = captureWindow();
    observe(reading(0, 100), new Blob(), 0);
    expect(observe({ issue: 'glare' }, new Blob(), 400).count).toBe(0);
    expect(observe(reading(0, 99), new Blob(), 800).count).toBe(1);
    const fresh = new Blob();
    expect(observe(reading(), fresh, 3000).count).toBe(1);
    expect(observe(reading(), fresh, 3400).captured).toBeUndefined();
    expect(observe(reading(), fresh, 3800).captured?.blob).toBe(fresh);
  });

  it.each([
    reading(.024), { ...reading(), cols: 6 }, { ...reading(), rotation: 2 },
    { ...reading(), walls: [['H', 2, 2]] } as BoardScan,
  ])('restarts on slow drift or a changed grid, orientation or partition', (changed) => {
    const observe = captureWindow();
    observe(reading(), new Blob(), 0);
    observe(reading(.012), new Blob(), 350);
    expect(observe(changed, new Blob(), 700)).toEqual({ count: 1, captured: undefined });
  });
});

describe('Continuity Camera', () => {
  const cameras = [
    { deviceId: 'laptop', label: 'FaceTime HD Camera' },
    { deviceId: 'perspective', label: 'iPhone Desk View' },
    { deviceId: 'phone', label: 'My iPhone Camera' },
  ];

  it('prefers the iPhone camera once labels are visible, skipping Desk View', () => {
    expect(preferredCamera(cameras, '')).toBe('phone');
    expect(preferredCamera(cameras.slice(0, 2), '')).toBeUndefined();
    expect(preferredCamera([{deviceId: '', label: ''}], '')).toBeUndefined();
  });

  it('honors a manual preference while that camera is available', () => {
    expect(preferredCamera(cameras, 'laptop')).toBe('laptop');
    expect(preferredCamera(cameras, 'removed')).toBe('phone');
  });

  it('only defaults to a quarter turn for a landscape Continuity Camera feed', () => {
    expect(initialPreviewRotation(1920, 1440, true)).toBe(1);
    expect(initialPreviewRotation(1440, 1920, true)).toBe(0);
    expect(initialPreviewRotation(1920, 1440, false)).toBe(0);
  });

  it('fits the entire video and outline layer at every quarter turn', () => {
    for (const [width, height] of [[1920, 1440], [1080, 1920], [1920, 1080]]) {
      for (const turns of [0, 1, 2, 3]) {
        const { aspect, layer } = previewLayout(width, height, turns);
        const layerWidth = parseFloat(layer.width) * aspect;
        const layerHeight = parseFloat(layer.height);
        expect(layerWidth / layerHeight).toBeCloseTo(width / height);
        expect(turns % 2 ? layerHeight : layerWidth).toBeCloseTo(100 * aspect);
        expect(turns % 2 ? layerWidth : layerHeight).toBeCloseTo(100);
        expect(layer.transform).toContain(`rotate(${turns * 90}deg)`);
      }
    }
  });

  it('prefers uncropped frames without requiring resize or zoom support', () => {
    expect(cameraConstraints('phone')).toMatchObject({
      audio: false, video: { deviceId: { exact: 'phone' }, resizeMode: { ideal: 'none' } },
    });
    expect(cameraConstraints().video.facingMode).toEqual({ ideal: 'environment' });
  });

  it('uses the widest reported value and avoids reapplying it', async () => {
    let zoom = 1.5;
    const applyConstraints = vi.fn(async ({ advanced }) => { zoom = advanced[0].zoom; });
    const track = {
      getCapabilities: () => ({ zoom: { min: .5 } }),
      getSettings: () => ({ zoom }),
      applyConstraints,
    } as unknown as MediaStreamTrack;
    expect(await widenCamera(track)).toBe(true);
    expect(zoom).toBe(.5);
    expect(await widenCamera(track)).toBe(true);
    expect(applyConstraints).toHaveBeenCalledTimes(1);
  });

  it('falls back to manual framing for unavailable, ignored or denied zoom controls', async () => {
    const applyConstraints = vi.fn().mockResolvedValueOnce(undefined).mockRejectedValueOnce(new Error('Denied'));
    const track = {
      getCapabilities: () => ({ zoom: { min: 100 } }),
      getSettings: () => ({ zoom: 150 }),
      applyConstraints,
    };
    expect(await widenCamera({ ...track, getCapabilities: () => ({}) } as unknown as MediaStreamTrack)).toBe(false);
    expect(applyConstraints).not.toHaveBeenCalled();
    expect(await widenCamera(track as unknown as MediaStreamTrack)).toBe(false);
    expect(await widenCamera(track as unknown as MediaStreamTrack)).toBe(false);
  });
});

describe('hands-free people page', () => {
  const clear = { issue: null, quality: 50, sideways: true, signature: [0, 50, 120, 20] };

  it('keeps the sharpest of four stable frames despite small handheld motion', () => {
    const observe = textWindow();
    const best = new Blob(['sharp']);
    expect(observe(clear, new Blob(), 0).count).toBe(1);
    observe({ ...clear, quality: 78, signature: [3, 65, 110, 10] }, best, 330);
    expect(observe(clear, new Blob(), 660).captured).toBeUndefined();
    expect(observe(clear, new Blob(), 990).captured?.blob).toBe(best);
  });

  it('resets for the wrong page, motion, rotation and interruptions', () => {
    const observe = textWindow();
    observe(clear, new Blob(), 0);
    expect(observe({ issue: 'Still on the board' }, new Blob(), 300).count).toBe(0);
    expect(observe(clear, new Blob(), 600).count).toBe(1);
    expect(observe({ ...clear, signature: [120, 20, 0, 50] }, new Blob(), 900).count).toBe(1);
    expect(observe(clear, new Blob(), 1200).count).toBe(1);
    expect(observe({ ...clear, sideways: false }, new Blob(), 1500).count).toBe(1);
    expect(observe({ ...clear, sideways: false }, new Blob(), 3500).count).toBe(1);
  });
});
