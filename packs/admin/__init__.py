"""Admin: a dashboard for the deployment's operator, at ``/admin``.

It lists everyone who has signed in, with what they have used, and lets the
operator sign a person out everywhere or block them. It has a sign-in of its
own (``ADMIN_USERNAME`` / ``ADMIN_PASSWORD``), separate from the app's, and is
off (404) until both are set.

A pack in a root of its own (``packs/``), imported as ``src.packs.admin``.
"""
