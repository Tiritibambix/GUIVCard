"""Telling a conflict apart from a collision.

When a write loses its race, two things may have happened. Either the server's
copy changed in places the person did not touch — a phone synced from a device,
a REV bumped — in which case there is nothing to ask: their edit applies on top
and the save goes through. Or both sides changed the same field to different
values, which is a question only they can answer.

Knowing which it is needs three versions: what the card looked like when they
started, what they want it to say, and what it says now. The cache keeps the
last two versions of every card so the first of those is usually available; when
it is not, the diff degrades honestly to two-way and everything that differs
counts as a question.
"""

from typing import Dict, List, Optional

from .parse import contact_from_text

#: The fields the editor owns, and therefore the only ones a conflict can be
#: about. A property this application cannot write is never in contention: it
#: survives every save on both sides.
FIELDS = (
    'display_name',
    'name.given',
    'name.family',
    'org',
    'emails',
    'phones',
    'address',
    'url',
    'birthday',
    'note',
)

#: Which payload key, if any, means the person touched a field.
PATCH_KEY = {
    'display_name': 'display_name',
    'name.given': 'name',
    'name.family': 'name',
    'org': 'org',
    'emails': 'emails',
    'phones': 'phones',
    'address': 'address',
    'url': 'url',
    'birthday': 'birthday',
    'note': 'note',
}

ADDRESS_FIELDS = ('street', 'city', 'postal', 'country')


def snapshot(text: str) -> Optional[Dict]:
    """The editable view of a card, or None if it cannot be read."""
    try:
        contact = contact_from_text(text, with_photo=False)
    except ValueError:
        return None

    first = (contact.get('addresses') or [{}])[0]
    return {
        'display_name': contact.get('name', ''),
        'name.given': contact.get('first_name', ''),
        'name.family': contact.get('last_name', ''),
        'org': contact.get('org', ''),
        'emails': [[entry['value'], entry['type']] for entry in contact['emails']],
        'phones': [[entry['value'], entry['type']] for entry in contact['phones']],
        'address': {key: first.get(key, '') for key in ADDRESS_FIELDS},
        'url': (contact.get('urls') or [''])[0],
        'birthday': contact.get('birthday', ''),
        'note': contact.get('note', ''),
    }


def _from_patch(field: str, payload: Dict):
    """What the person's payload says this field should become."""
    if field == 'display_name':
        return (payload.get('display_name') or '').strip()
    if field == 'name.given':
        return ((payload.get('name') or {}).get('given') or '').strip()
    if field == 'name.family':
        return ((payload.get('name') or {}).get('family') or '').strip()
    if field in ('emails', 'phones'):
        rows = payload.get(field) or []
        return [[(row.get('value') or '').strip(), (row.get('type') or '').upper()]
                for row in rows if (row.get('value') or '').strip()]
    if field == 'address':
        address = payload.get('address') or {}
        return {key: (address.get(key) or '').strip() for key in ADDRESS_FIELDS}
    return (payload.get(field) or '').strip()


def diff(base_text: Optional[str], payload: Dict, their_text: str) -> Dict:
    """What each side did, field by field.

    Returns {'fields': [...], 'auto': bool, 'base_available': bool}.

    `auto` is true when nothing is actually in contention, which is the case
    the interface resolves by itself: it retries the same payload against the
    version the server now holds, and the person never sees a dialog.
    """
    theirs = snapshot(their_text)
    base = snapshot(base_text) if base_text else None

    if theirs is None:
        # A card this application cannot read is never rewritten, so there is
        # nothing to merge and nothing to offer.
        return {'fields': [], 'auto': False, 'base_available': False}

    fields: List[Dict] = []
    clash = False

    for field in FIELDS:
        touched = PATCH_KEY[field] in payload
        their_value = theirs.get(field)
        base_value = base.get(field) if base else None
        mine = _from_patch(field, payload) if touched else base_value

        if base is None:
            # Two-way: without the version they started from there is no way
            # to tell who moved, so anything that differs is a question.
            if touched and mine != their_value:
                fields.append(_row(field, None, mine, their_value, 'clash'))
                clash = True
            continue

        moved_mine = touched and mine != base_value
        moved_theirs = their_value != base_value

        if not moved_mine and not moved_theirs:
            continue
        if moved_mine and moved_theirs and mine != their_value:
            fields.append(_row(field, base_value, mine, their_value, 'clash'))
            clash = True
        elif mine == their_value:
            continue
        else:
            # Only one side moved, so there is nothing to decide.
            fields.append(_row(field, base_value, mine, their_value, 'auto'))

    return {
        'fields': fields,
        'auto': bool(base) and not clash,
        'base_available': base is not None,
    }


def _row(field, base_value, mine, theirs, kind) -> Dict:
    return {'path': field, 'base': base_value, 'mine': mine,
            'theirs': theirs, 'kind': kind}
