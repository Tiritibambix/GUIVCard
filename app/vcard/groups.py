"""Labels and group cards.

Two separate things, which the interface keeps separate too.

**Labels** are the CATEGORIES property: a flat list on each contact. Every
CardDAV client understands them, and Nextcloud uses them as its only notion of
a group.

**Group cards** are contacts in their own right whose KIND is `group`, holding
a MEMBER line per member. There are two spellings: RFC 6350's `KIND` and
`MEMBER`, and Apple's `X-ADDRESSBOOKSERVER-KIND` and
`X-ADDRESSBOOKSERVER-MEMBER` on a 3.0 card. Both are read. Which one is
*written* is decided by the card itself, never by preference: a card that
speaks Apple keeps speaking Apple, because converting it would be a change
nobody asked for and some clients would read as a deletion.

A MEMBER naming a UID that is not in the book is kept exactly as it is. A group
spanning two address books is legal, and dropping a member because this
application cannot see them would be the data loss this whole project exists to
avoid.
"""

from typing import Dict, List

from .values import as_str, first_line as _first

RFC_KIND = 'kind'
RFC_MEMBER = 'member'
APPLE_KIND = 'x-addressbookserver-kind'
APPLE_MEMBER = 'x-addressbookserver-member'

UUID_PREFIX = 'urn:uuid:'


def group_style(vobj) -> str:
    """'rfc6350', 'apple', or '' when the card is not a group.

    Read from the card rather than from its VERSION: a 3.0 card carrying
    KIND:group is unusual but perfectly clear about what it wants.
    """
    for line in vobj.contents.get(RFC_KIND, []):
        if as_str(line.value).strip().lower() == 'group':
            return 'rfc6350'
    for line in vobj.contents.get(APPLE_KIND, []):
        if as_str(line.value).strip().lower() == 'group':
            return 'apple'
    return ''


def is_group(vobj) -> bool:
    return bool(group_style(vobj))


def member_property(style: str) -> str:
    return RFC_MEMBER if style == 'rfc6350' else APPLE_MEMBER


def read_members(vobj) -> List[str]:
    """The UIDs this group names, in the order the card lists them."""
    members = []
    for name in (RFC_MEMBER, APPLE_MEMBER):
        for line in vobj.contents.get(name, []):
            uid = _strip_prefix(as_str(line.value))
            if uid and uid not in members:
                members.append(uid)
    return members


def _strip_prefix(value: str) -> str:
    text = (value or '').strip()
    return text[len(UUID_PREFIX):] if text.lower().startswith(UUID_PREFIX) else text


def _value_form(vobj, style: str) -> bool:
    """Whether this card writes members as urn:uuid:, as its own lines do.

    Sniffed rather than chosen, so a card that spells its members one way
    keeps spelling them that way.
    """
    for line in vobj.contents.get(member_property(style), []):
        return as_str(line.value).strip().lower().startswith(UUID_PREFIX)
    # A group GUIVCard is creating: urn:uuid: is what Apple Contacts and DAVx5
    # write, and what they expect to read back.
    return True


def make_group(vobj, name: str, style: str = 'apple') -> None:
    """Turn a fresh card into a group card.

    Apple's spelling by default, because build_new_vcard writes VERSION:3.0
    and that is the form the clients people actually sync with understand.
    """
    kind = RFC_KIND if style == 'rfc6350' else APPLE_KIND
    line = _first(vobj, kind)
    if line is None:
        line = vobj.add(kind)
    line.value = 'group'
    fn = _first(vobj, 'fn')
    if fn is None:
        fn = vobj.add('fn')
    fn.value = name


def apply_members(vobj, uids: List[str]) -> None:
    """Set a group's membership, keeping the card's own dialect and spelling.

    Lines are reused in order rather than recreated, so a parameter some other
    client put on one stays on the line it belongs to.
    """
    style = group_style(vobj) or 'apple'
    name = member_property(style)
    prefixed = _value_form(vobj, style)

    wanted = []
    for uid in uids:
        uid = _strip_prefix(uid)
        if uid and uid not in wanted:
            wanted.append(uid)

    existing = list(vobj.contents.get(name, []))
    for index, uid in enumerate(wanted):
        line = existing[index] if index < len(existing) else vobj.add(name)
        line.value = (UUID_PREFIX + uid) if prefixed else uid
    for line in existing[len(wanted):]:
        vobj.remove(line)


def apply_categories(vobj, values: List[str]) -> None:
    """Set the labels, on the card's first CATEGORIES line.

    A card may carry several; some clients write one per label. The extras are
    removed here because the caller passed a complete list, which is only ever
    the case when the person actually edited the labels.
    """
    cleaned = []
    for value in values:
        text = as_str(value).strip()
        if text and text.lower() not in {existing.lower() for existing in cleaned}:
            cleaned.append(text)

    existing = list(vobj.contents.get('categories', []))
    if not cleaned:
        for line in existing:
            vobj.remove(line)
        return

    line = existing[0] if existing else vobj.add('categories')
    line.value = cleaned
    for extra in existing[1:]:
        vobj.remove(extra)


def with_label(values: List[str], label: str, present: bool) -> List[str]:
    """The same labels with one added or taken away, compared case-blind."""
    wanted = label.strip()
    kept = [value for value in values if value.strip().lower() != wanted.lower()]
    return kept + [wanted] if present else kept


def group_summary(vobj, uid_index: Dict[str, str]) -> Dict:
    """What the interface needs to draw one group.

    `unresolved` counts members this book does not hold. They are reported
    rather than hidden, because a group across two books is legal and a
    dangling member is worth seeing.
    """
    members = read_members(vobj)
    known = [uid for uid in members if uid in uid_index]
    return {
        'name': as_str(_first(vobj, 'fn').value) if _first(vobj, 'fn') else '',
        'style': group_style(vobj),
        'member_uids': members,
        'member_ids': [uid_index[uid] for uid in known],
        'unresolved': len(members) - len(known),
    }
