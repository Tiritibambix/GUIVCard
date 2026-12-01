"""Turning what the interface sends into what apply_contact_fields applies.

This is where the PATCH semantics are decided, and it is the most consequential
few lines in the application: a key that reaches apply_contact_fields with an
empty value removes a property, while a key that never reaches it leaves that
property alone. Getting that backwards does not raise anything — it silently
deletes somebody's phone numbers.

So the rule is narrow and mechanical. A field is in the result if, and only if,
the payload carried its key. Nothing is defaulted, nothing is inferred, and a
value that is not the right shape is an error rather than a silent empty.
"""

from typing import Dict, List

from .birthday import normalize_birthday_to_iso
from .fields import MANAGED_EMAIL_TYPES, MANAGED_TEL_TYPES

#: Enough for any real contact, and a bound on what one request can hold.
MAX_VALUES = 50
#: Long enough for a note someone actually wrote; short of a denial of service.
MAX_TEXT = 10_000

ADDRESS_FIELDS = ('street', 'city', 'postal', 'country')
#: All seven, in the order vCard stores them. The editor used to show
#: four of one address; it shows every component of every address now.
FULL_ADDRESS_FIELDS = ('box', 'extended', 'street', 'city', 'region',
                       'postal', 'country')


def _text(payload: Dict, key: str, label: str) -> str:
    value = payload[key]
    if value is None:
        return ''
    if not isinstance(value, str):
        raise ValueError("%s must be text." % label)
    if len(value) > MAX_TEXT:
        raise ValueError("%s is too long." % label)
    return value.strip()


def _typed_list(payload: Dict, key: str, label: str, managed) -> List[dict]:
    values = payload[key]
    if values is None:
        return []
    if not isinstance(values, list):
        raise ValueError("%s must be a list." % label)
    if len(values) > MAX_VALUES:
        raise ValueError("That is more %s than GUIVCard will write." % label)

    rows = []
    for entry in values:
        if not isinstance(entry, dict):
            raise ValueError("Each %s needs a value." % label)
        value = entry.get('value')
        if not isinstance(value, str):
            raise ValueError("Each %s needs a value." % label)
        value = value.strip()
        if not value:
            # A blank row is how the interface represents "not filled in yet".
            continue
        if len(value) > MAX_TEXT:
            raise ValueError("%s is too long." % label)
        chosen = (entry.get('type') or '').strip().upper()
        rows.append({'value': value, 'type': chosen if chosen in managed else ''})
    return rows


