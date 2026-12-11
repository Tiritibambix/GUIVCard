import { useEffect, useRef } from 'react'

import { api } from '@/api/client'
import type { SyncState } from '@/api/types'

/** Notice a change made somewhere else, cheaply.
 *
 * One PROPFIND over the address book home returns every book's ctag, so
 * learning that nothing has changed costs a single request however many
 * thousand cards the account holds. Only the books whose ctag moved are then
 * refetched — and which ones moved is for the caller to say, by comparing
 * with the version of each list it is showing. The server cannot know that.
 *
 * It stops while the tab is hidden: polling a page nobody is looking at is
 * load on someone's server for nothing, and the first poll on return catches
 * up anyway.
 */
const EVERY_MS = 30_000

export function useBackgroundSync(
  onPoll: (books: SyncState['books']) => void,
): void {
  // Kept in a ref so changing the callback does not restart the timer.
  const callback = useRef(onPoll)
  callback.current = onPoll

  useEffect(() => {
    let stopped = false
    let timer: ReturnType<typeof setTimeout> | null = null

    async function poll() {
      if (stopped || document.hidden) return
      try {
        const state = await api.sync()
        if (!stopped) callback.current(state.books)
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
