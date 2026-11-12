import { describe, expect, it } from 'vitest';
import { activeHypothesis, applyHypothesisToMain, changeDeduction, continueFromPoint, createHypothesis, discardHypothesis, newBranchWorkspace, parseBranchWorkspace, reconcileBranches, redoDeduction, restoreCheckpoint, saveCheckpoint, switchHypothesis, undoDeduction } from './branches';
import { cell, newPuzzle, placeObject } from './puzzle';

describe('hypothesis branches', () => {
  const mark = (at: string, suspectId: string) => (state: ReturnType<typeof activeHypothesis>['present']) => ({ ...state, notes: { ...state.notes, [at]: { type: 'candidates' as const, suspectIds: [suspectId] } } });

  it('keeps outlaw judgments through undo, redo, checkpoints, branches, and save parsing', () => {
    const puzzle = newPuzzle();
    const personId = puzzle.suspects[0].id;
    let workspace = newBranchWorkspace();
    workspace = changeDeduction(workspace, (state) => ({ ...state, outlawMarks: { [personId]: 'outlaw' } }));
    workspace = undoDeduction(workspace);
    expect(activeHypothesis(workspace).present.outlawMarks?.[personId]).toBeUndefined();
    workspace = redoDeduction(workspace);
    expect(activeHypothesis(workspace).present.outlawMarks?.[personId]).toBe('outlaw');
    workspace = saveCheckpoint(workspace, [], 'Outlaw theory');
    const pointId = workspace.points?.at(-1)?.id;
    workspace = createHypothesis(workspace, [], pointId);
    expect(activeHypothesis(workspace).present.outlawMarks?.[personId]).toBe('outlaw');
    workspace = changeDeduction(workspace, (state) => ({ ...state, outlawMarks: { [personId]: 'cleared' } }));
    expect(parseBranchWorkspace(JSON.parse(JSON.stringify(workspace)), puzzle, { placements: [], notes: {} }).branches.map((branch) => branch.present.outlawMarks?.[personId])).toEqual(['outlaw', 'cleared']);
  });

  it('records named checkpoints and confirmed people as points that can be branched from', () => {
    const puzzle = newPuzzle();
    const personId = puzzle.suspects[0].id;
    let workspace = newBranchWorkspace();
    workspace = changeDeduction(workspace, mark(cell(0, 0), personId));
    workspace = saveCheckpoint(workspace, [], 'First theory');
    const checkpoint = workspace.points?.at(-1);
    expect(workspace.points?.map((point) => point.kind)).toEqual(['start', 'checkpoint']);
    workspace = changeDeduction(workspace, (state) => ({ ...state, placements: [{ suspectId: personId, cell: cell(0, 1) }] }));
    expect(workspace.points?.at(-1)).toMatchObject({ kind: 'confirmed', suspectId: personId, parentId: checkpoint?.id });
    workspace = createHypothesis(workspace, [], checkpoint?.id);
    expect(activeHypothesis(workspace).present.placements).toEqual([]);
    expect(workspace.points?.at(-1)).toMatchObject({ kind: 'branch', parentId: checkpoint?.id });
    expect(parseBranchWorkspace(JSON.parse(JSON.stringify(workspace)), puzzle, { placements: [], notes: {} }).points).toHaveLength(4);
  });

  it('drops an undone confirmation when a different confirmation replaces it', () => {
    const puzzle = newPuzzle();
    const personId = puzzle.suspects[0].id;
    let workspace = newBranchWorkspace();
    workspace = changeDeduction(workspace, (state) => ({ ...state, placements: [{ suspectId: personId, cell: cell(0, 0) }] }));
    workspace = undoDeduction(workspace);
    workspace = changeDeduction(workspace, (state) => ({ ...state, placements: [{ suspectId: personId, cell: cell(0, 1) }] }));
    expect(workspace.points?.filter((point) => point.kind === 'confirmed')).toHaveLength(1);
    const tip = workspace.points?.at(-1);
    workspace = createHypothesis(workspace, [], workspace.points?.[0].id);
    workspace = continueFromPoint(workspace, tip!.id);
    expect(workspace.activeId).toBe('main');
  });

  it('does not put a new confirmation under a cleared confirmation', () => {
    const puzzle = newPuzzle();
    const first = puzzle.suspects[0].id;
    const second = puzzle.suspects[1].id;
    let workspace = newBranchWorkspace();
    workspace = changeDeduction(workspace, (state) => ({ ...state, placements: [{ suspectId: first, cell: cell(0, 0) }] }));
    const clearedPointId = activeHypothesis(workspace).headPointId;
    workspace = changeDeduction(workspace, (state) => ({ ...state, placements: [] }));
    const cleared = workspace.points?.at(-1);
    expect(cleared).toMatchObject({ kind: 'checkpoint', name: 'Placement cleared', parentId: clearedPointId });
    workspace = changeDeduction(workspace, (state) => ({ ...state, placements: [{ suspectId: second, cell: cell(0, 1) }] }));
    expect(workspace.points?.at(-1)?.parentId).toBe(cleared?.id);
    expect(workspace.points?.at(-1)?.state.placements).toEqual([{ suspectId: second, cell: cell(0, 1) }]);
  });

  it('repairs older history where a confirmation followed a cleared placement', () => {
    const puzzle = newPuzzle();
    const first = puzzle.suspects[0].id;
    const second = puzzle.suspects[1].id;
    let workspace = newBranchWorkspace();
    workspace = changeDeduction(workspace, (state) => ({ ...state, placements: [{ suspectId: first, cell: cell(0, 0) }] }));
    const oldHead = activeHypothesis(workspace).headPointId;
    const next = { placements: [{ suspectId: second, cell: cell(0, 1) }], notes: {} };
    const newHead = crypto.randomUUID();
    workspace = { ...workspace, branches: workspace.branches.map((branch) => ({ ...branch, present: next, headPointId: newHead })), points: [...workspace.points!, { id: newHead, parentId: oldHead, branchId: 'main', kind: 'confirmed', suspectId: second, state: next }] };
    const restored = parseBranchWorkspace(JSON.parse(JSON.stringify(workspace)), puzzle, next);
    const bridge = restored.points?.find((point) => point.parentId === oldHead && point.kind === 'checkpoint');
    expect(bridge).toMatchObject({ name: 'Placement cleared', state: { placements: [] } });
    expect(restored.points?.find((point) => point.id === newHead)?.parentId).toBe(bridge?.id);
    expect(parseBranchWorkspace(JSON.parse(JSON.stringify(restored)), puzzle, next).points).toHaveLength(restored.points!.length);
  });

  it('branches from Start with an empty board even when Main has only uncheckpointed notes', () => {
    const puzzle = newPuzzle();
    let workspace = changeDeduction(newBranchWorkspace(), mark(cell(0, 0), puzzle.suspects[0].id));
    const start = workspace.points![0];
    expect(workspace.branches[0].headPointId).toBe(start.id);
    expect(start.state).toEqual({ placements: [], notes: {} });
    workspace = createHypothesis(workspace, [], start.id);
    expect(activeHypothesis(workspace).present).toEqual({ placements: [], notes: {} });
  });

  it('compacts repeated confirmations for one person when loading older history', () => {
    const puzzle = newPuzzle();
    const personId = puzzle.suspects[0].id;
    let workspace = newBranchWorkspace();
    workspace = changeDeduction(workspace, (state) => ({ ...state, placements: [{ suspectId: personId, cell: cell(0, 0) }] }));
    workspace = changeDeduction(workspace, (state) => ({ ...state, placements: [{ suspectId: personId, cell: cell(0, 1) }] }));
    const restored = parseBranchWorkspace(JSON.parse(JSON.stringify(workspace)), puzzle, { placements: [], notes: {} });
    expect(restored.points?.filter((point) => point.kind === 'confirmed')).toHaveLength(1);
    expect(restored.points?.at(-1)?.state.placements[0].cell).toBe(cell(0, 1));
  });

  it('keeps an undone confirmation as the branch head after reload', () => {
    const puzzle = newPuzzle();
    const personId = puzzle.suspects[0].id;
    let workspace = newBranchWorkspace();
    workspace = changeDeduction(workspace, (state) => ({ ...state, placements: [{ suspectId: personId, cell: cell(0, 0) }] }));
    const originalHead = activeHypothesis(workspace).headPointId;
    workspace = changeDeduction(workspace, (state) => ({ ...state, placements: [{ suspectId: personId, cell: cell(0, 1) }] }));
    workspace = undoDeduction(workspace);
    const restored = parseBranchWorkspace(JSON.parse(JSON.stringify(workspace)), puzzle, { placements: [], notes: {} });
    expect(activeHypothesis(restored).headPointId).toBe(originalHead);
    expect(restored.points?.find((point) => point.id === originalHead)?.state.placements[0].cell).toBe(cell(0, 0));
    expect(activeHypothesis(restored).present.placements[0].cell).toBe(cell(0, 0));
  });

  it('keeps a child branch connected when its parent branch is discarded', () => {
    const puzzle = newPuzzle();
    let workspace = createHypothesis(newBranchWorkspace());
    const parentBranchId = workspace.activeId;
    workspace = changeDeduction(workspace, (state) => ({ ...state, placements: [{ suspectId: puzzle.suspects[0].id, cell: cell(0, 0) }] }));
    const sharedPointId = activeHypothesis(workspace).headPointId;
    workspace = createHypothesis(workspace, [], sharedPointId);
    const childBranchId = workspace.activeId;
    const childForkId = activeHypothesis(workspace).headPointId;
    workspace = switchHypothesis(workspace, parentBranchId);
    workspace = changeDeduction(workspace, (state) => ({ ...state, placements: [...state.placements, { suspectId: puzzle.suspects[1].id, cell: cell(0, 1) }] }));
    const parentOnlyPointId = activeHypothesis(workspace).headPointId;
    workspace = discardHypothesis(workspace);
    expect(workspace.branches.some((branch) => branch.id === parentBranchId)).toBe(false);
    expect(workspace.branches.some((branch) => branch.id === childBranchId)).toBe(true);
    expect(workspace.points?.find((point) => point.id === childForkId)?.parentId).toBe(sharedPointId);
    expect(workspace.points?.some((point) => point.id === sharedPointId)).toBe(true);
    expect(workspace.points?.some((point) => point.id === parentOnlyPointId)).toBe(false);
  });

  it('does not recreate inherited confirmations when migrating a legacy fork', () => {
    const puzzle = newPuzzle();
    const inheritedId = puzzle.suspects[0].id;
    const addedId = puzzle.suspects[1].id;
    let workspace = newBranchWorkspace({ placements: [{ suspectId: inheritedId, cell: cell(0, 0) }], notes: {} });
    workspace = createHypothesis(workspace);
    workspace = changeDeduction(workspace, (state) => ({ ...state, placements: [...state.placements, { suspectId: addedId, cell: cell(0, 1) }] }));
    const legacy = { ...workspace, points: undefined, branches: workspace.branches.map(({ headPointId: _headPointId, ...branch }) => branch) };
    const restored = parseBranchWorkspace(JSON.parse(JSON.stringify(legacy)), puzzle, { placements: [], notes: {} });
    const confirmed = restored.points?.filter((point) => point.kind === 'confirmed');
    expect(confirmed?.map((point) => point.suspectId)).toEqual([inheritedId, addedId]);
    expect(restored.points?.find((point) => point.kind === 'branch')?.state.placements.map((item) => item.suspectId)).toEqual([inheritedId]);
  });

  it('starts sibling hypotheses from the saved checkpoint and keeps their notes separate', () => {
    const puzzle = newPuzzle();
    let workspace = newBranchWorkspace();
    workspace = changeDeduction(workspace, mark(cell(0, 0), puzzle.suspects[0].id));
    workspace = saveCheckpoint(workspace);
    const checkpointId = workspace.points?.find((point) => point.kind === 'checkpoint')?.id;
    workspace = createHypothesis(workspace, [], checkpointId);
    const firstId = workspace.activeId;
    workspace = changeDeduction(workspace, mark(cell(0, 1), puzzle.suspects[1].id));
    workspace = createHypothesis(workspace, [], checkpointId);
    expect(activeHypothesis(workspace).present.notes[cell(0, 1)]).toBeUndefined();
    workspace = changeDeduction(workspace, mark(cell(0, 2), puzzle.suspects[2].id));
    const secondId = workspace.activeId;
    workspace = switchHypothesis(workspace, firstId);
    expect(activeHypothesis(workspace).present.notes[cell(0, 1)]).toBeDefined();
    expect(activeHypothesis(workspace).present.notes[cell(0, 2)]).toBeUndefined();
    workspace = switchHypothesis(workspace, secondId);
    expect(activeHypothesis(workspace).present.notes[cell(0, 2)]).toBeDefined();
    workspace = restoreCheckpoint(workspace);
    expect(activeHypothesis(workspace).present.notes[cell(0, 2)]).toBeUndefined();
  });

  it('keeps checked people with the checkpoint across reloads and removes deleted people', () => {
    const puzzle = newPuzzle();
    const firstId = puzzle.suspects[0].id;
    const secondId = puzzle.suspects[1].id;
    let workspace = changeDeduction(newBranchWorkspace(), mark(cell(0, 0), firstId));
    workspace = saveCheckpoint(workspace, [firstId, secondId]);
    expect(workspace.checkpoint?.state.notes[cell(0, 0)]).toBeDefined();
    expect(workspace.checkpoint?.consideredSuspectIds).toEqual([firstId, secondId]);
    workspace = parseBranchWorkspace(JSON.parse(JSON.stringify(workspace)), puzzle, { placements: [], notes: {} });
    expect(workspace.checkpoint?.consideredSuspectIds).toEqual([firstId, secondId]);
    puzzle.suspects = puzzle.suspects.filter((person) => person.id !== secondId);
    expect(reconcileBranches(workspace, puzzle).checkpoint?.consideredSuspectIds).toEqual([firstId]);
  });

  it('undoes and redoes within a branch, then discards it without changing Main', () => {
    const puzzle = newPuzzle();
    let workspace = newBranchWorkspace({ placements: [{ suspectId: puzzle.suspects[0].id, cell: cell(0, 0) }], notes: {} });
    workspace = saveCheckpoint(workspace);
    workspace = createHypothesis(workspace);
    workspace = changeDeduction(workspace, (state) => ({ ...state, placements: [{ suspectId: puzzle.suspects[0].id, cell: cell(1, 1) }] }));
    workspace = undoDeduction(workspace);
    expect(activeHypothesis(workspace).present.placements[0].cell).toBe(cell(0, 0));
    workspace = redoDeduction(workspace);
    expect(activeHypothesis(workspace).present.placements[0].cell).toBe(cell(1, 1));
    workspace = discardHypothesis(workspace);
    expect(workspace.activeId).toBe('main');
    expect(activeHypothesis(workspace).present.placements[0].cell).toBe(cell(0, 0));
  });

  it('applies a hypothesis to Main as one undoable step and restores saved branches after reload', () => {
    const puzzle = newPuzzle();
    let workspace = createHypothesis(newBranchWorkspace());
    workspace = changeDeduction(workspace, (state) => ({ ...state, placements: [{ suspectId: puzzle.suspects[0].id, cell: cell(2, 2) }] }));
    workspace = applyHypothesisToMain(workspace);
    expect(workspace.activeId).toBe('main');
    expect(activeHypothesis(workspace).present.placements[0].cell).toBe(cell(2, 2));
    workspace = undoDeduction(workspace);
    expect(activeHypothesis(workspace).present.placements).toEqual([]);
    workspace = redoDeduction(workspace);
    expect(activeHypothesis(workspace).present.placements[0].cell).toBe(cell(2, 2));
    expect(parseBranchWorkspace(JSON.parse(JSON.stringify(workspace)), puzzle, { placements: [], notes: {} }).branches).toHaveLength(2);
    puzzle.playable = puzzle.playable.filter((key) => key !== cell(2, 2));
    expect(reconcileBranches(workspace, puzzle).branches[0].present.placements).toEqual([]);
  });

  it('clears redo after a different move and migrates the prior browser save', () => {
    const puzzle = newPuzzle();
    let workspace = newBranchWorkspace();
    workspace = changeDeduction(workspace, mark(cell(0, 0), puzzle.suspects[0].id));
    workspace = undoDeduction(workspace);
    workspace = changeDeduction(workspace, mark(cell(0, 1), puzzle.suspects[1].id));
    expect(activeHypothesis(workspace).redo).toEqual([]);
    expect(redoDeduction(workspace)).toBe(workspace);
    const legacy = { placements: [{ suspectId: puzzle.suspects[0].id, cell: cell(1, 1) }], notes: { [cell(1, 2)]: { type: 'empty' as const } } };
    const restored = parseBranchWorkspace(undefined, puzzle, legacy);
    expect(activeHypothesis(restored).present).toEqual(legacy);
  });

  it('removes placements hidden by new furniture from every hypothesis and its history', () => {
    let puzzle = newPuzzle();
    const blockedCell = cell(0, 0);
    let workspace = newBranchWorkspace({ placements: [{ suspectId: puzzle.suspects[0].id, cell: blockedCell }], notes: {} });
    workspace = saveCheckpoint(workspace);
    workspace = createHypothesis(workspace);
    workspace = changeDeduction(workspace, mark(cell(1, 1), puzzle.suspects[1].id));
    workspace = undoDeduction(workspace);
    puzzle = placeObject(puzzle, 'table', blockedCell);
    workspace = reconcileBranches(workspace, puzzle);
    for (const branch of workspace.branches) {
      for (const state of [branch.present, ...branch.undo, ...branch.redo]) {
        expect(state.placements.some((item) => item.cell === blockedCell)).toBe(false);
      }
    }
    expect(workspace.checkpoint?.state.placements.some((item) => item.cell === blockedCell)).toBe(false);
    expect(activeHypothesis(redoDeduction(workspace)).present.placements.some((item) => item.cell === blockedCell)).toBe(false);
  });
});
