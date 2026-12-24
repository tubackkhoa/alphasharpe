"""The Marquee server against a stand-in Marquee: what the agent's code reads
back, and the contract its docstrings and errors keep."""

from __future__ import annotations

import ast
import importlib.util
import json
import re
from pathlib import Path

import httpx
import pytest

pytestmark = pytest.mark.pack("institutional")

SERVER = (
    Path(__file__).resolve().parents[4]
    / "packs/institutional/plugins/goldman_sachs_marquee/marquee_mcp_server.py"
)

CATALOG = {
    "results": [
        {
            "id": "FXFORECASTS",
            "name": "GIR FX Forecasts",
            "timeField": "date",
            "symbolDimensions": ["assetId"],
            "nonSymbolDimensions": ["relativePeriod"],
            "fields": {"date": {}, "assetId": {}, "relativePeriod": {}, "fxForecast": {}},
        }
    ]
}


@pytest.fixture
def server(monkeypatch):
    """A fresh module per test: its caches are the process's."""
    spec = importlib.util.spec_from_file_location("marquee_mcp_server_under_test", SERVER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setenv("GS_MARQUEE_CLIENT_ID", "id")
    monkeypatch.setenv("GS_MARQUEE_CLIENT_SECRET", "secret")
    return module


def _marquee(server, routes):
    sent = []

    def handle(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        if request.url.path == "/as/token.oauth2":
            return httpx.Response(200, json={"access_token": "t", "expires_in": 3600})
        for (method, path), reply in routes.items():
            if request.method == method and request.url.path == f"/v1{path}":
                return reply(request) if callable(reply) else reply
        return httpx.Response(404, json={"messages": ["no route"]})

    server._client = httpx.AsyncClient(base_url=server.API, transport=httpx.MockTransport(handle))
    return sent


@pytest.mark.asyncio
async def test_a_latest_read_keeps_the_newest_row_of_each_key_and_never_selects_a_key(server):
    trail = [
        {"date": "2026-12-14", "assetId": "MA1", "relativePeriod": "3m", "fxForecast": 0.92},
        {"date": "2026-12-15", "assetId": "MA1", "relativePeriod": "3m", "fxForecast": 0.93},
        {"date": "2026-12-15", "assetId": "MA1", "relativePeriod": "12m", "fxForecast": 0.87},
    ]
    sent = _marquee(
        server,
        {
            ("GET", "/data/catalog"): httpx.Response(200, json=CATALOG),
            ("POST", "/data/FXFORECASTS/last/query"): httpx.Response(200, json={"data": trail}),
            ("POST", "/assets/data/query"): httpx.Response(
                200, json={"results": [{"id": "MA1", "bbid": "USDEUR", "name": "USDEUR"}]}
            ),
        },
    )
    res = await server.query_dataset(
        "FXFORECASTS", {"assetId": "MA1"}, fields=["fxForecast", "assetId"], latest=True
    )
    assert res["count"] == 2
    assert {(r["relativePeriod"], r["fxForecast"]) for r in res["data"]} == {("3m", 0.93), ("12m", 0.87)}
    assert all(r["bbid"] == "USDEUR" for r in res["data"])
    # Marquee refuses a selection that names a key, so only the measure goes.
    query = next(r for r in sent if r.url.path.endswith("/last/query"))
    assert json.loads(query.content)["fields"] == ["fxForecast"]
    assert json.loads(query.content)["where"] == {"assetId": ["MA1"]}


@pytest.mark.asyncio
async def test_a_dataset_the_app_may_not_read_is_auth_failed(server):
    _marquee(
        server,
        {
            ("GET", "/data/catalog"): httpx.Response(200, json=CATALOG),
            ("POST", "/data/FXFORECASTS/last/query"): httpx.Response(
                403, json={"messages": ["Not authorized", "Request: abc"]}
            ),
        },
    )
    res = await server.describe_dataset("FXFORECASTS")
    assert res["error"] == "auth_failed"
    assert "not entitled" in res["detail"]


@pytest.mark.asyncio
async def test_without_credentials_every_tool_says_marquee_is_not_configured(server, monkeypatch):
    # mcp.json passes ${VAR} through spelled as itself when it is unset.
    monkeypatch.setenv("GS_MARQUEE_CLIENT_ID", "${GS_MARQUEE_CLIENT_ID}")
    _marquee(server, {})
    res = await server.search_datasets("fx forecast")
    assert res["error"] == "client_unavailable"


def test_docstrings_keep_the_agent_contract():
    """mcp_servers/AGENT_CONTRACT.md: a Returns: section opening with dict:,
    no Example/Note sections, a moderate length."""
    tree = ast.parse(SERVER.read_text())
    tools = [
        node
        for node in tree.body
        if isinstance(node, ast.AsyncFunctionDef)
        and any(getattr(d, "func", None) is not None for d in node.decorator_list)
    ]
    assert len(tools) == 8
    for node in tools:
        doc = ast.get_docstring(node) or ""
        assert re.search(r"^Returns:\n\s+dict:", doc, re.MULTILINE), node.name
        assert not re.search(r"^\s*(Examples?|Note):", doc, re.MULTILINE), node.name
        assert len(doc) <= 920, node.name


@pytest.mark.asyncio
async def test_content_is_read_from_gs_publishing_with_the_dates_it_requires(server):
    """Content Services lives on GS Publishing, not Marquee's data host, and
    refuses a read without toDate; records come back as Goldman sends them."""
    records = [{"id": "c1", "title": "Gold: raising the path"}]
    sent = _marquee(server, {("GET", "/content"): httpx.Response(200, json={"data": records})})
    res = await server.list_research_content("2026-12-08", "2026-12-15", limit=5)
    assert res["data"] == records and res["count"] == 1
    request = next(r for r in sent if r.url.path == "/v1/content")
    assert request.url.host == "api.gspublishing.com"
    assert dict(request.url.params) == {
        "fromDate": "2026-12-08",
        "toDate": "2026-12-15",
        "offset": "0",
        "limit": "5",
        "language": "en",
    }


@pytest.mark.asyncio
async def test_an_app_gs_publishing_has_not_entitled_is_told_the_scope_is_not_enough(server):
    # GS Publishing accepts the token, then answers a bare HTML 403.
    _marquee(server, {("GET", "/content"): httpx.Response(403, text="<html>Forbidden</html>")})
    res = await server.list_research_content("2026-12-08", "2026-12-15")
    assert res["error"] == "auth_failed"
    assert "read_content scope alone does not grant it" in res["detail"]


@pytest.mark.asyncio
async def test_a_marquee_service_the_gateway_does_not_route_is_named(server):
    refusal = {
        "messages": [
            "This router is configured to route only to APIs or endpoints tagged with certain tags, "
            "and the API or endpoint for this request is not.",
            "Service ID: mq-widgets",
            "API Title: MarketView Widgets",
        ]
    }
    _marquee(server, {("GET", "/marketview/widgets"): httpx.Response(403, json=refusal)})
    res = await server.search_research_widgets("gold")
    assert res["error"] == "auth_failed"
    assert res["detail"] == "Goldman has not enabled MarketView Widgets for this app; request it on developer.gs.com"


def test_the_persons_own_keys_win_over_the_deployments(server, monkeypatch, tmp_path):
    """On a deployment many people share, each reads Marquee under their own
    entitlement; the deployment's keys serve only whoever brought none."""
    vault = tmp_path / ".vault_secrets.json"
    monkeypatch.setattr(server, "VAULT_FILE", vault)
    assert server._credentials() == ("id", "secret")
    vault.write_text(json.dumps({"GS_MARQUEE_CLIENT_ID": "vid", "GS_MARQUEE_CLIENT_SECRET": "vsecret", "OTHER": "x"}))
    assert server._credentials() == ("vid", "vsecret")
    vault.write_text(json.dumps({"GS_MARQUEE_CLIENT_ID": "vid"}))
    assert server._credentials() == ("id", "secret")
    monkeypatch.delenv("GS_MARQUEE_CLIENT_ID")
    monkeypatch.delenv("GS_MARQUEE_CLIENT_SECRET")
    assert server._credentials() is None


def _security(gsid, bbid, bcid, country):
    ticker = bbid.split()[0]
    return {
        "name": f"{bbid} listing",
        "identifiers": {"gsid": gsid, "bbid": bbid, "bcid": bcid, "ticker": ticker},
        "classifications": {"countryCode": country},
        "product": {"name": f"{ticker} CORP"},
    }


@pytest.mark.asyncio
async def test_a_stock_is_rated_from_its_own_listing_and_an_uncovered_one_is_null(server):
    today = server.date.today()
    day = lambda back: (today - server.timedelta(days=back)).isoformat()  # noqa: E731
    _marquee(
        server,
        {
            ("GET", "/markets/securities"): httpx.Response(
                200,
                json={
                    "results": [
                        _security(9, "SAP CT", "SAP CN", "CA"),
                        _security(1, "SAP GY", "SAP GR", "DE"),
                        _security(2, "SAP UN", "SAP US", "US"),
                        _security(3, "OLD UN", "OLD US", "US"),
                    ]
                },
            ),
            ("POST", "/data/RATINGS_CL/query"): httpx.Response(
                200,
                json={
                    "data": [
                        {"date": day(1), "gsid": "1", "rating": "Buy", "convictionList": True},
                        {"date": day(40), "gsid": "1", "rating": "Sell", "convictionList": False},
                        {"date": day(30), "gsid": "1", "rating": "Neutral", "convictionList": False},
                        {"date": day(20), "gsid": "1", "rating": "Buy", "convictionList": False},
                        {"date": day(90), "gsid": "3", "rating": "Buy", "convictionList": False},
                    ]
                },
            ),
            ("POST", "/data/USCANFPP/query"): httpx.Response(200, json={"data": []}),
            ("POST", "/data/MA_RANK/query"): httpx.Response(
                200, json={"data": [{"date": day(1), "gsid": "1", "maRank": 3}]}
            ),
        },
    )
    out = await server.get_stock_ratings(["sap gy", "SAP", "OLD US", "NOPE LN"])
    german, american, dropped = out["data"]
    assert (german["gsid"], german["rating"], german["conviction_list"]) == ("1", "Buy", True)
    assert (german["previous_rating"], german["rating_changed"]) == ("Neutral", day(20))
    assert german["ma_rank"] == 3 and german["growth"] is None
    assert american["gsid"] == "2" and american["rating"] is None
    assert dropped["rating"] is None, "coverage ended months ago"
    assert out["unresolved"] == ["NOPE LN"]


@pytest.mark.asyncio
async def test_a_volatility_set_outside_the_catalog_is_read_from_its_definition(server):
    """And one Goldman refuses the app costs the catalog nothing."""
    name = "FXIMPLIEDVOL_STANDARD"
    definition = {
        "id": name,
        "name": "GS FX Implied Volatility",
        "dimensions": {
            "timeField": "date",
            "symbolDimensions": ["assetId"],
            "nonSymbolDimensions": [{"field": "tenor"}],
            "measures": [{"field": "impliedVolatility"}, {"field": "updateTime"}],
        },
    }
    rows = [{"date": "2026-12-23", "assetId": "MA1", "tenor": "3m", "impliedVolatility": 0.07}]
    sent = _marquee(
        server,
        {
            ("GET", "/data/catalog"): httpx.Response(200, json=CATALOG),
            ("GET", f"/data/datasets/{name}"): httpx.Response(200, json=definition),
            ("POST", f"/data/{name}/query"): httpx.Response(200, json={"data": rows}),
            ("POST", "/assets/data/query"): httpx.Response(200, json={"results": []}),
        },
    )
    out = await server.query_dataset(
        name, {"tenor": "3m"}, start="2026-12-23", fields=["impliedVolatility", "tenor"]
    )
    assert out["count"] == 1
    query = json.loads(next(r for r in sent if r.url.path.endswith(f"{name}/query")).content)
    assert query["startDate"] == "2026-12-23" and query["fields"] == ["impliedVolatility"]
    assert set(await server._catalog_entries()) == {"FXFORECASTS", name}
