import { useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { Plus, X } from 'lucide-react'
import { useTranslation } from 'react-i18next'

import { ApiError, api, conflictOf, type Conflict } from '@/api/client'
import type { Contact, ContactDraft, TypedValue } from '@/api/types'
import { useFocusTrap } from '@/hooks/useFocusTrap'
import { useBooks } from '@/state/books'
import { AddressRows, EMPTY_ADDRESS, type AddressRow } from './AddressRows'
import { LabelChips } from './LabelChips'
import { OtherFieldRows, type OtherFieldEdit } from './OtherFieldRows'
import { MergeSheet } from './MergeSheet'
import { PhotoPicker } from './PhotoPicker'

/** Creating and changing a contact.
 *
 * An explicit form with Save and Cancel, not a field that writes itself when
 * it loses focus. CardDAV has no per-field write: every save is a whole card,
 * read and replaced under its version. Saving on each blur would mean a read
 * and a write per field, a new version tag each time, and a conflict window
 * per keystroke-group rather than per edit. One button, one write, one thing
 * to say when it goes wrong.
 *
 * Only what changed is sent. A field the draft does not mention is one the
 * server leaves exactly as the card held it, which is what keeps an edit from
 * touching the properties this form cannot show.
 */

const EMAIL_KINDS = ['HOME', 'WORK', 'OTHER']
const PHONE_KINDS = ['CELL', 'HOME', 'WORK', 'FAX', 'PAGER', 'OTHER']

interface Row {
  value: string
  type: string
  /** A grouped label the card carried, such as 'Desk'. Shown as an option so
   *  choosing something else is deliberate rather than accidental. */
  label: string
}

function rowsFrom(values: TypedValue[] | undefined): Row[] {
  if (!values || values.length === 0) return [{ value: '', type: '', label: '' }]
  return values.map((entry) => ({
    value: entry.value,
    type: entry.type,
    label: entry.label,
  }))
}

function rowsEqual(left: Row[], right: Row[]): boolean {
  const clean = (rows: Row[]) =>
    rows
      .filter((row) => row.value.trim())
      .map((row) => `${row.value.trim()}\u001f${row.type}`)
      .join('\u001e')
  return clean(left) === clean(right)
}

export function ContactEditor({
  contact,
  bookId,
  onClose,
  onSaved,
  onConflict,
}: {
  /** Absent when creating. */
  contact?: Contact
  bookId?: string
  onClose: () => void
  onSaved: (saved: Contact, bookId: string) => void
  onConflict: (failure: ApiError) => void
}) {
  const { t } = useTranslation()
  const panel = useRef<HTMLDivElement>(null)
  useFocusTrap(panel, onClose)

  const books = useBooks((state) => state.books)
  const defaultBookId = useBooks((state) => state.defaultBookId)
  const writable = useMemo(
    () => books.filter((book) => book.read_only !== true),
    [books],
  )

  const editing = contact !== undefined
  const [targetBook, setTargetBook] = useState(
    () => bookId ?? defaultBookId ?? writable[0]?.book_id ?? '',
  )

  const [given, setGiven] = useState(contact?.name.given ?? '')
  const [family, setFamily] = useState(contact?.name.family ?? '')
  const [org, setOrg] = useState(contact?.org ?? '')
  const [emails, setEmails] = useState<Row[]>(() => rowsFrom(contact?.emails))
  const [phones, setPhones] = useState<Row[]>(() => rowsFrom(contact?.phones))
  const [prefix, setPrefix] = useState(contact?.name.prefix ?? '')
  const [middle, setMiddle] = useState(contact?.name.middle ?? '')
  const [suffix, setSuffix] = useState(contact?.name.suffix ?? '')
  const [orgUnits, setOrgUnits] = useState<string[]>(contact?.org_units ?? [])
  // Every address, not the first one. A card that has been through a few
  // transfers can carry several, and until now only one of them could be
  // reached — so junk was visible on the card and not removable.
  const [addresses, setAddresses] = useState<AddressRow[]>(
    () => (contact?.addresses.length ? contact.addresses.map((row) => ({ ...row }))
                                     : [{ ...EMPTY_ADDRESS }]),
  )
  const [urls, setUrls] = useState<string[]>(
    () => (contact?.urls.length ? [...contact.urls] : ['']),
  )
  const [otherEdits, setOtherEdits] = useState<OtherFieldEdit[]>([])
  const [birthday, setBirthday] = useState(contact?.birthday.text ?? '')
  const [note, setNote] = useState(contact?.note ?? '')
  const [labels, setLabels] = useState<string[]>(contact?.categories ?? [])

  const [nameError, setNameError] = useState('')
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState<ApiError | null>(null)

  // Held rather than sent: the photo is its own request, and sending it
  // before the card is written would leave a contact with a face and no name
  // if the save then failed.
  const [photo, setPhoto] = useState<Blob | null>(null)
  const [dropPhoto, setDropPhoto] = useState(false)
  const [photoFailed, setPhotoFailed] = useState(false)
  /** A race that turned out to be a real disagreement. */
  const [merge, setMerge] = useState<Conflict | null>(null)

  function draft(): ContactDraft {
    const body: ContactDraft = {}
    const rows = (list: Row[]) =>
      list
        .filter((row) => row.value.trim())
        .map((row) => ({ value: row.value.trim(), type: row.type }))

    if (!editing) {
      body.display_name = `${given.trim()} ${family.trim()}`.trim()
      body.name = { given: given.trim(), family: family.trim() }
      body.org = org.trim()
      body.emails = rows(emails)
      body.phones = rows(phones)
      body.addresses = addresses
      body.urls = urls
      body.org_units = orgUnits
      body.name = {
        given: given.trim(), family: family.trim(),
        prefix: prefix.trim(), middle: middle.trim(), suffix: suffix.trim(),
      }
      body.birthday = birthday.trim()
      body.note = note
      body.categories = labels
      return body
    }

    // Editing: mention a field only when it actually moved, so the save
    // cannot disturb anything the person did not touch.
    if (
      given.trim() !== contact.name.given ||
      family.trim() !== contact.name.family ||
      prefix.trim() !== (contact.name.prefix ?? '') ||
      middle.trim() !== (contact.name.middle ?? '') ||
      suffix.trim() !== (contact.name.suffix ?? '')
    ) {
      body.name = {
        given: given.trim(), family: family.trim(),
        prefix: prefix.trim(), middle: middle.trim(), suffix: suffix.trim(),
      }
      body.display_name = `${given.trim()} ${family.trim()}`.trim()
    }
    if (org.trim() !== contact.org) body.org = org.trim()
    if (!rowsEqual(emails, rowsFrom(contact.emails))) body.emails = rows(emails)
    if (!rowsEqual(phones, rowsFrom(contact.phones))) body.phones = rows(phones)
    if (addressesChanged(addresses, contact.addresses)) {
      body.addresses = addresses
    }
    if (listChanged(urls, contact.urls)) body.urls = urls
    if (listChanged(orgUnits, contact.org_units)) body.org_units = orgUnits
    if (otherEdits.length > 0) body.extra = otherEdits
    if (birthday.trim() !== contact.birthday.text) body.birthday = birthday.trim()
    if (note !== contact.note) body.note = note
    if (labels.join('\u001f') !== contact.categories.join('\u001f')) {
      body.categories = labels
    }
    return body
  }

  async function submit(event: React.FormEvent) {
    event.preventDefault()
    if (!given.trim() && !family.trim()) {
      setNameError(t('editor.nameRequired'))
      return
    }

    const body = draft()
    if (editing && Object.keys(body).length === 0) {
      onClose()
      return
    }

    setBusy(true)
    setFailure(null)
    setPhotoFailed(false)
    try {
      let saved = editing
        ? await api.updateContact(contact.book_id, contact.filename, body, contact.etag)
        : await api.createContact(targetBook, body)
      const bookOf = editing ? contact.book_id : targetBook

      // The photo rides on the ETag the save just returned, so it replaces
      // exactly the version that was written a moment ago.
      if (photo || dropPhoto) {
        try {
          saved = photo
            ? await api.setPhoto(bookOf, saved.filename, photo, saved.etag)
            : await api.removePhoto(bookOf, saved.filename, saved.etag)
        } catch {
          // The card is saved; only the photo is not, and saying so is
          // better than reporting the whole save as failed.
          setPhotoFailed(true)
          setBusy(false)
          return
        }
      }

      onSaved(saved, bookOf)
    } catch (caught) {
      const problem = caught instanceof ApiError ? caught : null
      if (problem?.code === 'deleted_elsewhere') {
        onConflict(problem)
        return
      }
      const clash = problem ? conflictOf(problem) : null
      if (clash) {
        await settle(clash, body)
        return
      }
      setFailure(problem)
    } finally {
      setBusy(false)
    }
  }

  /** Settle a race, without a dialog when there is nothing to decide.
   *
   * The server says which fields are actually in contention. When none are,
   * the same change is simply applied to the version the server now holds —
   * which is what the person asked for, and asking them to confirm it would
   * train them to click through the dialog that one day matters.
   */
  async function settle(clash: Conflict, body: ContactDraft, keepTheirs?: string[]) {
    if (!editing) {
      onConflict(new ApiError('conflict', 'A new contact collided.'))
      return
    }
    if (!clash.auto && keepTheirs === undefined) {
      setMerge(clash)
      return
    }

    // Keeping their version of a field means not mentioning it: the server
    // leaves alone anything the payload does not carry.
    const resolved: ContactDraft = { ...body }
    for (const path of keepTheirs ?? []) {
      const key = path.startsWith('name.') ? 'name' : path
      delete (resolved as Record<string, unknown>)[key]
    }

    if (Object.keys(resolved).length === 0) {
      // Nothing of theirs is being replaced, so there is nothing to write.
      onSaved(clash.current!, contact.book_id)
      return
    }

    setBusy(true)
    try {
      const saved = await api.updateContact(
        contact.book_id, contact.filename, resolved, clash.current_etag)
      setMerge(null)
      onSaved(saved, contact.book_id)
    } catch (caught) {
      const problem = caught instanceof ApiError ? caught : null
      const again = problem ? conflictOf(problem) : null
      // It moved again while we were settling. Once more, as a question.
      if (again) setMerge(again)
      else setFailure(problem)
    } finally {
      setBusy(false)
    }
  }

  const message = failure ? t(`error.${failure.code}`, { defaultValue: '' }) : ''

  return createPortal(
    <div className="fixed inset-0 z-50 flex items-end justify-center bg-black/70 p-0 backdrop-blur-sm md:items-center md:p-4">
      <div
        ref={panel}
        role="dialog"
        aria-modal="true"
        aria-label={editing ? t('editor.editTitle') : t('editor.newTitle')}
        className="max-h-[92vh] w-full overflow-y-auto rounded-t-2xl border border-border2 bg-surface p-5 md:max-w-3xl md:rounded-2xl md:p-6"
      >
        <div className="mx-auto mb-4 h-1 w-10 rounded-full bg-border2 md:hidden" />

        <div className="mb-5 flex items-center justify-between">
          <h2 className="font-display text-xl text-text">
            {editing ? t('editor.editTitle') : t('editor.newTitle')}
          </h2>
          <button
            type="button"
            onClick={onClose}
            aria-label={t('editor.close')}
            className="touch-target rounded-lg border border-border2 p-1.5 text-muted hover:bg-surface2 hover:text-text"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <form onSubmit={submit}>
          <PhotoPicker
            name={`${given} ${family}`.trim() || contact?.display_name || '?'}
            initials={contact?.initials ?? initialsOf(given, family)}
            currentUrl={contact?.photo?.url}
            pending={photo}
            removed={dropPhoto}
            onPick={(blob) => {
              setPhoto(blob)
              setDropPhoto(false)
            }}
            onRemove={() => {
              setPhoto(null)
              setDropPhoto(true)
            }}
            onUndoRemove={() => setDropPhoto(false)}
          />

          {contact?.photo_uri && !contact.photo && (
            <p className="mt-2 text-xs leading-relaxed text-muted2">
              {t('photo.linked')}
            </p>
          )}

          <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2">
            <Field label={t('editor.givenName')}>
              <input
                value={given}
                onChange={(event) => {
                  setGiven(event.target.value)
                  setNameError('')
                }}
                autoFocus
                className={inputClass}
              />
            </Field>
            <Field label={t('editor.familyName')}>
              <input
                value={family}
                onChange={(event) => {
                  setFamily(event.target.value)
                  setNameError('')
                }}
                className={inputClass}
              />
            </Field>
          </div>
          {/* Reserved height: the error appearing must not shift the save
              button out from under a finger already on its way to it. */}
          <p className="min-h-5 pt-1 text-xs text-danger" role="alert">
            {nameError}
          </p>

          <details className="mt-1">
            <summary className="cursor-pointer text-[0.7rem] text-muted2 hover:text-text">
              {t('editor.moreName')}
            </summary>
            <div className="mt-2 grid grid-cols-1 gap-3 sm:grid-cols-3">
              <Field label={t('editor.namePrefix')}>
                <input value={prefix} onChange={(e) => setPrefix(e.target.value)}
                       className={inputClass} />
              </Field>
              <Field label={t('editor.nameMiddle')}>
                <input value={middle} onChange={(e) => setMiddle(e.target.value)}
                       className={inputClass} />
              </Field>
              <Field label={t('editor.nameSuffix')}>
                <input value={suffix} onChange={(e) => setSuffix(e.target.value)}
                       className={inputClass} />
              </Field>
            </div>
          </details>

          <Field label={t('editor.org')}>
            <input value={org} onChange={(e) => setOrg(e.target.value)} className={inputClass} />
          </Field>

          <TextRows
            title={t('editor.orgUnits')}
            addLabel={t('editor.addOrgUnit')}
            removeLabel={t('editor.removeOrgUnit')}
            values={orgUnits}
            onChange={setOrgUnits}
            inputClass={inputClass}
            allowEmpty
          />

          {!editing && writable.length > 1 && (
            <Field label={t('editor.addressBook')}>
              <select
                value={targetBook}
                onChange={(event) => setTargetBook(event.target.value)}
                className={inputClass}
              >
                {writable.map((book) => (
                  <option key={book.book_id} value={book.book_id}>
                    {book.display_name}
                  </option>
                ))}
              </select>
            </Field>
          )}

          <Rows
            title={t('editor.emails')}
            addLabel={t('editor.addEmail')}
            kinds={EMAIL_KINDS}
            rows={emails}
            onChange={setEmails}
            inputMode="email"
          />
          <Rows
            title={t('editor.phones')}
            addLabel={t('editor.addPhone')}
            kinds={PHONE_KINDS}
            rows={phones}
            onChange={setPhones}
            inputMode="tel"
          />

          <AddressRows rows={addresses} onChange={setAddresses}
                       inputClass={inputClass} />

          <TextRows
            title={t('editor.websites')}
            addLabel={t('editor.addWebsite')}
            removeLabel={t('editor.removeWebsite')}
            values={urls}
            onChange={setUrls}
            inputClass={inputClass}
          />

          <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2">
            <Field label={t('editor.birthday')} hint={t('editor.birthdayHint')}>
              <input
                value={birthday}
                onChange={(e) => setBirthday(e.target.value)}
                placeholder="31/12/1990"
                inputMode="numeric"
                className={inputClass}
              />
            </Field>
          </div>

          <Field label={t('editor.note')}>
            <textarea
              value={note}
              onChange={(e) => setNote(e.target.value)}
              rows={3}
              className={`${inputClass} resize-y`}
            />
          </Field>

          <LabelChips values={labels} onChange={setLabels} />

          {contact && (
            <OtherFieldRows
              fields={contact.extra}
              edits={otherEdits}
              onChange={setOtherEdits}
              inputClass={inputClass}
            />
          )}

          {message && (
            <p role="alert" className="mt-3 text-sm text-danger">
              {message}
            </p>
          )}
          {photoFailed && (
            <p role="alert" className="mt-3 text-sm text-warn">
              {t('photo.notSaved')}
            </p>
          )}

          <div className="mt-6 flex justify-end gap-2 border-t border-border pt-4">
            <button
              type="button"
              onClick={onClose}
              className="rounded-xl border border-border2 px-4 py-2 text-sm text-muted hover:bg-surface2 hover:text-text"
            >
              {t('editor.cancel')}
            </button>
            <button
              type="submit"
              disabled={busy}
              className="rounded-xl bg-accent-strong px-5 py-2 text-sm font-medium text-white disabled:opacity-60"
            >
              {busy ? t('editor.saving') : t('editor.save')}
            </button>
          </div>
        </form>
      </div>

      {merge && (
        <MergeSheet
          conflict={merge}
          busy={busy}
          onResolve={(keepTheirs) => void settle(merge, draft(), keepTheirs)}
          onCancel={() => setMerge(null)}
        />
      )}
    </div>,
    document.body,
  )
}

/** A repeatable plain-text field: websites, organisation units. */
function TextRows({
  title,
  addLabel,
  removeLabel,
  values,
  onChange,
  inputClass: className,
  allowEmpty = false,
}: {
  title: string
  addLabel: string
  removeLabel: string
  values: string[]
  onChange: (values: string[]) => void
  inputClass: string
  allowEmpty?: boolean
}) {
  const rows = values.length === 0 && !allowEmpty ? [''] : values
  return (
    <div className="mt-4">
      <h3 className="text-[0.7rem] font-medium uppercase tracking-wider text-muted">
        {title}
      </h3>
      <div className="mt-1.5 space-y-2">
        {rows.map((value, index) => (
          <div key={index} className="flex items-center gap-2">
            <input
              value={value}
              onChange={(event) =>
                onChange(rows.map((row, position) =>
                  position === index ? event.target.value : row))
              }
              className={`${className} flex-1`}
            />
            <button
              type="button"
              onClick={() =>
                onChange(rows.filter((_, position) => position !== index))
              }
              aria-label={removeLabel}
              className="touch-target shrink-0 rounded-lg border border-border2 p-2 text-muted2 hover:border-danger/30 hover:bg-danger/10 hover:text-danger"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        ))}
      </div>
      <button
        type="button"
        onClick={() => onChange([...rows, ''])}
        className="mt-2 flex items-center gap-1.5 rounded-lg border border-dashed border-border2 px-3 py-1.5 text-xs text-muted hover:border-solid hover:bg-surface2 hover:text-text"
      >
        <Plus aria-hidden="true" className="h-3 w-3" />
        {addLabel}
      </button>
    </div>
  )
}

/** Compared on the values that are actually sent, so a blank row the person
 *  never filled in is not a change. */
function listChanged(mine: string[], theirs: string[]): boolean {
  const clean = (values: string[]) =>
    values.map((value) => value.trim()).filter(Boolean).join('\u001f')
  return clean(mine) !== clean(theirs)
}

function addressesChanged(mine: AddressRow[], theirs: AddressRow[]): boolean {
  const parts = (row: AddressRow) =>
    [row.type, row.box, row.extended, row.street, row.city, row.region,
     row.postal, row.country].map((part) => (part ?? '').trim()).join('\u001e')
  const clean = (rows: AddressRow[]) =>
    rows.map(parts).filter((row) => row.replace(/\u001e/g, '')).join('\u001f')
  return clean(mine) !== clean(theirs)
}

function initialsOf(given: string, family: string): string {
  const letters = `${given.trim()[0] ?? ''}${family.trim()[0] ?? ''}`
  return letters.toUpperCase() || '?'
}

const inputClass =
  'w-full rounded-xl border border-border2 bg-bg px-3 py-2.5 text-sm text-text placeholder:text-muted2 focus:border-accent'

function Field({
  label,
  hint,
  children,
}: {
  label: string
  hint?: string
  children: React.ReactNode
}) {
  return (
    <label className="mt-3 block">
      <span className="text-[0.7rem] font-medium uppercase tracking-wider text-muted">
        {label}
        {hint && <span className="ml-1.5 normal-case tracking-normal text-muted2">{hint}</span>}
      </span>
      <span className="mt-1.5 block">{children}</span>
    </label>
  )
}

/** A multi-valued field: a kind, a value, and a way to remove the row. */
function Rows({
  title,
  addLabel,
  kinds,
  rows,
  onChange,
  inputMode,
}: {
  title: string
  addLabel: string
  kinds: string[]
  rows: Row[]
  onChange: (rows: Row[]) => void
  inputMode: 'email' | 'tel'
}) {
  const { t } = useTranslation()

  const set = (index: number, patch: Partial<Row>) =>
    onChange(rows.map((row, position) => (position === index ? { ...row, ...patch } : row)))

  return (
    <div className="mt-4">
      <h3 className="text-[0.7rem] font-medium uppercase tracking-wider text-muted">
        {title}
      </h3>
      <div className="mt-1.5 space-y-2">
        {rows.map((row, index) => {
          // A kind the card carried that this interface does not manage is
          // offered as an option, so choosing another one is a decision rather
          // than an accident of the dropdown not having it.
          const options = row.label && !row.type ? [row.label, ...kinds] : kinds
          return (
            <div key={index} className="flex items-center gap-2">
              <select
                value={row.type || (row.label ? row.label : '')}
                onChange={(event) => {
                  const chosen = event.target.value
                  set(index, kinds.includes(chosen)
                    ? { type: chosen, label: '' }
                    : { type: '', label: chosen })
                }}
                aria-label={t('editor.kind')}
                className="w-28 shrink-0 rounded-xl border border-border2 bg-bg px-2 py-2.5 text-xs text-muted focus:border-accent"
              >
                <option value="">{t('editor.noKind')}</option>
                {options.map((kind) => (
                  <option key={kind} value={kind}>
                    {kinds.includes(kind) ? t(`type.${kind}`, { defaultValue: kind }) : kind}
                  </option>
                ))}
              </select>
              <input
                value={row.value}
                onChange={(event) => set(index, { value: event.target.value })}
                // Deliberately not type="email": an odd address already on a
                // card must not block an unrelated edit from being saved.
                inputMode={inputMode}
                className={`${inputClass} flex-1`}
              />
              {rows.length > 1 && (
                <button
                  type="button"
                  onClick={() => onChange(rows.filter((_, position) => position !== index))}
                  aria-label={t('editor.removeRow')}
                  className="touch-target shrink-0 rounded-lg border border-border2 p-2 text-muted2 hover:border-danger/30 hover:bg-danger/10 hover:text-danger"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              )}
            </div>
          )
        })}
      </div>
      <button
        type="button"
        onClick={() => onChange([...rows, { value: '', type: '', label: '' }])}
        className="mt-2 flex items-center gap-1.5 rounded-lg border border-dashed border-border2 px-3 py-1.5 text-xs text-muted hover:border-solid hover:bg-surface2 hover:text-text"
      >
        <Plus aria-hidden="true" className="h-3 w-3" />
        {addLabel}
      </button>
    </div>
  )
}
