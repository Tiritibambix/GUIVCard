# Credits

## SilentSuite

The interface's shape — the two-pane master/detail, the address-book panel
whose colour swatch doubles as a visibility control, the debounced search with
a local mirror, the four distinct empty states, the reserved height under a
form's first error, the avatar that refuses to load a photo from another host —
was arrived at by studying the contacts part of
[SilentSuite](https://github.com/silent-suite/silentsuite).

**No SilentSuite code is used here, in any form.** Nothing was copied, adapted,
translated or transcribed. SilentSuite is licensed under the **AGPL-3.0-only**;
GUIVCard is **GPL-3.0-only**, and reusing their code would have meant
relicensing this whole project, with the network-use clause that comes with it.
So their work was read the way one reads a good building before designing
another: for what it gets right and why.

The dark palette in `web/src/styles/tokens.css` carries over their values.
Eight of its thirteen tokens hold a number of theirs: the blue-black page and
the surface above it, the cool grey text, the muted grey, the rule, the
emerald accent, the darker emerald that can carry white text, and the red.
The other five — the second surface, the second rule, the third grey, the
success green and the amber — are ours, as are the names, the roles and the
light-theme intent. No stylesheet, class or component came with them.

Where a value is theirs, so is the reasoning behind it: their own comment
explains that the darker emerald exists because the bright one cannot carry
white text, which is why `--accent-strong` exists here too.

Their test suites were also useful as a description of the vCard format's
behaviour in the wild — Apple's year-less birthdays, grouped `X-ABLabel`
properties, quoted-printable continuations that precede vCard unfolding. Those
are facts about an interchange format, not expressions of anyone's code, and
GUIVCard's handling of them is its own, with its own tests.

Where GUIVCard deliberately differs:

- A contact has its own URL, so it can be reloaded, bookmarked and sent to
  someone. SilentSuite keeps the selection in a variable, and reloading loses
  it.
- The search reaches address components, extended fields and labels, not just
  name, organisation, e-mail and phone.
- An edit is an explicit form with Save and Cancel, rather than fields that
  write themselves on blur. CardDAV has no per-field write, so blur-saving
  means a read and a whole-card write per field.
- A contact can be moved between address books.
- A conflict offers a field-by-field merge, and settles itself when nothing is
  actually in contention.
- Group cards (`KIND:group` and Apple's `X-ADDRESSBOOKSERVER-KIND`) are read
  and written. SilentSuite has no notion of a vCard group at all.
- The interface is translated. SilentSuite's contacts screen is English in the
  source.
- The accent is never a data colour. SilentSuite hashes a contact's name into a
  palette that includes their own emerald, so a contact can be the colour of a
  selected row. Here the avatar and address-book palette
  (`web/src/lib/palette.ts`) has no green in it at all, and every colour in it
  carries white initials at 4.5:1.

## Libraries

Runtime dependencies, with their licences:

| Library | Licence | What it does here |
|---|---|---|
| Flask, Werkzeug | BSD-3-Clause | The HTTP layer |
| gunicorn | MIT | The production server |
| requests | Apache-2.0 | Every CardDAV call |
| vobject | Apache-2.0 | Reading and writing vCard |
| Pillow | MIT-CMU | Decoding, straightening, stripping and bounding photos |
| React, React DOM | MIT | The interface |
| Vite | MIT | Building it |
| Tailwind CSS | MIT | Its styling |
| zustand | MIT | Its state |
| i18next, react-i18next | MIT | Its translations |
| lucide-react | ISC | Its icons |
| react-easy-crop | MIT | Framing a photo |
| DM Sans, DM Serif Display | SIL Open Font Licence 1.1 | Its typefaces, self-hosted |

All of these are compatible with GPL-3.0.
