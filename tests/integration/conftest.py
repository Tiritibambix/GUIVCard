"""A real Radicale, started for the session and thrown away after.

No Docker: Radicale is a pip install, so it runs from the same virtual
environment as the tests. The collection root is seeded by writing Radicale's
own on-disk layout directly, which is both the fastest fixture and the natural
way to produce the case a server would otherwise never give us — an address
book with no displayname.

These tests are slower than the rest and they talk to a socket. They are worth
it: they are the only ones that can prove a card survived a round trip through
a real server, by reading the bytes back off its disk.
"""

import io
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest
import requests
from passlib.hash import sha512_crypt  # Radicale's own dependency

USERNAME = 'alice'
PASSWORD = 'secret'

CRLF = '\r\n'


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def card(uid: str, given: str, family: str, **extra) -> str:
    lines = [
        'BEGIN:VCARD', 'VERSION:3.0', 'UID:%s' % uid,
        'FN:%s %s' % (given, family),
        'N:%s;%s;;;' % (family, given),
    ]
    for name, value in extra.items():
        lines.append('%s:%s' % (name.replace('_', '-').upper(), value))
    return CRLF.join(lines + ['END:VCARD', ''])


#: A card with the kind of content Apple Contacts and DAVx5 actually write.
RICH = CRLF.join([
    'BEGIN:VCARD', 'VERSION:3.0', 'UID:rich-1',
    'FN:Dr. Jean-Marie Dupont',
    'N:Dupont;Jean;Marie;Dr.;PhD',
    'ORG:Acme Corp;R&D;Team 4',
    'TITLE:Senior Engineer',
    'NICKNAME:Jeannot',
    'item1.EMAIL;TYPE=INTERNET;TYPE=PREF:jean@acme.example',
    'item1.X-ABLabel:_$!<Work>!$_',
    'item2.TEL:+33100000002',
    'item2.X-ABLabel:Bureau',
    'TEL;TYPE=CELL:+33600000099',
    'ADR;TYPE=HOME:PoBox 42;Apt 7;1 rue de la Paix;Paris;Ile-de-France;75001;France',
    'URL:https://example.org',
    'BDAY;X-APPLE-OMIT-YEAR=1604:1604-05-17',
    r'NOTE:Met at a conference.\nSecond line.',
    'CATEGORIES:Friends',
    'IMPP:xmpp:jean@chat.example',
    'X-PHONETIC-FIRST-NAME:Jahn',
    'X-CUSTOM-FIELD:something GUIVCard has never heard of',
    'END:VCARD', '',
])


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with io.open(path, 'w', encoding='utf-8', newline='') as handle:
        handle.write(text)


