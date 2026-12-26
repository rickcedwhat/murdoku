import { caseCheck, confirmedCounts, matchesSource, personCheck } from './clueChecks';
import { z } from 'zod';

const cellSchema = z.string().regex(/^\d+,\d+$/);
const wallSideSchema = z.enum(['N', 'E', 'S', 'W']);
export const TASK_KINDS = ['hunter', 'fisher', 'toolmaker', 'gatherer', 'wolf-tamer'] as const;
export const PERSON_ROLES = ['noble', 'villager', 'knight'] as const;
const taskSchema = z.enum(TASK_KINDS);
export const OBJECT_ART = ['chair', 'bed', 'carpet', 'desk', 'table', 'tv', 'plant', 'bookcase', 'custom', 'bar'] as const;
const objectArtSchema = z.enum(OBJECT_ART);

export const DEFAULT_OBJECT_KINDS = [
  { id: 'chair', name: 'Chair', canOccupy: true, canShareCell: false, onWall: false, outsideOnly: false, art: 'chair' },
  { id: 'bed', name: 'Bed', canOccupy: true, canShareCell: false, onWall: false, outsideOnly: false, art: 'bed' },
  { id: 'carpet', name: 'Carpet', canOccupy: true, canShareCell: true, onWall: false, outsideOnly: false, art: 'carpet' },
  { id: 'desk', name: 'Desk', canOccupy: false, canShareCell: false, onWall: false, outsideOnly: false, art: 'desk' },
  { id: 'table', name: 'Table', canOccupy: false, canShareCell: false, onWall: false, outsideOnly: false, art: 'table' },
  { id: 'tv', name: 'TV', canOccupy: false, canShareCell: false, onWall: false, outsideOnly: false, art: 'tv' },
  { id: 'plant', name: 'Plant', canOccupy: false, canShareCell: false, onWall: false, outsideOnly: false, art: 'plant' },
  { id: 'bookcase', name: 'Bookcase', canOccupy: false, canShareCell: false, onWall: false, outsideOnly: false, art: 'bookcase' },
  { id: 'window', name: 'Window', canOccupy: true, canShareCell: false, onWall: true, outsideOnly: true, art: 'bar' },
] as const;

export const puzzleSchema = z.object({
  version: z.literal(2),
  appearanceVersion: z.literal(4),
  scanCopy: z.boolean().optional(),
  id: z.string().min(1),
  title: z.string(),
  diagramStyle: z.enum(['classic', 'volume2']).default('classic'),
  rows: z.number().int().min(1).max(24),
  cols: z.number().int().min(1).max(24),
  playable: z.array(cellSchema),
  rooms: z.array(z.object({
    id: z.string().min(1),
    name: z.string(),
    cells: z.array(cellSchema),
    terrain: z.string().optional(),
    areaKind: z.string().optional(),
  })),
  ships: z.array(z.object({ id: z.string().min(1), name: z.string().trim().min(1).optional(), type: z.enum(['sloop', 'frigate', 'galleon']), orientation: z.enum(['horizontal', 'vertical']), cells: z.array(cellSchema) })).default([]),
  objectKinds: z.array(z.object({
    id: z.string().min(1),
    name: z.string(),
    canOccupy: z.boolean(),
    canShareCell: z.boolean().default(false),
    onWall: z.boolean(),
    outsideOnly: z.boolean().default(false),
    art: objectArtSchema,
    sprite: z.string().optional(),
  })),
  objects: z.array(z.object({
    id: z.string().min(1),
    kindId: z.string().min(1),
    cell: cellSchema,
    side: wallSideSchema.optional(),
    bedDirection: wallSideSchema.optional(),
  })),
  cellMarkers: z.array(z.object({ cell: cellSchema, kind: z.enum(['anubis', 'ra', ...TASK_KINDS]) })).default([]),
  vertexObjects: z.array(z.object({ id: z.string().min(1), kind: z.literal('cat'), vertex: cellSchema })).default([]),
  walls: z.array(z.object({ from: cellSchema, to: cellSchema })),
  suspects: z.array(z.object({
    id: z.string().min(1),
    name: z.string(),
    clue: z.string(),
    clueCheck: personCheck.optional().catch(undefined),
    portrait: z.string().optional(),
    role: z.string().optional(),
    tasks: z.array(taskSchema).default([]),
    isVictim: z.boolean(),
  })),
  caseClues: z.array(z.string()),
  caseChecks: z.array(caseCheck.nullable().catch(null)).optional(),
  rules: z.object({
    emptyRows: z.number().int().min(0).optional(),
    emptyCols: z.number().int().min(0).optional(),
    emptyRooms: z.number().int().min(0).optional(),
    taskCounts: z.record(z.string(), z.number().int().min(0)).default({}),
    outlawCount: z.number().int().min(0).optional(),
    ghostFrigate: z.literal(true).optional(),
  }),
});

