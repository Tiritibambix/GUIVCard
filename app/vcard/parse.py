"""Reading cards, from a REPORT body or from one card's own text.

Moved from app/app.py. The one structural change is that the per-card work is
now its own function, contact_from_text: a single-card GET previously had no
structured parser at all, so nothing could answer with one contact without
re-reading the whole address book.

Every property is read inside its own try/except. A card an other client wrote
can be malformed in ways vobject refuses, and one bad card must not cost the
rest of the address book.
"""

import base64
import logging
from typing import List
from xml.etree import ElementTree

import vobject

from .. import config
from .birthday import normalize_birthday_to_display
from .detail import ADR_DISPLAY_TYPES, card_extra_fields
from .fields import MANAGED_EMAIL_TYPES, MANAGED_TEL_TYPES
from .labels import label_map, read_kind
from .photo import detect_image
from .values import as_str, flatten_value

logger = logging.getLogger('guivcard.parse')

NS = {'D': 'DAV:', 'C': 'urn:ietf:params:xml:ns:carddav'}


def iter_report_entries(response_content: bytes):
    """Yield (href, etag, card text) for every .vcf in a multistatus body.

    The ETag is the version the user is about to edit. It travels through the
    interface into If-Match on the write, so a change made meanwhile on
    another device is refused rather than overwritten.
    """
    try:
        root = ElementTree.fromstring(response_content)
    except ElementTree.ParseError as error:
        logger.error("Failed to parse REPORT XML: %s", error)
        return

    for elem in root.findall('.//D:response', NS):
        href_el = elem.find('.//D:href', NS)
        if href_el is None:
            continue
        href = href_el.text or ''
        if not href.endswith('.vcf'):
            continue

        etag_el = elem.find('.//D:getetag', NS)
        etag = (etag_el.text or '').strip() if etag_el is not None else ''

        address_data = elem.find('.//C:address-data', NS)
        if address_data is None or not address_data.text:
            logger.debug("No address-data for %s", href)
            continue

        yield href, etag, address_data.text


#: A group card says so in vCard 4's KIND, or in Apple's own extension on a
#: 3.0 card. Both are read; which one is written is decided at save time by
#: whichever the card already uses.
GROUP_KIND_PROPERTIES = ('kind', 'x-addressbookserver-kind')


def read_kind_of_card(vobj) -> str:
    """'group' for a group card, 'individual' for a person."""
    for name in GROUP_KIND_PROPERTIES:
        for line in vobj.contents.get(name, []):
            try:
                if as_str(line.value).strip().lower() == 'group':
                    return 'group'
            except Exception:
                continue
    return 'individual'


def read_categories(vobj) -> list:
    """Every CATEGORIES value, in order, without repeats.

    A card may carry several CATEGORIES lines; some clients write one per
    label. They are merged case-insensitively, keeping the first spelling
    seen, so a round trip does not multiply 'Friends' and 'friends'.
    """
    merged = []
    seen = set()
    for line in vobj.contents.get('categories', []):
        try:
            raw = line.value
        except Exception:
            continue
        values = raw if isinstance(raw, list) else [raw]
        for value in values:
            text = as_str(value).strip()
            if text and text.lower() not in seen:
                seen.add(text.lower())
                merged.append(text)
    return merged


def is_favourite(categories) -> bool:
    """Whether one of the labels is the configured favourite marker."""
    wanted = config.FAVOURITE_CATEGORY.strip().lower()
    return any(text.strip().lower() == wanted for text in categories)


def _typed(line, managed, labels: dict) -> dict:
    """One instance of a multi-valued property: its value and its kind.

    'label' carries a grouped Apple label that has no managed equivalent, so
    'Desk' or 'School' reaches the interface as itself instead of vanishing.
    """
    kind, label = read_kind(line, managed, labels)
    return {'value': as_str(line.value), 'type': kind, 'label': label}


def _empty_contact() -> dict:
    return {
        'id': '', 'etag': '',
        'uid': '',
        'kind': 'individual',
        'name': 'No Name',
        'first_name': '', 'last_name': '',
        'name_prefix': '', 'name_middle': '', 'name_suffix': '',
        'org_units': [],
        'email': '', 'phone': '', 'org': '',
        'emails': [], 'phones': [],
        'url': '', 'birthday': '', 'note': '',
        'photo': None, 'photo_mime': 'image/jpeg', 'photo_uri': '',
        'address': None,
        # The detail view shows the whole card; 'address' and 'url' above
        # stay as they are because the editor reads them.
        'addresses': [], 'urls': [], 'extra': [],
        'categories': [], 'favourite': False,
    }


