"""Ordering the contact list.

Moved from app/app.py, with one correction: the sort key now folds accents.
A plain .lower() put Élodie after Zoé, which is wrong in every language that
has the letter.
"""

import logging
import unicodedata

from .values import as_str

logger = logging.getLogger('guivcard.sort')

#: Filing by family name is what an address book does; the old default of
#: first name is still offered, because a personal address book full of people
#: with no surname reads better that way.
SORT_ORDERS = ('family', 'given', 'org')
DEFAULT_SORT = 'family'

#: A separator that cannot occur in a name, so a client can re-sort on the key
#: without having to know how it was composed.
KEY_SEPARATOR = '\x1f'


def fold(value) -> str:
    """Lowercase and strip diacritics, for comparison only.

    NFKD splits 'é' into 'e' plus a combining acute, and dropping the
    combining marks leaves 'e'. The displayed value is never folded.
    """
    text = as_str(value).strip().lower()
    if not text:
        return ''
    decomposed = unicodedata.normalize('NFKD', text)
    return ''.join(char for char in decomposed if not unicodedata.combining(char))


def _sort_key(value) -> tuple:
    """Return (0, folded) for non-empty values, (1, '') for empty.

    Pushes blank fields to the end. Accepts str, list, or None.
    """
    folded = fold(value)
    return (0, folded) if folded else (1, '')


def sort_key_string(contact: dict) -> str:
    """The composed key, so the interface can re-sort without a refetch."""
    family = as_str(contact.get('last_name')).strip()
    given = as_str(contact.get('first_name')).strip()
    display = as_str(contact.get('name')).strip()
    return KEY_SEPARATOR.join([
        fold(family or given or display),
        fold(given if family else ''),
        fold(display),
    ])


def sort_contacts(contacts: list, sort_by: str = DEFAULT_SORT) -> list:
    """Sort contacts. Empty fields are always pushed to the end."""
    if sort_by in ('last_name', 'family'):
        # Family name, then given name, then display name, so "Dr. Ada
        # Lovelace" files under L. A contact with no family name files under
        # its given name, or else its display name.
        def key(contact):
            return (
                _sort_key(contact['last_name'] or contact['name']),
                _sort_key(contact['first_name']),
            )
    elif sort_by == 'org':
        def key(contact):
            return (
                _sort_key(contact['org']),
                _sort_key(contact['first_name'] or contact['name']),
            )
    else:  # given / first_name
        def key(contact):
            return (
                _sort_key(contact['first_name'] or contact['name']),
                _sort_key(contact['last_name']),
            )
    try:
        return sorted(contacts, key=key)
    except Exception as error:
        logger.error("Sort error: %s", error)
        return contacts