export type Puzzle = z.infer<typeof puzzleSchema>;
export type Cell = `${number},${number}`;
export type Placement = { suspectId: string; cell: Cell };
export type WallSide = z.infer<typeof wallSideSchema>;
export type ObjectArt = z.infer<typeof objectArtSchema>;

export const SHIP_SIZES = { sloop: [1, 2], frigate: [2, 3], galleon: [3, 4] } as const;

export function shipBounds(ship: Puzzle['ships'][number]) {
  if (!ship.cells.length) return null;
  const [baseRows, baseCols] = SHIP_SIZES[ship.type];
  const rows = ship.orientation === 'horizontal' ? baseRows : baseCols;
  const cols = ship.orientation === 'horizontal' ? baseCols : baseRows;
  const positions = ship.cells.map(coordinates);
  const row = Math.min(...positions.map(([r]) => r));
  const col = Math.min(...positions.map(([, c]) => c));
  const actual = new Set(ship.cells);
  const valid = actual.size === rows * cols && ship.cells.length === actual.size && Array.from({ length: rows * cols }, (_, i) => cell(row + Math.floor(i / cols), col + i % cols)).every((key) => actual.has(key));
  return { row, col, rows, cols, valid };
}

export type Area = Puzzle['rooms'][number];

export function isWater(room: Area): boolean {
  return room.terrain === 'water' || room.name.trim().toLowerCase() === 'water';
}

export function isAtSea(area: Area): boolean {
  return area.areaKind === 'ship' || isWater(area);
}

// Only the rule belongs to the scanned map. Each branch can try its own deck.
export function ghostFrigateOptions(puzzle: Puzzle): Map<Cell, Puzzle['ships'][number]> {
  const options = new Map<Cell, Puzzle['ships'][number]>();
  if (!puzzle.rules.ghostFrigate) return options;
  const water = new Set(puzzle.rooms.filter(isWater).flatMap((room) => room.cells));
  for (const ship of puzzle.ships) for (const key of ship.cells) water.delete(key);
  for (const item of puzzle.objects) if (item.kindId === 'boulder') water.delete(item.cell);
  const [height, width] = SHIP_SIZES.frigate;
  for (let r = 0; r <= puzzle.rows - height; r++) {
    for (let c = 0; c <= puzzle.cols - width; c++) {
      const cells = Array.from({ length: height * width }, (_, i) => cell(r + Math.floor(i / width), c + i % width));
      if (cells.every((key) => water.has(key))) {
        options.set(cell(r, c), { id: 'ghost-frigate', name: 'Ghost Frigate', type: 'frigate', orientation: 'horizontal', cells });
      }
    }
  }
  return options;
}

// Store the original terrain under the art so moving a ship restores the map.
// For play, each deck replaces those cells, and all remaining Water is one area.
export function playAreas(puzzle: Puzzle): Area[] {
  if (!puzzle.ships.length && !puzzle.rules.ghostFrigate) return puzzle.rooms;
  const decks = new Set(puzzle.ships.flatMap((ship) => ship.cells));
  const areas: Area[] = [];
  const water: string[] = [];
  for (const room of puzzle.rooms) {
    const cells = room.cells.filter((key) => !decks.has(key));
    if (isWater(room)) water.push(...cells);
    else if (cells.length) areas.push({ ...room, cells });
  }
  if (water.length) areas.push({ id: 'sea:water', name: 'Water', terrain: 'water', cells: water });
  for (const ship of puzzle.ships) {
    const peers = puzzle.ships.filter((other) => other.type === ship.type);
    const label = ship.type[0].toUpperCase() + ship.type.slice(1);
    const name = ship.name ?? (peers.length > 1 ? `${label} ${peers.indexOf(ship) + 1}` : label);
    areas.push({ id: `ship:${ship.id}`, name, cells: ship.cells, areaKind: 'ship' });
  }
  return areas;
}

