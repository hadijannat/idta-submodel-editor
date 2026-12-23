"""The Claude models that the project offers, against a fake Anthropic server."""

import json
import sys
from types import SimpleNamespace

import anthropic
import httpx
import pytest

from app.config import Settings
from app.routers.settings import _validate_provider_key
from app.schemas.magic_import import ExtractionHint, LLMExtractionResponse, Snippet
from app.services import settings_service
from app.services.magic_import.extractor import Extractor
from app.services.magic_import.llm.anthropic_provider import AnthropicProvider
from app.services.magic_import.llm.openrouter_provider import OpenRouterProvider

# What the settings page and the documentation used to offer
OFFERED_BEFORE = {
    "anthropic": [
        "claude-3-5-sonnet-20241022",
        "claude-3-5-haiku-20241022",
        "claude-3-opus-20240229",
        "claude-3-haiku-20240307",
        "claude-3-haiku",
        "claude-3-sonnet",
        "claude-3-5-sonnet",
        "claude-3-opus",
    ],
    "openrouter": [
        "anthropic/claude-3.5-sonnet",
        "anthropic/claude-3.5-haiku",
        "google/gemini-pro-1.5",
    ],
}
SERVED = {"claude-opus-5-6", "claude-sonnet-5-6", "claude-haiku-5-5"}
SNIPPET = Snippet(text="Serial number SN-1", page=1, start_word_idx=0, end_word_idx=3, score=1.0)
FOUND = {"extractions": [{"path": "SerialNumber", "value": "SN-1", "confidence": 0.9}]}


def error(status, kind, message):
    body = {"type": "error", "error": {"type": kind, "message": message}}
    return httpx.Response(status, json=body)


@pytest.fixture
def server(monkeypatch):
    """Answers like Anthropic does for a wrong key, an unknown model and `temperature`."""
    state = SimpleNamespace(requests=[], stop_reason="end_turn", text=json.dumps(FOUND))

    def answer(request):
        body = json.loads(request.content or "{}")
        state.requests.append(SimpleNamespace(path=request.url.path, body=body))
        model = body.get("model") or request.url.path.rsplit("/", 1)[-1]
        if request.headers["x-api-key"] == "busy-key":
            return error(429, "rate_limit_error", "slow down")
        if request.headers["x-api-key"] != "right-key":
            return error(401, "authentication_error", "invalid x-api-key")
        if model not in SERVED:
            return error(404, "not_found_error", f"model: {model}")
        if request.method == "GET":
            return httpx.Response(200, json={"type": "model", "id": model})
        if "temperature" in body:
            return error(400, "invalid_request_error", "temperature is not supported")
        content = [{"type": "thinking", "thinking": "", "signature": "s"}]
        if state.text:
            content.append({"type": "text", "text": state.text})
        return httpx.Response(
            200,
            json={
                "id": "msg_1",
                "type": "message",
                "role": "assistant",
                "model": model,
                "content": content,
                "stop_reason": state.stop_reason,
                "usage": {"input_tokens": 7, "output_tokens": 5},
            },
        )

    client = anthropic.AsyncAnthropic

    def fake_client(**options):
        transport = httpx.MockTransport(answer)
        return client(**options, http_client=httpx.AsyncClient(transport=transport))

    monkeypatch.setattr(anthropic, "AsyncAnthropic", fake_client)
    return state


def extract(model):
    hint = ExtractionHint(path="SerialNumber", label="Serial number", element_type="Property")
    provider = AnthropicProvider(api_key="right-key", model=model)
    return provider.extract_structured([hint], [SNIPPET], max_tokens=100)


@pytest.mark.asyncio
@pytest.mark.parametrize("model", settings_service.PROVIDER_MODELS["anthropic"])
async def test_an_offered_model_can_be_saved_and_used(server, model):
    assert await _validate_provider_key("anthropic", "right-key", model=model) == (
        True,
        "API key is valid",
    )

    result = await extract(model)

    assert [found.value for found in result.extractions] == ["SN-1"]
    assert result.model == model


@pytest.mark.asyncio
async def test_the_key_check_is_free_and_names_the_problem(server):
    valid, message = await _validate_provider_key("anthropic", "wrong-key", model="claude-opus-5-6")
    assert (valid, message) == (False, "Invalid API key")

    valid, message = await _validate_provider_key("anthropic", "right-key", model="claude-2.1")
    assert (valid, message) == (
        False,
        "API key is valid, but model 'claude-2.1' is not available",
    )

    valid, message = await _validate_provider_key("anthropic", "busy-key", model="claude-opus-5-6")
    assert (valid, message) == (False, "Rate limited - please try again later")

    assert all(request.path.startswith("/v1/models/") for request in server.requests)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("asked", "configured", "checked"),
    [
        (None, "claude-haiku-5-5", "claude-haiku-5-5"),
        ("claude-3-opus-20240229", "claude-haiku-5-5", "claude-opus-5-6"),
    ],
)
async def test_the_key_check_asks_for_the_model_in_use(
    server, asked, configured, checked, monkeypatch
):
    monkeypatch.setattr(settings_service, "get_effective_model", lambda provider: configured)

    assert (await _validate_provider_key("anthropic", "right-key", model=asked))[0]

    assert server.requests[0].path == f"/v1/models/{checked}"


