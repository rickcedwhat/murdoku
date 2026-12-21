import { describe, expect, it } from 'vitest';
import { activeHypothesis, createHypothesis, encodeBranchWorkspace, newBranchWorkspace, parseBranchWorkspace, redoDeduction, undoDeduction } from './branches';
import { countLetterCells, focusedCells, lineSelected, pencilSelection, pencilTargets, selectLine, summarizeFocus } from './gridFocus';
import { cell, isWallEdge, newPuzzle, parsePuzzle, playAreas, validatePlacements, validatePuzzle } from './puzzle';

function harbor() {
  const puzzle = newPuzzle();
  puzzle.rooms = [
    { id: 'beach', name: 'Beach', cells: puzzle.playable.filter((k) => k.endsWith(',0')) },
    { id: 'west', name: 'Water', cells: puzzle.playable.filter((k) => /,[12]$/.test(k)) },
    { id: 'east', name: 'Water', cells: puzzle.playable.filter((k) => /,[345]$/.test(k)) },
  ];
  puzzle.ships = [
    { id: 'a', type: 'sloop', name: 'Sloop A', orientation: 'vertical', cells: ['1,1', '2,1'] },
    { id: 'b', type: 'sloop', name: 'Sloop B', orientation: 'horizontal', cells: ['1,2', '1,3'] },
  ];
  return parsePuzzle(puzzle);
}

describe('playing areas', () => {
  it('separates decks without changing stored terrain, including adjacent ships', () => {
    const puzzle = harbor();
    const areas = playAreas(puzzle);
    expect(areas.map((area) => area.name)).toEqual(['Beach', 'Water', 'Sloop A', 'Sloop B']);
    expect(areas[1].cells).toHaveLength(26);
    expect(areas[1].cells).not.toContain('1,1');
    expect(puzzle.rooms[1].cells).toContain('1,1');
    expect(areas.flatMap((area) => area.cells).sort()).toEqual([...puzzle.playable].sort());
    expect(isWallEdge(puzzle, '1,1', 'E')).toBe(true);
    expect(isWallEdge(puzzle, '1,1', 'S')).toBe(false);
    expect(isWallEdge(puzzle, '0,2', 'E')).toBe(false);
    expect(focusedCells({ type: 'sea' }, areas)?.cells.size).toBe(30);
    expect(focusedCells({ type: 'land' }, areas)?.cells.size).toBe(6);
    expect(focusedCells({ type: 'area', id: areas[2].id }, areas)?.cells).toEqual(new Set(['1,1', '2,1']));
  });

  it('counts empty decks and open Water independently and rejects overlapping ships', () => {
    const puzzle = harbor();
    puzzle.suspects = puzzle.suspects.slice(0, 2);
    puzzle.rules.emptyRooms = 2;
    expect(validatePlacements(puzzle, [
      { suspectId: puzzle.suspects[0].id, cell: '1,1' },
      { suspectId: puzzle.suspects[1].id, cell: '2,3' },
    ])).toEqual([]);
    puzzle.ships[1].cells = ['1,1', '1,2'];
    expect(validatePuzzle(puzzle)).toContain('Ships cannot overlap.');
  });

  it('does not merge existing terrain areas on other maps', () => {
    const puzzle = harbor();
    puzzle.ships = [];
    expect(playAreas(puzzle)).toBe(puzzle.rooms);
  });
});

describe('cells per letter', () => {
  it('counts marked cells by person across the whole grid, including circles, Only and confirmed marks', () => {
    const counts = countLetterCells({
      notes: {
        '0,0': { type: 'candidates', suspectIds: ['cat', 'cara', 'cat'] },
        '1,0': { type: 'candidates', suspectIds: ['cat'], only: true },
        '2,3': { type: 'candidates', suspectIds: ['cat', 'vic'], occupied: true },
        '3,0': { type: 'occupied' }, '4,0': { type: 'empty' }, '5,0': { type: 'blocked' },
      },
      placements: [{ cell: '5,5', suspectId: 'vic' }],
    });
    expect(Object.fromEntries(counts)).toEqual({ cat: 3, cara: 1, vic: 2 });
  });

  it('follows the visible branch and undo without counting marks from other branches', () => {
    const puzzle = harbor();
    const id = puzzle.suspects[0].id;
    const main = pencilSelection(newBranchWorkspace(), puzzle, new Set(['0,0']), id);
    const fork = pencilSelection(createHypothesis(main), puzzle, new Set(['1,1', '1,2']), id);
    expect(countLetterCells(activeHypothesis(fork).present).get(id)).toBe(3);
    expect(countLetterCells(activeHypothesis(main).present).get(id)).toBe(1);
    expect(countLetterCells(activeHypothesis(undoDeduction(fork)).present).get(id)).toBe(1);
  });
});