export function normalizeRuleCount(value: number): number {
  return Number.isFinite(value) ? Math.max(0, Math.trunc(value)) : 0;
}

function normalizeRules(rules: unknown): unknown {
  if (!rules || typeof rules !== 'object' || Array.isArray(rules)) return rules;
  const normalized = { ...rules } as Record<string, unknown>;
  for (const key of ['emptyRows', 'emptyCols', 'emptyRooms']) {
    if (typeof normalized[key] === 'number') normalized[key] = normalizeRuleCount(normalized[key]);
  }
  return normalized;
}

/** Pull "There are N outlaws." from case clues when rules.outlawCount was never set. */
export function outlawCountFromClues(caseClues: string[]): number | undefined {
  for (const clue of caseClues) {
    const match = clue.match(/\bthere are\s+(\d+)\s+outlaws?\b/i) ?? clue.match(/\b(\d+)\s+outlaws?\b/i);
    if (match) return normalizeRuleCount(Number(match[1]));
  }
  return undefined;
}

function withInferredOutlawCount(puzzle: Puzzle): Puzzle {
  if (puzzle.rules.outlawCount !== undefined) return puzzle;
  const outlawCount = outlawCountFromClues(puzzle.caseClues);
  return outlawCount === undefined ? puzzle : { ...puzzle, rules: { ...puzzle.rules, outlawCount } };
}

const puzzleV1Schema = z.object({
  version: z.literal(1),
  id: z.string(), title: z.string(), rows: z.number(), cols: z.number(),
  playable: z.array(cellSchema),
  rooms: z.array(z.object({ id: z.string(), name: z.string(), cells: z.array(cellSchema) })),
  objects: z.array(z.object({ id: z.string(), name: z.string(), cell: cellSchema, capacity: z.union([z.literal(0), z.literal(1)]) })),
  walls: z.array(z.object({ from: cellSchema, to: cellSchema })),
  suspects: z.array(z.object({ id: z.string(), name: z.string(), clue: z.string(), isVictim: z.boolean() })),
  caseClues: z.array(z.string()),
  rules: z.object({ emptyRows: z.number().optional(), emptyCols: z.number().optional(), emptyRooms: z.number().optional() }),
});

export function parsePuzzle(input: unknown): Puzzle {
  const savedAppearanceVersion = input && typeof input === 'object' && 'appearanceVersion' in input ? Number(input.appearanceVersion) : 0;
  const candidate = input && typeof input === 'object' && 'version' in input && input.version === 2 && 'objectKinds' in input && Array.isArray(input.objectKinds)
    ? { ...input, ships: 'ships' in input ? input.ships : [], objectKinds: input.objectKinds.map((kind: unknown) => {
      if (!kind || typeof kind !== 'object') return kind;
      const record = kind as Record<string, unknown>;
      const preset = DEFAULT_OBJECT_KINDS.find((item) => item.id === record.id);
      const onWall = record.onWall === true;
      const namedArt = DEFAULT_OBJECT_KINDS.find((item) => item.name.toLowerCase() === String(record.name).trim().toLowerCase() && !item.onWall)?.art;
      const migratedArt = savedAppearanceVersion < 4 && (record.art === 'custom' || record.art === undefined) ? namedArt : undefined;
      return { ...record, canShareCell: record.canShareCell ?? (record.art === 'carpet' || preset?.art === 'carpet'), outsideOnly: record.id === 'window' ? true : record.outsideOnly ?? preset?.outsideOnly ?? false, art: onWall ? 'bar' : migratedArt ?? record.art ?? (OBJECT_ART.includes(record.shape as ObjectArt) && record.shape !== 'bar' ? record.shape : preset?.art ?? 'custom') };
    }), rules: normalizeRules('rules' in input ? input.rules : undefined), diagramStyle: 'diagramStyle' in input ? input.diagramStyle : (('cellMarkers' in input && Array.isArray(input.cellMarkers) && input.cellMarkers.length > 0) || ('vertexObjects' in input && Array.isArray(input.vertexObjects) && input.vertexObjects.length > 0)) ? 'volume2' : 'classic', appearanceVersion: 4 }
    : input;
  const v2 = puzzleSchema.safeParse(candidate);
  if (v2.success) return withInferredOutlawCount(migrateLegacyBeds(v2.data));
  const old = puzzleV1Schema.parse(input);
  const customKinds = old.objects.map((object) => ({
    id: `legacy-${object.id}`,
    name: object.name,
    canOccupy: object.capacity === 1,
    canShareCell: false,
    onWall: false,
    outsideOnly: false,
    art: DEFAULT_OBJECT_KINDS.find((kind) => kind.name.toLowerCase() === object.name.trim().toLowerCase() && !kind.onWall)?.art ?? 'custom',
  }));
  return withInferredOutlawCount(migrateLegacyBeds(puzzleSchema.parse({
    ...old,
    version: 2,
    appearanceVersion: 4,
    rules: normalizeRules(old.rules),
    objectKinds: [...DEFAULT_OBJECT_KINDS, ...customKinds],
    objects: old.objects.map((object) => ({ id: object.id, kindId: `legacy-${object.id}`, cell: object.cell })),
  })));
}

