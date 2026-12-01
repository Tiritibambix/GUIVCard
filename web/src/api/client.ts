/** The only place this interface talks to anything.
 *
 * Everything goes to /api on the same origin. The browser never speaks CardDAV
 * and never sees a credential: the session is an opaque, HttpOnly cookie, and
 * the password stays in the Flask process.
 */

import type {
  Book,
  Contact,
  ContactDraft,
  Group,
  ImportPreview,
  ImportResult,
  MoveResult,
  ContactIndex,
  ErrorCode,
  Health,
  Session,
  SortOrder,
  SyncState,
} from './types'

const BASE = '/api'
const UNSAFE = new Set(['POST', 'PUT', 'PATCH', 'DELETE'])

/** A failure the interface can say something useful about.
 *
 * `code` is what gets translated. `message` is the server's English
 * diagnostic, kept for a log or a bug report and never shown to anyone. */
export class ApiError extends Error {
  readonly code: ErrorCode | 'offline' | 'unknown'
  readonly status: number
  readonly details: Record<string, unknown>
  /** The whole answer. A conflict carries the server's version, what was
   *  being saved and who moved what, and all of it is needed to settle one. */
  readonly body: Record<string, unknown>

  constructor(
    code: ApiError['code'],
    message: string,
    status = 0,
    details: Record<string, unknown> = {},
    body: Record<string, unknown> = {},
  ) {
    super(message)
    this.name = 'ApiError'
    this.code = code
    this.status = status
    this.details = details
    this.body = body
  }
}

/** What a 409 carries. */
export interface MergeField {
  path: string
  base: unknown
  mine: unknown
  theirs: unknown
  kind: 'auto' | 'clash'
}

export interface Conflict {
  current: Contact | null
  current_etag: string
  submitted: Record<string, unknown>
  fields: MergeField[]
  /** True when nothing is actually in contention, so the interface can retry
   *  without ever showing a dialog. */
  auto: boolean
  base_available: boolean
  action_hint?: string
}

export function conflictOf(failure: ApiError): Conflict | null {
  if (failure.code !== 'conflict') return null
  const body = failure.body
  return {
    current: (body.current as Contact) ?? null,
    current_etag: String(body.current_etag ?? ''),
    submitted: (body.submitted as Record<string, unknown>) ?? {},
    fields: (body.fields as MergeField[]) ?? [],
    auto: body.auto === true,
    base_available: body.base_available === true,
    action_hint: body.action_hint as string | undefined,
  }
}

/** The CSRF token, held here so every caller sends it without remembering to.
 *
 * It is not a secret kept from the page; it is a value a *different* origin
 * cannot read, which is the whole mechanism. app/security.py describes the
 * two further layers behind it. */
let csrfToken = ''

export function setCsrfToken(token: string): void {
  csrfToken = token
}

/** Called when the server says the session is over, so the interface can show
 *  the sign-in screen without every caller having to check. */
let onUnauthenticated: () => void = () => {}

export function setUnauthenticatedHandler(handler: () => void): void {
  onUnauthenticated = handler
}

interface Options {
  method?: string
  body?: unknown
  /** Sent as If-Match. A write without one is refused by the server with 428
   *  rather than being allowed to overwrite whatever is there now. */
  etag?: string
  signal?: AbortSignal
}

