"""The application against a real Radicale.

These assert what the rest of the suite structurally cannot: that a card
survives a round trip through a real server, proven by reading the bytes back
off its disk; that If-Match is actually honoured; that a delta really does
fetch one card and not the book.

Each one also records an answer about Radicale's behaviour, which is what
docs/compatibility.md reports.
"""

import io
import os

import pytest

from tests.integration.conftest import USERNAME, card, on_disk


def book_id(session, name='Personal') -> str:
    return session['books'][name]['book_id']


def contacts(client, session, name='Personal', refresh=False):
    path = '/api/books/%s/contacts' % book_id(session, name)
    if refresh:
        path += '?refresh=1'
    answer = client.get(path)
    assert answer.status_code == 200, answer.get_json()
    return answer.get_json()


# ---------------------------------------------------------------------------
# Discovery
# ---------------------------------------------------------------------------

def test_discovery_finds_both_books_and_names_the_unnamed_one(session):
    assert len(session['books']) == 2
    assert 'Personal' in session['books']
    # Radicale answers with a name of its own for a collection whose props
    # carry none: the account and the path, 'alice/unnamed'. Shown as it came
    # rather than tidied, because second-guessing a server's own answer is
    # how an interface starts lying about what is on the other end.
    other = next(name for name in session['books'] if name != 'Personal')
    assert other.endswith('unnamed')


def test_radicale_reports_what_discovery_hopes_for(session):
    personal = session['books']['Personal']
    assert personal['ctag']
    # Recorded in docs/compatibility.md: Radicale does support sync-collection.
    assert personal['supports_sync'] is True
    assert personal['read_only'] is False


# ---------------------------------------------------------------------------
# Preservation, proven at the storage layer
# ---------------------------------------------------------------------------

def test_a_rich_card_survives_an_edit_that_did_not_concern_it(
        client, session, radicale):
    """The assertion the unit suite cannot make.

    Everything on the card is still there afterwards, read back from the file
    Radicale actually wrote.
    """
    index = contacts(client, session)
    row = next(r for r in index['contacts'] if r['uid'] == 'rich-1')

    answer = client.patch(
        '/api/books/%s/contacts/%s' % (book_id(session), row['filename']),
        json={'note': 'Edited by the test'},
        headers={**session['headers'], 'If-Match': row['etag']})
    assert answer.status_code == 200, answer.get_json()

    stored = on_disk(radicale, 'personal', row['filename'])
    # vobject upper-cases property names on the way out, and vCard names are
    # case-insensitive, so the comparison is too. The group prefix, which is
    # what actually matters here, is preserved as written.
    stored_upper = stored.upper()
    for property_name in (
            'NICKNAME:Jeannot',
            'TITLE:Senior Engineer',
            'IMPP:xmpp:jean@chat.example',
            'X-PHONETIC-FIRST-NAME:Jahn',
            'X-CUSTOM-FIELD:something GUIVCard has never heard of',
            'CATEGORIES:Friends',
            'item1.X-ABLabel',
            'item2.X-ABLabel:Bureau',
            'URL:https://example.org',
    ):
        assert property_name.upper() in stored_upper, property_name

    # The structured components the editor cannot reach.
    assert 'N:Dupont;Jean;Marie;Dr.;PhD' in stored
    assert 'R&D' in stored and 'Team 4' in stored
    # And Apple's year-less birthday convention, unchanged.
    assert 'X-APPLE-OMIT-YEAR' in stored_upper
    assert 'NOTE:Edited by the test' in stored


def test_an_apple_grouped_label_is_read_as_the_kind_it_is(client, session):
    index = contacts(client, session)
    row = next(r for r in index['contacts'] if r['uid'] == 'rich-1')
    detail = client.get('/api/books/%s/contacts/%s'
                        % (book_id(session), row['filename'])).get_json()
    assert detail['emails'][0]['type'] == 'WORK'
    assert detail['phones'][0]['label'] == 'Bureau'
    # A year-less birthday reports no year rather than inventing 1604.
    assert detail['birthday']['parts'] == {'day': 17, 'month': 5, 'year': None}


