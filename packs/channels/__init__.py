"""Channels: the channel gateway, inside the backend.

The server already holds the client side of chat apps: the messaging tools,
``channels.json``, automation delivery and ``la <app>``, all calling a
gateway at ``CHANNEL_GATEWAY_URL``. This pack is that gateway: its
``/agent/*`` routes answer those calls, and each chat app sits behind the
small interface in ``apps/`` (Telegram first). A pack in a root of its own
(``packs/``), imported as ``src.packs.channels`` like any pack.
"""
