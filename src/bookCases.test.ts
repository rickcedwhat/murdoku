import { describe, expect, it } from 'vitest';
import { answerKeyFor, checkAnswer } from './answerCheck';
import { createDemo } from './demo';
import { parsePuzzle, validatePuzzle, type Placement } from './puzzle';

describe('original starter case', () => {
  it('plays and verifies after a save without any local book files', async () => {
    const puzzle = parsePuzzle(JSON.parse(JSON.stringify(createDemo())));
    expect(validatePuzzle(puzzle)).toEqual([]);
    const placements: Placement[] = [
      { suspectId: 'ada', cell: '0,1' }, { suspectId: 'bo', cell: '1,3' },
      { suspectId: 'cleo', cell: '2,0' }, { suspectId: 'val', cell: '3,2' },
    ];
    expect(await checkAnswer(puzzle, placements)).toBe(true);
    puzzle.id = crypto.randomUUID(); // Import as a separate library entry.
    expect(await checkAnswer(puzzle, placements)).toBe(true);
    expect(await checkAnswer(puzzle, placements.map((p, i) => ({ ...p, cell: placements[3 - i].cell })))).toBe(false);
    puzzle.suspects[0].clue = 'A different clue';
    expect(answerKeyFor(puzzle)).toBeUndefined();
  });
});
