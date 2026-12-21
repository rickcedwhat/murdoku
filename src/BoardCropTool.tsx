import { useEffect, useRef, useState, type PointerEvent as ReactPointerEvent } from 'react';
import { createPortal } from 'react-dom';

export type CropBox = { x: number; y: number; w: number; h: number };
export type BoardPrep = { diagram: CropBox; map?: CropBox };

type Target = 'diagram' | 'map';

function clamp(value: number, min: number, max: number) {
  return Math.min(max, Math.max(min, value));
}

function wrapAngle(degrees: number) {
  const wrapped = ((degrees + 180) % 360 + 360) % 360 - 180;
  return Math.round(wrapped * 10) / 10;
}

function normalizeBox(a: { x: number; y: number }, b: { x: number; y: number }, width: number, height: number): CropBox | null {
  const x0 = clamp(Math.min(a.x, b.x), 0, width);
  const y0 = clamp(Math.min(a.y, b.y), 0, height);
  const x1 = clamp(Math.max(a.x, b.x), 0, width);
  const y1 = clamp(Math.max(a.y, b.y), 0, height);
  const w = Math.round(x1 - x0);
  const h = Math.round(y1 - y0);
  if (w < 40 || h < 40) return null;
  return { x: Math.round(x0), y: Math.round(y0), w, h };
}

async function loadImage(src: string): Promise<HTMLImageElement> {
  const image = new Image();
  image.decoding = 'async';
  await new Promise<void>((resolve, reject) => {
    image.onload = () => resolve();
    image.onerror = () => reject(new Error('Could not load the board image.'));
    image.src = src;
  });
  return image;
}

function rotateCanvasDegrees(source: HTMLCanvasElement, degrees: number): HTMLCanvasElement {
  const normalized = ((degrees % 360) + 360) % 360;
  if (Math.abs(normalized) < 0.05 || Math.abs(normalized - 360) < 0.05) return source;
  const rad = (normalized * Math.PI) / 180;
  const cos = Math.abs(Math.cos(rad));
  const sin = Math.abs(Math.sin(rad));
  const width = source.width;
  const height = source.height;
  const canvas = document.createElement('canvas');
  canvas.width = Math.max(1, Math.ceil(width * cos + height * sin));
  canvas.height = Math.max(1, Math.ceil(width * sin + height * cos));
  const context = canvas.getContext('2d');
  if (!context) return source;
  context.fillStyle = '#ffffff';
  context.fillRect(0, 0, canvas.width, canvas.height);
  context.translate(canvas.width / 2, canvas.height / 2);
  context.rotate(rad);
  context.drawImage(source, -width / 2, -height / 2);
  return canvas;
}

