import { useState } from 'react'
import { Check, Palette, Pencil, Plus, Trash2, X } from 'lucide-react'
import { useTranslation } from 'react-i18next'

import { ApiError, api } from '@/api/client'
import type { Book } from '@/api/types'
import { useBooks } from '@/state/books'
import { useContacts } from '@/state/contacts'
import { ConfirmDialog } from './ConfirmDialog'

/** Creating, renaming, recolouring and removing address books.
 *
 * A colour the server will not store is kept in this browser instead, and the
 * interface says so rather than offering a picker that silently does nothing.
 * Which it is comes from the server's own answer to the PROPPATCH, not from a
 * guess about what Radicale supports.
 */
const SWATCHES = [
  '#6c9fff', '#6bcb77', '#ffc144', '#ff6b6b',
  '#b06cff', '#2ec5c5', '#ff8fb1', '#8da2fb',
]

export function BookManager({ onChanged }: { onChanged: () => void }) {
  const { t } = useTranslation()
  const books = useBooks((state) => state.books)
  const refresh = useBooks((state) => state.refresh)
  const colourOf = useBooks((state) => state.colourOf)
  const setLocalColour = useBooks((state) => state.setLocalColour)
  const indexes = useContacts((state) => state.indexes)

  const [adding, setAdding] = useState(false)
  const [name, setName] = useState('')
  const [editing, setEditing] = useState<string | null>(null)
  const [removing, setRemoving] = useState<Book | null>(null)
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState<ApiError | null>(null)

  async function run(work: () => Promise<unknown>) {
    setBusy(true)
    setFailure(null)
    try {
      await work()
      await refresh()
      onChanged()
    } catch (caught) {
      setFailure(caught instanceof ApiError ? caught : null)
    } finally {
      setBusy(false)
    }
  }

  const message = failure ? t(`error.${failure.code}`, { defaultValue: '' }) : ''

  return (
    <div className="px-3 pb-3">
      {message && (
        <p role="alert" className="mb-2 text-xs text-danger">
          {message}
        </p>
      )}

      <ul className="space-y-1">
        {books.map((book) => (
          <li key={book.book_id} className="rounded-lg border border-border px-2 py-1.5">
            {editing === book.book_id ? (
              <Rename
                book={book}
                busy={busy}
                onCancel={() => setEditing(null)}
                onSave={(next) =>
                  void run(async () => {
                    await api.renameBook(book.book_id, { display_name: next })
                    setEditing(null)
                  })
                }
              />
            ) : (
              <div className="flex items-center gap-2">
                <span
                  aria-hidden="true"
                  className="h-3 w-3 shrink-0 rounded-sm"
                  style={{ backgroundColor: colourOf(book) ?? undefined }}
                />
                <span className="min-w-0 flex-1 truncate text-xs text-text">
                  {book.display_name}
                </span>
                {book.read_only !== true && (
                  <>
                    <button
                      type="button"
                      onClick={() => setEditing(book.book_id)}
                      aria-label={t('books.rename')}
                      className="touch-target rounded p-1 text-muted2 hover:text-text"
                    >
                      <Pencil className="h-3 w-3" />
                    </button>
                    <button
                      type="button"
                      onClick={() => setRemoving(book)}
                      disabled={books.length <= 1}
                      aria-label={t('books.delete')}
                      className="touch-target rounded p-1 text-muted2 hover:text-danger disabled:opacity-30"
                    >
                      <Trash2 className="h-3 w-3" />
                    </button>
                  </>
                )}
              </div>
            )}

            <Swatches
              book={book}
              current={colourOf(book)}
              onPick={(colour) => {
                if (book.writable_props.includes('color')) {
                  void run(() => api.renameBook(book.book_id, { color: colour }))
                } else {
                  setLocalColour(book.book_id, colour)
                }
              }}
            />
          </li>
        ))}
      </ul>

      {adding ? (
        <div className="mt-2 flex items-center gap-1.5">
          <input
            autoFocus
            value={name}
            onChange={(event) => setName(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === 'Escape') setAdding(false)
              if (event.key === 'Enter' && name.trim()) {
                void run(async () => {
                  await api.createBook(name.trim())
                  setName('')
                  setAdding(false)
                })
              }
            }}
            placeholder={t('books.name')}
            aria-label={t('books.name')}
            className="min-w-0 flex-1 rounded-lg border border-border2 bg-bg px-2 py-1.5 text-xs text-text"
          />
          <button
            type="button"
            disabled={busy || !name.trim()}
            onClick={() =>
              void run(async () => {
                await api.createBook(name.trim())
                setName('')
                setAdding(false)
              })
            }
            aria-label={t('editor.save')}
            className="touch-target rounded-lg border border-border2 p-1.5 text-muted hover:text-text"
          >
            <Check className="h-3.5 w-3.5" />
          </button>
        </div>
      ) : (
        <button
          type="button"
          onClick={() => setAdding(true)}
          className="mt-2 flex items-center gap-1.5 rounded-lg border border-dashed border-border2 px-2.5 py-1.5 text-xs text-muted hover:border-solid hover:text-text"
        >
          <Plus aria-hidden="true" className="h-3 w-3" />
          {t('books.add')}
        </button>
      )}

      {removing && (
        <ConfirmDialog
          title={t('books.deleteTitle', { name: removing.display_name })}
          body={t('books.deleteBody')}
          confirmLabel={t('editor.delete')}
          danger
          busy={busy}
          onConfirm={() => {
            const index = indexes[removing.book_id]
            // The count is the guard: a book that changed since it was shown
            // refuses, rather than taking more with it than was agreed.
            const total = (index?.count ?? 0) + (index?.group_count ?? 0)
            void run(async () => {
              await api.deleteBook(removing.book_id, total)
              setRemoving(null)
            })
          }}
          onCancel={() => setRemoving(null)}
        />
      )}
    </div>
  )
}

