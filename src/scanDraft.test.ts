import { answerKeyFor } from './answerCheck';
import { expect, it } from 'vitest';
import { newPuzzle, validatePuzzle } from './puzzle';
import { scanDraft } from './scanDraft';
import { newSavedCase, parseCaseLibrary, serializeCaseLibrary } from './cases';

it('keeps a stepped room and the playable outline when starting without AI', () => {
  const rooms = [['0,0', '0,1', '1,0'], ['1,1', '1,2', '2,2']];
  const draft = scanDraft('Test', { rows: 3, cols: 3, rooms })!;
  expect(draft.rooms.map(room => room.cells)).toEqual(rooms);
  expect(draft.playable).toEqual(rooms.flat());
  expect(draft.diagramStyle).toBe('volume2');
  expect(validatePuzzle(draft)).toContain('Add at least one person.');
  const [saved] = parseCaseLibrary(serializeCaseLibrary([newSavedCase(draft)]), null);
  expect(saved.puzzle).toEqual(draft);
  expect(saved.lastMode).toBe('edit');
});

it('keeps the identified puzzle independent from its editable copy', () => {
  const original = newPuzzle();
  original.suspects[0].clue = 'Beside a chair.';
  original.rules.outlawCount = 2;
  const draft = scanDraft('', undefined, original)!;
  expect(draft.id).not.toBe(original.id);
  expect(draft).toEqual({ ...original, scanCopy: true, id: draft.id });
  draft.rooms[0].name = 'Updated';
  expect(original.rooms[0].name).toBe('Main area');
});

it('rejects malformed drafts and missing geometry', () => {
  expect(scanDraft('', undefined, { title: 'Bad' })).toBeNull();
  expect(scanDraft('')).toBeNull();
});

it('keeps both kinds of editable copy independent of built-in answers after reload', () => {
  const source = { ...newPuzzle(), title: '59. A Night at the Opera' };
  expect(answerKeyFor(source)).toBeDefined();
  const geometry = { rows: source.rows, cols: source.cols, rooms: source.rooms.map(room => room.cells) };
  for (const identified of [source, undefined]) {
    const copy = scanDraft(source.title, geometry, identified)!;
    expect(copy.title).toBe(source.title);
    expect(answerKeyFor(copy)).toBeUndefined();
    copy.title = '60. Summer Hostel';
    const [saved] = parseCaseLibrary(serializeCaseLibrary([newSavedCase(copy)]), null);
    expect(answerKeyFor(saved.puzzle)).toBeUndefined();
  }
});
