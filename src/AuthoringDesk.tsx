import { useEffect, useMemo, useState } from 'react';
import { scanDraft, type ScanGeometry } from './scanDraft';
import { CaseScanner } from './CaseScanner';
import { ManualAi } from './ManualAi';
import type { AcceptedCase } from './answerCheck';
import { BoardCropTool, type BoardPrep } from './BoardCropTool';
import { CaseMap, DIAGRAM_ROOM_COLORS } from './CaseMap';
import { ImageLightbox } from './ImageLightbox';
import { cell, coordinates, parsePuzzle, playAreas, validatePuzzle, type Cell, type Puzzle } from './puzzle';
import { spriteForKind, useAssetCatalog } from './objectAssets';

const API = '/authoring-api';

type CaseStatus = {
  id: string;
  solveStatus?: 'unique' | 'multiple' | 'impossible' | 'timeout' | 'unsupported';
  title: string;
  status: string;
  message: string;
  revision: number;
  stage?: string;
  puzzleReady?: boolean;
  accepted?: boolean;
  puzzle?: unknown;
  images?: { board: string; people: string; map: string; diagram: string; roomsCv?: string; roomsLocked?: string; wallsCanvas?: string };
  artifacts?: { diagram?: boolean; map?: boolean; puzzle?: boolean; thr?: boolean; rooms?: boolean };
  geometry?: ScanGeometry;
  thr?: number;
  thrOptions?: {
    options?: { thr: number; image: string; rooms?: number; room_sizes?: number[]; Hb?: number; Vb?: number }[];
    sweep?: string | null;
    deshade?: string | null;
    working_base?: string | null;
  } | null;
  thrChoice?: { thr?: number } | null;
  roomsLock?: { rooms?: { name?: string; cells?: string[] }[] } | null;
  diagramLayout?: {
    image?: string;
    width?: number | null;
    height?: number | null;
    rows?: number | null;
    cols?: number | null;
    h?: number[] | null;
    v?: number[] | null;
  } | null;
  reviews?: { note: string; cell?: string | null; at: string }[];
  boardName?: string;
  peopleName?: string;
  harness?: string;
  agentRunning?: boolean;
  createdAt?: string;
  updatedAt?: string;
  prep?: BoardPrep | null;
  prepReady?: boolean;
  camera?: boolean;
  manual?: boolean;
};

const WORKING = new Set(['queued', 'running']);
const WAITING = new Set(['needs_agent', 'fixing']);

function elapsedLabel(startedAt: string | undefined, now: number): string | null {
  if (!startedAt) return null;
  const seconds = Math.max(0, Math.round((now - Date.parse(startedAt)) / 1000));
  if (!Number.isFinite(seconds)) return null;
  const minutes = Math.floor(seconds / 60);
  const rest = seconds % 60;
  return minutes ? `${minutes}m ${rest}s` : `${rest}s`;
}

function statusLabel(status: string): string {
  if (status === 'queued') return 'Starting';
  if (status === 'running') return 'Measuring';
  if (status === 'needs_agent') return 'Waiting';
  if (status === 'fixing') return 'Correcting';
  if (status === 'review') return 'Ready';
  if (status === 'accepted') return 'In library';
  if (status === 'error') return 'Stopped';
  if (status === 'cancelled') return 'Cancelled';
  return status.replace('_', ' ');
}

function progressHeading(active: CaseStatus): string {
  if (active.manual && WAITING.has(active.status)) return 'Manual AI';
  if (active.status === 'running' || active.status === 'queued') return 'Pipeline running';
  if ((active.status === 'needs_agent' || active.status === 'fixing') && active.stage === 'thr') return 'Waiting for wall cutoff';
  if ((active.status === 'needs_agent' || active.status === 'fixing') && active.stage === 'rooms') return 'Waiting for room boundaries';
  if (active.status === 'needs_agent' || active.status === 'fixing') return 'Waiting for identification';
  if (active.status === 'error') return 'Pipeline stopped';
  if (active.status === 'cancelled') return 'Run cancelled';
  if (active.status === 'accepted') return 'Added to the library';
  return 'Preview ready';
}

