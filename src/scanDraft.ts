import { DEFAULT_OBJECT_KINDS, newPuzzle, parsePuzzle, type Puzzle } from './puzzle';

export type ScanGeometry = { rows?: number | null; cols?: number | null; rooms?: string[][] };

// A manual copy has its own identity so a later agent reply cannot overwrite edits.
export function scanDraft(title: string, geometry?: ScanGeometry, identified?: unknown): Puzzle | null {
  try {
    if (identified) {
      const puzzle = parsePuzzle(identified);
      const missing = DEFAULT_OBJECT_KINDS.filter(kind => !puzzle.objectKinds.some(item => item.id === kind.id));
      return { ...puzzle, scanCopy: true, id: crypto.randomUUID(), objectKinds: [...puzzle.objectKinds, ...missing] };
    }
    if (!geometry?.rows || !geometry.cols || !geometry.rooms?.length) return null;
    const { rows, cols, rooms } = geometry;
    return parsePuzzle({
      ...newPuzzle(), scanCopy: true, title: title || 'Scanned case', rows, cols, diagramStyle: 'volume2',
      playable: rooms.flat(), suspects: [],
      rooms: rooms.map((cells, i) => ({ id: crypto.randomUUID(), name: 'Room ' + (i + 1), cells })),
    });
  } catch {
    return null;
  }
}
