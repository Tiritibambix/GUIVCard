/** The shapes the Flask API answers with.
 *
 * Kept by hand rather than generated, and deliberately narrow: this interface
 * reads normalised JSON and never a vCard. Parsing, escaping and the
 * preservation of properties the editor does not know about all stay on the
 * server, where the round-trip suite can hold them to it.
 */

/** Every error code the API can return. The interface translates the code;
 *  the message that comes with it is an English diagnostic, never shown. */
export type ErrorCode =
  | 'unauthenticated'
  | 'csrf'
  | 'validation'
  | 'not_found'
  | 'conflict'
  | 'deleted_elsewhere'
  | 'precondition_required'
  | 'read_only'
  | 'last_book'
  | 'too_large'
  | 'unsupported_media'
  | 'upstream_error'
  | 'session_store_full'
  | 'not_configured'

export interface Book {
  book_id: string
  display_name: string
  path_hint: string
  ctag: string | null
  color: string | null
  /** null means the server did not say, which is not the same as read-only.
   *  The edit controls stay and the first refusal reports itself. */
  read_only: boolean | null
  supports_sync: boolean | null
  description: string
  max_resource_size: number | null
  writable_props: string[]
  /** null until the book has been read once. Zero and "not known yet" are
   *  different things, and showing the first for the second is how an
   *  interface claims an address book is empty while it is still loading. */
  contact_count: number | null
  group_count: number | null
}

export interface Session {
  username: string
  csrf_token: string
  scope: 'discover' | 'single'
  home_known: boolean
  books: Book[]
}

/** One row of the index. Carries no photo: see ContactRow. */
export interface ContactRow {
  id: string
  book_id: string
  filename: string
  etag: string
  uid: string
  kind: 'individual' | 'group' | 'unreadable'
  display_name: string
  family_name: string
  given_name: string
  sort_key: string
  org: string
  initials: string
  primary_email: string
  email_count: number
  primary_phone: string
  phone_count: number
  categories: string[]
  favourite: boolean
  has_photo: boolean
  photo_url: string | null
  search: string
}

export interface ContactIndex {
  book_id: string
  ctag: string | null
  sort: SortOrder
  count: number
  group_count: number
  unreadable_count: number
  truncated: boolean
  contacts: ContactRow[]
}

export type SortOrder = 'family' | 'given' | 'org'

export interface TypedValue {
  value: string
  /** A TYPE token the editor manages, or '' when the card uses something else. */
  type: string
  /** A grouped Apple label with no managed equivalent, such as 'Desk'. */
  label: string
}

export interface Address {
  type: string
  label: string
  box: string
  extended: string
  street: string
  city: string
  region: string
  postal: string
  country: string
}

/** A property the editor cannot write. It is preserved on save, and shown so
 *  that a person can tell it is still there. `property` travels with `label`
 *  so the interface can translate it. */
export interface ExtraField {
  property: string
  label: string
  value: string
  truncated: boolean
  /** Which instance of that property this is, so one of three X-FOO lines
   *  can be changed and the others left alone. */
  index: number
  /** Whether a single text input is a safe way to rewrite it. A structured
   *  or binary value, or one shortened for display, is not. */
  editable: boolean
}

export interface Contact {
  id: string
  book_id: string
  filename: string
  etag: string
  uid: string
  kind: 'individual' | 'group'
  display_name: string
  name: {
    given: string
    family: string
    prefix: string
    middle: string
    suffix: string
  }
  org: string
  /** The sub-units of ORG, after its first component. */
  org_units: string[]
  emails: TypedValue[]
  phones: TypedValue[]
  addresses: Address[]
  urls: string[]
  birthday: {
    /** Exactly as the card stored it, for a value no calendar represents. */
    text: string
    /** null when the text is not a date, so the interface shows it as it came. */
    parts: { day: number; month: number; year: number | null } | null
  }
  note: string
  categories: string[]
  favourite: boolean
  initials: string
  photo: { url: string; mime: string } | null
  /** A photo the card only links to. Reported so it can be shown as an
   *  address, and never fetched: asking that host for it would tell them who
   *  is looking at which contact and when. */
  photo_uri: string
  extra: ExtraField[]
}

export interface SyncState {
  /** Each book's ctag now. null when the server reports none. */
  books: { book_id: string; ctag: string | null }[]
}

export interface Health {
  carddav: {
    reachable: boolean
    scope: string
    auth: string
    principal_path: string | null
    home_path: string | null
    books: number
    error: string | null
  }
  sessions: { count: number }
  cache: { books: number; cards: number; bytes: number; limit_bytes: number }
  discovery_log: string[]
}

/** What the editor sends.
 *
 * Every field is optional, and that is the contract rather than laziness: a
 * field the draft does not carry is one the server leaves exactly as the card
 * held it. An empty string is not the same instruction as an absent key — it
 * removes the property — so the editor must send a key only when it means to
 * act on it.
 */
export interface ContactDraft {
  uid?: string
  display_name?: string
  name?: {
    given?: string
    family?: string
    prefix?: string
    middle?: string
    suffix?: string
  }
  org?: string
  org_units?: string[]
  emails?: { value: string; type: string }[]
  phones?: { value: string; type: string }[]
  address?: { street?: string; city?: string; postal?: string; country?: string } | null
  /** Every address, with every component. `address` above is the old
   *  single-address shape and is still accepted. */
  addresses?: Address[]
  url?: string
  urls?: string[]
  /** Changes to the properties the editor has no field of its own for. A
   *  null value removes that instance. */
  extra?: { property: string; index: number; value: string | null }[]
  /** `dd/mm/yyyy`, or `dd/mm` when the year is not known. */
  birthday?: string
  note?: string
  categories?: string[]
  remove_photo?: boolean
}

export interface Group {
  id: string
  book_id: string
  filename: string
  etag: string
  uid: string
  name: string
  /** Which of the two spellings this card uses. Never changed by GUIVCard. */
  style: 'apple' | 'rfc6350'
  member_uids: string[]
  member_ids: string[]
  /** Members this address book does not hold. Reported, never dropped: a
   *  group across two books is legal. */
  unresolved: number
}

export interface MoveResult {
  moved: boolean
  copied?: boolean
  message?: string
  book_id: string
  filename: string
  etag: string
  source?: { book_id: string; filename: string }
}

export interface ImportPreview {
  total: number
  would_add: number
  already_here: number
  unreadable: number
  items: { uid: string; display_name: string; status: string }[]
  truncated: boolean
}

export interface ImportResult {
  added: number
  already_here: number
  unreadable: number
}
