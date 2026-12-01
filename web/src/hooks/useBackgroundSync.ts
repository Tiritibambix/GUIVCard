import { useEffect, useRef } from 'react'

import { api } from '@/api/client'

/** Notice a change made somewhere else, cheaply.
 *
 * One PROPFIND over the address book home returns every book's ctag, so
 * learning that nothing has changed costs a single request however many
 * thousand cards the account holds. Only the books whose ctag moved are then
 * refetched.
 *
 * It stops while the tab is hidden: polling a page nobody is looking at is
 * load on someone's server for nothing, and the first poll on return catches
 * up anyway.
 */
const EVERY_MS = 30_000

export function useBackgroundSync(onStale: (bookIds: string[]) => void): void {
  // Kept in a ref so changing the callback does not restart the timer.
  const callback = useRef(onStale)
  callback.current = onStale

  useEffect(() => {
    let stopped = false
    let timer: ReturnType<typeof setTimeout> | null = null

    async function poll() {
      if (stopped || document.hidden) return
      try {
        const state = await api.sync()
        // null means the server reports no ctag at all, so there is no way to
        // tell: refetching is the only honest answer.
        const stale = state.books
          .filter((book) => book.changed !== false)
          .map((book) => book.book_id)
        if (stale.length > 0 && !stopped) callback.current(stale)
      } catch {
        // A failed poll is not worth reporting: the next one is 30 seconds
        // away, and anything the person actually does will say so properly.
      }
    }

    function schedule() {
      timer = setTimeout(async () => {
        await poll()
        if (!stopped) schedule()
      }, EVERY_MS)
    }

    function onVisible() {
      if (!document.hidden) void poll()
    }

    document.addEventListener('visibilitychange', onVisible)
    schedule()

    return () => {
      stopped = true
      if (timer) clearTimeout(timer)
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [])
}
