import { useState } from 'react'

/** A contact's photo, or its initials on a colour derived from its name.
 *
 * Only a photo served by our own API is loaded. A vCard may hold
 * PHOTO;VALUE=uri pointing anywhere, and fetching it would tell that host who
 * is looking at which contact and when, so a remote photo is never a request
 * this interface makes.
 */
const COLOURS = [
  'bg-emerald-600', 'bg-blue-600', 'bg-violet-600', 'bg-pink-600',
  'bg-amber-600', 'bg-cyan-600', 'bg-rose-600', 'bg-indigo-600',
]

function colourFor(name: string): string {
  let hash = 0
  for (let index = 0; index < name.length; index += 1) {
    hash = name.charCodeAt(index) + ((hash << 5) - hash)
  }
  return COLOURS[Math.abs(hash) % COLOURS.length]
}

const SIZES = {
  sm: 'h-10 w-10 text-sm',
  md: 'h-16 w-16 text-xl',
  lg: 'h-20 w-20 text-2xl',
} as const

export function Avatar({
  name,
  initials,
  photoUrl,
  size = 'sm',
  thumbnail = true,
}: {
  name: string
  initials: string
  photoUrl?: string | null
  size?: keyof typeof SIZES
  thumbnail?: boolean
}) {
  // A photo that fails to load falls back to initials rather than leaving a
  // broken image where a face should be.
  const [failed, setFailed] = useState(false)

  if (photoUrl && !failed) {
    const source = thumbnail
      ? `${photoUrl}${photoUrl.includes('?') ? '&' : '?'}size=thumb`
      : photoUrl
    return (
      <img
        src={source}
        alt=""
        // Lazily, so a long list does not fetch a hundred photos at once.
        loading="lazy"
        decoding="async"
        referrerPolicy="no-referrer"
        onError={() => setFailed(true)}
        className={`${SIZES[size]} shrink-0 rounded-full border-2 border-border2 object-cover`}
      />
    )
  }

  return (
    <div
      aria-hidden="true"
      className={`${SIZES[size]} ${colourFor(name)} flex shrink-0 items-center justify-center rounded-full border-2 border-border2 font-display text-white`}
    >
      {initials || '?'}
    </div>
  )
}