@pytest.mark.asyncio
async def test_a_missing_package_is_reported(monkeypatch):
    monkeypatch.setitem(sys.modules, "anthropic", None)

    valid, message = await _validate_provider_key("anthropic", "right-key", model="claude-opus-5-6")

    assert not valid
    assert "anthropic package not installed" in message


@pytest.mark.asyncio
async def test_the_answer_has_room_beside_the_thinking(server):
    await extract("claude-sonnet-5-6")

    assert server.requests[0].body["max_tokens"] >= 100 + 4096


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("stop_reason", "text"), [("refusal", ""), ("max_tokens", '{"extractions": [{"pa')]
)
async def test_an_answer_that_stopped_early_is_an_error(server, stop_reason, text):
    server.stop_reason, server.text = stop_reason, text

    with pytest.raises(RuntimeError, match=stop_reason):
        await extract("claude-sonnet-5-6")


@pytest.mark.parametrize(
    ("provider", "old", "new"),
    [
        ("anthropic", "claude-3-5-sonnet-20241022", "claude-sonnet-5-6"),
        ("anthropic", "claude-3-5-haiku-20241022", "claude-haiku-5-5"),
        ("anthropic", "claude-3-haiku", "claude-haiku-5-5"),
        ("anthropic", "claude-3-opus-20240229", "claude-opus-5-6"),
        ("openrouter", "anthropic/claude-3.5-sonnet", "anthropic/claude-sonnet-5.6"),
        ("openai", "gpt-4o", "gpt-4o"),
    ],
)
def test_a_retired_model_is_replaced(provider, old, new, tmp_path, monkeypatch):
    environment = Settings(
        settings_storage_dir=tmp_path,
        magic_import_llm_provider=provider,
        magic_import_llm_model=old,
    )
    monkeypatch.setattr(settings_service, "get_settings", lambda: environment)
    assert settings_service.get_server_model(provider, environment) == new
    assert settings_service.get_effective_model(provider) == new

    environment.magic_import_llm_model = "another-model"
    config = settings_service.LLMProviderConfig(provider=provider, model=old)
    monkeypatch.setattr(settings_service, "get_provider_config", lambda provider: config)
    assert settings_service.get_effective_model(provider) == new


@pytest.mark.parametrize("ask", ["extract_fields_async", "generate_candidates_async"])
@pytest.mark.parametrize(("failing", "error"), [({1}, False), ({1, 2}, True)])
@pytest.mark.asyncio
async def test_an_import_fails_only_if_every_request_fails(ask, failing, error):
    requests = []

    class Provider(AnthropicProvider):
        async def extract_structured(self, hints, snippets, max_tokens=0):
            requests.append(hints)
            if len(requests) in failing:
                raise RuntimeError("refusal")
            return LLMExtractionResponse(extractions=[], tokens_used=1, model=self.model)

    provider = Provider(api_key="not-a-real-key", model="claude-sonnet-5-6")
    hints = [
        ExtractionHint(path=f"Field{n}", label="", element_type="Property") for n in range(40)
    ]
    run = getattr(Extractor(provider), ask)(hints, [SNIPPET])

    if error:
        with pytest.raises(RuntimeError, match="refusal"):
            await run
    else:
        result = await run
        assert result.tokens_used == 1
        assert result.failed_fields == [hint.path for hint in hints[:30]]
    assert len(requests) == 2


def test_every_model_offered_before_still_works():
    for provider, models in OFFERED_BEFORE.items():
        for model in models:
            replacement = settings_service.RETIRED_MODELS[model]
            assert replacement in settings_service.PROVIDER_MODELS[provider]


def test_nothing_offered_is_retired():
    for provider, models in settings_service.PROVIDER_MODELS.items():
        assert settings_service._get_default_model(provider) in models
        assert not set(models) & set(settings_service.RETIRED_MODELS)
    assert OpenRouterProvider.RECOMMENDED_MODELS == settings_service.PROVIDER_MODELS["openrouter"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("model", "room", "temperature"),
    [
        ("anthropic/claude-sonnet-5.6", True, False),
        ("google/gemini-3.8-flash", True, True),
        ("openai/gpt-4o-mini", False, True),
    ],
)
async def test_openrouter_leaves_room_to_think(model, room, temperature):
    sent = {}

    async def create(**request):
        sent.update(request)
        message = SimpleNamespace(content=json.dumps(FOUND))
        choice = SimpleNamespace(message=message, finish_reason=finish_reason)
        return SimpleNamespace(choices=[choice], usage=None)

    provider = OpenRouterProvider(api_key="not-a-real-key", model=model)
    provider._client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=create))
    )

    finish_reason = "stop"
    await provider.extract_structured([], [], max_tokens=100)

    assert (sent["max_tokens"] >= 100 + 4096) is room
    assert room or sent["max_tokens"] == 100
    assert ("temperature" in sent) is temperature

    for finish_reason in ("length", "content_filter", "error"):
        with pytest.raises(RuntimeError, match=finish_reason):
            await provider.extract_structured([], [], max_tokens=100)
