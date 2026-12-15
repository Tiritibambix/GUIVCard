import { useCallback, useEffect, useRef, useState } from 'react'
import {
  ArrowLeft,
  Cake,
  Globe,
  Link2,
  Mail,
  MapPin,
  Pencil,
  Phone,
  Star,
  StickyNote,
  Tag,
  Trash2,
} from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import { useTranslation } from 'react-i18next'

import { ApiError, api } from '@/api/client'
import type { Contact, ContactRow, ExtraField, TypedValue } from '@/api/types'
import { addressLines, mailtoHref, telHref, webHref } from '@/lib/links'
import { useBooks } from '@/state/books'
import { forget, recall, remember } from '@/state/cardMemory'
import { Avatar } from './Avatar'
import { ConfirmDialog } from './ConfirmDialog'
import { ContactEditor } from './ContactEditor'
import { Failure } from './States'

/** The whole card, read-only.
 *
 * Everything the card holds is shown, including the properties the editor
 * cannot write: a contact synced from another client may carry a nickname, a
 * job title, an IMPP address or an X- extension this application has never
 * heard of, all of which survive a save. Showing them is the only way a person
 * can tell they are still there.
 */
export function ContactCard({
  bookId,
  filename,
  preview,
  onBack,
  onChanged,
}: {
  bookId: string
  filename: string
  /** The list's row for this contact, when there is one. It already holds
   *  the name, the organisation and the photo, so the top of the card can be
   *  drawn the moment it is clicked rather than after the request. */
  preview?: ContactRow
  onBack: () => void
  /** Told when the card was saved or removed, so the list catches up. */
  onChanged: () => void
}) {
  const { t } = useTranslation()
  // The version the list shows. It moves whenever the card changes, here or
  // anywhere else (a star from the list, an edit on a phone), and the card
  // follows it.
  const listedEtag = preview?.etag
  // A card opened before, and unchanged since, is shown straight from memory:
  // going back to a contact costs nothing at all, as it did on the old page.
  const [contact, setContact] = useState<Contact | null>(() =>
    recall(bookId, filename, listedEtag),
  )
  const shownEtag = useRef<string | undefined>(undefined)
  shownEtag.current = contact?.etag
  /** The last reload that has been answered. */
  const answeredReload = useRef(0)
  const [error, setError] = useState<ApiError | null>(null)
  const [editing, setEditing] = useState(false)
  const [confirming, setConfirming] = useState(false)
  const [deleting, setDeleting] = useState(false)
  /** A write that lost its race. The card says so and offers the way out;
   *  the editor behind it keeps what was typed until then. */
  const [clash, setClash] = useState<ApiError | null>(null)
  const [reloadToken, setReloadToken] = useState(0)
  const [starring, setStarring] = useState(false)
  const books = useBooks((state) => state.books)

  useEffect(() => {
    // Never swapped under the editor: what was typed stays, and a save made
    // against the old version is answered with a conflict, as it should be.
    if (editing) return
    // A reload after a conflict always asks: that is the point of it.
    if (reloadToken === answeredReload.current) {
      if (listedEtag && shownEtag.current === listedEtag) return
      const known = recall(bookId, filename, listedEtag)
      if (known) {
        setContact(known)
        return
      }
    }
    let current = true
    setError(null)
    api
      .contact(bookId, filename)
      .then((loaded) => {
        remember(loaded)
        if (current) {
          answeredReload.current = reloadToken
          setContact(loaded)
        }
      })
      .catch((failure: unknown) => {
        if (current) setError(failure instanceof ApiError ? failure : null)
      })
    return () => {
      current = false
    }
  }, [bookId, filename, listedEtag, reloadToken, editing])

  const reload = useCallback(() => {
    setClash(null)
    setEditing(false)
    setReloadToken((token) => token + 1)
    onChanged()
  }, [onChanged])

  async function remove() {
    if (!contact) return
    setDeleting(true)
    try {
      await api.deleteContact(contact.book_id, contact.filename, contact.etag)
      forget(contact.book_id, contact.filename)
      setConfirming(false)
      onChanged()
      onBack()
    } catch (caught) {
      const problem = caught instanceof ApiError ? caught : null
      setConfirming(false)
      if (problem?.code === 'deleted_elsewhere') {
        // Already gone, which is what was wanted.
        onChanged()
        onBack()
        return
      }
      setClash(problem)
    } finally {
      setDeleting(false)
    }
  }

  /** A star is a write like any other: it carries the card's ETag, and a
   *  lost race shows the same banner as a save would. */
  async function toggleFavourite(current: Contact) {
    setStarring(true)
    try {
      const wanted = !current.favourite
      const answer = await api.setFavourite(
        current.book_id, current.filename, wanted, current.etag,
      )
      const updated = { ...current, ...answer, favourite: wanted }
      if (!updated.etag) {
        reload()
      } else {
        remember(updated)
        setContact(updated)
      }
      onChanged()
    } catch (failure) {
      if (failure instanceof ApiError) setClash(failure)
    } finally {
      setStarring(false)
    }
  }

  if (error) return <Failure error={error} />
  if (!contact) return <CardSkeleton preview={preview} onBack={onBack} />

  const book = books.find((item) => item.book_id === contact.book_id)
  const writable = book ? book.read_only !== true : true
  const sections = [
    <Typed key="email" title={t('card.email')} values={contact.emails} kind="email" />,
    <Typed key="phone" title={t('card.phone')} values={contact.phones} kind="phone" />,
    <Addresses key="address" contact={contact} />,
    <Websites key="web" contact={contact} />,
    <Birthday key="bday" contact={contact} />,
    <LinkedPhoto key="photo-uri" contact={contact} />,
    <Note key="note" contact={contact} />,
    <Labels key="labels" contact={contact} />,
  ].filter(Boolean)

  const hasSections = sections.some((section) => section !== null)

  return (
    <article className="pb-8 md:pl-2">
      <button
        type="button"
        onClick={onBack}
        className="mb-3 flex items-center gap-1.5 rounded-lg py-1 text-sm text-muted hover:text-text md:hidden"
      >
        <ArrowLeft aria-hidden="true" className="h-4 w-4" />
        {t('card.back')}
      </button>

      {clash && (
        <div
          role="alert"
          className="mb-4 rounded-xl border border-warn/25 bg-warn/10 px-4 py-3"
        >
          <p className="text-sm font-medium text-warn">
            {clash.code === 'deleted_elsewhere'
              ? t('editor.deletedTitle')
              : t('editor.conflictTitle')}
          </p>
          <p className="mt-1 text-xs leading-relaxed text-muted">
            {clash.code === 'deleted_elsewhere'
              ? t('editor.deletedBody')
              : t('editor.conflictBody')}
          </p>
          <button
            type="button"
            onClick={reload}
            className="mt-3 rounded-lg border border-border2 px-3 py-1.5 text-xs text-muted hover:bg-surface2 hover:text-text"
          >
            {t('editor.reload')}
          </button>
        </div>
      )}

      <header className="flex items-start gap-4">
        <Avatar
          name={contact.display_name}
          initials={contact.initials}
          photoUrl={contact.photo?.url}
          size="md"
          thumbnail={false}
        />
        <div className="min-w-0 flex-1">
          <h2 className="flex items-start gap-2 font-display text-2xl leading-tight text-text [overflow-wrap:anywhere]">
            {contact.display_name}
            {contact.favourite && !writable && (
              <Star
                aria-label={t('list.favourites')}
                className="mt-1.5 h-4 w-4 shrink-0 fill-current text-warn"
              />
            )}
          </h2>
          {contact.org && (
            <p className="mt-1 text-sm text-muted [overflow-wrap:anywhere]">
              {contact.org}
            </p>
          )}
          {book && (
            <p className="mt-2 text-xs text-muted2">
              {t('card.inBook', { name: book.display_name })}
            </p>
          )}
        </div>

        {writable && (
          <div className="flex shrink-0 gap-1.5">
            <button
              type="button"
              onClick={() => void toggleFavourite(contact)}
              disabled={starring}
              aria-pressed={contact.favourite}
              aria-label={t(contact.favourite ? 'card.unstar' : 'card.star')}
              title={t(contact.favourite ? 'card.unstar' : 'card.star')}
              className={`touch-target rounded-lg border p-2 disabled:opacity-60 ${
                contact.favourite
                  ? 'border-warn/30 bg-warn/10 text-warn hover:bg-warn/15'
                  : 'border-border2 text-muted hover:bg-surface2 hover:text-text'
              }`}
            >
              <Star className={`h-4 w-4 ${contact.favourite ? 'fill-current' : ''}`} />
            </button>
            <button
              type="button"
              onClick={() => setEditing(true)}
              aria-label={t('editor.edit')}
              title={t('editor.edit')}
              className="touch-target rounded-lg border border-border2 p-2 text-muted hover:bg-surface2 hover:text-text"
            >
              <Pencil className="h-4 w-4" />
            </button>
            <button
              type="button"
              onClick={() => setConfirming(true)}
              aria-label={t('editor.delete')}
              title={t('editor.delete')}
              className="touch-target rounded-lg border border-border2 p-2 text-muted hover:border-danger/30 hover:bg-danger/10 hover:text-danger"
            >
              <Trash2 className="h-4 w-4" />
            </button>
          </div>
        )}
      </header>

      {editing && (
        <ContactEditor
          contact={contact}
          onClose={() => setEditing(false)}
          onSaved={(saved) => {
            remember(saved)
            setEditing(false)
            setContact(saved)
            onChanged()
          }}
          onConflict={setClash}
        />
      )}

      {confirming && (
        <ConfirmDialog
          title={t('editor.deleteTitle')}
          body={t('editor.deleteBody')}
          confirmLabel={t('editor.delete')}
          danger
          busy={deleting}
          onConfirm={() => void remove()}
          onCancel={() => setConfirming(false)}
        />
      )}

      <div className="mt-7 space-y-4">{sections}</div>

      {!hasSections && contact.extra.length === 0 && (
        <p className="mt-6 text-sm text-muted2">{t('card.nothingElse')}</p>
      )}

      <OtherFields fields={contact.extra} />
    </article>
  )
}

