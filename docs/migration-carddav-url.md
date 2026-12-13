# CARDDAV_URL now names the user root

GUIVCard used to address exactly one address book, the one `CARDDAV_URL`
pointed at. It now discovers every address book the account has, so the
variable names the **user root** instead of a single collection.

```diff
- CARDDAV_URL=http://radicale:5232/{username}/contacts/
+ CARDDAV_URL=http://radicale:5232/{username}/
```

## You do not have to change anything immediately

The old value keeps working. Discovery starts with a `PROPFIND` on whatever
you configured, and a CardDAV collection still reports
`current-user-principal`, so the chain continues from there and finds the whole
principal anyway.

What that means in practice is that **you may see more address books than
before**, which is usually the point of the upgrade but should not arrive as a
surprise. GUIVCard says so in its log the first time an account signs in:

```
CARDDAV_URL points at an address book collection. GUIVCard now discovers the
whole principal (3 book(s) found). Set CARDDAV_URL to the user root, or
CARDDAV_SCOPE=single, to pin the old behaviour.
```

## If you want exactly one address book

Set `CARDDAV_SCOPE=single` and leave `CARDDAV_URL` pointing at the collection.
That pins it: one book in the sidebar, and creating or deleting an address book
is refused. This is also the escape hatch if discovery misbehaves against your
server — it needs nothing from the server beyond what GUIVCard 2.x needed.

In `docker-compose.yml`:

```yaml
    environment:
      CARDDAV_URL: "http://radicale:5232/{username}/contacts/"
      CARDDAV_SCOPE: "single"
```

Both lines must be in the `environment:` section. Docker passes the container
only the variables listed there, so a `CARDDAV_SCOPE` set only in a `.env`
file is ignored. To check it was applied, `docker compose logs app` must show
`CardDAV scope=single`.

## What discovery asks for, and what it does without

Three requests: the configured root, then the principal if the first did not
report the home set, then a `Depth: 1` listing of the home set.

`resourcetype` is the only property discovery depends on. Everything else has
a fallback, and the rule that matters is that a **missing property never
narrows what you can do**:

| Property | Missing means |
|---|---|
| `current-user-principal` | the configured path is used, and the reason is logged |
| `addressbook-home-set` | the principal is treated as the home — Radicale collapses the two |
| `displayname` | the book is named after its description, else its path segment |
| `getctag` | every list request re-reads the book; correct, just chattier |
| `sync-token` | a token is obtained from an empty `sync-collection` instead |
| `supported-report-set` | sync is probed rather than assumed absent |
| `current-user-privilege-set` | write access is **unknown**, not denied. The edit controls stay, and the first 403 reports itself |
| `calendar-color` | no colour; the interface keeps one locally instead |
| `max-resource-size` | an oversized photo is reported by the server's 413 instead of being pre-rejected |

## Seeing what your server actually answered

`GET /api/health` reports the discovery chain — the principal and home paths
it settled on, how many books it found, and the reasons behind any fallback.
It carries paths and reasons only, never a credential. That output is what to
include in a bug report.

## Also new

| Variable | Default | What it does |
|---|---|---|
| `CARDDAV_SCOPE` | `discover` | `single` pins the configured collection |
| `CARDDAV_AUTH` | `auto` | `basic` or `bearer` to skip the probe. `auto` sends Basic and reads `WWW-Authenticate` on a 401 before trying a bearer token |
| `CARDDAV_TIMEOUT` | `60` | Seconds to wait for the CardDAV server |
| `FAVOURITE_CATEGORY` | `Favorites` | The `CATEGORIES` value a starred contact carries |
| `CARD_CACHE_MB` | `128` | Bound on the in-process cache of parsed cards |

## The one thing that did not change

Credentials. GUIVCard still authenticates every session against the CardDAV
server itself, still keeps the credential in the server process rather than in
the browser, and still has no user database of its own.
