"""The account service's routes, asked by the server's own callers.

Each caller of ``PLATFORM_SERVICE_URL`` runs as it does in production, its
HTTP client pointed at the pack's router over ASGI, so what is checked is that
the server reads each answer as meant: the plan from ``validate``, every gate
admitting, leases granted, no team or connector found, reports accepted.
"""

from __future__ import annotations

import httpx
import pytest
from fastapi import FastAPI

from src.packs.accounts import notify, routes, store
from src.packs.accounts.plans import QUOTA_KINDS
from src.server.auth import oauth_resource, pats
from src.server.dependencies import usage_limits
from src.server.services import credit_gate_port, data_tokens, platform_client, reports
from src.server.services.shared_workspaces import teams

TOKEN = "service-token-for-tests"
BASE = "http://accounts.test"
URL = f"{BASE}{routes.PREFIX}"
USER = "6f1d0c8e-3d1b-4a51-9a3e-1f2b3c4d5e6f"

pytestmark = pytest.mark.asyncio


@pytest.fixture
def plans_on_record(monkeypatch):
    rows: dict[str, str] = {}
    changed: list[str] = []

    async def plan_of(user_id):
        return rows.get(user_id)

    async def set_plan(user_id, plan_id, *, by):
        if user_id == "no-such-user":
            return None
        rows[user_id] = plan_id
        from datetime import UTC, datetime

        return datetime.now(UTC)

    async def assignments():
        return {
            uid: {"plan": plan, "updated_by": "test", "updated_at": None}
            for uid, plan in rows.items()
        }

    async def membership_changed(user_id):
        changed.append(user_id)
        return True

    monkeypatch.setattr(store, "plan_of", plan_of)
    monkeypatch.setattr(store, "set_plan", set_plan)
    monkeypatch.setattr(store, "assignments", assignments)
    monkeypatch.setattr(notify, "membership_changed", membership_changed)
    return rows, changed


@pytest.fixture
def service(monkeypatch, plans_on_record):
    """The pack's router behind the server's callers, gating on."""
    monkeypatch.setenv("INTERNAL_SERVICE_TOKEN", TOKEN)
    app = FastAPI()
    app.include_router(routes.router)
    seen: list[tuple[str, int]] = []

    async def record(response: httpx.Response) -> None:
        seen.append((response.request.url.path, response.status_code))

    client = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url=BASE,
        event_hooks={"response": [record]},
    )
    client.seen = seen  # what the pack answered, for a test to read

    async def get_client():
        return client

    for module in (
        platform_client,
        credit_gate_port,
        teams,
        reports,
        data_tokens,
        pats,
        oauth_resource,
    ):
        if hasattr(module, "PLATFORM_SERVICE_URL"):
            monkeypatch.setattr(module, "PLATFORM_SERVICE_URL", URL)
    monkeypatch.setattr("src.config.settings.PLATFORM_SERVICE_URL", URL)
    monkeypatch.setattr(platform_client, "HOST_MODE", "platform")
    monkeypatch.setattr(reports, "HOST_MODE", "platform")
    monkeypatch.setattr("src.server.utils.http_client.get_http_client", get_client)
    for module in (platform_client, pats, oauth_resource, teams):
        monkeypatch.setattr(module, "get_http_client", get_client)
    usage_limits._scope_cache.clear()
    return client


def _headers(user_id: str | None = USER, token: str | None = TOKEN) -> dict[str, str]:
    headers = {}
    if token:
        headers["X-Service-Token"] = token
    if user_id:
        headers["X-User-Id"] = user_id
    return headers


# -- validate ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("plan", "tier", "name"),
    [
        (None, 0, "Free"),
        ("free", 0, "Free"),
        ("retail", 1, "Retail"),
        ("enterprise", 2, "Enterprise"),
    ],
)
async def test_validate_answers_the_users_plan(
    service, plans_on_record, plan, tier, name
):
    rows, _ = plans_on_record
    if plan:
        rows[USER] = plan
    answer = await platform_client.call_validate(USER)
    assert answer["access_tier"] == tier
    assert answer["plan_display_name"] == name
    assert "quota" not in answer
    assert "org" not in answer


async def test_a_user_with_no_row_and_one_unknown_to_the_app_are_on_free(service):
    for user_id in (USER, "a-user-the-app-has-never-seen"):
        answer = await platform_client.call_validate(user_id)
        assert (answer["plan"], answer["access_tier"]) == ("free", 0)


async def test_a_plan_no_longer_defined_reads_as_free(service, plans_on_record):
    plans_on_record[0][USER] = "gold"
    assert (await platform_client.call_validate(USER))["access_tier"] == 0


@pytest.mark.parametrize("kind", QUOTA_KINDS)
async def test_every_check_quota_the_server_sends_is_admitted(service, kind):
    answer = await platform_client.call_validate(USER, check_quota=kind, strict=True)
    assert answer["access_tier"] == 0
    assert answer.get("quota") is None


