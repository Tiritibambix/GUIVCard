import { useRef } from 'react'
import { createPortal } from 'react-dom'
import { useTranslation } from 'react-i18next'

import { useFocusTrap } from '@/hooks/useFocusTrap'

/** Asking before something irreversible.
 *
 * Portalled to the body rather than rendered in place: the main column is a
 * stacking context of its own, so a dialog drawn inside it would sit under
 * the page instead of over it.
 */
export function ConfirmDialog({
  title,
  body,
  confirmLabel,
  danger = false,
  busy = false,
  onConfirm,
  onCancel,
}: {
  title: string
  body?: string
  confirmLabel: string
  danger?: boolean
  busy?: boolean
  onConfirm: () => void
  onCancel: () => void
}) {
  const { t } = useTranslation()
  const panel = useRef<HTMLDivElement>(null)
  useFocusTrap(panel, onCancel)

  return createPortal(
    <div className="fixed inset-0 z-[60] flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm">
      <div
        ref={panel}
        role="dialog"
        aria-modal="true"
        aria-label={title}
        className={`w-full max-w-sm rounded-2xl border bg-surface p-6 text-center ${
          danger ? 'border-danger/30' : 'border-border2'
        }`}
      >
        <h2 className="font-display text-lg text-text">{title}</h2>
        {body && <p className="mt-2 text-sm text-muted">{body}</p>}
        <div className="mt-6 flex justify-center gap-2">
          <button
            type="button"
            onClick={onCancel}
            className="rounded-xl border border-border2 px-4 py-2 text-sm text-muted hover:bg-surface2 hover:text-text"
          >
            {t('editor.cancel')}
          </button>
          <button
            type="button"
            onClick={onConfirm}
            disabled={busy}
            className={`rounded-xl px-5 py-2 text-sm font-medium text-white disabled:opacity-60 ${
              danger ? 'bg-danger' : 'bg-accent'
            }`}
          >
            {confirmLabel}
          </button>
        </div>
      </div>
    </div>,
    document.body,
  )
}
