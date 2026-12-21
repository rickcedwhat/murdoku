import { useMemo } from 'react';
import { ShipLayer } from './ShipLayer';
import { ObjectMark } from './ObjectMark';
import { cell, coordinates, objectCells, isAtSea, playAreas, type Cell, type Puzzle, type WallSide } from './puzzle';

export const ROOM_COLORS = ['#d9e9df', '#f5e5cd', '#dce7f2', '#eadff0', '#f4deda', '#e8ebd6', '#e5dfea', '#dbece9'];
export const DIAGRAM_ROOM_COLORS = ['#6f9f7f', '#c49a5a', '#6f91b5', '#9a79ad', '#c07a6c', '#9aa46a', '#8a7aa8', '#5f9a90'];

export function CaseMap({
  puzzle,
  selectedCell,
  selectedCells,
  onCell,
}: {
  puzzle: Puzzle;
  selectedCell?: Cell | null;
  selectedCells?: Cell[];
  onCell?: (key: Cell, event: { shiftKey: boolean }) => void;
}) {
  const selected = useMemo(() => {
    const set = new Set<string>(selectedCells ?? []);
    if (selectedCell) set.add(selectedCell);
    return set;
  }, [selectedCell, selectedCells]);
  const playable = useMemo(() => new Set(puzzle.playable), [puzzle.playable]);
  const areas = useMemo(() => playAreas(puzzle), [puzzle]);
  const roomByCell = useMemo(() => {
    const byCell = new Map<string, number>();
    areas.forEach((room, index) => room.cells.forEach((key) => byCell.set(key, index)));
    return byCell;
  }, [areas]);
  const roomLabels = useMemo(() => {
    const labels = new Map<string, string>();
    for (const room of areas) {
      const anchor = [...room.cells].sort((left, right) => {
        const [lr, lc] = coordinates(left);
        const [rr, rc] = coordinates(right);
        return lr - rr || lc - rc;
      })[0];
      if (anchor) labels.set(anchor, room.name);
    }
    return labels;
  }, [areas]);
  const floorObjectsByCell = useMemo(
    () => new Map(puzzle.objects.filter((object) => !object.side).flatMap((object) => objectCells(puzzle, object).map((key) => [key, object] as const))),
    [puzzle],
  );
  const wallObjectsByCell = useMemo(() => {
    const byCell = new Map<string, Puzzle['objects']>();
    for (const object of puzzle.objects.filter((item) => item.side)) {
      byCell.set(object.cell, [...(byCell.get(object.cell) ?? []), object]);
    }
    return byCell;
  }, [puzzle.objects]);
  const kindById = useMemo(() => new Map(puzzle.objectKinds.map((kind) => [kind.id, kind])), [puzzle.objectKinds]);

  return (
    <div className="board-scroll">
      <div className="board" style={{ gridTemplateColumns: `repeat(${puzzle.cols}, minmax(42px, 1fr))` }}>
        <ShipLayer puzzle={puzzle} />
        {Array.from({ length: puzzle.rows * puzzle.cols }, (_, index) => {
          const row = Math.floor(index / puzzle.cols);
          const col = index % puzzle.cols;
          const key = cell(row, col);
          const isPlayable = playable.has(key);
          const roomIndex = roomByCell.get(key);
          const room = roomIndex === undefined ? undefined : areas[roomIndex];
          const floorObject = floorObjectsByCell.get(key);
          const floorKind = floorObject && kindById.get(floorObject.kindId);
          const bedCells = floorObject?.bedDirection ? objectCells(puzzle, floorObject) : [];
          const bedPart = bedCells.length === 2
            ? (bedCells.map(coordinates).sort((a, b) => a[0] - b[0] || a[1] - b[1])[0].join(',') === key ? 'first' : 'second')
            : undefined;
          const bedAxis = bedCells.length === 2 && coordinates(bedCells[0])[0] !== coordinates(bedCells[1])[0] ? 'vertical' : 'horizontal';
          const connections = floorObject && (['N', 'E', 'S', 'W'] as const).filter((side) => {
            const adjacent = side === 'N' ? cell(row - 1, col) : side === 'S' ? cell(row + 1, col) : side === 'E' ? cell(row, col + 1) : cell(row, col - 1);
            return floorObjectsByCell.get(adjacent)?.kindId === floorObject.kindId && roomByCell.get(adjacent) === roomIndex;
          });
          const wallObjects = wallObjectsByCell.get(key) ?? [];
          const roomWalls = isPlayable && roomIndex !== undefined ? {
            top: row === 0 || roomByCell.get(cell(row - 1, col)) !== roomIndex,
            left: col === 0 || roomByCell.get(cell(row, col - 1)) !== roomIndex,
            bottom: row === puzzle.rows - 1 || !playable.has(cell(row + 1, col)),
            right: col === puzzle.cols - 1 || !playable.has(cell(row, col + 1)),
          } : null;
          return (
            <div
              key={key}
              data-cell={key}
              className={`cell ${isPlayable ? '' : 'outside'} ${selected.has(key) ? 'room-selected' : ''} ${floorKind?.art === 'table' || floorKind?.art === 'carpet' || floorKind?.art === 'bed' || bedPart ? 'tile-board-cell' : ''} ${bedPart === 'first' ? 'bed-anchor' : ''}`}
              style={isPlayable && roomIndex !== undefined ? { backgroundColor: room && isAtSea(room) ? 'transparent' : ROOM_COLORS[roomIndex % ROOM_COLORS.length] } : undefined}
              role={onCell ? 'button' : undefined}
              tabIndex={onCell ? 0 : undefined}
              aria-pressed={onCell ? selected.has(key) : undefined}
              aria-label={`Row ${row + 1}, column ${col + 1}${room ? `, ${room.name}` : ''}${floorKind ? `, ${floorKind.name}` : ''}`}
              onMouseDown={(event) => {
                if (event.shiftKey) event.preventDefault();
              }}
              onClick={(event) => {
                event.preventDefault();
                onCell?.(key, { shiftKey: event.shiftKey });
              }}
              onKeyDown={(event) => {
                if (onCell && (event.key === 'Enter' || event.key === ' ')) {
                  event.preventDefault();
                  onCell(key, { shiftKey: event.shiftKey });
                }
              }}
            >
              {isPlayable && <>
                {roomWalls?.top && <span className="room-wall room-wall-top" aria-hidden="true" />}
                {roomWalls?.left && <span className="room-wall room-wall-left" aria-hidden="true" />}
                {roomWalls?.bottom && <span className="room-wall room-wall-bottom" aria-hidden="true" />}
                {roomWalls?.right && <span className="room-wall room-wall-right" aria-hidden="true" />}
                {roomLabels.has(key) && <span className="cell-room label-top">{roomLabels.get(key)}</span>}
                {floorKind && <span className={`cell-object ${floorKind.art === 'table' || floorKind.art === 'carpet' || floorKind.art === 'bed' || bedPart ? 'tile-cell-object' : ''}`} title={floorKind.name}><ObjectMark kind={floorKind} connections={connections as WallSide[]} bedPart={bedPart} bedAxis={bedAxis} bedReverse={floorObject?.bedDirection === 'W' || floorObject?.bedDirection === 'N'} /></span>}
                {wallObjects.map((object) => {
                  const wallKind = kindById.get(object.kindId);
                  return wallKind && <ObjectMark key={object.id} kind={wallKind} className={`wall-object wall-${object.side?.toLowerCase()}`} />;
                })}
              </>}
            </div>
          );
        })}
      </div>
    </div>
  );
}