function progressMessage(active: CaseStatus): string {
  if (active.manual && WAITING.has(active.status) && active.harness === 'none') return active.message;
  if (active.manual && WAITING.has(active.status)) return active.stage === 'rooms'
    ? 'The prompt includes uncertain room edges. Your chat can check them while reading the clues.'
    : 'The grid is measured. Bring back the reply to preview the map and check the puzzle.';
  if (active.solveStatus && (active.status === 'review' || active.status === 'accepted')) {
    return {
      unique: 'One solution verified. Answer checking is available in play.',
      multiple: 'Several solutions fit. Check the map and clues for missing details.',
      impossible: 'No solution fits. Check room boundaries, objects and clues.',
      timeout: 'The solver reached its time limit. You can still play this case.',
      unsupported: 'Some rules are outside the solver’s coverage. You can still play this case.',
    }[active.solveStatus];
  }
  if (active.camera && active.stage === 'rooms') return active.harness === 'none'
    ? 'Some boundaries need review. Connect a local agent and retry room boundaries.'
    : 'Checking flagged boundaries against the map and diagram.';
  if ((active.status === 'needs_agent' || active.status === 'fixing') && active.harness === 'none' && active.stage === 'thr') {
    return 'Measuring is finished. The four wall cutoffs are below. An agent needs to pick the one that best matches the printed diagram.';
  }
  if ((active.status === 'needs_agent' || active.status === 'fixing') && active.harness === 'none' && active.stage === 'rooms') {
    return 'Wall cutoff chosen. An agent locks rooms using the color map (names + colors) and labeled diagram; thr/CV are hints only.';
  }
  if ((active.status === 'needs_agent' || active.status === 'fixing') && active.harness === 'none') {
    return 'Measuring is finished. Identification is waiting because no local agent command is connected. Retry identification after connecting one, or remove this run.';
  }
  return active.message;
}

function progressSteps(active: CaseStatus) {
  const stage = active.stage ?? '';
  const waitingThr = (active.status === 'needs_agent' || active.status === 'fixing') && stage === 'thr';
  const waitingRooms = (active.status === 'needs_agent' || active.status === 'fixing') && stage === 'rooms';
  const afterThr = Boolean(active.thrChoice?.thr) || Boolean(active.thr) || ['label', 'rooms', 'identify', 'review', 'accepted'].includes(stage);
  const afterRooms = Boolean(active.roomsLock?.rooms?.length) || ['identify', 'review', 'accepted'].includes(stage) || (active.puzzleReady && stage !== 'rooms');
  const labeled = Boolean(active.artifacts?.map && active.artifacts?.diagram)
    || ['rooms', 'identify', 'review', 'accepted'].includes(stage)
    || ((active.status === 'needs_agent' || active.status === 'fixing') && stage !== 'thr')
    || active.status === 'review'
    || active.status === 'accepted';
  const measured = labeled
    || waitingThr
    || afterThr
    || Boolean(active.geometry?.rows)
    || ['align', 'walls', 'label', 'thr'].includes(stage);
  const measuring = active.status === 'running' && !waitingThr && !labeled && (stage === 'measure' || stage === 'upload' || stage === 'align' || stage === 'walls' || stage === '' || !measured);
  const pickingThr = waitingThr || (active.status === 'running' && stage === 'walls');
  const labeling = active.status === 'running' && stage === 'label';
  const lockingRooms = waitingRooms;
  const reviewing = active.status === 'review' || active.status === 'accepted';
  const identifying = (active.status === 'needs_agent' || active.status === 'fixing') && stage === 'identify';
  return [
    { id: 'upload', label: 'Images saved', done: active.status !== 'queued', current: active.status === 'queued' },
    { id: 'measure', label: 'Measure the grid', done: measured || afterRooms || reviewing, current: measuring },
    ...(active.camera ? [] : [{ id: 'thr', label: 'Pick wall cutoff', done: afterThr || afterRooms || reviewing, current: pickingThr }]),
    { id: 'label', label: 'Label the map and diagram', done: labeled || afterRooms || reviewing, current: labeling },
    { id: 'rooms', label: 'Lock room boundaries', done: afterRooms || reviewing, current: lockingRooms },
    { id: 'identify', label: 'Identify objects and clues', done: reviewing, current: identifying },
    { id: 'review', label: 'Ready to review', done: reviewing, current: active.status === 'review' },
  ];
}

function cellBounds(index: number, count: number, lines: number[] | null | undefined, size: number) {
  if (lines && lines.length === count + 1 && size > 0) {
    const start = lines[index] ?? 0;
    const end = lines[index + 1] ?? size;
    return { start: (start / size) * 100, span: ((end - start) / size) * 100 };
  }
  return { start: (index / count) * 100, span: 100 / count };
}

