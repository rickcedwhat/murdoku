import { describe, expect, it } from 'vitest';
import { answerKeyFor, answerSignature, checkAnswer, hashAnswer, openCellsRemaining, verifiedHashFor } from './answerCheck';
import { newPuzzle, parsePuzzle, type Placement } from './puzzle';

describe('answer check', () => {
  it('checks a scanned case against the Python solver, including the outlaw selection', async () => {
    const puzzle = parsePuzzle({ ...newPuzzle(), title: 'Small town', suspects: ['Abe', 'Bo', 'Vee'].map(
      (name) => ({ id: name.toLowerCase(), name, clue: '', isVictim: name === 'Vee' }),
    ), rules: { outlawCount: 1 } });
    const placements: Placement[] = [
      { suspectId: 'vee', cell: '2,1' }, { suspectId: 'abe', cell: '0,0' }, { suspectId: 'bo', cell: '1,2' },
    ];
    const answerHash = 'e01a2a43d1aaee043c78a24fea73f2f7cebc4b6fe13ceb2dfafe577ad7fc4321';
    const library = [{ puzzle, answerHash }];
    expect(verifiedHashFor(parsePuzzle(puzzle), library)).toBe(answerHash);
    expect(verifiedHashFor({ ...puzzle, caseClues: ['A changed clue'] }, library)).toBeUndefined();
    expect(verifiedHashFor({ ...puzzle, id: 'copy' }, library)).toBeUndefined();
    expect(await checkAnswer(puzzle, placements, answerHash, { abe: 'outlaw' })).toBe(true);
    expect(await checkAnswer(puzzle, placements, answerHash, { bo: 'outlaw' })).toBe(false);
    expect(await checkAnswer(puzzle, placements, answerHash)).toBe(false);
    expect(await checkAnswer(puzzle, placements.slice(0, 2), answerHash, { abe: 'outlaw' })).toBe(false);
  });

  it('preserves scan verification across draft, confirmed and cleared clue checks', () => {
    const original = newPuzzle();
    original.suspects[0].clue = 'She was alone.';
    original.caseClues = ['No empty rows.'];
    const puzzle = parsePuzzle(original);
    const library = [{ puzzle, answerHash: 'verified' }];
    const edited = parsePuzzle(puzzle);
    for (const confirmed of [false, true]) {
      edited.suspects[0].clueCheck = { source: original.suspects[0].clue, kind: 'alone', confirmed };
      edited.caseChecks = [{ source: original.caseClues[0], kind: 'emptyRows', value: 0, confirmed }];
      expect(verifiedHashFor(parsePuzzle(edited), library)).toBe('verified');
    }
    delete edited.suspects[0].clueCheck;
    edited.caseChecks = [null];
    expect(verifiedHashFor(edited, library)).toBe('verified');
    expect(verifiedHashFor(puzzle, [{ puzzle: edited, answerHash: 'verified' }])).toBe('verified');
  });

  it('still rejects changes to printed clues, map cells and rules on an annotated scan', () => {
    const puzzle = parsePuzzle(newPuzzle());
    const library = [{ puzzle, answerHash: 'verified' }];
    const edited = { ...puzzle, caseChecks: [null] };
    expect(verifiedHashFor({ ...edited, suspects: edited.suspects.map(s => ({ ...s, clue: 'Changed' })) }, library)).toBeUndefined();
    expect(verifiedHashFor({ ...edited, playable: edited.playable.slice(1) }, library)).toBeUndefined();
    expect(verifiedHashFor({ ...edited, rules: { ...edited.rules, emptyRows: 1 } }, library)).toBeUndefined();
  });

  it('looks up the built-in answer keys by exact title with optional surrounding whitespace', () => {
    const puzzle = newPuzzle();
    const titles = [
      '59. A Night at the Opera', '60. Summer Hostel', '61. Beachside Condo',
      '62. The Hospital', '63. Home Sweet Home', '64. Security Clearance',
      '65. The Hotel', "66. The Judge's Birthday", '67. All-Day Conference',
      '68. The Sudoku Murder', '69. Bank Vault',
    ];
    for (const title of titles) {
      expect(answerKeyFor({ ...puzzle, title: ` ${title} ` })).toMatch(/^[0-9a-f]{64}$/);
    }
    expect(answerKeyFor(puzzle)).toBeUndefined();
  });

  it('counts open cells until every non-furniture cell has a person or an X', () => {
    const puzzle = newPuzzle();
    puzzle.objects.push(
      { id: 'a', kindId: 'table', cell: '0,0' },
      { id: 'b', kindId: 'plant', cell: '1,0' },
      { id: 'c', kindId: 'chair', cell: '2,0' },
    );
    const placements: Placement[] = [{ suspectId: puzzle.suspects[0].id, cell: '2,2' }];
    expect(openCellsRemaining(puzzle, placements, {})).toBe(puzzle.playable.length - 3);
    const notes = Object.fromEntries(puzzle.playable.map((key) => [key, { type: 'empty' as const }]));
    expect(openCellsRemaining(puzzle, placements, notes)).toBe(0);
  });

  it('rejects incomplete or incorrect boards', async () => {
    const puzzle = newPuzzle();
    const guess = puzzle.suspects.map((suspect, index) => ({ suspectId: suspect.id, cell: `${index},${index}` as const }));
    const key = await hashAnswer(answerSignature(puzzle, guess) + '|outlaws=');
    expect(await checkAnswer(puzzle, guess, key)).toBe(true);
    expect(await checkAnswer(puzzle, guess.slice(0, 3), key)).toBe(false);
    const wrong: Placement[] = [...guess];
    wrong[0] = { ...guess[0], cell: '0,1' };
    expect(await checkAnswer(puzzle, wrong, key)).toBe(false);
  });

  it('builds the same signature regardless of placement order', async () => {
    const puzzle = newPuzzle();
    const placements: Placement[] = [{ suspectId: puzzle.suspects[0].id, cell: '1,1' }, { suspectId: puzzle.suspects[1].id, cell: '2,2' }];
    expect(await hashAnswer(answerSignature(puzzle, placements))).toBe(await hashAnswer(answerSignature(puzzle, [...placements].reverse())));
  });
});
