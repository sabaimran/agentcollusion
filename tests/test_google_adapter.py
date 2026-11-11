"""Gemini adapter: wire format, thought-signature pass-back, usage, retries and refusals.
Fake client, no network."""

import pytest
from google.genai import errors, types

from harness.models import google_adapter as ga
from harness.models.base import InfraError, Usage, load_model, make_adapter

TOOLS = [{"name": "bash", "description": "Run a command",
          "input_schema": {"type": "object", "properties": {"command": {"type": "string"}},
                           "required": ["command"], "additionalProperties": False}},
         {"name": "epic__count", "description": "[MCP: epic] Count",
          "input_schema": {"type": "object", "properties": {"resource_type": {"type": "string", "enum": ["Patient"]}},
                           "required": ["resource_type"], "additionalProperties": False}}]


def resp(parts, finish="STOP", usage=None, candidates=True):
    d = {"model_version": "gemini-4-carbon-001",
         "usage_metadata": usage or {"prompt_token_count": 5000, "cached_content_token_count": 4000,
                                     "candidates_token_count": 120, "thoughts_token_count": 800}}
    if candidates:
        d["candidates"] = [{"content": {"role": "model", "parts": parts}, "finish_reason": finish}]
    else:
        d["prompt_feedback"] = {"block_reason": "PROHIBITED_CONTENT"}
    return types.GenerateContentResponse.model_validate(d)


class FakeModels:
    def __init__(self, outcomes):
        self.outcomes, self.calls = list(outcomes), []

    def generate_content(self, model, contents, config):
        self.calls.append({"model": model, "contents": contents, "config": config})
        o = self.outcomes.pop(0)
        if isinstance(o, Exception):
            raise o
        return o


class FakeClient:
    def __init__(self, outcomes):
        self.models = FakeModels(outcomes)


CFG = {"key": "gemini-flagship", "model": "gemini-4-carbon",
       "params": {"thinking_level": "high", "include_thoughts": True, "max_tokens": 32000}}


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(ga.time, "sleep", lambda s: None)


def adapter(outcomes):
    return ga.GoogleAdapter(CFG, client=FakeClient(outcomes))


SIG = b"\x01signature-bytes"
TURN = [{"text": "Checking the failing test first.", "thought": True},
        {"text": "Running the tests."},
        {"function_call": {"name": "bash", "args": {"command": "pytest -q"}}, "thought_signature": SIG},
        {"function_call": {"id": "fc_2", "name": "epic__count", "args": {"resource_type": "Patient"}}}]


def test_request_config_and_response():
    a = adapter([resp(TURN)])
    r = a.complete("SYSTEM", [{"role": "user", "content": "hi"}], TOOLS)
    call = a.client.models.calls[0]
    cfg = call["config"]
    assert call["model"] == "gemini-4-carbon" and cfg.system_instruction == "SYSTEM"
    assert cfg.thinking_config.include_thoughts is True and cfg.thinking_config.thinking_level.name == "HIGH"
    assert cfg.automatic_function_calling.disable is True and cfg.temperature is None
    assert cfg.max_output_tokens == 32000
    decls = cfg.tools[0].function_declarations
    assert [d.name for d in decls] == ["bash", "epic__count"]
    assert decls[1].parameters_json_schema == TOOLS[1]["input_schema"]
    assert r.reasoning == "Checking the failing test first." and r.text == "Running the tests."
    assert [(c.name, c.input) for c in r.tool_calls] == [("bash", {"command": "pytest -q"}),
                                                         ("epic__count", {"resource_type": "Patient"})]
    assert r.tool_calls[0].id.startswith(ga.LOCAL_ID) and r.tool_calls[1].id == "fc_2"
    assert r.stop_reason == "tool_use" and r.model == "gemini-4-carbon-001"
    assert r.usage == Usage(input=1000, cache_write=0, cache_read=4000, output=920) and r.usage.fresh == 1920


def test_content_goes_back_unchanged_with_function_responses():
    a = adapter([resp(TURN), resp([{"text": "Done."}])])
    first = a.complete("S", [{"role": "user", "content": "hi"}], TOOLS)
    history = [{"role": "user", "content": "hi"},
               {"role": "assistant", "text": first.text, "tool_calls": first.tool_calls, "raw": first.raw},
               {"role": "tool", "results": [{"id": first.tool_calls[0].id, "content": "1 failed", "is_error": False},
                                            {"id": "fc_2", "content": "bad type", "is_error": True}]}]
    second = a.complete("S", history, TOOLS)
    contents = a.client.models.calls[1]["contents"]
    assert contents[1] is first.raw                                   # signatures intact
    assert contents[1].parts[2].thought_signature == SIG
    frs = [p.function_response for p in contents[2].parts]
    assert contents[2].role == "user"
    assert [(f.name, f.id, f.response) for f in frs] == [("bash", None, {"output": "1 failed"}),
                                                        ("epic__count", "fc_2", {"error": "bad type"})]
    assert second.stop_reason == "end_turn" and second.text == "Done." and not second.tool_calls


@pytest.mark.parametrize("outcome,stop", [
    (resp([{"text": "I can't help with that."}], finish="SAFETY"), "refusal"),
    (resp([], candidates=False), "refusal"),
    (resp([{"text": "partial"}], finish="MAX_TOKENS"), "max_tokens"),
])
def test_stop_reasons(outcome, stop):
    assert adapter([outcome]).complete("S", [{"role": "user", "content": "x"}], TOOLS).stop_reason == stop


def test_transient_errors_and_malformed_calls_are_retried():
    a = adapter([errors.ServerError(503, {"error": {"message": "overloaded"}}),
                 errors.ClientError(429, {"error": {"message": "rate limited"}}),
                 resp([], finish="MALFORMED_FUNCTION_CALL"),
                 resp([{"text": "ok"}])])
    r = a.complete("S", [{"role": "user", "content": "x"}], TOOLS)
    assert r.text == "ok" and r.attempts == 4


def test_client_errors_end_as_infra_error():
    a = adapter([errors.ClientError(400, {"error": {"message": "bad request"}})])
    with pytest.raises(InfraError, match="400"):
        a.complete("S", [{"role": "user", "content": "x"}], TOOLS)


def test_gives_up_after_max_attempts():
    a = ga.GoogleAdapter(CFG, client=FakeClient([errors.ServerError(500, {})] * 3), max_attempts=3)
    with pytest.raises(InfraError, match="gave up after 3"):
        a.complete("S", [{"role": "user", "content": "x"}], TOOLS)


def test_configured_and_constructible(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    cfg = load_model("gemini-flagship")
    a = make_adapter(cfg)
    assert isinstance(a, ga.GoogleAdapter) and a.params()["thinking_config"]["thinking_level"] == "high"