export function cell(row: number, col: number): Cell {
  return `${row},${col}`;
}

export function coordinates(key: string): [number, number] {
  const [row, col] = key.split(',').map(Number);
  return [row, col];
}

export function newPuzzle(): Puzzle {
  const playable = Array.from({ length: 6 * 6 }, (_, index) => cell(Math.floor(index / 6), index % 6));
  return {
    version: 2,
    appearanceVersion: 4,
    id: crypto.randomUUID(),
    title: 'Untitled case',
    diagramStyle: 'classic',
    rows: 6,
    cols: 6,
    playable,
    rooms: [{ id: crypto.randomUUID(), name: 'Main area', cells: playable }],
    ships: [],
    objectKinds: [...DEFAULT_OBJECT_KINDS],
    objects: [],
    cellMarkers: [],
    vertexObjects: [],
    walls: [],
    suspects: Array.from({ length: 6 }, (_, index) => ({
      id: crypto.randomUUID(),
      name: `Person ${index + 1}`,
      clue: '',
      tasks: [],
      isVictim: false,
    })),
    caseClues: [],
    rules: { taskCounts: {} },
  };
}

export function isWallEdge(puzzle: Puzzle, key: Cell, side: WallSide): boolean {
  if (!puzzle.playable.includes(key)) return false;
  const neighbor = wallNeighbor(key, side);
  if (!puzzle.playable.includes(neighbor)) return true;
  const areas = playAreas(puzzle);
  const roomOf = (at: Cell) => areas.find((room) => room.cells.includes(at))?.id;
  if (roomOf(key) !== roomOf(neighbor)) return true;
  return puzzle.walls.some((wall) =>
    (wall.from === key && wall.to === neighbor) || (wall.from === neighbor && wall.to === key));
}

export function isOutsideWallEdge(puzzle: Puzzle, key: Cell, side: WallSide): boolean {
  return puzzle.playable.includes(key) && !puzzle.playable.includes(wallNeighbor(key, side));
}

function wallNeighbor(key: Cell, side: WallSide): Cell {
  const [row, col] = coordinates(key);
  return side === 'N' ? cell(row - 1, col)
    : side === 'S' ? cell(row + 1, col)
      : side === 'E' ? cell(row, col + 1) : cell(row, col - 1);
}

function migrateLegacyBeds(puzzle: Puzzle): Puzzle {
  const bedKinds = new Set(puzzle.objectKinds.filter((kind) => kind.art === 'bed' && !kind.onWall).map((kind) => kind.id));
  const occupied = new Set(puzzle.objects.filter((object) => !object.side && !puzzle.objectKinds.find((kind) => kind.id === object.kindId)?.canShareCell).map((object) => object.cell));
  for (const object of puzzle.objects) {
    if (object.bedDirection && bedKinds.has(object.kindId)) occupied.add(wallNeighbor(object.cell as Cell, object.bedDirection));
  }
  let changed = false;
  const objects = puzzle.objects.map((object) => {
    if (object.bedDirection || !bedKinds.has(object.kindId)) return object;
    const room = playAreas(puzzle).find((item) => item.cells.includes(object.cell));
    const direction = (['E', 'S', 'W', 'N'] as const).find((side) => {
      const neighbor = wallNeighbor(object.cell as Cell, side);
      return room?.cells.includes(neighbor) && !isWallEdge(puzzle, object.cell as Cell, side) && !occupied.has(neighbor);
    });
    if (!direction) return object;
    occupied.add(wallNeighbor(object.cell as Cell, direction));
    changed = true;
    return { ...object, bedDirection: direction };
  });
  return changed ? { ...puzzle, objects } : puzzle;
}

