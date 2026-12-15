import { useState } from 'react'
import { X } from 'lucide-react'
import { useTranslation } from 'react-i18next'

/** Editing a contact's labels.
 *
 * Labels are the vCard CATEGORIES property, which every CardDAV client
 * understands and which Nextcloud uses as its only notion of a group. They
 * are deliberately not the same thing as a group card, and the interface
 * keeps them apart because the servers do.
 *
 * Enter and comma both commit, because people type both.
 */
export function LabelChips({
  values,
  suggestions = [],
  onChange,
}: {
  values: string[]
  suggestions?: string[]
  onChange: (values: string[]) => void
}) {
  const { t } = useTranslation()
  const [draft, setDraft] = useState('')

  function commit(text: string) {
    const label = text.trim().replace(/,+$/, '').trim()
    setDraft('')
    if (!label) return
    if (values.some((value) => value.toLowerCase() === label.toLowerCase())) return
    onChange([...values, label])
  }

  const unused = suggestions.filter(
    (label) => !values.some((value) => value.toLowerCase() === label.toLowerCase()),
  )

  return (
    <div className="mt-3">
      <h3 className="text-[0.7rem] font-medium uppercase tracking-wider text-muted">
        {t('labels.title')}
      </h3>

      <div className="mt-1.5 flex flex-wrap items-center gap-1.5 rounded-xl border border-border2 bg-bg p-2">
        {values.map((label) => (
          <span
            key={label}
            className="flex items-center gap-1 rounded-full border border-border bg-surface2 py-0.5 pl-2.5 pr-1 text-xs text-text"
          >
            {label}
            <button
              type="button"
              onClick={() => onChange(values.filter((value) => value !== label))}
              aria-label={t('labels.remove', { name: label })}
              className="rounded-full p-0.5 text-muted2 hover:text-danger"
            >
              <X className="h-3 w-3" />
            </button>
          </span>
        ))}
        <input
          value={draft}
          onChange={(event) => {
            const text = event.target.value
            if (text.endsWith(',')) commit(text)
            else setDraft(text)
          }}
          onKeyDown={(event) => {
            if (event.key === 'Enter') {
              // Enter here means "that is one label", not "save the form".
              event.preventDefault()
              commit(draft)
            } else if (event.key === 'Backspace' && !draft && values.length) {
              onChange(values.slice(0, -1))
            }
          }}
          onBlur={() => commit(draft)}
          placeholder={values.length === 0 ? t('labels.placeholder') : ''}
          aria-label={t('labels.add')}
          className="min-w-[8rem] flex-1 bg-transparent py-1 text-sm text-text outline-hidden placeholder:text-muted2"
        />
      </div>

      {unused.length > 0 && (
        <div className="mt-1.5 flex flex-wrap gap-1.5">
          {unused.slice(0, 8).map((label) => (
            <button
              key={label}
              type="button"
              onClick={() => commit(label)}
              className="rounded-full border border-dashed border-border2 px-2.5 py-0.5 text-xs text-muted2 hover:border-solid hover:text-text"
            >
              {label}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}
