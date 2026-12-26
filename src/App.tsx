import { ClueCheckEditor } from './ClueCheckEditor';
import { editCaseClues } from './clueChecks';
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type KeyboardEvent, type PointerEvent } from 'react';
import {
  assignCellToRoom,
  cell,
  coordinates,
  ghostFrigateOptions,
  isAtSea,
  isOutsideWallEdge,
  isWallEdge,
  newPuzzle,
  normalizeRuleCount,
  objectCells,
  OBJECT_ART,
  PERSON_ROLES,
  TASK_KINDS,
  parsePuzzle,
  placeObject,
  playAreas,
  resizePuzzle,
  shipBounds,
  SHIP_SIZES,
  validatePlacements,
  validateOutlawMarks,
  validatePuzzle,
  type Cell,
  type Puzzle,
  type WallSide,
} from './puzzle';
import { ObjectMark } from './ObjectMark';
import { TableLayer } from './TableLayer';
import { areaLabel, isUnknownArea } from './areaNames';
import { AreaNameTools, CellContext, FocusTools, NumberedGrid, SelectionPencils } from './GridTools';
import { focusedCells, pencilSelection, summarizeFocus, type GridFocus } from './gridFocus';
import { ShipLayer } from './ShipLayer';
import { tableShapes } from './tableGeometry';
import { activeHypothesis, changeDeduction, continueFromPoint, createHypothesis, discardHypothesis, newBranchWorkspace, reconcileBranches, redoDeduction, renameHypothesis, saveCheckpoint, sameDeductions, toggleGhostExclusion, undoDeduction, type BranchWorkspace, type HistoryPoint } from './branches';
import { CASE_LIBRARY_KEY, LEGACY_CASE_KEY, fillLineWithXs, importTargetsActiveCase, newSavedCase, parseCaseLibrary, removeConfirmedCandidate, serializeCaseLibrary, sortCases, upsertCase, type CaseSort, type SavedCase } from './cases';
import { AuthoringDesk, loadAcceptedCases } from './AuthoringDesk';
import { suspectLetter as letterForSuspect, suspectsForInitial } from './suspectLetters';
import { answerKeyFor, answerSignature, checkAnswer, markedOutlaws, openCellsRemaining, verifiedHashFor, type AcceptedCase } from './answerCheck';
import collegeDormitoryJson from '../local-cases/46-college-dormitory.json';

type Mode = 'edit' | 'play';
type Tool = 'outline' | 'room' | 'object' | 'erase' | 'marker' | 'cat' | 'none';
type EditorTab = 'setup' | 'rooms' | 'furniture' | 'markers' | 'people' | 'rules';
function formatPersonRole(role: string | undefined) {
  if (!role) return '';
  return role[0].toUpperCase() + role.slice(1);
}
const MARKERS = [
  { kind: 'anubis', label: 'Anubis · must be alone', symbol: '◆', color: '#51435f' },
  { kind: 'ra', label: 'Ra · cannot be alone', symbol: '◕', color: '#e4d659' },
  { kind: 'hunter', label: 'Hunter', symbol: '⌁', color: '#eb7d6d' },
  { kind: 'fisher', label: 'Fisher', symbol: '◆', color: '#7f8de7' },
  { kind: 'toolmaker', label: 'Toolmaker', symbol: '✣', color: '#ead37f' },
  { kind: 'gatherer', label: 'Gatherer', symbol: '✿', color: '#9a548d' },
  { kind: 'wolf-tamer', label: 'Wolf tamer', symbol: '♞', color: '#ded0dd' },
] as const;
const ROOM_COLORS = ['#d9e9df', '#f5e5cd', '#dce7f2', '#eadff0', '#f4deda', '#e8ebd6', '#e5dfea', '#dbece9'];
const HIDDEN_BUNDLED_CASES_KEY = 'murdoku-hidden-bundled-cases-v1';
const CASE_SORT_KEY = 'murdoku-case-sort-v1';
const CONFETTI_COLORS = ['#e4b363', '#d96c5f', '#6a9db2', '#7fb37f', '#b48ad0', '#f2d16b'];
const CONFETTI = Array.from({ length: 56 }, (_, index) => ({
  left: (index * 37) % 100,
  delay: (index % 14) * 0.07,
  duration: 2.2 + (index % 5) * 0.35,
  drift: ((index * 29) % 80) - 40,
  color: CONFETTI_COLORS[index % CONFETTI_COLORS.length],
}));

function loadCases(): SavedCase[] {
  try {
    const existing = parseCaseLibrary(localStorage.getItem(CASE_LIBRARY_KEY), localStorage.getItem(LEGACY_CASE_KEY));
    const collegeDormitory = parsePuzzle(collegeDormitoryJson);
    let hidden: unknown = [];
    try { hidden = JSON.parse(localStorage.getItem(HIDDEN_BUNDLED_CASES_KEY) ?? '[]'); } catch { /* Ignore a damaged hidden-case list. */ }
    if (Array.isArray(hidden) && hidden.includes(collegeDormitory.id)) return existing;
    if (existing.some((saved) => saved.puzzle.id === collegeDormitory.id || saved.puzzle.title === collegeDormitory.title)) return existing;
    const cases = [newSavedCase(collegeDormitory, 'play'), ...existing];
    try { localStorage.setItem(CASE_LIBRARY_KEY, serializeCaseLibrary(cases)); } catch { /* Keep the case available in memory. */ }
    return cases;
  } catch {
    return [];
  }
}

