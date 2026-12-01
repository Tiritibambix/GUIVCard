import { useCallback, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import Cropper, { type Area } from 'react-easy-crop'
import { useTranslation } from 'react-i18next'

import { useFocusTrap } from '@/hooks/useFocusTrap'

/** Choosing which part of a picture is the face.
 *
 * A convenience, not a safety measure. Whatever comes out of here is still
 * decoded, straightened, stripped of its metadata and bounded on the server,
 * because a cropped image is as much somebody else's bytes as the original
 * was. The browser decides the framing; the server decides what is stored.
 */

/** Past what any client displays, and small enough that the server's own
 *  bounding rarely has to do anything after it. */
const OUTPUT_SIZE = 512

async function cropToBlob(source: string, area: Area): Promise<Blob> {
  const image = await loadImage(source)
  const canvas = document.createElement('canvas')
  canvas.width = OUTPUT_SIZE
  canvas.height = OUTPUT_SIZE

  const context = canvas.getContext('2d')
  if (!context) throw new Error('This browser cannot draw the cropped image.')
  context.drawImage(
    image,
    area.x, area.y, area.width, area.height,
    0, 0, OUTPUT_SIZE, OUTPUT_SIZE,
  )

  return new Promise((resolve, reject) => {
    canvas.toBlob(
      (blob) => (blob ? resolve(blob) : reject(new Error('Empty crop.'))),
      'image/jpeg',
      0.9,
    )
  })
}

function loadImage(source: string): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const image = new Image()
    image.addEventListener('load', () => resolve(image))
    image.addEventListener('error', () => reject(new Error('Unreadable image.')))
    image.src = source
  })
}

export function PhotoCropper({
  source,
  onCropped,
  onCancel,
}: {
  /** An object URL for the file the person chose. */
  source: string
  onCropped: (blob: Blob) => void
  onCancel: () => void
}) {
  const { t } = useTranslation()
  const panel = useRef<HTMLDivElement>(null)
  useFocusTrap(panel, onCancel)

  const [crop, setCrop] = useState({ x: 0, y: 0 })
  const [zoom, setZoom] = useState(1)
  const [area, setArea] = useState<Area | null>(null)
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState(false)

  const onComplete = useCallback((_percent: Area, pixels: Area) => {
    setArea(pixels)
  }, [])

  async function accept() {
    if (!area) return
    setBusy(true)
    setFailed(false)
    try {
      onCropped(await cropToBlob(source, area))
    } catch {
      setFailed(true)
      setBusy(false)
    }
  }

  return createPortal(
    <div className="fixed inset-0 z-[70] flex items-center justify-center bg-black/80 p-4">
      <div
        ref={panel}
        role="dialog"
        aria-modal="true"
        aria-label={t('photo.cropTitle')}
        className="w-full max-w-md rounded-2xl border border-border2 bg-surface p-5"
      >
        <h2 className="mb-1 font-display text-lg text-text">{t('photo.cropTitle')}</h2>
        <p className="mb-4 text-xs text-muted">{t('photo.cropHint')}</p>

        <div className="relative h-64 overflow-hidden rounded-xl bg-bg">
          <Cropper
            image={source}
            crop={crop}
            zoom={zoom}
            aspect={1}
            cropShape="round"
            showGrid={false}
            onCropChange={setCrop}
            onZoomChange={setZoom}
            onCropComplete={onComplete}
          />
        </div>

        <label className="mt-4 block">
          <span className="text-[0.7rem] font-medium uppercase tracking-wider text-muted">
            {t('photo.zoom')}
          </span>
          <input
            type="range"
            min={1}
            max={4}
            step={0.01}
            value={zoom}
            onChange={(event) => setZoom(Number(event.target.value))}
            className="mt-2 w-full accent-accent"
          />
        </label>

        {failed && (
          <p role="alert" className="mt-3 text-sm text-danger">
            {t('photo.cropFailed')}
          </p>
        )}

        <div className="mt-5 flex justify-end gap-2">
          <button
            type="button"
            onClick={onCancel}
            className="rounded-xl border border-border2 px-4 py-2 text-sm text-muted hover:bg-surface2 hover:text-text"
          >
            {t('editor.cancel')}
          </button>
          <button
            type="button"
            onClick={() => void accept()}
            disabled={busy || !area}
            className="rounded-xl bg-accent-strong px-5 py-2 text-sm font-medium text-white disabled:opacity-60"
          >
            {t('photo.use')}
          </button>
        </div>
      </div>
    </div>,
    document.body,
  )
}