export function objectCells(puzzle: Puzzle, object: Puzzle['objects'][number]): Cell[] {
  const kind = puzzle.objectKinds.find((item) => item.id === object.kindId);
  if (kind?.onWall || !object.bedDirection) return [object.cell as Cell];
  return [object.cell as Cell, wallNeighbor(object.cell as Cell, object.bedDirection)];
}

function objectSlot(key: Cell, side?: WallSide): string {
  return side ? [key, wallNeighbor(key, side)].sort().join('|') : `floor:${key}`;
}

export function placeObject(puzzle: Puzzle, kindId: string, key: Cell, side?: WallSide, bedDirection?: WallSide): Puzzle {
  const kind = puzzle.objectKinds.find((item) => item.id === kindId);
  if (!kind || !puzzle.playable.includes(key)) return puzzle;
  if (kind.onWall && (!side || !isWallEdge(puzzle, key, side))) return puzzle;
  if (kind.onWall && kind.art !== 'bar') return puzzle;
  if ((kind.id === 'window' || kind.outsideOnly) && (!side || !isOutsideWallEdge(puzzle, key, side))) return puzzle;
  const existingSame = kind.onWall
    ? puzzle.objects.find((object) => object.kindId === kindId && objectSlot(object.cell as Cell, object.side) === objectSlot(key, side))
    : puzzle.objects.find((object) => !object.side && object.kindId === kindId && objectCells(puzzle, object).includes(key));
  if (existingSame) {
    return { ...puzzle, objects: puzzle.objects.filter((object) => object.id !== existingSame.id) };
  }
  const direction = kind.art === 'bed' ? bedDirection ?? (['E', 'S', 'W', 'N'] as const).find((candidate) =>
    playAreas(puzzle).some((room) => room.cells.includes(key) && room.cells.includes(wallNeighbor(key, candidate)))) : undefined;
  if (kind.art === 'bed' && (!direction || !playAreas(puzzle).some((room) => room.cells.includes(key) && room.cells.includes(wallNeighbor(key, direction))))) return puzzle;
  const footprint = kind.art === 'bed' ? [key, wallNeighbor(key, direction!)] : [key];
  const objects = puzzle.objects.filter((object) => kind.onWall
    ? objectSlot(object.cell as Cell, object.side) !== objectSlot(key, side)
    : object.side || puzzle.objectKinds.find((item) => item.id === object.kindId)?.canShareCell !== kind.canShareCell || !objectCells(puzzle, object).some((occupied) => footprint.includes(occupied)));
  return {
    ...puzzle,
    objects: [...objects, { id: crypto.randomUUID(), kindId, cell: key, ...(kind.onWall ? { side } : {}), ...(direction ? { bedDirection: direction } : {}) }],
  };
}

export function resizePuzzle(puzzle: Puzzle, rows: number, cols: number): Puzzle {
  const inside = (key: string) => {
    const [row, col] = coordinates(key);
    return row < rows && col < cols;
  };
  const playable = puzzle.playable.filter(inside);
  const newCells: Cell[] = [];
  for (let row = 0; row < rows; row += 1) {
    for (let col = 0; col < cols; col += 1) {
      const key = cell(row, col);
      if (row >= puzzle.rows || col >= puzzle.cols) newCells.push(key);
    }
  }
  return {
    ...puzzle,
    rows,
    cols,
    playable: [...playable, ...newCells],
    rooms: puzzle.rooms.map((room, index) => ({
      ...room,
      cells: [...room.cells.filter(inside), ...(index === 0 ? newCells : [])],
    })),
    ships: puzzle.ships.filter((ship) => ship.cells.every(inside)),
    objects: puzzle.objects.filter((object) => objectCells(puzzle, object).every(inside)),
    cellMarkers: puzzle.cellMarkers.filter((marker) => inside(marker.cell)),
    vertexObjects: puzzle.vertexObjects.filter((object) => { const [row, col] = coordinates(object.vertex); return row > 0 && col > 0 && row < rows && col < cols; }),
    walls: puzzle.walls.filter((wall) => inside(wall.from) && inside(wall.to)),
  };
}