// ---------------------------------------------------------------------------
// Sections
// ---------------------------------------------------------------------------

/** A field group: an icon, the name of the field, and its values.
 *
 * The icon is the interface pointing at a kind of field, so it wears the
 * accent — and nothing that stands for data, an avatar or an address book,
 * ever does. That is what keeps a tinted chip from reading as a label
 * somebody chose, and keeps a green avatar from reading as selected.
 *
 * The icon is decoration, not information: the field is already named beside
 * it, so it is hidden from assistive technology rather than described twice.
 */
function Section({
  icon: Icon,
  title,
  children,
}: {
  icon: LucideIcon
  title: string
  children: React.ReactNode
}) {
  return (
    <section className="flex gap-3">
      <span
        aria-hidden="true"
        className="mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-xl border border-accent/15 bg-accent/10 text-accent"
      >
        <Icon className="h-4 w-4" />
      </span>
      <div className="min-w-0 flex-1">
        <h3 className="text-[0.7rem] font-semibold uppercase tracking-wider text-muted2">
          {title}
        </h3>
        <div className="mt-1 space-y-1.5 text-sm">{children}</div>
      </div>
    </section>
  )
}

/** The kind of a value: a TYPE token the editor manages, translated, or a
 *  grouped label the card carried, shown exactly as it was written. */
