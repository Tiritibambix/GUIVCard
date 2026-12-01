"""Flattening vobject values into strings.

A property value can be a string, a list, a list of lists, a structured native
such as vobject.vcard.Name, or None. Every reader in this package goes through
one of these two helpers rather than calling str() and hoping.
"""


def as_str(value) -> str:
    """Flatten any value (str, list, None) to a plain string."""
    if value is None:
        return ''
    if isinstance(value, list):
        flat = value[0] if value else ''
        return as_str(flat)
    return str(value)


def flatten_value(value) -> str:
    """One readable line for a property value, structured or not.

    Unlike as_str, which keeps only the first element of a list, this joins
    them: a component holding several values is shown in full rather than
    silently truncated to its first.
    """
    if isinstance(value, (list, tuple)):
        return ', '.join(text for text in (flatten_value(item) for item in value) if text)
    return as_str(value).strip()


def first_line(vobj, name: str):
    """The first instance of a property, or None.

    Here rather than beside the writers because the readers need it too, and
    having it in either of those would make them import each other.
    """
    lines = vobj.contents.get(name)
    return lines[0] if lines else None
