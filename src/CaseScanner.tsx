import { useEffect, useRef, useState, type Dispatch, type SetStateAction } from 'react';
import { DIAGRAM_ROOM_COLORS } from './CaseMap';
import { ImageLightbox } from './ImageLightbox';
import {
  boardFeedback, boardFrames, cameraConstraints, captureWindow, isPhoneCamera, preferredCamera,
  initialPreviewRotation, previewLayout, textFrames, textWindow, widenCamera,
  type BoardFrame, type BoardScan, type Edge, type Reading,
} from './scanCapture';
import { startScanAudio, type ScanAudio } from './scanAudio';
import './scanner.css';

type Page = 'board' | 'people' | 'clues';
const titles = { board: 'Board', people: 'People', clues: 'Extra clues' };
const cameraKey = 'murdoku.scanner.camera';
const modeKey = 'murdoku.scanner.mode';
const macDesktop = navigator.platform.startsWith('Mac') && !navigator.maxTouchPoints;

function requestCamera(id?: string) {
  return navigator.mediaDevices.getUserMedia(cameraConstraints(id));
}

function snapshot(video: HTMLVideoElement): Promise<Blob> {
  const canvas = document.createElement('canvas');
  const scale = Math.min(1, 2400 / Math.max(video.videoWidth, video.videoHeight));
  canvas.width = Math.round(video.videoWidth * scale);
  canvas.height = Math.round(video.videoHeight * scale);
  const context = canvas.getContext('2d');
  if (!context || !canvas.width || !canvas.height) throw new Error('Camera is still starting.');
  context.drawImage(video, 0, 0, canvas.width, canvas.height);
  return jpeg(canvas);
}

function jpeg(canvas: HTMLCanvasElement): Promise<Blob> {
  return new Promise((resolve, reject) => canvas.toBlob(
    (data) => data ? resolve(data) : reject(new Error('Could not capture a frame.')), 'image/jpeg', .94,
  ));
}

async function rotatePage(blob: Blob, turns: number): Promise<Blob> {
  if (!turns) return blob;
  const image = await createImageBitmap(blob);
  try {
    const canvas = document.createElement('canvas');
    canvas.width = turns % 2 ? image.height : image.width;
    canvas.height = turns % 2 ? image.width : image.height;
    const ctx = canvas.getContext('2d');
    if (!ctx) throw new Error('Could not rotate this page.');
    ctx.translate(canvas.width / 2, canvas.height / 2);
    ctx.rotate(turns * Math.PI / 2);
    ctx.drawImage(image, -image.width / 2, -image.height / 2);
    return await jpeg(canvas);
  } finally {
    image.close();
  }
}

function SoundTest() {
  const [status, setStatus] = useState<'idle' | 'playing' | 'blocked'>('idle');
  function test() {
    const sound = startScanAudio();
    if (!sound) return setStatus('blocked');
    setStatus('playing');
    sound.play(true);
    sound.release();
    window.setTimeout(() => setStatus(sound.audio.state === 'running' ? 'idle' : 'blocked'), 900);
  }
  return <>
    <button type="button" disabled={status === 'playing'} onClick={test}>Test sound</button>
    {status === 'blocked' && <span role="status">Audio unavailable. Check site sound permissions.</span>}
  </>;
}