function Kind({ value }: { value: TypedValue }) {
  const { t } = useTranslation()
  const text = value.type
    ? t(`type.${value.type}`, { defaultValue: value.type.toLowerCase() })
    : value.label
  if (!text) return null
  return (
    <span className="shrink-0 rounded-full border border-border px-2 py-0.5 text-[0.65rem] text-muted2">
      {text}
    </span>
  )
}

function Line({ href, text }: { href: string | null; text: string }) {
  return (
    <div className="flex items-baseline gap-2">
      {href ? (
        <a
          href={href}
          // Nothing on a card is trusted enough to be given a handle on this
          // window, and no referrer leaves with the click.
          rel="noopener noreferrer nofollow"
          className="text-accent [overflow-wrap:anywhere] hover:underline"
        >
          {text}
        </a>
      ) : (
        <span className="text-text [overflow-wrap:anywhere]">{text}</span>
      )}
    </div>
  )
}

function Typed({
  title,
  values,
  kind,
}: {
  title: string
  values: TypedValue[]
  kind: 'email' | 'phone'
}) {
  if (values.length === 0) return null
  const href = kind === 'email' ? mailtoHref : telHref
  return (
    <Section icon={kind === 'email' ? Mail : Phone} title={title}>
      {values.map((value, index) => (
        <div key={`${value.value}-${index}`} className="flex items-baseline gap-2">
          <Line href={href(value.value)} text={value.value} />
          <Kind value={value} />
        </div>
      ))}
    </Section>
  )
}

