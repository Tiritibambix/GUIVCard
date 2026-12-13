"""Settings read from the environment at import time."""

import importlib
import logging

import pytest

from app import config


@pytest.fixture
def reload_config(monkeypatch):
    def load(**env):
        for name, value in env.items():
            monkeypatch.setenv(name, value)
        return importlib.reload(config)
    yield load
    monkeypatch.undo()
    importlib.reload(config)


def test_the_example_key_from_docker_compose_is_never_used(reload_config, caplog):
    """docker-compose.yml is public, and so is its placeholder key."""
    loaded = reload_config(SECRET_KEY=config.EXAMPLE_SECRET_KEY,
                           CARDDAV_URL='https://dav.example.org/{username}/')
    assert loaded.SECRET_KEY != loaded.EXAMPLE_SECRET_KEY
    assert loaded.SECRET_KEY_IS_EPHEMERAL
    with caplog.at_level(logging.WARNING, logger='guivcard.config'):
        loaded.log_startup()
    assert 'still the example value' in caplog.text


def test_the_example_key_is_the_one_docker_compose_ships():
    from pathlib import Path
    compose = Path(__file__).resolve().parent.parent / 'docker-compose.yml'
    assert '- SECRET_KEY=%s\n' % config.EXAMPLE_SECRET_KEY in compose.read_text(encoding='utf-8')


def test_a_key_of_ones_own_is_kept(reload_config):
    loaded = reload_config(SECRET_KEY='a' * 64)
    assert loaded.SECRET_KEY == 'a' * 64
    assert not loaded.SECRET_KEY_IS_EPHEMERAL
