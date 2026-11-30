"""The PATCH semantics, pinned at both ends.

This is the highest-consequence behaviour in the rewrite. A key that reaches
apply_contact_fields with an empty value removes a property; a key that never
reaches it leaves that property alone. Getting it backwards raises nothing and
silently deletes somebody's phone numbers, so both halves are asserted here:
what contact_data_from_json puts in the dict, and what applying that dict does
to a real card.
"""

import pytest
import vobject

from app.vcard.fields import apply_contact_fields
from app.vcard.payload import contact_data_from_json

RICH = '\r\n'.join([
    'BEGIN:VCARD', 'VERSION:3.0', 'UID:c1',
    'FN:Ada Lovelace', 'N:Lovelace;Ada;;;',
    'ORG:Analytical Engines;Research',
    'EMAIL;TYPE=WORK;TYPE=PREF:ada@example.org',
    'EMAIL;TYPE=HOME:ada@home.example',
    'TEL;TYPE=CELL:+33600000001',
    'ADR;TYPE=HOME:PoBox 42;Apt 7;1 rue de la Paix;Paris;Ile-de-France;75001;France',
    'URL:https://example.org',
    'BDAY:1815-12-10',
    'NOTE:Met at a conference',
    'NICKNAME:Countess',
    'X-CUSTOM:something',
    'END:VCARD', '',
])


def card():
    return vobject.readOne(RICH)


def saved(payload: dict):
    """Apply a payload to the rich card and read the result back."""
    vobj = card()
    apply_contact_fields(vobj, contact_data_from_json(payload))
    return vobject.readOne(vobj.serialize(validate=False))


# ---------------------------------------------------------------------------
# What ends up in the dict
# ---------------------------------------------------------------------------

def test_a_payload_of_one_field_produces_a_dict_of_one_key():
    """The assertion this whole design exists to make true."""
    assert contact_data_from_json({'note': 'changed'}) == {'NOTE': 'changed'}


def test_an_empty_value_is_still_a_key():
    # Clearing the note is a real instruction; not mentioning it is not.
    assert contact_data_from_json({'note': ''}) == {'NOTE': ''}
    assert contact_data_from_json({}) == {}


def test_a_null_is_the_same_instruction_as_an_empty_string():
    assert contact_data_from_json({'org': None}) == {'ORG': ''}


def test_both_name_halves_derive_a_display_name():
    data = contact_data_from_json({'name': {'given': 'Ada', 'family': 'Byron'}})
    assert data == {'FIRST_NAME': 'Ada', 'LAST_NAME': 'Byron', 'FN': 'Ada Byron'}


def test_one_name_half_alone_never_invents_a_display_name():
    # Deriving it from the given name alone would drop the family name from FN.
    data = contact_data_from_json({'name': {'given': 'Ada'}})
    assert data == {'FIRST_NAME': 'Ada'}


def test_an_explicit_display_name_wins_over_the_derived_one():
    data = contact_data_from_json({
        'display_name': 'Dr. Ada Byron',
        'name': {'given': 'Ada', 'family': 'Byron'},
    })
    assert data['FN'] == 'Dr. Ada Byron'


def test_a_blank_row_is_not_a_value():
    data = contact_data_from_json({'emails': [
        {'value': 'a@b.example', 'type': 'WORK'},
        {'value': '   ', 'type': 'HOME'},
    ]})
    assert data['EMAILS'] == [{'value': 'a@b.example', 'type': 'WORK'}]


def test_a_type_the_editor_does_not_manage_is_dropped_not_written():
    data = contact_data_from_json({'phones': [{'value': '+1', 'type': 'SATELLITE'}]})
    # Dropped here, but the card's own token survives the save untouched: the
    # interface simply has no say over it.
    assert data['TELS'] == [{'value': '+1', 'type': ''}]


def test_a_birthday_is_stored_in_vcards_own_form():
    assert contact_data_from_json({'birthday': '10/12/1815'})['BDAY'] == '1815-12-10'
    assert contact_data_from_json({'birthday': '16/04'})['BDAY'] == '--0416'
    assert contact_data_from_json({'birthday': ''})['BDAY'] == ''


