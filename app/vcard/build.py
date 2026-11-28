"""Serialising a card, new or edited.

Moved from app/app.py unchanged.
"""

import uuid
from typing import Dict

import vobject

from .fields import apply_contact_fields


def build_new_vcard(data: Dict) -> str:
    """Serialise a brand-new card."""
    vobj = vobject.vCard()
    if 'version' not in vobj.contents:
        vobj.add('version').value = '3.0'
    vobj.add('uid').value = data.get('UID') or str(uuid.uuid4())
    apply_contact_fields(vobj, data)
    return vobj.serialize(validate=False)


def serialize_updated_vcard(vobj, data: Dict) -> str:
    """Apply the form onto a parsed card and serialise it.

    validate=False: the card came from the server, and is written back as
    faithfully as we can. A cardinality quirk in someone else's card is not
    ours to reject — refusing it would be the data loss we are preventing.
    """
    apply_contact_fields(vobj, data)
    return vobj.serialize(validate=False)