def test_sorting_files_an_accented_name_where_a_reader_expects(client, session):
    index = contacts(client, session)
    families = [row['family_name'] for row in index['contacts']]
    # Dupont, Élodie, Hopper, Lovelace: É folds to E and files between D and
    # H, rather than after Z as a plain lowercase would put it.
    assert families == ['Dupont', 'Élodie', 'Hopper', 'Lovelace']


# ---------------------------------------------------------------------------
# Conditional writes, against a server that really enforces them
# ---------------------------------------------------------------------------

def test_if_match_is_honoured_and_the_stale_write_changes_nothing(
        client, session, radicale, dav):
    index = contacts(client, session)
    row = next(r for r in index['contacts'] if r['uid'] == 'seed-1')
    stale_etag = row['etag']

    # Somebody else writes first.
    changed = card('seed-1', 'Ada', 'Byron', note='changed out of band')
    out_of_band = dav('PUT', radicale['base'],
                      '/%s/personal/%s' % (USERNAME, row['filename']),
                      data=changed.encode('utf-8'),
                      headers={'Content-Type': 'text/vcard; charset=utf-8',
                               'If-Match': stale_etag})
    assert out_of_band.status_code in (200, 204)
    before = on_disk(radicale, 'personal', row['filename'])

    answer = client.patch(
        '/api/books/%s/contacts/%s' % (book_id(session), row['filename']),
        json={'note': 'mine'},
        headers={**session['headers'], 'If-Match': stale_etag})

    assert answer.status_code == 409
    body = answer.get_json()
    assert body['current']['note'] == 'changed out of band'
    assert body['submitted'] == {'note': 'mine'}
    # Nothing was written: the file is byte for byte what the other write left.
    assert on_disk(radicale, 'personal', row['filename']) == before


def test_a_race_nobody_disagrees_about_is_reported_as_settleable(
        client, session, radicale, dav):
    """Both changed the card; only one changed any given field."""
    index = contacts(client, session)
    row = next(r for r in index['contacts'] if r['uid'] == 'seed-2')

    changed = card('seed-2', 'Grace', 'Hopper',
                   email='grace@example.org', org='US Navy')
    dav('PUT', radicale['base'], '/%s/personal/%s' % (USERNAME, row['filename']),
        data=changed.encode('utf-8'),
        headers={'Content-Type': 'text/vcard; charset=utf-8',
                 'If-Match': row['etag']})

    answer = client.patch(
        '/api/books/%s/contacts/%s' % (book_id(session), row['filename']),
        json={'note': 'mine'},
        headers={**session['headers'], 'If-Match': row['etag']})

    body = answer.get_json()
    assert answer.status_code == 409
    assert body['auto'] is True          # the interface retries by itself
    assert {field['path'] for field in body['fields']} == {'note', 'org'}


def test_a_write_without_if_match_reaches_the_server_not_at_all(
        client, session, radicale):
    index = contacts(client, session)
    row = next(r for r in index['contacts'] if r['uid'] == 'seed-1')
    before = on_disk(radicale, 'personal', row['filename'])

    answer = client.patch(
        '/api/books/%s/contacts/%s' % (book_id(session), row['filename']),
        json={'note': 'unconditional'}, headers=session['headers'])

    assert answer.status_code == 428
    assert on_disk(radicale, 'personal', row['filename']) == before


# ---------------------------------------------------------------------------
# The delta
# ---------------------------------------------------------------------------

