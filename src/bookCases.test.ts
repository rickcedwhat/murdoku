import { describe, expect, it } from 'vitest';
import collegeDormitory from '../local-cases/46-college-dormitory.json';
import familyReunion from '../local-cases/47-family-reunion.json';
import cabinInTheWoods from '../local-cases/49-cabin-in-the-woods.json';
import dinnerParty from '../local-cases/50-dinner-party.json';
import doomAndGloom from '../local-cases/52-doom-and-gloom.json';
import callCenter from '../local-cases/53-the-call-center.json';
import gardenersHome from '../local-cases/54-the-gardeners-home.json';
import nightclub from '../local-cases/55-the-nightclub.json';
import bakery from '../local-cases/57-the-bakery.json';
import siblingRivalry from '../local-cases/58-sibling-rivalry.json';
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
import scribesWorkshop from '../local-cases/63-the-scribes-workshop.json';
import { parsePuzzle, validatePuzzle } from './puzzle';

describe.each([
  ['The Bakery', bakery, 5, 9],
  ['Sibling Rivalry', siblingRivalry, 6, 9],
  ['A Night at the Opera', nightAtTheOpera, 7, 9],
  ['Summer Hostel', summerHostel, 6, 9],
  ['Beachside Condo', beachsideCondo, 6, 9],
  ['The Hospital', hospital, 5, 9],
  ['Home Sweet Home', homeSweetHome, 7, 9],
  ['Security Clearance', securityClearance, 5, 9],
  ['The Hotel', hotel, 5, 9],
  ["The Judge's Birthday", judgesBirthday, 6, 9],
  ['All-Day Conference', allDayConference, 5, 9],
  ['The Sudoku Murder', sudokuMurder, 9, 9],
  ['Bank Vault', bankVault, 6, 9],
] as const)('%s book case', (_name, caseData, roomCount, suspectCount) => {
  it('loads with the shaded diagram and photographed portraits', () => {
    const puzzle = parsePuzzle(caseData);
    expect(validatePuzzle(puzzle)).toEqual([]);
    expect(puzzle.diagramStyle).toBe('volume2');
    expect(puzzle.rooms).toHaveLength(roomCount);
    expect(puzzle.suspects).toHaveLength(suspectCount);
    expect(puzzle.suspects.every((person) => person.portrait?.endsWith('.jpg'))).toBe(true);
  });
});

describe('The Scribes’ Workshop book case', () => {
  it('loads the four rooms, photographed portraits, glyphs, and cat', () => {
    const puzzle = parsePuzzle(scribesWorkshop);
    expect(validatePuzzle(puzzle)).toEqual([]);
    expect(puzzle.rooms).toHaveLength(4);
    expect(puzzle.suspects).toHaveLength(6);
    expect(puzzle.suspects.every((suspect) => suspect.portrait?.startsWith('/people/egypt-scribes/'))).toBe(true);
    expect(puzzle.cellMarkers).toHaveLength(2);
    expect(puzzle.vertexObjects).toEqual([{ id: 'cat-1', kind: 'cat', vertex: '5,2' }]);
  });
});

describe('College Dormitory book case', () => {
  it('loads as a playable case with separate carpets and wall windows', () => {
    const puzzle = parsePuzzle(collegeDormitory);
    expect(validatePuzzle(puzzle)).toEqual([]);
    expect(puzzle.rooms).toHaveLength(6);
    expect(puzzle.suspects).toHaveLength(9);
    expect(puzzle.objects.filter((object) => object.kindId === 'carpet').length).toBeGreaterThan(1);
    expect(puzzle.objects.filter((object) => object.kindId === 'window')).toHaveLength(3);
  });
});

describe('Doom and Gloom book case', () => {
  it('loads with the six mapped rooms, nine people, and book portraits', () => {
    const puzzle = parsePuzzle(doomAndGloom);
    expect(validatePuzzle(puzzle)).toEqual([]);
    expect(puzzle.rooms).toHaveLength(6);
    expect(puzzle.suspects).toHaveLength(9);
    expect(puzzle.suspects.find((person) => person.isVictim)?.name).toBe('Vin');
    expect(puzzle.suspects.every((person) => person.portrait?.endsWith('.svg'))).toBe(true);
  });
});