async function request<T>(path: string, options: Options = {}): Promise<T> {
  const method = options.method ?? 'GET'
  const headers: Record<string, string> = { Accept: 'application/json' }

  if (options.body !== undefined) headers['Content-Type'] = 'application/json'
  if (UNSAFE.has(method)) headers['X-CSRF-Token'] = csrfToken
  if (options.etag) headers['If-Match'] = options.etag

  let response: Response
  try {
    response = await fetch(BASE + path, {
      method,
      headers,
      // Same origin, so the session cookie rides along and nothing else does.
      credentials: 'same-origin',
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
      signal: options.signal,
    })
  } catch (failure) {
    if (failure instanceof DOMException && failure.name === 'AbortError') throw failure
    throw new ApiError('offline', 'The request did not reach the server.')
  }

  if (response.status === 204) return undefined as T
  if (response.status === 304) throw new ApiError('not_found', 'Not modified', 304)

  const payload = await readJson(response)

  if (!response.ok) {
    const code = (payload?.error as ErrorCode) ?? 'unknown'
    if (code === 'unauthenticated') onUnauthenticated()
    throw new ApiError(
      code,
      typeof payload?.message === 'string' ? payload.message : response.statusText,
      response.status,
      (payload?.details as Record<string, unknown>) ?? {},
      payload ?? {},
    )
  }

  return payload as T
}

async function readJson(response: Response): Promise<Record<string, unknown> | null> {
  const type = response.headers.get('Content-Type') ?? ''
  if (!type.includes('application/json')) return null
  try {
    return (await response.json()) as Record<string, unknown>
  } catch {
    return null
  }
}

/** A multipart request. Deliberately not routed through `request`, which
 *  sets a JSON content type: the browser must choose the multipart boundary
 *  itself, so no Content-Type is set here at all. */
async function send<T>(path: string, form: FormData, method: string,
                       etag?: string): Promise<T> {
  const headers: Record<string, string> = {
    Accept: 'application/json',
    'X-CSRF-Token': csrfToken,
  }
  if (etag) headers['If-Match'] = etag

  let response: Response
  try {
    response = await fetch(BASE + path, {
      method,
      headers,
      credentials: 'same-origin',
      body: form,
    })
  } catch {
    throw new ApiError('offline', 'The request did not reach the server.')
  }

  if (response.status === 204) return undefined as T
  const payload = await readJson(response)
  if (!response.ok) {
    const code = (payload?.error as ErrorCode) ?? 'unknown'
    if (code === 'unauthenticated') onUnauthenticated()
    throw new ApiError(code, String(payload?.message ?? response.statusText),
                       response.status,
                       (payload?.details as Record<string, unknown>) ?? {},
                       payload ?? {})
  }
  return payload as T
}

/** A conditional multipart PUT, which is what replacing a photo is. */
async function upload<T>(path: string, form: FormData, etag: string): Promise<T> {
  return send<T>(path, form, 'PUT', etag)
}

function query(params: Record<string, string | undefined>): string {
  const pairs = Object.entries(params).filter(([, value]) => value !== undefined)
  if (pairs.length === 0) return ''
  return '?' + new URLSearchParams(pairs as [string, string][]).toString()
}