@pytest.fixture(scope='session')
def radicale(tmp_path_factory):
    """A running Radicale, seeded with two address books."""
    root = tmp_path_factory.mktemp('radicale')
    collections = root / 'collections'
    port = free_port()

    # Hashed, as a real deployment would store it. The fewest rounds allowed:
    # Radicale checks it on every request, and this is a test account.
    _write(root / 'users', '%s:%s\n' % (
        USERNAME, sha512_crypt.using(rounds=1000).hash(PASSWORD)))
    _write(root / 'radicale.conf', '\n'.join([
        '[server]', 'hosts = 127.0.0.1:%d' % port,
        '[auth]', 'type = htpasswd',
        'htpasswd_filename = %s' % (root / 'users'),
        'htpasswd_encryption = sha512',
        '[storage]', 'filesystem_folder = %s' % collections,
        '[rights]', 'type = owner_only', '',
    ]))

    home = collections / 'collection-root' / USERNAME
    personal = home / 'personal'
    _write(personal / '.Radicale.props',
           json.dumps({'tag': 'VADDRESSBOOK', 'D:displayname': 'Personal'}))
    # Deliberately no displayname: a book created by hand on disk has none,
    # and the fallback to the path segment is only exercised by one like this.
    _write(home / 'unnamed' / '.Radicale.props', json.dumps({'tag': 'VADDRESSBOOK'}))

    _write(personal / 'rich-1.vcf', RICH)
    for index, (given, family) in enumerate(
            [('Ada', 'Lovelace'), ('Grace', 'Hopper'), ('Zoé', 'Élodie')], start=1):
        _write(personal / ('seed-%d.vcf' % index),
               card('seed-%d' % index, given, family,
                    email='%s@example.org' % given.lower()))

    # Its log goes to a file rather than a pipe: Radicale logs every request,
    # and a pipe nobody reads fills up and blocks the server mid-test.
    log_path = root / 'radicale.log'
    log = io.open(log_path, 'w', encoding='utf-8')
    process = subprocess.Popen(
        [sys.executable, '-m', 'radicale', '--config', str(root / 'radicale.conf')],
        stdout=log, stderr=subprocess.STDOUT,
    )

    base = 'http://127.0.0.1:%d' % port
    for _ in range(80):
        if process.poll() is not None:
            log.close()
            raise RuntimeError('Radicale would not start. Its log said:\n'
                               + io.open(log_path, encoding='utf-8').read()[-2000:])
        try:
            answer = requests.request(
                'PROPFIND', '%s/%s/' % (base, USERNAME),
                auth=(USERNAME, PASSWORD), headers={'Depth': '0'}, timeout=1)
            if answer.status_code == 207:
                break
        except requests.RequestException:
            pass
        time.sleep(0.25)
    else:
        process.terminate()
        log.close()
        raise RuntimeError('Radicale did not answer in time. Its log said:\n'
                           + io.open(log_path, encoding='utf-8').read()[-2000:])

    yield {'base': base, 'root': collections / 'collection-root' / USERNAME,
           'port': port}

    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
    log.close()


@pytest.fixture
def client(radicale, monkeypatch):
    """The real application, pointed at the real Radicale."""
    from app import config
    from app.carddav import urls
    from app.carddav.sync import CACHE
    from app.sessions import SESSIONS

    monkeypatch.setattr(config, 'FIXED_SCHEME', 'http')
    monkeypatch.setattr(config, 'FIXED_NETLOC', '127.0.0.1:%d' % radicale['port'])
    monkeypatch.setattr(config, 'FIXED_PATH_TEMPLATE', '/{username}/')
    monkeypatch.setattr(config, 'FIXED_QUERY', '')
    monkeypatch.setattr(config, 'FIXED_FRAGMENT', '')
    monkeypatch.setattr(config, 'CARDDAV_SCOPE', 'discover')
    # The freshness window would otherwise hide a change made out of band in
    # the same second, which is exactly what several of these tests make.
    monkeypatch.setattr(config, 'FRESH_WINDOW_SECONDS', 0)
    monkeypatch.setattr(urls.config, 'FIXED_NETLOC', config.FIXED_NETLOC)

    from app.app import app as flask_app
    flask_app.config['PROPAGATE_EXCEPTIONS'] = False

    with flask_app.test_client() as test_client:
        yield test_client

    SESSIONS._sessions.clear()
    CACHE.drop_account(USERNAME)


@pytest.fixture
def session(client):
    """Signed in, with the CSRF token and the discovered books."""
    answer = client.post('/api/session',
                         json={'username': USERNAME, 'password': PASSWORD})
    assert answer.status_code == 200, answer.get_json()
    body = answer.get_json()
    return {
        'token': body['csrf_token'],
        'books': {book['display_name']: book for book in body['books']},
        'headers': {'X-CSRF-Token': body['csrf_token']},
    }


@pytest.fixture
def dav():
    """A second client, for changing things behind the application's back."""
    def call(method, base, path, **kwargs):
        return requests.request(method, base + path,
                                auth=(USERNAME, PASSWORD), timeout=5, **kwargs)
    return call


def on_disk(radicale, book: str, filename: str) -> str:
    return io.open(os.path.join(radicale['root'], book, filename),
                   encoding='utf-8').read()
