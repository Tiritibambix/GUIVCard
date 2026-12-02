/** Colours that stand for data, and never for the interface.
 *
 * The accent is emerald, and it means one thing: this is the interface
 * speaking. A selected row, a focus ring, the primary action, the icon beside
 * a field. If a contact's avatar could also be emerald, then that contact
 * would look selected, or important, for no reason other than the first
 * letter of their name — and the one real use of the colour would stop
 * reading as a signal. So there is no green here.
 *
 * Two more rules decided the rest of the list, and between them they are why
 * it is six colours and not the eight it started as:
 *
 * Each one carries white initials at 4.5:1 or better. That rules out every
 * yellow, and the lighter half of every other hue: a bright amber avatar
 * looks cheerful and cannot be read. Where a hue was too light, it is here at
 * a darker weight rather than dropped.
 *
 * Neighbours in the list are far apart in hue, because the first two entries
 * are what the first two address books get, and a book's colour is read as a
 * four-pixel bar at the end of a row. Indigo beside violet would be two books
 * nobody could tell apart; indigo beside orange is two books anybody can.
 */
export const DATA_COLOURS = [
  '#4f46e5', // indigo
  '#c2410c', // burnt orange
  '#c026d3', // magenta
  '#0369a1', // deep blue
  '#e11d48', // crimson
  '#7c3aed', // violet
] as const

/** Pick one, stably, from a name.
 *
 * The same person keeps the same colour between sessions and between devices,
 * which is the only thing that makes the colour worth anything: it becomes
 * part of how they are recognised in a list. Two people sharing one is no
 * loss — the colour was never the identifier, the name beside it is.
 *
 * FNV-1a, 32-bit, which is a published algorithm in the public domain. Any
 * spreading hash would do; naming a standard one is how this stays plainly
 * ours rather than resembling whatever the nearest contacts application
 * happens to do. Math.imul keeps the multiply at 32 bits, and the unsigned
 * shift is what makes the index non-negative.
 */
const FNV_OFFSET = 0x811c9dc5
const FNV_PRIME = 0x01000193

export function colourFor(seed: string): string {
  let hash = FNV_OFFSET
  for (let index = 0; index < seed.length; index += 1) {
    hash ^= seed.charCodeAt(index)
    hash = Math.imul(hash, FNV_PRIME)
  }
  return DATA_COLOURS[(hash >>> 0) % DATA_COLOURS.length]
}
