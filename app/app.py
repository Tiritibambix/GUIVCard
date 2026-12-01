"""The application.

Everything it does is in three places. app/api/ answers JSON, app/spa.py
serves the built interface, and app/carddav/ and app/vcard/ do the work. This
module only assembles them.

The page this replaced lived here, all 1519 lines of it, and with it the
per-request script nonce that existed solely to allow its one inline script
block. An interface built into hashed files needs no nonce, so app/spa.py sets
a policy that is strictly tighter than the one that is gone.
"""

import logging
import sys

from flask import Flask

from flask import request

from app import config, security
from app.api import create_blueprint, install_app_handlers
from app.spa import CSP as INTERFACE_CSP
from app.spa import create_blueprint as create_spa_blueprint

logging.basicConfig(
    stream=sys.stdout,
    level=logging.INFO,
    format='%(asctime)s %(levelname)s [%(name)s] %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)
logger = logging.getLogger('guivcard')
logging.getLogger('urllib3').setLevel(logging.WARNING)


def create_app() -> Flask:
    application = Flask(__name__)

    # The cookie carries an opaque session id and nothing else: the CardDAV
    # credential stays in this process (see app/sessions.py), so a stolen or
    # inspected cookie yields nothing anyone can reuse.
    application.secret_key = config.SECRET_KEY
    application.config.update(security.cookie_settings())
    config.log_startup()

    application.register_blueprint(create_blueprint())
    install_app_handlers(application)
    # Registered last: its catch-all rule carries a converter, so Werkzeug
    # matches every fixed path - the API, the static files - before it.
    application.register_blueprint(create_spa_blueprint())

    @application.after_request
    def finish(response):
        # The bundle's own files are part of the interface and get its
        # policy. Flask serves them from its static route, which never
        # reaches the blueprint that sets one.
        if request.path.startswith('/static/'):
            response.headers.setdefault('Content-Security-Policy',
                                        INTERFACE_CSP)
        return security.apply_headers(response)

    return application


app = create_app()


if __name__ == '__main__':
    # Development only. Production runs under gunicorn with exactly one
    # worker; app/gunicorn.conf.py refuses to start otherwise.
    app.run(host='0.0.0.0', port=5000, debug=False)
