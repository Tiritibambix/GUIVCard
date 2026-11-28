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
