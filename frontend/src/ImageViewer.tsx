import { RotateCcw, X } from 'lucide-react';
import { useEffect, useRef, useState, type PointerEvent } from 'react';
import { createPortal } from 'react-dom';

const MIN_ZOOM = 1;
const MAX_ZOOM = 8;
const WHEEL_ZOOM_RATE = 0.002;
const WHEEL_LINE_PIXELS = 20;
type Point = { x: number; y: number };
type View = Point & { scale: number };
const FIT_VIEW: View = { scale: MIN_ZOOM, x: 0, y: 0 };

export default function ImageViewer({ src, alt, onClose }: { src: string; alt: string; onClose: () => void }) {
  const [view, setView] = useState<View>(FIT_VIEW);
  const [failed, setFailed] = useState(false);
  const currentView = useRef<View>(FIT_VIEW);
  const pointers = useRef(new Map<number, Point>());
  const dialog = useRef<HTMLDivElement>(null);
  const viewport = useRef<HTMLDivElement>(null);
  const picture = useRef<HTMLImageElement>(null);
  const closeButton = useRef<HTMLButtonElement>(null);
  const closeRef = useRef(onClose);
  closeRef.current = onClose;

  function updateView(next: View) {
    const area = viewport.current;
    const img = picture.current;
    if (!area || !img) return;
    const maxX = Math.max(0, (img.offsetWidth * next.scale - area.clientWidth) / 2);
    const maxY = Math.max(0, (img.offsetHeight * next.scale - area.clientHeight) / 2);
    const bounded = { scale: next.scale, x: Math.max(-maxX, Math.min(maxX, next.x)), y: Math.max(-maxY, Math.min(maxY, next.y)) };
    currentView.current = bounded;
    setView(bounded);
  }

  function relativePoint(point: Point): Point {
    const rect = viewport.current!.getBoundingClientRect();
    return { x: point.x - rect.left - rect.width / 2, y: point.y - rect.top - rect.height / 2 };
  }

  function zoomAt(factor: number, from: Point, to = from) {
    const current = currentView.current;
    const scale = Math.max(MIN_ZOOM, Math.min(MAX_ZOOM, current.scale * factor));
    const ratio = scale / current.scale;
    updateView({ scale, x: to.x - (from.x - current.x) * ratio, y: to.y - (from.y - current.y) * ratio });
  }

  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    closeButton.current?.focus();
    const keydown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        event.stopImmediatePropagation();
        closeRef.current();
      } else if (event.key === 'Tab') {
        event.stopImmediatePropagation();
        const buttons = dialog.current!.querySelectorAll<HTMLButtonElement>('button:not(:disabled)');
        const first = buttons[0];
        const last = buttons[buttons.length - 1];
        if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
        else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
      }
    };
    const wheel = (event: WheelEvent) => {
      event.preventDefault();
      const area = viewport.current!;
      const delta = event.deltaY * (event.deltaMode === 1 ? WHEEL_LINE_PIXELS : event.deltaMode === 2 ? area.clientHeight : 1);
      zoomAt(Math.exp(-delta * WHEEL_ZOOM_RATE), relativePoint({ x: event.clientX, y: event.clientY }));
    };
    const resize = () => updateView(currentView.current);
    const area = viewport.current!;
    document.addEventListener('keydown', keydown, true);
    area.addEventListener('wheel', wheel, { passive: false });
    window.addEventListener('resize', resize);
    return () => {
      document.removeEventListener('keydown', keydown, true);
      area.removeEventListener('wheel', wheel);
      window.removeEventListener('resize', resize);
      document.body.style.overflow = previousOverflow;
      previous?.focus();
    };
  }, []);

  function pointerDown(event: PointerEvent<HTMLDivElement>) {
    if (event.button !== 0 || pointers.current.size >= 2) return;
    event.preventDefault();
    pointers.current.set(event.pointerId, { x: event.clientX, y: event.clientY });
    event.currentTarget.setPointerCapture(event.pointerId);
  }

  function pointerMove(event: PointerEvent<HTMLDivElement>) {
    const previous = pointers.current.get(event.pointerId);
    if (!previous) return;
    event.preventDefault();
    const before = [...pointers.current.values()];
    pointers.current.set(event.pointerId, { x: event.clientX, y: event.clientY });
    if (before.length === 2) {
      const after = [...pointers.current.values()];
      const distance = (points: Point[]) => Math.hypot(points[1].x - points[0].x, points[1].y - points[0].y);
      const center = (points: Point[]) => relativePoint({ x: (points[0].x + points[1].x) / 2, y: (points[0].y + points[1].y) / 2 });
      const oldDistance = distance(before);
      if (oldDistance > 0) zoomAt(distance(after) / oldDistance, center(before), center(after));
    } else {
      const current = currentView.current;
      updateView({ ...current, x: current.x + event.clientX - previous.x, y: current.y + event.clientY - previous.y });
    }
  }

  function pointerEnd(event: PointerEvent<HTMLDivElement>) {
    pointers.current.delete(event.pointerId);
    if (event.currentTarget.hasPointerCapture(event.pointerId)) event.currentTarget.releasePointerCapture(event.pointerId);
  }

  return createPortal(<div ref={dialog} className="image-viewer" role="dialog" aria-modal="true" aria-label="图片大图">
    <div className="image-viewer-toolbar">
      <span>图片大图 · {Math.round(view.scale * 100)}%</span>
      <button type="button" disabled={failed} onClick={() => updateView(FIT_VIEW)}><RotateCcw size={16} />适应窗口</button>
      <button ref={closeButton} type="button" aria-label="关闭图片大图" onClick={onClose}><X size={21} /></button>
    </div>
    <div ref={viewport} className={`image-viewer-viewport ${view.scale > MIN_ZOOM ? 'zoomed' : ''}`}
      onPointerDown={pointerDown} onPointerMove={pointerMove} onPointerUp={pointerEnd} onPointerCancel={pointerEnd}
      onLostPointerCapture={event => pointers.current.delete(event.pointerId)}>
      {failed ? <p role="alert">图片加载失败，请关闭后重新打开。</p> : <img ref={picture} src={src} alt={alt} draggable={false}
        style={{ transform: `translate(${view.x}px, ${view.y}px) scale(${view.scale})` }} onError={() => setFailed(true)} />}
    </div>
    <p className="image-viewer-hint">电脑滚轮缩放 · 手机双指缩放 · 放大后拖动查看</p>
  </div>, document.body);
}
