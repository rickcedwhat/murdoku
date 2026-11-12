import { describe, expect, it } from 'vitest';
import officeSpace from '../local-cases/48-office-space.json';
import { parsePuzzle, validatePuzzle } from './puzzle';

describe('Office Space book case', () => {
  it('loads the mapped rooms, nine people, and book portraits', () => {
    const puzzle = parsePuzzle(officeSpace);
    expect(validatePuzzle(puzzle)).toEqual([]);
    expect(puzzle.playable).toHaveLength(81);
    expect(puzzle.rooms).toHaveLength(6);
    expect(puzzle.suspects).toHaveLength(9);
    expect(puzzle.suspects.find((person) => person.isVictim)?.name).toBe('Viviana');
    expect(puzzle.caseClues).toEqual(['There was exactly one person on a chair.']);
    expect(puzzle.objectKinds.find((kind) => kind.id === 'carpet')?.canShareCell).toBe(true);
    expect(puzzle.objects.filter((object) => object.cell === '1,7').map((object) => object.kindId).sort()).toEqual(['carpet', 'plant']);
  });
});
