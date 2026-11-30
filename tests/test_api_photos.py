"""Photos: what goes in, what comes back, and what is never fetched.

The promise these defend is that a photo GUIVCard stores carries no metadata.
That promise lives on the server, not in the browser: whatever the interface
cropped, the bytes are decoded, straightened, stripped and bounded here.
"""

import io

import pytest
import requests_mock
from PIL import Image

from app.carddav import discovery
from app.carddav.sync import CACHE
from app.sessions import SESSIONS
from app.vcard.parse import contact_from_text
from tests.test_api_contacts import CRLF, card, dav_with
from tests.test_api_session import authenticated
from tests.test_api_writes import BOOK, dav

PLAIN = card('p1', 'Ada Lovelace')


def jpeg(width=1200, height=900, exif=None) -> bytes:
    buffer = io.BytesIO()
    image = Image.new('RGB', (width, height), (120, 40, 160))
    if exif is not None:
        image.save(buffer, 'JPEG', exif=exif)
    else:
        image.save(buffer, 'JPEG')
    return buffer.getvalue()


def exif_with_camera() -> bytes:
    """An EXIF block naming a camera, so its absence afterwards is provable."""
    image = Image.new('RGB', (10, 10))
    exif = image.getexif()
    exif[0x010F] = 'TestCamera'       # Make
    exif[0x0110] = 'TestModel'        # Model
    return exif.tobytes()


@pytest.fixture
def client():
    from app.app import app as flask_app
    flask_app.config['PROPAGATE_EXCEPTIONS'] = False
    with flask_app.test_client() as test_client:
        yield test_client
    SESSIONS._sessions.clear()
    CACHE.drop_account('alice')


def signed_in(client):
    token = authenticated(client)
    with dav_with(('p1.vcf', '"e1"', PLAIN)):
        client.get('/api/books/%s/contacts' % BOOK)
    return token


def upload(client, token, data, etag='"e1"', filename='p1.vcf', name='face.jpg'):
    return client.put(
        '/api/books/%s/contacts/%s/photo' % (BOOK, filename),
        data={'photo': (io.BytesIO(data), name)},
        content_type='multipart/form-data',
        headers={'X-CSRF-Token': token, 'If-Match': etag} if etag
        else {'X-CSRF-Token': token},
    )


def written(mocker) -> str:
    put = next(call for call in mocker.request_history
               if call.method == 'PUT' and call.path.endswith('.vcf'))
    return put.body.decode('utf-8')


# ---------------------------------------------------------------------------
# Uploading
# ---------------------------------------------------------------------------

def test_an_uploaded_photo_lands_on_the_card(client):
    token = signed_in(client)
    with dav(get={'status_code': 200, 'text': PLAIN, 'headers': {'ETag': '"e1"'}},
             put={'status_code': 204, 'headers': {'ETag': '"e2"'}}) as mocker:
        answer = upload(client, token, jpeg())
        body = written(mocker)

    assert answer.status_code == 200
    assert 'PHOTO' in body
    assert contact_from_text(body)['photo'] is not None


def test_the_camera_that_took_it_does_not_go_with_it(client):
    """The promise, kept on the server rather than in the browser."""
    token = signed_in(client)
    original = jpeg(exif=exif_with_camera())
    assert b'TestCamera' in original

    with dav(get={'status_code': 200, 'text': PLAIN, 'headers': {'ETag': '"e1"'}},
             put={'status_code': 204, 'headers': {'ETag': '"e2"'}}) as mocker:
        upload(client, token, original)
        stored = contact_from_text(written(mocker))

    import base64
    photo = base64.b64decode(stored['photo'])
    assert b'TestCamera' not in photo
    assert b'TestModel' not in photo


def test_a_large_photo_is_brought_within_bounds(client):
    token = signed_in(client)
    with dav(get={'status_code': 200, 'text': PLAIN, 'headers': {'ETag': '"e1"'}},
             put={'status_code': 204, 'headers': {'ETag': '"e2"'}}) as mocker:
        upload(client, token, jpeg(4000, 3000))
        stored = contact_from_text(written(mocker))

    import base64
    photo = base64.b64decode(stored['photo'])
    assert Image.open(io.BytesIO(photo)).size[0] <= 1024
    assert len(photo) <= 512 * 1024


def test_a_photo_replaces_only_the_photo(client):
    token = signed_in(client)
    with_fields = card('p1', 'Ada Lovelace', extra=(
        'EMAIL;TYPE=WORK:ada@example.org\nNICKNAME:Countess'))
    with dav(get={'status_code': 200, 'text': with_fields,
                  'headers': {'ETag': '"e1"'}},
             put={'status_code': 204, 'headers': {'ETag': '"e2"'}}) as mocker:
        upload(client, token, jpeg())
        body = written(mocker)

    assert 'ada@example.org' in body
    assert 'NICKNAME:Countess' in body


def test_something_that_is_not_an_image_is_refused(client):
    token = signed_in(client)
    with dav(get={'status_code': 200, 'text': PLAIN, 'headers': {'ETag': '"e1"'}},
             put={'status_code': 204}) as mocker:
        answer = upload(client, token, b'this is not an image' * 20)
        assert not [call for call in mocker.request_history
                    if call.method == 'PUT' and call.path.endswith('.vcf')]
    assert answer.status_code == 400
    assert answer.get_json()['error'] == 'validation'