describe('penciling a selection', () => {
  it('adds to eligible cells in one step, preserving circles, existing guesses and protected marks', () => {
    const p = newPuzzle();
    const [a, b, c] = p.suspects.map((s) => s.id);
    p.objects = [
      { id: 'table', cell: '0,0', kindId: 'table', bedDirection: 'E' },
      { id: 'chair', cell: '1,1', kindId: 'chair' },
      { id: 'window', cell: '1,0', kindId: 'window', side: 'W' },
    ];
    const before = newBranchWorkspace({
      placements: [{ cell: '0,2', suspectId: c }],
      notes: {
        '0,3': { type: 'empty' }, '0,4': { type: 'blocked' },
        '0,5': { type: 'candidates', only: true, suspectIds: [b] },
        '1,0': { type: 'candidates', suspectIds: [b] },
        '1,2': { type: 'occupied' },
        '1,3': { type: 'candidates', occupied: true, suspectIds: [b] },
        '1,4': { type: 'candidates', suspectIds: [a] },
        '1,5': { type: 'candidates', occupied: true, only: true, suspectIds: [b] },
        '2,0': { type: 'occupied' },
      },
    });
    const rows = selectLine(selectLine(null, 'row', 1, false), 'row', 0, true);
    const cells = focusedCells(rows, playAreas(p))!.cells;
    const initial = activeHypothesis(before).present;
    expect(pencilTargets(cells, p, initial)).toEqual(['1,0', '1,1', '1,2', '1,3', '1,4']);
    const w = pencilSelection(before, p, cells, a);
    expect(activeHypothesis(w).present).toEqual({
      ...initial, notes: {
        ...initial.notes,
        '1,0': { type: 'candidates', suspectIds: [b, a] },
        '1,1': { type: 'candidates', suspectIds: [a] },
        '1,2': { type: 'candidates', occupied: true, suspectIds: [a] },
        '1,3': { type: 'candidates', occupied: true, suspectIds: [b, a] },
      },
    });
    expect(initial.notes['1,0']).toEqual({ type: 'candidates', suspectIds: [b] });
    expect(activeHypothesis(w).undo).toHaveLength(1);
    expect(pencilSelection(w, p, cells, a)).toBe(w);
    expect(activeHypothesis(undoDeduction(w)).present).toEqual(initial);
    expect(activeHypothesis(redoDeduction(undoDeduction(w))).present).toEqual(activeHypothesis(w).present);
  });

  it('pencils just the selected ship, then a column on a separate branch, and reloads both', () => {
    const puzzle = harbor();
    const [a, b] = puzzle.suspects.map((s) => s.id);
    const areas = playAreas(puzzle);
    const ship = focusedCells({ type: 'area', id: 'ship:a' }, areas)!.cells;
    const column = focusedCells(selectLine(null, 'column', 1, false), areas)!.cells;
    const main = pencilSelection(newBranchWorkspace(), puzzle, ship, a);
    const fork = pencilSelection(createHypothesis(main), puzzle, column, b);
    const saved = parseBranchWorkspace(JSON.parse(JSON.stringify(encodeBranchWorkspace(fork))), puzzle, { notes: {}, placements: [] });
    expect(Object.keys(saved.branches[0].present.notes)).toEqual(['1,1', '2,1']);
    const state = activeHypothesis(saved).present;
    expect(new Set(Object.keys(state.notes))).toEqual(column);
    expect(state.notes['1,1']).toEqual({ type: 'candidates', suspectIds: [a, b] });
    expect(state.notes['0,1']).toEqual({ type: 'candidates', suspectIds: [b] });
    expect(activeHypothesis(undoDeduction(saved)).present).toEqual(saved.branches[0].present);
  });

  it('ignores missing people, cutouts and selections with no writable cells', () => {
    const p = newPuzzle();
    const w = newBranchWorkspace({ placements: [], notes: { '0,1': { type: 'empty' } } });
    expect(pencilSelection(w, p, new Set(['0,0']), 'missing')).toBe(w);
    expect(pencilSelection(w, p, new Set(['0,1', '9,9']), p.suspects[0].id)).toBe(w);
  });
});

describe('focus tools', () => {
  it('extends from the original anchor in either direction, then switches axes or clears', () => {
    const puzzle = newPuzzle();
    const areas = playAreas(puzzle);
    const first = selectLine(null, 'row', 2, false);
    const range = selectLine(first, 'row', 0, true);
    expect(lineSelected(range, 'row', 1)).toBe(true);
    expect(lineSelected(range, 'column', 1)).toBe(false);
    const selected = focusedCells(range, areas)!;
    expect(selected.label).toBe('Rows 1–3');
    expect(selected.cells.size).toBe(18);
    expect(focusedCells(selectLine(range, 'row', 3, true), areas)?.label).toBe('Rows 3–4');
    const column = selectLine(range, 'column', 3, true);
    expect(focusedCells(column, areas)?.label).toBe('Column 4');
    expect(selectLine(column, 'column', 3, false)).toBeNull();
  });

  it('summarizes only visible notes, without confusing Only with occupied or counting blocked cells', () => {
    const p = newPuzzle();
    const [a, b, c] = p.suspects.map((s) => s.id);
    p.objects.push({ id: 't', cell: '0,0', kindId: 'table' });
    const cells = focusedCells(selectLine(null, 'row', 0, false), playAreas(p))!.cells;
    const stats = summarizeFocus(cells, p, {
      placements: [{ suspectId: a, cell: cell(0, 1) }],
      notes: {
        '0,2': { type: 'occupied' }, '0,3': { type: 'empty' },
        '0,4': { type: 'candidates', occupied: true, suspectIds: [b, c] },
        '0,5': { type: 'candidates', only: true, suspectIds: [b] },
        '1,1': { type: 'candidates', suspectIds: [a] },
      },
    });
    expect(stats).toEqual({ open: 1, singleOpen: [0, 5], occupied: 2, confirmed: [a], pencils: [b, c] });
  });

  it('reports a coordinate only when exactly one open cell remains, without filling it', () => {
    const p = newPuzzle();
    const column = focusedCells(selectLine(null, 'column', 2, false), playAreas(p))!.cells;
    const state = { placements: [], notes: {} };
    expect(summarizeFocus(column, p, state).singleOpen).toBeUndefined();
    state.notes = Object.fromEntries([...column].map((key) => [key, { type: 'empty' }]));
    expect(summarizeFocus(column, p, state).singleOpen).toBeUndefined();
    state.notes = { ...state.notes, '4,2': { type: 'candidates', suspectIds: [p.suspects[0].id] } };
    expect(summarizeFocus(column, p, state).singleOpen).toEqual([4, 2]);
    expect(state.placements).toEqual([]);
  });
});