export default function App() {
  const [initial] = useState(loadCases);
  const [cases, setCases] = useState<SavedCase[]>(initial);
  const [verifiedCases, setVerifiedCases] = useState<AcceptedCase[]>([]);
  const [caseSort, setCaseSort] = useState<CaseSort>(() => {
    try {
      const saved = localStorage.getItem(CASE_SORT_KEY);
      if (saved === 'oldest' || saved === 'title-asc' || saved === 'title-desc') return saved;
    } catch { /* Use the default order if storage is unavailable. */ }
    return 'recent';
  });
  const sortedCases = useMemo(() => sortCases(cases, caseSort), [cases, caseSort]);
  const [activeCaseId, setActiveCaseId] = useState<string | null>(null);
  const [authoringOpen, setAuthoringOpen] = useState(() => window.location.hash.startsWith('#/digitize'));
  const [puzzle, setPuzzle] = useState<Puzzle>(() => initial[0]?.puzzle ?? newPuzzle());
  const [branchWorkspace, setBranchWorkspace] = useState<BranchWorkspace>(() => initial[0]?.branchWorkspace ?? newBranchWorkspace());
  const [consideredSuspectIds, setConsideredSuspectIds] = useState<string[]>(initial[0]?.consideredSuspectIds ?? []);
  const [scratchNotes, setScratchNotes] = useState(initial[0]?.scratchNotes ?? '');
  const [activeClueIndex, setActiveClueIndex] = useState(0);
  const [highlight, setHighlight] = useState<{ type: 'person' | 'furniture'; id: string } | null>(null);
  const [mode, setMode] = useState<Mode>('edit');
  const [editorTab, setEditorTab] = useState<EditorTab>('setup');
  const [playTab, setPlayTab] = useState<'clues' | 'checks'>('clues');
  const [tool, setTool] = useState<Tool>('outline');
  const [selectedRoom, setSelectedRoom] = useState(initial[0]?.puzzle.rooms[0]?.id ?? '');
  const [selectedKind, setSelectedKind] = useState(initial[0]?.puzzle.objectKinds[0]?.id ?? '');
  const [selectedMarker, setSelectedMarker] = useState<Puzzle['cellMarkers'][number]['kind']>('anubis');
  const [bedDirection, setBedDirection] = useState<WallSide>('E');
  const [activeNoteCell, setActiveNoteCell] = useState<Cell | null>(null);
  const [personChoices, setPersonChoices] = useState<{ cell: Cell; ids: string[]; confirmed: boolean } | null>(null);
  const [gridFocus, setGridFocus] = useState<GridFocus | null>(null);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [overlayPinned, setOverlayPinned] = useState(false);
  const [overlayHeld, setOverlayHeld] = useState(false);
  const [viewPointId, setViewPointId] = useState<string | null>(null);
  const [checkpointName, setCheckpointName] = useState('');
  const [notice, setNotice] = useState('');
  const [checkedAnswer, setCheckedAnswer] = useState<{ board: string; outcome: 'correct' | 'wrong' } | null>(null);
  const [deleteConfirmId, setDeleteConfirmId] = useState<string | null>(null);
  const [darkTheme, setDarkTheme] = useState(() => {
    try {
      const saved = localStorage.getItem('murdoku-dark-theme-v1');
      if (saved !== null) return saved === 'true';
    } catch { /* Use the device preference when storage is unavailable. */ }
    return window.matchMedia('(prefers-color-scheme: dark)').matches;
  });
  const [saveFailed, setSaveFailed] = useState(false);
  const [cellWidth, setCellWidth] = useState(58);
  const [deductionAreaWidth, setDeductionAreaWidth] = useState(0);
  const boardRef = useRef<HTMLDivElement>(null);
  const sidebarRef = useRef<HTMLElement>(null);
  const deductionContentRef = useRef<HTMLDivElement>(null);
  const diagramRef = useRef<HTMLDivElement>(null);
  const drawingPointer = useRef<number | null>(null);
  const paintedCells = useRef(new Set<string>());
  const libraryReady = useRef(false);

  useEffect(() => {
    document.documentElement.dataset.theme = darkTheme ? 'dark' : 'light';
    try { localStorage.setItem('murdoku-dark-theme-v1', String(darkTheme)); } catch { /* Keep the theme for this session. */ }
  }, [darkTheme]);

  useEffect(() => {
    try { localStorage.setItem(CASE_SORT_KEY, caseSort); } catch { /* Keep the choice for this session. */ }
  }, [caseSort]);

  useEffect(() => {
    const board = boardRef.current;
    if (!board) return;
    const measure = () => {
      const width = board.querySelector('.cell')?.getBoundingClientRect().width;
      if (width) setCellWidth((current) => Math.abs(current - width) > 0.5 ? width : current);
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(board);
    return () => observer.disconnect();
  }, [activeCaseId, puzzle.rows, puzzle.cols]);

  useEffect(() => {
    if (mode !== 'play') return;
    const area = deductionContentRef.current;
    if (!area) return;
    const measure = () => {
      const width = area.clientWidth;
      setDeductionAreaWidth((current) => Math.abs(current - width) > 0.5 ? width : current);
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(area);
    return () => observer.disconnect();
  }, [activeCaseId, mode, puzzle.cols, puzzle.rows]);

  useLayoutEffect(() => {
    const sidebar = sidebarRef.current;
    const diagram = diagramRef.current;
    const workspace = sidebar?.parentElement;
    const panel = diagram?.closest('.deduction-panel');
    const card = sidebar?.querySelector<HTMLElement>('.play-tabs + .card');
    if (!sidebar || !workspace || !diagram || !panel || !card) return;
    // Pinch zoom can leave the layout viewport much taller than the visible area.
    const viewport = window.visualViewport;
    const sideBySide = window.matchMedia('(min-width: 1001px)');
    const fitClues = () => {
      const grid = diagram.getBoundingClientRect();
      sidebar.style.setProperty('--diagram-height', `${grid.height}px`);
      if (!sideBySide.matches) return;
      // Align the card with the grid even when the toolbar wraps. Leave the tabs above it.
      const start = viewport?.offsetTop ?? 0;
      const bottom = start + (viewport?.height ?? window.innerHeight) - 8;
      const tabs = card.offsetTop;
      const aligned = Math.min(grid.top, bottom - grid.height) - tabs;
      const top = Math.max(start + 16, workspace.getBoundingClientRect().top, aligned);
      sidebar.style.setProperty('--clues-top', `${top}px`);
      sidebar.style.setProperty('--clues-space', `${bottom - top - tabs}px`);
    };
    fitClues();
    const observer = new ResizeObserver(fitClues);
    observer.observe(diagram);
    observer.observe(panel);
    window.addEventListener('scroll', fitClues, { passive: true });
    window.addEventListener('resize', fitClues);
    viewport?.addEventListener('scroll', fitClues);
    viewport?.addEventListener('resize', fitClues);
    return () => {
      observer.disconnect();
      window.removeEventListener('scroll', fitClues);
      window.removeEventListener('resize', fitClues);
      viewport?.removeEventListener('scroll', fitClues);
      viewport?.removeEventListener('resize', fitClues);
      sidebar.style.removeProperty('--diagram-height');
      sidebar.style.removeProperty('--clues-top');
      sidebar.style.removeProperty('--clues-space');
    };
  }, [activeCaseId, mode, playTab, notice]);

  useEffect(() => {
    setBranchWorkspace((current) => {
      const reconciled = reconcileBranches(current, puzzle);
      return JSON.stringify(reconciled) === JSON.stringify(current) ? current : reconciled;
    });
  }, [puzzle]);

  useEffect(() => {
    if (!activeCaseId) return;
    setCases((current) => upsertCase(current, { puzzle, branchWorkspace, consideredSuspectIds, scratchNotes, lastMode: mode, updatedAt: new Date().toISOString() }));
  }, [activeCaseId, puzzle, branchWorkspace, consideredSuspectIds, scratchNotes, mode]);

  useEffect(() => {
    if (!libraryReady.current) { libraryReady.current = true; return; }
    try {
      localStorage.setItem(CASE_LIBRARY_KEY, serializeCaseLibrary(cases));
      setSaveFailed(false);
    } catch (error) {
      console.warn('Could not save this case on this device.', error);
      setSaveFailed(true);
    }
  }, [cases]);

  useEffect(() => {
    const onHash = () => setAuthoringOpen(window.location.hash.startsWith('#/digitize'));
    window.addEventListener('hashchange', onHash);
    return () => window.removeEventListener('hashchange', onHash);
  }, []);

  function openAuthoring() {
    window.location.hash = '/digitize';
    setAuthoringOpen(true);
  }

  function closeAuthoring() {
    window.history.replaceState(null, '', `${window.location.pathname}${window.location.search}`);
    setAuthoringOpen(false);
  }

  useEffect(() => {
    // Only add library cases that are not already local — never overwrite map edits.
    void loadAcceptedCases().then((accepted) => {
      setVerifiedCases(accepted.filter((item) => item.answerHash));
      if (!accepted.length) return;
      setCases((current) => {
        let next = current;
        for (const { puzzle: item } of accepted) {
          if (next.some((saved) => saved.puzzle.id === item.id)) continue;
          next = upsertCase(next, newSavedCase(item, 'edit'));
        }
        return next;
      });
    });
  }, [authoringOpen]);

  useEffect(() => {
    if (mode !== 'play') return;
    const onKeyDown = (event: globalThis.KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      if (event.key === 'Shift' && !target?.closest('input, textarea, select, [contenteditable="true"]')) setOverlayHeld(true);
    };
    const onKeyUp = (event: globalThis.KeyboardEvent) => { if (event.key === 'Shift') setOverlayHeld(false); };
    const onBlur = () => setOverlayHeld(false);
    window.addEventListener('keydown', onKeyDown);
    window.addEventListener('keyup', onKeyUp);
    window.addEventListener('blur', onBlur);
    return () => { window.removeEventListener('keydown', onKeyDown); window.removeEventListener('keyup', onKeyUp); window.removeEventListener('blur', onBlur); };
  }, [mode]);

  useEffect(() => {
    if (mode !== 'play') return;
    const clearCellOnOutsideClick = (event: globalThis.PointerEvent) => {
      if ((event.target as Element | null)?.closest('.deduction-grid, .cell-context')) return;
      const focused = document.activeElement;
      if (focused instanceof HTMLElement && focused.closest('.deduction-grid')) focused.blur();
      setActiveNoteCell(null);
      setPersonChoices(null);
    };
    document.addEventListener('pointerdown', clearCellOnOutsideClick, true);
    return () => document.removeEventListener('pointerdown', clearCellOnOutsideClick, true);
  }, [mode]);

  useEffect(() => {
    setGridFocus(null);
    setHistoryOpen(false);
  }, [activeCaseId, mode]);

  const activeBranch = activeHypothesis(branchWorkspace);
  const viewPoint = branchWorkspace.points?.find((point) => point.id === viewPointId);
  const viewedTip = viewPoint && branchWorkspace.branches.find((branch) => branch.headPointId === viewPoint.id);
  const deduction = viewPoint?.kind === 'start' ? viewPoint.state : viewedTip?.present ?? viewPoint?.state ?? activeBranch.present;
  const { placements, notes, outlawMarks = {} } = deduction;
  const areaNames = mode === 'play' ? deduction.areaNames : undefined;
  const playable = useMemo(() => new Set(puzzle.playable), [puzzle.playable]);
  const shipOptions = useMemo(() => ghostFrigateOptions(puzzle), [puzzle]);
  const ghost = mode === 'play' && deduction.ghostAnchor ? shipOptions.get(deduction.ghostAnchor) : undefined;
  // A trial deck changes area membership, never the original map or its verification key.
  const playBoard = useMemo(() => ghost ? { ...puzzle, ships: [...puzzle.ships, ghost] } : puzzle, [puzzle, ghost]);
  const areas = useMemo(() => playAreas(playBoard), [playBoard]);
  const hasShips = !!puzzle.rules.ghostFrigate || puzzle.ships.length > 0;
  const roomByCell = useMemo(() => {
    const byCell = new Map<string, number>();
    areas.forEach((room, index) => room.cells.forEach((key) => byCell.set(key, index)));
    return byCell;
  }, [areas]);
  const roomLabels = useMemo(() => {
    const labels = new Map<Cell, { edge: 'top' | 'bottom'; left: string; fontSize: number }>();
    const occupied = new Set(puzzle.objects.filter((object) => !object.side).flatMap((object) => objectCells(puzzle, object)));
    const context = document.createElement('canvas').getContext('2d');
    for (const room of areas) {
      const roomCells = new Set(room.cells);
      const roomCenter = room.cells.reduce((sum, key) => sum + coordinates(key)[1] + 0.5, 0) / Math.max(room.cells.length, 1);
      const label = areaLabel(room, areaNames);
      const fontSize = label.length > 11 ? 11 : 12;
      if (context) context.font = `900 ${fontSize}px Georgia`;
      const labelWidth = ((context?.measureText(label.toUpperCase()).width ?? label.length * fontSize * 0.65) + 22) / cellWidth;
      const candidates: { key: Cell; edge: 'top' | 'bottom'; left: string; blocked: number; spill: number; score: number }[] = [];
      for (const key of room.cells) {
        const [row, col] = coordinates(key);
        for (const edge of ['top', 'bottom'] as const) {
          const boundary = !roomCells.has(cell(row + (edge === 'top' ? -1 : 1), col));
          let runStart = col;
          let runEnd = col;
          while (roomCells.has(cell(row, runStart - 1))) runStart--;
          while (roomCells.has(cell(row, runEnd + 1))) runEnd++;
          for (let step = 1; step <= 10; step++) {
            const x = col + step / 10;
            const left = x - labelWidth / 2;
            const right = x + labelWidth / 2;
            const spill = Math.max(0, runStart - left) + Math.max(0, right - runEnd - 1);
            const covered = Array.from({ length: Math.max(0, Math.ceil(right) - Math.floor(left)) }, (_, index) => cell(row, Math.floor(left) + index));
            const blocked = covered.reduce((total, coveredCell) => {
              if (!occupied.has(coveredCell) && !puzzle.objects.some((object) => object.cell === coveredCell && object.side === (edge === 'top' ? 'N' : 'S'))) return total;
              const coveredCol = coordinates(coveredCell)[1];
              return total + Math.max(0, Math.min(right, coveredCol + 1) - Math.max(left, coveredCol));
            }, 0);
            const score = Math.abs(x - roomCenter) * 10 + (boundary ? 0 : 3) + (edge === 'bottom' ? 0.5 : 0);
            candidates.push({ key: key as Cell, edge, left: `${(x - col) * 100}%`, blocked, spill, score });
          }
        }
      }
      const best = candidates.sort((a, b) => (a.spill > 0 ? 1 : 0) - (b.spill > 0 ? 1 : 0) || a.blocked - b.blocked || a.score - b.score || a.spill - b.spill)[0];
      if (best) labels.set(best.key, { edge: best.edge, left: best.left, fontSize });
    }
    return labels;
  }, [puzzle, areas, areaNames, cellWidth]);
  const sharedObjectsByCell = useMemo(() => new Map(puzzle.objects.filter((object) => !object.side && puzzle.objectKinds.find((kind) => kind.id === object.kindId)?.canShareCell).flatMap((object) => objectCells(puzzle, object).map((key) => [key, object] as const))), [puzzle]);
  const floorObjectsByCell = useMemo(() => new Map(puzzle.objects.filter((object) => !object.side).sort((a, b) => Number(!!puzzle.objectKinds.find((kind) => kind.id === b.kindId)?.canShareCell) - Number(!!puzzle.objectKinds.find((kind) => kind.id === a.kindId)?.canShareCell)).flatMap((object) => objectCells(puzzle, object).map((key) => [key, object] as const))), [puzzle]);
  const tables = useMemo(() => tableShapes(puzzle), [puzzle]);
  const wallObjectsByCell = useMemo(() => {
    const byCell = new Map<string, Puzzle['objects']>();
    for (const object of puzzle.objects.filter((item) => item.side)) {
      byCell.set(object.cell, [...(byCell.get(object.cell) ?? []), object]);
    }
    return byCell;
  }, [puzzle.objects]);
  const kindById = useMemo(() => new Map(puzzle.objectKinds.map((kind) => [kind.id, kind])), [puzzle.objectKinds]);
  const furnitureKey = (kind: Puzzle['objectKinds'][number]) => kind.art === 'custom' ? kind.id : kind.art;
  const furnitureKinds = [...new Map(puzzle.objectKinds.map((kind) => [furnitureKey(kind), kind])).values()];
  const usedGlyphs = MARKERS.filter((marker) => (marker.kind === 'anubis' || marker.kind === 'ra') && puzzle.cellMarkers.some((cellMarker) => cellMarker.kind === marker.kind));
  const usedTasks = MARKERS.filter((marker) => marker.kind !== 'anubis' && marker.kind !== 'ra' && puzzle.cellMarkers.some((cellMarker) => cellMarker.kind === marker.kind));
  const clues = [...puzzle.suspects.map((person) => ({ id: person.id, name: person.name, text: person.clue.trim() || 'No clue entered.', portrait: person.portrait, isVictim: person.isVictim, isPerson: true })), ...puzzle.caseClues.filter((clue) => clue.trim()).map((clue, index) => ({ id: `case-${index}`, name: 'Case clue', text: clue, portrait: undefined, isVictim: false, isPerson: false }))];
  const activeClue = clues[Math.min(activeClueIndex, clues.length - 1)];
  const historyPointsById = useMemo(() => new Map((branchWorkspace.points ?? []).map((point) => [point.id, point])), [branchWorkspace.points]);
  const branchTimeline = useMemo(() => {
    const timeline: HistoryPoint[] = [];
    const seen = new Set<string>();
    let point = activeBranch.headPointId ? historyPointsById.get(activeBranch.headPointId) : undefined;
    while (point && !seen.has(point.id)) {
      timeline.push(point);
      seen.add(point.id);
      point = point.parentId ? historyPointsById.get(point.parentId) : undefined;
    }
    return timeline.reverse();
  }, [activeBranch.headPointId, historyPointsById]);
  const otherBranches = useMemo(() => {
    const activeIds = new Set(branchTimeline.map((point) => point.id));
    return branchWorkspace.branches.filter((branch) => branch.id !== activeBranch.id).flatMap((branch) => {
      const path: HistoryPoint[] = [];
      const seen = new Set<string>();
      let point = branch.headPointId ? historyPointsById.get(branch.headPointId) : undefined;
      while (point && !seen.has(point.id)) {
        path.push(point);
        seen.add(point.id);
        point = point.parentId ? historyPointsById.get(point.parentId) : undefined;
      }
      const shared = path.find((item) => activeIds.has(item.id));
      const tip = path[0];
      const fork = [...path].reverse().find((item) => item.kind === 'branch' && item.branchId === branch.id) ?? path.find((item) => !activeIds.has(item.id)) ?? tip;
      return shared && tip ? [{ branch, sharedId: shared.id, fork, tip, parentBranchName: branchWorkspace.branches.find((item) => item.id === historyPointsById.get(fork.parentId ?? '')?.branchId)?.name }] : [];
    });
  }, [activeBranch.id, branchTimeline, branchWorkspace.branches, historyPointsById]);
  const sameBoardBranches = viewedTip && viewPoint?.kind !== 'start' ? branchWorkspace.branches.filter((branch) =>
    branch.id !== viewedTip.id && sameDeductions(branch.present, viewedTip.present)) : [];
  const placementsByCell = useMemo(() => new Map(placements.map((placement) => [placement.cell, placement])), [placements]);
  const victimId = puzzle.suspects.find((suspect) => suspect.isVictim)?.id;
  const victimPlacement = placements.find((placement) => placement.suspectId === victimId);
  const victimRoom = victimPlacement && roomByCell.get(victimPlacement.cell);
  const victimRoommates = victimRoom === undefined ? [] : placements.filter((placement) => placement.suspectId !== victimId && roomByCell.get(placement.cell) === victimRoom);
  const murdererId = victimRoommates.length === 1 ? victimRoommates[0].suspectId : undefined;
  const region = focusedCells(gridFocus, areas, areaNames);
  const regionNotes = region && summarizeFocus(region.cells, puzzle, deduction);
  const selectedFloor = activeNoteCell && floorObjectsByCell.get(activeNoteCell);
  const selectedBlocked = !!activeNoteCell && (!playable.has(activeNoteCell) || (!!selectedFloor && !kindById.get(selectedFloor.kindId)?.canOccupy));
  const showDiagramMap = mode === 'play' && (overlayPinned || overlayHeld);
  const preferredDeductionCell = Math.max(42, Math.ceil(Math.sqrt(puzzle.suspects.length)) * 14,
    Math.min(84, Math.floor(504 / Math.max(puzzle.rows, puzzle.cols))));
  // Prefer full-size cells; only shrink when the diagram + a usable hints column won't fit.
  const deductionSideReserve = window.matchMedia('(max-width: 720px)').matches ? 0 : 192;
  const gridGutter = hasShips ? 52 : 32;
  const deductionCellSize = deductionAreaWidth > 0
    ? Math.max(28, Math.min(preferredDeductionCell, Math.floor((deductionAreaWidth - deductionSideReserve - gridGutter) / puzzle.cols)))
    : preferredDeductionCell;
  const setupProblems = validatePuzzle(puzzle);
  const playProblems = [...validatePlacements(playBoard, placements), ...validateOutlawMarks(puzzle, outlawMarks)];
  const verifiedHash = useMemo(() => verifiedHashFor(puzzle, verifiedCases), [puzzle, verifiedCases]);
  const hasAnswerKey = !!(verifiedHash || answerKeyFor(puzzle));
  const outlaws = markedOutlaws(puzzle, outlawMarks);
  const cellsLeft = verifiedHash ? puzzle.suspects.length - placements.length : openCellsRemaining(puzzle, placements, notes);
  const needOutlaws = verifiedHash && outlaws.length !== (puzzle.rules.outlawCount ?? 0);
  const needShip = puzzle.rules.ghostFrigate && !ghost;
  const answerBoard = `${activeCaseId}|${verifiedHash}|${deduction.ghostAnchor}|${outlaws.join(',')}|${answerSignature(puzzle, placements)}|${Object.entries(notes).map(([key, note]) => `${key}:${note.type}`).sort().join(',')}`;
  const answerResult = checkedAnswer?.board === answerBoard ? checkedAnswer.outcome : null;
  async function runAnswerCheck() {
    const board = answerBoard;
    setCheckedAnswer({ board, outcome: await checkAnswer(puzzle, placements, verifiedHash, outlawMarks, deduction.ghostAnchor) ? 'correct' : 'wrong' });
  }
  function tryGhostFrigate(anchor?: Cell) {
    if (viewPoint || (anchor && !shipOptions.has(anchor))) return;
    selectRegion(null);
    setBranchWorkspace((current) => changeDeduction(current, (state) => ({ ...state, ghostAnchor: anchor })));
  }
  function highlightPerson(id: string) {
    setHighlight((current) => current?.type === 'person' && current.id === id ? null : { type: 'person', id });
  }

  function selectRegion(focus: GridFocus | null) {
    setActiveNoteCell(null);
    setPersonChoices(null);
    setGridFocus(focus);
  }

  function setOutlawMark(id: string, mark: 'outlaw' | 'cleared' | '') {
    if (viewPoint || puzzle.suspects.some((suspect) => suspect.id === id && suspect.isVictim)) return;
    setBranchWorkspace((current) => changeDeduction(current, (state) => {
      const marks = { ...state.outlawMarks };
      if (mark) marks[id] = mark;
      else delete marks[id];
      return { ...state, outlawMarks: marks };
    }));
  }
  function outlawToggle(id: string, name: string, isVictim: boolean) {
    const mark = (isVictim ? 'cleared' : outlawMarks[id] ?? '') as 'outlaw' | 'cleared' | '';
    const next = mark === '' ? 'outlaw' : mark === 'outlaw' ? 'cleared' : '';
    const label = mark === 'outlaw' ? 'Outlaw' : mark === 'cleared' ? 'Cleared' : 'Unknown';
    return <button type="button" className={`outlaw-toggle ${mark || 'unknown'}`} aria-label={`${name} outlaw status: ${label}. Click to change.`} title="Click to cycle: unknown, outlaw, cleared" disabled={!!viewPoint || isVictim} onClick={() => setOutlawMark(id, next)}>{label}</button>;
  }
  function suspectLetter(id: string): string {
    return letterForSuspect(puzzle.suspects, id);
  }

  function moveNoteFocus(key: Cell, arrow: string) {
    const [row, col] = coordinates(key);
    const [stepRow, stepCol] = arrow === 'ArrowUp' ? [-1, 0] : arrow === 'ArrowDown' ? [1, 0] : arrow === 'ArrowLeft' ? [0, -1] : [0, 1];
    for (let nextRow = row + stepRow, nextCol = col + stepCol; nextRow >= 0 && nextRow < puzzle.rows && nextCol >= 0 && nextCol < puzzle.cols; nextRow += stepRow, nextCol += stepCol) {
      const nextKey = cell(nextRow, nextCol);
      const nextCell = document.getElementById(`deduction-${nextKey}`) as HTMLButtonElement | null;
      if (nextCell && !nextCell.disabled) {
        setActiveNoteCell(nextKey);
        nextCell.focus();
        return;
      }
    }
  }

  function markCell(key: Cell, suspectId?: string, confirmed = false) {
    if (!playable.has(key)) return;
    const floor = floorObjectsByCell.get(key);
    if (floor && !kindById.get(floor.kindId)?.canOccupy) return;
    if (suspectId && confirmed) {
      setBranchWorkspace((current) => changeDeduction(current, (state) => {
        const note = state.notes[key];
        if (note?.type === 'candidates' && note.only && !note.suspectIds.includes(suspectId)) return state;
        state.placements = state.placements.some((item) => item.suspectId === suspectId && item.cell === key)
          ? state.placements.filter((item) => item.cell !== key)
          : [...state.placements.filter((item) => item.suspectId !== suspectId && item.cell !== key), { suspectId, cell: key }];
        delete state.notes[key];
        return state;
      }));
      return;
    }
    if (suspectId) {
      setBranchWorkspace((current) => changeDeduction(current, (state) => {
        const currentNote = state.notes[key];
        if (currentNote?.type === 'candidates' && currentNote.only && !currentNote.suspectIds.includes(suspectId)) return state;
        state.placements = state.placements.filter((item) => item.cell !== key);
        const existing = currentNote?.type === 'candidates' ? currentNote.suspectIds : [];
        const suspectIds = existing.includes(suspectId) ? existing.filter((id) => id !== suspectId) : [...existing, suspectId];
        const occupied = currentNote?.type === 'occupied' || (currentNote?.type === 'candidates' && currentNote.occupied);
        if (suspectIds.length) state.notes[key] = { type: 'candidates', suspectIds, ...(currentNote?.type === 'candidates' && currentNote.only ? { only: true } : {}), ...(occupied ? { occupied: true } : {}) };
        else if (occupied) state.notes[key] = { type: 'occupied' };
        else delete state.notes[key];
        return state;
      }));
    }
  }

  function toggleX(key: Cell) {
    if (!playable.has(key)) return;
    const floor = floorObjectsByCell.get(key);
    if (floor && !kindById.get(floor.kindId)?.canOccupy) return;
    setBranchWorkspace((current) => changeDeduction(current, (state) => {
      state.placements = state.placements.filter((item) => item.cell !== key);
      if (state.notes[key]?.type === 'empty') delete state.notes[key];
      else state.notes[key] = { type: 'empty' };
      return state;
    }));
  }

  function toggleOccupiedOrOnly(key: Cell) {
    if (!playable.has(key)) return;
    const floor = floorObjectsByCell.get(key);
    if (floor && !kindById.get(floor.kindId)?.canOccupy) return;
    setBranchWorkspace((current) => changeDeduction(current, (state) => {
      if (state.placements.some((item) => item.cell === key)) return state;
      const note = state.notes[key];
      if (note?.type === 'candidates') {
        if (note.suspectIds.length !== 1) return state;
        state.notes[key] = { ...note, only: !note.only };
      } else if (!note || note.type === 'occupied') {
        if (note?.type === 'occupied') delete state.notes[key];
        else state.notes[key] = { type: 'occupied' };
      }
      return state;
    }));
  }

  function clearDeductionCell(key: Cell) {
    if (!playable.has(key)) return;
    setBranchWorkspace((current) => changeDeduction(current, (state) => {
      state.placements = state.placements.filter((item) => item.cell !== key);
      delete state.notes[key];
      return state;
    }));
  }

  function updatePuzzle(next: Puzzle) {
    setPuzzle(next);
    setConsideredSuspectIds((current) => current.filter((id) => next.suspects.some((person) => person.id === id)));
    setNotice('');
  }

  async function uploadPortrait(suspectId: string, file?: File) {
    if (!file) return;
    if (!file.type.startsWith('image/')) { setNotice('Choose an image for the portrait.'); return; }
    try {
      const bitmap = await createImageBitmap(file);
      const canvas = document.createElement('canvas');
      canvas.width = 320;
      canvas.height = 320;
      const context = canvas.getContext('2d');
      if (!context) throw new Error('Canvas unavailable');
      const size = Math.min(bitmap.width, bitmap.height);
      context.drawImage(bitmap, (bitmap.width - size) / 2, (bitmap.height - size) / 2, size, size, 0, 0, 320, 320);
      bitmap.close();
      const portrait = canvas.toDataURL('image/jpeg', 0.82);
      setPuzzle((current) => ({ ...current, suspects: current.suspects.map((suspect) => suspect.id === suspectId ? { ...suspect, portrait } : suspect) }));
      setNotice('Portrait added.');
    } catch {
      setNotice('Could not read that portrait image.');
    }
  }

  function typePerson(key: Cell, typed: string) {
    const matches = suspectsForInitial(puzzle.suspects, typed);
    if (!matches.length) return false;
    const confirmed = typed === typed.toUpperCase();
    if (matches.length > 1) {
      setPersonChoices({ cell: key, ids: matches.map((person) => person.id), confirmed });
      return true;
    }
    setPersonChoices(null);
    markCell(key, matches[0].id, confirmed);
    return true;
  }

  function choosePerson(key: Cell, id: string, confirmed: boolean) {
    setPersonChoices(null);
    markCell(key, id, confirmed);
    document.getElementById(`deduction-${key}`)?.focus();
  }

  function handleNoteKeyDown(event: KeyboardEvent<HTMLButtonElement>, key: Cell) {
    if (event.altKey || event.ctrlKey || event.metaKey) return;
    if (['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight'].includes(event.key)) {
      event.preventDefault();
      setPersonChoices(null);
      moveNoteFocus(key, event.key);
    } else if (event.key === 'Escape' && personChoices) {
      event.preventDefault();
      setPersonChoices(null);
    } else if (!playable.has(key) || (floorObjectsByCell.has(key) && !kindById.get(floorObjectsByCell.get(key)!.kindId)?.canOccupy)) {
      if (event.key === 'Backspace' || event.key === 'Delete' || event.key.length === 1) event.preventDefault();
    } else if (personChoices?.cell === key && /^[1-9]$/.test(event.key) && personChoices.ids[Number(event.key) - 1]) {
      event.preventDefault();
      choosePerson(key, personChoices.ids[Number(event.key) - 1], personChoices.confirmed);
    } else if (!event.repeat && (event.key === 'Backspace' || event.key === 'Delete')) {
      event.preventDefault();
      setPersonChoices(null);
      clearDeductionCell(key);
    } else if (!event.repeat && event.key.toLowerCase() === 'x') {
      event.preventDefault();
      setPersonChoices(null);
      toggleX(key);
    } else if (!event.repeat && event.key.toLowerCase() === 'o') {
      event.preventDefault();
      setPersonChoices(null);
      toggleOccupiedOrOnly(key);
    } else if (!event.repeat && event.key.length === 1 && typePerson(key, event.key)) {
      event.preventDefault();
    }
  }

  function paintSelected(key: Cell) {
    if (paintedCells.current.has(key)) return;
    paintedCells.current.add(key);
    if (tool === 'outline') {
      handleCell(key);
      return;
    }
    if (tool === 'room') {
      setPuzzle((current) => assignCellToRoom(current, key, selectedRoom));
    } else if (tool === 'object') {
      const kind = kindById.get(selectedKind);
      if (!kind) return;
      if (kind.onWall) return;
      setPuzzle((current) => placeObject(current, selectedKind, key, undefined, bedDirection));
    }
    setNotice('');
  }

  function roomCellFromPoint(event: PointerEvent<HTMLDivElement>): Cell | null {
    const element = document.elementFromPoint(event.clientX, event.clientY);
    const button = element?.closest<HTMLElement>('[data-cell]');
    return button && event.currentTarget.contains(button) ? button.dataset.cell as Cell : null;
  }

  function beginPaintStroke(event: PointerEvent<HTMLDivElement>) {
    if (mode !== 'edit' || (tool !== 'room' && tool !== 'object' && tool !== 'outline') || event.button !== 0) return;
    if (tool === 'object' && kindById.get(selectedKind)?.onWall) return;
    const key = roomCellFromPoint(event);
    if (!key) return;
    drawingPointer.current = event.pointerId;
    paintedCells.current.clear();
    event.currentTarget.setPointerCapture(event.pointerId);
    paintSelected(key);
  }

  function continuePaintStroke(event: PointerEvent<HTMLDivElement>) {
    if (drawingPointer.current !== event.pointerId) return;
    if (tool === 'object' && kindById.get(selectedKind)?.art === 'bed') return;
    const key = roomCellFromPoint(event);
    if (key) paintSelected(key);
  }

  function endPaintStroke(event: PointerEvent<HTMLDivElement>) {
    if (drawingPointer.current !== event.pointerId) return;
    drawingPointer.current = null;
    paintedCells.current.clear();
  }

  function handleCell(key: Cell) {
    if (mode === 'play') return;

    if (tool === 'outline') {
      if (playable.has(key)) {
        updatePuzzle({
          ...puzzle,
          playable: puzzle.playable.filter((item) => item !== key),
          rooms: puzzle.rooms.map((room) => ({ ...room, cells: room.cells.filter((item) => item !== key) })),
          objects: puzzle.objects.filter((object) => !objectCells(puzzle, object).includes(key)),
          cellMarkers: puzzle.cellMarkers.filter((marker) => marker.cell !== key),
          vertexObjects: puzzle.vertexObjects.filter((object) => { const [row, col] = coordinates(object.vertex); return ![cell(row - 1, col - 1), cell(row - 1, col), cell(row, col - 1), cell(row, col)].includes(key); }),
          walls: puzzle.walls.filter((wall) => wall.from !== key && wall.to !== key),
        });
      } else {
        const roomId = selectedRoom || puzzle.rooms[0]?.id;
        updatePuzzle({
          ...puzzle,
          playable: [...puzzle.playable, key],
          rooms: puzzle.rooms.map((room) => room.id === roomId ? { ...room, cells: [...room.cells, key] } : room),
        });
      }
      return;
    }
    if (!playable.has(key)) return;
    if (tool === 'marker') {
      updatePuzzle({ ...puzzle, cellMarkers: [...puzzle.cellMarkers.filter((marker) => marker.cell !== key), ...(!puzzle.cellMarkers.some((marker) => marker.cell === key && marker.kind === selectedMarker) ? [{ cell: key, kind: selectedMarker }] : [])] });
    } else if (tool === 'room') {
      setPuzzle((current) => assignCellToRoom(current, key, selectedRoom));
      setNotice('');
    } else if (tool === 'erase') {
      const topObject = floorObjectsByCell.get(key);
      updatePuzzle({ ...puzzle, objects: puzzle.objects.filter((object) => object.id !== topObject?.id) });
    } else if (tool === 'object') {
      if (kindById.get(selectedKind)?.onWall) return;
      paintedCells.current.clear();
      paintSelected(key);
    }
  }

  function setDimension(which: 'rows' | 'cols', value: number) {
    if (!Number.isInteger(value) || value < 1 || value > 24) return;
    const next = resizePuzzle(puzzle, which === 'rows' ? value : puzzle.rows, which === 'cols' ? value : puzzle.cols);
    updatePuzzle(next);
  }

  function addRoom() {
    const id = crypto.randomUUID();
    updatePuzzle({ ...puzzle, rooms: [...puzzle.rooms, { id, name: `Room ${puzzle.rooms.length + 1}`, cells: [] }] });
    setSelectedRoom(id);
    setTool('room');
  }

  function removeRoom(id: string) {
    if (puzzle.rooms.length < 2) return;
    const removed = puzzle.rooms.find((room) => room.id === id);
    const firstOther = puzzle.rooms.find((room) => room.id !== id);
    if (!removed || !firstOther) return;
    updatePuzzle({
      ...puzzle,
      rooms: puzzle.rooms.filter((room) => room.id !== id).map((room) => room.id === firstOther.id
        ? { ...room, cells: [...room.cells, ...removed.cells] }
        : room),
    });
    if (selectedRoom === id) setSelectedRoom(firstOther.id);
  }

  function addSuspect() {
    const id = crypto.randomUUID();
    updatePuzzle({
      ...puzzle,
      suspects: [...puzzle.suspects, { id, name: `Person ${puzzle.suspects.length + 1}`, clue: '', tasks: [], isVictim: false }],
    });
  }

  function removeSuspect(id: string) {
    updatePuzzle({ ...puzzle, suspects: puzzle.suspects.filter((item) => item.id !== id) });
  }

  function addObjectKind() {
    const id = crypto.randomUUID();
    updatePuzzle({
      ...puzzle,
      objectKinds: [...puzzle.objectKinds, { id, name: 'Custom object', canOccupy: false, canShareCell: false, onWall: false, outsideOnly: false, art: 'custom' }],
    });
    setSelectedKind(id);
    setTool('object');
  }

  function removeObjectKind(id: string) {
    updatePuzzle({
      ...puzzle,
      objectKinds: puzzle.objectKinds.filter((kind) => kind.id !== id),
      objects: puzzle.objects.filter((object) => object.kindId !== id),
    });
    if (selectedKind === id) setSelectedKind(puzzle.objectKinds.find((kind) => kind.id !== id)?.id ?? '');
  }

  function setRule(key: 'emptyRows' | 'emptyCols' | 'emptyRooms', raw: string) {
    const rules = { ...puzzle.rules };
    if (raw === '') delete rules[key];
    else rules[key] = normalizeRuleCount(Number(raw));
    updatePuzzle({ ...puzzle, rules });
  }

  function downloadPuzzle() {
    const blob = new Blob([JSON.stringify(puzzle, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement('a');
    anchor.href = url;
    anchor.download = `${puzzle.title.trim().toLowerCase().replace(/[^a-z0-9]+/g, '-') || 'murdoku-case'}.json`;
    anchor.click();
    URL.revokeObjectURL(url);
  }

  async function importPuzzle(file: File | undefined) {
    if (!file) return;
    try {
      const imported = parsePuzzle(JSON.parse(await file.text()));
      const replacingCurrent = importTargetsActiveCase(imported, activeCaseId);
      const parsed = { ...imported, id: replacingCurrent ? imported.id : crypto.randomUUID() };
      const problems = validatePuzzle(parsed);
      setCases((current) => upsertCase(current, replacingCurrent
        ? { puzzle: parsed, branchWorkspace: reconcileBranches(branchWorkspace, parsed), consideredSuspectIds: consideredSuspectIds.filter((id) => parsed.suspects.some((suspect) => suspect.id === id)), scratchNotes, lastMode: 'edit', updatedAt: new Date().toISOString() }
        : newSavedCase(parsed)));
      setActiveCaseId(parsed.id);
      setPuzzle(parsed);
      setBranchWorkspace(replacingCurrent ? reconcileBranches(branchWorkspace, parsed) : newBranchWorkspace());
      setConsideredSuspectIds(replacingCurrent ? consideredSuspectIds.filter((id) => parsed.suspects.some((suspect) => suspect.id === id)) : []);
      if (!replacingCurrent) setScratchNotes('');
      setSelectedRoom(parsed.rooms[0]?.id ?? '');
      setSelectedKind(parsed.objectKinds[0]?.id ?? '');
      setActiveNoteCell(null);
      setPersonChoices(null);
      setMode('edit');
      setEditorTab('setup');
      setTool('outline');
      setNotice(problems.length ? `Case imported with ${problems.length} item${problems.length === 1 ? '' : 's'} to correct.` : replacingCurrent ? 'Case updated from JSON.' : 'Case imported.');
    } catch {
      setNotice('Could not read that puzzle JSON file.');
    }
  }

  function newCase() {
    const next = newPuzzle();
    setCases((current) => upsertCase(current, newSavedCase(next)));
    setActiveCaseId(next.id);
    setPuzzle(next);
    setBranchWorkspace(newBranchWorkspace());
    setViewPointId(null);
    setConsideredSuspectIds([]);
    setScratchNotes('');
    setActiveClueIndex(0);
    setHighlight(null);
    setSelectedRoom(next.rooms[0].id);
    setSelectedKind(next.objectKinds[0].id);
    setActiveNoteCell(null);
    setPersonChoices(null);
    setMode('edit');
    setEditorTab('setup');
    setTool('outline');
    setNotice('New case ready.');
  }

  function openCase(saved: SavedCase) {
    setActiveCaseId(saved.puzzle.id);
    setPuzzle(saved.puzzle);
    setBranchWorkspace(saved.branchWorkspace);
    setViewPointId(null);
    setConsideredSuspectIds(saved.consideredSuspectIds);
    setScratchNotes(saved.scratchNotes);
    setActiveClueIndex(0);
    setHighlight(null);
    setSelectedRoom(saved.puzzle.rooms[0]?.id ?? '');
    setSelectedKind(saved.puzzle.objectKinds[0]?.id ?? '');
    setActiveNoteCell(null);
    setPersonChoices(null);
    setOverlayPinned(false);
    setOverlayHeld(false);
    setMode(saved.lastMode);
    setEditorTab('setup');
    setTool('outline');
    setNotice('');
  }

  function deleteCase(saved: SavedCase) {
    if (saved.puzzle.id === collegeDormitoryJson.id) {
      try {
        const hidden = JSON.parse(localStorage.getItem(HIDDEN_BUNDLED_CASES_KEY) ?? '[]');
        localStorage.setItem(HIDDEN_BUNDLED_CASES_KEY, JSON.stringify([...new Set([...(Array.isArray(hidden) ? hidden : []), saved.puzzle.id])]));
      } catch { setSaveFailed(true); }
    }
    setCases((current) => current.filter((item) => item.puzzle.id !== saved.puzzle.id));
    setDeleteConfirmId(null);
    setNotice(`Deleted ${saved.puzzle.title || 'Untitled case'}.`);
  }

  function toggleConsidered(id: string) {
    setConsideredSuspectIds((current) => current.includes(id) ? current.filter((item) => item !== id) : [...current, id]);
  }

  return (
    <div className="app-shell">
      <header className="topbar">
        <button type="button" className="brand brand-button" onClick={() => { setActiveCaseId(null); closeAuthoring(); setNotice(''); }} aria-label="Go to cases"><span className="brand-mark">M</span><span>Murdoku <strong>Companion</strong></span></button>
        <div className="topbar-actions"><button type="button" className="theme-toggle" onClick={() => setDarkTheme((current) => !current)} aria-label={darkTheme ? 'Use light theme' : 'Use dark theme'} aria-pressed={darkTheme}>{darkTheme ? '☀ Light' : '☾ Dark'}</button><div className="save-indicator"><span aria-hidden="true" /> {saveFailed ? 'Could not save on this device — export your case' : 'Saved on this device'}</div></div>
      </header>

      <main className={activeCaseId && mode === 'play' ? 'main-layout solving' : 'main-layout'}>
        {authoringOpen ? <AuthoringDesk onBack={closeAuthoring} onEdit={(draft) => {
          const saved = newSavedCase(draft);
          setCases((current) => upsertCase(current, saved));
          closeAuthoring();
          openCase(saved);
          setNotice(validatePuzzle(draft)[0] ?? 'Editing a copy. The original scan is still on the desk.');
        }} onAccepted={(accepted) => {
          setCases((current) => {
            const existing = current.find((saved) => saved.puzzle.id === accepted.id);
            return upsertCase(current, existing
              ? { ...existing, puzzle: accepted, updatedAt: new Date().toISOString() }
              : newSavedCase(accepted, 'edit'));
          });
        }} /> : activeCaseId === null ? <section className="home-page" aria-label="Your cases">
          <div className="home-heading"><div><p className="eyebrow">CASE LIBRARY</p><h1>Your cases</h1><p className="subtitle">Create a scene or pick up where you left off.</p></div><div className="home-actions"><button type="button" className="primary-button" onClick={() => openAuthoring()}>Digitize case</button><button type="button" onClick={newCase}>+ New case</button><label className="file-button">Import JSON<input type="file" accept="application/json,.json" onChange={(event) => { void importPuzzle(event.target.files?.[0]); event.target.value = ''; }} /></label></div></div>
          {notice && <p className="notice" role="status">{notice}</p>}
          {cases.length ? <><div className="case-sort"><label htmlFor="case-sort">Sort cases</label><select id="case-sort" value={caseSort} onChange={(event) => setCaseSort(event.target.value as CaseSort)}><option value="recent">Recently worked</option><option value="oldest">Oldest worked</option><option value="title-asc">Title A–Z</option><option value="title-desc">Title Z–A</option></select></div><div className="case-list">{sortedCases.map((saved) => <article className="case-card" key={saved.puzzle.id}>
            <div><p className="eyebrow">{saved.puzzle.rows} × {saved.puzzle.cols} MAP · {saved.puzzle.suspects.length} PEOPLE</p><h2>{saved.puzzle.title.trim() || 'Untitled case'}</h2><p>{activeHypothesis(saved.branchWorkspace).present.placements.length} confirmed · Last worked on {new Date(saved.updatedAt).toLocaleDateString()}</p></div>
            <div className="case-card-actions"><button type="button" className="primary-button" onClick={() => openCase(saved)}>Continue →</button>{deleteConfirmId === saved.puzzle.id ? <div className="case-delete-confirm" role="group" aria-label={`Delete ${saved.puzzle.title || 'Untitled case'} and its saved notes?`}><span>Delete case and notes?</span><button type="button" className="case-delete" onClick={() => deleteCase(saved)}>Yes, delete</button><button type="button" onClick={() => setDeleteConfirmId(null)}>Cancel</button></div> : <button type="button" className="case-delete" onClick={() => setDeleteConfirmId(saved.puzzle.id)} aria-label={`Delete ${saved.puzzle.title || 'Untitled case'}`}>Delete</button>}</div>
          </article>)}</div></> : <div className="empty-library"><h2>No cases yet</h2><p>Start by drawing your first map. It will appear here whenever you return.</p><button type="button" className="primary-button" onClick={newCase}>Create a case</button></div>}
        </section> : <>
        <div className="page-heading">
          <div>
            {mode === 'edit' && <p className="eyebrow">MANUAL CASE BUILDER</p>}
            <h1>{mode === 'edit' ? 'Build the scene' : puzzle.title}</h1>
            <p className="subtitle">{mode === 'edit' ? 'Build the illustrated scene, then solve on a separate deduction grid.' : `${placements.length} of ${puzzle.suspects.length} confirmed · Hold Shift to see the map.`}</p>
          </div>
          <div className="mode-switch" role="group" aria-label="Mode">
            <button type="button" onClick={() => setActiveCaseId(null)}>← Cases</button>
            <button type="button" className={mode === 'edit' ? 'active' : ''} onClick={() => setMode('edit')}>Edit map</button>
            <button type="button" className={mode === 'play' ? 'active' : ''} onClick={() => {
              if (setupProblems.length) { setNotice(setupProblems[0]); return; }
              setMode('play'); setNotice('');
            }}>Play case</button>
          </div>
        </div>

        {notice && <p className="notice" role="status">{notice}</p>}

        <div className="workspace">
          <section className="board-panel" aria-label="Puzzle board">
            {mode === 'play' && <section className="deduction-panel" aria-label="Deduction grid"
              onKeyDown={(event) => { if (event.key === 'Escape' && !event.defaultPrevented && !personChoices) setGridFocus(null); }}>
              {answerResult === 'correct' && <div className="answer-celebration" role="dialog" aria-modal="true" aria-label="Case solved" onClick={() => setCheckedAnswer(null)} onKeyDown={(event) => { if (event.key === 'Escape') setCheckedAnswer(null); }}>
                <div className="confetti" aria-hidden="true">{CONFETTI.map((piece, index) => <span key={index} style={{ left: `${piece.left}%`, background: piece.color, animationDelay: `${piece.delay}s`, animationDuration: `${piece.duration}s`, ['--drift' as string]: `${piece.drift}px` }} />)}</div>
                <div className="answer-celebration-card" onClick={(event) => event.stopPropagation()}><span className="answer-badge" aria-hidden="true">✓</span><h2>Case closed!</h2><p>Every cell is right{murdererId ? `. ${puzzle.suspects.find((suspect) => suspect.id === murdererId)?.name} did it.` : '.'}</p><button type="button" className="primary-button" autoFocus onClick={() => setCheckedAnswer(null)}>Back to the board</button></div>
              </div>}
              <div className="note-tools play-toolbar">
                <button type="button" className="diagram-map-toggle" aria-pressed={overlayPinned} onClick={() => setOverlayPinned((current) => !current)}>{overlayPinned ? 'Hide map' : 'Show map'}</button>
                <button type="button" aria-expanded={historyOpen || !!viewPoint} aria-controls="branch-history"
                  disabled={!!viewPoint} onClick={() => setHistoryOpen((open) => !open)}>
                  {historyOpen || viewPoint ? '▾' : '▸'} History · {activeBranch.name}
                </button>
                {!viewPoint && <><button type="button" disabled={!activeBranch.undo.length} onClick={() => setBranchWorkspace(undoDeduction)}>↶ Undo</button><button type="button" disabled={!activeBranch.redo.length} onClick={() => setBranchWorkspace(redoDeduction)}>↷ Redo</button></>}
                {!viewPoint && hasAnswerKey && <div className="answer-actions" role="group" aria-label="Answer check">
                  <button type="button" className={`check-answer-button ${answerResult === 'wrong' ? 'wrong' : ''}`} disabled={cellsLeft > 0 || !!needOutlaws || needShip}
                    title={needShip ? 'Place the Ghost Frigate and confirm every person.' : verifiedHash ? (puzzle.rules.outlawCount ? 'Confirm every person and mark the outlaws.' : 'Confirm every person to check your answer.') : 'Fill every open cell with a person or an X to check your answer.'}
                    onClick={() => void runAnswerCheck()}>
                    {cellsLeft > 0 ? `Check answer · ${cellsLeft} left` : needShip ? 'Place the frigate' : needOutlaws ? `Mark outlaws · ${outlaws.length}/${puzzle.rules.outlawCount}` : 'Check answer'}
                  </button>
                </div>}
              </div>
              {(historyOpen || viewPoint) && <div className="branch-panel" id="branch-history" aria-label="History">
                <div className="history-graph" role="list" aria-label="Branch history"><div className="history-track">{[...branchTimeline].reverse().map((point) => {
                  const person = puzzle.suspects.find((suspect) => suspect.id === point.suspectId);
                  const label = point.kind === 'start' ? 'Start · empty board' : point.kind === 'confirmed' ? person?.name ?? 'Person confirmed' : point.kind === 'branch' ? 'Fork' : point.name || 'Checkpoint';
                  const branchName = branchWorkspace.branches.find((branch) => branch.id === point.branchId)?.name ?? (point.kind === 'branch' ? point.name : undefined);
                  const attached = otherBranches.filter((item) => item.sharedId === point.id);
                  return <div className="history-group" key={point.id}><div className={`history-row ${viewPointId === point.id ? 'viewing' : ''} ${!viewPoint && activeBranch.headPointId === point.id ? 'current' : ''}`} role="listitem"><span className={`history-rail ${point.kind}`} aria-hidden="true" /><button type="button" onClick={() => { setViewPointId(point.id); setActiveNoteCell(null); setPersonChoices(null); }}><span className="history-title"><strong>{label}</strong>{point.kind === 'branch' && branchName && <span className="history-branch-tag">{branchName}</span>}</span><small>{point.kind === 'start' ? 'Beginning' : activeBranch.headPointId === point.id ? 'Tip' : point.kind === 'confirmed' ? 'Confirmed' : point.kind === 'branch' ? 'Fork' : 'Checkpoint'}{!viewPoint && activeBranch.headPointId === point.id ? ' · editing' : ''}</small></button></div>{attached.map(({ branch, fork, tip, parentBranchName }) => <div className="history-side-branch" key={branch.id}><span className="history-side-line" aria-hidden="true" /><div className="history-side-detail"><span className="history-side-name">{branch.name}{parentBranchName && parentBranchName !== activeBranch.name ? ` · from ${parentBranchName}` : ''}</span>{fork.id !== tip.id && <button type="button" className={viewPointId === fork.id ? 'viewing' : ''} onClick={() => { setViewPointId(fork.id); setActiveNoteCell(null); setPersonChoices(null); }}>Fork point</button>}<button type="button" className={viewPointId === tip.id ? 'viewing' : ''} onClick={() => { setViewPointId(tip.id); setActiveNoteCell(null); setPersonChoices(null); }}>Latest · {tip.kind === 'confirmed' ? puzzle.suspects.find((suspect) => suspect.id === tip.suspectId)?.name ?? 'confirmed' : tip.kind === 'checkpoint' ? tip.name ?? 'checkpoint' : tip.kind === 'start' ? 'start' : 'fork'}</button></div></div>)}</div>;
                })}</div></div>
                {viewPoint ? <div className="history-preview"><p>Previewing {viewPoint.kind === 'confirmed' ? puzzle.suspects.find((suspect) => suspect.id === viewPoint.suspectId)?.name ?? 'confirmation' : viewPoint.kind === 'branch' ? 'fork' : viewPoint.name ?? 'Start'} · read-only. Your current branch is unchanged.</p>{sameBoardBranches.length > 0 && <p>This board also appears at the tip of {sameBoardBranches.map((branch) => branch.name).join(', ')}.</p>}<div className="branch-actions">{viewedTip && <button type="button" onClick={() => { setBranchWorkspace((current) => continueFromPoint(current, viewPoint.id)); setViewPointId(null); }}>Continue editing {viewedTip.name}</button>}<button type="button" onClick={() => { setBranchWorkspace((current) => createHypothesis(current, viewPoint.consideredSuspectIds ?? consideredSuspectIds, viewPoint.id)); if (viewPoint.consideredSuspectIds) setConsideredSuspectIds([...viewPoint.consideredSuspectIds]); setViewPointId(null); }}>Create a new branch from here</button><button type="button" onClick={() => { setViewPointId(null); }}>Return to current branch</button></div></div> : <p className="history-preview">Click any point to preview its saved diagram. Continue editing at a branch tip, or start a new branch from an earlier point.</p>}
                {!viewPoint && <><div className="checkpoint-actions"><input aria-label="Checkpoint name" placeholder="Checkpoint name (optional)" value={checkpointName} onChange={(event) => setCheckpointName(event.target.value)} /><button type="button" onClick={() => { setBranchWorkspace((current) => saveCheckpoint(current, consideredSuspectIds, checkpointName)); setCheckpointName(''); }}>Save checkpoint</button></div>
                  {activeBranch.id !== 'main' && <label className="branch-name">Branch name<input aria-label="Branch name" value={activeBranch.name} onChange={(event) => setBranchWorkspace((current) => renameHypothesis(current, activeBranch.id, event.target.value))} /></label>}
                  {activeBranch.id !== 'main' && <div className="branch-actions branch-outcomes"><button type="button" onClick={() => { setBranchWorkspace(discardHypothesis); setViewPointId(null); }}>Discard branch</button></div>}
                  <div className="history-actions"><button type="button" onClick={() => setBranchWorkspace((current) => changeDeduction(current, () => ({ placements: [], notes: {} })))}>Reset notes</button></div></>}
              </div>}
              <FocusTools areas={areas} names={areaNames} ships={hasShips} focus={gridFocus} onFocus={selectRegion} readOnly={!!viewPoint}
                label={region?.label} summary={regionNotes} letter={suspectLetter} />
              {!viewPoint && answerResult === 'wrong' && <p className="answer-wrong" role="status">{puzzle.rules.ghostFrigate ? 'Check the people and the frigate position.' : verifiedHash && puzzle.rules.outlawCount ? 'Check the placements and outlaw marks.' : 'Not quite. At least one cell is wrong.'}</p>}
              {!viewPoint && personChoices && <div className="person-choices" role="group" aria-label="Choose person for repeated initial"><span>Which person?</span>{personChoices.ids.map((id, index) => {
                const person = puzzle.suspects.find((suspect) => suspect.id === id);
                return person && <button key={id} type="button" onClick={() => choosePerson(personChoices.cell, id, personChoices.confirmed)}>{index < 9 ? `${index + 1} · ` : ''}{personChoices.confirmed ? suspectLetter(id) : suspectLetter(id).toLowerCase()} {person.name}</button>;
              })}<span className="choice-hint">Press a number or click a name.</span></div>}
              <div className="deduction-content" ref={deductionContentRef}><div className="deduction-scroll">
                <NumberedGrid rows={puzzle.rows} cols={puzzle.cols} size={deductionCellSize} focus={gridFocus} onFocus={selectRegion} readOnly={!!viewPoint}>
                <div ref={diagramRef} className={`deduction-grid ${hasShips ? 'has-ships' : ''} ${showDiagramMap ? 'map-view' : ''} ${puzzle.diagramStyle === 'volume2' ? 'volume2-diagram' : ''}`} style={{ gridTemplateColumns: `repeat(${puzzle.cols}, ${deductionCellSize}px)` }}>{showDiagramMap && <ShipLayer puzzle={playBoard} />}{Array.from({ length: puzzle.rows * puzzle.cols }, (_, index) => {
                const row = Math.floor(index / puzzle.cols);
                const col = index % puzzle.cols;
                const key = cell(row, col);
                const isPlayable = playable.has(key);
                const roomIndex = roomByCell.get(key);
                const room = roomIndex === undefined ? undefined : areas[roomIndex];
                const diagramWalls = isPlayable && roomIndex !== undefined ? {
                  top: row === 0 || roomByCell.get(cell(row - 1, col)) !== roomIndex,
                  left: col === 0 || roomByCell.get(cell(row, col - 1)) !== roomIndex,
                  bottom: row === puzzle.rows - 1 || !playable.has(cell(row + 1, col)),
                  right: col === puzzle.cols - 1 || !playable.has(cell(row, col + 1)),
                } : null;
                const floor = floorObjectsByCell.get(key);
                const shared = sharedObjectsByCell.get(key);
                const sharedKind = shared && kindById.get(shared.kindId);
                const sharedConnections = shared && (['N', 'E', 'S', 'W'] as const).filter((side) => {
                  const adjacent = side === 'N' ? cell(row - 1, col) : side === 'S' ? cell(row + 1, col) : side === 'E' ? cell(row, col + 1) : cell(row, col - 1);
                  return sharedObjectsByCell.get(adjacent)?.kindId === shared.kindId && roomByCell.get(adjacent) === roomIndex;
                });
                const floorKind = floor && kindById.get(floor.kindId);
                const spanCells = floor?.bedDirection ? objectCells(puzzle, floor) : [];
                const bedPart = spanCells.length === 2 ? (
                  spanCells.map(coordinates).sort((a, b) => a[0] - b[0] || a[1] - b[1])[0].join(',') === key ? 'first' : 'second'
                ) : undefined;
                const bedAxis = spanCells.length === 2 && coordinates(spanCells[0])[0] !== coordinates(spanCells[1])[0] ? 'vertical' : 'horizontal';
                const connections = floor && (['N', 'E', 'S', 'W'] as const).filter((side) => {
                  const adjacent = side === 'N' ? cell(row - 1, col) : side === 'S' ? cell(row + 1, col) : side === 'E' ? cell(row, col + 1) : cell(row, col - 1);
                  return floorObjectsByCell.get(adjacent)?.kindId === floor.kindId && roomByCell.get(adjacent) === roomIndex;
                });
                const wallObjects = wallObjectsByCell.get(key) ?? [];
                const fixedBlocked = !!floor && !kindById.get(floor.kindId)?.canOccupy;
                const occupiableObject = !!floorKind?.canOccupy || !!sharedKind?.canOccupy;
                const note = notes[key];
                const placement = placementsByCell.get(key);
                const confirmed = puzzle.suspects.find((suspect) => suspect.id === placement?.suspectId);
                const candidateIds = note?.type === 'candidates' ? note.suspectIds : [];
                const mark = fixedBlocked ? '' : note?.type === 'empty' || note?.type === 'blocked' ? 'X' : confirmed ? <span className={`confirmed-token ${confirmed.isVictim ? 'victim-token' : confirmed.id === murdererId ? 'murderer-token' : ''} ${outlawMarks[confirmed.id] === 'outlaw' ? 'outlaw-token' : outlawMarks[confirmed.id] === 'cleared' ? 'cleared-token' : ''}`} title={confirmed.isVictim ? 'Victim' : confirmed.id === murdererId ? 'Murderer: alone with the victim' : undefined}>{suspectLetter(confirmed.id)}</span> : note?.type === 'occupied' ? <span className="occupied-token" aria-hidden="true" /> : note?.type === 'candidates' && note.only ? <span className={`only-token ${note.occupied ? 'occupied-only' : ''} ${outlawMarks[note.suspectIds[0]] === 'outlaw' ? 'outlaw-letter' : outlawMarks[note.suspectIds[0]] === 'cleared' ? 'cleared-letter' : ''}`}>{suspectLetter(note.suspectIds[0]).toLowerCase()}</span> : candidateIds.length ? <span className={`candidate-grid ${note?.type === 'candidates' && note.occupied ? 'occupied-guesses' : ''}`} style={{ gridTemplateColumns: `repeat(${Math.max(3, Math.ceil(Math.sqrt(puzzle.suspects.length)))}, 1fr)` }}>{Array.from({ length: Math.max(9, puzzle.suspects.length) }, (_, slot) => <span className={`candidate-slot ${puzzle.suspects[slot] && outlawMarks[puzzle.suspects[slot].id] === 'outlaw' ? 'outlaw-letter' : puzzle.suspects[slot] && outlawMarks[puzzle.suspects[slot].id] === 'cleared' ? 'cleared-letter' : ''}`} key={slot}>{puzzle.suspects[slot] && candidateIds.includes(puzzle.suspects[slot].id) ? suspectLetter(puzzle.suspects[slot].id).toLowerCase() : ''}</span>)}</span> : '';
                const wallHighlightSides = highlight?.type === 'furniture'
                  ? wallObjects.flatMap((object) => {
                    const kind = kindById.get(object.kindId);
                    return kind && object.side && furnitureKey(kind) === highlight.id ? [object.side] : [];
                  })
                  : [];
                const highlightMatch = highlight?.type === 'person' ? placement?.suspectId === highlight.id || candidateIds.includes(highlight.id) : highlight?.type === 'furniture' ? (floor && kindById.has(floor.kindId) && furnitureKey(kindById.get(floor.kindId)!) === highlight.id) || (shared && sharedKind && furnitureKey(sharedKind) === highlight.id) : false;
                return <button key={key} id={`deduction-${key}`} type="button" className={`deduction-cell ${region?.cells.has(key) ? 'region-selected' : ''} ${room && isAtSea(room) ? 'at-sea' : ''} ${!isPlayable ? 'outside' : ''} ${room?.areaKind === 'ship' ? 'ship-cell' : ''} ${room?.areaKind === 'noble' ? 'noble-area' : ''} ${fixedBlocked ? 'slash' : ''} ${occupiableObject ? 'occupiable-object' : ''} ${confirmed ? 'confirmed' : ''} ${note?.type === 'candidates' && note.only ? 'only' : ''} ${note?.type === 'occupied' || (note?.type === 'candidates' && note.occupied) ? 'occupied' : ''} ${candidateIds.length ? 'candidates' : ''} ${activeNoteCell === key ? 'active' : ''} ${highlightMatch ? 'highlight-match' : ''} ${showDiagramMap && bedPart === 'first' ? 'map-bed-anchor' : ''}`} style={isPlayable && roomIndex !== undefined ? { backgroundColor: showDiagramMap && (room && isAtSea(room)) ? 'transparent' : ROOM_COLORS[roomIndex % ROOM_COLORS.length], width: deductionCellSize, height: deductionCellSize } : { width: deductionCellSize, height: deductionCellSize }} disabled={!!viewPoint} aria-pressed={activeNoteCell === key} onFocus={() => { setActiveNoteCell(key); if (personChoices?.cell !== key) setPersonChoices(null); }} onClick={() => setActiveNoteCell(key)} onKeyDown={(event) => handleNoteKeyDown(event, key)} aria-label={`Row ${row + 1}, column ${col + 1}: ${!isPlayable ? 'outside map' : fixedBlocked ? 'blocked by furniture' : confirmed ? `confirmed ${confirmed.name}` : note?.type === 'occupied' ? 'occupied, person unknown' : note?.type === 'candidates' && note.only ? `only ${puzzle.suspects.find((suspect) => suspect.id === note.suspectIds[0])?.name ?? 'person'} possible${note.occupied ? ', occupied' : ''}` : note?.type === 'candidates' ? `possible ${note.suspectIds.map((id) => puzzle.suspects.find((suspect) => suspect.id === id)?.name).join(', ')}${note.occupied ? ', occupied' : ''}` : note?.type === 'empty' || note?.type === 'blocked' ? 'empty' : 'unmarked'}${room ? ` · ${areaLabel(room, areaNames)}` : ''}`}>
                  {showDiagramMap && isPlayable && <span className="diagram-map-overlay" aria-hidden="true">{sharedKind && shared !== floor && <ObjectMark kind={sharedKind} connections={sharedConnections} className="shared-overlay-object" />}{floorKind && floorKind.art !== 'table' && <ObjectMark kind={floorKind} connections={connections} bedPart={bedPart} bedAxis={bedAxis} bedReverse={floor?.bedDirection === 'W' || floor?.bedDirection === 'N'} />}{wallObjects.map((object) => { const kind = kindById.get(object.kindId); return kind && <ObjectMark key={object.id} kind={kind} className={`wall-object wall-${object.side?.toLowerCase()}${object.side && wallHighlightSides.includes(object.side) ? ' wall-highlight' : ''}`} />; })}</span>}
                  {isPlayable && puzzle.cellMarkers.filter((marker) => marker.cell === key).map((marker) => { const definition = MARKERS.find((item) => item.kind === marker.kind); const isGlyph = marker.kind === 'anubis' || marker.kind === 'ra'; return definition && <span key={marker.kind} className="special-cell-marker" style={{ borderColor: definition.color }} title={definition.label}><span className={isGlyph ? 'glyph-badge' : undefined} style={isGlyph ? undefined : { backgroundColor: definition.color }}>{isGlyph ? <img src={`/markers/${marker.kind}.svg`} alt="" /> : definition.symbol}</span></span>; })}
                  {!showDiagramMap && ghost?.cells.includes(key) && <span className="ghost-deck-tint" aria-hidden="true" />}
                  {puzzle.diagramStyle === 'volume2' && occupiableObject && !showDiagramMap && <span className="diagram-occupiable-symbol" data-span={bedPart && `${bedAxis}-${bedPart}`} aria-hidden="true" />}
                  <span className="deduction-mark">{mark}</span>
                  {diagramWalls?.top && <span className="deduction-wall deduction-wall-top" aria-hidden="true" />}{diagramWalls?.left && <span className="deduction-wall deduction-wall-left" aria-hidden="true" />}{diagramWalls?.bottom && <span className="deduction-wall deduction-wall-bottom" aria-hidden="true" />}{diagramWalls?.right && <span className="deduction-wall deduction-wall-right" aria-hidden="true" />}
                  {wallHighlightSides.map((side) => <span key={`wall-hl-${side}`} className={`wall-furniture-highlight wall-furniture-highlight-${side.toLowerCase()}`} aria-hidden="true" />)}
                </button>;
              })}{showDiagramMap && <TableLayer shapes={tables} rows={puzzle.rows} cols={puzzle.cols} className="diagram-table-layer" />}{puzzle.vertexObjects.map((object) => { const [row, col] = coordinates(object.vertex); return <span key={object.id} className="vertex-object" style={{ top: `${row / puzzle.rows * 100}%`, left: `${col / puzzle.cols * 100}%` }} title="Cat beside four cells"><img src="/objects/egypt-cat.png" alt="" /></span>; })}</div>
                </NumberedGrid>
              </div><div className={`deduction-side ${playTab === 'clues' ? 'with-clue-list' : ''}`}>
                <div className="grid-context">
                  {!viewPoint && gridFocus && region && <SelectionPencils focus={gridFocus} label={region.label}
                    cells={region.cells} puzzle={puzzle} state={deduction} hidden={!!activeNoteCell}
                    onPencil={(id) => setBranchWorkspace((current) => pencilSelection(current, puzzle, region.cells, id))} />}
                  {(viewPoint || activeNoteCell || !region) && <CellContext puzzle={puzzle} state={deduction}
                    cell={viewPoint ? null : activeNoteCell} blocked={selectedBlocked}
                    onClear={(id, key) => setBranchWorkspace((current) => removeConfirmedCandidate(current, id, key))}
                    onFill={(key, axis) => setBranchWorkspace((current) => fillLineWithXs(current, puzzle, key, axis))} />}
                </div>
                {puzzle.rules.ghostFrigate && <section className="deduction-side-card ghost-guide" aria-label="Ghost Frigate">
                  <div><strong>Ghost Frigate</strong>
                    <button type="button" disabled={!ghost || !!viewPoint} onClick={() => tryGhostFrigate()}>Clear ship</button>
                  </div>
                  <p>Choose the top left cell of the 3 × 2 deck. You can still try crossed-out positions.</p>
                  <div className="ghost-positions">
                    {[...shipOptions.keys()].map((anchor) => {
                      const [r, c] = coordinates(anchor);
                      const excluded = deduction.excludedAnchors?.includes(anchor);
                      const label = `R${r + 1} C${c + 1}`;
                      const action = `${excluded ? 'Restore' : 'Rule out'} ${label}`;
                      return <div key={anchor} className={excluded ? 'ghost-position excluded' : 'ghost-position'}>
                        <button type="button" disabled={!!viewPoint}
                          aria-description={excluded ? 'Ruled out. Select to try this position.' : undefined}
                          aria-pressed={deduction.ghostAnchor === anchor} title={`Rows ${r + 1}–${r + 2}, columns ${c + 1}–${c + 3}`}
                          onClick={() => tryGhostFrigate(anchor)}>{label}</button>
                        <button type="button" disabled={!!viewPoint} aria-label={action} title={action}
                          onClick={() => setBranchWorkspace((current) => toggleGhostExclusion(current, anchor))}>
                          {excluded ? '↶' : '×'}
                        </button>
                      </div>;
                    })}
                  </div>
                </section>}
                {puzzle.ships.length > 0 && <div className="deduction-side-card sea-guide">
                  <strong>At sea</strong>
                  <p>Each ship is its own area. Open Water is one area, even when split. Both count as at sea.</p>
                </div>}
                <AreaNameTools areas={areas} clues={puzzle.caseClues} names={areaNames} readOnly={!!viewPoint}
                  focus={gridFocus} onFocus={selectRegion}
                  onChange={(names) => setBranchWorkspace((current) => changeDeduction(current, (state) => ({ ...state, areaNames: names })))} />
                <section className="deduction-side-card clue-carousel" aria-label="Clue carousel"><div className="clue-carousel-head"><strong>Clue {clues.length ? `${Math.min(activeClueIndex, clues.length - 1) + 1} / ${clues.length}` : ''}</strong><div><button type="button" aria-label="Previous clue" disabled={clues.length < 2} onClick={() => setActiveClueIndex((index) => (index - 1 + clues.length) % clues.length)}>‹</button><button type="button" aria-label="Next clue" disabled={clues.length < 2} onClick={() => setActiveClueIndex((index) => (index + 1) % clues.length)}>›</button></div></div>
                  {activeClue ? <><div className="clue-carousel-person">{activeClue.portrait && <img src={activeClue.portrait} alt="" />}<strong>{activeClue.name}{formatPersonRole(puzzle.suspects.find((suspect) => suspect.id === activeClue.id)?.role) ? ` · ${formatPersonRole(puzzle.suspects.find((suspect) => suspect.id === activeClue.id)?.role)}` : ''}{activeClue.isVictim ? ' · Victim' : ''}</strong></div><p>{activeClue.text}</p>{activeClue.isPerson && puzzle.rules.outlawCount !== undefined && outlawToggle(activeClue.id, activeClue.name, !!activeClue.isVictim)}{activeClue.isPerson && <div className="clue-carousel-actions"><button type="button" aria-pressed={highlight?.type === 'person' && highlight.id === activeClue.id} onClick={() => highlightPerson(activeClue.id)}>{highlight?.type === 'person' && highlight.id === activeClue.id ? 'Clear highlight' : 'Highlight person'}</button><button type="button" aria-pressed={consideredSuspectIds.includes(activeClue.id)} onClick={() => toggleConsidered(activeClue.id)}>{consideredSuspectIds.includes(activeClue.id) ? 'Reviewed ✓' : 'Mark reviewed'}</button></div>}</> : <p>No clues entered yet.</p>}
                </section>
                {(usedGlyphs.length > 0 || usedTasks.length > 0) && <section className="deduction-side-card glyph-rules" aria-label="Special square rules"><strong>Special squares</strong><ul>{usedGlyphs.map((glyph) => <li key={glyph.kind}><span className="glyph-rule-icon" style={{ borderColor: glyph.color }}><img src={`/markers/${glyph.kind}.svg`} alt="" /></span><span><strong>Glyph of {glyph.kind === 'ra' ? 'Ra' : 'Anubis'}</strong><small>{glyph.kind === 'ra' ? 'Anyone on this square cannot be alone.' : 'Anyone on this square must be alone.'}</small></span></li>)}{usedTasks.map((task) => <li key={task.kind}><span className="task-rule-icon" style={{ backgroundColor: task.color }}>{task.symbol}</span><span><strong>{task.label}</strong><small>Only someone with this task can occupy this square.</small></span></li>)}</ul></section>}
                <section className="deduction-side-card furniture-highlights" aria-label="Highlight furniture"><strong>Furniture</strong><div className="furniture-highlight-buttons">{furnitureKinds.map((kind) => { const key = furnitureKey(kind); return <button key={key} type="button" aria-label={`Highlight all ${kind.name}`} title={kind.name} aria-pressed={highlight?.type === 'furniture' && highlight.id === key} onClick={() => setHighlight((current) => current?.type === 'furniture' && current.id === key ? null : { type: 'furniture', id: key })}><ObjectMark kind={kind} /></button>; })}</div></section>
                <label className="scratchpad deduction-side-card">Scratch notes<textarea aria-label="Scratch notes" placeholder="Jot down ideas, room possibilities, or anything else…" value={scratchNotes} onChange={(event) => setScratchNotes(event.target.value)} /></label>
              </div></div>
              <details className="grid-help">
                <summary>Grid tips and keyboard shortcuts</summary>
                <p>Select a row, column or area, then type an initial or click a letter. Both uppercase and lowercase add pencil marks. Existing guesses and circles stay in place. Xs, blocked cells, Only marks and confirmed people are skipped. Undo reverses the whole pass. Click a cell to edit just that cell.</p>
                <p>Click a number to highlight a row or column. Shift-click another on the same edge to include the lines between them. The counts only reflect your notes. Open cells include penciled guesses and Only marks, but exclude Xs, blocked cells, circles and confirmed people.</p>
                <p>To fill a line with Xs, select a confirmed person or a circled cell and use the row or column buttons beside the grid.</p>
                <p>Click a cell. Type a lowercase initial to pencil, uppercase to confirm, X for empty or Backspace to clear. O marks a blank cell occupied or a single pencil as Only. Use arrows to move, hold Shift to see the map and press Escape to clear the area highlight.</p>
              </details>
            </section>}
            <div className="panel-heading">
              <div><p className="eyebrow">CASE MAP</p><h2>{puzzle.title}</h2></div>
              <span className="dimension-badge">{puzzle.rows} × {puzzle.cols}</span>
            </div>
            <div className="board-scroll">
              <div
                ref={boardRef}
                className={`board ${mode === 'edit' && (tool === 'room' || tool === 'object' || tool === 'outline') ? 'painting' : ''} ${mode === 'edit' && tool === 'outline' ? 'painting-outline' : ''}`}
                style={{ gridTemplateColumns: `repeat(${puzzle.cols}, minmax(46px, 1fr))` }}
                onPointerDown={beginPaintStroke}
                onPointerMove={continuePaintStroke}
                onPointerUp={endPaintStroke}
                onPointerCancel={endPaintStroke}
              >
                <ShipLayer puzzle={playBoard} />
                {Array.from({ length: puzzle.rows * puzzle.cols }, (_, index) => {
                  const row = Math.floor(index / puzzle.cols);
                  const col = index % puzzle.cols;
                  const key = cell(row, col);
                  const isPlayable = playable.has(key);
                  const roomIndex = roomByCell.get(key);
                  const room = roomIndex === undefined ? undefined : areas[roomIndex];
                  const floorObject = floorObjectsByCell.get(key);
                  const sharedObject = sharedObjectsByCell.get(key);
                  const sharedKind = sharedObject && kindById.get(sharedObject.kindId);
                  const sharedConnections = sharedObject && (['N', 'E', 'S', 'W'] as const).filter((side) => {
                    const adjacent = side === 'N' ? cell(row - 1, col) : side === 'S' ? cell(row + 1, col) : side === 'E' ? cell(row, col + 1) : cell(row, col - 1);
                    return sharedObjectsByCell.get(adjacent)?.kindId === sharedObject.kindId && roomByCell.get(adjacent) === roomIndex;
                  });
                  const floorKind = floorObject && kindById.get(floorObject.kindId);
                  const spanCells = floorObject?.bedDirection ? objectCells(puzzle, floorObject) : [];
                  const bedPart = spanCells.length === 2 ? (
                    spanCells.map(coordinates).sort((a, b) => a[0] - b[0] || a[1] - b[1])[0].join(',') === key ? 'first' : 'second'
                  ) : undefined;
                  const bedAxis = spanCells.length === 2 && coordinates(spanCells[0])[0] !== coordinates(spanCells[1])[0] ? 'vertical' : 'horizontal';
                  const connections = floorObject && (['N', 'E', 'S', 'W'] as const).filter((side) => {
                    const adjacent = side === 'N' ? cell(row - 1, col) : side === 'S' ? cell(row + 1, col) : side === 'E' ? cell(row, col + 1) : cell(row, col - 1);
                    return floorObjectsByCell.get(adjacent)?.kindId === floorObject.kindId && roomByCell.get(adjacent) === roomIndex;
                  });
                  const wallObjects = wallObjectsByCell.get(key) ?? [];
                  const label = roomLabels.get(key);
                  const canName = mode === 'play' && !viewPoint && room && isUnknownArea(room);
                  const selected = mode === 'edit' && tool === 'room' && puzzle.rooms.some((item) => item.id === selectedRoom && item.cells.includes(key));
                  const roomWalls = isPlayable && roomIndex !== undefined ? {
                    top: row === 0 || roomByCell.get(cell(row - 1, col)) !== roomIndex,
                    left: col === 0 || roomByCell.get(cell(row, col - 1)) !== roomIndex,
                    bottom: row === puzzle.rows - 1 || !playable.has(cell(row + 1, col)),
                    right: col === puzzle.cols - 1 || !playable.has(cell(row, col + 1)),
                  } : null;
                  const tileStyle = isPlayable && roomIndex !== undefined ? {
                    backgroundColor: room && isAtSea(room) ? 'transparent' : ROOM_COLORS[roomIndex % ROOM_COLORS.length],
                  } : undefined;
                  return <div
                    key={key}
                    data-cell={key}
                    className={`cell ${isPlayable ? '' : 'outside'} ${room?.areaKind === 'ship' ? 'ship-cell' : ''} ${selected ? 'room-selected' : ''} ${room?.areaKind === 'noble' ? 'noble-area' : ''} ${floorKind?.art === 'table' || floorKind?.art === 'carpet' || floorKind?.art === 'bed' || sharedKind?.art === 'carpet' ? 'tile-board-cell' : ''} ${bedPart === 'first' ? 'bed-anchor' : ''}`}
                    role={mode === 'edit' && tool !== 'none' ? 'button' : undefined}
                    tabIndex={mode === 'edit' && tool !== 'none' ? 0 : undefined}
                    style={tileStyle}
                    onClick={(event) => { if (mode === 'edit' && (tool === 'room' || tool === 'object') && event.detail > 0) return; handleCell(key); }}
                    aria-label={`Row ${row + 1}, column ${col + 1}${!isPlayable ? ', outside map' : ''}${room ? `, ${areaLabel(room, areaNames)}` : ''}${sharedKind && sharedObject !== floorObject ? `, ${sharedKind.name}` : ''}${floorKind ? `, ${floorKind.name}` : ''}${wallObjects.length ? `, ${wallObjects.map((object) => `${kindById.get(object.kindId)?.name ?? 'Object'} on ${object.side} wall`).join(', ')}` : ''}`}
                    aria-pressed={mode === 'edit' && tool === 'room' ? selected : undefined}
                    onKeyDown={(event) => { if (event.target === event.currentTarget && (event.key === 'Enter' || event.key === ' ')) { event.preventDefault(); handleCell(key); } }}
                  >
                    {isPlayable && <>
                      {puzzle.cellMarkers.filter((marker) => marker.cell === key).map((marker) => { const definition = MARKERS.find((item) => item.kind === marker.kind); const isGlyph = marker.kind === 'anubis' || marker.kind === 'ra'; return definition && <span key={marker.kind} className="special-cell-marker" style={{ borderColor: definition.color }} title={definition.label}><span className={isGlyph ? 'glyph-badge' : undefined} style={isGlyph ? undefined : { backgroundColor: definition.color }}>{isGlyph ? <img src={`/markers/${marker.kind}.svg`} alt="" /> : definition.symbol}</span></span>; })}
                      {roomWalls?.top && <span className="room-wall room-wall-top" aria-hidden="true" />}
                      {roomWalls?.left && <span className="room-wall room-wall-left" aria-hidden="true" />}
                      {roomWalls?.bottom && <span className="room-wall room-wall-bottom" aria-hidden="true" />}
                      {roomWalls?.right && <span className="room-wall room-wall-right" aria-hidden="true" />}
                      {room && label && <span className={`cell-room label-${label.edge}`} style={{ left: label.left, fontSize: label.fontSize }}>
                        {room.areaKind === 'noble' ? '♛ ' : ''}
                        {canName ? <button type="button" title={`Name ${room.name}`} onClick={() => {
                          selectRegion({ type: 'area', id: room.id });
                          document.getElementById('area-name-' + room.id)?.focus();
                        }}>{areaLabel(room, areaNames)}</button> : areaLabel(room, areaNames)}
                      </span>}
                      {sharedKind && sharedObject !== floorObject && <span className="cell-object tile-cell-object shared-cell-object" title={sharedKind.name}><ObjectMark kind={sharedKind} connections={sharedConnections} /></span>}
                      {floorKind && floorKind.art !== 'table' && <span className={`cell-object ${floorKind.art === 'carpet' || floorKind.art === 'bed' || bedPart ? 'tile-cell-object' : ''}`} title={floorKind.name}><ObjectMark kind={floorKind} connections={connections} bedPart={bedPart} bedAxis={bedAxis} bedReverse={floorObject?.bedDirection === 'W' || floorObject?.bedDirection === 'N'} /></span>}
                      {wallObjects.map((object) => {
                        const wallKind = kindById.get(object.kindId);
                        return wallKind && <ObjectMark key={object.id} kind={wallKind} className={`wall-object wall-${object.side?.toLowerCase()}`} />;
                      })}
                      {mode === 'edit' && (tool === 'erase' || (tool === 'object' && kindById.get(selectedKind)?.onWall)) && (['N', 'E', 'S', 'W'] as const).map((side) => {
                        const existing = wallObjects.find((object) => object.side === side);
                        const kind = kindById.get(selectedKind);
                        const available = tool === 'erase' ? !!existing : !!kind && isWallEdge(puzzle, key, side) && (!(kind.id === 'window' || kind.outsideOnly) || isOutsideWallEdge(puzzle, key, side));
                        if (!available) return null;
                        return <span key={side} role="button" tabIndex={0} className={`edge-target edge-${side.toLowerCase()} ${existing ? 'occupied' : ''}`} aria-label={`${tool === 'erase' ? 'Remove' : 'Place'} ${tool === 'erase' ? kindById.get(existing?.kindId ?? '')?.name ?? 'object' : kind?.name} on ${side} wall of row ${row + 1}, column ${col + 1}`} onPointerDown={(event) => event.stopPropagation()} onClick={(event) => {
                          event.stopPropagation();
                          if (tool === 'erase' && existing) updatePuzzle({ ...puzzle, objects: puzzle.objects.filter((object) => object.id !== existing.id) });
                          if (tool === 'object') { setPuzzle((current) => placeObject(current, selectedKind, key, side)); setNotice(''); }
                        }} onKeyDown={(event) => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); event.currentTarget.click(); } }} />;
                      })}
                    </>}
                  </div>;
                })}
                <TableLayer shapes={tables} rows={puzzle.rows} cols={puzzle.cols} className="board-table-layer" />
                {puzzle.vertexObjects.map((object) => { const [row, col] = coordinates(object.vertex); return <span key={object.id} className="vertex-object" style={{ top: `${row / puzzle.rows * 100}%`, left: `${col / puzzle.cols * 100}%` }} title="Cat beside four cells"><img src="/objects/egypt-cat.png" alt="" /></span>; })}
                {mode === 'edit' && tool === 'cat' && Array.from({ length: (puzzle.rows - 1) * (puzzle.cols - 1) }, (_, index) => { const row = Math.floor(index / (puzzle.cols - 1)) + 1; const col = index % (puzzle.cols - 1) + 1; const vertex = cell(row, col); const neighbors = [cell(row - 1, col - 1), cell(row - 1, col), cell(row, col - 1), vertex]; if (neighbors.some((neighbor) => !playable.has(neighbor))) return null; return <button key={vertex} type="button" className="vertex-target" style={{ top: `${row / puzzle.rows * 100}%`, left: `${col / puzzle.cols * 100}%` }} aria-label={`${puzzle.vertexObjects.some((object) => object.vertex === vertex) ? 'Remove' : 'Place'} cat at intersection of row ${row} and ${row + 1}, columns ${col} and ${col + 1}`} onClick={() => updatePuzzle({ ...puzzle, vertexObjects: puzzle.vertexObjects.some((object) => object.vertex === vertex) ? puzzle.vertexObjects.filter((object) => object.vertex !== vertex) : [...puzzle.vertexObjects, { id: crypto.randomUUID(), kind: 'cat', vertex }] })} />; })}
              </div>
            </div>
            <div className="board-footer">
              <span>{puzzle.playable.length} playable cells · {areas.length} areas</span>
              <span>{mode === 'edit' ? (tool === 'object' && kindById.get(selectedKind)?.onWall ? 'Click a highlighted wall edge · click again to remove' : tool === 'object' ? 'Tap or drag to paint · tap the same object again to remove it' : tool === 'room' ? 'Tap or drag to paint' : tool === 'erase' ? 'Tap an object to remove it' : tool === 'outline' ? 'Tap cells to add or remove them' : 'Select Setup, Rooms, or Furniture to edit the map') : 'Illustrated reference map'}</span>
            </div>
          </section>

          <aside className="sidebar" ref={sidebarRef}>
            {mode === 'edit' ? <>
              <nav className="sidebar-tabs" aria-label="Case builder steps">{([['setup', 'Setup'], ['rooms', 'Rooms'], ['furniture', 'Furniture'], ['markers', 'Markers'], ['people', 'Clues'], ['rules', 'Rules']] as const).map(([value, label]) => <button key={value} type="button" className={editorTab === value ? 'active' : ''} aria-current={editorTab === value ? 'step' : undefined} onClick={() => { setEditorTab(value); setTool(value === 'setup' ? 'outline' : value === 'rooms' ? 'room' : value === 'furniture' ? 'object' : value === 'markers' ? 'marker' : 'none'); }}>{label}</button>)}</nav>
              {editorTab === 'markers' && <section className="card"><div className="card-title"><h2>Special squares</h2></div><p className="hint">Choose a glyph or task, then click a square. Click it again to remove it.</p><div className="marker-picker">{MARKERS.map((marker) => <button key={marker.kind} type="button" className={tool === 'marker' && selectedMarker === marker.kind ? 'selected' : ''} onClick={() => { setSelectedMarker(marker.kind); setTool('marker'); }}><span style={{ color: marker.color }}>{marker.kind === 'anubis' || marker.kind === 'ra' ? <img src={`/markers/${marker.kind}.svg`} alt="" /> : marker.symbol}</span> {marker.label}</button>)}</div><div className="card-title"><h2>Intersections</h2></div><button type="button" className={tool === 'cat' ? 'furniture-erase selected' : 'furniture-erase'} onClick={() => setTool('cat')}>Cat · click between four cells</button></section>}
              {editorTab === 'setup' && <section className="card">
                <div className="card-title"><h2>Case setup</h2></div>
                <label>Case title<input value={puzzle.title} onChange={(event) => updatePuzzle({ ...puzzle, title: event.target.value })} /></label>
                <label>Diagram style<select value={puzzle.diagramStyle} onChange={(event) => updatePuzzle({ ...puzzle, diagramStyle: event.target.value as 'classic' | 'volume2' })}><option value="classic">Classic</option><option value="volume2">Volume 2 paper</option></select></label>
                <div className="two-fields">
                  <label>Rows<input type="number" min="1" max="24" value={puzzle.rows} onChange={(event) => setDimension('rows', Number(event.target.value))} /></label>
                  <label>Columns<input type="number" min="1" max="24" value={puzzle.cols} onChange={(event) => setDimension('cols', Number(event.target.value))} /></label>
                </div>
                <p className="hint">On Setup, click or drag cells to add or remove them from the map. Empty cells show a dashed outline while this tool is active.</p>
              </section>}

              {editorTab === 'rooms' && <section className="card">
                <div className="card-title"><h2>Rooms</h2></div>
                {puzzle.rooms.map((room, index) => <div className="list-row" key={room.id}>
                  <button type="button" className={`swatch ${selectedRoom === room.id ? 'chosen' : ''}`} style={{ backgroundColor: ROOM_COLORS[index % ROOM_COLORS.length] }} onClick={() => { setSelectedRoom(room.id); setTool('room'); }} aria-label={`Paint ${room.name}`} />
                  <input aria-label={`Room ${index + 1} name`} value={room.name} onChange={(event) => updatePuzzle({ ...puzzle, rooms: puzzle.rooms.map((item) => item.id === room.id ? { ...item, name: event.target.value } : item) })} />
                  <span className="count">{room.cells.length}</span>
                  <button type="button" className="icon-button" onClick={() => removeRoom(room.id)} disabled={puzzle.rooms.length < 2} aria-label={`Remove ${room.name}`}>×</button>
                </div>)}
                {puzzle.rooms.map((room) => <label key={`${room.id}-terrain`} className="ship-editor">{room.name} terrain<select value={room.terrain ?? ''} onChange={(event) => updatePuzzle({ ...puzzle, rooms: puzzle.rooms.map((item) => item.id === room.id ? { ...item, terrain: event.target.value || undefined } : item) })}><option value="">Default</option><option value="water">Water</option></select></label>)}
                {puzzle.rooms.map((room) => <label key={`${room.id}-area-kind`} className="ship-editor">{room.name} area<select value={room.areaKind ?? ''} onChange={(event) => updatePuzzle({ ...puzzle, rooms: puzzle.rooms.map((item) => item.id === room.id ? { ...item, areaKind: event.target.value || undefined } : item) })}><option value="">Common</option><option value="noble">Noble</option></select></label>)}
                <div className="ship-editor"><strong>Ships</strong><p className="hint">Each ship is a separate area. Its deck and open Water both count as at sea.</p></div>
                {puzzle.ships.map((ship) => { const bounds = shipBounds(ship); const updateShip = (type: typeof ship.type, orientation: typeof ship.orientation, row: number, col: number) => { const size = SHIP_SIZES[type]; const rows = orientation === 'horizontal' ? size[0] : size[1]; const cols = orientation === 'horizontal' ? size[1] : size[0]; updatePuzzle({ ...puzzle, ships: puzzle.ships.map((item) => item.id === ship.id ? { ...item, type, orientation, cells: Array.from({ length: rows * cols }, (_, index) => cell(row + Math.floor(index / cols), col + index % cols)) } : item) }); }; return <div className="ship-editor" key={ship.id}>
                  <label>Name<input placeholder="Automatic" value={ship.name ?? ''} onChange={(event) => updatePuzzle({ ...puzzle, ships: puzzle.ships.map((other) => other.id === ship.id ? { ...other, name: event.target.value.trim() ? event.target.value : undefined } : other) })} /></label>
                  <label>Type<select value={ship.type} onChange={(event) => updateShip(event.target.value as typeof ship.type, ship.orientation, bounds?.row ?? 0, bounds?.col ?? 0)}><option value="sloop">Sloop</option><option value="frigate">Frigate</option><option value="galleon">Galleon</option></select></label>
                  <label>Orientation<select value={ship.orientation} onChange={(event) => updateShip(ship.type, event.target.value as typeof ship.orientation, bounds?.row ?? 0, bounds?.col ?? 0)}><option value="horizontal">Horizontal</option><option value="vertical">Vertical</option></select></label>
                  <label>Row<input type="number" min="1" max={puzzle.rows} value={(bounds?.row ?? 0) + 1} onChange={(event) => updateShip(ship.type, ship.orientation, Math.max(0, Number(event.target.value) - 1), bounds?.col ?? 0)} /></label>
                  <label>Column<input type="number" min="1" max={puzzle.cols} value={(bounds?.col ?? 0) + 1} onChange={(event) => updateShip(ship.type, ship.orientation, bounds?.row ?? 0, Math.max(0, Number(event.target.value) - 1))} /></label>
                  <button type="button" className="icon-button" onClick={() => updatePuzzle({ ...puzzle, ships: puzzle.ships.filter((item) => item.id !== ship.id) })} aria-label="Remove ship">×</button>
                </div>; })}
                <button type="button" className="text-button" onClick={() => updatePuzzle({ ...puzzle, ships: [...puzzle.ships, { id: crypto.randomUUID(), type: 'sloop', orientation: 'horizontal', cells: [cell(0, 0), cell(0, 1)] }] })}>+ Add ship</button>
                <button type="button" className="text-button" onClick={addRoom}>+ Add room</button>
              </section>}

              {editorTab === 'furniture' && <section className="card">
                <div className="card-title"><h2>Furniture</h2></div>
                <p className="hint">Select an object below to place it. Click the same object on a cell again to remove it.</p>
                <button type="button" className={`furniture-erase ${tool === 'erase' ? 'selected' : ''}`} aria-pressed={tool === 'erase'} onClick={() => setTool('erase')}>Erase object</button>
                <div className="kind-list">{puzzle.objectKinds.map((kind) => <div className={`kind-row ${selectedKind === kind.id && tool === 'object' ? 'chosen' : ''}`} key={kind.id}>
                  <button type="button" className="kind-picker" aria-label={`Place ${kind.name}`} aria-pressed={selectedKind === kind.id && tool === 'object'} onClick={() => { setSelectedKind(kind.id); setTool('object'); }}>
                    <ObjectMark kind={kind} className="kind-symbol" />
                  </button>
                  <div className="kind-fields">
                    <input aria-label={`${kind.name} type name`} value={kind.name} onChange={(event) => updatePuzzle({ ...puzzle, objectKinds: puzzle.objectKinds.map((item) => item.id === kind.id ? { ...item, name: event.target.value } : item) })} />
                    <select className="art-select" aria-label={`${kind.name} artwork`} value={kind.art} disabled={kind.onWall} onChange={(event) => updatePuzzle({ ...puzzle, objectKinds: puzzle.objectKinds.map((item) => item.id === kind.id ? { ...item, art: event.target.value as Puzzle['objectKinds'][number]['art'] } : item) })}>
                      {(kind.onWall ? ['bar'] as const : OBJECT_ART.filter((art) => art !== 'bar')).map((art) => <option key={art} value={art}>{art === 'tv' ? 'TV' : art === 'custom' ? 'Letter' : art[0].toUpperCase() + art.slice(1)}</option>)}
                    </select>
                    <div className="kind-flags">
                      <label className="checkbox-label"><input type="checkbox" checked={kind.canOccupy} onChange={(event) => updatePuzzle({ ...puzzle, objectKinds: puzzle.objectKinds.map((item) => item.id === kind.id ? { ...item, canOccupy: event.target.checked } : item) })} /> Can occupy</label>
                      {!kind.onWall && <label className="checkbox-label"><input type="checkbox" checked={kind.canShareCell} onChange={(event) => updatePuzzle({ ...puzzle, objectKinds: puzzle.objectKinds.map((item) => item.id === kind.id ? { ...item, canShareCell: event.target.checked } : item) })} /> Allow furniture on top</label>}
                      <label className="checkbox-label" title={puzzle.objects.some((object) => object.kindId === kind.id) ? 'Remove placed copies before changing wall placement.' : undefined}><input type="checkbox" checked={kind.onWall} disabled={puzzle.objects.some((object) => object.kindId === kind.id)} onChange={(event) => updatePuzzle({ ...puzzle, objectKinds: puzzle.objectKinds.map((item) => item.id === kind.id ? { ...item, onWall: event.target.checked, art: event.target.checked ? 'bar' : 'custom' } : item) })} /> On wall</label>
                      {kind.onWall && <label className="checkbox-label"><input type="checkbox" checked={kind.id === 'window' || kind.outsideOnly} disabled={kind.id === 'window'} onChange={(event) => updatePuzzle({ ...puzzle, objectKinds: puzzle.objectKinds.map((item) => item.id === kind.id ? { ...item, outsideOnly: event.target.checked } : item) })} /> Outside only</label>}
                    </div>
                  </div>
                  <button type="button" className="icon-button" aria-label={`Remove ${kind.name} type and its placed copies`} onClick={() => removeObjectKind(kind.id)}>×</button>
                </div>)}</div>
                <button type="button" className="text-button" onClick={addObjectKind}>+ Add custom object</button>
                {tool === 'object' && kindById.get(selectedKind)?.onWall && <p className="hint">Highlighted wall edges are placement targets. Windows are limited to outside walls.</p>}
                {tool === 'object' && kindById.get(selectedKind)?.art === 'bed' && <div className="bed-direction" role="group" aria-label="Bed direction"><span>Bed extends</span>{([['E', 'Right'], ['S', 'Down'], ['W', 'Left'], ['N', 'Up']] as const).map(([value, label]) => <button key={value} type="button" className={bedDirection === value ? 'selected' : ''} onClick={() => setBedDirection(value)}>{label}</button>)}</div>}
              </section>}

              {editorTab === 'people' && <section className="card">
                <div className="card-title"><h2>Clues</h2></div>
                {puzzle.suspects.map((suspect, index) => <div className="person-editor" key={suspect.id}>
                  <div className="person-header"><span className="person-number">{index + 1}</span>{suspect.portrait && <img className="person-editor-portrait" src={suspect.portrait} alt={`${suspect.name} portrait`} />}<input aria-label={`Person ${index + 1} name`} value={suspect.name} onChange={(event) => updatePuzzle({ ...puzzle, suspects: puzzle.suspects.map((item) => item.id === suspect.id ? { ...item, name: event.target.value } : item) })} /><button type="button" className="icon-button" aria-label={`Remove ${suspect.name}`} onClick={() => removeSuspect(suspect.id)}>×</button></div>
                  <label className="portrait-upload">{suspect.portrait ? 'Change portrait' : 'Add portrait'}<input type="file" accept="image/*" aria-label={`${suspect.name} portrait image`} onChange={(event) => { void uploadPortrait(suspect.id, event.target.files?.[0]); event.target.value = ''; }} /></label>
                  <textarea aria-label={`${suspect.name} clue`} placeholder="Their clue, exactly as printed" value={suspect.clue} rows={2} onChange={(event) => updatePuzzle({ ...puzzle, suspects: puzzle.suspects.map((item) => item.id === suspect.id ? { ...item, clue: event.target.value, clueCheck: undefined } : item) })} />
                  <ClueCheckEditor person={suspect} puzzle={puzzle} onChange={updatePuzzle} />
                  <label className="checkbox-label"><input type="checkbox" checked={suspect.isVictim} onChange={(event) => updatePuzzle({ ...puzzle, suspects: puzzle.suspects.map((item) => item.id === suspect.id ? { ...item, isVictim: event.target.checked } : item) })} /> Victim</label>
                  <label>Role<select aria-label={`${suspect.name} role`} value={suspect.role ?? ''} onChange={(event) => updatePuzzle({ ...puzzle, suspects: puzzle.suspects.map((item) => item.id === suspect.id ? { ...item, role: event.target.value || undefined } : item) })}><option value="">None</option>{PERSON_ROLES.map((role) => <option key={role} value={role}>{role[0].toUpperCase() + role.slice(1)}</option>)}</select></label>
                  <div className="task-editor" role="group" aria-label={`${suspect.name} known tasks`}>{TASK_KINDS.map((task) => <label key={task} className="checkbox-label"><input type="checkbox" checked={suspect.tasks.includes(task)} onChange={(event) => updatePuzzle({ ...puzzle, suspects: puzzle.suspects.map((item) => item.id === suspect.id ? { ...item, tasks: event.target.checked ? [...item.tasks, task] : item.tasks.filter((value) => value !== task) } : item) })} /> {task}</label>)}</div>
                </div>)}
                <button type="button" className="text-button" onClick={addSuspect}>+ Add person</button>
                <label>Case-wide clues<textarea rows={3} placeholder="One clue per line" value={puzzle.caseClues.join('\n')} onChange={(event) => updatePuzzle(editCaseClues(puzzle, event.target.value))} /></label>
                {puzzle.caseClues.map((_, i) => <ClueCheckEditor key={i} line={i} puzzle={puzzle} onChange={updatePuzzle} />)}
              </section>}

              {editorTab === 'rules' && <section className="card">
                <div className="card-title"><h2>Special rules</h2></div>
                <p className="hint">Only fill these when the case explicitly states a count.</p>
                <div className="three-fields">
                  {([['emptyRows', 'Empty rows'], ['emptyCols', 'Empty columns'], ['emptyRooms', 'Empty rooms']] as const).map(([key, label]) => <label key={key}>{label}<input type="number" min="0" step="1" value={puzzle.rules[key] ?? ''} onChange={(event) => setRule(key, event.target.value)} /></label>)}
                </div>
                <label>Outlaws<input type="number" min="0" max={Math.max(0, puzzle.suspects.filter((suspect) => !suspect.isVictim).length)} step="1" value={puzzle.rules.outlawCount ?? ''} onChange={(event) => { const rules = { ...puzzle.rules }; if (event.target.value === '') delete rules.outlawCount; else rules.outlawCount = Number(event.target.value); updatePuzzle({ ...puzzle, rules }); }} /></label>
                <div className="three-fields">{TASK_KINDS.map((task) => <label key={task}>{task} count<input type="number" min="0" step="1" value={puzzle.rules.taskCounts[task] ?? ''} onChange={(event) => { const taskCounts = { ...puzzle.rules.taskCounts }; if (event.target.value === '') delete taskCounts[task]; else taskCounts[task] = Number(event.target.value); updatePuzzle({ ...puzzle, rules: { ...puzzle.rules, taskCounts } }); }} /></label>)}</div>
              </section>}

              {setupProblems.length > 0 && <section className="card issue-card"><h2>Before playing</h2><ul>{setupProblems.map((problem) => <li key={problem}>{problem}</li>)}</ul></section>}
              <section className="card actions-card">
                <button type="button" className="primary-button" onClick={() => { if (setupProblems.length) { setNotice(setupProblems[0]); return; } setMode('play'); setNotice(''); }}>Play this case →</button>
                <div className="secondary-actions"><button type="button" onClick={downloadPuzzle}>Export JSON</button><label className="file-button">Import JSON<input type="file" accept="application/json,.json" onChange={(event) => { void importPuzzle(event.target.files?.[0]); event.target.value = ''; }} /></label><button type="button" onClick={newCase}>New case</button></div>
              </section>
            </> : <>
              <nav className="sidebar-tabs play-tabs" aria-label="Play case panels">{([['clues', 'Clues'], ['checks', 'Checks']] as const).map(([value, label]) => <button key={value} type="button" className={playTab === value ? 'active' : ''} onClick={() => setPlayTab(value)}>{label}</button>)}</nav>
              {playTab === 'clues' && <section className="card clues-card" aria-label="Clues" tabIndex={0}>
                <div className="card-title"><h2>Clues</h2></div>
                {puzzle.caseClues.filter(Boolean).map((clue, index) => <p className="clue" key={index}>{clue}</p>)}
                <p className="hint">Click a portrait to highlight their marks. Check a person when you’ve considered every spot.</p>
                {puzzle.rules.outlawCount !== undefined && <p className="hint">Outlaws: {Object.values(outlawMarks).filter((mark) => mark === 'outlaw').length} / {puzzle.rules.outlawCount} identified. The victim cannot be an outlaw.</p>}
                <div className="person-clues">{puzzle.suspects.map((suspect) => {
                const placed = placements.find((item) => item.suspectId === suspect.id);
                return <div className="person-clue" key={suspect.id}><div className="person-clue-heading"><button type="button" className="portrait-highlight" aria-pressed={highlight?.type === 'person' && highlight.id === suspect.id} aria-label={`Highlight ${suspect.name} on the grid`} title={`Highlight ${suspect.name} on the grid`} onClick={() => highlightPerson(suspect.id)}>{suspect.portrait ? <img className="person-portrait" src={suspect.portrait} alt={`${suspect.name} portrait`} /> : <span className="suspect-avatar">{suspectLetter(suspect.id)}</span>}</button><div className="person-clue-copy"><strong>{suspectLetter(suspect.id)} · {suspect.name}{formatPersonRole(suspect.role) ? ` · ${formatPersonRole(suspect.role)}` : ''}{suspect.isVictim ? ' · Victim' : ''}</strong><p>{suspect.clue.trim() || 'No clue entered.'}</p>{placed && <small>Placed at row {coordinates(placed.cell)[0] + 1}, column {coordinates(placed.cell)[1] + 1}</small>}{puzzle.rules.outlawCount !== undefined && outlawToggle(suspect.id, suspect.name, !!suspect.isVictim)}</div><label className="checkbox-label considered-check"><input type="checkbox" checked={consideredSuspectIds.includes(suspect.id)} onChange={() => toggleConsidered(suspect.id)} aria-label={`${suspect.name} fully considered`} /></label></div></div>;
              })}</div>{!puzzle.caseClues.some(Boolean) && puzzle.suspects.length === 0 && <p className="empty-note">No clues entered yet.</p>}</section>}
              {playTab === 'checks' && playProblems.length > 0 && <section className="card issue-card" role="status"><h2>Check these placements</h2><ul>{playProblems.map((problem) => <li key={problem}>{problem}</li>)}</ul></section>}
              {playTab === 'checks' && playProblems.length === 0 && <section className="card good-card"><strong>No placement conflicts</strong><p>Only confirmed clue checks and case rules are applied. Empty counts are checked once everyone is placed.</p></section>}
              <button type="button" className="text-button back-button" onClick={() => setMode('edit')}>← Edit this case</button>
            </>}
          </aside>
        </div>
        </>}
      </main>
    </div>
  );
}
