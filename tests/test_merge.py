"""Who moved what, when a write loses its race.

Most races are not disagreements. A phone synced from a device while someone
was editing a note is not a question for anybody, and asking them would train
them to click through the dialog that one day matters.
"""

from app.vcard.merge import diff, snapshot

CRLF = '\r\n'


def card(fn='Ada Lovelace', org='Analytical Engines', note='', email='ada@example.org'):
    lines = ['BEGIN:VCARD', 'VERSION:3.0', 'UID:c1', 'FN:%s' % fn,
             'N:Lovelace;Ada;;;']
    if org:
        lines.append('ORG:%s' % org)
    if email:
        lines.append('EMAIL;TYPE=WORK:%s' % email)
    if note:
        lines.append('NOTE:%s' % note)
    lines += ['END:VCARD', '']
    return CRLF.join(lines)


BASE = card()


# ---------------------------------------------------------------------------
# Nothing in contention
# ---------------------------------------------------------------------------

def test_a_change_to_a_field_nobody_else_touched_settles_itself():
    """The common case, and the one that must never open a dialog."""
    theirs = card(email='ada@work.example')          # a device synced an address
    answer = diff(BASE, {'note': 'mine'}, theirs)

    assert answer['auto'] is True
    assert {row['path'] for row in answer['fields']} == {'note', 'emails'}
    assert all(row['kind'] == 'auto' for row in answer['fields'])


def test_an_untouched_card_that_only_moved_elsewhere_is_automatic():
    theirs = card(org='Byron & Co')
    answer = diff(BASE, {'note': 'mine'}, theirs)
    assert answer['auto'] is True
    org = next(row for row in answer['fields'] if row['path'] == 'org')
    assert org['mine'] == 'Analytical Engines'
    assert org['theirs'] == 'Byron & Co'


def test_both_sides_making_the_same_change_is_not_a_conflict():
    theirs = card(note='agreed')
    answer = diff(BASE, {'note': 'agreed'}, theirs)
    assert answer['auto'] is True
    assert answer['fields'] == []


# ---------------------------------------------------------------------------
# A real disagreement
# ---------------------------------------------------------------------------

def test_both_sides_changing_one_field_differently_is_a_question():
    theirs = card(org='Byron & Co')
    answer = diff(BASE, {'org': 'Lovelace Ltd'}, theirs)

    assert answer['auto'] is False
    row = next(r for r in answer['fields'] if r['path'] == 'org')
    assert row['kind'] == 'clash'
    assert row['base'] == 'Analytical Engines'
    assert row['mine'] == 'Lovelace Ltd'
    assert row['theirs'] == 'Byron & Co'


def test_one_disagreement_is_enough_to_ask():
    theirs = card(org='Byron & Co', email='ada@work.example')
    answer = diff(BASE, {'org': 'Lovelace Ltd', 'note': 'mine'}, theirs)
    assert answer['auto'] is False
    kinds = {row['path']: row['kind'] for row in answer['fields']}
    assert kinds['org'] == 'clash'
    assert kinds['note'] == 'auto'
    assert kinds['emails'] == 'auto'


def test_a_multi_valued_field_is_compared_whole():
    theirs = card(email='ada@work.example')
    answer = diff(BASE, {'emails': [{'value': 'ada@home.example', 'type': 'HOME'}]},
                  theirs)
    row = next(r for r in answer['fields'] if r['path'] == 'emails')
    assert row['kind'] == 'clash'
    assert row['mine'] == [['ada@home.example', 'HOME']]
    assert row['theirs'] == [['ada@work.example', 'WORK']]


# ---------------------------------------------------------------------------
# Without the version they started from
# ---------------------------------------------------------------------------

def test_two_way_asks_about_everything_that_differs():
    """Honest rather than optimistic.

    With no base there is no way to tell who moved, so guessing would mean
    silently overwriting somebody.
    """
    theirs = card(org='Byron & Co')
    answer = diff(None, {'org': 'Lovelace Ltd'}, theirs)

    assert answer['base_available'] is False
    assert answer['auto'] is False
    assert answer['fields'][0]['kind'] == 'clash'
    assert answer['fields'][0]['base'] is None


def test_two_way_says_nothing_about_fields_the_person_did_not_touch():
    theirs = card(org='Byron & Co')
    answer = diff(None, {'note': 'mine'}, theirs)
    # 'org' moved on the server, but without a base we cannot say it moved
    # *since* they loaded it, so it is not presented as a decision.
    assert {row['path'] for row in answer['fields']} == {'note'}


def test_a_card_that_cannot_be_read_offers_no_merge():
    answer = diff(BASE, {'note': 'mine'}, 'BEGIN:VCARD\r\nnot a vCard\r\n')
    assert answer == {'fields': [], 'auto': False, 'base_available': False}


# ---------------------------------------------------------------------------
# The snapshot itself
# ---------------------------------------------------------------------------

def test_a_snapshot_covers_the_fields_the_editor_owns_and_no_others():
    taken = snapshot(card(note='hello'))
    assert taken['display_name'] == 'Ada Lovelace'
    assert taken['name.family'] == 'Lovelace'
    assert taken['org'] == 'Analytical Engines'
    assert taken['emails'] == [['ada@example.org', 'WORK']]
    assert taken['note'] == 'hello'
    assert taken['address'] == {'street': '', 'city': '', 'postal': '', 'country': ''}


def test_a_snapshot_ignores_what_no_save_can_contend_over():
    """A property the editor cannot write survives both sides, every time."""
    with_extra = card().replace('END:VCARD', 'NICKNAME:Countess\r\nEND:VCARD')
    assert snapshot(with_extra) == snapshot(card())
