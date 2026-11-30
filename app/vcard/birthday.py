"""Birthdays, including the ones with no year.

Moved from app/app.py unchanged.

vCard writes a year-less birthday as --MMDD. Apple stores one as the year 1604
marked with X-APPLE-OMIT-YEAR, and some iOS-written cards use 1604 without the
marker. A card that already uses Apple's form keeps it, so a card written by an
Apple device stays readable to Apple devices.
"""

import re

#: Apple stores a birthday whose year is unknown as the year 1604, marked with
#: X-APPLE-OMIT-YEAR. Some iOS-written cards use 1604 without the marker.
APPLE_OMIT_YEAR = '1604'


def normalize_birthday_to_iso(bday: str) -> str:
    """`dd/mm/yyyy`, or `dd/mm` for a birthday whose year is not known.

    A year-less birthday is stored as vCard's own `--MMDD`; a card that already
    used Apple's form keeps it (see apply_contact_fields).
    """
    bday = bday.strip()
    if '/' not in bday:
        return bday
    parts = [part.strip() for part in bday.split('/')]
    if len(parts) == 2 and all(parts):
        day, month = parts
        return f"--{month.zfill(2)}{day.zfill(2)}"
    if len(parts) == 3 and all(parts):
        day, month, year = parts
        return f"{year}-{month.zfill(2)}-{day.zfill(2)}"
    return bday


def normalize_birthday_to_display(bday: str, omit_year: bool = False) -> str:
    """The stored birthday as `dd/mm/yyyy`, or `dd/mm` when it carries no year.

    `--MMDD` used to come out as the string "0517//", and Apple's 1604 as
    "17/05/1604".
    """
    bday = (bday or '').strip()
    if not bday:
        return ''

    without_year = re.fullmatch(r'--(\d{2})-?(\d{2})', bday)
    if without_year:
        month, day = without_year.groups()
        return f"{day}/{month}"

    full = re.fullmatch(r'(\d{4})-?(\d{2})-?(\d{2})', bday)
    if full:
        year, month, day = full.groups()
        if omit_year or year == APPLE_OMIT_YEAR:
            return f"{day}/{month}"
        return f"{day}/{month}/{year}"

    # Anything else (a datetime, a partial date) is shown as stored rather
    # than mangled.
    return bday


def split_display(display: str):
    """`17/05/1980` or `17/05` into its parts, or None if it is neither.

    The interface needs the components rather than a formatted string, because
    a date reads differently in every language and the server has no business
    deciding which. It must never be handed to a Date constructor on the way:
    a birthday is a day in a calendar, not an instant, and parsing one as an
    instant moves it by a day for anyone west of Greenwich.

    None is returned for a birthday a card stored as free text, which is shown
    exactly as it came.
    """
    parts = (display or '').strip().split('/')
    if len(parts) not in (2, 3) or not all(part.isdigit() for part in parts):
        return None
    day, month = int(parts[0]), int(parts[1])
    if not (1 <= day <= 31 and 1 <= month <= 12):
        return None
    year = int(parts[2]) if len(parts) == 3 else None
    if year is not None and not (1 <= year <= 9999):
        return None
    return {'day': day, 'month': month, 'year': year}
