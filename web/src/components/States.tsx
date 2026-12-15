import type { ReactNode } from 'react'
import { AlertTriangle, Search, Star, Users } from 'lucide-react'
import { useTranslation } from 'react-i18next'

import { ApiError } from '@/api/client'

/** The states a list can be in other than "here are the contacts".
 *
 * There are four, and telling them apart is the point: a book that is still
 * loading must never look like a book that is empty, and a search with no
 * results must never look like an address book with no contacts.
 */

function Centred({ children }: { children: ReactNode }) {
  return (
    <div className="flex flex-1 flex-col items-center justify-center px-6 py-16 text-center">
      {children}
    </div>
  )
}

function Message({
  icon,
  title,
  hint,
}: {
  icon: ReactNode
  title: string
  hint?: string
}) {
  return (
    <Centred>
      <span className="mb-3 text-muted2">{icon}</span>
      <h3 className="font-medium text-text">{title}</h3>
      {hint && <p className="mt-1 text-sm text-muted">{hint}</p>}
    </Centred>
  )
}

/** The loading state. Rows rather than a spinner, so the layout does not jump
 *  when the real list arrives. */
export function ListSkeleton({ rows = 8 }: { rows?: number }) {
  return (
    <div className="space-y-1 py-1" aria-busy="true" aria-live="polite">
      {Array.from({ length: rows }, (_, index) => (
        <div key={index} className="flex items-center gap-3 px-3 py-2.5">
          <div className="skeleton h-10 w-10 shrink-0 rounded-full" />
          <div className="min-w-0 flex-1 space-y-2">
            <div
              className="skeleton h-3 rounded-sm"
              style={{ width: `${55 + ((index * 7) % 30)}%` }}
            />
            <div
              className="skeleton h-2.5 rounded-sm"
              style={{ width: `${30 + ((index * 11) % 25)}%` }}
            />
          </div>
        </div>
      ))}
    </div>
  )
}

export function NoContacts() {
  const { t } = useTranslation()
  return (
    <Message
      icon={<Users className="h-10 w-10" />}
      title={t('empty.noContacts')}
      hint={t('empty.noContactsHint')}
    />
  )
}

export function NoResults({ query }: { query: string }) {
  const { t } = useTranslation()
  return (
    <Message
      icon={<Search className="h-10 w-10" />}
      title={t('empty.noResults', { query })}
      hint={t('empty.noResultsHint')}
    />
  )
}

export function NoFavourites() {
  const { t } = useTranslation()
  return (
    <Message
      icon={<Star className="h-10 w-10" />}
      title={t('empty.noFavourites')}
      hint={t('empty.noFavouritesHint')}
    />
  )
}

export function NothingSelected() {
  const { t } = useTranslation()
  return (
    <Message
      icon={<Users className="h-10 w-10" />}
      title={t('empty.pickOne')}
      hint={t('empty.pickOneHint')}
    />
  )
}

/** A failure, said in the user's language.
 *
 * The code is translated; the server's own English message is deliberately
 * not shown, because it is a diagnostic rather than something to read.
 */
export function Failure({
  error,
  onRetry,
}: {
  error: ApiError | null
  onRetry?: () => void
}) {
  const { t } = useTranslation()
  const code = error?.code ?? 'unknown'
  const known = t(`error.${code}`, { defaultValue: '' })

  return (
    <Centred>
      <AlertTriangle className="mb-3 h-10 w-10 text-danger" />
      <h3 className="font-medium text-text">{t('error.title')}</h3>
      <p className="mt-1 max-w-sm text-sm text-muted">
        {known || t('error.unknown')}
      </p>
      {onRetry && (
        <button
          type="button"
          onClick={onRetry}
          className="mt-4 rounded-xl border border-border2 px-4 py-2 text-sm text-muted hover:bg-surface2 hover:text-text"
        >
          {t('error.retry')}
        </button>
      )}
    </Centred>
  )
}
