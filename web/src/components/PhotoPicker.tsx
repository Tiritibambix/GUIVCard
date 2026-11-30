import { useEffect, useRef, useState } from 'react'
import { Camera, Trash2 } from 'lucide-react'
import { useTranslation } from 'react-i18next'

import { Avatar } from './Avatar'
import { PhotoCropper } from './PhotoCropper'

/** The avatar in the editor, and the three things it can become.
 *
 * It holds the chosen image rather than sending it: the photo is a separate
 * request from the fields, and sending it before the card is saved would mean
 * a contact that exists with a photo and nothing else if the save then fails.
 * The editor uploads it once the card is written.
 */
export function PhotoPicker({
  name,
  initials,
  currentUrl,
  pending,
  removed,
  onPick,
  onRemove,
  onUndoRemove,
}: {
  name: string
  initials: string
  /** What the card has now, if anything. */
  currentUrl?: string | null
  /** What has been chosen but not yet sent. */
  pending: Blob | null
  removed: boolean
  onPick: (blob: Blob) => void
  onRemove: () => void
  onUndoRemove: () => void
}) {
  const { t } = useTranslation()
  const input = useRef<HTMLInputElement>(null)
  const [source, setSource] = useState<string | null>(null)
  const [preview, setPreview] = useState<string | null>(null)
  const [tooBig, setTooBig] = useState(false)

  // Object URLs are a handle on memory, so each one is released when it is
  // replaced and when this unmounts.
  useEffect(() => {
    if (!pending) {
      setPreview(null)
      return
    }
    const url = URL.createObjectURL(pending)
    setPreview(url)
    return () => URL.revokeObjectURL(url)
  }, [pending])

  useEffect(() => () => {
    if (source) URL.revokeObjectURL(source)
  }, [source])

  function choose(file: File | undefined) {
    if (!file) return
    // The server bounds this too; refusing here saves sending 40 MB to be
    // told so.
    if (file.size > 16 * 1024 * 1024) {
      setTooBig(true)
      return
    }
    setTooBig(false)
    setSource(URL.createObjectURL(file))
  }

  const shown = preview ?? (removed ? null : currentUrl)
  const hasSomething = Boolean(preview || (currentUrl && !removed))

  return (
    <div className="mt-3 flex items-center gap-4">
      <button
        type="button"
        onClick={() => input.current?.click()}
        aria-label={t('photo.change')}
        title={t('photo.change')}
        className="group relative shrink-0 rounded-full"
      >
        <Avatar
          name={name}
          initials={initials}
          photoUrl={shown}
          size="md"
          thumbnail={false}
        />
        <span className="absolute inset-0 flex items-center justify-center rounded-full bg-black/60 opacity-0 transition-opacity group-hover:opacity-100 group-focus-visible:opacity-100">
          <Camera aria-hidden="true" className="h-5 w-5 text-white" />
        </span>
      </button>

      <div className="min-w-0">
        <button
          type="button"
          onClick={() => input.current?.click()}
          className="rounded-lg border border-border2 px-3 py-1.5 text-xs text-muted hover:bg-surface2 hover:text-text"
        >
          {hasSomething ? t('photo.change') : t('photo.add')}
        </button>

        {hasSomething && (
          <button
            type="button"
            onClick={onRemove}
            className="ml-2 inline-flex items-center gap-1.5 rounded-lg border border-border2 px-3 py-1.5 text-xs text-muted hover:border-danger/30 hover:bg-danger/10 hover:text-danger"
          >
            <Trash2 aria-hidden="true" className="h-3 w-3" />
            {t('photo.remove')}
          </button>
        )}

        {removed && !preview && (
          <p className="mt-2 text-xs text-muted2">
            {t('photo.willBeRemoved')}{' '}
            <button
              type="button"
              onClick={onUndoRemove}
              className="text-accent hover:underline"
            >
              {t('photo.undo')}
            </button>
          </p>
        )}

        {tooBig && (
          <p role="alert" className="mt-2 text-xs text-danger">
            {t('error.too_large')}
          </p>
        )}
      </div>

      <input
        ref={input}
        type="file"
        accept="image/jpeg,image/png,image/gif,image/webp"
        className="sr-only"
        onChange={(event) => {
          choose(event.target.files?.[0])
          // Reset, so choosing the same file twice in a row still fires.
          event.target.value = ''
        }}
      />

      {source && (
        <PhotoCropper
          source={source}
          onCropped={(blob) => {
            onPick(blob)
            URL.revokeObjectURL(source)
            setSource(null)
          }}
          onCancel={() => {
            URL.revokeObjectURL(source)
            setSource(null)
          }}
        />
      )}
    </div>
  )
}
