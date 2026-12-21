import type { TableShape } from './tableGeometry';

export function TableLayer({ shapes, rows, cols, className }: { shapes: TableShape[]; rows: number; cols: number; className: string }) {
  if (!shapes.length) return null;
  return <svg className={className} viewBox={`0 0 ${cols} ${rows}`} preserveAspectRatio="none" aria-hidden="true">
    {shapes.map((shape, index) => <g key={index}>
      <path d={shape.path} fill="#baa5c2" fillRule="evenodd" stroke="#544552" strokeWidth="0.027" strokeLinejoin="round" />
      {shape.bottomRuns.map((run, runIndex) => <path key={runIndex} d={`M ${run.x} ${run.y} H ${run.x + run.width}`} fill="none" stroke="#493c49" strokeWidth="0.042" />)}
      {shape.legs.map((leg, legIndex) => <rect key={legIndex} x={leg.x} y={leg.y} width="0.1" height={leg.height} rx="0.012" fill="#786178" stroke="#40353f" strokeWidth="0.014" />)}
    </g>)}
  </svg>;
}
