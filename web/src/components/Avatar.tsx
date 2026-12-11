import { useState } from 'react'

import { colourFor } from '@/lib/palette'

/** A contact's photo, or its initials on a colour derived from its name.
 *
 * Only a photo served by our own API is loaded. A vCard may hold
 * PHOTO;VALUE=uri pointing anywhere, and fetching it would tell that host who
 * is looking at which contact and when, so a remote photo is never a request
 * this interface makes.
 *
 * The colour comes from the shared data palette, which has no green in it:
 * emerald belongs to the interface, and an emerald avatar would look selected.
 */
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
  const [sharp, setSharp] = useState(false)

  if (photoUrl && !failed) {
    const small = `${photoUrl}${photoUrl.includes('?') ? '&' : '?'}size=thumb`
    const ring = 'rounded-full border-2 border-border2 object-cover'

    if (thumbnail) {
      return (
        <img
          src={small}
          alt=""
          // Lazily, so a long list does not fetch a hundred photos at once.
          loading="lazy"
          decoding="async"
          referrerPolicy="no-referrer"
          onError={() => setFailed(true)}
          className={`${SIZES[size]} shrink-0 ${ring}`}
        />
      )
    }

    // The large one, on the card. The list has already fetched the small
    // version of this exact URL, and it is cached for good, so it is on
    // screen the moment the card opens; the full photo takes its place once
    // it has arrived, rather than leaving a gap where the face goes.
    return (
      <span className={`${SIZES[size]} relative block shrink-0`}>
        <img
          src={small}
          alt=""
          decoding="async"
          referrerPolicy="no-referrer"
          className={`absolute inset-0 h-full w-full ${ring}`}
        />
        <img
          src={photoUrl}
          alt=""
          decoding="async"
          referrerPolicy="no-referrer"
          onLoad={() => setSharp(true)}
          onError={() => setFailed(true)}
          className={`absolute inset-0 h-full w-full ${ring} transition-opacity duration-150 ${
            sharp ? 'opacity-100' : 'opacity-0'
          }`}
        />
      </span>
    )
  }

  return (
    <div
      aria-hidden="true"
      style={{ backgroundColor: colourFor(name) }}
      className={`${SIZES[size]} flex shrink-0 items-center justify-center rounded-full border-2 border-border2 font-display text-white`}
    >
      {initials || '?'}
    </div>
  )
}
