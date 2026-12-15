import { useState } from 'react'
import { Lock, Settings2, Star } from 'lucide-react'
import { useTranslation } from 'react-i18next'

import type { Book } from '@/api/types'
import { useBooks } from '@/state/books'
import { useContacts } from '@/state/contacts'
import { BookManager } from './BookManager'

/** The address books, with a colour that doubles as the visibility control.
 *
 * Counts are shown only once a book has actually been read. The API reports
 * null until then, and drawing that as "0" is how an interface tells someone
 * their address book is empty while it is still loading.
 */
export function BookList({ onChanged }: { onChanged: () => void }) {
  const [managing, setManaging] = useState(false)
  const { t } = useTranslation()
  const books = useBooks((state) => state.books)
  const hidden = useBooks((state) => state.hidden)
  const defaultBookId = useBooks((state) => state.defaultBookId)
  const toggleVisibility = useBooks((state) => state.toggleVisibility)
  const setDefault = useBooks((state) => state.setDefault)
  const colourOf = useBooks((state) => state.colourOf)
  const indexes = useContacts((state) => state.indexes)

  if (books.length === 0) return null

  return (
    <nav aria-label={t('books.heading')} className="px-3 py-2">
      <div className="mb-1 flex items-center justify-between px-1">
        <h2 className="text-[0.65rem] font-semibold uppercase tracking-wider text-muted2">
          {t('books.heading')}
        </h2>
        <button
          type="button"
          onClick={() => setManaging((shown) => !shown)}
          aria-expanded={managing}
          aria-label={t('nav.manageAddressBooks')}
          title={t('nav.manageAddressBooks')}
          className="touch-target rounded-sm p-0.5 text-muted2 hover:text-text"
        >
          <Settings2 className="h-3.5 w-3.5" />
        </button>
      </div>
      <ul className="space-y-0.5">
        {books.map((book) => (
          <BookRow
            key={book.book_id}
            book={book}
            colour={colourOf(book)}
            visible={!hidden.includes(book.book_id)}
            isDefault={book.book_id === defaultBookId}
            count={indexes[book.book_id]?.count ?? null}
            onToggle={() => toggleVisibility(book.book_id)}
            onSetDefault={() => setDefault(book.book_id)}
          />
        ))}
      </ul>

      {managing && <BookManager onChanged={onChanged} />}
    </nav>
  )
}

function BookRow({
  book,
  colour,
  visible,
  isDefault,
  count,
  onToggle,
  onSetDefault,
}: {
  book: Book
  colour: string | null
  visible: boolean
  isDefault: boolean
  count: number | null
  onToggle: () => void
  onSetDefault: () => void
}) {
  const { t } = useTranslation()
  const label = visible
    ? t('books.hide', { name: book.display_name })
    : t('books.show', { name: book.display_name })

  return (
    <li className="group flex items-center gap-2 rounded-lg px-1 py-1 hover:bg-surface2">
      <button
        type="button"
        onClick={onToggle}
        aria-pressed={visible}
        aria-label={label}
        title={label}
        className="touch-target shrink-0 rounded-sm"
      >
        <span
          className={`block h-3 w-3 rounded-xs border transition-colors ${
            visible ? 'border-transparent' : 'border-border2 bg-transparent'
          }`}
          style={visible && colour ? { backgroundColor: colour } : undefined}
        />
      </button>

      <button
        type="button"
        onClick={onToggle}
        className={`min-w-0 flex-1 truncate text-left text-xs ${
          visible ? 'text-text' : 'text-muted2'
        }`}
      >
        {book.display_name}
      </button>

      {book.read_only === true && (
        <span title={t('books.readOnlyHint')} aria-label={t('books.readOnly')}>
          <Lock className="h-3 w-3 shrink-0 text-muted2" />
        </span>
      )}

      {count !== null && (
        <span className="shrink-0 text-[0.65rem] tabular-nums text-muted2">
          {count}
        </span>
      )}

      <button
        type="button"
        onClick={onSetDefault}
        aria-pressed={isDefault}
        title={t('books.all')}
        className={`touch-target shrink-0 rounded-sm ${
          isDefault ? 'text-warn' : 'text-transparent group-hover:text-muted2'
        }`}
      >
        <Star className={`h-3 w-3 ${isDefault ? 'fill-current' : ''}`} />
      </button>
    </li>
  )
}