function Viewfinder({ page, sound, turns, setTurns, device, setDevice, onKeep, onStop }: {
  page: Page;
  sound: ScanAudio;
  turns: number;
  setTurns: Dispatch<SetStateAction<number | undefined>>;
  device: string;
  setDevice: (id: string) => void;
  onKeep: (blob: Blob, scan?: BoardScan) => void;
  onStop: () => void;
}) {
  const video = useRef<HTMLVideoElement>(null);
  const keep = useRef(onKeep);
  keep.current = onKeep;
  const [error, setError] = useState('');
  const [ready, setReady] = useState(false);
  const [status, setStatus] = useState('Starting camera…');
  const [reading, setReading] = useState<Reading>();
  const [miss, setMiss] = useState<{ issue: string; blob: Blob }>();
  const shutter = useRef<(() => void) | undefined>(undefined);
  const [devices, setDevices] = useState<MediaDeviceInfo[]>([]);
  const [activeCamera, setActiveCamera] = useState('');
  const [continuity, setContinuity] = useState(false);
  const [wide, setWide] = useState(false);
  const [frame, setFrame] = useState({ width: 0, height: 0 });
  const layout = previewLayout(frame.width, frame.height, turns);
  // Board detection and saving use the original pixels. Only text pages
  // need to be turned here, after choosing the sharpest raw frame.
  const textTurns = page === 'board' ? 0 : turns;
  const [count, setCount] = useState(0);
  const [silent, setSilent] = useState(!sound);

  useEffect(() => {
    if (!sound) return;
    sound.retain();
    const check = () => setSilent(sound.audio.state !== 'running');
    check();
    sound.audio.addEventListener('statechange', check);
    return () => {
      sound.audio.removeEventListener('statechange', check);
      sound.release();
    };
  }, [sound]);

  useEffect(() => {
    if (error) return;
    const el = video.current!;
    let stream: MediaStream | undefined;
    const controller = new AbortController();
    const { signal } = controller;
    setReady(false);

    function stop() {
      controller.abort();
      clearTimeout(timer);
      stream?.getTracks().forEach(track => track.stop());
      if (el.srcObject === stream) el.srcObject = null;
    }

    function fail(reason: unknown) {
      if (signal.aborted) return;
      stop();
      setReady(false);
      if (reason instanceof DOMException && reason.name === 'NotAllowedError') {
        setError('Allow camera access in your browser, then try again.');
      } else if (reason instanceof DOMException && reason.name === 'NotFoundError') {
        setError('No camera found. Connect one and try again.');
      } else {
        setError(reason instanceof Error ? reason.message : 'Could not open the camera.');
      }
    }

    async function listCameras() {
      const items = await navigator.mediaDevices.enumerateDevices().catch(() => []);
      const cameras = items.filter(item => item.kind === 'videoinput' && item.deviceId);
      if (!signal.aborted) setDevices(cameras);
      return cameras;
    }

    async function start() {
      if (!navigator.mediaDevices?.getUserMedia) {
        throw new Error('Camera access requires HTTPS or localhost in a supported browser.');
      }
      const choose = (cameras: MediaDeviceInfo[]) => macDesktop
        ? preferredCamera(cameras, device)
        : cameras.find(camera => camera.deviceId === device)?.deviceId;
      const requested = choose(await listCameras());
      if (signal.aborted) return;
      setActiveCamera(requested ?? '');
      stream = await requestCamera(requested);
      if (signal.aborted) return stop();
      // First run can expose only the default camera before permission.
      // Switch before attaching the stream or sending any frames to CV.
      const cameras = await listCameras();
      const preferred = choose(cameras);
      if (signal.aborted) return;
      if (!requested && preferred && preferred !== stream.getVideoTracks()[0].getSettings().deviceId) {
        stream.getTracks().forEach(track => track.stop());
        setActiveCamera(preferred);
        stream = await requestCamera(preferred);
        if (signal.aborted) return stop();
      }
      navigator.mediaDevices.addEventListener('devicechange', listCameras);
      const track = stream.getVideoTracks()[0];
      const { deviceId, facingMode } = track.getSettings();
      const id = deviceId ?? requested ?? preferred ?? '';
      const phone = isPhoneCamera(track.label) || isPhoneCamera(cameras.find(camera => camera.deviceId === id)?.label ?? '');
      setActiveCamera(id);
      setContinuity(macDesktop && phone);
      track.onended = () => fail(new Error('Camera disconnected. Try again.'));
      if (phone || facingMode === 'environment') {
        const widest = await widenCamera(track);
        if (signal.aborted) return;
        setWide(widest);
      }
      el.srcObject = stream;
      await el.play();
      if (signal.aborted) return;
      measure();
      // Choose a default just once per camera. CV may try different axes on
      // successive frames, even when the phone hasn't moved.
      setTurns(previous => previous ?? initialPreviewRotation(el.videoWidth, el.videoHeight, macDesktop && phone));
      setReady(true);
    }

    function measure() {
      if (el.videoWidth && el.videoHeight) setFrame({ width: el.videoWidth, height: el.videoHeight });
    }
    el.addEventListener('resize', measure);
    const hidden = () => { if (document.hidden) fail(new Error('Camera paused while the tab was hidden.')); };
    document.addEventListener('visibilitychange', hidden);
    // Defer opening until after the React development mount check.
    const timer = window.setTimeout(() => { void start().catch(fail); }, 0);
    return () => {
      stop();
      el.removeEventListener('resize', measure);
      navigator.mediaDevices?.removeEventListener('devicechange', listCameras);
      document.removeEventListener('visibilitychange', hidden);
    };
  }, [device, error, setTurns]);

  // Sampling restarts for each page. The camera itself stays connected as
  // we move from the board to the people, and stops when we leave the viewfinder.
  useEffect(() => {
    if (!ready || error) return;
    const el = video.current!;
    const controller = new AbortController();
    const { signal } = controller;
    const board = captureWindow();
    const feedback = boardFeedback();
    const text = textWindow();
    let lastTime = -1;
    let timer = 0;
    let finishing = false;
    setCount(0);
    setReading(undefined);
    setMiss(undefined);
    setStatus(page === 'board' ? 'Frame the map and diagram together.' :
      page === 'people' ? 'Frame the people and their clues.' : 'Frame the separate clues.');

    async function finishText(blob: Blob, turns: number) {
      if (signal.aborted || finishing) return;
      finishing = true;
      const upright = await rotatePage(blob, turns).catch(() => blob);
      if (signal.aborted) return;
      keep.current(upright);
    }

    if (page !== 'board') {
      shutter.current = async () => {
        try {
          await finishText(await snapshot(el), textTurns);
        } catch (reason) {
          if (!signal.aborted) setError(reason instanceof Error ? reason.message : 'Could not capture page.');
        }
      };
    }

    async function sample() {
      if (signal.aborted || finishing) return;
      try {
        if (el.readyState < 2 || el.currentTime === lastTime) {
          timer = window.setTimeout(sample, 120);
          return;
        }
        lastTime = el.currentTime;
        const at = performance.now();
        const blob = await snapshot(el);
        const path = page === 'board' ? '/scan' : '/scan/' + page;
        const response = await fetch('/authoring-api' + path, { method: 'POST', body: blob, signal });
        if (!response.ok) throw new Error('Scanner unavailable. Check that the local authoring server is running.');
        const next = await response.json();
        if (signal.aborted || finishing) return;
        setStatus(next.issue ?? 'Hold steady…');
        if (page === 'board') {
          const result = board(next, blob, at);
          setMiss(feedback(next, blob));
          setReading(next);
          setCount(result.count);
          if (result.captured) {
            keep.current(result.captured.blob, result.captured.scan);
            return;
          }
        } else {
          const result = text(next, blob, at);
          setCount(result.count);
          if (result.captured) {
            await finishText(result.captured.blob, textTurns);
            return;
          }
        }
        timer = window.setTimeout(sample, 260);
      } catch (reason) {
        if (signal.aborted || finishing) return;
        if (page === 'board') setError(reason instanceof Error ? reason.message : 'Scan failed.');
        else setStatus('Auto capture unavailable. You can still capture manually.');
      }
    }

    void sample();
    return () => {
      controller.abort();
      clearTimeout(timer);
      shutter.current = undefined;
    };
  }, [page, ready, textTurns, error, frame.width, frame.height]);

  function downloadFrame(blob: Blob) {
    const link = document.createElement('a');
    link.href = URL.createObjectURL(blob);
    link.download = 'murdoku-board.jpg';
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  }

  return <section className="viewfinder" aria-label={titles[page] + ' camera'}>
    <div className="scan-row">
      <h2>{page === 'people' && 'Board captured · '}{titles[page]} page</h2>
      {devices.length > 1 && <select aria-label="Camera" value={activeCamera || device}
        onChange={event => { setError(''); setDevice(event.target.value); }}>
        {devices.map((d, i) => <option key={d.deviceId} value={d.deviceId}>{d.label || 'Camera ' + (i+1)}</option>)}
      </select>}
      {devices.length === 1 && <small>{devices[0].label}</small>}
      {ready && !error && <button type="button" onClick={() => setTurns((turns + 1) % 4)}
        title="Rotate the camera view clockwise">↻ Rotate view</button>}
      <button type="button" onClick={onStop}>{error ? 'Back' : 'Cancel'}</button>
    </div>
    {error && <p className="notice" role="alert">{error}</p>}
    {silent && ready && !error && <small>Sound unavailable. Watch the page heading for capture confirmation.</small>}
    {macDesktop && devices.length > 0 && !preferredCamera(devices, '') &&
      <small>To connect an iPhone, lock it near your Mac or plug it in with USB.</small>}
    <div className="scan-lens" hidden={!ready || !!error}
      style={{ aspectRatio: layout.aspect, width: `min(100%, calc(var(--scan-height) * ${layout.aspect}))` }}>
      <div className="scan-frame" style={layout.layer}>
        <video ref={video} autoPlay playsInline muted />
        {page === 'board' && reading?.outlines && <svg viewBox="0 0 1 1" preserveAspectRatio="none" aria-hidden>
          {reading.outlines.map((outline, index) => <polygon key={index} points={outline.map(p => p.join(',')).join(' ')}
            fill="none" stroke={count ? '#76f5c2' : '#ffd38a'} strokeWidth="3" vectorEffect="non-scaling-stroke"/>)}
        </svg>}
      </div>
    </div>
    {!error && <div className="scan-row camera-status">
      <span role="status">{status}
        {miss && !reading?.outlines?.length && <small>Last board check · {miss.issue}</small>}
      </span>
      <progress max={page === 'board' ? boardFrames : textFrames} value={count} aria-label="Steady frames" />
      {page === 'board' && miss && <button type="button" onClick={() => downloadFrame(miss.blob)}
        title="Download the last yellow frame for troubleshooting">Save last frame</button>}
      {page !== 'board' && <button type="button" disabled={!ready}
        onClick={() => shutter.current?.()}>Capture now</button>}
    </div>}
    {ready && !error && continuity && !wide && <small className="scan-framing">
      <strong>Too close?</strong> Open your Mac’s Video menu, turn off Center Stage and hover over the preview to zoom out if available.
    </small>}
  </section>;
}

