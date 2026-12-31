import { createDemo, DEMO_TITLE } from './demo';
import type { CellNote, Deduction } from './branches';
import { ghostFrigateOptions, objectCells, type Cell, type Placement, type Puzzle } from './puzzle';

// SHA-256 of each case's solution signature, keyed by case title, so finished boards can be checked without storing the answer in plain text.
const ANSWER_KEYS: Record<string, string> = {
  '59. A Night at the Opera': '9ed3d398709dbf9288a0cf7338396311f79697422b074c250008b02ec1647df2',
  '60. Summer Hostel': '6f4093abad59541c8655599623ef4fc9d5b923b661d54b489bc2144667530ef5',
  '61. Beachside Condo': 'e0af83fb21a67ca70817f79338e6fb08c630ee0d74afb3601e506f691031b9a0',
  '62. The Hospital': '98a3820ad6a3bfa1a33df6c98b90bdf11fbdf6014b3b5d02fd3302cb5c4e90f3',
  '63. Home Sweet Home': '47478346114233010a8d0a4072f1c4c5a1e9b8671b3452bf050ac5fc0081abe5',
  '64. Security Clearance': 'a116f94cd394ef4736c1d4f258a4cb1c0ed340ad377ffd2a566c47c2a10b6ce4',
  '65. The Hotel': '53d3ab6833a6b9771f7de711e4dc59d3608f886bb6fb1e333c71eb7d06623413',
  "66. The Judge's Birthday": '2f2ab944ba4c8f8f81efa54c4064374a100b96d19d1e2dad46a237435b5cbdf4',
  '67. All-Day Conference': '020de95d8121a058ae7b442d548575437faae38d5cbeb33eab0001948db5f351',
  '68. The Sudoku Murder': 'c8a49da55ff35a67ee1087b3a41ffca30a41fd255ae3adf3cf0a34066fe9d651',
  '69. Bank Vault': '58d8f048ef6eab1f363c9a4cb44ba447e8134c041f7b2d50ee532d96801c89a9',
};

export function answerKeyFor(puzzle: Puzzle): string | undefined {
  if (puzzle.scanCopy) return undefined;
  if (puzzle.title === DEMO_TITLE && verificationData(puzzle) === verificationData({ ...createDemo(), id: puzzle.id })) {
    return 'dfe6e8961687035d0a654c95c6e065a6b55af9c536c63a40ffe217f2f354c361';
  }
  return ANSWER_KEYS[puzzle.title.trim()];
}

export type AcceptedCase = { puzzle: Puzzle; answerHash?: string };

// Clue checks are player annotations. Keep the printed text and all puzzle rules.
function verificationData({ caseChecks: _checks, suspects, ...puzzle }: Puzzle) {
  return JSON.stringify({ ...puzzle, suspects: suspects.map(({ clueCheck: _check, ...person }) => person) });
}

// An authoring run can be corrected after someone starts playing it. Only
// attach a check to the same parsed puzzle, without touching the local save.
export function verifiedHashFor(puzzle: Puzzle, accepted: AcceptedCase[]): string | undefined {
  const source = accepted.find((item) => item.puzzle.id === puzzle.id);
  if (source?.answerHash && verificationData(source.puzzle) === verificationData(puzzle)) return source.answerHash;
}

export function markedOutlaws(puzzle: Puzzle, marks: Deduction['outlawMarks']) {
  return puzzle.suspects.filter((person) => marks?.[person.id] === 'outlaw')
    .map((person) => person.name.trim().toLowerCase()).sort();
}

export function answerSignature(puzzle: Puzzle, placements: Placement[]): string {
  const nameById = new Map(puzzle.suspects.map((suspect) => [suspect.id, suspect.name.trim().toLowerCase()]));
  return placements.map((placement) => `${nameById.get(placement.suspectId) ?? placement.suspectId}@${placement.cell}`).sort().join('|');
}

export async function hashAnswer(signature: string): Promise<string> {
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(signature));
  return Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, '0')).join('');
}

export function openCellsRemaining(puzzle: Puzzle, placements: Placement[], notes: Record<string, CellNote>): number {
  const blocking = new Set<string>(puzzle.objects
    .filter((object) => !object.side && !puzzle.objectKinds.find((kind) => kind.id === object.kindId)?.canOccupy)
    .flatMap((object) => objectCells(puzzle, object)));
  const placed = new Set<string>(placements.map((placement) => placement.cell));
  return puzzle.playable.filter((key) => !blocking.has(key) && !placed.has(key) && notes[key]?.type !== 'empty' && notes[key]?.type !== 'blocked').length;
}

export async function checkAnswer(puzzle: Puzzle, placements: Placement[], verifiedHash?: string, marks?: Deduction['outlawMarks'], ghostAnchor?: Cell): Promise<boolean> {
  const key = verifiedHash ?? answerKeyFor(puzzle);
  if (!key || placements.length !== puzzle.suspects.length) return false;
  const roles = verifiedHash ? '|outlaws=' + markedOutlaws(puzzle, marks).join(',') : '';
  if (puzzle.rules.ghostFrigate && (!ghostAnchor || !ghostFrigateOptions(puzzle).has(ghostAnchor))) return false;
  const ship = puzzle.rules.ghostFrigate ? '|ghostFrigate=' + ghostAnchor : '';
  return await hashAnswer(answerSignature(puzzle, placements) + roles + ship) === key;
}
