"""Applying the editor's fields onto a card, in place.

Moved from app/app.py unchanged.

Writes go through vobject rather than string concatenation, for two reasons.

It escapes values per RFC 6350 — the semicolon included, which hand-rolled
escaping missed, so an organization or note containing one no longer breaks
the field structure.

More importantly, an edit applies the form's fields *onto the card the server
returned*, instead of rebuilding a card from the handful of fields the editor
shows. Everything else survives: additional e-mails and phone numbers, TYPE
parameters (home/work/cell), CATEGORIES and group memberships, NICKNAME,
TITLE, ROLE, IMPP, custom X-* properties — all of it used to be destroyed the
first time a contact was saved from this UI.

The contract every caller depends on, and which the round-trip suite pins:
a key present in `data` is applied, a key absent from `data` leaves that
property exactly as it was parsed.
"""

from datetime import datetime, timezone
from typing import Dict, List, Tuple

import vobject

from .birthday import APPLE_OMIT_YEAR
from .groups import apply_categories, apply_members
from .labels import sync_label
from .photo import normalize_photo
from .values import first_line as _first


def _set_text(vobj, name: str, value: str) -> None:
    """Set the first instance of a text property; an empty value removes it.

    Only the first instance is touched. The editor shows one e-mail address and
    one phone number, so a card holding several keeps the rest.
    """
    line = _first(vobj, name)
    if value:
        if line is None:
            line = vobj.add(name)
        line.value = value
    elif line is not None:
        vobj.remove(line)


# The TYPE tokens the editor's dropdowns own. Any other token on a property —
# INTERNET, PREF, VOICE, and whatever a client invented — is left alone, so
# choosing "Work" in the UI does not quietly drop TYPE=PREF.
MANAGED_EMAIL_TYPES = ('HOME', 'WORK', 'OTHER')
MANAGED_TEL_TYPES = ('CELL', 'HOME', 'WORK', 'FAX', 'PAGER', 'OTHER')


def read_type(line, managed: Tuple[str, ...]) -> str:
    """The first TYPE token the editor manages, or '' if the line has none."""
    for token in line.params.get('TYPE', []):
        if token.upper() in managed:
            return token.upper()
    return ''


def write_type(line, chosen: str, managed: Tuple[str, ...]) -> None:
    """Replace the managed TYPE token, keeping every other one."""
    kept = [token for token in line.params.get('TYPE', []) if token.upper() not in managed]
    tokens = kept + ([chosen] if chosen else [])
    if tokens:
        line.params['TYPE'] = tokens
    else:
        line.params.pop('TYPE', None)


def _set_typed_list(vobj, name: str, entries: List[dict], managed: Tuple[str, ...]) -> None:
    """Apply a list of {value, type} onto a multi-valued property.

    Existing lines are reused in order rather than recreated, so parameters
    the editor does not manage stay on the line they belong to. Lines past the
    end of the submitted list are removed, which is how a deleted row works.
    """
    kept = [entry for entry in entries if entry.get('value')]
    existing = list(vobj.contents.get(name, []))

    for index, entry in enumerate(kept):
        if index < len(existing):
            line = existing[index]
        else:
            line = vobj.add(name)
        line.value = entry['value']
        write_type(line, entry.get('type', ''), managed)
        # A card written by an Apple device may carry the kind in a grouped
        # X-ABLabel rather than in TYPE. Writing TYPE past it would leave the
        # line with two disagreeing answers, so the label follows.
        sync_label(vobj, line, entry.get('type', ''))

    for line in existing[len(kept):]:
        vobj.remove(line)


