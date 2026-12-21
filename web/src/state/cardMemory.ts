import { api } from '@/api/client'
import type { Contact } from '@/api/types'

/** The cards opened in this tab, kept so going back to one is instant.
 *
 * Keyed by book and file, and only ever handed back for the ETag the list
 * currently shows. A card changed anywhere — here or on a phone — has a new
 * ETag in the next list, so the remembered copy simply stops matching and
 * the card is fetched again. Nothing has to be invalidated by hand, and no
 * stale card can be shown as current.
 *
 * Bounded, because a long session of browsing should not keep every card it
 * ever opened. A Map keeps insertion order, so the oldest is the first key.
 */
const LIMIT = 200
const cards = new Map<string, Contact>()

/** Fetches started by `prefetch` and not yet answered. A second prefetch for
 *  the same card joins the first rather than starting another request. */
const inFlight = new Map<string, Promise<void>>()

const keyOf = (bookId: string, filename: string) => `${bookId}/${filename}`

export function recall(
  bookId: string,
  filename: string,
  etag: string | undefined,
): Contact | null {
  if (!etag) return null
  const found = cards.get(keyOf(bookId, filename))
  return found && found.etag === etag ? found : null
}

export function remember(contact: Contact): void {
  const key = keyOf(contact.book_id, contact.filename)
  cards.delete(key) // re-inserted last, as the most recently used
  cards.set(key, contact)
  if (cards.size > LIMIT) {
    const oldest = cards.keys().next().value
    if (oldest !== undefined) cards.delete(oldest)
  }
}

export function forget(bookId: string, filename: string): void {
  cards.delete(keyOf(bookId, filename))
}

/** Warm the cache for a contact the person is about to open.
 *
 * Called on hover, focus and pointer down, so the card is often already here
 * by the time it mounts and no placeholder is ever seen. A hit that already
 * matches the list's ETag does nothing; a prefetch already in flight is
 * joined rather than restarted; a failure is swallowed, since the card will
 * run the same request itself when it mounts and report any real error then.
 */
export function prefetch(
  bookId: string,
  filename: string,
  listedEtag: string | undefined,
): void {
  if (recall(bookId, filename, listedEtag)) return
  const key = keyOf(bookId, filename)
  if (inFlight.has(key)) return
  const task = api
    .contact(bookId, filename)
    .then((loaded) => {
      remember(loaded)
    })
    .catch(() => {
      // Best effort: the real fetch at mount surfaces the failure.
    })
    .finally(() => {
      inFlight.delete(key)
    })
  inFlight.set(key, task)
}
