import { useState } from 'react';
import type { Puzzle, WallSide } from './puzzle';
import { catalogSprite, spriteForKind, useAssetCatalog } from './objectAssets';

type Kind = Puzzle['objectKinds'][number];
const images = new Set(['chair', 'desk', 'tv', 'plant']);

function SpriteMark({ kind, src, className }: { kind: Kind; src: string; className: string }) {
  const [failed, setFailed] = useState<string[]>([]);
  const fallback = catalogSprite(kind);
  const candidates = [src, fallback].filter((item, index, list): item is string => !!item && list.indexOf(item) === index);
  const current = candidates.find((item) => !failed.includes(item));
  if (!current) return <span aria-hidden="true" className={`object-custom ${className}`}>{kind.name.trim().slice(0, 1).toUpperCase() || '?'}</span>;
  return <img aria-hidden="true" draggable={false} className={`object-image ${className}`} src={current} alt="" onError={() => setFailed((items) => items.includes(current) ? items : [...items, current])} />;
}

export function ObjectMark({ kind, className = '', connections = [], bedPart, bedAxis = 'horizontal', bedReverse = false }: { kind: Kind; className?: string; connections?: WallSide[]; bedPart?: 'first' | 'second'; bedAxis?: 'horizontal' | 'vertical'; bedReverse?: boolean }) {
  useAssetCatalog();
  const sprite = spriteForKind(kind);
  if (bedPart === 'second') return null;
  if (bedPart === 'first') {
    if (sprite) {
      return <img aria-hidden="true" draggable={false} className={`object-image object-span-full span-${bedAxis} ${bedReverse ? 'span-reverse' : ''} ${className}`} src={sprite} alt="" />;
    }
    if (kind.art === 'bed') {
      return <span aria-hidden="true" className={`object-bed-full bed-${bedAxis} ${bedReverse ? 'bed-reverse' : ''} ${className}`} />;
    }
  }
  if (kind.art === 'table' || kind.art === 'carpet') return <span aria-hidden="true" className={`object-tile tile-${kind.art} ${connections.map((side) => `joined-${side.toLowerCase()}`).join(' ')} ${className}`} />;
  if (sprite) return <SpriteMark kind={kind} src={sprite} className={className} />;
  if (images.has(kind.art)) return <img aria-hidden="true" draggable={false} className={`object-image ${className}`} src={`/objects/${kind.art}-map.svg?v=3`} alt="" />;
  if (kind.art === 'bed') return <img aria-hidden="true" draggable={false} className={`object-image ${className}`} src="/objects/bed-map-vertical.svg?v=3" alt="" />;
  if (kind.art === 'bookcase') return <img aria-hidden="true" draggable={false} className={`object-image ${className}`} src="/objects/bookcase-front.svg?v=3" alt="" />;
  if (kind.art === 'bar') return <span aria-hidden="true" className={`object-bar ${className}`} />;
  return <span aria-hidden="true" className={`object-custom ${className}`}>{kind.name.trim().slice(0, 1).toUpperCase() || '?'}</span>;
}