def apply_contact_fields(vobj, data: Dict) -> None:
    """Apply the editor's fields onto a parsed card, in place.

    A key present in `data` is applied; a key absent from it leaves that
    property exactly as the card held it. That is what lets the interface send
    only what changed: editing a note must not be a reason to touch a phone
    number, let alone remove one.

    An empty value is not an absent one. {'NOTE': ''} removes the note, while
    a payload with no NOTE key at all leaves it where it is. The difference is
    the whole mechanism, and it is why this reads `in data` rather than
    `data.get(..., '')`.

    Any property the editor does not own is left exactly as it was parsed,
    whatever is in `data`.
    """
    if 'FN' in data:
        fn = (data['FN'] or '').strip()
        if not fn:
            raise ValueError("A first name is required.")
        _set_text(vobj, 'fn', fn)

    # N: only the family and given components are edited, so a prefix, suffix
    # or middle name already on the card is kept. Either component on its own
    # is enough of a reason to touch the line; neither leaves it untouched.
    if 'FIRST_NAME' in data or 'LAST_NAME' in data:
        name_line = _first(vobj, 'n')
        if name_line is None:
            name_line = vobj.add('n')
        if not isinstance(name_line.value, vobject.vcard.Name):
            name_line.value = vobject.vcard.Name()
            name_line.isNative = True
        if 'LAST_NAME' in data:
            name_line.value.family = data['LAST_NAME'] or ''
        if 'FIRST_NAME' in data:
            name_line.value.given = data['FIRST_NAME'] or ''

    # ORG is a list of organization and sub-unit components; only the first is
    # editable, so any sub-unit survives.
    if 'ORG' in data:
        org = data['ORG'] or ''
        org_line = _first(vobj, 'org')
        if org:
            if org_line is None:
                org_line = vobj.add('org')
            if isinstance(org_line.value, list) and org_line.value:
                org_line.value[0] = org
            else:
                org_line.value = [org]
                org_line.isNative = True
        elif org_line is not None:
            vobj.remove(org_line)

    if 'EMAILS' in data:
        _set_typed_list(vobj, 'email', data['EMAILS'] or [], MANAGED_EMAIL_TYPES)
    if 'TELS' in data:
        _set_typed_list(vobj, 'tel', data['TELS'] or [], MANAGED_TEL_TYPES)
    if 'URL' in data:
        _set_text(vobj, 'url', data['URL'] or '')

    # A year-less birthday keeps the form the card already used, so a card
    # written by an Apple device stays readable to Apple devices. _set_text
    # assigns to the existing line, which carries X-APPLE-OMIT-YEAR along.
    if 'BDAY' in data:
        bday = data['BDAY'] or ''
        bday_line = _first(vobj, 'bday')
        if bday_line is not None:
            was_apple = (
                'X-APPLE-OMIT-YEAR' in bday_line.params
                or str(bday_line.value).strip().startswith(APPLE_OMIT_YEAR)
            )
            if bday.startswith('--') and was_apple:
                bday = f"{APPLE_OMIT_YEAR}-{bday[2:4]}-{bday[4:6]}"
            elif not bday.startswith('--'):
                # The user supplied a real year; the marker no longer applies.
                bday_line.params.pop('X-APPLE-OMIT-YEAR', None)
        _set_text(vobj, 'bday', bday)

    if 'NOTE' in data:
        _set_text(vobj, 'note', data['NOTE'] or '')

    # ADR: the form edits four of the seven components. The post box, extended
    # address and region stay as they were.
    if 'ADR' in data:
        adr = data['ADR'] or {}
        adr_line = _first(vobj, 'adr')
        if any(adr.values()):
            if adr_line is None:
                adr_line = vobj.add('adr')
            if not isinstance(adr_line.value, vobject.vcard.Address):
                adr_line.value = vobject.vcard.Address()
                adr_line.isNative = True
            adr_line.value.street = adr.get('street', '')
            adr_line.value.city = adr.get('city', '')
            adr_line.value.code = adr.get('postal', '')
            adr_line.value.country = adr.get('country', '')
        elif adr_line is not None:
            vobj.remove(adr_line)

    if 'CATEGORIES' in data:
        apply_categories(vobj, data['CATEGORIES'] or [])

    if 'MEMBERS' in data:
        apply_members(vobj, data['MEMBERS'] or [])

    # PHOTO is replaced only when a new file was uploaded, so an existing photo
    # is never re-encoded or dropped by an edit that did not concern it.
    photo = data.get('PHOTO')
    if isinstance(photo, bytes) and photo:
        normalized, vcard_type, _mime = normalize_photo(photo)
        photo_line = _first(vobj, 'photo')
        if photo_line is None:
            photo_line = vobj.add('photo')
        photo_line.value = normalized
        photo_line.encoding_param = 'B'
        photo_line.type_param = vcard_type
        photo_line.encoded = False
    elif data.get('REMOVE_PHOTO'):
        photo_line = _first(vobj, 'photo')
        if photo_line is not None:
            vobj.remove(photo_line)

    # RFC 6350 6.7.4: REV marks the card's last change, so other clients can
    # tell this version is the newer one.
    _set_text(vobj, 'rev', datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ'))
