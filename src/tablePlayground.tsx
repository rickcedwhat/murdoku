import { useMemo, useState, type CSSProperties } from 'react';
import { createRoot } from 'react-dom/client';
import { TableLayer } from './TableLayer';
import { newPuzzle, type Cell } from './puzzle';
import { tableShapes } from './tableGeometry';
import './tablePlayground.css';

const cells: Cell[] = Array.from({ length: 9 }, (_, index) => `${Math.floor(index / 3)},${index % 3}` as Cell);

function connected(mask: number): boolean {
  const selected = cells.filter((_, index) => mask & (1 << index));
  if (!selected.length) return false;
  const pending = [selected[0]];
  const seen = new Set<Cell>();
  while (pending.length) {
    const key = pending.pop()!;
    if (seen.has(key)) continue;
    seen.add(key);
    const [row, col] = key.split(',').map(Number);
    for (const neighbor of [`${row - 1},${col}`, `${row + 1},${col}`, `${row},${col - 1}`, `${row},${col + 1}`] as Cell[]) {
      if (selected.includes(neighbor) && !seen.has(neighbor)) pending.push(neighbor);
    }
  }
  return seen.size === selected.length;
}

function normalized(mask: number): string {
  const selected = cells.filter((_, index) => mask & (1 << index)).map((key) => key.split(',').map(Number));
  const minRow = Math.min(...selected.map(([row]) => row));
  const minCol = Math.min(...selected.map(([, col]) => col));
  return selected.map(([row, col]) => `${row - minRow},${col - minCol}`).sort().join('|');
}

const allShapes = (() => {
  const unique = new Set<string>();
  return Array.from({ length: 511 }, (_, index) => index + 1).filter((mask) => {
    if (!connected(mask)) return false;
    const key = normalized(mask);
    if (unique.has(key)) return false;
    unique.add(key);
    return true;
  }).sort((a, b) => bitCount(a) - bitCount(b) || normalized(a).localeCompare(normalized(b)));
})();

function bitCount(mask: number) { return mask.toString(2).replaceAll('0', '').length; }

function Preview({ mask, margin, size, variant }: { mask: number; margin: number; size: number; variant: 'map' | 'diagram' }) {
  const puzzle = useMemo(() => {
    const next = newPuzzle();
    next.rows = 3;
    next.cols = 3;
    next.playable = cells;
    next.rooms = [{ id: 'room', name: 'Room', cells }];
    next.objects = cells.filter((_, index) => mask & (1 << index)).map((cell, index) => ({ id: `table-${index}`, kindId: 'table', cell }));
    return next;
  }, [mask]);
  const shapes = useMemo(() => tableShapes(puzzle, margin), [puzzle, margin]);
  return <div className={`playground-grid ${variant}`} style={{ '--cell-size': `${size}px` } as CSSProperties}>
    {cells.map((key, index) => <span className="playground-cell" key={key}>{variant === 'diagram' && mask & (1 << index) ? <span className="playground-slash" /> : null}</span>)}
    <TableLayer shapes={shapes} rows={3} cols={3} className="playground-table-layer" />
  </div>;
}

function App() {
  const [mask, setMask] = useState((1 << 2) | (1 << 4) | (1 << 5));
  const [margin, setMargin] = useState(0.085);
  const [countFilter, setCountFilter] = useState(0);
  const [page, setPage] = useState(0);
  const filtered = allShapes.filter((shape) => !countFilter || bitCount(shape) === countFilter);
  const pages = Math.max(1, Math.ceil(filtered.length / 24));
  return <main className="playground">
    <header><a href="/">← Back to Murdoku</a><h1>Table playground</h1><p>Try every connected table shape that fits in 3 × 3 cells. The map and diagram below use the game’s table renderer.</p></header>
    <section className="playground-panel">
      <div className="playground-controls">
        <div><h2>Build a table</h2><p>Click tiles to add or remove them.</p><div className="playground-picker">{cells.map((key, index) => <button key={key} type="button" className={mask & (1 << index) ? 'selected' : ''} aria-label={`Row ${Math.floor(index / 3) + 1}, column ${index % 3 + 1}`} aria-pressed={!!(mask & (1 << index))} onClick={() => setMask((current) => current ^ (1 << index))} />)}</div></div>
        <label>Edge gap: {Math.round(margin * 100)}% of a cell<input type="range" min="0.04" max="0.14" step="0.005" value={margin} onChange={(event) => setMargin(Number(event.target.value))} /></label>
      </div>
      <div className="playground-previews"><div><h2>Map · 78 px cells</h2><Preview mask={mask} margin={margin} size={78} variant="map" /></div><div><h2>Diagram overlay · 44 px cells</h2><Preview mask={mask} margin={margin} size={44} variant="diagram" /></div></div>
    </section>
    <section className="playground-panel"><div className="gallery-heading"><div><h2>All shapes</h2><p>{filtered.length} connected shapes · rotations and reflections included</p></div><label>Tiles <select value={countFilter} onChange={(event) => { setCountFilter(Number(event.target.value)); setPage(0); }}><option value={0}>All</option>{Array.from({ length: 9 }, (_, index) => <option key={index + 1} value={index + 1}>{index + 1}</option>)}</select></label></div>
      <div className="shape-gallery">{filtered.slice(page * 24, (page + 1) * 24).map((shape) => <button key={normalized(shape)} type="button" className={shape === mask ? 'active' : ''} aria-label={`${bitCount(shape)} tile table: ${normalized(shape)}`} onClick={() => setMask(shape)}><span className="shape-mini">{cells.map((key, index) => <span key={key} className={shape & (1 << index) ? 'filled' : ''} />)}</span><small>{bitCount(shape)} tiles</small></button>)}</div>
      <div className="gallery-pages"><button type="button" disabled={page === 0} onClick={() => setPage(page - 1)}>Previous</button><span>Page {page + 1} of {pages}</span><button type="button" disabled={page + 1 >= pages} onClick={() => setPage(page + 1)}>Next</button></div>
    </section>
  </main>;
}

createRoot(document.getElementById('root')!).render(<App />);