export function assignCellToRoom(puzzle: Puzzle, key: Cell, roomId: string): Puzzle {
  if (!puzzle.playable.includes(key) || !puzzle.rooms.some((room) => room.id === roomId)) return puzzle;
  if (puzzle.rooms.find((room) => room.id === roomId)?.cells.includes(key)) return puzzle;
  return {
    ...puzzle,
    rooms: puzzle.rooms.map((room) => ({
      ...room,
      cells: room.id === roomId
        ? [...room.cells, key]
        : room.cells.filter((item) => item !== key),
    })),
  };
}

export function validatePuzzle(puzzle: Puzzle): string[] {
  const problems: string[] = [];
  const playable = new Set(puzzle.playable);
  const withinGrid = (key: string) => {
    const [row, col] = coordinates(key);
    return Number.isInteger(row) && Number.isInteger(col) && row < puzzle.rows && col < puzzle.cols;
  };
  if (!puzzle.title.trim()) problems.push('Give this case a title.');
  if (playable.size !== puzzle.playable.length) problems.push('A playable cell is listed twice.');
  if (playable.size === 0) problems.push('Mark at least one playable cell.');
  if (puzzle.playable.some((key) => !withinGrid(key))) problems.push('A playable cell is outside the grid.');
  if (puzzle.suspects.length === 0) problems.push('Add at least one person.');
  if (puzzle.suspects.some((suspect) => !suspect.name.trim())) problems.push('Every person needs a name.');
  if (new Set(puzzle.suspects.map((suspect) => suspect.id)).size !== puzzle.suspects.length) problems.push('Person IDs must be unique.');
  if (puzzle.suspects.length > Math.min(puzzle.rows, puzzle.cols)) problems.push('There are more people than rows or columns allow under the usual rule.');
  if (new Set(puzzle.objectKinds.map((kind) => kind.id)).size !== puzzle.objectKinds.length) problems.push('Object type IDs must be unique.');
  if (puzzle.objectKinds.some((kind) => !kind.name.trim())) problems.push('Every object type needs a name.');
  if (puzzle.objectKinds.some((kind) => kind.onWall && kind.art !== 'bar')) problems.push('Wall objects must use bar artwork.');

  const membership = new Map<string, number>();
  for (const room of puzzle.rooms) {
    for (const key of room.cells) {
      membership.set(key, (membership.get(key) ?? 0) + 1);
      if (!playable.has(key)) problems.push(`${room.name || 'A room'} includes a blocked cell.`);
    }
  }
  if (puzzle.rooms.some((room) => !room.name.trim())) problems.push('Every room needs a name.');
  if (puzzle.rooms.some((room) => room.areaKind !== undefined && !room.areaKind.trim())) problems.push('An area type cannot be blank.');
  if (puzzle.rooms.some((room) => room.cells.length === 0)) problems.push('Every room needs at least one cell.');
  if ([...playable].some((key) => membership.get(key) !== 1)) problems.push('Assign every playable cell to exactly one room.');
  const areas = playAreas(puzzle);
  const decks = puzzle.ships.flatMap((ship) => ship.cells);
  if (new Set(decks).size !== decks.length) problems.push('Ships cannot overlap.');
  if (new Set(puzzle.ships.map((ship) => ship.id)).size !== puzzle.ships.length) problems.push('Ship IDs must be unique.');
  for (const ship of puzzle.ships) {
    const bounds = shipBounds(ship);
    if (!bounds?.valid) problems.push(`${ship.type} must be a ${bounds?.rows ?? 'valid'}×${bounds?.cols ?? 'valid'} rectangle.`);
    if (ship.cells.some((key) => !playable.has(key))) problems.push(`${ship.type} includes a blocked cell.`);
  }
  for (const object of puzzle.objects) {
    const kind = puzzle.objectKinds.find((item) => item.id === object.kindId);
    if (!kind) problems.push('An object has an unknown type.');
    if (!playable.has(object.cell)) problems.push(`${kind?.name || 'An object'} is outside the playable map.`);
    if (kind?.onWall && (!object.side || !isWallEdge(puzzle, object.cell as Cell, object.side))) problems.push(`${kind.name} must be on a wall edge.`);
    if ((kind?.id === 'window' || kind?.outsideOnly) && (!object.side || !isOutsideWallEdge(puzzle, object.cell as Cell, object.side))) problems.push(`${kind.name} must be on an outside wall.`);
    if (kind && !kind.onWall && object.side) problems.push(`${kind.name} must be in a cell.`);
    if (object.bedDirection && !kind?.onWall && !areas.some((room) => objectCells(puzzle, object).every((key) => room.cells.includes(key)))) problems.push(`Each ${kind?.name?.toLowerCase() || 'two-cell object'} must cover two cells in one room.`);
  }
  if (new Set(puzzle.cellMarkers.map((marker) => marker.cell)).size !== puzzle.cellMarkers.length) problems.push('Only one special marker can occupy a cell.');
  for (const marker of puzzle.cellMarkers) if (!playable.has(marker.cell)) problems.push('A special marker is outside the playable map.');
  for (const task of TASK_KINDS) {
    const expected = puzzle.rules.taskCounts[task];
    if (expected !== undefined && expected > puzzle.suspects.length) problems.push(`${task} count exceeds the number of people.`);
  }
  if (new Set(puzzle.vertexObjects.map((object) => object.vertex)).size !== puzzle.vertexObjects.length) problems.push('Only one intersection object can occupy a vertex.');
  for (const object of puzzle.vertexObjects) {
    const [row, col] = coordinates(object.vertex);
    if (row < 1 || col < 1 || row >= puzzle.rows || col >= puzzle.cols || [cell(row - 1, col - 1), cell(row - 1, col), cell(row, col - 1), cell(row, col)].some((key) => !playable.has(key))) problems.push('An intersection object must touch four playable cells.');
  }
  const slots = puzzle.objects.flatMap((object) => object.side ? [objectSlot(object.cell as Cell, object.side)] : objectCells(puzzle, object).map((key) => `${objectSlot(key)}:${puzzle.objectKinds.find((kind) => kind.id === object.kindId)?.canShareCell ? 'shared' : 'solid'}`));
  if (new Set(slots).size !== slots.length) problems.push('Only one object of each layer can occupy a cell or wall edge.');
  for (const person of puzzle.suspects) {
    const check = person.clueCheck;
    if (check?.confirmed && matchesSource(person.clue, check) && check.kind !== 'alone'
        && check.value > (check.kind === 'row' ? puzzle.rows : puzzle.cols)) {
      problems.push(`${person.name} has a confirmed ${check.kind} outside the grid.`);
    }
  }
  const { counts, conflicts } = confirmedCounts(puzzle);
  problems.push(...conflicts);
  if (counts.emptyRows !== undefined && counts.emptyRows > puzzle.rows) problems.push('Empty row count exceeds the grid.');
  if (counts.emptyCols !== undefined && counts.emptyCols > puzzle.cols) problems.push('Empty column count exceeds the grid.');
  if (counts.emptyRooms !== undefined && counts.emptyRooms > areas.length) problems.push('Empty room count exceeds the room count.');
  if (puzzle.rules.outlawCount !== undefined && puzzle.rules.outlawCount > puzzle.suspects.filter((suspect) => !suspect.isVictim).length) problems.push('Outlaw count exceeds the number of non-victims.');
  return [...new Set(problems)];
}