function Addresses({ contact }: { contact: Contact }) {
  const { t } = useTranslation()
  if (contact.addresses.length === 0) return null
  return (
    <Section icon={MapPin} title={t('card.address')}>
      {contact.addresses.map((address, index) => {
        const lines = addressLines(address)
        if (lines.length === 0) return null
        return (
          <div key={index} className="flex items-baseline gap-2">
            <address className="not-italic text-text">
              {lines.map((line) => (
                <div key={line}>{line}</div>
              ))}
            </address>
            <Kind value={{ value: '', type: address.type, label: address.label }} />
          </div>
        )
      })}
    </Section>
  )
}

function Websites({ contact }: { contact: Contact }) {
  const { t } = useTranslation()
  if (contact.urls.length === 0) return null
  return (
    <Section icon={Globe} title={t('card.website')}>
      {contact.urls.map((url, index) => (
        <Line key={`${url}-${index}`} href={webHref(url)} text={url} />
      ))}
    </Section>
  )
}

function Birthday({ contact }: { contact: Contact }) {
  const { t, i18n } = useTranslation()
  const { text, parts } = contact.birthday
  if (!text) return null

  let shown = text
  if (parts) {
    // Built from the components, never from a Date: a birthday is a day in a
    // calendar, not an instant, and parsing one as an instant moves it by a
    // day for anyone west of Greenwich.
    const formatter = new Intl.DateTimeFormat(i18n.resolvedLanguage, {
      day: 'numeric',
      month: 'long',
      ...(parts.year ? { year: 'numeric' } : {}),
      timeZone: 'UTC',
    })
    shown = formatter.format(
      new Date(Date.UTC(parts.year ?? 2000, parts.month - 1, parts.day)),
    )
  }

  return (
    <Section icon={Cake} title={t('card.birthday')}>
      <span className="text-text">{shown}</span>
    </Section>
  )
}

function LinkedPhoto({ contact }: { contact: Contact }) {
  const { t } = useTranslation()
  if (!contact.photo_uri || contact.photo) return null
  return (
    <Section icon={Link2} title={t('card.photo')}>
      {/* Shown as an address, never loaded: fetching it would tell that host
          who is looking at which contact and when. */}
      <p className="text-xs leading-relaxed text-muted2">{t('photo.linked')}</p>
      <p className="text-text [overflow-wrap:anywhere]">{contact.photo_uri}</p>
    </Section>
  )
}

function Note({ contact }: { contact: Contact }) {
  const { t } = useTranslation()
  if (!contact.note.trim()) return null
  return (
    <Section icon={StickyNote} title={t('card.note')}>
      <p className="whitespace-pre-wrap text-text [overflow-wrap:anywhere]">
        {contact.note}
      </p>
    </Section>
  )
}

function Labels({ contact }: { contact: Contact }) {
  const { t } = useTranslation()
  if (contact.categories.length === 0) return null
  return (
    <Section icon={Tag} title={t('card.labels')}>
      <div className="flex flex-wrap gap-1.5">
        {contact.categories.map((label) => (
          <span
            key={label}
            className="rounded-full border border-border bg-surface2 px-2.5 py-0.5 text-xs text-muted"
          >
            {label}
          </span>
        ))}
      </div>
    </Section>
  )
}

