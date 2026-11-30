"""Serving the built interface.

The bundle lands in app/static/app, which Flask already serves, so the only
thing needed here is the document itself plus the headers that go with it.

The Content-Security-Policy is where this shows its worth. The page it
replaces had one inline <script> block, which is why every response carried a
per-request nonce; an interface built into hashed files needs none, so
script-src is simply 'self'. Nothing is loaded from any other origin at all:
the fonts are in the bundle, and no asset is inlined as a data: URL, so
img-src needs no data: either.
"""

import logging
import os

from flask import Blueprint, Response, abort, current_app, request, send_from_directory

logger = logging.getLogger('guivcard.spa')

#: Where vite.config.ts puts the build, relative to the static folder.
BUNDLE_DIR = 'app'
BUNDLE_INDEX = BUNDLE_DIR + '/index.html'

#: style-src-attr is the one concession. A book's colour comes from the
#: server (CardDAV's calendar-color) or from the viewer's own choice, so it
#: cannot be a class name decided at build time, and it reaches the page as a
#: style attribute. An attribute cannot execute script, and this is still
#: strictly tighter than the old page, which allowed inline <style> blocks.
CSP = (
    "default-src 'none'; "
    "script-src 'self'; "
    "style-src 'self'; "
    "style-src-attr 'unsafe-inline'; "
    # blob: is for the photo cropper's preview and nothing else: the image
    # the person chose never leaves the browser until they accept the crop.
    # data: stays out, because no asset is inlined and a card's own PHOTO is
    # served from this origin.
    "img-src 'self' blob:; "
    "font-src 'self'; "
    "connect-src 'self'; "
    "manifest-src 'self'; "
    "object-src 'none'; "
    "base-uri 'none'; "
    "form-action 'none'; "
    "frame-ancestors 'none'"
)

MISSING_BUNDLE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>GUIVCard</title></head>
<body style="font-family:system-ui;max-width:40rem;margin:4rem auto;padding:0 1rem">
<h1>The interface has not been built</h1>
<p>Run <code>npm ci &amp;&amp; npm run build</code> in <code>web/</code>, or use
the Docker image, which builds it as part of the image.</p>
<p>The JSON API is unaffected and is running at <code>/api</code>.</p>
</body></html>
"""


def bundle_path() -> str:
    return os.path.join(current_app.static_folder or '', BUNDLE_INDEX)


def create_blueprint() -> Blueprint:
    bp = Blueprint('spa', __name__)

    def document() -> Response:
        if not os.path.exists(bundle_path()):
            logger.error("The interface bundle is missing from %s", bundle_path())
            response = Response(MISSING_BUNDLE, status=503, mimetype='text/html')
        else:
            response = send_from_directory(current_app.static_folder, BUNDLE_INDEX)
        # The document itself is never cached: it names the hashed assets, and
        # a stale copy would name assets that no longer exist. Those assets
        # are cached for a year instead, which is what the hash is for.
        response.headers['Cache-Control'] = 'no-cache'
        response.headers['Content-Security-Policy'] = CSP
        return response

    @bp.get('/')
    def home():
        return document()

    @bp.get('/<path:client_route>')
    def client_route(client_route):
        """Any path the interface routes itself.

        Registered with a converter, so every rule with a fixed path — the
        API's endpoints, the static files, the page this interface replaces —
        is matched first and this never shadows them. It is what makes a
        reload on a contact's own URL work.

        An /api path that matched no endpoint is the one case this must not
        answer: a client parsing JSON would get an HTML document instead of a
        code it can act on. It is handed back as a 404 so the API's own
        handler answers it.
        """
        del client_route
        if request.path == '/api' or request.path.startswith('/api/'):
            abort(404)
        return document()

    return bp
