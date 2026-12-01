"""Reaching every field a card actually holds.

The case these come from: a card that arrived through a few transfers carrying
three ADR lines, two of them junk — one of which had an ICC colour profile
spliced into its country component. The detail view showed all three and the
editor offered one, so the mess was visible and not removable.

The editor owned ADR[0] and URL[0]. It owns all of them now, plus the name
components it used to leave alone, the organisation's sub-units, and the value
of any other property that is plain text.
"""

import pytest
import vobject

from app.vcard.detail import card_extra_fields
from app.vcard.fields import apply_contact_fields
from app.vcard.parse import contact_from_text
from app.vcard.payload import contact_data_from_json

CRLF = '\r\n'

#: The shape of the card from the report, junk included.
MESSY = CRLF.join([
    'BEGIN:VCARD', 'VERSION:3.0', 'UID:messy-1',
    'FN:Laurent Camus', 'N:Camus;Laurent;;;',
    'ADR;TYPE=HOME:;;;Albas;;;FR',
    'ADR:;;;Albas;;;FR',
    'ADR:;;5410 Inter 3;;;;France AAQEAAAIYAAAAAIQAABtbnRyUkdCIFhZWiAA',
    'URL:https://example.org',
    'URL:AAQEAAAIYAAAAAIQ',
    'ORG:Acme Corp;R&D;Team 4',
    'NICKNAME:Lolo',
    'X-JUNK:AAQEAAAIYAAAAAIQAABtbnRyUkdCIFhZWiAA',
    'X-JUNK:keep me',
    'END:VCARD', '',
])


def saved(payload: dict, text: str = MESSY):
    vobj = vobject.readOne(text)
    apply_contact_fields(vobj, contact_data_from_json(payload))
    return vobject.readOne(vobj.serialize(validate=False))


# ---------------------------------------------------------------------------
# What the card holds, as the interface now sees it
# ---------------------------------------------------------------------------

def test_every_address_is_reported_with_all_seven_components():
    contact = contact_from_text(MESSY)
    assert len(contact['addresses']) == 3
    third = contact['addresses'][2]
    assert third['street'] == '5410 Inter 3'
    assert third['country'].startswith('France AAQE')


def test_every_website_is_reported():
    assert len(contact_from_text(MESSY)['urls']) == 2


def test_each_other_field_says_which_instance_of_its_property_it_is():
    extras = card_extra_fields(vobject.readOne(MESSY))
    junk = [field for field in extras if field['property'] == 'x-junk']
    assert [field['index'] for field in junk] == [0, 1]
    assert [field['value'] for field in junk][1] == 'keep me'


# ---------------------------------------------------------------------------
# Tidying it
# ---------------------------------------------------------------------------

def test_the_junk_addresses_can_be_removed_and_the_real_one_kept():
    """The report, in one assertion."""
    out = saved({'addresses': [
        {'type': 'HOME', 'street': '', 'city': 'Albas', 'postal': '',
         'country': 'FR', 'box': '', 'extended': '', 'region': ''},
    ]})
    assert len(out.contents['adr']) == 1
    assert out.adr.value.city == 'Albas'
    assert out.adr.value.country == 'FR'
    assert 'AAQE' not in ''.join(
        str(line.value) for line in out.contents['adr'])
    # And only the addresses: a payload that says nothing about the junk
    # website leaves it exactly where it was.
    assert len(out.contents['url']) == 2


def test_one_save_can_tidy_the_whole_card():
    out = saved({
        'addresses': [{'type': 'HOME', 'city': 'Albas', 'country': 'FR'}],
        'urls': ['https://example.org'],
        'extra': [{'property': 'x-junk', 'index': 0, 'value': None}],
    })
    assert 'AAQE' not in out.serialize(validate=False)
    assert out.adr.value.city == 'Albas'
    assert out.url.value == 'https://example.org'
    assert [line.value for line in out.contents['x-junk']] == ['keep me']


