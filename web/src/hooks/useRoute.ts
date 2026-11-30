import { useCallback, useEffect, useState } from 'react'

/** The whole router.
 *
 * There are two shapes of URL, so this is a dozen lines of History API rather
 * than a routing library. What it buys is worth having: a contact has its own
 * address, so it can be reloaded, bookmarked and sent to a colleague. The
 * interface this one is modelled on keeps the selection in a variable, and
 * reloading its page loses it.
 *
 * The Flask side serves the same document for any client path, so a reload on
 * a contact's URL reaches the interface rather than a 404.
 */
export interface Route {
  bookId: string | null
  filename: string | null
}

function parse(pathname: string): Route {
  const match = /^\/books\/([^/]+)\/contacts\/([^/]+)\/?$/.exec(pathname)
  if (!match) return { bookId: null, filename: null }
  try {
    return {
      bookId: decodeURIComponent(match[1]),
      filename: decodeURIComponent(match[2]),
    }
  } catch {
    // A malformed escape in the address bar is not worth a crash.
    return { bookId: null, filename: null }
  }
}

export function contactPath(bookId: string, filename: string): string {
  return `/books/${encodeURIComponent(bookId)}/contacts/${encodeURIComponent(filename)}`
}

export function useRoute(): {
  route: Route
  open: (bookId: string, filename: string) => void
  close: () => void
} {
  const [route, setRoute] = useState<Route>(() => parse(window.location.pathname))

  // Back and forward have to work, or the browser's own controls lie.
  useEffect(() => {
    const onPop = () => setRoute(parse(window.location.pathname))
    window.addEventListener('popstate', onPop)
    return () => window.removeEventListener('popstate', onPop)
  }, [])

  const open = useCallback((bookId: string, filename: string) => {
    const path = contactPath(bookId, filename)
    if (window.location.pathname !== path) window.history.pushState(null, '', path)
    setRoute({ bookId, filename })
  }, [])

  const close = useCallback(() => {
    if (window.location.pathname !== '/') window.history.pushState(null, '', '/')
    setRoute({ bookId: null, filename: null })
  }, [])

  return { route, open, close }
}