def test_one_card_changing_costs_one_card_fetched(client, session, radicale, dav,
                                                monkeypatch):
    """Asserted by counting what was asked, never with timing.

    Until this counted, it passed against a cache that answered every change
    by reading the whole book: it only checked the change arrived, and a full
    read delivers that too.
    """
    from app.carddav import sync as sync_module

    contacts(client, session)                 # warm
    index = contacts(client, session, refresh=True)
    row = next(r for r in index['contacts'] if r['uid'] == 'seed-3')

    cache = next(iter(sync_module.CACHE._books.values()))
    assert cache.supports_sync is True
    assert cache.sync_token

    changed = card('seed-3', 'Zoé', 'Élodie', note='changed out of band')
    dav('PUT', radicale['base'], '/%s/personal/%s' % (USERNAME, row['filename']),
        data=changed.encode('utf-8'),
        headers={'Content-Type': 'text/vcard; charset=utf-8',
                 'If-Match': row['etag']})

    full_reads, fetched = [], []
    real_query, real_multiget = (sync_module.report_addressbook_query,
                                 sync_module.report_multiget)

    def counted_query(*args, **kwargs):
        full_reads.append(1)
        return real_query(*args, **kwargs)

    def counted_multiget(client_, url, hrefs):
        fetched.extend(hrefs)
        return real_multiget(client_, url, hrefs)

    monkeypatch.setattr(sync_module, 'report_addressbook_query', counted_query)
    monkeypatch.setattr(sync_module, 'report_multiget', counted_multiget)

    cache.last_checked = 0
    after = contacts(client, session)
    found = next(r for r in after['contacts'] if r['uid'] == 'seed-3')
    assert 'changed out of band' in found['search']
    assert full_reads == []
    assert [href.rsplit('/', 1)[-1] for href in fetched] == [row['filename']]


def test_a_removal_made_elsewhere_reaches_the_list(client, session, radicale, dav):
    index = contacts(client, session)
    row = next(r for r in index['contacts'] if r['uid'] == 'seed-2')

    dav('DELETE', radicale['base'],
        '/%s/personal/%s' % (USERNAME, row['filename']))

    after = contacts(client, session, refresh=True)
    assert all(r['uid'] != 'seed-2' for r in after['contacts'])


# ---------------------------------------------------------------------------
# Photos, stripped where it counts
# ---------------------------------------------------------------------------

def jpeg_with_camera() -> bytes:
    import io as _io
    from PIL import Image
    image = Image.new('RGB', (1800, 1400), (90, 60, 160))
    exif = image.getexif()
    exif[0x010F] = 'TestCamera'
    exif[0x0110] = 'TestModel'
    buffer = _io.BytesIO()
    image.save(buffer, 'JPEG', exif=exif.tobytes())
    return buffer.getvalue()


def test_a_photo_reaches_the_disk_without_the_camera_that_took_it(
        client, session, radicale):
    original = jpeg_with_camera()
    assert b'TestCamera' in original

    index = contacts(client, session)
    row = next(r for r in index['contacts'] if r['uid'] == 'seed-1')

    answer = client.put(
        '/api/books/%s/contacts/%s/photo' % (book_id(session), row['filename']),
        data={'photo': (io.BytesIO(original), 'face.jpg')},
        content_type='multipart/form-data',
        headers={**session['headers'], 'If-Match': row['etag']})
    assert answer.status_code == 200, answer.get_json()

    # Proven at the storage layer, not in the unit under test.
    stored = on_disk(radicale, 'personal', row['filename'])
    assert 'PHOTO' in stored
    import base64
    payload = stored.split('PHOTO;', 1)[1].split(':', 1)[1]
    raw = base64.b64decode(''.join(payload.split()).split('END:VCARD')[0]
                           .replace('\\r\\n', ''), validate=False)
    assert b'TestCamera' not in raw
    assert b'TestModel' not in raw


# ---------------------------------------------------------------------------
# Books, groups, move, transfer
# ---------------------------------------------------------------------------

def test_a_book_can_be_made_renamed_and_removed(client, session, radicale):
    made = client.post('/api/books', json={'display_name': 'Work',
                                           'color': '#6bcb77'},
                       headers=session['headers'])
    assert made.status_code == 201, made.get_json()
    book = made.get_json()

    # Recorded in docs/compatibility.md: Radicale does store a colour on an
    # address book, which was expected to be calendar-only.
    assert book['color'] == '#6bcb77'
    assert 'color' in book['writable_props']

    renamed = client.patch('/api/books/%s' % book['book_id'],
                           json={'display_name': 'Work 2026'},
                           headers=session['headers'])
    assert renamed.get_json()['display_name'] == 'Work 2026'
    # A rename is a PROPPATCH, so the path is unchanged and no synced client
    # loses its place.
    assert renamed.get_json()['path_hint'] == book['path_hint']

    wrong = client.delete('/api/books/%s?confirm_count=99' % book['book_id'],
                          headers=session['headers'])
    assert wrong.status_code == 409

    gone = client.delete('/api/books/%s?confirm_count=0' % book['book_id'],
                         headers=session['headers'])
    assert gone.status_code == 204
    assert not os.path.exists(os.path.join(radicale['root'], book['path_hint']))


