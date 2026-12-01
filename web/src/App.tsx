import { useEffect } from 'react'

import { useBooks } from '@/state/books'
import { useSession } from '@/state/session'
import { AppShell } from '@/components/AppShell'
import { ContactsPage } from '@/components/ContactsPage'
import { SignIn } from '@/components/SignIn'
import { ListSkeleton } from '@/components/States'

export default function App() {
  const status = useSession((state) => state.status)
  const restore = useSession((state) => state.restore)
  const booksLoaded = useBooks((state) => state.loaded)
  const loadBooks = useBooks((state) => state.load)

  // The session lives in an HttpOnly cookie, so the only way to know whether
  // there is one is to ask.
  useEffect(() => {
    void restore()
  }, [restore])

  useEffect(() => {
    if (status === 'signed-in' && !booksLoaded) void loadBooks()
  }, [status, booksLoaded, loadBooks])

  // Never flash the sign-in screen at someone who is in fact signed in.
  if (status === 'unknown') {
    return (
      <div className="p-6">
        <ListSkeleton rows={4} />
      </div>
    )
  }

  if (status === 'signed-out') return <SignIn />

  return (
    <AppShell onBooksChanged={() => void loadBooks()}>
      <ContactsPage />
    </AppShell>
  )
}
