import type { Area } from './puzzle';

export type AreaNames = Record<string, string>;
export const MAX_AREA_NAME = 32;

export function isUnknownArea(area: Area) {
  return /^(?:unknown(?:\s+\d+)?|\?+)$/i.test(area.name.trim());
}

export function areaLabel(area: Area, names?: AreaNames) {
  return names && Object.hasOwn(names, area.id) ? names[area.id] : area.name;
}

// Only offer a pair when the clue itself names both alternatives. The order
// of the names in the clue says nothing about their positions on the map.
export function areaChoices(unknowns: Area[], clues: string[]): string[] {
  if (unknowns.length !== 2) return [];
  for (const clue of clues) {
    const pair = clue.match(/\bwhich is (?:the )?([^.!?,]+?) and which is (?:the )?([^.!?,]+)(?:[.!?]|$)/i);
    if (!pair) continue;
    const names = pair.slice(1).map((name) => name.trim());
    if (names.every((name) => name && name.length <= MAX_AREA_NAME) && names[0] !== names[1]) return names;
  }
  return [];
}

export function nameArea(current: AreaNames | undefined, unknowns: Area[], choices: string[], id: string, value: string): AreaNames | undefined {
  if (!unknowns.some((area) => area.id === id)) return current;
  const name = value.trim().slice(0, MAX_AREA_NAME);
  if (unknowns.length === 2 && choices.length === 2) {
    if (!name) return undefined;
    if (!choices.includes(name)) return current;
    const other = choices[0] === name ? choices[1] : choices[0];
    return Object.fromEntries(unknowns.map((area) => [area.id, area.id === id ? name : other]));
  }
  const next = { ...current };
  if (name) next[id] = name;
  else delete next[id];
  return Object.keys(next).length ? next : undefined;
}

export function pruneAreaNames(names: AreaNames | undefined, areas: Area[]): AreaNames | undefined {
  if (!names || typeof names !== 'object' || Array.isArray(names)) return undefined;
  const valid = areas.filter(isUnknownArea).map(({ id }) => [id, names[id]] as const)
    .filter(([, name]) => typeof name === 'string' && name.trim() && name.length <= MAX_AREA_NAME);
  return valid.length ? Object.fromEntries(valid) : undefined;
}