def contact_from_text(text: str, with_photo: bool = True) -> dict:
    """One card's text, read into the shape the interface consumes.

    Raises ValueError when vobject cannot read the card at all. A card that
    parses but holds something odd in one property keeps everything else.
    """
    try:
        vcard_data = vobject.readOne(text)
    except Exception as error:
        raise ValueError("Could not parse vCard: %s" % error) from error

    contact = _empty_contact()
    # Apple puts the kind of a number in a grouped X-ABLabel as often as in a
    # TYPE parameter, so both are read.
    labels = label_map(vcard_data)

    try:
        contact['name'] = vcard_data.fn.value or 'No Name'
    except Exception:
        pass

    try:
        contact['uid'] = as_str(vcard_data.uid.value).strip()
    except Exception:
        pass

    contact['kind'] = read_kind_of_card(vcard_data)
    contact['categories'] = read_categories(vcard_data)
    contact['favourite'] = is_favourite(contact['categories'])

    try:
        if 'n' in vcard_data.contents:
            name = vcard_data.n.value
            contact['first_name'] = name.given or ''
            contact['last_name'] = name.family or ''
            # Shown in their own fields now, so a card carrying 'Dr.' or a
            # middle name can be corrected rather than only admired.
            contact['name_prefix'] = flatten_value(getattr(name, 'prefix', ''))
            contact['name_middle'] = flatten_value(getattr(name, 'additional', ''))
            contact['name_suffix'] = flatten_value(getattr(name, 'suffix', ''))
    except Exception:
        pass

    # Every instance is read, with the TYPE the editor manages. The first
    # of each also feeds the list row and the search haystack.
    try:
        contact['emails'] = [
            _typed(line, MANAGED_EMAIL_TYPES, labels)
            for line in vcard_data.contents.get('email', [])
            if as_str(line.value)
        ]
        if contact['emails']:
            contact['email'] = contact['emails'][0]['value']
    except Exception:
        pass

    try:
        contact['phones'] = [
            _typed(line, MANAGED_TEL_TYPES, labels)
            for line in vcard_data.contents.get('tel', [])
            if as_str(line.value)
        ]
        if contact['phones']:
            contact['phone'] = contact['phones'][0]['value']
    except Exception:
        pass

    try:
        if 'org' in vcard_data.contents:
            val = vcard_data.org.value
            # vobject encodes ORG as list-of-lists e.g. [['Acme','Dept']]
            if isinstance(val, list):
                val = val[0] if val else ''
            if isinstance(val, list):
                val = val[0] if val else ''
            contact['org'] = str(val) if val else ''
            units = vcard_data.org.value
            if isinstance(units, list) and units and isinstance(units[0], list):
                units = units[0]
            if isinstance(units, list):
                contact['org_units'] = [flatten_value(unit) for unit in units[1:]
                                        if flatten_value(unit)]
    except Exception:
        pass

    try:
        contact['urls'] = [
            text_value.strip('<>')
            for text_value in (flatten_value(line.value)
                               for line in vcard_data.contents.get('url', []))
            if text_value
        ]
        if contact['urls']:
            contact['url'] = contact['urls'][0]
    except Exception:
        pass

    try:
        if 'bday' in vcard_data.contents:
            line = vcard_data.bday
            contact['birthday'] = normalize_birthday_to_display(
                as_str(line.value),
                omit_year='X-APPLE-OMIT-YEAR' in line.params,
            )
    except Exception:
        pass

    try:
        if 'note' in vcard_data.contents:
            contact['note'] = vcard_data.note.value
    except Exception:
        pass

    try:
        if 'photo' in vcard_data.contents:
            photo = vcard_data.photo.value
            if isinstance(photo, bytes):
                detected = detect_image(photo)
                # Serve the photo as what it actually is, not always JPEG.
                contact['photo_mime'] = detected[1] if detected else 'image/jpeg'
                contact['photo'] = (base64.b64encode(photo).decode('utf-8')
                                    if with_photo else True)
            else:
                # PHOTO;VALUE=uri points somewhere else entirely. It is
                # reported, never fetched: asking that host for it would tell
                # them who is looking at which contact and when. The interface
                # shows the address instead.
                contact['photo_uri'] = as_str(photo).strip()
    except Exception:
        pass

    # Every address, with all seven components. The editor writes only the
    # four it shows, but it preserves the rest, so the detail view reads
    # them all back.
    for line in vcard_data.contents.get('adr', []):
        # Per address, so one malformed one does not cost the others.
        try:
            value = line.value
            kind, label = read_kind(line, ADR_DISPLAY_TYPES, labels)
            contact['addresses'].append({
                'type': kind,
                'label': label,
                'box': flatten_value(getattr(value, 'box', '')),
                'extended': flatten_value(getattr(value, 'extended', '')),
                'street': flatten_value(getattr(value, 'street', '')),
                'city': flatten_value(getattr(value, 'city', '')),
                'region': flatten_value(getattr(value, 'region', '')),
                'postal': flatten_value(getattr(value, 'code', '')),
                'country': flatten_value(getattr(value, 'country', '')),
            })
        except Exception:
            continue

    # The shape the editor reads, kept unchanged.
    if contact['addresses']:
        first = contact['addresses'][0]
        contact['address'] = {
            'street': first['street'],
            'city': first['city'],
            'postal': first['postal'],
            'country': first['country'],
        }

    try:
        contact['extra'] = card_extra_fields(vcard_data)
    except Exception as error:
        logger.warning("Could not read the extra fields of a card: %s",
                       type(error).__name__)

    # Compute initials from already-normalised string fields
    first_initial = as_str(contact['first_name'])[:1]
    last_initial = as_str(contact['last_name'])[:1]
    contact['initials'] = (
        (first_initial + last_initial).upper()
        or as_str(contact['name'])[:1].upper()
        or '?'
    )

    contact['search'] = search_haystack(contact)
    return contact


