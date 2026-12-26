import { useEffect, useRef, useState } from 'react';

type Props = {
  base: string;
  busy: boolean;
  onApply: (reply: string) => Promise<void>;
  onPreview: (src: string, alt: string) => void;
};

function png(image: HTMLImageElement) {
  const canvas = document.createElement('canvas');
  canvas.width = image.naturalWidth;
  canvas.height = image.naturalHeight;
  canvas.getContext('2d')!.drawImage(image, 0, 0);
  return new Promise<Blob>((resolve, reject) => {
    canvas.toBlob(blob => blob ? resolve(blob) : reject(new Error('Image unavailable')), 'image/png');
  });
}

export function ManualAi({ base, busy, onApply, onPreview }: Props) {
  const image = useRef<HTMLImageElement>(null);
  const [prompt, setPrompt] = useState('');
  const [reply, setReply] = useState('');
  const [showPrompt, setShowPrompt] = useState(false);
  const [copied, setCopied] = useState('');
  const [error, setError] = useState('');
  const [ready, setReady] = useState(false);
  const src = base + '/image/manual.jpg';

  useEffect(() => {
    const controller = new AbortController();
    fetch(base + '/manual', { signal: controller.signal })
      .then(async response => {
        const data = await response.json();
        if (!response.ok) throw new Error(data.error);
        setPrompt(data.prompt);
      })
      .catch(err => { if (!controller.signal.aborted) setError(err.message); });
    return () => controller.abort();
  }, [base]);

  async function copy(which: 'prompt' | 'image') {
    setCopied('');
    try {
      if (which === 'prompt') await navigator.clipboard.writeText(prompt);
      else await navigator.clipboard.write([new ClipboardItem({ 'image/png': png(image.current!) })]);
      setCopied(which === 'prompt' ? 'Prompt copied. Paste it into your chat before copying the image.'
        : 'Image copied. Paste it into the same message.');
    } catch {
      if (which === 'prompt') setShowPrompt(true);
      setCopied(which === 'prompt' ? 'Select the prompt below and copy it manually.' : 'Use Save image and attach the file to your chat.');
    }
  }

  async function submit() {
    setError('');
    try { await onApply(reply); }
    catch (err) { setError(err instanceof Error ? err.message : 'Could not apply the reply.'); }
  }

  return <section className="manual-ai" aria-label="Manual AI">
    <div className="manual-share">
      <button className="scan-panel" type="button" onClick={() => onPreview(src, 'Image for your chat')}>
        <img ref={image} src={src} alt="Scan prepared for your AI chat" onLoad={() => setReady(true)}
          onError={() => setError('Could not prepare the image. Check your scan and reload.')}/>
        Preview image
      </button>
      <div>
        <h3>1. Ask your AI chat</h3>
        <p>Paste the prompt, then paste the image into the same message. Use any chat that accepts pictures.</p>
        <div className="scan-row">
          <button type="button" disabled={!prompt} onClick={() => void copy('prompt')}>Copy prompt</button>
          <button type="button" disabled={!ready} onClick={() => void copy('image')}>Copy image</button>
          <a href={src} download="puzzle.jpg">Save image</a>
        </div>
        <small role="status">{copied || 'Check the photo before sharing. Nothing is sent automatically.'}</small>
      </div>
    </div>
    <details open={showPrompt} onToggle={event => setShowPrompt(event.currentTarget.open)}>
      <summary>View prompt</summary>
      <textarea aria-label="Prompt for AI" rows={6} value={prompt} readOnly onFocus={event => event.target.select()}/>
    </details>
    <h3>2. Paste the reply</h3>
    <textarea aria-label="AI reply" placeholder="Paste the complete JSON reply here" rows={4} spellCheck={false}
      value={reply} onChange={event => { setReply(event.target.value); setError(''); }}/>
    {error && <p role="alert">{error}</p>}
    <button className="primary-button" type="button" disabled={busy || !reply.trim()} onClick={() => void submit()}>
      {busy ? 'Checking…' : 'Review case'}
    </button>
  </section>;
}
