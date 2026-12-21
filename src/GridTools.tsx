import { useLayoutEffect, useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from 'react';
import { coordinates, type Area, type Cell, type Puzzle } from './puzzle';
import type { Deduction } from './branches';
import { suspectLetter, suspectsForInitial } from './suspectLetters';
import { areaChoices, areaLabel, isUnknownArea, MAX_AREA_NAME, nameArea, type AreaNames } from './areaNames';
import { countLetterCells, lineSelected, pencilTargets, selectLine, type Axis, type GridFocus, type summarizeFocus } from './gridFocus';

type Controls = { focus: GridFocus | null; onFocus: (value: GridFocus | null) => void; readOnly: boolean };

export function NumberedGrid({ rows, cols, size, focus, onFocus, readOnly, children }: Controls & {
  rows: number; cols: number; size: number; children: ReactNode;
}) {
  function numbers(axis: Axis, count: number) {
    return <div className={`axis-numbers ${axis}-numbers`}>
      {Array.from({ length: count }, (_, index) => {
        const label = `Highlight ${axis} ${index + 1}`;
        const hint = readOnly ? 'Shift-click to extend' : 'Type a letter to pencil · Shift-click to extend';
        return <button type="button" key={index} aria-label={label} title={label + ' · ' + hint}
          aria-pressed={lineSelected(focus, axis, index)}
          onClick={(event) => onFocus(selectLine(focus, axis, index, event.shiftKey))}>
          {index + 1}
        </button>;
      })}
    </div>;
  }
  return <div className="numbered-grid" style={{ gridTemplateColumns: `26px ${cols * size}px`, gridTemplateRows: `26px ${rows * size}px` }}>
    {numbers('column', cols)}
    {numbers('row', rows)}
    {children}
  </div>;
}

export function FocusTools({ areas, names, ships, focus, onFocus, readOnly, label, summary, letter }: Controls & {
  areas: Area[]; names?: AreaNames; ships: boolean; label?: string; summary: ReturnType<typeof summarizeFocus> | null;
  letter: (id: string) => string;
}) {
  return <div className="grid-focus-tools">
    <select aria-label="Highlight area" value={focus?.type === 'area' ? focus.id : ''}
      onChange={(event) => onFocus(event.target.value ? { type: 'area', id: event.target.value } : null)}>
      <option value="">Highlight area</option>
      {areas.map((area) => <option key={area.id} value={area.id}>{areaLabel(area, names)}</option>)}
    </select>
    {ships && (['sea', 'land'] as const).map((type) =>
      <button key={type} type="button" aria-pressed={focus?.type === type}
        onClick={() => onFocus(focus?.type === type ? null : { type })}>
        {type === 'sea' ? 'At sea' : 'On land'}
      </button>)}
    {summary ? <>
      <span role="status" className="focus-summary">
        <strong>{label}</strong> · <span title="Includes penciled guesses. Excludes Xs, blocked cells, circles and confirmed people.">
          {summary.open} open {summary.open === 1 ? 'cell' : 'cells'}
          {summary.singleOpen && <b> (R{summary.singleOpen[0] + 1} C{summary.singleOpen[1] + 1})</b>}
        </span>
        {summary.confirmed.length > 0 && <> · Confirmed <b>{summary.confirmed.map(letter).join(' ')}</b></>}
        {summary.occupied > 0 && <> · {summary.occupied} circled</>}
        {summary.pencils.length > 0 && <> · Penciled <b>{summary.pencils.map(letter).join(' ').toLowerCase()}</b></>}
      </span>
      <button type="button" onClick={() => onFocus(null)}>Clear highlight</button>
    </> : <span>{readOnly ? 'Select a row, column or area to inspect it.' : 'Select a row, column or area, then type a letter to pencil it.'} Shift-click for a range.</span>}
  </div>;
}

export function CellContext({ cell, puzzle, state, blocked, onClear, onFill }: {
  cell: Cell | null; puzzle: Puzzle; state: Deduction; blocked: boolean;
  onClear: (id: string, cell: Cell) => void; onFill: (cell: Cell, axis: Axis) => void;
}) {
  const counts = useMemo(() => countLetterCells(state), [state]);
  const placed = state.placements.find((item) => item.cell === cell);
  const note = cell ? state.notes[cell] : undefined;
  const guesses = note?.type === 'candidates' ? note : undefined;
  const occupied = note?.type === 'occupied' || guesses?.occupied;
  const confirmed = placed && suspectLetter(puzzle.suspects, placed.suspectId);
  const position = cell && coordinates(cell);
  const people = puzzle.suspects.filter(({ id }) => cell ? !placed && guesses?.suspectIds.includes(id) : counts.has(id));
  const compact = people.length > 2;

  let heading = 'Cells per letter';
  let hint = 'Pencil a letter on the grid to see how many cells contain it.';
  if (cell) {
    if (placed) {
      heading = `${confirmed} confirmed`;
      const total = counts.get(placed.suspectId);
      hint = total && total > 1 ? `${confirmed} is marked in ${total} cells.` : '';
    } else if (blocked) {
      heading = 'Blocked';
      hint = 'This cell cannot be occupied.';
    } else if (note?.type === 'empty' || note?.type === 'blocked') {
      heading = 'Marked empty';
      hint = 'Press X to reopen this cell.';
    } else if (occupied) {
      heading = 'Occupied';
      hint = 'Type a letter to add a guess inside the circle.';
    } else if (guesses?.only) {
      heading = `Only ${suspectLetter(puzzle.suspects, guesses.suspectIds[0])} allowed`;
    } else if (!guesses) {
      heading = 'Open cell';
      hint = 'Type a letter to pencil it, O for occupied or X for empty.';
    }
  }

  return <section className="deduction-side-card cell-context" aria-label="Selected cell actions">
    <div className="cell-summary" role="status" aria-atomic="true">
      <div className="cell-summary-heading"><strong>{heading}</strong>
        {position && <span aria-label={`Row ${position[0] + 1}, column ${position[1] + 1}`}>R{position[0] + 1} C{position[1] + 1}</span>}
      </div>
      {people.length ? <div role="list" aria-label="Cells per letter" className={compact ? 'letter-counts compact' : 'letter-counts'} key={cell ?? 'all'}>
        {people.map((person) => {
          const count = counts.get(person.id) ?? 0;
          const isPlaced = state.placements.some((item) => item.suspectId === person.id);
          const unique = cell && count === 1 && !isPlaced;
          const total = count === 1 ? '1 cell' : `${count} cells`;
          const description = `${person.name} marked in ${total}${isPlaced ? ' including a confirmed placement' : unique ? ' (only here)' : ''}`;
          return <span role="listitem" key={person.id} className={unique ? 'single-mark' : ''} title={description} aria-label={description}>
            <b>{suspectLetter(puzzle.suspects, person.id)}</b>
            {compact ? count : unique ? 'Only here' : total}{isPlaced && <span aria-label="Confirmed">✓</span>}
          </span>;
        })}
      </div> : hint && <p>{hint}</p>}
    </div>
    {cell && (placed || occupied) && <div className="line-actions">
      {placed && <button type="button" onClick={() => onClear(placed.suspectId, cell)}>Clear other {confirmed} pencils</button>}
      <button type="button" onClick={() => onFill(cell, 'row')}>Fill row Xs</button>
      <button type="button" onClick={() => onFill(cell, 'column')}>Fill column Xs</button>
    </div>}
  </section>;
}

export function SelectionPencils({ focus, label, cells, puzzle, state, onPencil, hidden }: {
  focus: GridFocus; label: string; cells: Set<string>; puzzle: Puzzle; state: Deduction;
  hidden: boolean;
  onPencil: (id: string) => void;
}) {
  const panel = useRef<HTMLDivElement>(null);
  const [initial, setInitial] = useState('');
  const choices = initial ? suspectsForInitial(puzzle.suspects, initial) : null;
  const targets = pencilTargets(cells, puzzle, state);

  // Keep shortcuts local to this control. The map's rename shortcut already
  // puts the cursor in a name field and must keep it there.
  useLayoutEffect(() => {
    setInitial('');
    if (!document.activeElement?.matches('.area-names input, .area-names select')) {
      panel.current?.focus({ preventScroll: true });
    }
  }, [focus]);

  function apply(id: string) {
    setInitial('');
    onPencil(id);
    panel.current?.focus({ preventScroll: true });
  }

  function onKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    if (event.altKey || event.metaKey || event.ctrlKey || event.repeat || event.nativeEvent.isComposing) return;
    if (choices && event.key === 'Escape') {
      event.preventDefault();
      setInitial('');
      panel.current?.focus({ preventScroll: true });
      return;
    }
    if (choices && /^[1-9]$/.test(event.key)) {
      const person = choices[Number(event.key) - 1];
      if (person) apply(person.id);
      return;
    }
    if (event.key.length !== 1 || !event.key.trim()) return;
    const matches = suspectsForInitial(puzzle.suspects, event.key);
    if (!matches.length) return;
    event.preventDefault();
    if (matches.length > 1) setInitial(event.key);
    else apply(matches[0].id);
  }

  // Keep the focus effect mounted while inspecting a cell. Returning to the
  // selection after clicking elsewhere should not steal focus from that click.
  if (hidden) return null;
  return <div ref={panel} className="deduction-side-card selection-pencils" role="group"
    aria-label={`Pencil in ${label}`} tabIndex={-1} onKeyDown={onKeyDown}
    onBlur={(event) => { if (!event.currentTarget.contains(event.relatedTarget)) setInitial(''); }}>
    <strong>Pencil · {label}</strong>
    <small>{choices ? 'Press a number or pick a name.' : targets.length ? <>
      <span className="pencil-key-hint">Type or </span>click a letter.
    </> : 'No cells can take a pencil mark.'}</small>
    <div className="selection-letters">
      {(choices ?? puzzle.suspects).map((person, index) => {
        const letter = suspectLetter(puzzle.suspects, person.id).toLowerCase();
        const count = targets.filter((key) => {
          const note = state.notes[key];
          return note?.type !== 'candidates' || !note.suspectIds.includes(person.id);
        }).length;
        const hint = count ? `Pencil ${person.name} in ${count} more ${count === 1 ? 'cell' : 'cells'}`
          : `No more cells for ${person.name}`;
        return <button type="button" key={person.id} title={hint} aria-label={hint}
          onMouseDown={(event) => event.preventDefault()}
          aria-disabled={!count} onClick={() => { if (count) apply(person.id); }}>
          {choices ? `${index < 9 ? (index + 1) + ' · ' : ''}${person.name}` : letter}
        </button>;
      })}
    </div>
  </div>;
}

