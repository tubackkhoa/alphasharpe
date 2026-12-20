"""What the admin pack adds: the dashboard page and its routes. It owns no
table; it reads the app's and Supabase Auth's."""

from __future__ import annotations

from src.packs import HttpPart, Pack, ServerPart


def _http() -> HttpPart:
    from src.packs.admin.routes import router

    return HttpPart(routers=(router,))


PACK = Pack(name="admin", server=ServerPart(http=_http))
