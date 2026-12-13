"""Two health endpoints, because they answer two different questions.

/api/health/live asks whether this container is running. It takes no
credentials and makes no upstream call, so a CardDAV server that is down or
slow does not get the container restarted.

/api/health asks whether the signed-in account can actually reach its address
books, and reports the discovery chain so a person can say exactly what their
server answered. It carries paths and reasons, never a credential.
"""

import logging

from flask import jsonify

from .. import config
from ..carddav.client import DavError
from ..carddav.sync import CACHE
from ..sessions import SESSIONS
from . import current_discovery, require_session

logger = logging.getLogger('guivcard.api.health')

UNREACHABLE = ('The address books could not be reached. '
               'The reason is in the container log.')


def register(bp):

    @bp.get('/health/live')
    def live():
        return jsonify({'status': 'ok'})

    @bp.get('/health')
    @require_session
    def health():
        status = {
            'carddav': {
                'reachable': False,
                'scope': config.CARDDAV_SCOPE,
                'auth': config.CARDDAV_AUTH,
                'principal_path': None,
                'home_path': None,
                'books': 0,
                'error': None,
            },
            'sessions': {'count': SESSIONS.count()},
            # So an operator can see what the card cache is costing before it
            # becomes the reason the container was killed.
            'cache': CACHE.stats(),
            'discovery_log': [],
        }
        try:
            found = current_discovery(force=True)
        except DavError as failure:
            # The server's own answer goes to the log, not to the browser.
            logger.warning("Health check could not reach the address books: %s", failure)
            status['carddav']['error'] = UNREACHABLE
            return jsonify(status)

        status['carddav'].update({
            'reachable': True,
            'scope': found.scope,
            'principal_path': found.principal_path,
            'home_path': found.home_path,
            'books': len(found.books),
        })
        status['discovery_log'] = found.notes
        return jsonify(status)
