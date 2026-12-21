"""A streamed reply's usage is counted once where the server repeats its total."""

import json

import httpx
import pytest
from langchain_openai import ChatOpenAI

from src.llms.patches import _patch_langchain_openai_running_usage

_patch_langchain_openai_running_usage()

PROMPT, CACHED, OUT = 21000, 18000, 40


def _chunk(usage, *, content="w ", finish=None):
    body = {
        "id": "c",
        "object": "chat.completion.chunk",
        "created": 1,
        "model": "m",
        "choices": [{"index": 0, "delta": {"content": content} if content else {}, "finish_reason": finish}],
    }
    if usage is not None:
        body["usage"] = usage
    return f"data: {json.dumps(body)}\n\n"


def _usage(output):
    return {
        "prompt_tokens": PROMPT,
        "completion_tokens": output,
        "total_tokens": PROMPT + output,
        "prompt_tokens_details": {"cached_tokens": CACHED},
    }


def _running_totals():
    """FPT AI's shape: every chunk carries the total so far."""
    body = "".join(_chunk(_usage(k)) for k in range(1, OUT + 1))
    return body + _chunk(_usage(OUT), content=None, finish="stop") + "data: [DONE]\n\n"


def _reported_once():
    """OpenAI's shape: usage on a last chunk with no choices."""
    body = "".join(_chunk(None) for _ in range(OUT)) + _chunk(None, content=None, finish="stop")
    last = {"id": "c", "object": "chat.completion.chunk", "created": 1, "model": "m", "choices": [], "usage": _usage(OUT)}
    return body + f"data: {json.dumps(last)}\n\n" + "data: [DONE]\n\n"


def _client(body):
    def handler(request):
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=body.encode())

    return ChatOpenAI(
        model="m",
        api_key="k",
        base_url="http://provider.test/v1",
        stream_usage=True,
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
        http_async_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )


def _assert_counted_once(usage):
    assert usage["input_tokens"] == PROMPT
    assert usage["input_token_details"]["cache_read"] == CACHED
    assert usage["output_tokens"] == OUT
    assert usage["total_tokens"] == PROMPT + OUT


@pytest.mark.parametrize("body", [_running_totals(), _reported_once()], ids=["running_totals", "reported_once"])
def test_a_sync_stream_merges_to_the_last_total(body):
    merged = None
    for chunk in _client(body).stream("hi"):
        merged = chunk if merged is None else merged + chunk
    _assert_counted_once(merged.usage_metadata)


@pytest.mark.asyncio
@pytest.mark.parametrize("body", [_running_totals(), _reported_once()], ids=["running_totals", "reported_once"])
async def test_an_async_stream_merges_to_the_last_total(body):
    merged = None
    async for chunk in _client(body).astream("hi"):
        merged = chunk if merged is None else merged + chunk
    _assert_counted_once(merged.usage_metadata)


@pytest.mark.asyncio
async def test_a_streamed_invoke_hands_callbacks_the_last_total():
    """What the per-call tracker and compaction read."""
    llm = _client(_running_totals())
    llm.streaming = True
    reply = await llm.ainvoke("hi")
    _assert_counted_once(reply.usage_metadata)
