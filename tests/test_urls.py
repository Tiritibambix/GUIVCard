"""The SSRF posture, pinned.

Every assertion here exists because a specific mistake is possible: a filename
allowlist that locks out cards written by DAVx5 or Apple, an href from a
hostile server that walks us into another account, a path segment that reaches
the URL with a traversal still in it.
"""

import pytest

from app import config
from app.carddav import urls


# ---------------------------------------------------------------------------
# sanitize_username — unchanged behaviour, kept under test after the move
# ---------------------------------------------------------------------------

@pytest.mark.parametrize('name', ['alice', 'Bob.Smith', 'user_1', 'a-b.c_d', '0'])
def test_username_accepts_radicale_names(name):
    assert urls.sanitize_username(name) == name


@pytest.mark.parametrize('name', [
    '', 'a/b', '../etc', 'a b', 'a:b', 'a@b', 'a%2fb', 'a\\b', 'a\x00b', 'héloïse',
])
def test_username_rejects_anything_structural(name):
    with pytest.raises(ValueError):
        urls.sanitize_username(name)


# ---------------------------------------------------------------------------
# safe_filename
# ---------------------------------------------------------------------------

@pytest.mark.parametrize('name', [
    '3f0c9b1d.vcf',
    # DAVx5 names a card after its UID, colons included.
    'urn:uuid:9b1d4c7a-0e3f-4a21-9f2e-1c7d5b8a6e40.vcf',
    # Apple writes names carrying an at sign.
    'jean@acme.example.vcf',
    # A literal percent sequence is part of the name, not a separator.
    'a%2fb.vcf',
    'UPPERCASE.VCF',
    'contact (1).vcf',
    'accentué.vcf',
    'a' * 251 + '.vcf',
])
def test_filename_accepts_what_real_clients_write(name):
    assert urls.safe_filename(name) == name


@pytest.mark.parametrize('name', [
    '',
    '..',
    '.',
    '../x.vcf',
    'a/b.vcf',
    '/abs.vcf',
    'back\\slash.vcf',
    'nul\x00.vcf',
    'newline\n.vcf',
    'notacard.txt',
    'novcfsuffix',
    '.vcf',  # a suffix with no stem is not a name
    ' leading.vcf',
    'trailing.vcf ',
    'a' * 252 + '.vcf',
])
def test_filename_rejects_everything_structural(name):
    with pytest.raises(ValueError):
        urls.safe_filename(name)


def test_filename_rejects_a_non_string():
    with pytest.raises(ValueError):
        urls.safe_filename(None)


# ---------------------------------------------------------------------------
# is_descendant — segment-wise, not a string prefix
# ---------------------------------------------------------------------------

def test_descendant_compares_segments_not_prefixes():
    assert urls.is_descendant('/alice/contacts/', '/alice/')
    assert urls.is_descendant('/alice/', '/alice/')
    assert urls.is_descendant('/alice/a/b/c.vcf', '/alice')
    # The bug a string prefix would introduce.
    assert not urls.is_descendant('/alice2/contacts/', '/alice/')
    assert not urls.is_descendant('/bob/contacts/', '/alice/')
    assert urls.is_descendant('/anything/', '/')


# ---------------------------------------------------------------------------
# normalize_href — laundering what the server sent us
# ---------------------------------------------------------------------------

def test_href_keeps_the_path_and_decodes_once():
    assert urls.normalize_href('/alice/contacts/', '/alice/') == '/alice/contacts/'
    assert urls.normalize_href('/alice/my%20book/', '/alice/') == '/alice/my book/'


def test_href_accepts_an_absolute_url_on_the_configured_server():
    href = '%s://%s/alice/contacts/' % (config.FIXED_SCHEME, config.FIXED_NETLOC)
    assert urls.normalize_href(href, '/alice/') == '/alice/contacts/'


@pytest.mark.parametrize('href', [
    'http://evil.example/alice/contacts/',
    'https://radicale.invalid:5232/alice/contacts/',   # right host, wrong scheme
    'http://radicale.invalid:9999/alice/contacts/',    # right host, wrong port
])
def test_href_rejects_another_origin(href):
    with pytest.raises(ValueError):
        urls.normalize_href(href, '/alice/')


@pytest.mark.parametrize('href', [
    '/alice/../bob/contacts/',
    '/alice/./contacts/',
    '/alice//contacts/',
    'relative/contacts/',
    '/alice/back\\slash/',
    '/alice/nul\x00/',
    '',
    '   ',
])
def test_href_rejects_anything_not_in_normal_form(href):
    with pytest.raises(ValueError):
        urls.normalize_href(href, '/alice/')


def test_href_rejects_an_escape_from_the_home_set():
    # A percent-encoded traversal decodes to '..' and must not be resolved.
    with pytest.raises(ValueError):
        urls.normalize_href('/alice/%2e%2e/bob/contacts/', '/alice/')
    with pytest.raises(ValueError):
        urls.normalize_href('/bob/contacts/', '/alice/')


def test_href_keeps_a_collections_trailing_slash_and_an_items_lack_of_one():
    assert urls.normalize_href('/alice/book/', '/alice/').endswith('/')
    assert not urls.normalize_href('/alice/book/c.vcf', '/alice/').endswith('/')


# ---------------------------------------------------------------------------
# URL assembly
# ---------------------------------------------------------------------------

def test_principal_url_substitutes_the_username_into_the_path_only():
    url = urls.build_principal_url('alice')
    assert url == 'http://radicale.invalid:5232/alice/'


def test_principal_url_refuses_an_invalid_username():
    with pytest.raises(ValueError):
        urls.build_principal_url('../bob')


def test_collection_url_always_ends_in_a_slash():
    assert urls.build_collection_url('/alice/book') == 'http://radicale.invalid:5232/alice/book/'
    assert urls.build_collection_url('/alice/book/') == 'http://radicale.invalid:5232/alice/book/'


def test_item_url_quotes_the_filename_without_breaking_the_path():
    url = urls.build_item_url('/alice/book/', 'urn:uuid:9b1d.vcf')
    assert url == 'http://radicale.invalid:5232/alice/book/urn%3Auuid%3A9b1d.vcf'
    # A literal percent in the name survives as a literal percent.
    assert urls.build_item_url('/alice/book/', 'a%2fb.vcf').endswith('/a%252fb.vcf')


def test_item_url_refuses_a_traversal():
    with pytest.raises(ValueError):
        urls.build_item_url('/alice/book/', '../../etc/passwd.vcf')


def test_item_url_keeps_a_space_encoded():
    assert urls.build_item_url('/alice/my book/', 'a b.vcf') \
        == 'http://radicale.invalid:5232/alice/my%20book/a%20b.vcf'


def test_assembly_never_carries_the_query_onto_an_item():
    # The configured template may carry a query; a card's URL must not.
    assert '?' not in urls.build_item_url('/alice/book/', 'c.vcf')
