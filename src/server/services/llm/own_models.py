"""Which models the user's own API keys serve.

A plan's model list says what the deployment pays for, so it does not hold a
model that runs on the user's key (``account.read_standing`` widens the plan's
list by these); a deployment's or an organization's list still does.
"""

from __future__ import annotations

from src.server.database.api_keys import get_byok_configs_for_providers
from src.server.services.policy import ALLOW_ALL

from . import user_models
from .byok import byok_candidates


async def read_own_keys(user_id: str, model_pref: dict, mc) -> dict[str, dict | None]:
    """Every key of the user's a model could run on, in one read, as the
    ``_byok_cache`` the key walks take: each provider's family, and the
    user's own providers, whose keys a custom model may sit on."""
    customs = [cm for cm in model_pref.get("custom_models") or [] if isinstance(cm, dict)]
    providers = model_pref.get("custom_providers")
    slugs = {
        slug
        for provider in {m["provider"] for m in mc.get_model_metadata().values()}
        | {cm["provider"] for cm in customs if cm.get("provider")}
        for slug in byok_candidates(provider, mc)
    } | {
        cp["name"] for cp in (providers if isinstance(providers, list) else [])
        if isinstance(cp, dict) and isinstance(cp.get("name"), str)
    }
    found = await get_byok_configs_for_providers(user_id, sorted(slugs))
    return {slug: found.get(slug) for slug in slugs}


async def own_key_models(user_id: str) -> tuple[str, ...]:
    """The models a turn would run on a key of the user's own, manifest order
    first, then the ones they added. Asked through ``credential_route``, so
    this and the turn cannot disagree; whether own keys are allowed and
    switched on is the caller's question."""
    from src.llms.llm import LLM as LLMFactory

    from .clients import OwnKeyRoute, credential_route

    mc = LLMFactory.get_model_config()
    model_pref = await user_models.get_model_preference(user_id)
    keys = await read_own_keys(user_id, model_pref, mc)
    if not any(keys.values()):
        return ()
    added = [
        entry["name"]
        for field in ("custom_models", "custom_providers")
        for entry in (model_pref.get(field) if isinstance(model_pref.get(field), list) else [])
        if isinstance(entry, dict) and isinstance(entry.get("name"), str)
    ]
    served = []
    for name in dict.fromkeys([*mc.get_model_metadata(), *added]):
        # ``ALLOW_ALL``: the policy is what this is read for.
        route = await credential_route(
            user_id, name, is_byok=True, policy=ALLOW_ALL,
            _pref_cache=model_pref, _byok_cache=keys,
        )
        if isinstance(route, OwnKeyRoute):
            served.append(name)
    return tuple(served)
