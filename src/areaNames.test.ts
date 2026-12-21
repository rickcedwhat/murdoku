import { describe, expect, it } from 'vitest';
import { areaChoices, areaLabel, isUnknownArea, nameArea } from './areaNames';
import { activeHypothesis, changeDeduction, createHypothesis, newBranchWorkspace, reconcileBranches, redoDeduction, sameDeductions, saveCheckpoint, undoDeduction } from './branches';
import { newSavedCase, parseCaseLibrary, serializeCaseLibrary } from './cases';
import { focusedCells } from './gridFocus';
import { newPuzzle, playAreas } from './puzzle';
import { verifiedHashFor } from './answerCheck';

function docks() {
  const puzzle = newPuzzle();
  puzzle.rooms = [
    { id: 'top', name: 'Unknown 1', cells: puzzle.playable.filter((cell) => cell.startsWith('0,')) },
    { id: 'bottom', name: 'Unknown 2', cells: puzzle.playable.filter((cell) => cell.startsWith('5,')) },
    { id: 'sea', name: 'Water', cells: puzzle.playable.filter((cell) => !/^[05],/.test(cell)) },
  ];
  puzzle.caseClues = ['Find out which is the North Pier and which is the West Pier.'];
  const areas = playAreas(puzzle);
  const unknowns = areas.filter(isUnknownArea);
  const choices = areaChoices(unknowns, puzzle.caseClues);
  return { puzzle, areas, unknowns, choices };
}

describe('player area names', () => {
  it('offers only the stated alternatives and lets the player choose from either end, swap or clear both', () => {
    const { areas, unknowns, choices } = docks();
    expect(choices).toEqual(['North Pier', 'West Pier']);
    expect(areaLabel(areas[0])).toBe('Unknown 1');
    const names = nameArea(undefined, unknowns, choices, 'bottom', 'North Pier');
    expect(names).toEqual({ top: 'West Pier', bottom: 'North Pier' });
    expect(focusedCells({ type: 'area', id: 'top' }, areas, names)).toEqual({
      label: 'West Pier', cells: new Set(areas[0].cells),
    });
    const swapped = nameArea(names, unknowns, choices, 'top', 'North Pier');
    expect(swapped).toEqual({ top: 'North Pier', bottom: 'West Pier' });
    expect(nameArea(swapped, unknowns, choices, 'bottom', '')).toBeUndefined();
    expect(nameArea(names, unknowns, choices, 'sea', 'North Pier')).toBe(names);
  });

  it('supports independent free text when a pair is not specified, without changing terrain or the answer key', () => {
    const { puzzle, areas, unknowns } = docks();
    const original = structuredClone(puzzle);
    const choices = areaChoices(unknowns, ['A pier is empty.']);
    expect(choices).toEqual([]);
    const names = nameArea(undefined, unknowns, choices, 'top', ' Water ');
    expect(areaLabel(areas[0], names)).toBe('Water');
    expect(areaLabel(areas[1], names)).toBe('Unknown 2');
    expect(focusedCells({ type: 'land' }, areas, names)?.cells.has('0,0')).toBe(true);
    expect(verifiedHashFor(puzzle, [{ puzzle: original, answerHash: 'verified' }])).toBe('verified');
  });

  it('keeps names in branch history, including changes and clears across a save and reload', () => {
    const { puzzle, unknowns, choices } = docks();
    const saved = newSavedCase(puzzle, 'play');
    const names = nameArea(undefined, unknowns, choices, 'top', choices[0]);
    let w = newBranchWorkspace({ placements: [{ suspectId: puzzle.suspects[0].id, cell: '0,0' }], notes: { '1,1': { type: 'occupied' } } });
    w = changeDeduction(w, (state) => ({ ...state, areaNames: names }));
    w = saveCheckpoint(w);
    w = createHypothesis(w);
    w = changeDeduction(w, (state) => ({ ...state, areaNames: nameArea(names, unknowns, choices, 'top', choices[1]) }));
    w = changeDeduction(w, (state) => ({ ...state, areaNames: undefined }));
    w = changeDeduction(w, (state) => ({ ...state, areaNames: names }));
    const [loaded] = parseCaseLibrary(serializeCaseLibrary([{ ...saved, branchWorkspace: w }]), null);
    const workspace = loaded.branchWorkspace;
    const cleared = undoDeduction(workspace);
    const swapped = undoDeduction(cleared);
    expect(activeHypothesis(workspace).present.areaNames).toEqual(names);
    expect(activeHypothesis(cleared).present.areaNames).toBeUndefined();
    expect(activeHypothesis(swapped).present.areaNames?.top).toBe('West Pier');
    expect(activeHypothesis(redoDeduction(swapped)).present.areaNames).toBeUndefined();
    expect(workspace.checkpoint?.state.areaNames).toEqual(names);
    expect(workspace.branches[0].present.areaNames).toEqual(names);
    expect(sameDeductions(workspace.branches[0].present, activeHypothesis(swapped).present)).toBe(false);
    expect(activeHypothesis(cleared).present.notes).toEqual({ '1,1': { type: 'occupied' } });
    expect(activeHypothesis(cleared).present.placements).toHaveLength(1);
    expect(loaded.puzzle.rooms[0].name).toBe('Unknown 1');
  });

  it('drops stale and malformed labels without losing other marks', () => {
    const { puzzle } = docks();
    const workspace = newBranchWorkspace({ placements: [], notes: { '0,0': { type: 'empty' } },
      areaNames: { top: 'Test', bottom: '  ', sea: 'Other', removed: 'Lost' } });
    puzzle.rooms[0].name = 'Known';
    expect(activeHypothesis(reconcileBranches(workspace, puzzle)).present).toEqual({
      placements: [], notes: { '0,0': { type: 'empty' } },
    });
  });
});