def test_an_address_always_carries_all_four_editable_components():
    data = contact_data_from_json({'address': {'city': 'Paris'}})
    assert data['ADR'] == {'street': '', 'city': 'Paris', 'postal': '', 'country': ''}


@pytest.mark.parametrize('payload', [
    {'display_name': 42},
    {'name': 'Ada'},
    {'emails': 'ada@example.org'},
    {'emails': [{'type': 'WORK'}]},
    {'emails': [{'value': 7}]},
    {'address': 'Paris'},
    {'note': 'x' * 10_001},
    {'phones': [{'value': '+1'}] * 51},
])
def test_a_payload_of_the_wrong_shape_is_refused(payload):
    with pytest.raises(ValueError):
        contact_data_from_json(payload)


def test_a_payload_that_is_not_an_object_is_refused():
    with pytest.raises(ValueError):
        contact_data_from_json(['note'])


# ---------------------------------------------------------------------------
# What applying it does to a real card
# ---------------------------------------------------------------------------

def test_changing_one_field_touches_nothing_else():
    out = saved({'note': 'changed'})
    assert out.note.value == 'changed'
    # Everything the payload did not mention is exactly as it was.
    assert [line.value for line in out.contents['email']] == [
        'ada@example.org', 'ada@home.example']
    assert out.contents['tel'][0].value == '+33600000001'
    assert out.org.value == ['Analytical Engines', 'Research']
    assert out.url.value == 'https://example.org'
    assert out.bday.value == '1815-12-10'
    assert out.fn.value == 'Ada Lovelace'
    assert out.adr.value.street == '1 rue de la Paix'


def test_an_unmentioned_list_is_not_an_empty_list():
    """The failure this design is built to prevent.

    Under the form semantics this replaces, a payload with no 'emails' key
    meant an empty list, which removed every address on the card.
    """
    out = saved({'org': 'Byron & Co'})
    assert len(out.contents['email']) == 2
    assert len(out.contents['tel']) == 1


def test_an_empty_list_really_does_remove_them():
    out = saved({'emails': []})
    assert 'email' not in out.contents
    # And only them.
    assert out.contents['tel'][0].value == '+33600000001'


def test_clearing_a_field_removes_the_property():
    out = saved({'note': '', 'url': ''})
    assert 'note' not in out.contents
    assert 'url' not in out.contents


def test_the_properties_the_editor_never_owns_survive_either_way():
    out = saved({'note': 'changed'})
    assert out.contents['nickname'][0].value == 'Countess'
    assert out.contents['x-custom'][0].value == 'something'


def test_an_unmentioned_name_leaves_every_component_alone():
    out = saved({'org': 'Byron & Co'})
    assert out.n.value.family == 'Lovelace'
    assert out.n.value.given == 'Ada'


def test_editing_the_name_keeps_the_components_the_editor_cannot_see():
    with_prefix = vobject.readOne(RICH.replace(
        'N:Lovelace;Ada;;;', 'N:Lovelace;Ada;Augusta;Dr.;PhD'))
    apply_contact_fields(with_prefix, contact_data_from_json(
        {'name': {'given': 'Ada', 'family': 'Byron'}}))
    out = vobject.readOne(with_prefix.serialize(validate=False))
    assert out.n.value.family == 'Byron'
    assert out.n.value.prefix == 'Dr.'
    assert out.n.value.additional == 'Augusta'
    assert out.n.value.suffix == 'PhD'


def test_an_unmanaged_type_token_survives_an_edit_of_that_very_line():
    out = saved({'emails': [
        {'value': 'ada@example.org', 'type': 'HOME'},
        {'value': 'ada@home.example', 'type': 'HOME'},
    ]})
    tokens = {token.upper() for token in out.contents['email'][0].params['TYPE']}
    assert 'PREF' in tokens and 'HOME' in tokens and 'WORK' not in tokens


def test_a_blank_name_is_refused_rather_than_written():
    with pytest.raises(ValueError):
        saved({'display_name': '   '})


def test_every_save_moves_rev_forward():
    out = saved({'note': 'changed'})
    assert out.rev.value.endswith('Z')
    assert len(out.rev.value) == 16
