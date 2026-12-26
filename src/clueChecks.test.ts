import { expect, it } from 'vitest';
import { editCaseClues } from './clueChecks';
import { newSavedCase, parseCaseLibrary, serializeCaseLibrary } from './cases';
import { cell, newPuzzle, parsePuzzle, validatePlacements, validatePuzzle } from './puzzle';

it('retains the printed clue and suspect through a save without enforcing drafts', () => {
  const puzzle = newPuzzle();
  const person = puzzle.suspects[0];
  person.clue = '  In the second row. ';
  person.clueCheck = { source: person.clue.trim(), kind: 'row', value: 2, confirmed: false };
  const placements = [{ suspectId: person.id, cell: cell(0, 1) }];
  const [saved] = parseCaseLibrary(serializeCaseLibrary([newSavedCase(puzzle)]), null);
  expect(saved.puzzle.suspects[0]).toEqual(person);
  expect(validatePlacements(saved.puzzle, placements)).toEqual([]);
  person.clueCheck.confirmed = true;
  expect(validatePlacements(puzzle, placements)).toEqual(['Person 1 must be in row 2.']);
  expect(validatePlacements(puzzle, [{ suspectId: person.id, cell: cell(1, 0) }])).toEqual([]);
  person.clue = 'In the first row.';
  expect(validatePlacements(puzzle, placements)).toEqual([]);
});

it('numbers columns from one and reports a confirmed check outside a resized board', () => {
  const puzzle = newPuzzle();
  const person = puzzle.suspects[0];
  person.clue = 'Last column';
  person.clueCheck = { source: person.clue, kind: 'column', value: 6, confirmed: true };
  expect(validatePlacements(puzzle, [{ suspectId: person.id, cell: cell(0, 5) }])).toEqual([]);
  person.clueCheck.value++;
  expect(validatePuzzle(puzzle)).toContain('Person 1 has a confirmed column outside the grid.');
});

it('checks alone against actual play areas including ship decks', () => {
  const puzzle = newPuzzle();
  puzzle.ships = [{ id: 'ship', type: 'frigate', cells: ['0,0','0,1','0,2','1,0','1,1','1,2'], orientation: 'horizontal' }];
  const [a,b] = puzzle.suspects;
  a.clue = 'Alone';
  a.clueCheck = { source: a.clue, kind: 'alone', confirmed: true };
  const first = { suspectId: a.id, cell: cell(0, 0) };
  expect(validatePlacements(puzzle, [first])).toEqual([]);
  expect(validatePlacements(puzzle, [first, { suspectId: b.id, cell: cell(1, 3) }])).toEqual([]);
  expect(validatePlacements(puzzle, [first, { suspectId: b.id, cell: cell(1, 1) }])[0]).toContain('must be alone');
});

it.each(['emptyRows', 'emptyCols', 'emptyRooms'] as const)('checks %s only after confirmation and completion', kind => {
  const puzzle = newPuzzle();
  const placements = puzzle.suspects.map((s,i) => ({ suspectId: s.id, cell: cell(i,i) }));
  puzzle.caseClues = ['Exactly one empty.'];
  const check = { kind, value: 1, confirmed: false, source: puzzle.caseClues[0] };
  puzzle.caseChecks = [check];
  expect(validatePlacements(puzzle, placements)).toEqual([]);
  check.confirmed = true;
  expect(validatePlacements(puzzle, placements.slice(1))).toEqual([]);
  expect(validatePlacements(parsePuzzle(puzzle), placements)).toHaveLength(1);
  puzzle.rules[kind] = 0;
  expect(validatePuzzle(puzzle).some(problem => problem.includes('conflicts'))).toBe(true);
  check.value = 0;
  expect(validatePlacements(puzzle, placements)).toEqual([]);
});

it('moves unique checks with the line, dropping edited and ambiguous matches', () => {
  const puzzle = newPuzzle();
  puzzle.caseClues = ['A','B'];
  const check = { source: 'B', kind: 'emptyRooms' as const, value: 1, confirmed: true };
  puzzle.caseChecks = [null, check];
  expect(editCaseClues(puzzle, 'B\nA').caseChecks).toEqual([check, null]);
  expect(editCaseClues(puzzle, 'A\nC').caseChecks).toEqual([null, null]);
  expect(editCaseClues(puzzle, 'B\nB').caseChecks).toEqual([null, null]);
  expect(editCaseClues(puzzle, 'B\nB\nA').caseChecks).toEqual([null, null, null]);
});

it('keeps unsupported interpretations readable as text', () => {
  const puzzle = newPuzzle();
  const loaded = parsePuzzle({ ...puzzle, caseClues: ['A rare rule'], caseChecks: [{kind:'future'}],
    suspects: [{ ...puzzle.suspects[0], clue: 'Near a lighthouse', clueCheck: { kind:'future' } }] });
  expect(loaded.caseClues).toEqual(['A rare rule']);
  expect(loaded.suspects[0].clue).toBe('Near a lighthouse');
  expect(loaded.suspects[0].clueCheck).toBeUndefined();
  expect(loaded.caseChecks).toEqual([null]);
});