function line([dir, r, c]: Edge) {
  return { x1: c, y1: r, x2: c + Number(dir === 'H'), y2: r + Number(dir === 'V') };
}

function GeometryPreview({ scan }: { scan: BoardScan }) {
  const [grid, setGrid] = useState(true);
  const [focus, setFocus] = useState('');
  const [cell, setCell] = useState('');
  const { rows, cols } = scan;
  const [row, col] = cell.split(',').map(Number);
  const names = ['Diagram', 'Map', 'Rooms'];
  return <div className="scan-preview">
    <div className="scan-row">
      <h2>{rows} × {cols} · {scan.rooms.length} rooms</h2>
      <button type="button" aria-pressed={grid} onClick={() => setGrid(!grid)}>{grid ? 'Hide grid' : 'Show grid'}</button>
    </div>
    <div className="scan-panels">
      {names.map((name, index) => {
        const image = [scan.diagram, scan.map][index];
        if (focus && focus !== name) return null;
        return <button key={name} type="button" className="scan-panel" aria-expanded={focus === name}
          onClick={() => setFocus(focus ? '' : name)} title={focus ? 'Show all panels' : 'Enlarge ' + name}>
          <span>{name}<span aria-hidden>{focus ? '↙' : '↗'}</span></span>
          <svg viewBox={`0 0 ${cols} ${rows}`} onPointerLeave={() => setCell('')}
            onPointerMove={event => {
              const bounds = event.currentTarget.getBoundingClientRect();
              setCell(Math.floor(rows*(event.clientY-bounds.top)/bounds.height) + ',' + Math.floor(cols*(event.clientX-bounds.left)/bounds.width));
            }}>
            {image ? <image href={image} width={cols} height={rows}/> :
              scan.rooms.flatMap((room, i) => room.map(key => {
                const [y, x] = key.split(',').map(Number);
                return <rect key={key} x={x} y={y} width={1} height={1} fill={DIAGRAM_ROOM_COLORS[i % DIAGRAM_ROOM_COLORS.length]} fillOpacity=".6"/>;
              }))}
            {(grid || !image) && <>
              <path d={Array.from({length: rows+1}, (_,i) => `M0 ${i}h${cols}`).join(' ') + Array.from({length: cols+1}, (_,i) => `M${i} 0v${rows}`).join(' ')}
                fill="none" stroke={image ? '#087780' : '#35423c'} opacity=".55" strokeWidth=".027"/>
              {scan.walls.map(edge => <line key={edge.join()} {...line(edge)} stroke={image ? '#006e73' : '#22312e'} strokeWidth={image ? .055 : .09} strokeLinecap="square"/>)}
              {scan.bars.map(edge => <line key={edge.join()} {...line(edge)} stroke="#192f56" strokeWidth=".18" strokeDasharray=".52 1" strokeDashoffset="-.24" strokeLinecap="round"/>)}
            </>}
            {scan.uncertain.map(({edge, reason}) => <line key={edge.join()} {...line(edge)} stroke="#f58a12" strokeWidth=".12"><title>{reason}</title></line>)}
            {cell && <rect x={col} y={row} width="1" height="1" fill="#ffec8670" stroke="#16232e" strokeWidth=".05"/>}
            <rect x="0" y="0" width={cols} height={rows} stroke="#22312e" strokeWidth=".12" fill="none" />
          </svg>
        </button>;
      })}
    </div>
    <div className="scan-row scan-meta">
      <span>{scan.bars.length ? `${scan.bars.length} wall markers · ` : ''}{scan.uncertain.length ? `${scan.uncertain.length} uncertain edge${scan.uncertain.length === 1 ? '' : 's'} in orange` : 'No uncertain edges flagged'}</span>
      <span>{cell ? `Row ${row + 1}, column ${col + 1}` : 'Select a panel to zoom'}</span>
    </div>
  </div>;
}

