"""Which models the user's own keys serve, read off the real manifest."""

from unittest.mock import AsyncMock, patch

import pytest

from src.server.services.llm.own_models import own_key_models

KEYS = "src.server.services.llm.own_models.get_byok_configs_for_providers"
PREFS = "src.server.services.llm.user_models.get_model_preference"


async def _served(keys: dict, pref: dict | None = None) -> tuple[str, ...]:
    async def found(_user, slugs):
        return {s: keys[s] for s in slugs if s in keys}

    with patch(KEYS, found), patch(PREFS, AsyncMock(return_value=pref or {})):
        return await own_key_models("u")


@pytest.mark.asyncio
async def test_a_key_serves_its_providers_models_and_no_others():
    from src.llms.llm import LLM

    metadata = LLM.get_model_config().get_model_metadata()
    served = await _served({"deepseek": {"api_key": "k", "base_url": None}})
    assert "deepseek-flash" in served
    assert {metadata[m]["provider"] for m in served} <= {"deepseek"}


@pytest.mark.asyncio
async def test_an_added_model_counts_only_where_a_key_serves_it():
    pref = {
        "custom_models": [
            {"name": "mine", "model_id": "x", "provider": "deepseek"},
            {"name": "keyless", "model_id": "y", "provider": "openai"},
        ]
    }
    served = await _served({"deepseek": {"api_key": "k", "base_url": None}}, pref)
    assert "mine" in served
    assert "keyless" not in served


@pytest.mark.asyncio
async def test_no_key_serves_nothing():
    assert await _served({}) == ()