async def test_the_gates_admit_a_free_user_as_they_do_with_no_account_service(service):
    # Admission and the credit check of a turn: admitted, no credit limit.
    await usage_limits.enforce_credit_limit(USER)
    assert await usage_limits.spendable_credits(USER) is None
    # Computers: create, start, sizes, always-on and the providers.
    await usage_limits.enforce_computer_count(USER)
    await usage_limits.enforce_computer_limit(USER)
    for tier in ("performance", "max", "xlarge"):
        await usage_limits.assert_spec_allowed(USER, tier)
        await usage_limits.assert_spec_allowed(USER, tier, current_tier="performance")
    await usage_limits.assert_always_on_allowed(USER)
    for kind in ("daytona", "e2b", "local", "ssh"):
        await usage_limits.require_workspace_scope(
            USER, usage_limits.provider_scope(kind)
        )
    assert not await usage_limits.always_on_entitlement_lost(USER)
    assert not await usage_limits.spec_entitlement_lost(USER, "max")
    # What it does not do on its own: size Home up, or build a stand-in.
    assert (
        await usage_limits.plan_spec_tier(USER, ("standard", "performance", "max"))
        is None
    )
    assert await usage_limits.plan_spec_tier(USER, ("standard",)) == "standard"
    assert not await usage_limits.computer_slot_granted(USER)
    # Display: no counts, as with no account service.
    assert await usage_limits.get_entitlement_statuses(
        USER, usage_limits.DISPLAYED_ENTITLEMENTS
    ) == {key: None for key in usage_limits.DISPLAYED_ENTITLEMENTS}
    # Every gate asked the pack and was answered, so none admitted by failing open.
    assert len(service.seen) >= 20
    assert set(service.seen) == {(f"{routes.PREFIX}/api/auth/validate", 200)}


async def test_a_quota_the_plan_refuses_is_the_gates_429(service, monkeypatch):
    from fastapi import HTTPException

    from src.packs.accounts import plans as plans_mod

    refusing = plans_mod.parse(
        {
            "default": "free",
            "plans": [
                {
                    "id": "free",
                    "display_name": "Free",
                    "access_tier": 0,
                    "quotas": {"always_on": False},
                }
            ],
        }
    )
    monkeypatch.setattr(store, "plans", lambda: refusing)
    with pytest.raises(HTTPException) as caught:
        await usage_limits.enforce_capacity(USER, "always_on")
    assert caught.value.status_code == 429
    assert caught.value.detail["type"] == "always_on"


async def test_validate_takes_only_the_service_token(service):
    for headers in (_headers(token=None), _headers(token="wrong")):
        resp = await service.post(f"{URL}/api/auth/validate", headers=headers)
        assert resp.status_code == 401
    resp = await service.post(
        f"{URL}/api/auth/validate", headers=_headers(user_id=None)
    )
    assert resp.status_code == 400


async def test_a_personal_access_token_is_never_valid(service):
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as caught:
        await pats.verify_pat("la_pat_anything")
    assert caught.value.status_code == 401


# -- the other calls ------------------------------------------------------------


async def test_leases_are_granted_and_released(service):
    verdict = await credit_gate_port._port.acquire(USER, "run-1", 12.5, 2.0)
    assert verdict.granted and verdict.ceiling_credits >= 1e9
    assert verdict.ttl_seconds > credit_gate_port.LEASE_RENEW_MARGIN_SECONDS
    await credit_gate_port._port.release(USER, "run-1", verdict.generation)
    capability = await credit_gate_port._port.capability()
    assert capability["enabled"] is True
    assert capability["lease_ttl_seconds"] > credit_gate_port.LEASE_RENEW_MARGIN_SECONDS
    assert (capability["rate_multiplier_min"], capability["rate_multiplier_max"]) == (
        credit_gate_port._MIN_RATE_MULTIPLIER,
        credit_gate_port._MAX_RATE_MULTIPLIER,
    )


async def test_no_team_is_found(service):
    with pytest.raises(teams.TeamNotFound):
        await teams.read_roster("team-1", "org-1")


async def test_no_connector_credential_is_given(service, monkeypatch):
    from src.server.services import org_connectors
    from src.server.services.account_contract import OrgConnector

    monkeypatch.setenv(org_connectors.CREDENTIAL_TOKEN_ENV, "credential-token")
    connector = OrgConnector(
        id="c1", name="c1", url="https://mcp.example", auth="shared", revision="1"
    )
    with pytest.raises(org_connectors.CredentialRefused):
        await org_connectors.shared_credential(USER, connector, method=None, tool=None)