def test_a_group_card_is_written_in_the_form_clients_read(
        client, session, radicale):
    index = contacts(client, session)
    members = [row['uid'] for row in index['contacts'][:2]]

    made = client.post('/api/books/%s/groups' % book_id(session),
                       json={'name': 'Family', 'member_uids': members},
                       headers=session['headers'])
    assert made.status_code == 201, made.get_json()
    group = made.get_json()

    stored = on_disk(radicale, 'personal', group['filename'])
    assert 'X-ADDRESSBOOKSERVER-KIND:group' in stored
    assert stored.count('X-ADDRESSBOOKSERVER-MEMBER') == 2

    listed = client.get('/api/books/%s/groups' % book_id(session)).get_json()
    found = next(item for item in listed['groups'] if item['name'] == 'Family')
    assert len(found['member_ids']) == 2
    assert found['unresolved'] == 0

    # A group is not a contact.
    assert all(row['uid'] != group['uid']
               for row in contacts(client, session, refresh=True)['contacts'])


def test_a_contact_keeps_its_uid_when_it_moves(client, session, radicale):
    made = client.post('/api/books', json={'display_name': 'Elsewhere'},
                       headers=session['headers'])
    target = made.get_json()

    index = contacts(client, session)
    row = next(r for r in index['contacts'] if r['uid'] == 'seed-1')

    moved = client.post(
        '/api/books/%s/contacts/%s/move' % (book_id(session), row['filename']),
        json={'target_book_id': target['book_id']},
        headers={**session['headers'], 'If-Match': row['etag']})
    assert moved.status_code == 200, moved.get_json()
    assert moved.get_json()['moved'] is True

    stored = on_disk(radicale, target['path_hint'], moved.get_json()['filename'])
    # Changing it would make every synced client see a deletion and an
    # unrelated creation.
    assert 'UID:seed-1' in stored
    assert not os.path.exists(
        os.path.join(radicale['root'], 'personal', row['filename']))


def test_export_then_import_is_idempotent(client, session):
    made = client.post('/api/books', json={'display_name': 'Copy'},
                       headers=session['headers'])
    target = made.get_json()['book_id']

    dump = client.get('/api/books/%s/export' % book_id(session))
    assert dump.status_code == 200
    assert dump.mimetype == 'text/vcard'

    first = client.post('/api/books/%s/import' % target,
                        data={'vcf': (io.BytesIO(dump.data), 'contacts.vcf')},
                        content_type='multipart/form-data',
                        headers=session['headers']).get_json()
    assert first['added'] > 0

    again = client.post('/api/books/%s/import' % target,
                        data={'vcf': (io.BytesIO(dump.data), 'contacts.vcf')},
                        content_type='multipart/form-data',
                        headers=session['headers']).get_json()
    # A card already here is never overwritten from a file.
    assert again['added'] == 0
    assert again['already_here'] == first['added']


def test_starring_a_contact_reaches_the_card_as_a_visible_label(
        client, session, radicale):
    index = contacts(client, session)
    row = next(r for r in index['contacts'] if r['uid'] == 'seed-3')

    answer = client.put(
        '/api/books/%s/contacts/%s/favourite' % (book_id(session), row['filename']),
        json={'favourite': True},
        headers={**session['headers'], 'If-Match': row['etag']})
    assert answer.status_code == 200, answer.get_json()

    stored = on_disk(radicale, 'personal', row['filename'])
    # A label every other client understands, rather than an extension most
    # of them strip.
    assert 'CATEGORIES:Favorites' in stored


@pytest.mark.parametrize('path', ['/api/books', '/api/sync'])
def test_the_application_never_talks_to_anywhere_else(client, session, path):
    answer = client.get(path)
    assert answer.status_code == 200
    assert 'Access-Control-Allow-Origin' not in answer.headers
