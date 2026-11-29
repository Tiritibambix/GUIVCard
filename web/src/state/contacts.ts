import { create } from 'zustand'

import { ApiError, api } from '@/api/client'
import type { ContactIndex, ContactRow, SortOrder } from '@/api/types'

/** The contact list, assembled from the indexes of the visible books.
 *
 * Filtering happens here, on the copy the browser already has, so typing in
 * the search box costs nothing. The server-side search exists only for a book
 * too large to have been sent whole, which the index reports as `truncated`.
 */
interface ContactsState {
  indexes: Record<string, ContactIndex>
  loading: boolean
  /** True only while the first load of a book is in flight, so a refresh
   *  never replaces the list with a skeleton. */
  initialising: boolean
  error: ApiError | null
  query: string
  sort: SortOrder
  view: 'all' | 'favourites'
  selected: { bookId: string; filename: string } | null

  load: (bookIds: string[]) => Promise<void>
  setQuery: (query: string) => void
  setSort: (sort: SortOrder) => void
  setView: (view: 'all' | 'favourites') => void
  select: (bookId: string, filename: string) => void
  clearSelection: () => void

  rows: (bookIds: string[]) => ContactRow[]
  total: (bookIds: string[]) => number
  unreadable: (bookIds: string[]) => number
  truncated: (bookIds: string[]) => boolean
}

function compare(order: SortOrder) {
  const collator = new Intl.Collator(undefined, { sensitivity: 'base', numeric: true })
  return (left: ContactRow, right: ContactRow) => {
    if (order === 'org') {
      const byOrg = collator.compare(left.org || '￿', right.org || '￿')
      if (byOrg !== 0) return byOrg
    }
    if (order === 'given') {
      const byGiven = collator.compare(
        left.given_name || left.display_name,
        right.given_name || right.display_name,
      )
      if (byGiven !== 0) return byGiven
    }
    // sort_key is composed by the server: family, then given, then display,
    // with accents folded, so Elodie files where a reader expects it.
    return collator.compare(left.sort_key, right.sort_key)
  }
}

export const useContacts = create<ContactsState>((set, get) => ({
  indexes: {},
  loading: false,
  initialising: false,
  error: null,
  query: '',
  sort: 'family',
  view: 'all',
  selected: null,

  async load(bookIds) {
    if (bookIds.length === 0) {
      set({ indexes: {}, loading: false, initialising: false })
      return
    }
    const known = get().indexes
    const firstTime = bookIds.some((id) => !(id in known))
    set({ loading: true, initialising: firstTime, error: null })
    try {
      const sort = get().sort
      const loaded = await Promise.all(
        bookIds.map((bookId) => api.contacts(bookId, { sort })),
      )
      const indexes: Record<string, ContactIndex> = {}
      loaded.forEach((index, position) => {
        indexes[bookIds[position]] = index
      })
      set({ indexes, loading: false, initialising: false })
    } catch (failure) {
      set({
        loading: false,
        initialising: false,
        error: failure instanceof ApiError ? failure : null,
      })
    }
  },

  setQuery(query) {
    set({ query })
  },

  setSort(sort) {
    set({ sort })
  },

  setView(view) {
    set({ view })
  },

  select(bookId, filename) {
    set({ selected: { bookId, filename } })
  },

  clearSelection() {
    set({ selected: null })
  },

  rows(bookIds) {
    const { indexes, query, view, sort } = get()
    const needle = query.trim().toLowerCase()
    const rows: ContactRow[] = []
    for (const bookId of bookIds) {
      const index = indexes[bookId]
      if (!index) continue
      for (const row of index.contacts) {
        if (view === 'favourites' && !row.favourite) continue
        if (needle && !row.search.includes(needle)) continue
        rows.push(row)
      }
    }
    return rows.sort(compare(sort))
  },

  total(bookIds) {
    const { indexes } = get()
    return bookIds.reduce((sum, id) => sum + (indexes[id]?.count ?? 0), 0)
  },

  unreadable(bookIds) {
    const { indexes } = get()
    return bookIds.reduce((sum, id) => sum + (indexes[id]?.unreadable_count ?? 0), 0)
  },

  truncated(bookIds) {
    const { indexes } = get()
    return bookIds.some((id) => indexes[id]?.truncated === true)
  },
}))