function PageThumbnail({ blob, name, onRotate, busy }: {
  blob: Blob; name: string; onRotate: (result: Blob) => void; busy: boolean;
}) {
  const [rotating, setRotating] = useState(false);
  const [error, setError] = useState('');
  async function rotate() {
    setRotating(true);
    setError('');
    try { onRotate(await rotatePage(blob, 1)); }
    catch { setError('Could not rotate this page.'); }
    finally { setRotating(false); }
  }
  const [url, setUrl] = useState('');
  const [open, setOpen] = useState(false);
  useEffect(() => {
    const src = URL.createObjectURL(blob);
    setUrl(src);
    return () => URL.revokeObjectURL(src);
  }, [blob]);
  return url ? <>
    <button type="button" className="scan-thumb" onClick={() => setOpen(true)} aria-label={'Enlarge ' + name}>
      <img src={url} alt={name + ' page'} />
    </button>
    <button type="button" aria-label={'Rotate ' + name + ' clockwise'} title={'Rotate ' + name + ' clockwise'}
      disabled={busy || rotating} onClick={rotate}>↻ Rotate</button>
    {error && <span role="alert">{error}</span>}
    {open && <ImageLightbox src={url} alt={name + ' page'} onClose={() => setOpen(false)} />}
  </> : null;
}