function DiagramRooms({ puzzle, src, layout }: { puzzle: Puzzle; src: string; layout?: CaseStatus['diagramLayout'] }) {
  const areas = useMemo(() => playAreas(puzzle), [puzzle]);
  const roomByCell = useMemo(() => {
    const byCell = new Map<string, number>();
    areas.forEach((room, index) => room.cells.forEach((key) => byCell.set(key, index)));
    return byCell;
  }, [areas]);
  const width = layout?.width || 1;
  const height = layout?.height || 1;
  const rooms = useMemo(() => areas.flatMap((room, roomIndex) => room.cells.map((key) => {
    const [row, col] = coordinates(key);
    const roomIndexForCell = roomByCell.get(key) ?? roomIndex;
    const vertical = cellBounds(col, puzzle.cols, layout?.v, width);
    const horizontal = cellBounds(row, puzzle.rows, layout?.h, height);
    const walls = {
      top: roomByCell.get(cell(row - 1, col)) !== roomIndexForCell,
      left: roomByCell.get(cell(row, col - 1)) !== roomIndexForCell,
      bottom: roomByCell.get(cell(row + 1, col)) !== roomIndexForCell,
      right: roomByCell.get(cell(row, col + 1)) !== roomIndexForCell,
    };
    return { key, roomIndexForCell, vertical, horizontal, walls };
  })), [layout?.h, layout?.v, puzzle.cols, areas, puzzle.rows, roomByCell, width, height]);
  return (
    <figure className="authoring-diagram-rooms">
      <div className="authoring-diagram-stage">
        <img src={src} alt="Diagram with room colors and boundaries" />
        {rooms.map(({ key, roomIndexForCell, vertical, horizontal, walls }) => (
          <span
            key={key}
            className="authoring-diagram-cell"
            style={{
              left: `${vertical.start}%`,
              top: `${horizontal.start}%`,
              width: `${vertical.span}%`,
              height: `${horizontal.span}%`,
              backgroundColor: DIAGRAM_ROOM_COLORS[roomIndexForCell % DIAGRAM_ROOM_COLORS.length],
            }}
          >
            {walls.top && <i className="authoring-diagram-wall wall-top" />}
            {walls.left && <i className="authoring-diagram-wall wall-left" />}
            {walls.bottom && <i className="authoring-diagram-wall wall-bottom" />}
            {walls.right && <i className="authoring-diagram-wall wall-right" />}
          </span>
        ))}
      </div>
      <figcaption>Diagram with room colors and boundaries</figcaption>
      <ul className="authoring-room-legend">
        {areas.map((room, index) => (
          <li key={room.id}><i style={{ backgroundColor: DIAGRAM_ROOM_COLORS[index % DIAGRAM_ROOM_COLORS.length] }} />{room.name}</li>
        ))}
      </ul>
    </figure>
  );
}