export const api = {
  signIn: (username: string, password: string) =>
    request<Session>('/session', {
      method: 'POST',
      body: { username, password },
    }),

  session: () => request<Session>('/session'),

  signOut: () => request<void>('/session', { method: 'DELETE' }),

  books: () => request<{ books: Book[]; scope: string }>('/books'),

  refreshBooks: () =>
    request<{ books: Book[]; scope: string }>('/books/refresh', {
      method: 'POST',
      body: {},
    }),

  sync: () => request<SyncState>('/sync'),

  contacts: (bookId: string, options: { sort?: SortOrder; q?: string } = {}) =>
    request<ContactIndex>(
      `/books/${encodeURIComponent(bookId)}/contacts` +
        query({ sort: options.sort, q: options.q || undefined }),
    ),

  contact: (bookId: string, filename: string) =>
    request<Contact>(
      `/books/${encodeURIComponent(bookId)}/contacts/${encodeURIComponent(filename)}`,
    ),

  createContact: (bookId: string, draft: ContactDraft) =>
    request<Contact>(`/books/${encodeURIComponent(bookId)}/contacts`, {
      method: 'POST',
      body: draft,
    }),

  /** Only what changed. A field the draft does not mention is left alone by
   *  the server, which is why this sends a patch rather than a whole card. */
  updateContact: (bookId: string, filename: string, patch: ContactDraft, etag: string) =>
    request<Contact>(
      `/books/${encodeURIComponent(bookId)}/contacts/${encodeURIComponent(filename)}`,
      { method: 'PATCH', body: patch, etag },
    ),

  /** Multipart, because an image is not JSON. The CSRF header still applies,
   *  and it is what stands between this and a cross-site upload. */
  setPhoto: (bookId: string, filename: string, photo: Blob, etag: string) => {
    const form = new FormData()
    form.append('photo', photo, 'photo.jpg')
    return upload<Contact>(
      `/books/${encodeURIComponent(bookId)}/contacts/${encodeURIComponent(filename)}/photo`,
      form,
      etag,
    )
  },

  removePhoto: (bookId: string, filename: string, etag: string) =>
    request<Contact>(
      `/books/${encodeURIComponent(bookId)}/contacts/${encodeURIComponent(filename)}/photo`,
      { method: 'DELETE', etag },
    ),

  deleteContact: (bookId: string, filename: string, etag: string) =>
    request<void>(
      `/books/${encodeURIComponent(bookId)}/contacts/${encodeURIComponent(filename)}`,
      { method: 'DELETE', etag },
    ),

  createBook: (display_name: string, color?: string) =>
    request<Book>('/books', { method: 'POST', body: { display_name, color } }),

  renameBook: (bookId: string, patch: { display_name?: string; color?: string }) =>
    request<Book>(`/books/${encodeURIComponent(bookId)}`, {
      method: 'PATCH',
      body: patch,
    }),

  /** confirm_count is the guard: the caller says how many contacts it
   *  believed were inside, and a book that has changed since refuses. */
  deleteBook: (bookId: string, confirmCount: number) =>
    request<void>(
      `/books/${encodeURIComponent(bookId)}?confirm_count=${confirmCount}`,
      { method: 'DELETE' },
    ),

  groups: (bookId: string) =>
    request<{ groups: Group[] }>(`/books/${encodeURIComponent(bookId)}/groups`),

  createGroup: (bookId: string, name: string, member_uids: string[] = []) =>
    request<Group>(`/books/${encodeURIComponent(bookId)}/groups`, {
      method: 'POST',
      body: { name, member_uids },
    }),

  changeGroup: (
    bookId: string,
    filename: string,
    patch: {
      name?: string
      add_member_uids?: string[]
      remove_member_uids?: string[]
    },
    etag: string,
  ) =>
    request<Contact>(
      `/books/${encodeURIComponent(bookId)}/groups/${encodeURIComponent(filename)}`,
      { method: 'PATCH', body: patch, etag },
    ),

  categories: (bookId: string) =>
    request<{ categories: { name: string; count: number }[] }>(
      `/books/${encodeURIComponent(bookId)}/categories`,
    ),

  setFavourite: (bookId: string, filename: string, favourite: boolean, etag: string) =>
    request<Contact>(
      `/books/${encodeURIComponent(bookId)}/contacts/${encodeURIComponent(filename)}/favourite`,
      { method: 'PUT', body: { favourite }, etag },
    ),

  moveContact: (bookId: string, filename: string, target: string, etag: string) =>
    request<MoveResult>(
      `/books/${encodeURIComponent(bookId)}/contacts/${encodeURIComponent(filename)}/move`,
      { method: 'POST', body: { target_book_id: target }, etag },
    ),

  exportUrl: (bookId: string) =>
    `${BASE}/books/${encodeURIComponent(bookId)}/export`,

  previewImport: (bookId: string, file: File) => {
    const form = new FormData()
    form.append('vcf', file, file.name)
    return send<ImportPreview>(
      `/books/${encodeURIComponent(bookId)}/import/preview`, form, 'POST')
  },

  importInto: (bookId: string, file: File) => {
    const form = new FormData()
    form.append('vcf', file, file.name)
    return send<ImportResult>(
      `/books/${encodeURIComponent(bookId)}/import`, form, 'POST')
  },

  health: () => request<Health>('/health'),
}
