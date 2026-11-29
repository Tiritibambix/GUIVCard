import { useEffect, useRef, useState } from 'react'
import { Search, X } from 'lucide-react'
import { useTranslation } from 'react-i18next'

/** The search box.
 *
 * The visible value is local so typing never waits for anything; the store is
 * told 200 ms later. Without the local mirror, every keystroke would re-render
 * the whole list before the next one was accepted.
 */
export function SearchField({
  value,
  onChange,
}: {
  value: string
  onChange: (value: string) => void
}) {
  const { t } = useTranslation()
  const [draft, setDraft] = useState(value)
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null)

  // Keep in step when something else clears the query, such as Escape.
  useEffect(() => {
    setDraft(value)
  }, [value])

  useEffect(
    () => () => {
      if (timer.current) clearTimeout(timer.current)
    },
    [],
  )

  function handle(next: string) {
    setDraft(next)
    if (timer.current) clearTimeout(timer.current)
    timer.current = setTimeout(() => onChange(next), 200)
  }

  return (
    <div className="relative">
      <Search
        aria-hidden="true"
        className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted2"
      />
      <input
        type="text"
        value={draft}
        onChange={(event) => handle(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === 'Escape' && draft) {
            event.stopPropagation()
            handle('')
          }
        }}
        placeholder={t('list.search')}
        aria-label={t('list.searchLabel')}
        // Not type="search": its browser-drawn clear button is inconsistent
        // across platforms and cannot be reached from the keyboard in some.
        className="w-full rounded-xl border border-border bg-surface py-2.5 pl-9 pr-9 text-sm text-text placeholder:text-muted2 focus:border-accent"
      />
      {draft && (
        <button
          type="button"
          onClick={() => handle('')}
          aria-label={t('list.clearSearch')}
          className="absolute right-2 top-1/2 -translate-y-1/2 rounded-lg p-1.5 text-muted2 hover:bg-surface2 hover:text-text"
        >
          <X className="h-4 w-4" />
        </button>
      )}
    </div>
  )
}
