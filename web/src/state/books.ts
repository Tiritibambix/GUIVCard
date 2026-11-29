import { create } from 'zustand'

import { api } from '@/api/client'
import type { Book } from '@/api/types'

/** Which books are shown, and which one a new contact goes into.
 *
 * These are per-viewer preferences, not server state, so they live in
 * localStorage. That works because a book's id is derived from its path
 * rather than minted at random: it is the same id after a restart, and the
 * same id in another tab.
 *
 * There is deliberately no server-side "default address book": CardDAV has no
 * property for it, and writing a private one onto the collection would
 * pollute it for every other client that reads it.
 */
const HIDDEN_KEY = 'guivcard.hiddenBooks'
const DEFAULT_KEY = 'guivcard.defaultBook'
const COLOUR_KEY = 'guivcard.bookColours'

function read<T>(key: string, fallback: T): T {
  try {
    const raw = window.localStorage.getItem(key)
    return raw === null ? fallback : (JSON.parse(raw) as T)
  } catch {
    // A private window, blocked site data, or something else wrote nonsense
    // here. The interface works without the preference.
    return fallback
  }
}

function write(key: string, value: unknown): void {
  try {
    window.localStorage.setItem(key, JSON.stringify(value))
  } catch {
    // Remembering is a convenience, never a requirement.
  }
}

interface BooksState {
  books: Book[]
  loaded: boolean
  hidden: string[]
  defaultBookId: string | null
  /** A colour this viewer picked, for a server that will not store one. */
  localColours: Record<string, string>
  setBooks: (books: Book[]) => void
  load: () => Promise<void>
  refresh: () => Promise<void>
  toggleVisibility: (bookId: string) => void
  setDefault: (bookId: string) => void
  setLocalColour: (bookId: string, colour: string) => void
  visible: () => Book[]
  colourOf: (book: Book) => string | null
  writableBooks: () => Book[]
}

/** Eight colours, assigned in order to books the server has no colour for. */
const PALETTE = [
  '#6c9fff', '#6bcb77', '#ffc144', '#ff6b6b',
  '#b06cff', '#2ec5c5', '#ff8fb1', '#8da2fb',
]

export const useBooks = create<BooksState>((set, get) => ({
  books: [],
  loaded: false,
  hidden: read<string[]>(HIDDEN_KEY, []),
  defaultBookId: read<string | null>(DEFAULT_KEY, null),
  localColours: read<Record<string, string>>(COLOUR_KEY, {}),

  setBooks(books) {
    set({ books, loaded: true })
  },

  async load() {
    const answer = await api.books()
    set({ books: answer.books, loaded: true })
  },

  async refresh() {
    const answer = await api.refreshBooks()
    set({ books: answer.books, loaded: true })
  },

  toggleVisibility(bookId) {
    const hidden = get().hidden.includes(bookId)
      ? get().hidden.filter((id) => id !== bookId)
      : [...get().hidden, bookId]
    write(HIDDEN_KEY, hidden)
    set({ hidden })
  },

  setDefault(bookId) {
    write(DEFAULT_KEY, bookId)
    set({ defaultBookId: bookId })
    // A default nobody can see would be a trap for the next new contact.
    if (get().hidden.includes(bookId)) get().toggleVisibility(bookId)
  },

  setLocalColour(bookId, colour) {
    const localColours = { ...get().localColours, [bookId]: colour }
    write(COLOUR_KEY, localColours)
    set({ localColours })
  },

  visible() {
    const { books, hidden } = get()
    return books.filter((book) => !hidden.includes(book.book_id))
  },

  colourOf(book) {
    if (book.color) return book.color
    const local = get().localColours[book.book_id]
    if (local) return local
    const position = get().books.findIndex((item) => item.book_id === book.book_id)
    return position < 0 ? null : PALETTE[position % PALETTE.length]
  },

  writableBooks() {
    // read_only === null means the server did not say. Those stay offered:
    // hiding the controls on a guess is worse than reporting a refusal.
    return get().books.filter((book) => book.read_only !== true)
  },
}))