export function BoardCropTool({
  source,
  disabled = false,
  onReady,
}: {
  source: string | null;
  disabled?: boolean;
  onReady: (payload: { prep: BoardPrep; boardBlob: Blob; previewUrl: string } | null) => void;
}) {
  const stageRef = useRef<HTMLDivElement>(null);
  const wrapRef = useRef<HTMLDivElement>(null);
  const sliderRef = useRef<HTMLInputElement>(null);
  const angleLabelRef = useRef<HTMLSpanElement>(null);
  const hintRef = useRef<HTMLParagraphElement>(null);
  const liveAngleRef = useRef(0);
  const bakedAngleRef = useRef(0);
  const slidingRef = useRef(false);
  const bakeGeneration = useRef(0);

  const [open, setOpen] = useState(false);
  const [bakedAngle, setBakedAngle] = useState(0);
  const [natural, setNatural] = useState({ width: 0, height: 0 });
  const [display, setDisplay] = useState({ width: 0, height: 0 });
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [thumbUrl, setThumbUrl] = useState<string | null>(null);
  const [target, setTarget] = useState<Target>('diagram');
  const [diagram, setDiagram] = useState<CropBox | null>(null);
  const [mapBox, setMapBox] = useState<CropBox | null>(null);
  const [draft, setDraft] = useState<{ start: { x: number; y: number }; current: { x: number; y: number } } | null>(null);
  const [error, setError] = useState('');
  const [baking, setBaking] = useState(false);
  const baseRef = useRef<HTMLCanvasElement | null>(null);
  const previewObjectUrl = useRef<string | null>(null);

  function syncAngleChrome(degrees: number) {
    liveAngleRef.current = degrees;
    if (angleLabelRef.current) angleLabelRef.current.textContent = `Rotate ${degrees.toFixed(1)}°`;
    if (sliderRef.current && sliderRef.current.value !== String(degrees)) {
      sliderRef.current.value = String(degrees);
    }
    const offset = degrees - bakedAngleRef.current;
    if (stageRef.current) {
      stageRef.current.style.transform = Math.abs(offset) > 0.05 ? `rotate(${offset}deg)` : '';
    }
    if (hintRef.current) {
      hintRef.current.textContent = Math.abs(offset) > 0.2
        ? 'Release the slider to lock rotation before cropping.'
        : hintRef.current.dataset.idle || '';
    }
  }

  async function bakeRotation(degrees: number, cancelled = false) {
    const base = baseRef.current;
    if (!base) return;
    const generation = ++bakeGeneration.current;
    setBaking(true);
    try {
      const rotated = rotateCanvasDegrees(base, degrees);
      if (cancelled || generation !== bakeGeneration.current) return;
      setNatural({ width: rotated.width, height: rotated.height });
      bakedAngleRef.current = degrees;
      setBakedAngle(degrees);
      liveAngleRef.current = degrees;
      const blob = await new Promise<Blob | null>((resolve) => rotated.toBlob(resolve, 'image/jpeg', 0.92));
      if (!blob || cancelled || generation !== bakeGeneration.current) return;
      if (previewObjectUrl.current) URL.revokeObjectURL(previewObjectUrl.current);
      const url = URL.createObjectURL(blob);
      previewObjectUrl.current = url;
      setPreviewUrl(url);
      setDiagram(null);
      setMapBox(null);
      onReady(null);
      requestAnimationFrame(() => syncAngleChrome(degrees));
    } finally {
      if (!cancelled && generation === bakeGeneration.current) setBaking(false);
    }
  }

  useEffect(() => {
    let cancelled = false;
    async function prepare() {
      onReady(null);
      setDiagram(null);
      setMapBox(null);
      setDraft(null);
      setError('');
      liveAngleRef.current = 0;
      bakedAngleRef.current = 0;
      setBakedAngle(0);
      setOpen(false);
      if (!source) {
        setPreviewUrl(null);
        setThumbUrl(null);
        setNatural({ width: 0, height: 0 });
        baseRef.current = null;
        return;
      }
      try {
        const image = await loadImage(source);
        if (cancelled) return;
        const canvas = document.createElement('canvas');
        canvas.width = image.naturalWidth;
        canvas.height = image.naturalHeight;
        const context = canvas.getContext('2d');
        if (!context) throw new Error('Could not prepare the board canvas.');
        context.drawImage(image, 0, 0);
        baseRef.current = canvas;
        setThumbUrl(source);
        await bakeRotation(0, cancelled);
      } catch (err) {
        if (!cancelled) setError(err instanceof Error ? err.message : 'Could not open that image.');
      }
    }
    void prepare();
    return () => { cancelled = true; };
  }, [source]);

  useEffect(() => {
    return () => {
      if (previewObjectUrl.current) URL.revokeObjectURL(previewObjectUrl.current);
    };
  }, []);

  useEffect(() => {
    if (!open) return;
    setDisplay({ width: 0, height: 0 });
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setOpen(false);
    };
    window.addEventListener('keydown', onKey);
    const previous = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    requestAnimationFrame(() => syncAngleChrome(liveAngleRef.current));
    return () => {
      window.removeEventListener('keydown', onKey);
      document.body.style.overflow = previous;
    };
  }, [open]);

  useEffect(() => {
    if (!open || !natural.width) return;
    let cancelled = false;
    const measure = () => {
      const wrap = wrapRef.current;
      if (!wrap || cancelled) return;
      const availableWidth = Math.max(0, wrap.clientWidth - 24);
      const maxHeight = Math.max(240, Math.min(wrap.clientHeight || window.innerHeight - 240, window.innerHeight - 240));
      if (availableWidth < 40) return;
      let width = availableWidth;
      let height = Math.round((width * natural.height) / natural.width);
      if (height > maxHeight) {
        height = maxHeight;
        width = Math.round((maxHeight * natural.width) / natural.height);
      }
      width = Math.max(160, width);
      height = Math.max(120, height);
      setDisplay((prev) => (prev.width === width && prev.height === height ? prev : { width, height }));
    };
    measure();
    const raf = window.requestAnimationFrame(measure);
    const wrap = wrapRef.current;
    const observer = wrap ? new ResizeObserver(measure) : null;
    if (wrap && observer) observer.observe(wrap);
    window.addEventListener('resize', measure);
    return () => {
      cancelled = true;
      window.cancelAnimationFrame(raf);
      observer?.disconnect();
      window.removeEventListener('resize', measure);
    };
  }, [natural.width, natural.height, open]);

  useEffect(() => {
    let cancelled = false;
    async function emit() {
      if (!previewUrl || !diagram || !natural.width) {
        onReady(null);
        return;
      }
      const response = await fetch(previewUrl);
      const boardBlob = await response.blob();
      if (cancelled) return;
      const prep: BoardPrep = { diagram };
      if (mapBox) prep.map = mapBox;
      onReady({ prep, boardBlob, previewUrl });
    }
    void emit();
    return () => { cancelled = true; };
  }, [diagram, mapBox, previewUrl, natural.width]);

  function toImagePoint(event: ReactPointerEvent<HTMLDivElement>) {
    const stage = stageRef.current;
    if (!stage || !display.width || !natural.width) return null;
    const rect = stage.getBoundingClientRect();
    const scaleX = natural.width / display.width;
    const scaleY = natural.height / display.height;
    return {
      x: (event.clientX - rect.left) * scaleX,
      y: (event.clientY - rect.top) * scaleY,
    };
  }

  function rotationPending() {
    return Math.abs(liveAngleRef.current - bakedAngleRef.current) > 0.2;
  }

  function onPointerDown(event: ReactPointerEvent<HTMLDivElement>) {
    if (disabled || !previewUrl || baking || slidingRef.current || rotationPending()) return;
    const point = toImagePoint(event);
    if (!point) return;
    event.currentTarget.setPointerCapture(event.pointerId);
    setDraft({ start: point, current: point });
  }

  function onPointerMove(event: ReactPointerEvent<HTMLDivElement>) {
    if (!draft) return;
    const point = toImagePoint(event);
    if (!point) return;
    setDraft({ ...draft, current: point });
  }

  function onPointerUp() {
    if (!draft) return;
    const box = normalizeBox(draft.start, draft.current, natural.width, natural.height);
    setDraft(null);
    if (!box) {
      setError('Drag a larger box — at least about 40×40 pixels.');
      return;
    }
    setError('');
    if (target === 'diagram') setDiagram(box);
    else setMapBox(box);
  }

  function boxStyle(box: CropBox) {
    if (!natural.width || !display.width) return undefined;
    return {
      left: `${(box.x / natural.width) * 100}%`,
      top: `${(box.y / natural.height) * 100}%`,
      width: `${(box.w / natural.width) * 100}%`,
      height: `${(box.h / natural.height) * 100}%`,
    };
  }

  function onSliderInput(event: React.FormEvent<HTMLInputElement>) {
    slidingRef.current = true;
    syncAngleChrome(Number(event.currentTarget.value));
  }

  function onSliderCommit(event: React.SyntheticEvent<HTMLInputElement>) {
    slidingRef.current = false;
    const next = Number(event.currentTarget.value);
    liveAngleRef.current = next;
    if (Math.abs(next - bakedAngleRef.current) < 0.05) {
      syncAngleChrome(bakedAngleRef.current);
      return;
    }
    void bakeRotation(next);
  }

  function jumpAngle(next: number) {
    slidingRef.current = false;
    syncAngleChrome(next);
    void bakeRotation(next);
  }

  const draftBox = draft ? normalizeBox(draft.start, draft.current, natural.width, natural.height) : null;
  const idleHint = diagram
    ? `Diagram ${diagram.w}×${diagram.h} · ${mapBox ? `Map ${mapBox.w}×${mapBox.h}` : 'Map crop optional'}`
    : 'Drag to crop the diagram · Map crop optional';
  const status = diagram
    ? `Diagram ready${mapBox ? ' · map ready' : ' · map optional'}`
    : source
      ? 'Open to rotate and crop'
      : 'Attach a board page first';

  const modal = open && source ? createPortal(
    <div className="board-crop-modal" role="dialog" aria-modal="true" aria-label="Rotate and crop board">
      <div className="board-crop-modal-backdrop" onClick={() => setOpen(false)} />
      <div className="board-crop-modal-panel">
        <header className="board-crop-modal-head">
          <div>
            <p className="eyebrow">BOARD PREP</p>
            <h3>Rotate and crop</h3>
            <p className="hint">Nudge the angle until the grid is square, then drag a tight diagram box.</p>
          </div>
          <button type="button" className="board-crop-close" onClick={() => setOpen(false)} aria-label="Close">Close</button>
        </header>

        <div className="board-crop-toolbar">
          <label className="board-crop-angle">
            <span ref={angleLabelRef}>Rotate {bakedAngle.toFixed(1)}°</span>
            <input
              ref={sliderRef}
              type="range"
              min={-180}
              max={180}
              step={0.1}
              defaultValue={bakedAngle}
              disabled={disabled || baking}
              onInput={onSliderInput}
              onPointerUp={onSliderCommit}
              onTouchEnd={onSliderCommit}
              onKeyUp={onSliderCommit}
              onBlur={onSliderCommit}
            />
          </label>
          <div className="board-crop-actions">
            <button type="button" disabled={disabled || baking} onClick={() => jumpAngle(wrapAngle(liveAngleRef.current - 90))}>−90°</button>
            <button type="button" disabled={disabled || baking} onClick={() => jumpAngle(wrapAngle(liveAngleRef.current + 90))}>+90°</button>
            <button type="button" disabled={disabled || baking} onClick={() => jumpAngle(0)}>0°</button>
            <button type="button" className={target === 'diagram' ? 'selected' : ''} disabled={disabled || !previewUrl} onClick={() => setTarget('diagram')}>Diagram</button>
            <button type="button" className={target === 'map' ? 'selected' : ''} disabled={disabled || !previewUrl} onClick={() => setTarget('map')}>Map</button>
            {mapBox && <button type="button" disabled={disabled} onClick={() => setMapBox(null)}>Clear map</button>}
          </div>
        </div>

        {error && <p className="notice" role="status">{error}</p>}

        {previewUrl && (
          <div className="board-crop-modal-stage-wrap" ref={wrapRef}>
            {display.width > 0 && (
              <div
                className="board-crop-stage"
                ref={stageRef}
                style={{ width: display.width, height: display.height }}
                onPointerDown={onPointerDown}
                onPointerMove={onPointerMove}
                onPointerUp={onPointerUp}
                onPointerCancel={onPointerUp}
              >
                <img src={previewUrl} alt="Board page for cropping" draggable={false} />
                {diagram && <span className="board-crop-box diagram" style={boxStyle(diagram)} aria-hidden="true" />}
                {mapBox && <span className="board-crop-box map" style={boxStyle(mapBox)} aria-hidden="true" />}
                {draftBox && <span className={`board-crop-box draft ${target}`} style={boxStyle(draftBox)} aria-hidden="true" />}
              </div>
            )}
          </div>
        )}

        <footer className="board-crop-modal-foot">
          <p className="hint" ref={hintRef} data-idle={idleHint}>
            {baking ? 'Updating rotation…' : idleHint}
          </p>
          <button type="button" className="primary-button" disabled={!diagram} onClick={() => setOpen(false)}>
            {diagram ? 'Done' : 'Close'}
          </button>
        </footer>
      </div>
    </div>,
    document.body,
  ) : null;

  return (
    <section className="board-crop" aria-label="Crop map and diagram">
      <div className="board-crop-head">
        <div>
          <p className="eyebrow">BOARD PREP</p>
          <h3>Rotate and crop</h3>
          <p className="hint">{status}</p>
        </div>
        <button type="button" className="primary-button" disabled={disabled || !source} onClick={() => setOpen(true)}>
          {diagram ? 'Edit crop' : 'Open crop desk'}
        </button>
      </div>
      {error && !open && <p className="notice" role="status">{error}</p>}
      {(thumbUrl || previewUrl) && (
        <button
          type="button"
          className={`board-crop-thumb ${diagram ? 'ready' : ''}`}
          disabled={disabled || !source}
          onClick={() => setOpen(true)}
          aria-label="Open larger crop view"
        >
          <img src={previewUrl || thumbUrl || ''} alt="Board page preview" draggable={false} />
          {diagram && <span className="board-crop-thumb-badge">Cropped</span>}
        </button>
      )}
      {!source && <p className="hint">Attach a board page, then click it to rotate and crop.</p>}
      {modal}
    </section>
  );
}
