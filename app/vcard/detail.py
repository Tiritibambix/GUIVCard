"""Everything a card holds that the editor does not own.

Moved from app/app.py unchanged, apart from one addition: each entry now also
carries the property name it came from, so the interface can translate the
label instead of being handed English assembled here.
"""

import logging
from typing import List

from .values import first_line as _first, flatten_value

logger = logging.getLogger('guivcard.detail')

# Properties the detail view renders in a place of their own, so they must not
# be repeated under "other fields". REV is bookkeeping, and X-APPLE-OMIT-YEAR
# modifies BDAY rather than being a field in its own right.
DETAIL_SHOWN_PROPERTIES = frozenset({
    'version', 'prodid', 'uid', 'fn', 'n', 'org', 'email', 'tel', 'adr',
    'url', 'bday', 'note', 'rev', 'x-apple-omit-year',
    # Read in their own right: CATEGORIES is the label mechanism and KIND is
    # what distinguishes a group card from a person.
    'categories', 'kind',
    # A grouped X-ABLabel is how an Apple device says a number is a home
    # number. It is read as the kind of the line it belongs to, so listing it
    # here as well would show 'Bureau' twice: once as a phone's kind and once
    # as a field of its own. It is still preserved on save, like any property
    # the editor does not own.
    'x-ablabel',
})

# Payloads that a list of text cannot usefully show.
DETAIL_BINARY_PROPERTIES = frozenset({'photo', 'logo', 'sound', 'key'})

# Readable names for what a card commonly carries beyond the fields the editor
# manages. Anything missing here is shown under its own upper-case name, so an
# X-* extension stays recognisable instead of being renamed or hidden.
#
# These are a fallback only: every entry also reports its property name, and
# the interface translates that. A label assembled here could never be.
DETAIL_LABELS = {
    'nickname': 'Nickname',
    'title': 'Job title',
    'role': 'Role',
    'impp': 'Instant messaging',
    'categories': 'Categories',
    'geo': 'Coordinates',
    'tz': 'Time zone',
    'lang': 'Language',
    'anniversary': 'Anniversary',
    'related': 'Related',
    'member': 'Group member',
    'source': 'Source',
    'kind': 'Kind',
    'gender': 'Gender',
    'x-phonetic-first-name': 'Phonetic first name',
    'x-phonetic-last-name': 'Phonetic last name',
}

# The TYPE tokens shown beside an address. The editor does not manage them, so
# this list only decides which one is worth labelling in the detail view.
ADR_DISPLAY_TYPES = ('HOME', 'WORK', 'OTHER')

# Any synced device can write these values, so they are bounded before being
# embedded in the page.
EXTRA_VALUE_MAX = 300
EXTRA_MAX_ENTRIES = 40

#: Pseudo-property names for the structured components the editor does not
#: expose. They belong to a structured value, so they never appear as
#: properties of their own, but the interface still needs a key to translate.
COMPONENT_PROPERTIES = (
    ('n.prefix', 'prefix', 'Name prefix'),
    ('n.additional', 'additional', 'Middle name'),
    ('n.suffix', 'suffix', 'Name suffix'),
)


def card_extra_fields(vobj) -> List[dict]:
    """Everything on a card that the detail view does not show elsewhere.

    The editor cannot write these, but a save keeps every one of them. Showing
    them is the only way a person can tell they are still there.
    """
    extra: List[dict] = []

    def add(prop: str, label: str, value: str, index: int = 0,
            editable: bool = False) -> None:
        text = value.strip()
        if not text or len(extra) >= EXTRA_MAX_ENTRIES:
            return
        truncated = len(text) > EXTRA_VALUE_MAX
        if truncated:
            text = text[:EXTRA_VALUE_MAX].rstrip() + '…'
        extra.append({
            'property': prop, 'label': label, 'value': text,
            'truncated': truncated,
            # Which instance of that property this is, so the editor can
            # change or remove one of three X-FOO lines and leave the others.
            'index': index,
            # A component of a structured value is shown here but edited in
            # its own field, so it is not offered as a line to delete.
            'editable': editable and not truncated,
        })

    # The components of N and ORG used to be listed here, because the editor
    # had nowhere to show them. It has fields for all of them now, so listing
    # them here as well would show each one twice.

    for name, lines in sorted(vobj.contents.items()):
        if name in DETAIL_SHOWN_PROPERTIES or name in DETAIL_BINARY_PROPERTIES:
            continue
        label = DETAIL_LABELS.get(name, name.upper())
        for position, line in enumerate(lines):
            try:
                # Only a plain text value is offered for editing: rewriting a
                # structured or binary one from a single input would be a way
                # to corrupt it, not a way to tidy it.
                add(name, label, flatten_value(line.value), index=position,
                    editable=isinstance(line.value, str))
            except Exception:
                continue

    return extra