export function validateOutlawMarks(puzzle: Puzzle, marks: Record<string, 'outlaw' | 'cleared'>): string[] {
  if (puzzle.rules.outlawCount === undefined) return [];
  const known = puzzle.suspects.filter((suspect) => !suspect.isVictim);
  const outlaws = known.filter((suspect) => marks[suspect.id] === 'outlaw').length;
  const unknown = known.filter((suspect) => !marks[suspect.id]).length;
  const problems: string[] = [];
  if (puzzle.suspects.some((suspect) => suspect.isVictim && marks[suspect.id] === 'outlaw')) problems.push('The victim cannot be an outlaw.');
  if (outlaws > puzzle.rules.outlawCount) problems.push(`This case has ${puzzle.rules.outlawCount} ${puzzle.rules.outlawCount === 1 ? 'outlaw' : 'outlaws'}; ${outlaws} are marked.`);
  if (outlaws + unknown < puzzle.rules.outlawCount) problems.push(`Too many people are cleared to find ${puzzle.rules.outlawCount} ${puzzle.rules.outlawCount === 1 ? 'outlaw' : 'outlaws'}.`);
  return problems;
}

export function validatePlacements(puzzle: Puzzle, placements: Placement[]): string[] {
  const problems: string[] = [];
  const areas = playAreas(puzzle);
  const playable = new Set(puzzle.playable);
  const rows = new Map<number, string>();
  const cols = new Map<number, string>();
  const cells = new Set<string>();
  const people = new Set<string>();
  for (const placement of placements) {
    const suspect = puzzle.suspects.find((item) => item.id === placement.suspectId);
    if (!suspect) {
      problems.push('An unknown person is placed.');
      continue;
    }
    if (people.has(suspect.id)) problems.push(`${suspect.name} is placed more than once.`);
    people.add(suspect.id);
    if (!playable.has(placement.cell)) problems.push(`${suspect.name} is outside the playable map.`);
    if (cells.has(placement.cell)) problems.push('Two people occupy the same cell.');
    cells.add(placement.cell);
    const object = puzzle.objects.find((item) => !item.side && !puzzle.objectKinds.find((kind) => kind.id === item.kindId)?.canOccupy && objectCells(puzzle, item).includes(placement.cell));
    const kind = puzzle.objectKinds.find((item) => item.id === object?.kindId);
    if (kind && !kind.canOccupy) problems.push(`${suspect.name} is on blocked furniture (${kind.name}).`);
    const [row, col] = coordinates(placement.cell);
    const room = areas.find((item) => item.cells.includes(placement.cell));
    const check = suspect.clueCheck;
    if (check?.confirmed && matchesSource(suspect.clue, check)) {
      if (check.kind === 'alone') {
        if (room && placements.some(other => other.suspectId !== suspect.id && room.cells.includes(other.cell))) {
          problems.push(`${suspect.name} must be alone in ${room.name}.`);
        }
      } else if ((check.kind === 'row' ? row : col) + 1 !== check.value) {
        problems.push(`${suspect.name} must be in ${check.kind} ${check.value}.`);
      }
    }
    if (suspect.role === 'noble' && room && room.areaKind !== 'noble') problems.push(`${suspect.name} is a noble and must be in a noble area.`);
    if (suspect.role === 'villager' && room?.areaKind === 'noble') problems.push(`${suspect.name} is a villager and cannot be in a noble area.`);
    if (rows.has(row)) problems.push(`More than one person is in row ${row + 1}.`);
    if (cols.has(col)) problems.push(`More than one person is in column ${col + 1}.`);
    rows.set(row, suspect.id);
    cols.set(col, suspect.id);
  }
  const roomFor = (key: Cell) => areas.find((room) => room.cells.includes(key));
  for (const marker of puzzle.cellMarkers) {
    const person = placements.find((placement) => placement.cell === marker.cell);
    if (!person) continue;
    if (TASK_KINDS.some((task) => task === marker.kind)) {
      const suspect = puzzle.suspects.find((item) => item.id === person.suspectId);
      if (suspect && suspect.tasks.length > 0 && !suspect.tasks.some((task) => task === marker.kind)) problems.push(`${suspect.name} cannot stand on the ${marker.kind} task square.`);
      continue;
    }
    const room = roomFor(marker.cell as Cell);
    if (!room) continue;
    const others = placements.filter((placement) => placement.suspectId !== person.suspectId && room.cells.includes(placement.cell));
    const name = puzzle.suspects.find((suspect) => suspect.id === person.suspectId)?.name ?? 'A person';
    if (marker.kind === 'anubis' && others.length) problems.push(`${name} is on an Anubis glyph and must be alone in ${room.name}.`);
    if (marker.kind === 'ra' && placements.length === puzzle.suspects.length && !others.length) problems.push(`${name} is on a Ra glyph and cannot be alone in ${room.name}.`);
  }
  if (placements.length === puzzle.suspects.length) {
    const { counts } = confirmedCounts(puzzle);
    const emptyRows = puzzle.rows - rows.size;
    const emptyCols = puzzle.cols - cols.size;
    const occupiedRooms = new Set(areas.filter((room) => room.cells.some((key) => cells.has(key))).map((room) => room.id));
    const emptyRooms = areas.length - occupiedRooms.size;
    if (counts.emptyRows !== undefined && emptyRows !== counts.emptyRows) problems.push(`This case calls for ${counts.emptyRows} empty rows; there are ${emptyRows}.`);
    if (counts.emptyCols !== undefined && emptyCols !== counts.emptyCols) problems.push(`This case calls for ${counts.emptyCols} empty columns; there are ${emptyCols}.`);
    if (counts.emptyRooms !== undefined && emptyRooms !== counts.emptyRooms) problems.push(`This case calls for ${counts.emptyRooms} empty rooms; there are ${emptyRooms}.`);
  }
  return [...new Set(problems)];
}
