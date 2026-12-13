<p align="center">
  <img src="static/media/guivcard-banner.png" alt="GUIVCard" width="100%">
</p>

<p align="center">
  <a href="https://hub.docker.com/r/tiritibambix/guivcard"><img src="https://img.shields.io/docker/pulls/tiritibambix/guivcard?logo=docker&logoColor=white&label=Docker%20Pulls&color=2496ED" alt="Docker Pulls"></a>
  <a href="https://hub.docker.com/r/tiritibambix/guivcard"><img src="https://img.shields.io/docker/image-size/tiritibambix/guivcard/latest?logo=docker&logoColor=white&label=Image%20Size&color=2496ED" alt="Docker Image Size"></a>
  <img src="https://img.shields.io/badge/Arch-amd64%20%7C%20arm64-informational?logo=linux&logoColor=white" alt="Architectures">
  <a href="https://github.com/Tiritibambix/GUIVCard/actions/workflows/docker-build.yml"><img src="https://github.com/Tiritibambix/GUIVCard/actions/workflows/docker-build.yml/badge.svg" alt="Build Status"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-GPL--3.0-blue.svg" alt="License"></a>
</p>

---

> ⚠️ **Security notice**
>
> This application has been vibe coded and is designed for local or trusted-network use only. Exposing it to the public internet without an additional access-control layer (reverse proxy with auth, VPN, etc.) is done at your own risk.

---

## What is GUIVCard?