def test_an_address_keeps_the_components_the_old_form_could_not_show():
    out = saved({'addresses': [
        {'box': 'PO Box 42', 'extended': 'Apt 7', 'street': '1 rue de la Paix',
         'city': 'Paris', 'region': 'Ile-de-France', 'postal': '75001',
         'country': 'France', 'type': 'WORK'},
    ]})
    value = out.adr.value
    assert value.box == 'PO Box 42'
    assert value.extended == 'Apt 7'
    assert value.region == 'Ile-de-France'
    assert 'WORK' in {token.upper() for token in out.adr.params.get('TYPE', [])}


def test_several_addresses_can_be_kept():
    out = saved({'addresses': [
        {'city': 'Albas', 'country': 'FR'},
        {'city': 'Paris', 'country': 'FR'},
    ]})
    assert [line.value.city for line in out.contents['adr']] == ['Albas', 'Paris']


def test_an_address_left_unmentioned_is_left_alone():
    out = saved({'note': 'something else'})
    assert len(out.contents['adr']) == 3


def test_the_junk_website_can_be_removed():
    out = saved({'urls': ['https://example.org']})
    assert [line.value for line in out.contents['url']] == ['https://example.org']


def test_one_of_two_identical_properties_can_be_removed_by_itself():
    out = saved({'extra': [{'property': 'x-junk', 'index': 0, 'value': None}]})
    assert [line.value for line in out.contents['x-junk']] == ['keep me']


def test_an_other_field_can_be_corrected_rather_than_only_removed():
    out = saved({'extra': [{'property': 'nickname', 'index': 0,
                            'value': 'Laurent'}]})
    assert out.contents['nickname'][0].value == 'Laurent'


def test_a_property_the_editor_owns_is_never_reachable_this_way():
    """Tidying a card is not a licence to rewrite its identity."""
    out = saved({'extra': [
        {'property': 'uid', 'index': 0, 'value': 'hijacked'},
        {'property': 'fn', 'index': 0, 'value': None},
    ]})
    assert out.uid.value == 'messy-1'
    assert out.fn.value == 'Laurent Camus'


def test_an_instance_that_is_not_there_is_simply_ignored():
    out = saved({'extra': [{'property': 'x-junk', 'index': 9, 'value': None}]})
    assert len(out.contents['x-junk']) == 2


# ---------------------------------------------------------------------------
# The name and the organisation
# ---------------------------------------------------------------------------

def test_the_name_components_the_form_used_to_hide_are_editable():
    out = saved({'name': {'given': 'Laurent', 'family': 'Camus',
                          'prefix': 'Dr.', 'middle': 'Marie', 'suffix': 'PhD'}})
    assert out.n.value.prefix == 'Dr.'
    assert out.n.value.additional == 'Marie'
    assert out.n.value.suffix == 'PhD'


def test_a_name_component_not_mentioned_is_left_alone():
    with_prefix = MESSY.replace('N:Camus;Laurent;;;', 'N:Camus;Laurent;;Dr.;')
    out = saved({'name': {'given': 'Laurent', 'family': 'Camus'}}, with_prefix)
    assert out.n.value.prefix == 'Dr.'


def test_the_organisation_units_are_editable():
    out = saved({'org': 'Acme Corp', 'org_units': ['Research']})
    assert out.org.value == ['Acme Corp', 'Research']


def test_the_organisation_units_survive_a_change_of_its_name():
    out = saved({'org': 'Acme SA'})
    assert out.org.value == ['Acme SA', 'R&D', 'Team 4']


def test_clearing_the_units_leaves_the_name():
    out = saved({'org_units': []})
    assert out.org.value == ['Acme Corp']


# ---------------------------------------------------------------------------
# The payload layer
# ---------------------------------------------------------------------------

@pytest.mark.parametrize('payload', [
    {'addresses': 'Paris'},
    {'addresses': [{'city': 7}]},
    {'addresses': ['Paris']},
    {'urls': 'https://example.org'},
    {'extra': [{'index': 0, 'value': None}]},
    {'extra': [{'property': 'x-a', 'index': -1}]},
    {'extra': [{'property': 'x-a', 'index': 0, 'value': 7}]},
    {'org_units': 'Research'},
])
def test_a_payload_of_the_wrong_shape_is_refused(payload):
    with pytest.raises(ValueError):
        contact_data_from_json(payload)


def test_an_absent_key_still_means_leave_it_alone():
    assert contact_data_from_json({'note': 'x'}) == {'NOTE': 'x'}
