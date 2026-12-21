import { describe, expect, it } from 'vitest';
import { canonicalKind, spriteForKind } from './objectAssets';

describe('object assets', () => {
  it('reuses a saved horse asset for later horse kinds', () => {
    expect(canonicalKind('Horses')).toBe('horse');
    expect(spriteForKind({ id: 'horse', name: 'Horse', art: 'custom' })).toBe('/objects/medieval-horse.png');
    expect(spriteForKind({ id: 'crate', name: 'Crate', art: 'custom' })).toBe('/objects/library/crate.svg');
  });

  it('provides reusable map marks for all pirate objects', () => {
    for (const id of ['raft', 'hammock', 'blood', 'tree', 'cannon', 'barrel', 'chest', 'rope', 'crate', 'shark', 'boulder']) {
      expect(spriteForKind({ id, name: id, art: 'custom' })).toMatch(/^\/objects\//);
    }
  });

  it('keeps built-in furniture on its own artwork', () => {
    expect(spriteForKind({ id: 'chair', name: 'Chair', art: 'chair' })).toBeUndefined();
    expect(spriteForKind({ id: 'plant', name: 'Plant', art: 'plant' })).toBeUndefined();
  });

  it('uses a saved shelf asset even when the kind was mapped to bookcase art', () => {
    expect(spriteForKind({ id: 'shelf', name: 'Shelf', art: 'bookcase' })).toBe('/objects/wild-west-shelf.svg');
  });
});