def contact_data_from_json(payload: Dict) -> Dict:
    """The dict apply_contact_fields understands, carrying only what was sent.

    Raises ValueError for anything the interface should not have sent.
    """
    if not isinstance(payload, dict):
        raise ValueError("A contact must be sent as an object.")

    data: Dict = {}

    if 'display_name' in payload:
        data['FN'] = _text(payload, 'display_name', 'The name')
    if 'name' in payload:
        name = payload['name']
        if not isinstance(name, dict):
            raise ValueError("The name must be an object.")
        if 'given' in name:
            data['FIRST_NAME'] = _text(name, 'given', 'The given name')
        if 'family' in name:
            data['LAST_NAME'] = _text(name, 'family', 'The family name')
        if 'prefix' in name:
            data['NAME_PREFIX'] = _text(name, 'prefix', 'The name prefix')
        if 'middle' in name:
            data['NAME_MIDDLE'] = _text(name, 'middle', 'The middle name')
        if 'suffix' in name:
            data['NAME_SUFFIX'] = _text(name, 'suffix', 'The name suffix')
        # The editor changes both halves together, so a display name can be
        # derived when it did not send one. Deriving it from one half alone
        # would drop the other from FN, so that is refused rather than guessed.
        if 'FN' not in data and 'FIRST_NAME' in data and 'LAST_NAME' in data:
            derived = ('%s %s' % (data['FIRST_NAME'], data['LAST_NAME'])).strip()
            if derived:
                data['FN'] = derived

    if 'org' in payload:
        data['ORG'] = _text(payload, 'org', 'The organisation')
    if 'emails' in payload:
        data['EMAILS'] = _typed_list(payload, 'emails', 'e-mail addresses',
                                     MANAGED_EMAIL_TYPES)
    if 'phones' in payload:
        data['TELS'] = _typed_list(payload, 'phones', 'phone numbers',
                                   MANAGED_TEL_TYPES)
    if 'url' in payload:
        data['URL'] = _text(payload, 'url', 'The website')
    if 'urls' in payload:
        data['URLS'] = _string_list(payload, 'urls', 'websites')
    if 'org_units' in payload:
        data['ORG_UNITS'] = _string_list(payload, 'org_units',
                                         'organisation units')

    if 'addresses' in payload:
        data['ADDRESSES'] = _addresses(payload['addresses'])

    if 'extra' in payload:
        data['EXTRA'] = _extra(payload['extra'])
    if 'note' in payload:
        data['NOTE'] = _text(payload, 'note', 'The note')

    if 'birthday' in payload:
        raw = _text(payload, 'birthday', 'The birthday')
        data['BDAY'] = normalize_birthday_to_iso(raw) if raw else ''

    if 'address' in payload:
        address = payload['address']
        if address is None:
            data['ADR'] = {field: '' for field in ADDRESS_FIELDS}
        elif isinstance(address, dict):
            data['ADR'] = {field: _text(address, field, 'The address')
                           if field in address else ''
                           for field in ADDRESS_FIELDS}
        else:
            raise ValueError("The address must be an object.")

    if 'categories' in payload:
        values = payload['categories']
        if values is None:
            data['CATEGORIES'] = []
        elif isinstance(values, list):
            if len(values) > MAX_VALUES:
                raise ValueError("That is more labels than GUIVCard will write.")
            data['CATEGORIES'] = [_text({'v': value}, 'v', 'A label')
                                  for value in values
                                  if isinstance(value, str) and value.strip()]
        else:
            raise ValueError("Labels must be a list.")

    if payload.get('remove_photo') is True:
        data['REMOVE_PHOTO'] = True

    return data


def _string_list(payload: Dict, key: str, label: str) -> List[str]:
    values = payload[key]
    if values is None:
        return []
    if not isinstance(values, list):
        raise ValueError("%s must be a list." % label.capitalize())
    if len(values) > MAX_VALUES:
        raise ValueError("That is more %s than GUIVCard will write." % label)
    kept = []
    for value in values:
        if not isinstance(value, str):
            raise ValueError("Each of the %s must be text." % label)
        if len(value) > MAX_TEXT:
            raise ValueError("One of the %s is too long." % label)
        if value.strip():
            kept.append(value.strip())
    return kept


def _addresses(values) -> List[Dict]:
    """Every address, with all seven of its components."""
    if values is None:
        return []
    if not isinstance(values, list):
        raise ValueError("Addresses must be a list.")
    if len(values) > MAX_VALUES:
        raise ValueError("That is more addresses than GUIVCard will write.")

    rows = []
    for entry in values:
        if not isinstance(entry, dict):
            raise ValueError("Each address must be an object.")
        row = {}
        for field in FULL_ADDRESS_FIELDS:
            row[field] = _text(entry, field, 'The address') if field in entry else ''
        row['type'] = (entry.get('type') or '').strip().upper()
        rows.append(row)
    return rows


def _extra(values) -> List[Dict]:
    """Changes to the properties the editor has no field of its own for.

    Each one names a property and which instance of it, so one of three X-FOO
    lines can be corrected and the others left alone. A null value removes
    that instance, which is how a card is tidied of something a buggy client
    put there.
    """
    if values is None:
        return []
    if not isinstance(values, list):
        raise ValueError("Other fields must be a list.")
    if len(values) > MAX_VALUES:
        raise ValueError("That is more changes than GUIVCard will apply.")

    rows = []
    for entry in values:
        if not isinstance(entry, dict):
            raise ValueError("Each change must be an object.")
        name = (entry.get('property') or '').strip()
        if not name:
            raise ValueError("Each change must name a property.")
        index = entry.get('index', 0)
        if not isinstance(index, int) or index < 0 or index > MAX_VALUES:
            raise ValueError("That is not a property instance.")
        value = entry.get('value')
        if value is not None:
            if not isinstance(value, str):
                raise ValueError("A property value must be text.")
            if len(value) > MAX_TEXT:
                raise ValueError("That value is too long.")
            value = value.strip()
        rows.append({'property': name, 'index': index, 'value': value})
    return rows
