import { checkLabels, matchesSource, type CaseCheck, type PersonCheck } from './clueChecks';
import { playAreas, type Puzzle } from './puzzle';

type Props = { puzzle: Puzzle; onChange: (puzzle: Puzzle) => void } &
  ({ person: Puzzle['suspects'][number] } | { line: number });

export function ClueCheckEditor(props: Props) {
  const { puzzle, onChange } = props;
  const person = 'person' in props ? props.person : undefined;
  const line = 'line' in props ? props.line : -1;
  const owner = person?.name ?? `Case clue ${line + 1}`;
  const source = (person ? person.clue : puzzle.caseClues[line]).trim();
  if (!source) return null;
  const saved = person ? person.clueCheck : puzzle.caseChecks?.[line];
  const check = matchesSource(source, saved) ? saved : undefined;
  const options = person ? ['row', 'column', 'alone'] as const : ['emptyRows', 'emptyCols', 'emptyRooms'] as const;
  const limit = check?.kind === 'emptyRooms' ? playAreas(puzzle).length
    : check?.kind === 'column' || check?.kind === 'emptyCols' ? puzzle.cols : puzzle.rows;

  function change(kind: string, value = person ? 1 : 0, confirmed = false) {
    if (person) {
      const clueCheck: PersonCheck | undefined = kind === 'alone' ? { source, confirmed, kind }
        : kind === 'row' || kind === 'column' ? { source, confirmed, kind, value } : undefined;
      onChange({ ...puzzle, suspects: puzzle.suspects.map(p => p.id === person.id ? { ...p, clueCheck } : p) });
    } else {
      const next: CaseCheck | null = kind === 'emptyRows' || kind === 'emptyCols' || kind === 'emptyRooms'
        ? { source, confirmed, kind, value } : null;
      onChange({ ...puzzle, caseChecks: puzzle.caseClues.map((_, i) => i === line ? next : puzzle.caseChecks?.[i] ?? null) });
    }
  }

  return <details className="clue-check">
    <summary>{person ? 'Placement check' : owner} · {check
      ? `${checkLabels[check.kind]}${check.kind === 'alone' ? '' : ' ' + check.value} (${check.confirmed ? 'confirmed' : 'draft'})`
      : 'Text only'}</summary>
    {!person && <p>{source}</p>}
    <div className="clue-fields">
      <select aria-label={owner + ' interpretation'} value={check?.kind ?? ''} onChange={e => change(e.target.value)}>
        <option value="">Text only</option>
        {options.map(kind => <option key={kind} value={kind}>{checkLabels[kind]}</option>)}
      </select>
      {check && check.kind !== 'alone' && <select aria-label={owner + ' exact value'} value={check.value}
        onChange={e => change(check.kind, Number(e.target.value))}>
        {check.value > limit && <option disabled value={check.value}>{check.value} (outside grid)</option>}
        {Array.from({ length: limit + (person ? 0 : 1) }, (_, i) => i + (person ? 1 : 0))
          .map(n => <option key={n}>{n}</option>)}
      </select>}
    </div>
    {check && <label className="checkbox-label"><input type="checkbox" checked={check.confirmed}
      onChange={e => change(check.kind, check.kind === 'alone' ? 0 : check.value, e.target.checked)} />
      Confirm and check {person ? 'placements' : 'the completed board'}</label>}
  </details>;
}
