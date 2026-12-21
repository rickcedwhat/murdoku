import { useEffect, useState } from 'react';

export type AssetKind = {
  id: string;
  name: string;
  art: string;
  sprite?: string;
  onWall?: boolean;
};

const ALIASES: Record<string, string> = {
  horses: 'horse',
  crates: 'crate',
  box: 'crate',
  boxes: 'crate',
  cacti: 'cactus',
  cactuses: 'cactus',
  shelves: 'shelf',
  bookshelf: 'shelf',
  bookshelves: 'shelf',
  bushes: 'bush',
  shrubs: 'shrub',
  trees: 'tree',
  barrels: 'barrel',
  sacks: 'sack',
  rocks: 'rock',
  boulders: 'boulder',
  statues: 'statue',
  coffins: 'coffin',
  tombstones: 'tombstone',
  pianos: 'piano',
  registers: 'register',
  'cash-register': 'register',
  'weapon-rack': 'weapons-rack',
  'weapons-racks': 'weapons-rack',
  'hay-bale': 'hay',
  'bale-of-hay': 'hay',
  'mud-puddle': 'mud',
  'fish-pot': 'cauldron',
  'alchemy-table': 'alchemy',
  'coal-pile': 'coal',
};

const SEED: Record<string, string> = {
  'raft': '/objects/pirate-raft.png',
  'blood': '/objects/library/blood.svg',
  'hammock': '/objects/pirate-hammock.svg',
  'cannon': '/objects/pirate-cannon.png',
  'chest': '/objects/egypt-chest.png',
  'rope': '/objects/pirate-rope.svg',
  'shark': '/objects/pirate-shark.svg',
  'palm-tree': '/objects/pirate-palm-tree.png',
  horse: '/objects/medieval-horse.png',
  cactus: '/objects/wild-west-cactus.svg',
  shelf: '/objects/wild-west-shelf.svg',
  barrel: '/objects/medieval-barrel.svg',
  sack: '/objects/wild-west-sack.svg',
  safe: '/objects/wild-west-safe.svg',
  tombstone: '/objects/wild-west-tombstone.svg',
  bush: '/objects/wild-west-bush.svg',
  coffin: '/objects/wild-west-coffin.svg',
  buffalo: '/objects/wild-west-buffalo.svg',
  carriage: '/objects/wild-west-carriage.svg',
  ox: '/objects/wild-west-ox.svg',
  hay: '/objects/wild-west-hay.svg',
  campfire: '/objects/wild-west-campfire.svg',
  dynamite: '/objects/wild-west-dynamite.svg',
  coal: '/objects/wild-west-coal.svg',
  tracks: '/objects/wild-west-tracks.svg',
  shovel: '/objects/wild-west-shovel.svg',
  piano: '/objects/wild-west-piano.png',
  cow: '/objects/medieval-cow.svg',
  pig: '/objects/medieval-pig.svg',
  boar: '/objects/medieval-boar.png',
  jar: '/objects/medieval-jar.svg',
  cauldron: '/objects/medieval-jar.svg',
  pot: '/objects/medieval-pot.png',
  statue: '/objects/medieval-statue.png',
  rock: '/objects/medieval-rock.png',
  rubble: '/objects/medieval-rock.png',
  well: '/objects/medieval-well.svg',
  house: '/objects/medieval-house.svg',
  catapult: '/objects/medieval-catapult.svg',
  mud: '/objects/medieval-mud.svg',
  alchemy: '/objects/medieval-alchemy.svg',
  'time-machine': '/objects/medieval-time-machine.svg',
  waterwheel: '/objects/medieval-waterwheel.png',
  'weapons-rack': '/objects/weapons-rack.png',
  crate: '/objects/library/crate.svg',
  tree: '/objects/library/tree.svg',
  shrub: '/objects/library/shrub.svg',
  boulder: '/objects/library/boulder.svg',
  register: '/objects/library/register.svg',
};

const BUILTIN_ART = new Set(['chair', 'bed', 'carpet', 'desk', 'table', 'tv', 'plant', 'bookcase', 'bar']);
const BUILTIN_IDS = new Set(['chair', 'bed', 'carpet', 'desk', 'table', 'tv', 'plant', 'bookcase', 'window', 'door']);
const MAPPED_CUSTOM = new Set(['shelf', 'bush', 'shrub']);

let catalog: Record<string, string> = { ...SEED };
const listeners = new Set<() => void>();

export function canonicalKind(value: string): string {
  const text = value.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
  return ALIASES[text] ?? text;
}

export function catalogSprite(kind: AssetKind): string | undefined {
  for (const key of [canonicalKind(kind.id), canonicalKind(kind.name)]) {
    if (key && catalog[key]) return catalog[key];
  }
  return undefined;
}

export function spriteForKind(kind: AssetKind): string | undefined {
  if (kind.onWall) return undefined;
  if (kind.sprite?.startsWith('/objects/')) return kind.sprite;
  const id = canonicalKind(kind.id);
  const name = canonicalKind(kind.name);
  if (BUILTIN_IDS.has(id) && BUILTIN_ART.has(kind.art)) return undefined;
  if (BUILTIN_ART.has(kind.art) && !MAPPED_CUSTOM.has(id) && !MAPPED_CUSTOM.has(name) && kind.art !== 'custom') return undefined;
  return catalogSprite(kind);
}

function notify() {
  for (const listener of listeners) listener();
}

export async function loadAssetCatalog(): Promise<void> {
  const sources = ['/objects/library/catalog.json', '/authoring-api/assets'];
  for (const source of sources) {
    try {
      const response = await fetch(source);
      if (!response.ok) continue;
      const payload = await response.json() as { assets?: Record<string, string | { sprite?: string }> };
      if (!payload.assets) continue;
      const next = { ...catalog };
      for (const [kind, value] of Object.entries(payload.assets)) {
        const sprite = typeof value === 'string' ? value : value?.sprite;
        if (sprite?.startsWith('/objects/')) next[canonicalKind(kind)] = sprite;
      }
      catalog = next;
      notify();
    } catch {
      /* Keep the seeded catalog when a source is unavailable. */
    }
  }
}

export function useAssetCatalog(): void {
  const [, setTick] = useState(0);
  useEffect(() => {
    const listener = () => setTick((value) => value + 1);
    listeners.add(listener);
    void loadAssetCatalog();
    return () => { listeners.delete(listener); };
  }, []);
}

if (typeof window !== 'undefined') void loadAssetCatalog();
