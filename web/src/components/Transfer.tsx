import { useRef, useState } from 'react'
import { Download, Upload } from 'lucide-react'
import { useTranslation } from 'react-i18next'

import { ApiError, api } from '@/api/client'
import type { ImportPreview, ImportResult } from '@/api/types'
import { useBooks } from '@/state/books'
import { useFocusTrap } from '@/hooks/useFocusTrap'
import { createPortal } from 'react-dom'

/** Taking contacts out, and putting them in.
 *
 * The import shows what it would do before it does any of it. A file can hold
 * thousands of cards, and being told the outcome beforehand is the difference
 * between a migration and a gamble.
 */
export function TransferButtons({
  bookId,
  canWrite,
  onImported,
}: {
  bookId: string | null
  canWrite: boolean
  onImported: () => void
}) {
  const { t } = useTranslation()
  const [importing, setImporting] = useState(false)

  if (!bookId) return null

  return (
    <>
      <a
        href={api.exportUrl(bookId)}
        title={t('transfer.exportHint')}
        className="touch-target flex items-center gap-1.5 rounded-xl border border-border bg-surface px-3 py-2 text-xs text-muted hover:bg-surface2 hover:text-text"
      >
        <Download aria-hidden="true" className="h-3.5 w-3.5" />
        <span className="hidden sm:inline">{t('transfer.export')}</span>
      </a>

      {canWrite && (
        <button
          type="button"
          onClick={() => setImporting(true)}
          className="touch-target flex items-center gap-1.5 rounded-xl border border-border bg-surface px-3 py-2 text-xs text-muted hover:bg-surface2 hover:text-text"
        >
          <Upload aria-hidden="true" className="h-3.5 w-3.5" />
          <span className="hidden sm:inline">{t('transfer.import')}</span>
        </button>
      )}

      {importing && (
        <ImportDialog
          bookId={bookId}
          onClose={() => setImporting(false)}
          onDone={() => {
            setImporting(false)
            onImported()
          }}
        />
      )}
    </>
  )
}

function ImportDialog({
  bookId,
  onClose,
  onDone,
}: {
  bookId: string
  onClose: () => void
  onDone: () => void
}) {
  const { t } = useTranslation()
  const panel = useRef<HTMLDivElement>(null)
  useFocusTrap(panel, onClose)
  const books = useBooks((state) => state.books)

  const [file, setFile] = useState<File | null>(null)
  const [preview, setPreview] = useState<ImportPreview | null>(null)
  const [result, setResult] = useState<ImportResult | null>(null)
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState<ApiError | null>(null)
  const [target, setTarget] = useState(bookId)

  const writable = books.filter((book) => book.read_only !== true)

  async function choose(chosen: File | undefined) {
    if (!chosen) return
    setFile(chosen)
    setPreview(null)
    setResult(null)
    setBusy(true)
    setFailure(null)
    try {
      setPreview(await api.previewImport(target, chosen))
    } catch (caught) {
      setFailure(caught instanceof ApiError ? caught : null)
    } finally {
      setBusy(false)
    }
  }

  async function confirm() {
    if (!file) return
    setBusy(true)
    setFailure(null)
    try {
      setResult(await api.importInto(target, file))
      onDone()
    } catch (caught) {
      setFailure(caught instanceof ApiError ? caught : null)
    } finally {
      setBusy(false)
    }
  }

  const message = failure ? t(`error.${failure.code}`, { defaultValue: '' }) : ''

  return createPortal(
    <div className="fixed inset-0 z-[60] flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm">
      <div
        ref={panel}
        role="dialog"
        aria-modal="true"
        aria-label={t('transfer.importTitle')}
        className="w-full max-w-md rounded-2xl border border-border2 bg-surface p-5"
      >
        <h2 className="font-display text-lg text-text">{t('transfer.importTitle')}</h2>

        {writable.length > 1 && (
          <label className="mt-4 block">
            <span className="text-[0.7rem] font-medium uppercase tracking-wider text-muted">
              {t('editor.addressBook')}
            </span>
            <select
              value={target}
              onChange={(event) => {
                setTarget(event.target.value)
                setPreview(null)
                setResult(null)
              }}
              className="mt-1.5 w-full rounded-xl border border-border2 bg-bg px-3 py-2 text-sm text-text"
            >
              {writable.map((book) => (
                <option key={book.book_id} value={book.book_id}>
                  {book.display_name}
                </option>
              ))}
            </select>
          </label>
        )}

        <label className="mt-4 block">
          <span className="text-[0.7rem] font-medium uppercase tracking-wider text-muted">
            {t('transfer.choose')}
          </span>
          <input
            type="file"
            accept=".vcf,text/vcard"
            onChange={(event) => void choose(event.target.files?.[0])}
            className="mt-1.5 w-full rounded-xl border border-border2 bg-bg px-3 py-2 text-sm text-text file:mr-3 file:rounded-lg file:border-0 file:bg-surface2 file:px-3 file:py-1.5 file:text-xs file:text-muted"
          />
        </label>

        {preview && !result && (
          <div className="mt-4 space-y-1 rounded-xl border border-border bg-bg p-3 text-sm">
            <p className="text-text">
              {t('transfer.willAdd', { count: preview.would_add })}
            </p>
            {preview.already_here > 0 && (
              <p className="text-muted">
                {t('transfer.alreadyHere', { count: preview.already_here })}
              </p>
            )}
            {preview.unreadable > 0 && (
              <p className="text-warn">
                {t('transfer.unreadable', { count: preview.unreadable })}
              </p>
            )}
            <p className="pt-1 text-xs text-muted2">{t('transfer.skipHint')}</p>
          </div>
        )}

        {result && (
          <p className="mt-4 rounded-xl border border-success/25 bg-success/10 px-3 py-2 text-sm text-success">
            {t('transfer.done', { count: result.added })}
          </p>
        )}

        {message && (
          <p role="alert" className="mt-3 text-sm text-danger">
            {message}
          </p>
        )}

        <div className="mt-5 flex justify-end gap-2">
          <button
            type="button"
            onClick={onClose}
            className="rounded-xl border border-border2 px-4 py-2 text-sm text-muted hover:bg-surface2 hover:text-text"
          >
            {result ? t('editor.close') : t('editor.cancel')}
          </button>
          {!result && (
            <button
              type="button"
              onClick={() => void confirm()}
              disabled={busy || !preview || preview.would_add === 0}
              className="rounded-xl bg-accent-strong px-5 py-2 text-sm font-medium text-white disabled:opacity-60"
            >
              {t('transfer.confirm')}
            </button>
          )}
        </div>
      </div>
    </div>,
    document.body,
  )
}
