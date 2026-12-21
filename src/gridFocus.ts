import { changeDeduction, type BranchWorkspace, type Deduction } from './branches';
import { areaLabel, type AreaNames } from './areaNames';
import { coordinates, isAtSea, objectCells, type Area, type Puzzle } from './puzzle';

export type Axis = 'row' | 'column';
export type GridFocus =
  | { type: 'lines'; axis: Axis; anchor: number; end: number }
  | { type: 'area'; id: string }
  | { type: 'sea' | 'land' };

export function selectLine(current: GridFocus | null, axis: Axis, index: number, extend: boolean): GridFocus | null {
  if (current?.type === 'lines' && current.axis === axis) {
    if (extend) return { ...current, end: index };
    if (current.anchor === index && current.end === index) return null;
  }
  return { type: 'lines', axis, anchor: index, end: index };
}

export function lineSelected(focus: GridFocus | null, axis: Axis, index: number) {
  return focus?.type === 'lines' && focus.axis === axis &&
    index >= Math.min(focus.anchor, focus.end) && index <= Math.max(focus.anchor, focus.end);
}

// Count distinct marked cells across the displayed branch, including confirmed
// placements. A leftover pencil for someone already placed isn't a singleton.
export function countLetterCells({ notes, placements }: Deduction) {
  const counts = new Map<string, number>();
  const placed = new Map<string, string>(placements.map(({ cell, suspectId }) => [cell, suspectId]));
  for (const id of placed.values()) counts.set(id, (counts.get(id) ?? 0) + 1);
  for (const [key, note] of Object.entries(notes)) {
    if (note.type !== 'candidates' || placed.has(key)) continue;
    for (const id of new Set(note.suspectIds)) counts.set(id, (counts.get(id) ?? 0) + 1);
  }
  return counts;
}

export function focusedCells(focus: GridFocus | null, areas: Area[], names?: AreaNames) {
  if (!focus) return null;
  if (focus.type === 'lines') {
    const first = Math.min(focus.anchor, focus.end) + 1;
    const last = Math.max(focus.anchor, focus.end) + 1;
    const axis = focus.axis === 'row' ? 'Row' : 'Column';
    const label = first === last ? `${axis} ${first}` : `${axis}s ${first}–${last}`;
    const keys = areas.flatMap((area) => area.cells).filter((key) =>
      lineSelected(focus, focus.axis, coordinates(key)[focus.axis === 'row' ? 0 : 1]));
    return { label, cells: new Set(keys) };
  }
  if (focus.type === 'area') {
    const area = areas.find((item) => item.id === focus.id);
    return area ? { label: areaLabel(area, names), cells: new Set(area.cells) } : null;
  }
  const atSea = focus.type === 'sea';
  const keys = areas.filter((area) => isAtSea(area) === atSea).flatMap((area) => area.cells);
  return { label: atSea ? 'At sea' : 'On land', cells: new Set(keys) };
}

// A circled cell can still take a guess. An X, a placement or a solid object cannot.
function writableCells(cells: Set<string>, puzzle: Puzzle, { placements, notes }: Deduction) {
  const blocked = new Set<string>(puzzle.objects.filter((object) =>
    !object.side && !puzzle.objectKinds.find((kind) => kind.id === object.kindId)?.canOccupy)
    .flatMap((object) => objectCells(puzzle, object)));
  const placed = new Set<string>(placements.map((item) => item.cell));
  return puzzle.playable.filter((key) => cells.has(key) && !blocked.has(key) && !placed.has(key)
    && notes[key]?.type !== 'empty' && notes[key]?.type !== 'blocked');
}

export function pencilTargets(cells: Set<string>, puzzle: Puzzle, state: Deduction) {
  return writableCells(cells, puzzle, state).filter((key) => {
    const note = state.notes[key];
    return note?.type !== 'candidates' || !note.only;
  });
}

export function pencilSelection(workspace: BranchWorkspace, puzzle: Puzzle, cells: Set<string>, suspectId: string) {
  if (!puzzle.suspects.some((person) => person.id === suspectId)) return workspace;
  return changeDeduction(workspace, (state) => {
    for (const key of pencilTargets(cells, puzzle, state)) {
      const note = state.notes[key];
      if (note?.type === 'candidates') {
        if (!note.suspectIds.includes(suspectId)) note.suspectIds.push(suspectId);
      } else {
        state.notes[key] = { type: 'candidates', suspectIds: [suspectId], ...(note?.type === 'occupied' ? { occupied: true } : {}) };
      }
    }
    return state;
  });
}

// Report only what the player wrote. Never remove candidates or infer a placement.
export function summarizeFocus(cells: Set<string>, puzzle: Puzzle, state: Deduction) {
  const confirmed = state.placements.filter((item) => cells.has(item.cell));
  const pencils = new Set<string>();
  let occupied = 0;
  let open = 0;
  let lastOpen = '';
  for (const key of writableCells(cells, puzzle, state)) {
    const note = state.notes[key];
    if (note?.type === 'candidates') note.suspectIds.forEach((id) => pencils.add(id));
    if (note?.type === 'occupied' || (note?.type === 'candidates' && note.occupied)) occupied++;
    else {
      open++;
      lastOpen = key;
    }
  }
  return { open, singleOpen: open === 1 ? coordinates(lastOpen) : undefined,
    occupied, confirmed: confirmed.map((item) => item.suspectId),
    pencils: puzzle.suspects.filter((person) => pencils.has(person.id)).map((person) => person.id) };
}
