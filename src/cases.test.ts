import { describe, expect, it } from 'vitest';
import { activeHypothesis, changeDeduction, newBranchWorkspace, undoDeduction } from './branches';
import { fillLineWithXs, importTargetsActiveCase, newSavedCase, parseCaseLibrary, removeConfirmedCandidate, serializeCaseLibrary, sortCases, upsertCase } from './cases';
import { cell, newPuzzle, placeObject } from './puzzle';

describe('case library', () => {
  it('sorts the display without changing the saved case order', () => {
    const older = { ...newSavedCase(newPuzzle()), puzzle: { ...newPuzzle(), title: '10. Later case' }, updatedAt: '2026-01-01T00:00:00.000Z' };
    const newer = { ...newSavedCase(newPuzzle()), puzzle: { ...newPuzzle(), title: '2. Earlier case' }, updatedAt: '2026-02-01T00:00:00.000Z' };
    const cases = [older, newer];
    expect(sortCases(cases, 'recent')).toEqual([newer, older]);
    expect(sortCases(cases, 'oldest')).toEqual([older, newer]);
    expect(sortCases(cases, 'title-asc')).toEqual([newer, older]);
    expect(sortCases(cases, 'title-desc')).toEqual([older, newer]);
    expect(cases).toEqual([older, newer]);
  });
  it('stores repeated undo states compactly and restores their exact sequence', () => {
    const saved = newSavedCase(newPuzzle());
    let workspace = saved.branchWorkspace;
    for (let index = 0; index < 70; index += 1) {
      workspace = changeDeduction(workspace, (state) => ({ ...state, notes: { ...state.notes, [cell(Math.floor((index % 36) / 6), index % 6)]: { type: 'empty' } } }));
    }
    saved.branchWorkspace = workspace;
    const plain = JSON.stringify({ version: 1, cases: [saved] });
    const compact = serializeCaseLibrary([saved]);
    expect(compact.length).toBeLessThan(plain.length * 0.4);
    const [restored] = parseCaseLibrary(compact, null);
    expect(restored.branchWorkspace.branches[0].undo).toEqual(workspace.branches[0].undo);
    expect(restored.branchWorkspace.branches[0].present).toEqual(workspace.branches[0].present);
    expect(activeHypothesis(undoDeduction(restored.branchWorkspace)).present).toEqual(workspace.branches[0].undo.at(-1));
  });

  it('restores removed notes and placement changes from compact undo history', () => {
    const saved = newSavedCase(newPuzzle());
    const person = saved.puzzle.suspects[0];
    let workspace = changeDeduction(saved.branchWorkspace, (state) => ({ ...state, notes: { [cell(0, 0)]: { type: 'empty' } } }));
    workspace = changeDeduction(workspace, (state) => ({ ...state, notes: {}, placements: [{ suspectId: person.id, cell: cell(1, 1) }] }));
    workspace = changeDeduction(workspace, (state) => ({ ...state, placements: [] }));
    saved.branchWorkspace = workspace;
    const [restored] = parseCaseLibrary(serializeCaseLibrary([saved]), null);
    expect(restored.branchWorkspace.branches[0].undo).toEqual(workspace.branches[0].undo);
  });
  it('does not replace an active case just because an import has the same title', () => {
    const active = newPuzzle();
    const imported = { ...newPuzzle(), title: active.title };
    expect(importTargetsActiveCase(imported, active.id)).toBe(false);
    expect(importTargetsActiveCase({ ...imported, id: active.id }, active.id)).toBe(true);
  });

  it('migrates a single browser save and retains it alongside a new case', () => {
    const puzzle = newPuzzle();
    puzzle.title = 'Old case';
    const legacy = JSON.stringify({ puzzle, placements: [{ suspectId: puzzle.suspects[0].id, cell: cell(1, 1) }], notes: { [cell(1, 2)]: { type: 'blocked' } } });
    const migrated = parseCaseLibrary(null, legacy);
    expect(migrated).toHaveLength(1);
    expect(migrated[0].puzzle.title).toBe('Old case');
    expect(activeHypothesis(migrated[0].branchWorkspace).present.placements[0].cell).toBe(cell(1, 1));
    expect(activeHypothesis(migrated[0].branchWorkspace).present.notes[cell(1, 2)]).toEqual({ type: 'empty' });
    const next = newSavedCase(newPuzzle());
    const library = upsertCase(migrated, next);
    expect(parseCaseLibrary(JSON.stringify({ version: 1, cases: library }), legacy).map((saved) => saved.puzzle.id))
      .toEqual([next.puzzle.id, puzzle.id]);
  });

  it('retains scratch notes when a case is saved and reopened', () => {
    const saved = { ...newSavedCase(newPuzzle()), scratchNotes: 'Maybe the study is empty.\nCheck the glasses clue.' };
    const [reopened] = parseCaseLibrary(JSON.stringify({ version: 1, cases: [saved] }), null);
    expect(reopened.scratchNotes).toBe(saved.scratchNotes);
  });

  it('fills only eligible cells in the chosen line and can undo the Xs', () => {
    let puzzle = newPuzzle();
    puzzle = placeObject(puzzle, 'table', cell(0, 2));
    let workspace = newBranchWorkspace();
    workspace = changeDeduction(workspace, (state) => ({ ...state, placements: [
      { suspectId: puzzle.suspects[0].id, cell: cell(0, 0) },
      { suspectId: puzzle.suspects[1].id, cell: cell(0, 3) },
    ], notes: { [cell(0, 1)]: { type: 'candidates', suspectIds: [puzzle.suspects[2].id] }, [cell(0, 5)]: { type: 'blocked' } } }));
    const before = activeHypothesis(workspace).present;
    workspace = fillLineWithXs(workspace, puzzle, cell(0, 0), 'row');
    const after = activeHypothesis(workspace).present;
    expect(after.notes[cell(0, 1)]).toEqual({ type: 'empty' });
    expect(after.notes[cell(0, 2)]).toBeUndefined();
    expect(after.notes[cell(0, 3)]).toBeUndefined();
    expect(after.notes[cell(0, 4)]).toEqual({ type: 'empty' });
    expect(after.notes[cell(0, 5)]).toEqual({ type: 'blocked' });
    expect(after.notes[cell(1, 0)]).toBeUndefined();
    expect(activeHypothesis(undoDeduction(workspace)).present).toEqual(before);
  });

  it('clears a confirmed person from other pencil cells in one undo step', () => {
    const puzzle = newPuzzle();
    const [person, other] = puzzle.suspects;
    let workspace = changeDeduction(newBranchWorkspace(), (state) => ({ ...state,
      placements: [{ suspectId: person.id, cell: cell(0, 0) }],
      notes: {
        [cell(0, 1)]: { type: 'candidates', suspectIds: [person.id, other.id] },
        [cell(0, 2)]: { type: 'candidates', suspectIds: [person.id] },
        [cell(0, 3)]: { type: 'empty' },
      },
    }));
    const before = activeHypothesis(workspace).present;
    workspace = removeConfirmedCandidate(workspace, person.id, cell(0, 0));
    expect(activeHypothesis(workspace).present.notes).toEqual({
      [cell(0, 1)]: { type: 'candidates', suspectIds: [other.id] },
      [cell(0, 3)]: { type: 'empty' },
    });
    expect(activeHypothesis(undoDeduction(workspace)).present).toEqual(before);
  });
});
