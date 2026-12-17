"""Fake OpenAI Responses API replies for tests that drive the real SDK over httpx.

Requests are streamed (see briefing.openai_models), so a successful reply is a
server-sent-event stream that ends in ``response.completed``.
"""

from __future__ import annotations

import json

import httpx


def response_json(model: str, text: str = '{"ok": true}') -> dict:
    return {
        "id": "resp_1", "object": "response", "created_at": 1790000000, "model": model,
        "status": "completed",
        "output": [{
            "type": "message", "id": "msg_1", "status": "completed", "role": "assistant",
            "content": [{"type": "output_text", "text": text, "annotations": []}],
        }],
        "usage": {
            "input_tokens": 1200,
            "input_tokens_details": {"cached_tokens": 0},
            "output_tokens": 300,
            "output_tokens_details": {"reasoning_tokens": 120},
            "total_tokens": 1500,
        },
    }


def sse(*events: dict) -> httpx.Response:
    body = "".join(
        f"event: {event['type']}\ndata: {json.dumps(event)}\n\n" for event in events
    )
    return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=body)


def streamed_ok(model: str, text: str = '{"ok": true}') -> httpx.Response:
    final = response_json(model, text)
    started = {**final, "status": "in_progress", "output": []}
    return sse(
        {"type": "response.created", "sequence_number": 0, "response": started},
        {"type": "response.output_text.delta", "sequence_number": 1, "item_id": "msg_1",
         "output_index": 0, "content_index": 0, "delta": text, "logprobs": []},
        {"type": "response.completed", "sequence_number": 2, "response": final},
    )


def streamed_failure(model: str) -> httpx.Response:
    failed = {**response_json(model), "status": "failed", "output": [],
              "error": {"code": "server_error", "message": "The server had an error"}}
    return sse({"type": "response.failed", "sequence_number": 0, "response": failed})