export function AreaNameTools({ areas, clues, names, onChange, readOnly, focus, onFocus }: Controls & {
  areas: Area[]; clues: string[]; names?: AreaNames;
  onChange: (names?: AreaNames) => void;
}) {
  const unknowns = areas.filter(isUnknownArea);
  if (!unknowns.length) return null;
  const choices = areaChoices(unknowns, clues);
  return <section className="deduction-side-card area-names" aria-label="Area names">
    <strong>Name the areas</strong>
    {unknowns.map((area) => {
      const selected = focus?.type === 'area' && focus.id === area.id;
      const assign = (value: string) => onChange(nameArea(names, unknowns, choices, area.id, value));
      const field = { id: 'area-name-' + area.id, 'aria-label': 'Name for ' + area.name, disabled: readOnly };
      const value = names && Object.hasOwn(names, area.id) ? names[area.id] : '';
      return <div key={area.id}>
        <button type="button" aria-pressed={selected} title={'Highlight ' + area.name} aria-label={'Highlight ' + area.name}
          onClick={() => onFocus(selected ? null : { type: 'area', id: area.id })}>{area.name}</button>
        {choices.length ? <select {...field} value={value} onChange={(event) => assign(event.target.value)}>
          <option value="">Choose…</option>
          {choices.map((name) => <option key={name}>{name}</option>)}
        </select> : <input {...field} key={value} defaultValue={value} placeholder="Name…" maxLength={MAX_AREA_NAME}
          onBlur={(event) => {
            event.currentTarget.value = event.currentTarget.value.trim();
            if (event.currentTarget.value !== value) assign(event.currentTarget.value);
          }}
          onKeyDown={(event) => {
            if (event.key === 'Escape') {
              event.preventDefault();
              event.currentTarget.value = value;
            }
            if (event.key === 'Escape' || event.key === 'Enter') event.currentTarget.blur();
          }} />}
      </div>;
    })}
    <small>{choices.length ? 'Choose one to set both. ' : ''}Saved with your notes.</small>
  </section>;
}
