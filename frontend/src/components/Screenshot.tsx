import { useEffect, useRef, useState } from 'react'
import { scrollBehavior, type ImageInfo } from '../api'

const STEPS = [1, 1.5, 2, 3, 4]
const MIN = 1
const MAX = 6

interface Props {
  image: ImageInfo
  highlighted: Set<number>
  className?: string
  initialZoom?: number
  onEnlarge?: () => void
}

/** Screenshot with OCR boxes, zoom (buttons, ⌘/Ctrl + scroll, pinch) and auto-scroll to the hovered row. */
export default function Screenshot({ image, highlighted, className = '', initialZoom = 1, onEnlarge }: Props) {
  const [zoom, setZoom] = useState(initialZoom)
  const frame = useRef<HTMLDivElement>(null)
  const inner = useRef<HTMLDivElement>(null)

  // Zoom around the cursor with ⌘/Ctrl + wheel or trackpad pinch (which browsers send as ctrl+wheel).
  useEffect(() => {
    const el = frame.current
    if (!el) return
    const onWheel = (e: WheelEvent) => {
      if (!e.ctrlKey && !e.metaKey) return
      e.preventDefault()
      const rect = el.getBoundingClientRect()
      const px = (el.scrollLeft + e.clientX - rect.left) / el.scrollWidth
      const py = (el.scrollTop + e.clientY - rect.top) / el.scrollHeight
      setZoom((z) => {
        const next = Math.min(MAX, Math.max(MIN, z * Math.exp(-e.deltaY * 0.01)))
        requestAnimationFrame(() => {
          el.scrollLeft = px * el.scrollWidth - (e.clientX - rect.left)
          el.scrollTop = py * el.scrollHeight - (e.clientY - rect.top)
        })
        return next
      })
    }
    el.addEventListener('wheel', onWheel, { passive: false })
    return () => el.removeEventListener('wheel', onWheel)
  }, [])

  // Keep the hovered transaction visible when zoomed in.
  useEffect(() => {
    const el = frame.current
    if (!el || !highlighted.size) return
    const boxes = image.ocr_lines.filter((l) => highlighted.has(l.id))
    if (!boxes.length) return
    const top = Math.min(...boxes.map((b) => b.y)) * el.scrollHeight
    const bottom = Math.max(...boxes.map((b) => b.y + b.h)) * el.scrollHeight
    const left = Math.min(...boxes.map((b) => b.x)) * el.scrollWidth
    if (top < el.scrollTop || bottom > el.scrollTop + el.clientHeight) {
      el.scrollTo({ top: (top + bottom) / 2 - el.clientHeight / 2, behavior: scrollBehavior() })
    }
    if (zoom > 1 && (left < el.scrollLeft || left > el.scrollLeft + el.clientWidth)) {
      el.scrollTo({ left: left - 20, behavior: scrollBehavior() })
    }
  }, [highlighted, image, zoom])

  const stepUp = () => setZoom((z) => STEPS.find((s) => s > z + 0.01) ?? MAX)
  const stepDown = () => setZoom((z) => [...STEPS].reverse().find((s) => s < z - 0.01) ?? MIN)

  return (
    <div className={`screenshot ${className}`}>
      <div className="zoombar">
        <button onClick={stepDown} disabled={zoom <= MIN} title="Zoom out" aria-label="Zoom out">−</button>
        <button className="zoom-level" onClick={() => setZoom(1)} title="Fit width"
          aria-label={`Zoom ${Math.round(zoom * 100)} percent, fit to width`}>{Math.round(zoom * 100)}%</button>
        <button onClick={stepUp} disabled={zoom >= MAX} title="Zoom in" aria-label="Zoom in">+</button>
        <span className="muted small hint">⌘ + scroll to zoom</span>
        {onEnlarge && <button className="enlarge" onClick={onEnlarge} title="Open large view"><span aria-hidden="true">⤢</span> Enlarge</button>}
      </div>
      <div className="shot" ref={frame}>
        <div className="shot-inner" ref={inner} style={{ width: `${zoom * 100}%` }}>
          <img src={`/api/images/${image.id}/file?s=${image.status}`} alt={image.filename}
            onDoubleClick={onEnlarge} draggable={false} />
          <svg viewBox="0 0 1 1" preserveAspectRatio="none">
            {image.ocr_lines.map((l) => (
              <rect key={l.id} x={l.x} y={l.y} width={l.w} height={l.h}
                className={highlighted.has(l.id) ? 'hit' : l.confidence < 0.5 ? 'low' : ''}>
                <title>{`${l.text} (${Math.round(l.confidence * 100)}%)`}</title>
              </rect>
            ))}
          </svg>
        </div>
      </div>
    </div>
  )
}

interface LightboxProps {
  images: ImageInfo[]
  index: number
  highlighted: Set<number>
  onIndex: (i: number) => void
  onClose: () => void
}

/** Full-window view of the screenshots; Esc closes, ←/→ switch images. */
export function Lightbox({ images, index, highlighted, onIndex, onClose }: LightboxProps) {
  const closeButton = useRef<HTMLButtonElement>(null)

  // Move focus into the dialog on open and give it back to whatever opened it on close.
  useEffect(() => {
    const opener = document.activeElement as HTMLElement | null
    closeButton.current?.focus()
    return () => opener?.focus()
  }, [])

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
      if (e.key === 'ArrowRight' && index < images.length - 1) onIndex(index + 1)
      if (e.key === 'ArrowLeft' && index > 0) onIndex(index - 1)
    }
    window.addEventListener('keydown', onKey)
    document.body.style.overflow = 'hidden'
    return () => { window.removeEventListener('keydown', onKey); document.body.style.overflow = '' }
  }, [index, images.length, onClose, onIndex])

  const image = images[index]
  return (
    <div className="lightbox" onClick={onClose} role="dialog" aria-modal="true" aria-label={image.filename}>
      <div className="lightbox-panel" onClick={(e) => e.stopPropagation()}>
        <div className="lightbox-head">
          <strong>{image.filename}</strong>
          {images.length > 1 && (
            <span className="muted small">
              <button onClick={() => onIndex(index - 1)} disabled={index === 0} aria-label="Previous image">‹</button>
              {' '}{index + 1} / {images.length}{' '}
              <button onClick={() => onIndex(index + 1)} disabled={index === images.length - 1} aria-label="Next image">›</button>
            </span>
          )}
          <div className="spacer" />
          <button ref={closeButton} onClick={onClose} title="Close (Esc)" aria-label="Close">✕</button>
        </div>
        <Screenshot key={image.id} image={image} highlighted={highlighted} className="large" />
      </div>
    </div>
  )
}
