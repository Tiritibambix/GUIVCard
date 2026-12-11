# Compatibility

What has actually been checked, and what has not. An entry without evidence is
a gap, not a claim — the point of this file is that the gaps stay visible.

Update it whenever something is verified, with the date and the versions used.

## CardDAV servers

| Server | Evidence | Limits |
|---|---|---|
| Radicale | **Verified.** `tests/integration/` runs the real application against a real Radicale on every CI run and gates the image. Last checked on 2026-12-11 with Radicale 3.9.2 and Python 3.11. | Nothing is claimed about every version or configuration. |
| Baïkal | **Not verified.** Expected to work: the application speaks RFC 6352, and Baïkal is the other common choice. | Discovery for an installation under a path has not been tried. Baïkal can serve a stored 4.0 card as 3.0. |
| Xandikos | **Not verified.** | |
| Nextcloud | **Not verified.** | Its groups are `CATEGORIES` per contact rather than group cards, so GUIVCard's group cards will not appear there as groups. Labels will. |

### What Radicale was observed to do

These were uncertainties in the plan. They are now answered, against a real
server:

| Question | Answer |
|---|---|
| Does it report `current-user-principal` and `addressbook-home-set`? | Yes, from the first PROPFIND on the user root. |
| Does it support `sync-collection`? | Yes. It reports it in `supported-report-set` and answers deltas. |
| Does it honour `If-Match` on a PUT? | Yes. A stale ETag answers 412 and the stored card is untouched. |
| Does it accept extended MKCOL? | Yes, with `resourcetype` and `displayname`. |
| Does it store `calendar-color` on an *address book*? | **Yes.** This was expected to be calendar-only; it is not, and the colour round-trips. |
| Does it accept PROPPATCH of `displayname`? | Yes, and the collection's path is unchanged, so a rename costs no client its sync state. |
| What does it do with a card it cannot parse? | It **skips it entirely** — see "Known gaps". |
| What does a `getctag` or `sync-token` PROPFIND cost? | **A walk of the whole collection, each.** About 165 ms per property on a 600-card book, on a local disk, and it grows with the book. So GUIVCard asks for the ctag alone to find out whether anything changed, asks for the token only just before a full read, and never asks at all to open a contact. |
| Does its built-in server keep connections open? | **No.** It answers HTTP/1.0 and closes each connection. GUIVCard keeps a shared pool of connections, which only pays off behind a reverse proxy speaking HTTP/1.1 — the usual HTTPS setup, and the one where a new connection costs a TLS handshake. |

## Synced clients

GUIVCard edits the contacts your other devices sync, so what those devices
write matters as much as what the server stores.

| Client | Evidence |
|---|---|
| DAVx⁵ on Android | **Not verified on a device.** Cards in its style — `urn:uuid:` file names, grouped labels, `urn:uuid:` group members — are covered by the tests. |
| Apple Contacts / iOS | **Not verified on a device.** Three of its conventions are handled and tested: year-less birthdays (`1604` with `X-APPLE-OMIT-YEAR`), grouped `X-ABLabel` properties, and `X-ADDRESSBOOKSERVER-KIND:group` membership. |
| Thunderbird | **Not verified.** |
| Google Contacts | **Not verified on a device.** It ignores a photo's EXIF orientation, which is why uploads are straightened before being stored. |

## What the tests cover

386 Python tests, 18 of them against a real Radicale, and 16 in the
browser bundle. The ones worth
naming:

- **Preservation.** A save applies the editor's fields onto the card the
  server returned, so `NICKNAME`, `TITLE`, `ROLE`, `IMPP`, `X-*`, unmanaged
  `TYPE` tokens, `N`/`ADR`/`ORG` sub-components and group membership all
  survive. The integration suite proves this against Radicale's own disk.
- **Absence is not emptiness.** A field the interface does not mention is left
  exactly as the card held it; an empty value removes the property. Both halves
  are asserted, because getting them backwards deletes data silently.
- **Conditional writes.** No unconditional write exists. A missing `If-Match`
  is refused with 428, a lost race answers 409 with the server's version and
  the edit intact, and a vanished card answers 410.
- **Apple grouped labels** are read as the kind of the line they belong to, and
  kept in step when that kind is changed.
- **Photos** are decoded, straightened, stripped of EXIF and bounded on the
  server, whatever the browser sent. Proven by reading the bytes back off
  Radicale's disk and looking for the camera's name.
- **A linked photo** (`PHOTO;VALUE=uri`) is reported and never fetched, by
  either side.
- **Group cards** keep their own spelling — Apple stays Apple, RFC stays RFC —
  and a member this address book cannot resolve is counted, never dropped.
- **URLs on a card** are linked only for `http(s)`, `mailto:` and `tel:`.
  `javascript:` is shown as text.
- **Sorting** folds accents, so Élodie files under E.
- **Cost, counted.** Opening a contact asks the server nothing. One card
  changed elsewhere costs one card fetched, not the book — counted against
  Radicale itself, since a fake that never reported a sync token on PROPFIND
  is exactly what once hid a cache that re-read the whole book on every
  change.

## Known gaps

- **Radicale skips a card it cannot parse**, which means GUIVCard never sees
  it. The "could not be read" count therefore reports only cards the *server*
  served and *this application* could not read, not everything that is wrong in
  the collection. Nothing is lost — the card stays on disk — but nothing points
  at it either.
- **No offline mode.** Closing the tab loses nothing, because nothing is held
  locally, but there is no queue for a change made with no connection.
- **No sharing.** Radicale's rights live in its configuration file, so there is
  no per-book sharing to offer.
- **Groups are not shown as a filter yet.** They are read, created and edited;
  the contact list does not yet filter by one.
- **The merge is field-level, not value-level.** Keeping "yours" for a list of
  phone numbers keeps your whole list, not a union of both.
- **Import skips rather than merges.** A card whose UID is already present is
  left alone: overwriting somebody's contact with a stale copy out of a file is
  worse than doing nothing, and a bulk operation has no sensible place to ask.
- **Accessibility has not been audited** with a screen reader or an automated
  checker. Dialogs do trap focus and return it, which the page this replaced
  did not.

## Browsers

Developed against current Chrome and Firefox. The interface is a React bundle
targeting ES2022, so anything from roughly 2022 onwards. **Not verified on
Safari.**
