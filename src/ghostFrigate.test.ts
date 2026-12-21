import { describe, expect, it } from 'vitest';
import { answerSignature, checkAnswer, hashAnswer } from './answerCheck';
import { activeHypothesis, changeDeduction, createHypothesis, encodeBranchWorkspace, newBranchWorkspace,
  parseBranchWorkspace, reconcileBranches, redoDeduction, sameDeductions, switchHypothesis, toggleGhostExclusion, undoDeduction } from './branches';
import { cell, ghostFrigateOptions, newPuzzle, parsePuzzle, playAreas } from './puzzle';

function sea() {
  const puzzle = newPuzzle();
  puzzle.rules.ghostFrigate = true;
  puzzle.rooms[0].terrain = 'water';
  return parsePuzzle(puzzle);
}

describe('Ghost Frigate', () => {
  it('remembers ruled-out positions per branch independently of the ship position', () => {
    const puzzle = sea();
    const start = newBranchWorkspace({ placements: [], notes: {}, ghostAnchor: '1,0' });
    const marked = toggleGhostExclusion(start, '0,0');
    expect(activeHypothesis(marked).present.ghostAnchor).toBe('1,0');
    expect(sameDeductions(activeHypothesis(start).present, activeHypothesis(marked).present)).toBe(false);
    let branch = toggleGhostExclusion(createHypothesis(marked), '1,0');
    expect(activeHypothesis(branch).present.ghostAnchor).toBe('1,0');
    branch = toggleGhostExclusion(branch, '0,0');
    const loaded = parseBranchWorkspace(JSON.parse(JSON.stringify(encodeBranchWorkspace(branch))), puzzle, { placements: [], notes: {} });
    expect(activeHypothesis(loaded).present).toMatchObject({ ghostAnchor: '1,0', excludedAnchors: ['1,0'] });
    expect(activeHypothesis(undoDeduction(loaded)).present.excludedAnchors).toEqual(['0,0', '1,0']);
    expect(activeHypothesis(switchHypothesis(loaded, 'main')).present.excludedAnchors).toEqual(['0,0']);
    const restored = activeHypothesis(toggleGhostExclusion(loaded, '1,0')).present;
    expect(restored.excludedAnchors).toBeUndefined();
    expect(restored.ghostAnchor).toBe('1,0');
  });

  it('can try a ruled-out position and undo the move without losing the mark', () => {
    const marked = toggleGhostExclusion(newBranchWorkspace(), '0,0');
    const trial = changeDeduction(marked, (s) => ({ ...s, ghostAnchor: '0,0' }));
    const saved = JSON.parse(JSON.stringify(encodeBranchWorkspace(trial)));
    const loaded = parseBranchWorkspace(saved, sea(), { placements: [], notes: {} });
    expect(activeHypothesis(loaded).present).toMatchObject({ ghostAnchor: '0,0', excludedAnchors: ['0,0'] });
    const previous = activeHypothesis(undoDeduction(loaded)).present;
    expect(previous.ghostAnchor).toBeUndefined();
    expect(previous.excludedAnchors).toEqual(['0,0']);
  });

  it('only offers horizontal decks clear of rocks, land and other ships', () => {
    const puzzle = sea();
    puzzle.rooms[0].cells = puzzle.playable.filter((key) => key !== '0,0');
    puzzle.rooms.push({ id: 'shore', name: 'Shore', cells: ['0,0'] });
    puzzle.objects.push({ id: 'rock', kindId: 'boulder', cell: '2,2' });
    puzzle.ships.push({ id: 'boat', type: 'sloop', orientation: 'vertical', cells: ['4,5', '5,5'] });
    const options = ghostFrigateOptions(puzzle);
    expect(options.has('0,0')).toBe(false);
    expect(options.has('1,1')).toBe(false);
    expect(options.has('3,3')).toBe(false);
    expect(options.has('4,4')).toBe(false);
    const deck = options.get('0,1')!;
    expect(deck.cells).toEqual(['0,1', '0,2', '0,3', '1,1', '1,2', '1,3']);
    const areas = playAreas({ ...puzzle, ships: [...puzzle.ships, deck] });
    expect(areas.find((area) => area.name === 'Water')?.cells).toHaveLength(27);
    expect(areas.find((area) => area.name === 'Ghost Frigate')?.cells).toEqual(deck.cells);
    expect(puzzle.ships).toHaveLength(1);
    expect(ghostFrigateOptions(newPuzzle()).size).toBe(0);
  });

  it('keeps each trial with its branch through save, clear, undo and redo', () => {
    const puzzle = sea();
    let work = newBranchWorkspace();
    work = changeDeduction(work, (s) => ({ ...s, ghostAnchor: '0,0' }));
    work = createHypothesis(work);
    work = changeDeduction(work, (s) => ({ ...s, ghostAnchor: '1,0' }));
    work = changeDeduction(work, (s) => ({ ...s, ghostAnchor: undefined }));
    const saved = JSON.parse(JSON.stringify(encodeBranchWorkspace(work)));
    const loaded = parseBranchWorkspace(saved, puzzle, { notes: {}, placements: [] });
    const previous = undoDeduction(loaded);
    const main = activeHypothesis(switchHypothesis(loaded, 'main')).present;
    expect(main.ghostAnchor).toBe('0,0');
    expect(activeHypothesis(previous).present.ghostAnchor).toBe('1,0');
    expect(sameDeductions(main, activeHypothesis(previous).present)).toBe(false);
    expect(activeHypothesis(redoDeduction(previous)).present.ghostAnchor).toBeUndefined();
    puzzle.objects.push({ id: 'rock', kindId: 'boulder', cell: '2,0' });
    expect(activeHypothesis(reconcileBranches(previous, puzzle)).present.ghostAnchor).toBeUndefined();
  });

  it('requires the correct ship position even with every person in place', async () => {
    const p = sea();
    const placements = p.suspects.map((s, i) => ({ suspectId: s.id, cell: cell(i, i) }));
    const key = await hashAnswer(answerSignature(p, placements) + '|outlaws=|ghostFrigate=1,1');
    expect(await checkAnswer(p, placements, key)).toBe(false);
    expect(await checkAnswer(p, placements, key, {}, '0,0')).toBe(false);
    expect(await checkAnswer(p, placements, key, {}, '1,1')).toBe(true);
  });
});