describe('Family Reunion book case', () => {
  it('loads as a playable case with all nine people and seven rooms', () => {
    const puzzle = parsePuzzle(familyReunion);
    expect(validatePuzzle(puzzle)).toEqual([]);
    expect(puzzle.rooms).toHaveLength(7);
    expect(puzzle.suspects).toHaveLength(9);
    expect(puzzle.suspects.filter((person) => person.isVictim).map((person) => person.name)).toEqual(['Vladimir']);
  });
});

describe('Cabin in the Woods book case', () => {
  it('loads the cabin, Woods, and both case clues without invalid objects', () => {
    const puzzle = parsePuzzle(cabinInTheWoods);
    expect(validatePuzzle(puzzle)).toEqual([]);
    expect(puzzle.rooms).toHaveLength(6);
    expect(puzzle.playable).toHaveLength(81);
    expect(puzzle.suspects.find((person) => person.isVictim)?.name).toBe('Vin');
    expect(puzzle.caseClues).toHaveLength(2);
    expect(puzzle.objects.filter((object) => object.kindId === 'tree')).toHaveLength(3);
  });
});

describe('Dinner Party book case', () => {
  it('loads the stepped house, nine suspects, and chair clue', () => {
    const puzzle = parsePuzzle(dinnerParty);
    expect(validatePuzzle(puzzle)).toEqual([]);
    expect(puzzle.rooms).toHaveLength(5);
    expect(puzzle.playable).toHaveLength(63);
    expect(puzzle.suspects).toHaveLength(9);
    expect(puzzle.suspects.find((person) => person.isVictim)?.name).toBe('Vijay');
    expect(puzzle.caseClues).toEqual(['At least one person was on a chair.']);
  });
});

describe("The Gardener's Home book case", () => {
  it('loads the full grid, all nine people, and both case clues', () => {
    const puzzle = parsePuzzle(gardenersHome);
    expect(validatePuzzle(puzzle)).toEqual([]);
    expect(puzzle.playable).toHaveLength(81);
    expect(puzzle.rooms).toHaveLength(6);
    expect(puzzle.suspects).toHaveLength(9);
    expect(puzzle.suspects.find((person) => person.isVictim)?.name).toBe('Vincent');
    expect(puzzle.caseClues).toHaveLength(2);
    expect(puzzle.rooms.find((room) => room.name === 'Main Bedroom')?.cells).toContain('4,5');
  });
});

describe('The Nightclub book case', () => {
  it('loads all eight areas, nine people, and the chair-count clue', () => {
    const puzzle = parsePuzzle(nightclub);
    expect(validatePuzzle(puzzle)).toEqual([]);
    expect(puzzle.rooms).toHaveLength(8);
    expect(puzzle.playable).toHaveLength(81);
    expect(puzzle.suspects).toHaveLength(9);
    expect(puzzle.suspects.find((person) => person.isVictim)?.name).toBe('Valerie');
    expect(puzzle.caseClues).toEqual(['Exactly two people were sitting in a chair.']);
    expect(puzzle.objects.filter((object) => object.kindId === 'carpet').length).toBeGreaterThan(1);
  });
});

describe('The Call Center book case', () => {
  it('loads six cubicles, the shared rooms, and both case clues', () => {
    const puzzle = parsePuzzle(callCenter);
    expect(validatePuzzle(puzzle)).toEqual([]);
    expect(puzzle.rooms.filter((room) => room.name.startsWith('Cubicle'))).toHaveLength(6);
    expect(puzzle.playable).toHaveLength(81);
    expect(puzzle.suspects).toHaveLength(9);
    expect(puzzle.suspects.find((person) => person.isVictim)?.name).toBe('Veronica');
    expect(puzzle.caseClues).toHaveLength(2);
  });
});