function caseFromHash(): string | null {
  const match = window.location.hash.match(/^#\/digitize\/([a-zA-Z0-9_-]+)/);
  return match?.[1] ?? null;
}

function rememberPlace(id: string | null) {
  const next = id ? `#/digitize/${id}` : '#/digitize';
  if (window.location.hash !== next) window.history.replaceState(null, '', next);
}

async function readJson(response: Response) {
  const text = await response.text();
  let payload: { error?: string; [key: string]: unknown } = {};
  if (text) {
    try { payload = JSON.parse(text); } catch {
      throw new Error(response.ok ? 'The authoring server returned an unexpected response.' : 'Authoring API is not running. Start it with npm run authoring.');
    }
  }
  if (!response.ok) throw new Error(payload.error || 'The authoring server could not complete that request.');
  return payload as any;
}

function ZoomFigure({
  src,
  alt,
  caption,
  className,
  selected,
  onOpen,
}: {
  src: string;
  alt: string;
  caption: string;
  className?: string;
  selected?: boolean;
  onOpen: (src: string, alt: string, caption: string) => void;
}) {
  return (
    <figure className={[className, selected ? 'selected' : ''].filter(Boolean).join(' ') || undefined}>
      <button type="button" className="authoring-zoomable" onClick={() => onOpen(src, alt, caption)}>
        <img src={src} alt={alt} />
      </button>
      <figcaption>{caption}</figcaption>
    </figure>
  );
}

export function AuthoringDesk({ onBack, onAccepted, onEdit }: { onEdit: (draft: Puzzle) => void; onBack: () => void; onAccepted: (puzzle: Puzzle) => void }) {
  const [cases, setCases] = useState<CaseStatus[]>([]);
  const [activeId, setActiveId] = useState<string | null>(() => caseFromHash());
  const [active, setActive] = useState<CaseStatus | null>(null);
  const [retryPreview, setRetryPreview] = useState<string | null>(null);
  const [retryCrop, setRetryCrop] = useState<{ prep: BoardPrep; boardBlob: Blob; previewUrl: string } | null>(null);
  const [note, setNote] = useState('');
  const [selectedCells, setSelectedCells] = useState<Cell[]>([]);
  const [notice, setNotice] = useState('');
  const [busy, setBusy] = useState(false);
  const [now, setNow] = useState(() => Date.now());
  const [ready, setReady] = useState(false);
  const [lightbox, setLightbox] = useState<{ src: string; alt: string; caption?: string } | null>(null);
  useAssetCatalog();

  function openImage(src: string, alt: string, caption?: string) {
    setLightbox({ src, alt, caption });
  }

  const ScanDetails = active?.manual ? 'details' : 'div';

  useEffect(() => {
    if (!activeId || !active || active.status !== 'error') {
      setRetryPreview(null);
      setRetryCrop(null);
      return;
    }
    setRetryPreview(`${API}/cases/${active.id}/image/board.jpg?t=${active.updatedAt ?? ''}`);
    setRetryCrop(null);
  }, [activeId, active?.id, active?.status, active?.updatedAt]);

  const puzzle = useMemo(() => {
    if (!active?.puzzle || (active.manual && WAITING.has(active.status))) return null;
    try { return parsePuzzle(active.puzzle); } catch { return null; }
  }, [active?.puzzle, active?.manual, active?.status]);

  const problems = puzzle ? validatePuzzle(puzzle) : [];
  const identified = active && (active.status === 'review' || active.revision > 1) && active.puzzle;
  const canEdit = active && Boolean(identified || active.geometry?.rooms?.length) &&
    (active.status === 'review' || active.status === 'error' || (active.manual && WAITING.has(active.status)));

  function editCopy() {
    if (!active) return;
    const draft = scanDraft(active.title, active.geometry, identified);
    if (draft) onEdit(draft);
    else setNotice('Unable to read this draft. Retry the scan or request a correction.');
  }

  function selectCase(id: string | null) {
    setActiveId(id);
    setSelectedCells([]);
    setNote('');
    setActive(null);
    rememberPlace(id);
  }

  function cellTokenPattern(key: Cell) {
    const escaped = key.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    return new RegExp(`(?<![\\d])${escaped}(?![\\d])`);
  }

  function insertCellIntoNote(text: string, key: Cell) {
    if (cellTokenPattern(key).test(text)) return text;
    const trimmed = text.trimEnd();
    if (!trimmed) return key;
    const sep = /[\s,;]$/.test(trimmed) ? '' : ' ';
    return `${trimmed}${sep}${key}`;
  }

  function pickCell(key: Cell, event: { shiftKey: boolean }) {
    setSelectedCells((current) => {
      if (event.shiftKey) {
        return current.includes(key) ? current.filter((item) => item !== key) : [...current, key];
      }
      return current.length === 1 && current[0] === key ? [] : [key];
    });
  }

  function appendSelectedCellsToNote() {
    if (selectedCells.length === 0) return;
    setNote((text) => {
      const missing = selectedCells.filter((key) => !cellTokenPattern(key).test(text));
      if (missing.length === 0) return text;
      const trimmed = text.replace(/\s+$/g, '');
      const prefix = trimmed ? `${trimmed}\n` : '';
      return missing.reduce((next, key) => insertCellIntoNote(next, key), prefix);
    });
  }

  async function refreshList() {
    const payload = await readJson(await fetch(`${API}/cases`));
    const next = (payload.cases ?? []) as CaseStatus[];
    setCases(next);
    return next;
  }

  async function refreshActive(id: string) {
    const payload = await readJson(await fetch(`${API}/cases/${id}`));
    setActive(payload);
  }

  useEffect(() => {
    rememberPlace(activeId);
    void refreshList().then((next) => {
      setActiveId((current) => {
        if (current && next.some((item) => item.id === current)) return current;
        if (current) rememberPlace(null);
        return null;
      });
      setReady(true);
    }).catch((error: Error) => {
      setNotice(error.message);
      setReady(true);
    });
  }, []);

  useEffect(() => {
    let fails = 0;
    const timer = window.setInterval(() => {
      void refreshList()
        .then(() => { fails = 0; })
        .catch((error: Error) => {
          fails += 1;
          if (fails === 1 || fails % 8 === 0) setNotice(error.message || 'Authoring API is not running.');
        });
    }, 1500);
    return () => window.clearInterval(timer);
  }, []);

  useEffect(() => {
    if (!activeId) return;
    let cancelled = false;
    let fails = 0;
    const tick = async () => {
      try {
        const payload = await readJson(await fetch(`${API}/cases/${activeId}`));
        if (!cancelled) {
          fails = 0;
          setActive(payload);
        }
      } catch (error) {
        if (!cancelled) {
          const message = error instanceof Error ? error.message : 'Could not refresh this case.';
          if (message === 'case not found') {
            setActive(null);
            const next = await refreshList().catch(() => [] as CaseStatus[]);
            const fallback = next.find((item) => item.id !== activeId)?.id ?? null;
            selectCase(fallback);
            setNotice('That run is no longer on the desk.');
            return;
          }
          fails += 1;
          if (fails === 1 || fails % 8 === 0) setNotice(message);
        }
      }
    };
    void tick();
    const timer = window.setInterval(() => { void tick(); }, 1500);
    return () => { cancelled = true; window.clearInterval(timer); };
  }, [activeId]);

  useEffect(() => {
    if (!active || !WORKING.has(active.status)) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [active?.id, active?.status]);

  async function startCase(body: FormData) {
    setBusy(true);
    setNotice('');
    try {
      const created = await readJson(await fetch(`${API}/cases`, { method: 'POST', body }));
      selectCase(created.id);
      setActive(created);
      await refreshList();
      if (!created.manual) setNotice('Scan saved. Identification will continue in the background.');
    } catch (error) {
      setNotice(error instanceof Error ? error.message : 'Could not start this case.');
    } finally {
      setBusy(false);
    }
  }

  async function saveCropsAndRetry() {
    if (!activeId || !retryCrop?.prep.diagram) {
      setNotice('Crop the diagram, then retry.');
      return;
    }
    setBusy(true);
    try {
      const body = new FormData();
      body.set('prep', JSON.stringify(retryCrop.prep));
      body.set('board', new File([retryCrop.boardBlob], 'board.jpg', { type: 'image/jpeg' }));
      await readJson(await fetch(`${API}/cases/${activeId}/prep`, { method: 'POST', body }));
      const payload = await readJson(await fetch(`${API}/cases/${activeId}/retry`, { method: 'POST' }));
      setActive(payload);
      setNotice('Crops saved. Pipeline retry started.');
      await refreshList();
    } catch (error) {
      setNotice(error instanceof Error ? error.message : 'Could not save crops and retry.');
    } finally {
      setBusy(false);
    }
  }

  async function applyReply(reply: string) {
    setBusy(true);
    try {
      const updated = await readJson(await fetch(`${API}/cases/${activeId}/manual`, {
        method: 'POST', headers: { 'Content-Type': 'text/plain' }, body: reply,
      }));
      setActive(updated);
      setNotice('');
    } finally {
      setBusy(false);
    }
  }

  async function sendReview() {
    if (!activeId) return;
    if (!note.trim() && selectedCells.length === 0) {
      setNotice('Click a cell or describe what looks wrong.');
      return;
    }
    setBusy(true);
    try {
      const payload = await readJson(await fetch(`${API}/cases/${activeId}/review`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          note: note.trim(),
          cell: selectedCells[0] ?? null,
          cells: selectedCells,
        }),
      }));
      setActive(payload);
      setNote('');
      setSelectedCells([]);
      setNotice(payload.manual ? 'Copy the updated prompt into the same chat.' : 'Correction sent to the local agent.');
      if (payload.manual) document.querySelector('.authoring-preview')?.scrollIntoView();
    } catch (error) {
      setNotice(error instanceof Error ? error.message : 'Could not send that correction.');
    } finally {
      setBusy(false);
    }
  }

  async function acceptCase() {
    if (!activeId || !puzzle || problems.length || active?.status !== 'review') return;
    setBusy(true);
    try {
      await readJson(await fetch(`${API}/cases/${activeId}/accept`, { method: 'POST' }));
      onAccepted(puzzle);
      setNotice('Case added to the library.');
      await refreshActive(activeId);
      await refreshList();
    } catch (error) {
      setNotice(error instanceof Error ? error.message : 'Could not add this case.');
    } finally {
      setBusy(false);
    }
  }

  async function runAction(path: string, done: string) {
    if (!activeId) return;
    setBusy(true);
    try {
      const payload = await readJson(await fetch(`${API}/cases/${activeId}/${path}`, { method: 'POST' }));
      if (path === 'remove') {
        const next = await refreshList();
        const fallback = next.find((item) => item.id !== activeId)?.id ?? null;
        selectCase(fallback);
        setNotice(done);
        return;
      }
      setActive(payload);
      await refreshList();
      setNotice(done);
    } catch (error) {
      setNotice(error instanceof Error ? error.message : 'Could not update this run.');
    } finally {
      setBusy(false);
    }
  }

  async function removeCase(id: string) {
    if (!window.confirm('Remove this run from the authoring desk?')) return;
    setBusy(true);
    try {
      await readJson(await fetch(`${API}/cases/${id}/remove`, { method: 'POST' }));
      const next = await refreshList();
      if (activeId === id) {
        const fallback = next[0]?.id ?? null;
        selectCase(fallback);
      }
      setNotice('Run removed.');
    } catch (error) {
      setNotice(error instanceof Error ? error.message : 'Could not remove this run.');
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="authoring-desk" aria-label="Authoring desk">
      <div className="home-heading">
        <div>
          <p className="eyebrow">AUTHORING DESK</p>
          <h1>Digitize a case</h1>
        </div>
        <button type="button" onClick={onBack}>← Cases</button>
      </div>
      {notice && <p className="notice" role="status">{notice}</p>}

      <div className="authoring-layout">
        <section className="card scan-history">
          {activeId && <button type="button" className="primary-button" disabled={busy}
            onClick={() => { setNotice(''); selectCase(null); }}>+ New scan</button>}
          {cases.length > 0 && <div className="authoring-runs">
            <h3>Recent runs</h3>
            {cases.map((item) => (
              <div key={item.id} className={`authoring-run ${item.id === activeId ? 'selected' : ''}`}>
                <button type="button" disabled={busy} onClick={() => { setNotice(''); selectCase(item.id); }}>
                  <strong>{item.title}</strong>
                  <span>{statusLabel(item.status)}</span>
                  {item.boardName && !item.camera && <small>{item.boardName}</small>}
                </button>
                <button type="button" className="authoring-run-remove" disabled={busy} onClick={() => { void removeCase(item.id); }} aria-label={`Remove ${item.title}`}>Remove</button>
              </div>
            ))}
          </div>}
        </section>

        <section className="card authoring-preview">
          {!activeId && <CaseScanner onStart={startCase} busy={busy}/>}
          {activeId && !active && <p className="hint">{ready ? 'Reading case…' : 'Loading recent runs…'}</p>}
          {activeId && active && <>
            <div className="panel-heading">
              <div>
                <p className="eyebrow">{statusLabel(active.status).toUpperCase()}</p>
                <h2>{active.title}</h2>
                {!active.camera && <p className="hint">{[active.boardName, active.peopleName].filter(Boolean).join(' · ')}</p>}
              </div>
              {(puzzle || active.geometry?.rows) && <span className="dimension-badge">{puzzle ? `${puzzle.rows} × ${puzzle.cols}` : `${active.geometry?.rows} × ${active.geometry?.cols}`}</span>}
            </div>
            <div className={`authoring-progress ${WORKING.has(active.status) ? 'is-working' : ''} ${WAITING.has(active.status) ? 'is-waiting' : ''} ${active.status === 'error' || active.status === 'cancelled' ? 'is-error' : ''}`} role="status" aria-live="polite">
              <div className="authoring-progress-head">
                {WORKING.has(active.status) && <span className="authoring-spinner" aria-hidden="true" />}
                <div>
                  <strong>{progressHeading(active)}</strong>
                  <p>{progressMessage(active)}</p>
                </div>
                {WORKING.has(active.status) && elapsedLabel(active.createdAt, now) && <span className="authoring-elapsed">{elapsedLabel(active.createdAt, now)}</span>}
              </div>
              <ol className="authoring-steps">
                {progressSteps(active).map((step) => (
                  <li key={step.id} className={step.done ? 'done' : step.current ? 'current' : ''}>{step.label}</li>
                ))}
              </ol>
            </div>
            {active.status === 'review' && !puzzle && <p role="alert">The draft could not be read. Request a correction or retry the scan.</p>}
            {active.status === 'review' && problems.length > 0 && <p role="alert">{problems[0]} Correct the draft before adding it to the library.</p>}
            {canEdit && <div className="authoring-actions">
              <button type="button" disabled={busy} onClick={editCopy}>Edit a copy in builder</button>
              <small>{identified ? 'Copy the draft' : 'Start with the detected rooms'} and keep the scan on the desk.</small>
            </div>}
            {active.manual && WAITING.has(active.status) && <ManualAi key={active.id + '-' + active.revision}
              base={`${API}/cases/${active.id}`} busy={busy} onApply={applyReply} onPreview={openImage}/>}
            <div className="authoring-actions">
              {(active.status === 'queued' || active.status === 'running') && <button type="button" disabled={busy} onClick={() => { void runAction('cancel', 'Run cancelled.'); }}>Stop this run</button>}
              {((!active.agentRunning && !active.manual && WAITING.has(active.status)) || active.status === 'error' || active.status === 'cancelled') && <button type="button" className="primary-button" disabled={busy} onClick={() => { void runAction('retry', active.stage === 'thr' ? 'Wall cutoff retry started.' : active.stage === 'rooms' ? 'Room boundary retry started.' : active.status === 'needs_agent' || active.status === 'fixing' ? 'Identification retry started.' : 'Pipeline retry started.'); }}>{active.stage === 'thr' ? 'Retry wall cutoff' : active.stage === 'rooms' ? 'Retry room boundaries' : WAITING.has(active.status) ? 'Retry identification' : 'Retry pipeline'}</button>}
              {active.status !== 'accepted' && (active.status === 'queued' || active.status === 'running' || WAITING.has(active.status) || active.status === 'error' || active.status === 'cancelled' || active.status === 'review') && <button type="button" disabled={busy} onClick={() => { void removeCase(active.id); }}>Remove run</button>}
            </div>
            {active.status === 'error' && !active.camera && <>
              <BoardCropTool source={retryPreview} disabled={busy} onReady={setRetryCrop} />
              <div className="authoring-actions">
                <button type="button" className="primary-button" disabled={busy || !retryCrop?.prep.diagram} onClick={() => { void saveCropsAndRetry(); }}>Save crops & retry</button>
              </div>
            </>}
            {active.thrOptions?.options && active.thrOptions.options.length > 0 && <div className="authoring-thr">
              <div className="panel-heading">
                <div>
                  <p className="eyebrow">WALL CUTOFFS</p>
                  <h3>Thick border options</h3>
                  <p className="hint">{active.stage === 'thr' ? 'Flat-all-shade floors, then stroke-width. An agent picks the best cutoff as a hint — none may be perfect.' : active.stage === 'rooms' ? `Thr cutoffs are hints for the room lock (chosen ${active.thrChoice?.thr ?? active.thr ?? '?'}). Map colors/names + diagram ink decide.` : active.thrChoice?.thr || active.thr ? `Chosen cutoff: ${active.thrChoice?.thr ?? active.thr}${active.thrOptions.working_base ? ` · ${active.thrOptions.working_base}` : ''}` : 'These cutoffs were considered for thick walls.'}</p>
                </div>
              </div>
              <div className="authoring-thr-grid">
                {active.thrOptions.options.map((option) => {
                  const src = `${API}/cases/${active.id}/image/${option.image}?t=${active.updatedAt ?? ''}`;
                  const caption = `thr ${option.thr} · ${option.rooms ?? '?'} rooms · Hb ${option.Hb ?? '?'} · Vb ${option.Vb ?? '?'}`;
                  return (
                    <ZoomFigure
                      key={option.thr}
                      src={src}
                      alt={`Wall cutoff ${option.thr}`}
                      caption={caption}
                      selected={(active.thrChoice?.thr ?? active.thr) === option.thr}
                      onOpen={openImage}
                    />
                  );
                })}
              </div>
              {active.thrOptions.sweep && (
                <ZoomFigure
                  className="authoring-thr-sweep"
                  src={`${API}/cases/${active.id}/image/${active.thrOptions.sweep}?t=${active.updatedAt ?? ''}`}
                  alt="Wall cutoff sweep"
                  caption="All four cutoffs"
                  onOpen={openImage}
                />
              )}
            </div>}
            <ScanDetails className="scan-details" key={active.id}>
            {active.manual && <summary>Original pages and room boundaries</summary>}
            {(active.stage === 'rooms' || active.artifacts?.rooms) && <div className="authoring-thr">
              <div className="panel-heading">
                <div>
                  <p className="eyebrow">ROOM BOUNDARIES</p>
                  <h3>{active.stage === 'rooms' ? 'Lock the rooms' : 'Room boundary lock'}</h3>
                  <p className="hint">{active.camera ? 'Room outlines from the scanned board.' : active.stage === 'rooms' ? 'Agent decides. Map colors/names + labeled diagram are ground truth; thr tiles and CV flood are hints only.' : active.roomsLock?.rooms ? `${active.roomsLock.rooms.length} rooms locked by agent.` : 'Room polyominoes from the agent lock.'}</p>
                </div>
              </div>
              <div className="authoring-thr-grid">
                {active.artifacts?.map && <ZoomFigure src={`${API}/cases/${active.id}/image/map_labeled.jpg?t=${active.updatedAt ?? ''}`} alt="Labeled map" caption="Map names + colors" onOpen={openImage} />}
                {active.artifacts?.diagram && <ZoomFigure src={`${API}/cases/${active.id}/image/diagram_labeled.jpg?t=${active.updatedAt ?? ''}`} alt="Labeled diagram" caption="Diagram thick walls" onOpen={openImage} />}
                {(!active.camera || active.stage === 'rooms') && <ZoomFigure src={`${API}/cases/${active.id}/image/rooms_cv_proposal.jpg?t=${active.updatedAt ?? ''}`} alt="CV room proposal" caption="CV rooms (hint)" onOpen={openImage} />}
                {active.stage !== 'rooms' && <ZoomFigure src={`${API}/cases/${active.id}/image/rooms_locked.jpg?t=${active.updatedAt ?? ''}`} alt="Locked rooms" caption="Room boundaries" onOpen={openImage} />}
              </div>
            </div>}
            <div className="authoring-sources">
              <ZoomFigure src={`${API}/cases/${active.id}/image/board.jpg`} alt="Board page" caption="Board page" onOpen={openImage} />
              <ZoomFigure src={`${API}/cases/${active.id}/image/people.jpg`} alt="People page" caption="People page" onOpen={openImage} />
              {active.artifacts?.map && !(active.stage === 'rooms' || active.artifacts?.rooms) && <ZoomFigure src={`${API}/cases/${active.id}/image/map_labeled.jpg?t=${active.updatedAt ?? ''}`} alt="Labeled map" caption="Labeled map" onOpen={openImage} />}
              {active.artifacts?.diagram && !(active.stage === 'rooms' || active.artifacts?.rooms) && <ZoomFigure src={`${API}/cases/${active.id}/image/diagram_labeled.jpg?t=${active.updatedAt ?? ''}`} alt="Labeled diagram" caption="Labeled diagram" onOpen={openImage} />}
            </div>
            {puzzle && active.artifacts?.diagram && <DiagramRooms puzzle={puzzle as Puzzle} src={`${API}/cases/${active.id}/image/${active.diagramLayout?.image || 'diagram_labeled.jpg'}?t=${active.updatedAt ?? ''}`} layout={active.diagramLayout} />}
            </ScanDetails>
            {puzzle ? <CaseMap puzzle={puzzle as Puzzle} selectedCells={selectedCells} onCell={pickCell} /> : <p className="hint">{active.status === 'running' || active.status === 'queued' ? 'The labeled map appears here as soon as measuring finishes.' : WAITING.has(active.status) ? 'The illustrated map appears when identification finishes.' : 'No illustrated map is ready for this run.'}</p>}
            {puzzle && <div className="authoring-assets" aria-label="Saved object assets">
              {puzzle.objectKinds.flatMap((kind) => {
                const sprite = spriteForKind(kind);
                return sprite ? [<figure key={kind.id}><img src={sprite} alt="" /><figcaption>{kind.name}</figcaption></figure>] : [];
              })}
            </div>}
            {puzzle && <div className="authoring-meta">
              <p>{playAreas(puzzle).length} areas · {puzzle.objects.length} objects · {puzzle.suspects.length} people</p>
              <ul>{puzzle.suspects.map((person) => (
                <li key={person.id}>
                  {person.portrait && <img alt="" width={32} height={32}
                    src={active.manual && person.portrait.startsWith(`/people/${active.id}/`)
                      ? `${API}/cases/${active.id}/image/${person.portrait.split('/').pop()}` : person.portrait} />}
                  <span><strong>{person.name}{person.isVictim ? ' · Victim' : ''}</strong> {person.clue}</span>
                </li>
              ))}</ul>
              {puzzle.caseClues.filter(Boolean).map((clue) => <p className="clue" key={clue}>{clue}</p>)}
            </div>}
            {active.puzzleReady && active.status !== 'accepted' && (!active.manual || active.status === 'review') && <div className="authoring-review">
              <label>What looks wrong?<textarea rows={3} value={note} onChange={(event) => setNote(event.target.value)} onFocus={appendSelectedCellsToNote} placeholder="Select cells on the map, then click here — active cells are appended. Shift-click adds more cells." /></label>
              {selectedCells.length > 0 && <p className="hint">Selected {selectedCells.join(' · ')} · focus the comment to append</p>}
              <div className="secondary-actions">
                <button type="button" className="primary-button" disabled={busy || active.status === 'needs_agent'} onClick={() => { void sendReview(); }}>{active.manual ? 'Prepare correction' : 'Send correction'}</button>
                <button type="button" className="primary-button" disabled={busy || !puzzle || problems.length > 0 || active.status !== 'review'} onClick={() => { void acceptCase(); }}>Add to library</button>
              </div>
            </div>}
            {active.reviews && active.reviews.length > 0 && <div className="authoring-history">
              <h3>Corrections</h3>
              {active.reviews.map((review, index) => <p key={`${review.at}-${index}`}>{review.cell ? `${review.cell}: ` : ''}{review.note}</p>)}
            </div>}
          </>}
        </section>
      </div>
      {lightbox && <ImageLightbox src={lightbox.src} alt={lightbox.alt} caption={lightbox.caption} onClose={() => setLightbox(null)} />}
    </section>
  );
}

export async function loadAcceptedCases(): Promise<AcceptedCase[]> {
  try {
    const payload = await readJson(await fetch(`${API}/library`));
    return (payload.cases ?? []).flatMap((item: unknown) => {
      try {
        const puzzle = parsePuzzle(item);
        const hash = (item as { answerHash?: unknown }).answerHash;
        const answerHash = typeof hash === 'string' && /^[a-f0-9]{64}$/.test(hash) ? hash : undefined;
        return [{ puzzle, answerHash }];
      } catch { return []; }
    });
  } catch {
    return [];
  }
}