async def test_no_data_token_is_minted_and_a_revocation_settles(service):
    minted, outcome, retryable = await data_tokens._mint_once(USER, "computer-1", 5.0)
    assert (minted, retryable) == (None, False)
    assert outcome == "HTTP 404"
    assert await data_tokens._revoke_upstream(USER, "computer-1") == "revoked"


async def test_an_outside_apps_consent_stays_active_with_the_plans_scopes(
    service, plans_on_record
):
    plans_on_record[0][USER] = "retail"
    decision = await oauth_resource._ask_platform(USER, "sid-1", "client-1", "aud")
    assert decision["active"] is True
    assert {"agent:read", "agent:run", "drive:read"} <= set(decision["scopes"])


async def test_reports_replies_and_withdrawals_are_accepted(service):
    assert (
        await reports._post(
            "/api/auth/reports", {"report_id": "r1", "user_id": USER}, "r1"
        )
    ).status == "accepted"
    assert (
        await reports._post(
            "/api/auth/reports/r1/replies", {"user_id": USER, "note": "x"}, "r1"
        )
    ).status == "accepted"
    assert (await reports._withdraw("r1", USER)).ok


async def test_every_call_but_the_pat_check_and_credential_needs_the_service_token(
    service,
):
    calls = [
        ("POST", "/api/auth/billing/leases/acquire"),
        ("POST", "/api/auth/billing/leases/release"),
        ("GET", "/api/auth/billing/leases/capability"),
        ("GET", "/api/auth/teams/t1/roster"),
        ("POST", "/api/auth/data-tokens/computer"),
        ("POST", "/api/auth/data-tokens/computer/revoke"),
        ("POST", "/api/auth/connect/verify"),
        ("POST", "/api/auth/reports"),
        ("POST", "/api/auth/reports/r1/replies"),
        ("POST", "/api/auth/reports/r1/withdraw"),
        ("GET", "/api/auth/plans"),
        ("PUT", f"/api/auth/plans/users/{USER}"),
    ]
    for method, path in calls:
        resp = await service.request(
            method, f"{URL}{path}", headers={"X-User-Id": USER}
        )
        assert resp.status_code == 401, path


# -- the operator's routes ------------------------------------------------------


async def test_a_plan_change_is_recorded_and_announced(service, plans_on_record):
    rows, changed = plans_on_record
    resp = await service.put(
        f"{URL}/api/auth/plans/users/{USER}",
        json={"plan": "enterprise", "by": "admin:ops"},
        headers=_headers(user_id=None),
    )
    assert resp.status_code == 200
    assert resp.json() == {"user_id": USER, "plan": "enterprise", "notified": True}
    assert rows[USER] == "enterprise" and changed == [USER]
    assert (await platform_client.call_validate(USER))["access_tier"] == 2

    listed = (
        await service.get(f"{URL}/api/auth/plans", headers=_headers(user_id=None))
    ).json()
    assert listed["default"] == "free"
    assert [p["id"] for p in listed["plans"]] == ["free", "retail", "enterprise"]
    assert listed["assignments"][USER]["plan"] == "enterprise"


async def test_an_unknown_plan_or_user_is_refused_and_nothing_announced(
    service, plans_on_record
):
    _, changed = plans_on_record
    bad_plan = await service.put(
        f"{URL}/api/auth/plans/users/{USER}",
        json={"plan": "gold"},
        headers=_headers(user_id=None),
    )
    no_user = await service.put(
        f"{URL}/api/auth/plans/users/no-such-user",
        json={"plan": "retail"},
        headers=_headers(user_id=None),
    )
    assert (bad_plan.status_code, no_user.status_code) == (400, 404)
    assert changed == []


async def test_the_notice_is_the_servers_membership_changed_route(monkeypatch):
    sent: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(204)

    real = httpx.AsyncClient

    def client(**kwargs):
        return real(transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setenv("INTERNAL_SERVICE_TOKEN", TOKEN)
    monkeypatch.setenv("SERVER_LOOPBACK_URL", "http://127.0.0.1:8123/")
    monkeypatch.setattr(notify.httpx, "AsyncClient", client)
    assert await notify.membership_changed(USER) is True
    (request,) = sent
    assert (
        str(request.url) == "http://127.0.0.1:8123/api/v1/users/me/membership-changed"
    )
    assert request.headers["X-Service-Token"] == TOKEN
    assert request.headers["X-User-Id"] == USER


async def test_a_notice_that_fails_says_so(monkeypatch):
    monkeypatch.setenv("INTERNAL_SERVICE_TOKEN", TOKEN)
    real = httpx.AsyncClient

    def client(**kwargs):
        return real(
            transport=httpx.MockTransport(lambda r: httpx.Response(500)), **kwargs
        )

    monkeypatch.setattr(notify.httpx, "AsyncClient", client)
    assert await notify.membership_changed(USER) is False
    monkeypatch.delenv("INTERNAL_SERVICE_TOKEN")
    assert await notify.membership_changed(USER) is False
