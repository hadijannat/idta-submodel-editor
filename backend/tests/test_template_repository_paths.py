"""A template name may only reach files below the configured template repository."""

import httpx
import pytest
from fastapi.testclient import TestClient

from app.dependencies import get_fetcher
from app.main import app
from app.services.fetcher import TemplateFetcherService

REPOSITORY = "/repos/admin-shell-io/submodel-templates/contents/"


@pytest.fixture
def requested(monkeypatch):
    """Answer like GitHub without a network and record each requested address."""
    addresses = []

    async def answer(self, request):
        addresses.append(request.url.raw_path.decode())
        if request.url.path == REPOSITORY + "published":
            listing = [
                {
                    "name": "Name & 50% Ü",
                    "type": "dir",
                    "path": "published/Name & 50% Ü",
                }
            ]
            return httpx.Response(200, json=listing, request=request)
        return httpx.Response(404, json={}, request=request)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", answer)
    return addresses


@pytest.fixture(params=["fetch_template_aasx", "get_template_versions"])
def call(request, requested, tmp_path):
    fetcher = TemplateFetcherService(github_token="test", cache_dir=tmp_path)
    return getattr(fetcher, request.param)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "name",
    [
        "../../../../other/private/contents/x",
        "../../../../../user",
        "Name/../../z",
        "..",
        "a/./b",
    ],
)
async def test_name_cannot_leave_the_repository(call, requested, name):
    with pytest.raises(ValueError, match="^Template not found: "):
        await call(f"published/{name}")
    assert requested == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("name", "address"),
    [
        ("Name & 50% Ü", "Name%20%26%2050%25%20%C3%9C"),
        ("%2e%2e/%2e%2e/y", "%252e%252e/%252e%252e/y"),
        ("x?ref=other#", "x%3Fref%3Dother%23"),
    ],
)
async def test_name_is_only_a_path(call, requested, name, address):
    with pytest.raises(httpx.HTTPStatusError):
        await call(f"published/{name}")
    assert requested[-1] == f"{REPOSITORY}published/{address}?ref=main"


@pytest.mark.asyncio
async def test_status_is_only_a_path(call, requested):
    """A recipe carries its status as free text."""
    with pytest.raises(httpx.HTTPStatusError):
        await call("%2e%2e%2fuser?ref=other#/x")
    assert requested[0] == f"{REPOSITORY}%252e%252e%252fuser%3Fref%3Dother%23?ref=main"


@pytest.mark.asyncio
async def test_local_templates_are_not_looked_up_on_github(requested, tmp_path):
    fetcher = TemplateFetcherService(github_token="test", cache_dir=tmp_path)
    assert await fetcher.get_template_versions("local/../../../../user") == []
    assert requested == []


def test_clearing_the_cache_of_an_impossible_name_changes_nothing(requested, tmp_path):
    fetcher = TemplateFetcherService(github_token="test", cache_dir=tmp_path)
    app.dependency_overrides[get_fetcher] = lambda: fetcher
    try:
        response = TestClient(app).delete("/api/templates/%2e%2e/cache")
    finally:
        app.dependency_overrides.pop(get_fetcher)
    assert (response.status_code, response.json()) == (200, {"invalidated": False})
    assert requested == []
