export type Edge = ['H' | 'V', number, number];
export type Outline = [number, number][];

export interface BoardScan {
  issue: null;
  rows: number;
  cols: number;
  quality: number;
  rotation: number;
  outlines: Outline[];
  diagram: string;
  map: string;
  rooms: string[][];
  walls: Edge[];
  bars: Edge[];
  uncertain: { edge: Edge; reason: string }[];
  disagreements: Edge[];
}
export type Reading = BoardScan | { issue: string; outlines?: Outline[]; rotation?: number };
export type BoardFrame = { blob: Blob; scan: BoardScan };

type Camera = Pick<MediaDeviceInfo, 'deviceId' | 'label'>;

export function isPhoneCamera(label: string) {
  return /iphone|continuity camera/i.test(label) && !/desk view/i.test(label);
}

// Labels can be empty until the first permission grant. Desk View is a
// separately transformed feed that can obscure the borders of a book.
export function preferredCamera(devices: Camera[], selected: string) {
  const explicit = devices.find(d => selected && d.deviceId === selected);
  const phone = devices.find(d => isPhoneCamera(d.label));
  return (explicit ?? phone)?.deviceId;
}

// Prefer a native camera mode. The browser can otherwise satisfy the ideal
// dimensions by cropping a wider frame before the video element receives it.
export function cameraConstraints(id?: string) {
  const video: MediaTrackConstraints & { resizeMode: ConstrainDOMString } = {
    width: { ideal: 2560 }, height: { ideal: 1920 }, resizeMode: { ideal: 'none' },
    ...(id ? { deviceId: { exact: id } } : { facingMode: { ideal: 'environment' } }),
  };
  return { video, audio: false };
}

// Some cameras use device units rather than lens multipliers. Only trust
// the range reported by the current track and verify that a change took.
export async function widenCamera(track: MediaStreamTrack) {
  try {
    const caps: MediaTrackCapabilities & { zoom?: MediaSettingsRange } = track.getCapabilities();
    const min = caps.zoom?.min;
    const current = track.getSettings().zoom;
    if (min == null || !Number.isFinite(min) || current == null || !Number.isFinite(current)) return false;
    if (current > min) {
      const zoom: MediaTrackConstraintSet & { zoom: number } = { zoom: min };
      await track.applyConstraints({ advanced: [zoom] });
    }
    return track.getSettings().zoom === min;
  } catch {
    // Zoom can be controlled by macOS alone or unavailable without PTZ access.
    return false;
  }
}

// Continuity Camera delivers landscape pixels even with the phone upright.
export function initialPreviewRotation(width: number, height: number, continuity: boolean) {
  return continuity && width > height ? 1 : 0;
}

// The video and CV polygons share the same unrotated coordinate system.
// Size their common layer before rotating it to fit the displayed rectangle.
export function previewLayout(width: number, height: number, turns: number) {
  const ratio = width && height ? width / height : 4 / 3;
  const sideways = turns % 2 === 1;
  return {
    aspect: sideways ? 1 / ratio : ratio,
    layer: {
      width: sideways ? `${ratio * 100}%` : '100%',
      height: sideways ? `${100 / ratio}%` : '100%',
      transform: `translate(-50%, -50%) rotate(${90 * turns}deg)`,
    },
  };
}

function aligned(a: BoardScan, b: BoardScan) {
  return a.rows === b.rows && a.cols === b.cols && a.rotation === b.rotation
    && a.rooms.length === b.rooms.length && a.walls.length === b.walls.length
    && a.walls.every((edge, i) => edge.join() === b.walls[i].join())
    && a.outlines.every((panel, i) => panel.every(([x, y], j) => {
      const [u, v] = b.outlines[i][j];
      return Math.hypot(x - u, y - v) <= .018;
    }));
}

type TextScan = { issue: null; sideways: boolean; quality: number; signature: number[] };
export type TextReading = TextScan | { issue: string };

// Compare every candidate with the first to catch slow drift. Frame bytes and
// their geometry travel together, even if the sharpest frame was the first.
function steadyFrames<T extends { issue: null; quality: number }>(
  required: number, matches: (a: T, b: T) => boolean,
) {
  let first: T | undefined;
  let best: { blob: Blob; scan: T } | undefined;
  let count = 0;
  let previous = 0;
  return (scan: T | { issue: string }, blob: Blob, at: number) => {
    if (scan.issue !== null || !first || at - previous > 1500 || !matches(first, scan)) {
      count = 0;
      best = undefined;
      first = undefined;
    }
    previous = at;
    if (scan.issue === null) {
      first ??= scan;
      if (!best || scan.quality > best.scan.quality) best = { blob, scan };
      count += 1;
    }
    return { count, captured: count >= required ? best : undefined };
  };
}

export const boardFrames = 3;
export const textFrames = 4;
export const captureWindow = () => steadyFrames(boardFrames, aligned);

// Keep one diagnostic frame in memory while the board camera is open. A
// user holding the phone and book can put them down before reading the hint.
export function boardFeedback() {
  let misses = 0;
  let last: { issue: string; blob: Blob } | undefined;
  return (reading: Reading, blob: Blob) => {
    if (reading.issue === null) {
      misses = 0;
      last = undefined;
    } else if (reading.outlines?.length === 2 && ++misses >= boardFrames) {
      last = { issue: reading.issue, blob };
    }
    return last;
  };
}

export const textWindow = () => steadyFrames<TextScan>(textFrames, (a, b) => {
  if (a.sideways !== b.sideways || a.signature.length !== b.signature.length) return false;
  // Compare the positions of the printed letters, ignoring blank margins.
  let difference = 0, total = 0;
  for (let i = 0; i < a.signature.length; i++) {
    difference += Math.abs(a.signature[i] - b.signature[i]);
    total += a.signature[i] + b.signature[i];
  }
  return difference < .30 * total;
});
