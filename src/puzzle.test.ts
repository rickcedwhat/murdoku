import { describe, expect, it } from 'vitest';
import { assignCellToRoom, cell, isWallEdge, newPuzzle, normalizeRuleCount, objectCells, parsePuzzle, placeObject, resizePuzzle, shipBounds, validateOutlawMarks, validatePlacements, validatePuzzle } from './puzzle';

describe('puzzle rules', () => {
  it('checks the outlaw count without assuming the murderer is an outlaw', () => {
    const base = newPuzzle();
    base.suspects[0].isVictim = true;
    const puzzle = { ...base, rules: { ...base.rules, outlawCount: 1 } };
    const victim = puzzle.suspects.find((suspect) => suspect.isVictim)!;
    const others = puzzle.suspects.filter((suspect) => !suspect.isVictim);
    expect(validateOutlawMarks(puzzle, { [victim.id]: 'outlaw' })).toContain('The victim cannot be an outlaw.');
    expect(validateOutlawMarks(puzzle, { [others[0].id]: 'outlaw', [others[1].id]: 'outlaw' })).toContain('This case has 1 outlaw; 2 are marked.');
    expect(validateOutlawMarks(puzzle, Object.fromEntries(others.map((suspect) => [suspect.id, 'cleared'])))).toContain('Too many people are cleared to find 1 outlaw.');
  });
  it('restricts nobles and villagers to their permitted areas while knights can use either', () => {
    const puzzle = newPuzzle();
    puzzle.rooms[0].areaKind = 'noble';
    puzzle.rooms.push({ id: 'common', name: 'Common area', cells: [] });
    const commonCell = cell(0, 0);
    const nobleCell = cell(0, 1);
    const next = assignCellToRoom(puzzle, commonCell, 'common');
    next.suspects[0].role = 'noble';
    next.suspects[1].role = 'villager';
    const parsed = parsePuzzle(JSON.parse(JSON.stringify(next)));
    expect(parsed.rooms.find((room) => room.id === puzzle.rooms[0].id)?.areaKind).toBe('noble');
    expect(parsed.suspects.slice(0, 2).map((suspect) => suspect.role)).toEqual(['noble', 'villager']);
    expect(validatePuzzle(next)).toEqual([]);
    expect(validatePlacements(next, [{ suspectId: next.suspects[0].id, cell: commonCell }])).toContain(`${next.suspects[0].name} is a noble and must be in a noble area.`);
    expect(validatePlacements(next, [{ suspectId: next.suspects[1].id, cell: nobleCell }])).toContain(`${next.suspects[1].name} is a villager and cannot be in a noble area.`);
    next.suspects[1].role = 'knight';
    expect(validatePlacements(next, [{ suspectId: next.suspects[1].id, cell: commonCell }])).toEqual([]);
  });
  it('round trips movable ship overlays without discarding the terrain beneath them', () => {
    const puzzle = newPuzzle();
    puzzle.rooms[0].name = 'Water';
    puzzle.rooms[0].terrain = 'water';
    puzzle.ships = [{ id: 'ship-1', type: 'sloop', orientation: 'horizontal', cells: [cell(0, 0), cell(0, 1)] }];
    expect(shipBounds(puzzle.ships[0])?.valid).toBe(true);
    expect(parsePuzzle(JSON.parse(JSON.stringify(puzzle))).ships).toEqual(puzzle.ships);
    expect(puzzle.rooms[0].cells).toContain(cell(0, 0));
    expect(validatePuzzle(puzzle)).toEqual([]);
    puzzle.ships[0].orientation = 'vertical';
    expect(shipBounds(puzzle.ships[0])?.valid).toBe(false);
    expect(validatePuzzle(puzzle)).toContain('sloop must be a 2×1 rectangle.');
  });
  it('round trips glyphs and vertex cats, and checks glyph room occupancy', () => {
    const puzzle = newPuzzle();
    puzzle.cellMarkers = [{ cell: cell(1, 1), kind: 'anubis' }, { cell: cell(2, 2), kind: 'ra' }];
    puzzle.vertexObjects = [{ id: 'cat-1', kind: 'cat', vertex: cell(3, 3) }];
    expect(parsePuzzle(JSON.parse(JSON.stringify(puzzle))).vertexObjects).toEqual(puzzle.vertexObjects);
    expect(validatePuzzle(puzzle)).toEqual([]);
    expect(validatePlacements(puzzle, [
      { suspectId: puzzle.suspects[0].id, cell: cell(1, 1) },
      { suspectId: puzzle.suspects[1].id, cell: cell(2, 2) },
    ])).toContain(`${puzzle.suspects[0].name} is on an Anubis glyph and must be alone in Main area.`);
    expect(resizePuzzle(puzzle, 3, 3).vertexObjects).toEqual([]);
  });
  it('keeps one carpet beneath furniture while replacing objects within each layer', () => {
    let puzzle = newPuzzle();
    puzzle = placeObject(puzzle, 'carpet', cell(1, 1));
    puzzle = placeObject(puzzle, 'plant', cell(1, 1));
    expect(puzzle.objects.map((object) => object.kindId)).toEqual(['carpet', 'plant']);
    expect(validatePuzzle(puzzle)).toEqual([]);
    expect(validatePlacements(puzzle, [{ suspectId: puzzle.suspects[0].id, cell: cell(1, 1) }]))
      .toContain(`${puzzle.suspects[0].name} is on blocked furniture (Plant).`);
    puzzle = placeObject(puzzle, 'chair', cell(1, 1));
    expect(puzzle.objects.map((object) => object.kindId)).toEqual(['carpet', 'chair']);
    expect(validatePlacements(puzzle, [{ suspectId: puzzle.suspects[0].id, cell: cell(1, 1) }])).toEqual([]);
    expect(validatePuzzle(parsePuzzle(JSON.parse(JSON.stringify(puzzle))))).toEqual([]);
    puzzle = placeObject(puzzle, 'carpet', cell(1, 1));
    expect(puzzle.objects.map((object) => object.kindId)).toEqual(['chair']);
    expect(validatePuzzle(puzzle)).toEqual([]);
  });

  it('toggles the same object off when placed again on its cell', () => {
    let puzzle = newPuzzle();
    puzzle = placeObject(puzzle, 'table', cell(1, 1));
    expect(puzzle.objects.map((object) => object.kindId)).toEqual(['table']);
    puzzle = placeObject(puzzle, 'table', cell(1, 1));
    expect(puzzle.objects).toEqual([]);
    puzzle = placeObject(puzzle, 'bed', cell(1, 1), undefined, 'E');
    expect(objectCells(puzzle, puzzle.objects[0])).toEqual([cell(1, 1), cell(1, 2)]);
    puzzle = placeObject(puzzle, 'bed', cell(1, 2), undefined, 'E');
    expect(puzzle.objects).toEqual([]);
    puzzle = placeObject(puzzle, 'window', cell(0, 1), 'N');
    expect(puzzle.objects).toHaveLength(1);
    puzzle = placeObject(puzzle, 'window', cell(0, 1), 'N');
    expect(puzzle.objects).toEqual([]);
  });

  it('places a bed across two cells and rejects a footprint crossing a room wall', () => {
    let puzzle = newPuzzle();
    puzzle = placeObject(puzzle, 'bed', cell(1, 1), undefined, 'E');
    expect(objectCells(puzzle, puzzle.objects[0])).toEqual([cell(1, 1), cell(1, 2)]);
    expect(validatePuzzle(puzzle)).toEqual([]);
    puzzle = placeObject(puzzle, 'table', cell(1, 2));
    expect(puzzle.objects.map((object) => object.kindId)).toEqual(['table']);
    const split = assignCellToRoom({ ...puzzle, rooms: [...puzzle.rooms, { id: 'other', name: 'Other', cells: [] }] }, cell(2, 2), 'other');
    expect(placeObject(split, 'bed', cell(2, 1), undefined, 'E')).toBe(split);
  });
  it('migrates older one-cell beds without overlapping furniture', () => {
    const base = newPuzzle();
    const legacyBed = { id: 'old-bed', kindId: 'bed', cell: cell(0, 0) };
    const nextToTable = parsePuzzle({ ...base, objects: [legacyBed, { id: 'table', kindId: 'table', cell: cell(0, 1) }] });
    expect(nextToTable.objects[0].bedDirection).toBe('S');
    expect(objectCells(nextToTable, nextToTable.objects[0])).toEqual([cell(0, 0), cell(1, 0)]);
    const surrounded = parsePuzzle({ ...base, objects: [legacyBed, { id: 'east', kindId: 'table', cell: cell(0, 1) }, { id: 'south', kindId: 'table', cell: cell(1, 0) }] });
    expect(surrounded.objects[0].bedDirection).toBeUndefined();
    expect(objectCells(surrounded, surrounded.objects[0])).toEqual([cell(0, 0)]);
    expect(validatePuzzle(surrounded)).toEqual([]);
  });
  it('keeps an existing case when an older save has a fractional rule count', () => {
    const puzzle = newPuzzle();
    puzzle.title = 'Saved case';
    const restored = parsePuzzle({ ...puzzle, rules: { emptyRows: 1.5, emptyCols: -2 } });
    expect(restored.id).toBe(puzzle.id);
    expect(restored.title).toBe('Saved case');
    expect(restored.rules).toEqual({ emptyRows: 1, emptyCols: 0, taskCounts: {} });
    expect(normalizeRuleCount(2.9)).toBe(2);
    expect(normalizeRuleCount(Infinity)).toBe(0);
  });

  it('infers outlaw count from case clues when rules omit it', () => {
    const puzzle = newPuzzle();
    const restored = parsePuzzle({ ...puzzle, caseClues: ['There are 4 outlaws.', 'All outlaws were in different areas.'], rules: {} });
    expect(restored.rules.outlawCount).toBe(4);
  });

  it('keeps deliberately excluded cells excluded when a dimension changes', () => {
    const puzzle = newPuzzle();
    const excluded = cell(0, 0);
    const masked = {
      ...puzzle,
      playable: puzzle.playable.filter((key) => key !== excluded),
      rooms: puzzle.rooms.map((room) => ({ ...room, cells: room.cells.filter((key) => key !== excluded) })),
    };
    const resized = resizePuzzle(masked, 7, 6);
    expect(resized.playable).not.toContain(excluded);
    expect(resized.playable).toContain(cell(6, 0));
  });

  it('allows empty rows but enforces a case-specific count at completion', () => {
    const puzzle = newPuzzle();
    puzzle.rows = 10;
    puzzle.playable = Array.from({ length: 10 * 6 }, (_, index) => cell(Math.floor(index / 6), index % 6));
    puzzle.rooms[0].cells = puzzle.playable;
    puzzle.rules.emptyRows = 4;
    expect(validatePuzzle(puzzle)).toEqual([]);
    const placements = puzzle.suspects.map((suspect, index) => ({ suspectId: suspect.id, cell: cell(index, index) }));
    expect(validatePlacements(puzzle, placements)).toEqual([]);
    puzzle.rules.emptyRows = 3;
    expect(validatePlacements(puzzle, placements)).toContain('This case calls for 3 empty rows; there are 4.');
  });

  it('flags row collisions while a case is in progress', () => {
    const puzzle = newPuzzle();
    const placements = [
      { suspectId: puzzle.suspects[0].id, cell: cell(0, 0) },
      { suspectId: puzzle.suspects[1].id, cell: cell(0, 1) },
    ];
    expect(validatePlacements(puzzle, placements)).toContain('More than one person is in row 1.');
  });

  it('assigns every cell in a rapid room stroke without losing previous changes', () => {
    let puzzle = newPuzzle();
    const roomId = crypto.randomUUID();
    puzzle = { ...puzzle, rooms: [...puzzle.rooms, { id: roomId, name: 'Library', cells: [] }] };
    for (const key of [cell(0, 0), cell(0, 1), cell(0, 2)]) {
      puzzle = assignCellToRoom(puzzle, key, roomId);
    }
    expect(puzzle.rooms[1].cells).toEqual([cell(0, 0), cell(0, 1), cell(0, 2)]);
    expect(puzzle.rooms[0].cells).not.toContain(cell(0, 1));
  });

  it('places windows only on outside edges, including two edges of one cell', () => {
    let puzzle = newPuzzle();
    expect(isWallEdge(puzzle, cell(0, 1), 'N')).toBe(true);
    expect(isWallEdge(puzzle, cell(2, 2), 'N')).toBe(false);
    const firstRoom = puzzle.rooms[0];
    const roomId = crypto.randomUUID();
    puzzle = {
      ...puzzle,
      rooms: [
        { ...firstRoom, cells: firstRoom.cells.filter((key) => key !== cell(0, 0)) },
        { id: roomId, name: 'Hall', cells: [cell(0, 0)] },
      ],
    };
    puzzle = placeObject(puzzle, 'window', cell(0, 1), 'N');
    expect(puzzle.objects).toHaveLength(1);
    expect(puzzle.objects[0].side).toBe('N');
    expect(validatePlacements(puzzle, [{ suspectId: puzzle.suspects[0].id, cell: cell(0, 1) }])).toEqual([]);
    expect(placeObject(puzzle, 'window', cell(2, 2), 'N')).toBe(puzzle);
    expect(placeObject(puzzle, 'window', cell(0, 0), 'E')).toBe(puzzle);
    puzzle = placeObject(puzzle, 'window', cell(0, 0), 'N');
    puzzle = placeObject(puzzle, 'window', cell(0, 0), 'W');
    expect(puzzle.objects).toHaveLength(3);
    expect(puzzle.objects.filter((object) => object.cell === cell(0, 0)).map((object) => object.side)).toEqual(['N', 'W']);
    const invalid = { ...puzzle, objects: [...puzzle.objects, { id: 'old-inner-window', kindId: 'window', cell: cell(0, 0), side: 'E' as const }] };
    expect(validatePuzzle(invalid)).toContain('Window must be on an outside wall.');
    expect(validatePuzzle(puzzle)).toEqual([]);
  });

  it('uses object type occupancy and upgrades an existing local case', () => {
    let puzzle = newPuzzle();
    puzzle = placeObject(puzzle, 'table', cell(0, 0));
    expect(validatePlacements(puzzle, [{ suspectId: puzzle.suspects[0].id, cell: cell(0, 0) }]))
      .toContain(`${puzzle.suspects[0].name} is on blocked furniture (Table).`);

    const { objectKinds: _kinds, ...old } = puzzle;
    const v1 = { ...old, version: 1, objects: [{ id: 'old-object', name: 'Bench', cell: cell(1, 1), capacity: 1 }] };
    const upgraded = parsePuzzle(v1);
    expect(upgraded.version).toBe(2);
    expect(upgraded.objectKinds.find((kind) => kind.id === 'legacy-old-object')?.canOccupy).toBe(true);
  });

  it('loads older furniture definitions into the artwork system', () => {
    const puzzle = newPuzzle();
    expect(puzzle.objectKinds.find((kind) => kind.id === 'chair')?.art).toBe('chair');
    const oldKinds = puzzle.objectKinds.map(({ art: _art, ...kind }) => kind);
    const restored = parsePuzzle({ ...puzzle, objectKinds: [...oldKinds, { id: 'custom', name: 'Lamp', canOccupy: false, onWall: false }] });
    expect(restored.objectKinds.find((kind) => kind.id === 'chair')?.art).toBe('chair');
    expect(restored.objectKinds.find((kind) => kind.id === 'custom')?.art).toBe('custom');
    expect(restored.objectKinds.find((kind) => kind.id === 'window')?.outsideOnly).toBe(true);
    expect(parsePuzzle({ ...puzzle, objectKinds: [{ id: 'custom', name: 'Lamp', canOccupy: false, onWall: false, shape: 'plant' }] }).objectKinds[0].art).toBe('plant');
    expect(parsePuzzle({ ...puzzle, objectKinds: [{ id: 'window', name: 'Window', canOccupy: true, onWall: true, shape: 'diamond' }] }).objectKinds[0].art).toBe('bar');
    const savedTable = { ...puzzle, appearanceVersion: 3, objectKinds: [{ id: 'old-table', name: 'Table', canOccupy: false, onWall: false, art: 'custom' }] };
    expect(parsePuzzle(savedTable).objectKinds[0].art).toBe('table');
  });

  it('keeps optional person portraits through a JSON import', () => {
    const puzzle = newPuzzle();
    const withPortrait = { ...puzzle, suspects: [{ ...puzzle.suspects[0], portrait: '/people/example.jpg' }, ...puzzle.suspects.slice(1)] };
    expect(parsePuzzle(JSON.parse(JSON.stringify(withPortrait))).suspects[0].portrait).toBe('/people/example.jpg');
    expect(parsePuzzle(puzzle).suspects[0].portrait).toBeUndefined();
  });
});
