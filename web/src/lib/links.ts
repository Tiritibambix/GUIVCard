/** Turning a value from a card into a link, or deliberately not.
 *
 * A contact card is data from somewhere else: another client wrote it, it
 * synced through a server, and nothing about it is trustworthy. A URL field
 * can hold `javascript:` as easily as `https:`, so the rule is an allowlist of
 * three schemes and nothing more. Anything else is shown as plain text, which
 * loses nothing: the value is still visible and still copyable.
 */

const SAFE_SCHEME = /^(https?):/i
const HAS_SCHEME = /^[a-z][a-z0-9+.-]*:/i

/** A link for a URL on a card, or null to render it as text. */
export function webHref(value: string): string | null {
  const text = value.trim()
  if (!text) return null
  if (SAFE_SCHEME.test(text)) return text
  // A bare host is what people type, so it gets https rather than nothing.
  if (!HAS_SCHEME.test(text)) return `https://${text}`
  // mailto:, tel:, javascript:, data: and everything else: shown, not linked.
  return null
}

export function mailtoHref(value: string): string | null {
  const text = value.trim()
  // No newline, so a crafted value cannot smuggle extra headers into a draft.
  if (!text || /[\s<>]/.test(text) || !text.includes('@')) return null
  return `mailto:${encodeURIComponent(text)}`
}

export function telHref(value: string): string | null {
  // Keep only what a dialler understands, so punctuation a card carries for
  // readability does not end up in the number.
  const digits = value.replace(/[^+0-9]/g, '')
  if (!digits || digits === '+') return null
  return `tel:${digits}`
}

/** The parts of an address that are worth a line, in reading order. */
export function addressLines(address: {
  box: string
  extended: string
  street: string
  city: string
  region: string
  postal: string
  country: string
}): string[] {
  const lines = [address.box, address.extended, address.street]
    .map((part) => part.trim())
    .filter(Boolean)
  const locality = [address.postal, address.city].map((p) => p.trim()).filter(Boolean)
  if (locality.length) lines.push(locality.join(' '))
  if (address.region.trim()) lines.push(address.region.trim())
  if (address.country.trim()) lines.push(address.country.trim())
  return lines
}
