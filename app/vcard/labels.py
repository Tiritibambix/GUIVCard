"""Apple's grouped labels.

iOS and macOS do not always put the kind of a phone number in a TYPE
parameter. They write a property group instead:

    item1.TEL:+33600000001
    item1.X-ABLabel:_$!<Home>!$_

and for a label with no standard equivalent:

    item2.TEL:+33100000002
    item2.X-ABLabel:Desk

GUIVCard used to read only the TYPE parameter, so every phone number and
e-mail address on a card written by an Apple device showed no kind at all. It
was worse than cosmetic: saving such a contact wrote a TYPE parameter beside
the grouped label and left the card with two disagreeing sources of truth.

So the reader falls back to the grouped label, and the writer keeps the label
in step with the dropdown rather than writing past it.
"""

import re

#: Apple wraps the labels it considers standard. A custom one is plain text.
_WRAPPED = re.compile(r'^_\$!<(?P<text>.*)>!\$_$')

LABEL_PROPERTY = 'x-ablabel'

#: Only the labels that map onto a TYPE token this application manages. A
#: label such as 'Main' or 'School' deliberately maps to nothing: inventing a
#: TYPE for it would lose the label, and the interface shows the text instead.
_TYPE_FROM_LABEL = {
    'home': 'HOME',
    'work': 'WORK',
    'other': 'OTHER',
    'mobile': 'CELL',
    'cell': 'CELL',
    'fax': 'FAX',
    'homefax': 'FAX',
    'workfax': 'FAX',
    'pager': 'PAGER',
}

#: Written back in Apple's own spelling, so an Apple device still recognises it.
_LABEL_FROM_TYPE = {
    'HOME': 'Home',
    'WORK': 'Work',
    'OTHER': 'Other',
    'CELL': 'Mobile',
    'FAX': 'Fax',
    'PAGER': 'Pager',
}


def unwrap(text: str) -> str:
    """'_$!<Home>!$_' -> 'Home'; anything else is returned as it came."""
    match = _WRAPPED.match((text or '').strip())
    return match.group('text') if match else (text or '').strip()


def wrap(text: str) -> str:
    """'Home' -> '_$!<Home>!$_', the form Apple writes for a standard label."""
    return '_$!<%s>!$_' % text


def label_map(vobj) -> dict:
    """Every property group on the card that carries a label, group -> text."""
    labels = {}
    for line in vobj.contents.get(LABEL_PROPERTY, []):
        group = getattr(line, 'group', None)
        if not group:
            continue
        try:
            text = unwrap(str(line.value))
        except Exception:
            continue
        if text:
            labels.setdefault(group, text)
    return labels


def type_from_label(text: str, managed) -> str:
    """The managed TYPE token a label stands for, or '' if it stands for none."""
    token = _TYPE_FROM_LABEL.get(unwrap(text).replace(' ', '').lower(), '')
    return token if token in managed else ''


def read_kind(line, managed, labels: dict) -> tuple:
    """The kind of one property line, as (managed TYPE token, free label).

    The TYPE parameter wins when it names something the editor manages. A
    grouped label is the fallback, and when that label has no managed
    equivalent it is reported as text so the interface can show it unchanged.
    """
    for token in line.params.get('TYPE', []):
        if token.upper() in managed:
            return token.upper(), ''

    text = labels.get(getattr(line, 'group', None) or '', '')
    if not text:
        return '', ''
    token = type_from_label(text, managed)
    return (token, '') if token else ('', text)


def sync_label(vobj, line, chosen: str) -> None:
    """Keep a grouped label in step with the TYPE the editor just wrote.

    Only touches a line that already belongs to a group with a label, and only
    when the chosen token has an Apple spelling. Clearing the dropdown leaves
    the label alone: the user removed our token, not their label.
    """
    group = getattr(line, 'group', None)
    if not group or not chosen:
        return
    spelling = _LABEL_FROM_TYPE.get(chosen.upper())
    if not spelling:
        return
    for label_line in vobj.contents.get(LABEL_PROPERTY, []):
        if getattr(label_line, 'group', None) != group:
            continue
        current = unwrap(str(label_line.value))
        # A label the user chose themselves is not ours to overwrite unless the
        # dropdown now disagrees with what that label meant.
        if type_from_label(current, (chosen.upper(),)) == chosen.upper():
            return
        if type_from_label(current, _TYPE_FROM_LABEL.values()):
            label_line.value = wrap(spelling)
        return
