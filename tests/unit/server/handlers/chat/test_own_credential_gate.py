"""A firing admitted because its user holds a credential is asked again when
its turn resolves to the deployment's key."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from harness.config.agent import CredentialSource
from src.server.handlers.chat import agent_run


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "source, asked",
    [
        (CredentialSource.PLATFORM, True),
        (CredentialSource.BYOK, False),
        (CredentialSource.OAUTH, False),
    ],
)
async def test_the_gate_is_asked_again_only_for_the_deployments_key(source, asked):
    gate = AsyncMock()
    with patch.object(agent_run, "enforce_credit_limit", gate):
        await agent_run._gate_unless_own_key(SimpleNamespace(credential_source=source), "u")
    assert gate.await_count == (1 if asked else 0)
