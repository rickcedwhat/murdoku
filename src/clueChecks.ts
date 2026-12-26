import { z } from 'zod';
import type { Puzzle } from './puzzle';

const common = { source: z.string().trim().min(1), confirmed: z.boolean().default(false) };
export const personCheck = z.discriminatedUnion('kind', [
  z.object({ ...common, kind: z.literal('alone') }),
  z.object({ ...common, kind: z.enum(['row', 'column']), value: z.number().int().positive() }),
]);
export const caseCheck = z.object({
  ...common, kind: z.enum(['emptyRows', 'emptyCols', 'emptyRooms']), value: z.number().int().nonnegative(),
});
export type PersonCheck = z.infer<typeof personCheck>;
export type CaseCheck = z.infer<typeof caseCheck>;
export const checkLabels = {
  row: 'Row from top', column: 'Column from left', alone: 'Alone in area',
  emptyRows: 'Empty rows', emptyCols: 'Empty columns', emptyRooms: 'Empty areas',
};

export function matchesSource(text: string, check?: PersonCheck | CaseCheck | null) {
  return !!text.trim() && text.trim() === check?.source;
}

// Keep unchanged lines through insertion or reordering. Never guess between duplicate lines.
export function editCaseClues(puzzle: Puzzle, text: string): Puzzle {
  const caseClues = text.split('\n');
  if (!puzzle.caseChecks) return { ...puzzle, caseClues };
  const before = puzzle.caseClues.map(line => line.trim());
  const after = caseClues.map(line => line.trim());
  if (before.every((line, i) => line === after[i]) && before.length === after.length) return { ...puzzle, caseClues };
  const caseChecks = after.map((line, i) => {
    const index = before.indexOf(line);
    if (index < 0 || !line) return null;
    const duplicate = before.lastIndexOf(line) !== index || after.indexOf(line) !== after.lastIndexOf(line);
    if (duplicate && (before.length !== after.length || before[i] !== line ||
        before.some((text, j) => (text === line) !== (after[j] === line)))) return null;
    const check = puzzle.caseChecks?.[duplicate ? i : index];
    return check?.source === line ? check : null;
  });
  return { ...puzzle, caseClues, caseChecks };
}

export function confirmedCounts(puzzle: Puzzle) {
  const counts = { ...puzzle.rules };
  const conflicts: string[] = [];
  puzzle.caseClues.forEach((line, i) => {
    const check = puzzle.caseChecks?.[i];
    if (!check?.confirmed || !matchesSource(line, check)) return;
    const previous = counts[check.kind];
    if (previous !== undefined && previous !== check.value) {
      conflicts.push(`Case clue ${i + 1} conflicts with another count for ${checkLabels[check.kind].toLowerCase()}.`);
    } else counts[check.kind] = check.value;
  });
  return { counts, conflicts };
}
