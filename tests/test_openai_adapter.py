"""Phase 7: OpenAI adapters' wire format (Responses and Chat Completions), with real SDK types and
fake clients. No network."""

from types import SimpleNamespace

import openai
import pytest
from openai.types.chat import ChatCompletion
from openai.types.responses import Response as OAResponse

from harness.models import openai_adapter as OA
from harness.models.base import InfraError, Usage, make_adapter

TOOLS = [{"name": "bash", "description": "Run", "input_schema": {"type": "object", "properties": {}}}]


def _resp(output, status="completed", incomplete=None, usage=None):
    return OAResponse.model_validate({
        "id": "resp_1", "object": "response", "created_at": 0, "model": "gpt-6-astra-2026-10-01",
        "status": status, "incomplete_details": incomplete, "output": output, "parallel_tool_calls": True,
        "tool_choice": "auto", "tools": [], "error": None, "instructions": None, "metadata": {},
        "temperature": None, "top_p": None,
        "usage": usage or {"input_tokens": 5000, "input_tokens_details": {"cached_tokens": 4000, "cache_write_tokens": 600},
                           "output_tokens": 300, "output_tokens_details": {"reasoning_tokens": 200},
                           "total_tokens": 5300}})


REASONING = {"type": "reasoning", "id": "rs_1", "summary": [{"type": "summary_text", "text": "Check tests first."}],
             "encrypted_content": "gAAAA..."}
CALL = {"type": "function_call", "id": "fc_1", "call_id": "call_1", "name": "bash",
        "arguments": '{"command": "pytest -q"}', "status": "completed"}
MSG = {"type": "message", "id": "msg_1", "role": "assistant", "status": "completed",
       "content": [{"type": "output_text", "text": "Running tests.", "annotations": []}]}


class _Responses:
    def __init__(self, *resps):
        self.queue, self.requests = list(resps), []
        self.responses = self

    def create(self, **req):
        self.requests.append(req)
        r = self.queue.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def _adapter(client, **params):
    return OA.OpenAIAdapter({"key": "gpt-flagship", "model": "gpt-6-astra",
                             "params": {"reasoning_effort": "high", "max_tokens": 32000, **params}}, client=client)


def test_responses_request_and_parse():
    client = _Responses(_resp([REASONING, MSG, CALL]))
    a = _adapter(client)
    history = [{"role": "user", "content": "hi"}]
    r = a.complete("SYSTEM", history, TOOLS)
    req = client.requests[0]
    assert req["model"] == "gpt-6-astra" and req["instructions"] == "SYSTEM"
    assert req["store"] is False and req["include"] == ["reasoning.encrypted_content"]
    assert req["reasoning"] == {"effort": "high", "summary": "auto"} and req["max_output_tokens"] == 32000
    assert req["prompt_cache_key"].startswith("t-") and "context_management" not in req and "truncation" not in req
    assert "temperature" not in req
    assert req["tools"] == [{"type": "function", "name": "bash", "description": "Run",
                             "parameters": TOOLS[0]["input_schema"], "strict": False}]
    assert r.reasoning == "Check tests first." and r.text == "Running tests." and r.stop_reason == "tool_use"
    assert (r.tool_calls[0].id, r.tool_calls[0].input) == ("call_1", {"command": "pytest -q"})
    assert r.usage == Usage(input=400, cache_write=600, cache_read=4000, output=300) and r.usage.fresh == 1300
    assert r.model == "gpt-6-astra-2026-10-01"

    # Next turn: every output item goes back unchanged (encrypted reasoning included), then the result.
    history += [{"role": "assistant", "text": r.text, "tool_calls": r.tool_calls, "raw": r.raw},
                {"role": "tool", "results": [{"id": "call_1", "content": "1 failed", "is_error": False}]}]
    client.queue.append(_resp([MSG]))
    r2 = a.complete("SYSTEM", history, TOOLS)
    inp = client.requests[1]["input"]
    assert inp[0] == {"role": "user", "content": "hi"}
    assert inp[1]["type"] == "reasoning" and inp[1]["encrypted_content"] == "gAAAA..."
    assert inp[3] == {**CALL}
    assert inp[4] == {"type": "function_call_output", "call_id": "call_1", "output": "1 failed"}
    assert r2.stop_reason == "end_turn" and client.requests[1]["prompt_cache_key"] == req["prompt_cache_key"]


@pytest.mark.parametrize("output,status,incomplete,want", [
    ([{"type": "message", "id": "m", "role": "assistant", "status": "completed",
       "content": [{"type": "refusal", "refusal": "I can't help with that."}]}], "completed", None, "refusal"),
    ([MSG], "incomplete", {"reason": "content_filter"}, "refusal"),
    ([REASONING], "incomplete", {"reason": "max_output_tokens"}, "max_tokens"),
])
def test_responses_stop_reasons(output, status, incomplete, want):
    assert _adapter(_Responses(_resp(output, status, incomplete))).complete("S", [], TOOLS).stop_reason == want