def search_haystack(contact: dict) -> str:
    """One lowercase string the live filter runs against.

    Built here rather than assembled in the browser, so every e-mail, phone
    number, address component and extended field is searchable — the filter
    has to reach what the row no longer shows.
    """
    haystack = [
        contact['name'], contact['first_name'], contact['last_name'],
        contact['org'], contact['url'], contact['birthday'], contact['note'],
    ]
    haystack += [entry['value'] for entry in contact['emails']]
    haystack += [entry['value'] for entry in contact['phones']]
    haystack += contact['urls']
    for address in contact['addresses']:
        haystack += [value for key, value in address.items() if key != 'type']
    haystack += [field['value'] for field in contact['extra']]
    haystack += contact['categories']
    return ' '.join(as_str(value) for value in haystack if value).lower()


def photo_from_text(text: str):
    """The card's photo as (bytes, MIME type), or None.

    The MIME type is read from the bytes rather than from the TYPE parameter:
    a card written by another client may well label a PNG as a JPEG, and
    serving it under a guessed type is how a browser gets a broken image.
    Bytes we cannot identify are reported as such so the endpoint can refuse
    rather than invent a type.
    """
    try:
        vobj = vobject.readOne(text)
        value = vobj.photo.value
    except Exception:
        return None
    if not isinstance(value, bytes) or not value:
        return None
    detected = detect_image(value)
    return value, (detected[1] if detected else None)


def parse_contacts_from_report(response_content: bytes) -> list:
    """Every readable contact in a multistatus body."""
    contacts = []
    for href, etag, text in iter_report_entries(response_content):
        try:
            contact = contact_from_text(text)
        except ValueError as error:
            logger.warning("Could not parse vCard %s: %s", href, error)
            continue
        contact['id'] = href.split('/')[-1]
        contact['etag'] = etag
        contacts.append(contact)
        logger.debug("Parsed contact: %s (%s)", contact['name'], href)
    return contacts


def parse_raw_cards_from_report(response_content: bytes) -> List[str]:
    """The cards' own text, exactly as the server returned it.

    The export writes these bytes through untouched: round-tripping them
    through the parser would be a chance to lose something.
    """
    return [text.strip() for _href, _etag, text in iter_report_entries(response_content)]


def card_uids(raw_cards: List[str]) -> set:
    """The UIDs already in the address book, for skipping on import."""
    uids = set()
    for text in raw_cards:
        try:
            vobj = vobject.readOne(text)
            if 'uid' in vobj.contents:
                uid = as_str(vobj.uid.value).strip()
                if uid:
                    uids.add(uid)
        except Exception:
            continue
    return uids