function Rename({
  book,
  busy,
  onSave,
  onCancel,
}: {
  book: Book
  busy: boolean
  onSave: (name: string) => void
  onCancel: () => void
}) {
  const { t } = useTranslation()
  const [draft, setDraft] = useState(book.display_name)
  return (
    <div className="flex items-center gap-1.5">
      <input
        autoFocus
        value={draft}
        onChange={(event) => setDraft(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === 'Escape') onCancel()
          if (event.key === 'Enter' && draft.trim()) onSave(draft.trim())
        }}
        aria-label={t('books.name')}
        className="min-w-0 flex-1 rounded-lg border border-border2 bg-bg px-2 py-1 text-xs text-text"
      />
      <button
        type="button"
        disabled={busy || !draft.trim()}
        onClick={() => onSave(draft.trim())}
        aria-label={t('editor.save')}
        className="touch-target rounded p-1 text-muted hover:text-text"
      >
        <Check className="h-3.5 w-3.5" />
      </button>
      <button
        type="button"
        onClick={onCancel}
        aria-label={t('editor.cancel')}
        className="touch-target rounded p-1 text-muted2 hover:text-text"
      >
        <X className="h-3.5 w-3.5" />
      </button>
    </div>
  )
}

function Swatches({
  book,
  current,
  onPick,
}: {
  book: Book
  current: string | null
  onPick: (colour: string) => void
}) {
  const { t } = useTranslation()
  const [open, setOpen] = useState(false)
  const serverStores = book.writable_props.includes('color')

  if (book.read_only === true) return null

  return (
    <div className="mt-1">
      <button
        type="button"
        onClick={() => setOpen((shown) => !shown)}
        aria-expanded={open}
        className="flex items-center gap-1 text-[0.65rem] text-muted2 hover:text-text"
      >
        <Palette aria-hidden="true" className="h-3 w-3" />
        {t('books.colour')}
      </button>
      {open && (
        <>
          <div className="mt-1 flex flex-wrap gap-1">
            {SWATCHES.map((colour) => (
              <button
                key={colour}
                type="button"
                onClick={() => {
                  onPick(colour)
                  setOpen(false)
                }}
                aria-label={colour}
                aria-pressed={current === colour}
                className={`h-4 w-4 rounded-sm ring-offset-1 ring-offset-surface ${
                  current === colour ? 'ring-2 ring-accent' : ''
                }`}
                style={{ backgroundColor: colour }}
              />
            ))}
          </div>
          {!serverStores && (
            <p className="mt-1 text-[0.65rem] leading-relaxed text-muted2">
              {t('books.colourLocal')}
            </p>
          )}
        </>
      )}
    </div>
  )
}
