"""Two corrections the move made, pinned.

Apple's grouped labels used to be invisible: a card written by an iPhone
showed no kind on any phone number, and saving it wrote a TYPE parameter
beside the label so the card then disagreed with itself. And the sort key
lowercased without folding accents, which filed Elodie after Zoe.
"""

import vobject

from app.vcard import labels, sort
from app.vcard.build import serialize_updated_vcard
from app.vcard.fields import MANAGED_TEL_TYPES
from app.vcard.parse import contact_from_text


def card(*lines) -> str:
    body = ['BEGIN:VCARD', 'VERSION:3.0', 'UID:test-1', 'FN:Ada Lovelace',
            'N:Lovelace;Ada;;;'] + list(lines) + ['END:VCARD', '']
    return '\r\n'.join(body)


APPLE_CARD = card(
    'item1.TEL:+33600000001',
    'item1.X-ABLabel:_$!<Home>!$_',
    'item2.TEL:+33100000002',
    'item2.X-ABLabel:Desk',
    'TEL;TYPE=WORK;TYPE=PREF:+33999',
    'item3.EMAIL;TYPE=INTERNET:ada@example.org',
    'item3.X-ABLabel:_$!<Work>!$_',
)


def _form(phones, emails=None):
    """The data dict the editor produces, with only the keys it owns."""
    return {
        'FN': 'Ada Lovelace', 'FIRST_NAME': 'Ada', 'LAST_NAME': 'Lovelace',
        'TELS': phones,
        'EMAILS': emails if emails is not None else [
            {'value': 'ada@example.org', 'type': 'WORK'},
        ],
    }


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------

def test_a_wrapped_apple_label_gives_the_kind():
    phones = contact_from_text(APPLE_CARD)['phones']
    assert phones[0] == {'value': '+33600000001', 'type': 'HOME', 'label': ''}


def test_a_custom_label_survives_as_itself():
    phones = contact_from_text(APPLE_CARD)['phones']
    # 'Desk' has no managed equivalent, so inventing one would lose it.
    assert phones[1] == {'value': '+33100000002', 'type': '', 'label': 'Desk'}


def test_a_type_parameter_still_wins_over_a_label():
    phones = contact_from_text(APPLE_CARD)['phones']
    assert phones[2]['type'] == 'WORK'
    assert phones[2]['label'] == ''


def test_a_grouped_label_is_read_on_an_email_too():
    assert contact_from_text(APPLE_CARD)['emails'][0]['type'] == 'WORK'


def test_an_address_reports_its_free_label():
    parsed = contact_from_text(card(
        'item1.ADR:;;1 rue de la Paix;Paris;;75001;France',
        'item1.X-ABLabel:Chalet',
    ))
    assert parsed['addresses'][0]['label'] == 'Chalet'
    assert parsed['addresses'][0]['type'] == ''


def test_unwrap_leaves_a_plain_label_alone():
    assert labels.unwrap('_$!<Home>!$_') == 'Home'
    assert labels.unwrap('Desk') == 'Desk'
    assert labels.unwrap('') == ''


def test_a_label_with_no_managed_equivalent_maps_to_nothing():
    assert labels.type_from_label('Main', MANAGED_TEL_TYPES) == ''
    assert labels.type_from_label('School', MANAGED_TEL_TYPES) == ''
    assert labels.type_from_label('_$!<Mobile>!$_', MANAGED_TEL_TYPES) == 'CELL'


# ---------------------------------------------------------------------------
# Writing — the card must not end up disagreeing with itself
# ---------------------------------------------------------------------------

def test_changing_the_kind_moves_the_apple_label_with_it():
    vobj = vobject.readOne(APPLE_CARD)
    serialize_updated_vcard(vobj, _form([
        {'value': '+33600000001', 'type': 'WORK'},
        {'value': '+33100000002', 'type': ''},
        {'value': '+33999', 'type': 'WORK'},
    ]))
    reread = contact_from_text(vobj.serialize(validate=False))
    # One answer, not two.
    assert reread['phones'][0]['type'] == 'WORK'
    assert labels.label_map(vobj)['item1'] == 'Work'


def test_a_custom_label_is_not_overwritten_by_a_chosen_kind():
    vobj = vobject.readOne(APPLE_CARD)
    serialize_updated_vcard(vobj, _form([
        {'value': '+33600000001', 'type': 'HOME'},
        {'value': '+33100000002', 'type': 'WORK'},
        {'value': '+33999', 'type': 'WORK'},
    ]))
    # 'Desk' is the user's own word for that line and is theirs to keep.
    assert labels.label_map(vobj)['item2'] == 'Desk'


def test_clearing_the_dropdown_leaves_the_label_alone():
    vobj = vobject.readOne(APPLE_CARD)
    serialize_updated_vcard(vobj, _form([
        {'value': '+33600000001', 'type': ''},
        {'value': '+33100000002', 'type': ''},
        {'value': '+33999', 'type': ''},
    ]))
    assert labels.label_map(vobj)['item1'] == 'Home'


def test_the_unmanaged_type_tokens_still_survive_a_label_aware_save():
    vobj = vobject.readOne(APPLE_CARD)
    serialize_updated_vcard(vobj, _form([
        {'value': '+33600000001', 'type': 'HOME'},
        {'value': '+33100000002', 'type': ''},
        {'value': '+33999', 'type': 'HOME'},
    ]))
    tokens = {token.upper() for token in vobj.contents['tel'][2].params.get('TYPE', [])}
    assert 'PREF' in tokens and 'HOME' in tokens and 'WORK' not in tokens


# ---------------------------------------------------------------------------
# Sorting
# ---------------------------------------------------------------------------

def test_folding_strips_diacritics_for_comparison_only():
    assert sort.fold('Élodie') == 'elodie'
    assert sort.fold('  Zoé ') == 'zoe'
    assert sort.fold('ÄÖÜ') == 'aou'
    assert sort.fold(None) == ''


def _row(first, last='', org='', name=None):
    return {'first_name': first, 'last_name': last, 'org': org,
            'name': name or (first + ' ' + last).strip()}


def test_an_accented_name_sorts_where_a_reader_expects():
    rows = [_row('Zoé'), _row('Élodie'), _row('Adam')]
    order = [row['first_name'] for row in sort.sort_contacts(rows, 'given')]
    assert order == ['Adam', 'Élodie', 'Zoé']


def test_family_name_is_the_default_order():
    rows = [_row('Ada', 'Lovelace'), _row('Alan', 'Turing'), _row('Grace', 'Hopper')]
    order = [row['last_name'] for row in sort.sort_contacts(rows)]
    assert order == ['Hopper', 'Lovelace', 'Turing']


def test_a_contact_with_no_family_name_files_under_what_it_has():
    rows = [_row('', '', name='Zanzibar Cafe'), _row('Ada', 'Lovelace')]
    order = [row['name'] for row in sort.sort_contacts(rows)]
    assert order == ['Ada Lovelace', 'Zanzibar Cafe']


def test_a_blank_field_is_pushed_to_the_end_not_to_the_front():
    rows = [_row('', '', 'Zeta Corp'), _row('Ada', 'Lovelace', '')]
    order = [row['org'] for row in sort.sort_contacts(rows, 'org')]
    assert order == ['Zeta Corp', '']


def test_the_sort_key_is_composed_of_three_folded_parts():
    key = sort.sort_key_string(_row('Élodie', 'Zola'))
    assert key.split(sort.KEY_SEPARATOR) == ['zola', 'elodie', 'elodie zola']
