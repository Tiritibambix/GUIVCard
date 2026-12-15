import type { ReactNode } from 'react'
import { LogOut, Users } from 'lucide-react'
import { useTranslation } from 'react-i18next'

import { useSession } from '@/state/session'
import { BookList } from './BookList'
import { LanguagePicker } from './LanguagePicker'

/** The frame around the contact list.
 *
 * A sidebar on a wide screen, nothing at all on a narrow one: the address
 * books are reached from the list's own header there, so a phone shows one
 * thing at a time.
 */
export function AppShell({
  children,
  onBooksChanged,
}: {
  children: ReactNode
  onBooksChanged: () => void
}) {
  const { t } = useTranslation()
  const username = useSession((state) => state.username)
  const signOut = useSession((state) => state.signOut)

  return (
    <div className="flex h-screen flex-col">
      <a
        href="#contact-list"
        className="sr-only focus:not-sr-only focus:absolute focus:left-3 focus:top-3 focus:z-50 focus:rounded-lg focus:bg-surface2 focus:px-3 focus:py-2 focus:text-sm"
      >
        {t('app.skipToContent')}
      </a>

      <header className="flex h-14 shrink-0 items-center justify-between border-b border-border bg-surface/90 px-4 backdrop-blur-sm">
        <span className="flex items-center gap-2 font-display text-lg text-text">
          <span className="h-2 w-2 rounded-full bg-accent" />
          {t('app.name')}
        </span>
        <div className="flex items-center gap-2">
          <LanguagePicker />
          <span className="hidden rounded-full border border-border bg-surface2 px-2.5 py-1 text-xs text-muted sm:inline">
            {username}
          </span>
          <button
            type="button"
            onClick={() => void signOut()}
            className="touch-target rounded-lg px-2 py-1.5 text-xs text-muted hover:bg-surface2 hover:text-text"
          >
            <LogOut aria-hidden="true" className="h-4 w-4 sm:mr-1.5" />
            <span className="sr-only sm:not-sr-only">{t('nav.signOut')}</span>
          </button>
        </div>
      </header>

      <div className="flex min-h-0 flex-1">
        <aside className="hidden w-60 shrink-0 overflow-y-auto border-r border-border md:block">
          <div className="flex items-center gap-2 px-4 py-3 text-sm font-medium text-text">
            <Users aria-hidden="true" className="h-4 w-4 text-accent" />
            {t('nav.contacts')}
          </div>
          <BookList onChanged={onBooksChanged} />
        </aside>

        <main
          id="main"
          className="flex min-h-0 min-w-0 flex-1 flex-col gap-3 p-3 md:p-4"
        >
          {children}
        </main>
      </div>
    </div>
  )
}
