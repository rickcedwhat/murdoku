import { newPuzzle, parsePuzzle } from './puzzle';

export const DEMO_ID = 'demo-lantern-night';

export const DEMO_TITLE = 'Lantern Night';

export function createDemo() {
  return parsePuzzle({
    ...newPuzzle(),
    id: DEMO_ID,
    title: DEMO_TITLE,
    diagramStyle: 'volume2',
    rows: 4,
    cols: 4,
    playable: Array.from({ length: 16 }, (_, i) => `${Math.floor(i / 4)},${i % 4}`),
    rooms: [
      { id: 'studio', name: 'Studio', cells: ['0,0', '0,1', '1,0', '1,1'] },
      { id: 'loft', name: 'Loft', cells: ['0,2', '0,3', '1,2', '1,3'] },
      { id: 'gallery', name: 'Gallery', cells: ['2,0', '2,1', '2,2', '2,3', '3,0', '3,1', '3,2', '3,3'] },
    ],
    objects: [
      { id: 'seat', kindId: 'chair', cell: '0,1' },
      { id: 'fern', kindId: 'plant', cell: '0,3' },
      { id: 'stand', kindId: 'table', cell: '2,2' },
    ],
    suspects: [
      { id: 'ada', name: 'Ada', clue: 'I was sitting in the chair.', isVictim: false },
      { id: 'bo', name: 'Bo', clue: 'I was beside the plant.', isVictim: false },
      { id: 'cleo', name: 'Cleo', clue: 'I was in the third row.', isVictim: false },
      { id: 'val', name: 'Val', clue: 'Only the murderer shared my room.', isVictim: true },
    ],
    caseClues: ['Each row and column held exactly one person.'],
  });
}
