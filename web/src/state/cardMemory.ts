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
