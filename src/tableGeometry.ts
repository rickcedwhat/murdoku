import { coordinates, playAreas, type Puzzle } from './puzzle';

type Edge = { start: [number, number]; end: [number, number]; normal: [number, number] };

const pointKey = ([x, y]: [number, number]) => `${x},${y}`;

function offsetCorner(previous: Edge, current: Edge, margin: number): [number, number] {
  const horizontal = previous.start[1] === previous.end[1] ? previous : current;
  const vertical = previous.start[0] === previous.end[0] ? previous : current;
  if (horizontal === vertical) return [current.start[0] + current.normal[0] * margin, current.start[1] + current.normal[1] * margin];
  return [vertical.start[0] + vertical.normal[0] * margin, horizontal.start[1] + horizontal.normal[1] * margin];
}

export type TableShape = { path: string; bottomRuns: { x: number; y: number; width: number }[]; legs: { x: number; y: number; height: number }[] };

export function tableShapes(puzzle: Puzzle, margin = 0.085): TableShape[] {
  const roomByCell = new Map(playAreas(puzzle).flatMap((room) => room.cells.map((key) => [key, room.id] as const)));
  const tableKinds = new Set(puzzle.objectKinds.filter((kind) => kind.art === 'table').map((kind) => kind.id));
  const objects = puzzle.objects.filter((object) => !object.side && tableKinds.has(object.kindId));
  const byCell = new Map(objects.map((object) => [object.cell, object]));
  const visited = new Set<string>();
  const shapes: TableShape[] = [];

  for (const object of objects) {
    if (visited.has(object.cell)) continue;
    const component = new Set<string>();
    const queue = [object.cell];
    while (queue.length) {
      const key = queue.pop()!;
      if (visited.has(key)) continue;
      visited.add(key);
      component.add(key);
      const [row, col] = coordinates(key);
      for (const neighbor of [`${row - 1},${col}`, `${row},${col + 1}`, `${row + 1},${col}`, `${row},${col - 1}`]) {
        const adjacent = byCell.get(neighbor);
        if (adjacent?.kindId === object.kindId && roomByCell.get(neighbor) === roomByCell.get(key) && !visited.has(neighbor)) queue.push(neighbor);
      }
    }

    const edges: Edge[] = [];
    const bottomCells: [number, number][] = [];
    for (const key of component) {
      const [row, col] = coordinates(key);
      if (!component.has(`${row - 1},${col}`)) edges.push({ start: [col, row], end: [col + 1, row], normal: [0, 1] });
      if (!component.has(`${row},${col + 1}`)) edges.push({ start: [col + 1, row], end: [col + 1, row + 1], normal: [-1, 0] });
      if (!component.has(`${row + 1},${col}`)) {
        edges.push({ start: [col + 1, row + 1], end: [col, row + 1], normal: [0, -1] });
        bottomCells.push([row, col]);
      }
      if (!component.has(`${row},${col - 1}`)) edges.push({ start: [col, row + 1], end: [col, row], normal: [1, 0] });
    }

    const outgoing = new Map(edges.map((edge) => [pointKey(edge.start), edge]));
    const used = new Set<Edge>();
    const loops: string[] = [];
    for (const first of edges) {
      if (used.has(first)) continue;
      const loop: Edge[] = [];
      let edge: Edge | undefined = first;
      while (edge && !used.has(edge)) {
        used.add(edge);
        loop.push(edge);
        edge = outgoing.get(pointKey(edge.end));
      }
      const points = loop.map((current, index) => offsetCorner(loop[(index + loop.length - 1) % loop.length], current, margin));
      loops.push(`M ${points.map(([x, y]) => `${x} ${y}`).join(' L ')} Z`);
    }

    const bottomRuns: TableShape['bottomRuns'] = [];
    for (const row of [...new Set(bottomCells.map(([r]) => r))]) {
      const columns = bottomCells.filter(([r]) => r === row).map(([, col]) => col).sort((a, b) => a - b);
      let start = columns[0];
      let end = start;
      for (const col of [...columns.slice(1), Number.POSITIVE_INFINITY]) {
        if (col === end + 1) { end = col; continue; }
        bottomRuns.push({ x: start + margin, y: row + 1 - margin, width: end + 1 - margin - (start + margin) });
        start = col;
        end = col;
      }
    }
    const lowest = Math.max(...bottomRuns.map((run) => run.y));
    const lowestRuns = bottomRuns.filter((run) => run.y === lowest);
    const left = Math.min(...lowestRuns.map((run) => run.x));
    const right = Math.max(...lowestRuns.map((run) => run.x + run.width));
    shapes.push({ path: loops.join(' '), bottomRuns, legs: [{ x: left + 0.12, y: lowest + 0.005, height: margin - 0.015 }, { x: right - 0.22, y: lowest + 0.005, height: margin - 0.015 }] });
  }
  return shapes;
}
