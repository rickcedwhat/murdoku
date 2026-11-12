import { describe, expect, it } from 'vitest';
import nightAtTheOpera from '../local-cases/59-a-night-at-the-opera.json';
import summerHostel from '../local-cases/60-summer-hostel.json';
import beachsideCondo from '../local-cases/61-beachside-condo.json';
import hospital from '../local-cases/62-the-hospital.json';
import homeSweetHome from '../local-cases/63-home-sweet-home.json';
import securityClearance from '../local-cases/64-security-clearance.json';
import hotel from '../local-cases/65-the-hotel.json';
import judgesBirthday from '../local-cases/66-the-judges-birthday.json';
import allDayConference from '../local-cases/67-all-day-conference.json';
import sudokuMurder from '../local-cases/68-the-sudoku-murder.json';
import bankVault from '../local-cases/69-bank-vault.json';
import { answerKeyFor, answerSignature, checkAnswer, hashAnswer, openCellsRemaining } from './answerCheck';
import { parsePuzzle, type Placement } from './puzzle';

describe('answer check', () => {
  it('has an answer key for each newly added book case', () => {
    for (const raw of [nightAtTheOpera, summerHostel, beachsideCondo, hospital, homeSweetHome, securityClearance, hotel, judgesBirthday, allDayConference, sudokuMurder, bankVault]) {
      expect(answerKeyFor(parsePuzzle(raw))).toMatch(/^[0-9a-f]{64}$/);
    }
  });

  it('counts open cells until every non-furniture cell has a person or an X', () => {
    const puzzle = parsePuzzle(beachsideCondo);
    const placements: Placement[] = [{ suspectId: 'brad', cell: '2,2' }];
    const open = openCellsRemaining(puzzle, placements, {});
    expect(open).toBe(81 - 1 - puzzle.objects.filter((object) => ['table', 'tv', 'plant'].includes(object.kindId)).length);
    const notes = Object.fromEntries(puzzle.playable.map((key) => [key, { type: 'empty' as const }]));
    expect(openCellsRemaining(puzzle, placements, notes)).toBe(0);
  });

  it('rejects incomplete or incorrect boards', async () => {
    const puzzle = parsePuzzle(beachsideCondo);
    const guess = puzzle.suspects.map((suspect, index) => ({ suspectId: suspect.id, cell: `${index},${index}` as const }));
    expect(await checkAnswer(puzzle, guess.slice(0, 3))).toBe(false);
    expect(await checkAnswer(puzzle, guess)).toBe(false);
  });

  it('builds the same signature regardless of placement order', async () => {
    const puzzle = parsePuzzle(beachsideCondo);
    const placements: Placement[] = [{ suspectId: 'amy', cell: '1,1' }, { suspectId: 'brad', cell: '2,2' }];
    expect(await hashAnswer(answerSignature(puzzle, placements))).toBe(await hashAnswer(answerSignature(puzzle, [...placements].reverse())));
  });
});
