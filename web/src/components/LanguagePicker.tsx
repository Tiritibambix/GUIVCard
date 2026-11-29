import { Languages } from 'lucide-react'
import { useTranslation } from 'react-i18next'

import { LOCALES, setLocale, type Locale } from '@/i18n'

/** Choosing the language.
 *
 * A plain select: a locale is picked once and then forgotten about, which is
 * not worth a custom menu that has to be made keyboard-accessible from
 * scratch.
 */
export function LanguagePicker() {
  const { t, i18n } = useTranslation()
  const current = (i18n.resolvedLanguage ?? 'en') as Locale

  return (
    <label className="flex items-center gap-1.5 text-muted">
      <Languages aria-hidden="true" className="h-4 w-4" />
      <span className="sr-only">{t('nav.language')}</span>
      <select
        value={current}
        onChange={(event) => setLocale(event.target.value as Locale)}
        className="rounded-lg border border-border bg-surface px-2 py-1 text-xs text-muted focus:border-accent"
      >
        {Object.entries(LOCALES).map(([code, name]) => (
          <option key={code} value={code} className="bg-surface2 text-text">
            {name}
          </option>
        ))}
      </select>
    </label>
  )
}
