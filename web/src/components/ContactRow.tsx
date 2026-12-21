import { Star } from 'lucide-react'
import { useTranslation } from 'react-i18next'

import type { ContactRow as Row } from '@/api/types'
import { Avatar } from './Avatar'

/** One line of the contact list.
 *
 * A scannable line: who they are, where they work, one way to reach them. The
 * rest of the card lives in the detail pane, which costs no request to open
 * because the row already carries what the list needs.
 */
export function ContactRow({
  row,
  selected,
  colour,
  canWrite,
  onSelect,
  onPrefetch,
  onToggleFavourite,
}: {
  row: Row
  selected: boolean
  colour: string | null
  canWrite: boolean
  onSelect: () => void
  /** Warm the detail cache before the click: pointer-enter, focus and
   *  pointer-down each fire it so the card is often ready at mount. */
  onPrefetch: () => void
  onToggleFavourite: () => void
}) {
  const { t } = useTranslation()
  const reach = row.primary_email || row.primary_phone
  const extraWays = row.email_count + row.phone_count - (reach ? 1 : 0)

  return (
    <div
      className={`flex w-full items-center gap-3 rounded-xl border px-3 py-2.5 transition-colors ${
        selected
          ? 'border-accent/30 bg-accent/10'
          : 'border-transparent hover:bg-surface'
      }`}
    >
      <button
        type="button"
        onClick={onSelect}
        onPointerEnter={onPrefetch}
        onPointerDown={onPrefetch}
        onFocus={onPrefetch}
        aria-current={selected ? 'true' : undefined}
        className="flex min-w-0 flex-1 items-center gap-3 text-left max-md:min-h-11"
      >
        <Avatar
          name={row.display_name}
          initials={row.initials}
          photoUrl={row.photo_url}
        />
        <span className="min-w-0 flex-1">
          <span className="flex items-baseline gap-2">
            <span className="truncate text-sm font-medium text-text">
              {row.display_name}
            </span>
            {row.org && (
              <span className="truncate text-xs text-muted">{row.org}</span>
            )}
          </span>
          <span className="mt-0.5 flex items-center gap-2">
            {reach && (
              <span className="truncate text-xs text-muted">{reach}</span>
            )}
            {extraWays > 0 && (
              <span className="shrink-0 rounded-full border border-border bg-surface2 px-1.5 text-[0.65rem] text-muted2">
                +{extraWays}
              </span>
            )}
          </span>
        </span>
      </button>

      <button
        type="button"
        onClick={onToggleFavourite}
        disabled={!canWrite}
        aria-pressed={row.favourite}
        aria-label={t(row.favourite ? 'card.unstar' : 'card.star')}
        title={t(row.favourite ? 'card.unstar' : 'card.star')}
        // An empty star stays visible, faintly: a touch screen has no hover
        // to reveal it, and a control nobody can see is not there.
        className={`touch-target shrink-0 rounded-md px-1 disabled:cursor-not-allowed ${
          row.favourite ? 'text-warn' : 'text-muted2/40 hover:text-muted'
        } ${!canWrite && !row.favourite ? 'invisible' : ''}`}
      >
        <Star className={`h-4 w-4 ${row.favourite ? 'fill-current' : ''}`} />
      </button>

      {colour && (
        <span
          aria-hidden="true"
          title={row.book_id}
          className="h-6 w-1 shrink-0 rounded-full"
          style={{ backgroundColor: colour }}
        />
      )}
    </div>
  )
}