A web interface for the contacts on your own [Radicale](https://radicale.org)
CardDAV server. Two panes, every address book the account has, and an editor
that keeps what it cannot show.

- **No database** — the contacts live in Radicale, not here
- **No user accounts of its own** — Radicale decides who you are
- **Multi-user and multi-book** — each account reaches only its own, and all of them
- **Nothing is lost** — a save keeps every property this interface never displays
- **Self-hosted** — a Docker image for amd64 and arm64

---

## Features

### Authentication
- Sign in with your Radicale credentials. There is no user store here: the
  same request that proves them good also discovers your address books.
- HTTP Basic or a bearer token, probed from the server's own
  `WWW-Authenticate` on a 401 unless you pin it with `CARDDAV_AUTH`.
- **Your password never reaches your browser.** It stays in this process for
  the session; the browser holds an opaque, `HttpOnly`, `SameSite=Strict`
  cookie and nothing else.
- Sessions end after 12 hours idle, 7 days at most, on sign-out, or when the
  container restarts.
- A write has to clear three bars: a token in `X-CSRF-Token`, a JSON content
  type a cross-site form cannot produce, and a same-origin `Sec-Fetch-Site`.

### Address books
- **Every address book the account has**, discovered from the principal. Show
  and hide them, give each a colour, pick which one new contacts go into.
- Create, rename and delete them. A rename is a property change, not a move,
  so no client syncing that book loses its place.
- A colour your server will not store is kept in your browser instead, and the
  interface says which it is rather than offering a picker that does nothing.
- A book the server reports as read-only is marked; one it says nothing about
  stays editable, because refusing on a guess would lock you out of your own
  contacts.

### Contacts
- Create, edit and delete, with several e-mail addresses and phone numbers,
  each with a kind, plus organisation, address, website, birthday and notes.
- **Only what changed is sent.** Editing a note does not touch a phone number,
  and a field the form never mentions is left exactly as the card held it.
- **Nothing you cannot see is lost.** A save keeps every property the editor
  does not show — `NICKNAME`, `TITLE`, `ROLE`, `IMPP`, custom `X-*` — every
  `TYPE` parameter it does not manage such as `PREF` and `INTERNET`, and the
  hidden components of `N`, `ADR` and `ORG`. They are listed under *Other
  fields on this card*, so you can see that they are still there.
- **Apple's grouped labels** are read as the kind they are, so a contact from
  an iPhone does not arrive with every number unlabelled.
- **Birthdays without a year** work in all three forms found in the wild, and
  a card keeps the one it arrived in.
- Each contact has its own URL, so it can be reloaded, bookmarked and sent to
  a colleague.

### Groups and labels
- **Labels** are the vCard `CATEGORIES` property, editable as chips. Every
  CardDAV client understands them.
- **Group cards** are read and written in both spellings — RFC 6350's
  `KIND:group` and Apple's `X-ADDRESSBOOKSERVER-KIND`. A card keeps its own;
  GUIVCard never converts one.
- A member of a group that this address book does not hold is **reported, not
  dropped**: a group spanning two books is legal.
- A star marks a favourite. It rides in `CATEGORIES`, so it reaches your other
  clients as a visible label rather than an extension most of them strip.

### Conflicts
- **No unconditional write exists.** Every change names the version it is
  replacing; one that cannot is refused rather than made safe.
- A change that loses its race comes back with the server's version, what you
  were saving, and a field-by-field account of who moved what.
- **When nothing is actually in contention it settles itself** — a phone
  synced from a device while you edited a note is not a question for anybody.
- When both sides really did change the same field, you choose, field by
  field. Keeping the server's version is not a write at all.
- A contact deleted elsewhere offers to be recreated rather than letting your
  edit evaporate.

### Photos
- Frame the photo in the browser; the server decides what is stored.
- **Metadata is stripped**, whatever was sent: the GPS coordinates of where it
  was taken, the camera model and the timestamp never reach your address book.
  The integration suite proves this by reading the bytes back off Radicale's
  own disk.
- Orientation applied, size bounded to 1024 px and 512 KB, transparency kept
  as PNG and everything else as JPEG.
- A photo the card only links to is shown as an address and **never fetched**:
  asking that host for it would tell them who is looking at whom, and when.

### Browsing
- Two panes: a scannable list, and the whole card beside it.
- Search across everything a card holds, including the fields only the detail
  view shows. It filters the copy your browser already has, so typing costs
  nothing.
- Sorting folds accents, so Élodie files under E rather than after Z.
- Four distinct states — loading, empty book, no results, no favourites — so a
  book that is still loading never looks like one that is empty.
- A change made on another device appears within thirty seconds, at the cost
  of one request that reads no contacts at all.

### Import and export
- Export writes the cards exactly as the server stored them, unparsed.
- Import tells you what it would do before it does any of it, and never
  overwrites a contact already here from a file.

### Interface
- English and French, with a CI check that refuses a catalogue missing a key.
- Dark theme, self-hosted fonts, nothing loaded from any other origin.
- Dialogs trap focus and give it back.
- Accessibility has **not** been audited with a screen reader or an automated
  checker — see [compatibility](docs/compatibility.md).

### Security headers
`default-src 'none'`, `script-src 'self'` with no nonce and no inline script,
`img-src 'self' blob:` where `blob:` is only the photo cropper's preview, and
no external origin at all. Alongside it: `X-Content-Type-Options`,
`X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`,
`Cross-Origin-Opener-Policy`, `Cross-Origin-Resource-Policy`, a
`Permissions-Policy` denying camera, microphone, geolocation, payment and USB,
and HSTS when `SECURE_COOKIES` is on. There is no CORS, and a test asserts
there never will be.

### Infrastructure
- A JSON API and a React interface, served from one origin by **gunicorn**.
  One worker with threads, because sessions and the card cache live in the
  process's memory — `app/gunicorn.conf.py` refuses to start with more.
- Three-stage Docker image: the interface is built in a Node stage, the
  compiler toolchain stays in the Python build stage, neither ships.
- Published on Docker Hub as `tiritibambix/guivcard`, for `linux/amd64` and
  `linux/arm64`.
- `pip-audit` and `npm audit` on every push.
- **The tests gate the image**, including a suite that runs the real
  application against a real Radicale.

---

## Requirements

- A running [Radicale](https://radicale.org) CardDAV server
- Docker (recommended) or Python 3.11+

---

## Quick start with Docker

**1. Copy [`docker-compose.yml`](docker-compose.yml)** from this repository. It
is complete and every line is commented. All settings go in that one file:
**no `.env` file is needed.**

**2. Edit two values in it:**

- `SECRET_KEY`: generate it once with
  `python3 -c "import secrets; print(secrets.token_hex(32))"` and paste it in.
  If you leave it empty, everyone is signed out at every restart.
- `CARDDAV_URL`: where your address books are. See the table below.

**3. Run:**

```bash
docker compose up -d
```

**4. Open** `http://YOUR_SERVER_IP:8190` and sign in with your Radicale
username and password.

### Which address books will I see?

Two settings decide it: `CARDDAV_URL` and `CARDDAV_SCOPE`. Find the row that
matches what you want:

| You want to see… | `CARDDAV_URL` | `CARDDAV_SCOPE` |
|---|---|---|
| Every address book of whoever signs in | `https://dav.example.org/{username}/` | `discover` (the default) |
| Every address book of one account | `https://dav.example.org/admin/` | `discover` (the default) |
| **Exactly one address book** | `https://dav.example.org/admin/contacts/` | **`single`** |

The third row needs **both** settings. If you set only the address book's URL,
GUIVCard goes up from it to its account and shows **every** address book of
that account. That is what `discover` does, and it is the default.

`contacts` in that URL is the address book's **folder name on the server**.
It is not always the name your apps show. Address books created by DAVx⁵ or by
Radicale's web page are often named with a random id, such as
`/admin/3f2a9c1e-7d…/`. Radicale's web page (`https://<your server>/.web/`)
shows the exact URL of each one.

In `docker-compose.yml`, the third row looks like this:

```yaml
    environment:
      SECRET_KEY: "your-64-hex-characters"
      CARDDAV_URL: "https://dav.example.org/admin/contacts/"
      CARDDAV_SCOPE: "single"
```

**To check that the settings were applied**, run `docker compose logs app`
and look for this line:

```
GUIVCard starting. CardDAV scope=single auth=auto timeout=60s
```

---

## Environment variables

Set them in the `environment:` section of `docker-compose.yml`. Docker gives
the container only the variables listed there. A variable set only in a `.env`
file never reaches GUIVCard unless `docker-compose.yml` names it, for example
`CARDDAV_SCOPE: "${CARDDAV_SCOPE}"`.

| Variable         | Required | Description                                                                                                  |
|------------------|----------|--------------------------------------------------------------------------------------------------------------|
| `SECRET_KEY`     | Yes      | Flask session signing key. Generate once and keep stable across restarts.                                    |
| `CARDDAV_URL`    | Yes      | Where your address books are, e.g. `https://dav.example.org/{username}/`. GUIVCard replaces `{username}` with the account that signs in. See [Which address books will I see?](#which-address-books-will-i-see) |
| `CARDDAV_SCOPE`  | No       | `discover` (default): every address book of the account, **even if `CARDDAV_URL` names one address book**. `single`: only the address book `CARDDAV_URL` names, as in GUIVCard 2.x; creating and deleting address books is then refused. |
| `CARDDAV_AUTH`   | No       | `auto` (default) sends HTTP Basic and reads `WWW-Authenticate` on a 401 before trying a bearer token. Set `basic` or `bearer` to skip the probe. |
| `CARDDAV_TIMEOUT`| No       | Seconds to wait for the CardDAV server. Default 60. |
| `FAVOURITE_CATEGORY` | No   | The `CATEGORIES` value a starred contact carries. Default `Favorites`, so a favourite reaches your other clients as a visible label rather than a private extension they might strip. |
| `CARD_CACHE_MB`  | No       | Bound on the in-process cache of parsed cards. Default 128. |
| `MAX_CONTENT_LENGTH_MB` | No | Largest upload accepted (imports, photos), in MB. Default 16. |
| `SECURE_COOKIES` | No       | Set to `true` to mark the session cookie `Secure` and send HSTS. Turn it on behind an HTTPS reverse proxy; leave it off for the plain-HTTP quick start, or sign-in will not work. |

## Documentation

- [Compatibility](docs/compatibility.md) — which servers and clients have actually been checked, and the known gaps. Read this before trusting the app with an address book you care about.
- [Credits](docs/credits.md) — where the interface's shape came from, and why none of its code did.
- [CARDDAV_URL migration](docs/migration-carddav-url.md) — the variable now names the user root, what discovery asks the server for, and what it does without.
- [Security policy](.github/SECURITY.md) — what is in scope and how to report a vulnerability privately.

---

## Docker Compose example

The complete file, with every setting explained, is
[`docker-compose.yml`](docker-compose.yml) at the root of this repository.

---

## Local development

```bash
git clone https://github.com/Tiritibambix/GUIVCard.git
cd GUIVCard
pip install -r app/requirements.txt pytest requests-mock radicale
export SECRET_KEY=dev CARDDAV_URL=http://localhost:5232/{username}/
python -m app.app
```

The application is a Python package, so it is started as a module and the
import root is the repository, not the `app/` directory.

The interface is a separate build. Once, or whenever it changes:

```bash
cd web && npm ci && npm run build
```

That writes the bundle into `app/static/app`, which Flask serves, so one
process serves both the interface and the API. To work on the interface
itself, run Vite beside Flask instead:

```bash
cd web && npm run dev          # http://localhost:5173
```

Vite proxies `/api` to Flask on port 5000, so the browser still sees a single
origin and the session cookie, `SameSite=Strict` and the CSRF header behave
exactly as they do in production. **This is the only supported development
setup**: a permissive CORS header added to avoid the proxy would undo every
layer that protects a write.

Run the tests. Most need no server at all; the ones in
`tests/integration/` start a real Radicale from this same environment, which
is why `radicale` is in the list above.

```bash
python -m pytest tests -q
```

```bash
cd web && npm run type-check && npm test && npm run i18n:check
```

---

## Health check

Two endpoints, which answer two different questions:

- `GET /api/health/live` asks whether the container is running. It needs no
  sign-in and never calls the CardDAV server. This is what the Docker
  healthcheck uses, so a CardDAV server that is down does not get GUIVCard
  restarted over and over.
- `GET /api/health` asks whether the signed-in account can reach its
  address books. Open it in the browser while signed in. It shows the scope in
  use (`discover` or `single`), the paths discovery found, how many address
  books it found, the error if any, and what the contact cache is using. Credentials
  never appear in it.

---

## CI / CD

| Workflow                  | Trigger                        | What it does                                                                    |
|---------------------------|--------------------------------|---------------------------------------------------------------------------------|
| `docker-build.yml`        | Push to `main`, PRs            | Audit deps, build `linux/amd64` + `linux/arm64`, push `:latest` + `:<sha>`     |
| `docker-build-test.yml`   | Manual (`workflow_dispatch`)   | Audit deps, build `linux/amd64` only, push `:test`                              |

---

## License

GPL-3.0 — see [LICENSE](LICENSE).
