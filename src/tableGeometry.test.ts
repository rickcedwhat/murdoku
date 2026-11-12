import { describe, expect, it } from 'vitest';
import { newPuzzle, type Cell } from './puzzle';
import { tableShapes } from './tableGeometry';

describe('joined table outlines', () => {
  it.each([
    ['upper left', ['0,0', '1,0', '1,1']],
    ['upper right', ['0,1', '1,0', '1,1']],
    ['lower left', ['0,0', '0,1', '1,0']],
    ['lower right', ['0,0', '0,1', '1,1']],
  ] as [string, Cell[]][])('draws the %s L-shaped table as one outline', (_name, cells) => {
    const puzzle = newPuzzle();
    puzzle.objects = cells.map((cell, index) => ({ id: `table-${index}`, kindId: 'table', cell }));
    const shapes = tableShapes(puzzle);
    expect(shapes).toHaveLength(1);
    expect(shapes[0].path.match(/M /g)).toHaveLength(1);
    expect(shapes[0].path.match(/ L /g)).toHaveLength(7);
    expect(shapes[0].bottomRuns.length).toBeGreaterThan(0);
    expect(shapes[0].legs).toHaveLength(2);
  });

  it('traces every connected shape within a 3 by 3 grid and keeps feet inside the cells', () => {
    const keys = Array.from({ length: 9 }, (_, index) => `${Math.floor(index / 3)},${index % 3}` as Cell);
    for (let mask = 1; mask < 512; mask++) {
      const selected = keys.filter((_, index) => mask & (1 << index));
      const seen = new Set<Cell>();
      const pending = [selected[0]];
      while (pending.length) {
        const key = pending.pop()!;
        if (seen.has(key)) continue;
        seen.add(key);
        const [row, col] = key.split(',').map(Number);
        for (const neighbor of [`${row - 1},${col}`, `${row + 1},${col}`, `${row},${col - 1}`, `${row},${col + 1}`] as Cell[]) {
          if (selected.includes(neighbor) && !seen.has(neighbor)) pending.push(neighbor);
        }
      }
      if (seen.size !== selected.length) continue;
      const puzzle = newPuzzle();
      puzzle.objects = selected.map((cell, index) => ({ id: `table-${index}`, kindId: 'table', cell }));
      const [shape] = tableShapes(puzzle);
      expect(shape, `mask ${mask}`).toBeDefined();
      const boundaryEdges = selected.reduce((total, cell) => {
        const [row, col] = cell.split(',').map(Number);
        return total + [`${row - 1},${col}`, `${row + 1},${col}`, `${row},${col - 1}`, `${row},${col + 1}`]
          .filter((neighbor) => !selected.includes(neighbor as Cell)).length;
      }, 0);
      expect((shape.path.match(/ L /g)?.length ?? 0) + (shape.path.match(/M /g)?.length ?? 0), `mask ${mask}`).toBe(boundaryEdges);
      expect(shape.legs, `mask ${mask}`).toHaveLength(2);
      const lastRow = Math.max(...selected.map((cell) => Number(cell[0])));
      for (const leg of shape.legs) expect(leg.y + leg.height, `mask ${mask}`).toBeLessThan(lastRow + 1);
    }
  });
});
