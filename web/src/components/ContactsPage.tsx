import { useCallback, useEffect, useMemo, useState } from 'react'
import { Folder, Plus } from 'lucide-react'
import { useTranslation } from 'react-i18next'

import { ApiError, api } from '@/api/client'
import type { ContactRow as Row, SortOrder } from '@/api/types'
import { useBackgroundSync } from '@/hooks/useBackgroundSync'
import { useRoute } from '@/hooks/useRoute'
import { useBooks } from '@/state/books'
import { prefetch as prefetchCard } from '@/state/cardMemory'
import { useContacts } from '@/state/contacts'
import { ContactCard } from './ContactCard'
import { ContactEditor } from './ContactEditor'
import { ContactRow } from './ContactRow'
import { TransferButtons } from './Transfer'
import { SearchField } from './SearchField'
import {
  Failure,
  ListSkeleton,
  NoContacts,
  NoFavourites,
  NoResults,
  NothingSelected,
} from './States'

const SORTS: SortOrder[] = ['family', 'given', 'org']

/** The contacts screen: a list on the left, a card on the right.
 *
 * On a narrow screen the list gives way to the card, so a phone shows one
 * thing at a time. None of the empty states ever replaces an open card: a
 * search that matches nothing must not throw away what someone was reading.
 */
export function ContactsPage() {
  const { t } = useTranslation()

  const books = useBooks((state) => state.books)
  const hidden = useBooks((state) => state.hidden)
  const colourOf = useBooks((state) => state.colourOf)

  const query = useContacts((state) => state.query)
  const sort = useContacts((state) => state.sort)
  const view = useContacts((state) => state.view)
  const indexes = useContacts((state) => state.indexes)
  const loading = useContacts((state) => state.loading)
  const initialising = useContacts((state) => state.initialising)
  const error = useContacts((state) => state.error)
  const load = useContacts((state) => state.load)
  const setQuery = useContacts((state) => state.setQuery)
  const setSort = useContacts((state) => state.setSort)
  const setView = useContacts((state) => state.setView)

  // Which contact is open lives in the URL, so it survives a reload and can
  // be sent to someone.
  const { route, open, close } = useRoute()
  const [creating, setCreating] = useState(false)
  const [starFailed, setStarFailed] = useState<ApiError | null>(null)
  const selected = route.filename ? { bookId: route.bookId, filename: route.filename } : null

  const visibleIds = useMemo(
    () => books.filter((book) => !hidden.includes(book.book_id)).map((b) => b.book_id),
    [books, hidden],
  )

  // Bumped after a write, so the list catches up with what just changed.
  const [changeToken, setChangeToken] = useState(0)
  const noteChange = useCallback(() => setChangeToken((token) => token + 1), [])

  // And after a change made somewhere else, which the poll notices. The
  // comparison is with the list on screen, read when the poll answers: only
  // this page knows which version of each book it is showing. A book whose
  // server reports no ctag cannot be judged, so it is reloaded every time.
  useBackgroundSync(
    useCallback(
      (polled) => {
        const shown = useContacts.getState().indexes
        const stale = polled.some(
          ({ book_id, ctag }) =>
            visibleIds.includes(book_id) &&
            (ctag === null || ctag !== shown[book_id]?.ctag),
        )
        if (stale) noteChange()
      },
      [visibleIds, noteChange],
    ),
  )

  useEffect(() => {
    void load(visibleIds)
    // The sort is part of what the server answers, so a change reloads.
  }, [load, visibleIds, sort, changeToken])

  const rows = useContacts((state) => state.rows)(visibleIds)
  const total = useContacts((state) => state.total)(visibleIds)
  const unreadable = useContacts((state) => state.unreadable)(visibleIds)
  const truncated = useContacts((state) => state.truncated)(visibleIds)

  const searching = query.trim() !== ''
  const loadedAny = visibleIds.some((id) => id in indexes)

  // Keyed on `books`, not on the selector: that function's identity never
  // changes, so a memo depending on it is computed once — before the books
  // have loaded — and every row then thinks its address book is read-only.
  const writableIds = useMemo(
    () => new Set(books.filter((book) => book.read_only !== true)
      .map((book) => book.book_id)),
    [books],
  )
  const canWrite = writableIds.size > 0

  /** Starring is a whole-card write, like any other change to a contact, so
   *  it carries the row's ETag and reports a race rather than retrying. */
  async function toggleStar(row: Row) {
    setStarFailed(null)
    try {
      await api.setFavourite(row.book_id, row.filename, !row.favourite, row.etag)
      noteChange()
    } catch (caught) {
      setStarFailed(caught instanceof ApiError ? caught : null)
    }
  }

  const colourFor = (bookId: string) => {
    if (visibleIds.length < 2) return null
    const book = books.find((item) => item.book_id === bookId)
    return book ? colourOf(book) : null
  }

  function body() {
    if (error && !loadedAny) {
      return <Failure error={error} onRetry={() => void load(visibleIds)} />
    }
    if (initialising || (loading && !loadedAny)) return <ListSkeleton />
    if (rows.length > 0) {
      return (
        <ul id="contact-list" className="space-y-0.5">
          {rows.map((row) => (
            <li key={row.id}>
              <ContactRow
                row={row}
                selected={
                  selected?.bookId === row.book_id &&
                  selected?.filename === row.filename
                }
                colour={colourFor(row.book_id)}
                canWrite={writableIds.has(row.book_id)}
                onSelect={() => open(row.book_id, row.filename)}
                onPrefetch={() => prefetchCard(row.book_id, row.filename, row.etag)}
                onToggleFavourite={() => void toggleStar(row)}
              />
            </li>
          ))}
        </ul>
      )
    }
    if (searching) return <NoResults query={query.trim()} />
    if (view === 'favourites') return <NoFavourites />
    return <NoContacts />
  }

  return (
    <>
      <div className="flex items-center justify-between gap-3">
        <div className="flex min-w-0 items-baseline gap-3">
          <h1 className="font-display text-xl text-text">{t('nav.contacts')}</h1>
          {loadedAny && (
            <span
              className="text-sm tabular-nums text-muted"
              role="status"
              aria-live="polite"
            >
              {searching || view === 'favourites'
                ? t('list.showing', { shown: rows.length, total })
                : t('list.total', { count: total })}
            </span>
          )}
        </div>

        <div className="flex shrink-0 items-center gap-2">
          <button
            type="button"
            // The sidebar is hidden on a narrow screen, so the books are
            // reached from here. The sheet itself arrives with the editor.
            disabled
            title={t('nav.manageAddressBooks')}
            aria-label={t('nav.manageAddressBooks')}
            className="touch-target rounded-lg px-2 py-1.5 text-muted2 md:hidden"
          >
            <Folder className="h-5 w-5" />
          </button>
          <TransferButtons
            bookId={visibleIds[0] ?? null}
            canWrite={canWrite}
            onImported={noteChange}
          />
          <button
            type="button"
            onClick={() => setCreating(true)}
            disabled={!canWrite}
            title={canWrite ? t('list.newContact') : t('books.readOnlyHint')}
            className={`flex items-center gap-1.5 rounded-xl bg-accent-strong px-3 py-2 text-sm font-medium text-white max-md:min-h-11 ${
              canWrite ? '' : 'cursor-not-allowed opacity-50'
            }`}
          >
            <Plus aria-hidden="true" className="h-4 w-4" />
            <span className="hidden sm:inline">{t('list.newContact')}</span>
          </button>
        </div>
      </div>

      <SearchField value={query} onChange={setQuery} />

      <div className="flex flex-wrap items-center gap-2">
        <div
          role="group"
          aria-label={t('nav.contacts')}
          className="inline-flex rounded-xl bg-surface p-1"
        >
          {(['all', 'favourites'] as const).map((option) => (
            <button
              key={option}
              type="button"
              aria-pressed={view === option}
              onClick={() => setView(option)}
              className={`rounded-lg px-3 py-1.5 text-sm max-md:min-h-11 ${
                view === option ? 'bg-accent-strong text-white' : 'text-muted'
              }`}
            >
              {option === 'all' ? t('list.allContacts') : t('list.favourites')}
            </button>
          ))}
        </div>

        <label className="ml-auto flex items-center gap-1.5 text-xs text-muted">
          <span className="sr-only">{t('list.sort')}</span>
          <select
            value={sort}
            onChange={(event) => setSort(event.target.value as SortOrder)}
            className="rounded-lg border border-border bg-surface px-2 py-1.5 text-xs text-muted focus:border-accent"
          >
            {SORTS.map((option) => (
              <option key={option} value={option} className="bg-surface2 text-text">
                {t(
                  option === 'family'
                    ? 'list.sortFamily'
                    : option === 'given'
                      ? 'list.sortGiven'
                      : 'list.sortOrg',
                )}
              </option>
            ))}
          </select>
        </label>
      </div>

      {starFailed && (
        <p role="alert" className="rounded-xl border border-danger/25 bg-danger/10 px-3 py-2 text-xs text-danger">
          {t(`error.${starFailed.code}`, { defaultValue: t('error.unknown') })}
        </p>
      )}
      {unreadable > 0 && (
        <p className="rounded-xl border border-warn/25 bg-warn/10 px-3 py-2 text-xs text-warn">
          {t('list.unreadable', { count: unreadable })}
        </p>
      )}
      {truncated && (
        <p className="rounded-xl border border-border bg-surface px-3 py-2 text-xs text-muted">
          {t('list.truncated')}
        </p>
      )}

      <div className="flex min-h-0 flex-1 gap-4 overflow-hidden">
        <div
          className={`min-h-0 flex-1 overflow-y-auto md:max-w-xs md:flex-none md:border-r md:border-border md:pr-3 xl:max-w-sm ${
            selected ? 'hidden md:block' : ''
          }`}
        >
          {body()}
        </div>

        <div
          className={`min-h-0 flex-1 overflow-y-auto ${selected ? '' : 'hidden md:block'}`}
        >
          {selected?.bookId && selected.filename ? (
            <ContactCard
              // Keyed by the contact, so moving to another one starts from a
              // clean slate rather than showing the previous one's fields
              // while the new card loads.
              key={`${selected.bookId}/${selected.filename}`}
              bookId={selected.bookId}
              filename={selected.filename}
              // From the whole index rather than the filtered rows, so a card
              // opened by a search that has since changed still has one.
              preview={indexes[selected.bookId]?.contacts.find(
                (row) => row.filename === selected.filename,
              )}
              onBack={close}
              onChanged={noteChange}
            />
          ) : (
            <NothingSelected />
          )}
        </div>
      </div>

      {creating && (
        <ContactEditor
          onClose={() => setCreating(false)}
          onSaved={(saved, bookId) => {
            setCreating(false)
            noteChange()
            open(bookId, saved.filename)
          }}
          onConflict={() => setCreating(false)}
        />
      )}
    </>
  )
}
