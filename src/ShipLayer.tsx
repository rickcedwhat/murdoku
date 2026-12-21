import { isWater, shipBounds, type Puzzle } from './puzzle';

const SHIP_ART = {
  sloop: { horizontal: { x: 7, y: 5, width: 108, height: 118 }, vertical: { x: 2, y: -1, width: 110, height: 120 } },
  frigate: { horizontal: { x: 8, y: 8, width: 116, height: 120 }, vertical: { x: 2, y: -5, width: 116, height: 125 } },
  galleon: { horizontal: { x: 12, y: 11, width: 120, height: 120 }, vertical: { x: 1, y: -3, width: 120, height: 125 } },
} as const;

export function ShipLayer({ puzzle }: { puzzle: Puzzle }) {
  return <div className="ship-layer" aria-hidden="true">
    {puzzle.rooms.filter(isWater).flatMap((room) => room.cells.map((key) => {
      const [row, col] = key.split(',').map(Number);
      return <div key={`water-${key}`} className="water-tile" style={{ left: `${col / puzzle.cols * 100}%`, top: `${row / puzzle.rows * 100}%`, width: `${100 / puzzle.cols}%`, height: `${100 / puzzle.rows}%` }} />;
    }))}
    {puzzle.ships.map((ship) => {
    const bounds = shipBounds(ship);
    if (!bounds?.valid) return null;
    const vertical = ship.orientation === 'vertical';
    const art = SHIP_ART[ship.type][ship.orientation];
    const imageStyle = {
      left: `calc(50% + ${art.x / 58 / bounds.cols * 100}%)`,
      top: `calc(50% + ${art.y / 58 / bounds.rows * 100}%)`,
      width: `${(vertical ? bounds.rows / bounds.cols : 1) * art.width}%`,
      height: `${(vertical ? bounds.cols / bounds.rows : 1) * art.height}%`,
    };
    const ghost = puzzle.rules.ghostFrigate && ship.id === 'ghost-frigate';
    return <div key={ship.id} className={ghost ? 'ship-area ghost-ship' : 'ship-area'} style={{ left: `${bounds.col / puzzle.cols * 100}%`, top: `${bounds.row / puzzle.rows * 100}%`, width: `${bounds.cols / puzzle.cols * 100}%`, height: `${bounds.rows / puzzle.rows * 100}%` }}>
      <img src={`/areas/${ship.type}-v2.png`} alt="" className={`${ship.type} ${vertical ? 'vertical' : ''}`} style={imageStyle} />
    </div>;
  })}</div>;
}
