"""Serving the interface, and the policy that comes with it.

The point of these: the interface's Content-Security-Policy must be strictly
tighter than the page it replaces, the JSON API must not inherit a policy
meant for a document, and the catch-all route must never shadow a fixed one.
"""

import pytest

from app import spa


@pytest.fixture
def client():
    from app.app import app as flask_app
    flask_app.config['PROPAGATE_EXCEPTIONS'] = False
    with flask_app.test_client() as test_client:
        yield test_client


def policy(response) -> str:
    return response.headers.get('Content-Security-Policy', '')


# ---------------------------------------------------------------------------
# The document
# ---------------------------------------------------------------------------

def test_the_interface_is_served_at_the_root(client):
    answer = client.get('/')
    assert answer.status_code in (200, 503)
    assert answer.mimetype == 'text/html'


def test_a_client_route_serves_the_same_document(client):
    """So that reloading on a contact's own URL works."""
    deep = client.get('/books/abc123/contacts/c1.vcf')
    assert deep.status_code == client.get('/').status_code
    assert policy(deep) == spa.CSP


def test_the_catch_all_never_shadows_a_fixed_route(client):
    # The API keeps answering JSON rather than an HTML document, and the
    # static files keep being served rather than becoming client routes.
    assert client.get('/api/health/live').mimetype == 'application/json'
    assert client.get('/static/app/index.html').status_code in (200, 404)
    # Everything else is the interface's to route, including the paths the
    # page this replaced used to own.
    assert client.get('/login').mimetype == 'text/html'


def test_an_unknown_api_path_answers_json_not_the_document(client):
    """The catch-all must not answer for the API.

    A client parsing JSON would otherwise be handed an HTML document instead
    of a code it can act on.
    """
    answer = client.get('/api/nope')
    assert answer.status_code == 404
    assert answer.get_json()['error'] == 'not_found'


def test_the_document_is_never_cached(client):
    # It names the hashed assets, so a stale copy names assets that are gone.
    assert client.get('/').headers['Cache-Control'] == 'no-cache'


# ---------------------------------------------------------------------------
# The policy
# ---------------------------------------------------------------------------

def test_the_interface_needs_no_script_nonce(client):
    """The nonce existed only for the old page's one inline script block.

    An interface built into hashed files needs 'self' and nothing more, so
    dropping the nonce is a tightening, not a regression.
    """
    assert 'nonce-' not in policy(client.get('/'))
    assert "script-src 'self'" in policy(client.get('/'))


def test_the_interface_loads_nothing_from_anywhere_else(client):
    found = policy(client.get('/'))
    assert "default-src 'none'" in found
    assert 'https://' not in found          # no font host, no CDN
    assert 'data:' not in found             # no asset is inlined
    # blob: is the cropper's preview, and the only exception.
    assert "img-src 'self' blob:" in found
    assert "object-src 'none'" in found
    assert "base-uri 'none'" in found
    assert "frame-ancestors 'none'" in found


def test_inline_style_blocks_are_not_allowed_even_though_attributes_are(client):
    found = policy(client.get('/'))
    # A book's colour arrives as data and reaches the page as a style
    # attribute, which cannot execute script. An inline <style> block, which
    # the old page did allow, is refused.
    assert "style-src 'self'" in found
    assert "style-src-attr 'unsafe-inline'" in found
    assert "style-src 'self' 'unsafe-inline'" not in found


def test_the_bundles_own_assets_get_the_interfaces_policy(client):
    answer = client.get('/static/app/index.html')
    if answer.status_code == 404:
        pytest.skip('the interface has not been built in this checkout')
    assert policy(answer) == spa.CSP


def test_a_json_response_is_allowed_nothing_at_all(client):
    found = policy(client.get('/api/health/live'))
    assert found.startswith("default-src 'none'")
    assert 'nonce-' not in found


def test_the_security_headers_are_on_the_document(client):
    headers = client.get('/').headers
    assert headers['X-Frame-Options'] == 'DENY'
    assert headers['X-Content-Type-Options'] == 'nosniff'
    assert headers['Referrer-Policy'] == 'no-referrer'


# ---------------------------------------------------------------------------
# A checkout with no bundle
# ---------------------------------------------------------------------------

def test_a_missing_bundle_says_what_to_run(client, monkeypatch):
    monkeypatch.setattr(spa, 'bundle_path', lambda: '/nowhere/index.html')
    answer = client.get('/')
    assert answer.status_code == 503
    assert b'npm run build' in answer.data
    # And it says the API is unaffected, because it is.
    assert b'/api' in answer.data