/** Everything the editor does not own.
 *
 * Collapsed, because it is reassurance rather than something to read: the
 * point is that a person can check their phonetic name or their IMPP address
 * is still on the card, not that they need it in front of them.
 */
function OtherFields({ fields }: { fields: ExtraField[] }) {
  const { t } = useTranslation()
  if (fields.length === 0) return null

  return (
    <details className="mt-6 border-t border-border pt-4">
      <summary className="cursor-pointer text-sm text-muted hover:text-text">
        {t('card.otherFields')} ({fields.length})
      </summary>
      <dl className="mt-3 grid grid-cols-[auto_1fr] gap-x-4 gap-y-2 text-sm">
        {fields.map((field, index) => (
          <div key={`${field.property}-${index}`} className="contents">
            <dt className="whitespace-nowrap pt-0.5 text-[0.7rem] font-semibold uppercase tracking-wider text-muted2">
              {/* The property name travels with the field, so the label can
                  be translated. One the application has never heard of keeps
                  its own name rather than being hidden behind a guess. */}
              {t(`property.${field.property}`, {
                defaultValue: field.label || field.property.toUpperCase(),
              })}
            </dt>
            <dd className="text-text [overflow-wrap:anywhere]">
              {field.value}
              {field.truncated && (
                <span className="ml-1 text-xs text-muted2">
                  ({t('card.truncated')})
                </span>
              )}
            </dd>
          </div>
        ))}
      </dl>
      <p className="mt-3 text-xs leading-relaxed text-muted2">
        {t('card.otherFieldsHint')}
      </p>
    </details>
  )
}

/** What is shown while the card is on its way.
 *
 * With the list's row in hand, the top of the card is the real thing — the
 * photo, the name, the organisation — and only the fields below wait. That is
 * what makes a click feel answered at once, however far away the server is.
 * Without a row (a link opened directly), the whole card is a placeholder.
 */
function CardSkeleton({
  preview,
  onBack,
}: {
  preview?: ContactRow
  onBack: () => void
}) {
  const { t } = useTranslation()
  return (
    <div className="pb-8 md:pl-2" aria-busy="true">
      {preview ? (
        <>
          <button
            type="button"
            onClick={onBack}
            className="mb-3 flex items-center gap-1.5 rounded-lg py-1 text-sm text-muted hover:text-text md:hidden"
          >
            <ArrowLeft aria-hidden="true" className="h-4 w-4" />
            {t('card.back')}
          </button>
          <div className="flex items-start gap-4">
            <Avatar
              name={preview.display_name}
              initials={preview.initials}
              photoUrl={preview.photo_url}
              size="md"
              thumbnail={false}
            />
            <div className="min-w-0 flex-1">
              <h2 className="flex items-start gap-2 font-display text-2xl leading-tight text-text [overflow-wrap:anywhere]">
                {preview.display_name}
                {preview.favourite && (
                  <Star
                    aria-label={t('list.favourites')}
                    className="mt-1.5 h-4 w-4 shrink-0 fill-current text-warn"
                  />
                )}
              </h2>
              {preview.org && (
                <p className="mt-1 text-sm text-muted [overflow-wrap:anywhere]">
                  {preview.org}
                </p>
              )}
            </div>
          </div>
        </>
      ) : (
        <div className="flex items-center gap-4">
          <div className="skeleton h-16 w-16 shrink-0 rounded-full" />
          <div className="flex-1 space-y-2">
            <div className="skeleton h-5 w-48 rounded-sm" />
            <div className="skeleton h-3 w-32 rounded-sm" />
          </div>
        </div>
      )}
      {/* The same shape the card will have, chip included, so the layout
          does not jump when the real fields arrive. */}
      <div className="mt-7 space-y-4">
        {[0, 1, 2].map((index) => (
          <div key={index} className="flex gap-3">
            <div className="skeleton mt-0.5 h-9 w-9 shrink-0 rounded-xl" />
            <div className="flex-1 space-y-2">
              <div className="skeleton h-2.5 w-20 rounded-sm" />
              <div className="skeleton h-3.5 w-56 rounded-sm" />
            </div>
          </div>
        ))}
      </div>
    </div>
  )
}
