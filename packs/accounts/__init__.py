"""Accounts: the account service this deployment's plan gates ask.

Every user is on one plan (free, retail or enterprise, ``plans.json``); the
server reads it through ``PLATFORM_SERVICE_URL``, which points at this pack's
routes on the server's own address.

A pack in a root of its own (``packs/``), imported as ``src.packs.accounts``.
"""