export function CaseScanner({ onStart, busy }: { onStart: (data: FormData) => Promise<void>; busy: boolean }) {
  const [page, setPage] = useState<{ kind: Page; sound: ScanAudio } | null>(null);
  const [device, setDevice] = useState(() => {
    try { return localStorage.getItem(cameraKey) ?? ''; } catch { return ''; }
  });
  const [board, setBoard] = useState<BoardFrame>();
  const [turns, setTurns] = useState<number>();
  const [people, setPeople] = useState<Blob>();
  const [clues, setClues] = useState<Blob>();
  const [title, setTitle] = useState('');
  const [agents, setAgents] = useState<string[]>();
  const [preferred, setPreferred] = useState(() => {
    try { return localStorage.getItem(modeKey); } catch { return null; }
  });
  const mode = preferred && preferred !== 'auto'
    ? (agents?.includes(preferred) ? preferred : 'manual')
    : agents?.[0] ?? 'manual';
  useEffect(() => {
    const controller = new AbortController();
    fetch('/authoring-api/health', { signal: controller.signal })
      .then(response => response.json())
      .then(data => { if (Array.isArray(data.agents)) setAgents(data.agents); })
      .catch(() => { /* A missing or old server cannot guarantee manual mode. */ });
    return () => controller.abort();
  }, [people]);

  function begin(kind: Page) {
    setPage({ kind, sound: startScanAudio() });
  }

  if (page) return <Viewfinder key={device} page={page.kind} sound={page.sound}
    turns={turns ?? 0} setTurns={setTurns} device={device} setDevice={id => {
    try { localStorage.setItem(cameraKey, id); } catch { /* Use this camera for the current scan. */ }
    setTurns(undefined);
    setDevice(id);
  }} onStop={() => setPage(null)} onKeep={(blob, scan) => {
    if (page.kind === 'board' && scan) setBoard({ blob, scan });
    else if (page.kind === 'people') setPeople(blob);
    else if (page.kind === 'clues') setClues(blob);

    const advance = page.kind === 'board' && !board;
    page.sound?.play(!advance);
    setPage(advance ? { ...page, kind: 'people' } : null);
  }}/>;

  function submit() {
    if (!board || !people) return;
    const body = new FormData();
    body.set('source', 'camera');
    body.set('mode', mode);
    body.set('board', board.blob, 'board.jpg');
    body.set('people', people, 'people.jpg');
    if (clues) body.set('clues', clues, 'clues.jpg');
    body.set('title', title);
    void onStart(body);
  }

  if (!board) return <div className="scan-welcome">
    <svg viewBox="0 0 90 106" width="82" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden>
      <path d="M2 16V3h13M75 3h13v13M2 90v13h13m60 0h13V90" strokeWidth="3"/>
      <rect x="14" y="10" width="62" height="86" rx="4" fill="#f2f5ec"/>
      <path d="M22 18h46v43H22zM22 37h19V18m0 19v10h27M22 69h21v19H22zM51 73h16m-16 8h10"/>
      <path d="M6 53h78" stroke="#d39945" strokeWidth="3"/>
    </svg>
    <h2>Scan both pages</h2>
    <p>{macDesktop && 'Lock your iPhone near your Mac and hold it upright. '}Keep the map and diagram in view. Move to the people page after one chime{macDesktop && ' on your Mac'}. Two notes mean you’re done.</p>
    <div className="scan-row">
      <button type="button" className="primary-button" onClick={() => begin('board')}>Start camera</button>
      <SoundTest/>
    </div>
    <small>Frames are checked locally. After scanning, you can use your own AI chat with a prompt and one image.</small>
  </div>;

  return <div className="scan-review">
    <GeometryPreview scan={board.scan}/>
    <div className="scan-row scan-actions">
      <button type="button" disabled={busy} onClick={() => begin('board')}>Rescan board</button>
      {people && <><PageThumbnail blob={people} name="People" onRotate={setPeople} busy={busy}/>
        <button type="button" disabled={busy} onClick={() => begin('people')}>Retake people</button>
        {clues && <PageThumbnail blob={clues} name="Clues" onRotate={setClues} busy={busy}/>}
        <button type="button" disabled={busy} onClick={() => begin('clues')}>{clues ? 'Retake clues' : '+ Separate clues'}</button>
        {clues && <button type="button" disabled={busy} onClick={() => setClues(undefined)}>Remove clues</button>}
      </>}
      <SoundTest/>
      {!people && <button autoFocus type="button" className="primary-button" onClick={() => begin('people')}>Scan people page</button>}
    </div>
    {people && <div className="scan-mode">
      <div className="scan-row">
        <strong>Identify objects and clues</strong>
        <select aria-label="AI mode" value={mode} disabled={!agents?.length}
          onChange={event => {
            setPreferred(event.target.value);
            try { localStorage.setItem(modeKey, event.target.value); } catch { /* This scan only. */ }
          }}>
          <option value="manual">Manual AI · Copy and paste</option>
          {agents?.map(agent => <option key={agent} value={agent}>
            Automatic · {agent === 'custom' ? 'Custom command' : agent}
          </option>)}
        </select>
      </div>
      <small>{agents === undefined ? 'Reconnect or restart the local authoring service to choose an AI mode.'
        : mode === 'manual' ? 'Copy a prompt and one image into your preferred AI chat. Nothing is sent automatically.'
        : 'The installed agent may send your selected pages to its AI provider.'}</small>
    </div>}
    {people && <div className="scan-row">
      <input aria-label="Case title" placeholder="Optional case title" value={title} onChange={event => setTitle(event.target.value)}/>
      <button className="primary-button" type="button" disabled={busy || agents === undefined} onClick={submit}>{busy ? 'Creating…' : 'Create case'}</button>
    </div>}
  </div>;
}
