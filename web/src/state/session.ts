import { create } from 'zustand'

import { ApiError, api, setCsrfToken, setUnauthenticatedHandler } from '@/api/client'
import type { Book } from '@/api/types'

/** 'unknown' is the state before the first answer, and it matters: it is what
 *  stops the interface flashing the sign-in screen at someone who is in fact
 *  still signed in. */
type Status = 'unknown' | 'signed-out' | 'signed-in'

interface SessionState {
  status: Status
  username: string
  scope: 'discover' | 'single'
  /** Set only while a sign-in attempt failed, so the form can say why. */
  error: ApiError | null
  busy: boolean
  restore: () => Promise<void>
  signIn: (username: string, password: string) => Promise<Book[] | null>
  signOut: () => Promise<void>
}

export const useSession = create<SessionState>((set) => ({
  status: 'unknown',
  username: '',
  scope: 'discover',
  error: null,
  busy: false,

  async restore() {
    try {
      const session = await api.session()
      setCsrfToken(session.csrf_token)
      set({ status: 'signed-in', username: session.username, error: null })
    } catch {
      // Any failure here means "not signed in". A server that is down shows
      // the sign-in screen, where trying again is the obvious next move.
      set({ status: 'signed-out', username: '' })
    }
  },

  async signIn(username, password) {
    set({ busy: true, error: null })
    try {
      const session = await api.signIn(username, password)
      setCsrfToken(session.csrf_token)
      set({
        status: 'signed-in',
        username: session.username,
        scope: session.scope,
        busy: false,
        error: null,
      })
      // Signing in already discovered the books, so the interface starts with
      // them instead of asking a second time.
      return session.books
    } catch (failure) {
      set({
        busy: false,
        error: failure instanceof ApiError ? failure : null,
        status: 'signed-out',
      })
      return null
    }
  },

  async signOut() {
    try {
      await api.signOut()
    } finally {
      setCsrfToken('')
      set({ status: 'signed-out', username: '', error: null })
    }
  },
}))

// The client calls this when the server says a session has ended, so no
// individual caller has to handle it.
setUnauthenticatedHandler(() => {
  setCsrfToken('')
  useSession.setState({ status: 'signed-out', username: '' })
})
