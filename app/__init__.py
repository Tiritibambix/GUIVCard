"""GUIVCard — a web interface for contacts stored on a CardDAV server.

Importing this package has no side effects on purpose: configuration is read
by app.config, and the Flask application is assembled by app.wsgi, so a test
can import one module without starting anything.
"""
