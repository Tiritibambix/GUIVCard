"""Group cards, labels and the star.

The rule worth defending: a card decides which spelling it uses, and a member
this book cannot see is never dropped. A group spanning two address books is
legal, and losing a member because this application could not resolve it would
be exactly the data loss the whole project exists to avoid.
"""

import pytest
import vobject

from app import config
from app.vcard import groups
from app.vcard.fields import apply_contact_fields

CRLF = '\r\n'


def card(*lines) -> str:
    body = ['BEGIN:VCARD', 'VERSION:3.0', 'UID:g1', 'FN:Family'] + list(lines)
    return CRLF.join(body + ['END:VCARD', ''])


APPLE = card('X-ADDRESSBOOKSERVER-KIND:group',
             'X-ADDRESSBOOKSERVER-MEMBER:urn:uuid:a1',
             'X-ADDRESSBOOKSERVER-MEMBER:urn:uuid:b2')

RFC = card('KIND:group', 'MEMBER:urn:uuid:a1')

BARE = card('X-ADDRESSBOOKSERVER-KIND:group', 'X-ADDRESSBOOKSERVER-MEMBER:a1')


def saved(text, uids):
    vobj = vobject.readOne(text)
    groups.apply_members(vobj, uids)
    return vobject.readOne(vobj.serialize(validate=False))


# ---------------------------------------------------------------------------
# Reading both spellings
# ---------------------------------------------------------------------------

def test_both_spellings_are_recognised():
    assert groups.group_style(vobject.readOne(APPLE)) == 'apple'
    assert groups.group_style(vobject.readOne(RFC)) == 'rfc6350'
    assert groups.group_style(vobject.readOne(card())) == ''


def test_members_are_read_from_either_spelling():
    assert groups.read_members(vobject.readOne(APPLE)) == ['a1', 'b2']
    assert groups.read_members(vobject.readOne(RFC)) == ['a1']
    assert groups.read_members(vobject.readOne(BARE)) == ['a1']


# ---------------------------------------------------------------------------
# Writing in the card's own dialect
# ---------------------------------------------------------------------------

def test_an_apple_group_keeps_speaking_apple():
    """Converting it is a change nobody asked for.

    Some clients read a vanished X-ADDRESSBOOKSERVER-MEMBER as a member being
    removed, so a card that speaks Apple keeps speaking Apple.
    """
    out = saved(APPLE, ['a1', 'b2', 'c3'])
    assert len(out.contents['x-addressbookserver-member']) == 3
    assert 'member' not in out.contents


def test_an_rfc_group_keeps_speaking_rfc():
    out = saved(RFC, ['a1', 'b2'])
    assert len(out.contents['member']) == 2
    assert 'x-addressbookserver-member' not in out.contents


def test_a_card_that_writes_bare_uids_keeps_writing_bare_uids():
    out = saved(BARE, ['a1', 'c3'])
    values = [line.value for line in out.contents['x-addressbookserver-member']]
    assert values == ['a1', 'c3']


def test_a_card_that_writes_urns_keeps_writing_urns():
    out = saved(APPLE, ['a1', 'c3'])
    values = [line.value for line in out.contents['x-addressbookserver-member']]
    assert values == ['urn:uuid:a1', 'urn:uuid:c3']


def test_removing_a_member_removes_only_that_line():
    out = saved(APPLE, ['b2'])
    values = [line.value for line in out.contents['x-addressbookserver-member']]
    assert values == ['urn:uuid:b2']


def test_a_new_group_is_written_in_the_form_clients_read():
    vobj = vobject.readOne(card())
    groups.make_group(vobj, 'Family')
    groups.apply_members(vobj, ['a1'])
    out = vobject.readOne(vobj.serialize(validate=False))
    # vCard 3.0 is what build_new_vcard writes, and Apple's spelling is what
    # Apple Contacts and DAVx5 understand on one.
    assert out.contents['x-addressbookserver-kind'][0].value == 'group'
    assert out.contents['x-addressbookserver-member'][0].value == 'urn:uuid:a1'


def test_a_member_this_book_cannot_see_is_reported_not_dropped():
    index = {'a1': 'a1.vcf'}
    summary = groups.group_summary(vobject.readOne(APPLE), index)
    assert summary['member_uids'] == ['a1', 'b2']
    assert summary['member_ids'] == ['a1.vcf']
    # A group across two address books is legal, so b2 is counted, not lost.
    assert summary['unresolved'] == 1


# ---------------------------------------------------------------------------
# Labels
# ---------------------------------------------------------------------------

def labelled(text, values):
    vobj = vobject.readOne(text)
    groups.apply_categories(vobj, values)
    return vobject.readOne(vobj.serialize(validate=False))


def test_labels_are_written_to_one_line():
    out = labelled(card(), ['Friends', 'Work'])
    assert len(out.contents['categories']) == 1
    assert out.categories.value == ['Friends', 'Work']


def test_several_category_lines_are_merged_into_one():
    many = card('CATEGORIES:Friends', 'CATEGORIES:Work')
    out = labelled(many, ['Friends', 'Work', 'Family'])
    assert len(out.contents['categories']) == 1


def test_clearing_the_labels_removes_the_property():
    out = labelled(card('CATEGORIES:Friends'), [])
    assert 'categories' not in out.contents


def test_a_repeated_label_is_written_once():
    out = labelled(card(), ['Friends', 'friends', 'Friends'])
    assert out.categories.value == ['Friends']


def test_labels_are_untouched_when_the_payload_does_not_mention_them():
    vobj = vobject.readOne(card('CATEGORIES:Friends'))
    apply_contact_fields(vobj, {'NOTE': 'changed'})
    out = vobject.readOne(vobj.serialize(validate=False))
    assert out.categories.value == ['Friends']


# ---------------------------------------------------------------------------
# The star
# ---------------------------------------------------------------------------

def test_starring_adds_the_configured_label():
    assert groups.with_label(['Friends'], 'Favorites', True) == ['Friends', 'Favorites']


def test_unstarring_takes_it_away_whatever_its_case():
    assert groups.with_label(['Friends', 'favorites'], 'Favorites', False) == ['Friends']


def test_starring_twice_does_not_write_it_twice():
    once = groups.with_label(['Friends'], 'Favorites', True)
    assert groups.with_label(once, 'Favorites', True) == once


def test_the_label_is_configurable_so_another_language_can_use_its_own():
    assert config.FAVOURITE_CATEGORY
    assert groups.with_label([], 'Favoris', True) == ['Favoris']


@pytest.mark.parametrize('style', ['apple', 'rfc6350'])
def test_a_group_card_survives_an_edit_that_does_not_concern_it(style):
    text = APPLE if style == 'apple' else RFC
    vobj = vobject.readOne(text)
    apply_contact_fields(vobj, {'NOTE': 'a note'})
    out = vobject.readOne(vobj.serialize(validate=False))
    assert groups.group_style(out) == style
    assert groups.read_members(out) == groups.read_members(vobject.readOne(text))
