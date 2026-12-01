import { useState } from 'react'
import { useTranslation } from 'react-i18next'

import { useBooks } from '@/state/books'
import { useSession } from '@/state/session'
import { LanguagePicker } from './LanguagePicker'

/** The sign-in screen.
 *
 * The credentials go to our own API and are checked against the CardDAV
 * server itself; GUIVCard has no user accounts. They are never held here:
 * the form state is dropped the moment the request returns.
 */
export function SignIn() {
  const { t } = useTranslation()
  const signIn = useSession((state) => state.signIn)
  const busy = useSession((state) => state.busy)
  const error = useSession((state) => state.error)
  const setBooks = useBooks((state) => state.setBooks)

  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')

  async function submit(event: React.FormEvent) {
    event.preventDefault()
    const books = await signIn(username.trim(), password)
    setPassword('')
    if (books) setBooks(books)
  }

  const message = error ? t(`error.${error.code}`, { defaultValue: '' }) : ''

  return (
    <main className="flex min-h-screen items-center justify-center p-4">
      <div className="w-full max-w-sm">
        <div className="mb-6 flex items-center justify-between">
          <h1 className="flex items-center gap-2 font-display text-2xl text-text">
            <span className="h-2 w-2 rounded-full bg-accent" />
            {t('app.name')}
          </h1>
          <LanguagePicker />
        </div>

        <form
          onSubmit={submit}
          className="rounded-2xl border border-border2 bg-surface p-6"
        >
          <h2 className="font-display text-lg text-text">{t('signIn.title')}</h2>
          <p className="mt-1 text-xs leading-relaxed text-muted">
            {t('signIn.subtitle')}
          </p>

          <label className="mt-5 block">
            <span className="text-[0.7rem] font-medium uppercase tracking-wider text-muted">
              {t('signIn.username')}
            </span>
            <input
              value={username}
              onChange={(event) => setUsername(event.target.value)}
              autoComplete="username"
              autoFocus
              required
              className="mt-1.5 w-full rounded-xl border border-border2 bg-bg px-3 py-2.5 text-sm text-text focus:border-accent"
            />
          </label>

          <label className="mt-4 block">
            <span className="text-[0.7rem] font-medium uppercase tracking-wider text-muted">
              {t('signIn.password')}
            </span>
            <input
              type="password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              autoComplete="current-password"
              required
              className="mt-1.5 w-full rounded-xl border border-border2 bg-bg px-3 py-2.5 text-sm text-text focus:border-accent"
            />
          </label>

          {message && (
            // Reserved height, so its arrival does not move the button out
            // from under a finger already on its way to it.
            <p role="alert" className="mt-4 min-h-[2.5rem] text-sm text-danger">
              {message}
            </p>
          )}

          <button
            type="submit"
            disabled={busy}
            className="mt-5 w-full rounded-xl bg-accent-strong py-2.5 text-sm font-medium text-white disabled:opacity-60"
          >
            {busy ? t('signIn.working') : t('signIn.submit')}
          </button>
        </form>
      </div>
    </main>
  )
}