def test_an_empty_upload_is_refused(client):
    token = signed_in(client)
    with dav():
        answer = upload(client, token, b'')
    assert answer.status_code == 400


def test_a_photo_upload_is_conditional_like_any_other_write(client):
    token = signed_in(client)
    with dav() as mocker:
        answer = upload(client, token, jpeg(), etag='')
        assert not [call for call in mocker.request_history if call.method == 'PUT']
    assert answer.status_code == 428


def test_a_photo_upload_still_needs_the_csrf_token(client):
    signed_in(client)
    with dav():
        answer = client.put(
            '/api/books/%s/contacts/p1.vcf/photo' % BOOK,
            data={'photo': (io.BytesIO(jpeg()), 'face.jpg')},
            content_type='multipart/form-data',
            headers={'If-Match': '"e1"'},
        )
    # Multipart is the one content type a form could also produce, so the
    # header token is what stands between this and a cross-site upload.
    assert answer.status_code == 403


def test_uploading_onto_a_card_that_moved_is_a_conflict(client):
    token = signed_in(client)
    changed = card('p1', 'Ada Byron')
    with dav(get={'status_code': 200, 'text': changed,
                  'headers': {'ETag': '"e9"'}}):
        answer = upload(client, token, jpeg())
    assert answer.status_code == 409
    assert answer.get_json()['current_etag'] == '"e9"'


# ---------------------------------------------------------------------------
# Removing
# ---------------------------------------------------------------------------

def test_removing_a_photo_leaves_the_rest_of_the_card(client):
    token = signed_in(client)
    import base64
    with_photo = card('p1', 'Ada Lovelace', extra=(
        'NICKNAME:Countess\n'
        'PHOTO;ENCODING=b;TYPE=JPEG:'
        + base64.b64encode(jpeg(80, 80)).decode('ascii')))

    with dav(get={'status_code': 200, 'text': with_photo,
                  'headers': {'ETag': '"e1"'}},
             put={'status_code': 204, 'headers': {'ETag': '"e2"'}}) as mocker:
        answer = client.delete('/api/books/%s/contacts/p1.vcf/photo' % BOOK,
                               headers={'X-CSRF-Token': token,
                                        'If-Match': '"e1"'})
        body = written(mocker)

    assert answer.status_code == 200
    assert 'PHOTO' not in body
    assert 'NICKNAME:Countess' in body


def test_removing_a_photo_is_conditional_too(client):
    token = signed_in(client)
    with dav():
        answer = client.delete('/api/books/%s/contacts/p1.vcf/photo' % BOOK,
                               headers={'X-CSRF-Token': token})
    assert answer.status_code == 428


# ---------------------------------------------------------------------------
# A photo the card only links to
# ---------------------------------------------------------------------------

LINKED = CRLF.join([
    'BEGIN:VCARD', 'VERSION:3.0', 'UID:u1', 'FN:Ada Lovelace',
    'N:Lovelace;Ada;;;',
    'PHOTO;VALUE=uri:https://photos.example/ada.jpg',
    'END:VCARD', '',
])


def test_a_linked_photo_is_reported_but_never_fetched(client):
    """Asking that host for it would tell them who is looking at whom, when."""
    signed_in(client)
    with dav_with(('u1.vcf', '"eu"', LINKED)) as mocker:
        # refresh=1, because the index this session already read is still
        # inside its freshness window and holds the other fixture.
        client.get('/api/books/%s/contacts?refresh=1' % BOOK)
        body = client.get('/api/books/%s/contacts/u1.vcf' % BOOK).get_json()
        outbound = {call.hostname for call in mocker.request_history}

    assert body['photo'] is None
    assert body['photo_uri'] == 'https://photos.example/ada.jpg'
    assert 'photos.example' not in outbound


def test_a_linked_photo_is_not_a_photo_to_serve(client):
    signed_in(client)
    with dav_with(('u1.vcf', '"eu"', LINKED)):
        client.get('/api/books/%s/contacts?refresh=1' % BOOK)
        answer = client.get('/api/books/%s/contacts/u1.vcf/photo' % BOOK)
    assert answer.status_code == 404


def test_a_contact_with_a_linked_photo_shows_no_photo_in_the_list(client):
    signed_in(client)
    with dav_with(('u1.vcf', '"eu"', LINKED)):
        index = client.get('/api/books/%s/contacts?refresh=1' % BOOK).get_json()
    row = next(r for r in index['contacts'] if r['uid'] == 'u1')
    # So the list draws initials rather than requesting something it will not
    # get, or worse, something from another host.
    assert row['has_photo'] is False
    assert row['photo_url'] is None


def test_requests_mock_sees_every_host_we_talk_to():
    # Guards the assertion above: if the mocker stopped recording hostnames,
    # 'photos.example' not in outbound would pass for the wrong reason.
    with requests_mock.Mocker() as mocker:
        mocker.register_uri('GET', requests_mock.ANY, text='x')
        import requests
        requests.get('http://radicale.invalid:5232/x')
        assert {call.hostname for call in mocker.request_history} == {
            'radicale.invalid'}