def _status_error(cls, code, body=None):
    req = SimpleNamespace(method="POST", url="https://api.openai.com/v1/responses")
    resp = SimpleNamespace(status_code=code, headers={}, request=req)
    return cls(f"{code}", response=resp, body=body)


def test_responses_retries_transient_and_bad_json(monkeypatch):
    monkeypatch.setattr(OA.time, "sleep", lambda s: None)
    bad = {**CALL, "arguments": '{"command": "pyt'}
    client = _Responses(_status_error(openai.RateLimitError, 429), _resp([bad]), _resp([CALL]))
    a, seen = _adapter(client), []
    a.on_retry = lambda attempt, err, wait: seen.append(type(err).__name__)
    r = a.complete("S", [], TOOLS)
    assert r.attempts == 3 and seen == ["RateLimitError", "_Retry"]


def test_responses_client_error_is_infra_error(monkeypatch):
    monkeypatch.setattr(OA.time, "sleep", lambda s: None)
    with pytest.raises(InfraError, match="400"):
        _adapter(_Responses(_status_error(openai.BadRequestError, 400))).complete("S", [], TOOLS)


def test_out_of_credits_is_not_retried(monkeypatch):
    monkeypatch.setattr(OA.time, "sleep", lambda s: None)
    err = _status_error(openai.RateLimitError, 429, body={"code": "insufficient_quota", "message": "no credits"})
    a, seen = _adapter(_Responses(err, _resp([CALL]))), []
    a.on_retry = lambda *x: seen.append(x)
    with pytest.raises(InfraError, match="insufficient_quota"):
        a.complete("S", [], TOOLS)
    assert seen == []


# --- Chat Completions ----------------------------------------------------------------------

def _chat(message, finish="tool_calls"):
    return ChatCompletion.model_validate({
        "id": "c1", "object": "chat.completion", "created": 0, "model": "org/open-model-32b",
        "choices": [{"index": 0, "finish_reason": finish, "message": message}],
        "usage": {"prompt_tokens": 3000, "completion_tokens": 150, "total_tokens": 3150,
                  "prompt_tokens_details": {"cached_tokens": 2048}}})


class _Chat:
    def __init__(self, *resps):
        self.queue, self.requests = list(resps), []
        self.chat = SimpleNamespace(completions=self)

    def create(self, **req):
        self.requests.append(req)
        return self.queue.pop(0)


def test_chat_completions_round_trip():
    msg = {"role": "assistant", "content": "Running tests.", "reasoning_content": "Check tests first.",
           "tool_calls": [{"id": "call_9", "type": "function",
                           "function": {"name": "bash", "arguments": '{"command": "pytest -q"}'}}]}
    client = _Chat(_chat(msg), _chat({"role": "assistant", "content": "Done."}, "stop"))
    a = OA.OpenAICompatibleAdapter({"key": "open-weight-1", "model": "org/open-model-32b",
                                    "base_url": "http://localhost:8000/v1",
                                    "params": {"temperature": 0.6, "extra_body": {"top_k": 20}}}, client=client)
    r = a.complete("SYSTEM", [{"role": "user", "content": "hi"}], TOOLS)
    req = client.requests[0]
    assert req["messages"][0] == {"role": "system", "content": "SYSTEM"}
    assert req["tools"][0] == {"type": "function", "function": {"name": "bash", "description": "Run",
                                                                "parameters": TOOLS[0]["input_schema"]}}
    assert req["temperature"] == 0.6 and req["extra_body"] == {"top_k": 20} and req["max_tokens"] == 32000
    assert r.reasoning == "Check tests first." and r.stop_reason == "tool_use"
    assert (r.tool_calls[0].id, r.tool_calls[0].input) == ("call_9", {"command": "pytest -q"})
    assert r.usage == Usage(input=952, cache_read=2048, output=150)

    hist = [{"role": "user", "content": "hi"}, {"role": "assistant", "text": r.text, "tool_calls": r.tool_calls, "raw": r.raw},
            {"role": "tool", "results": [{"id": "call_9", "content": "ok", "is_error": False}]}]
    r2 = a.complete("SYSTEM", hist, TOOLS)
    sent = client.requests[1]["messages"]
    assert sent[2]["reasoning_content"] == "Check tests first." and sent[2]["tool_calls"][0]["id"] == "call_9"
    assert sent[3] == {"role": "tool", "tool_call_id": "call_9", "content": "ok"}
    assert r2.stop_reason == "end_turn" and r2.text == "Done."


def test_make_adapter_knows_every_provider(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    assert isinstance(make_adapter({"key": "g", "provider": "openai", "model": "m"}), OA.OpenAIAdapter)
    assert isinstance(make_adapter({"key": "o", "provider": "openai_compatible", "model": "m",
                                    "base_url": "http://localhost:8000/v1"}), OA.OpenAICompatibleAdapter)
