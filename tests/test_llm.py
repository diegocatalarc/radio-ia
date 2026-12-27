import json

import httpx
import pytest

from radio.llm import AnthropicLlm, DeepSeekLlm, LlmError, LlmReply, OpenRouterLlm, llm_from_config
from radio.config import Config

KEY = "sk-or-SECRET123"


def make(handler, sleeps=None):
    seen = []

    def wrapped(req):
        seen.append(req)
        return handler(req)
    llm = OpenRouterLlm(KEY, client=httpx.Client(transport=httpx.MockTransport(wrapped)),
                        sleep=(sleeps.append if sleeps is not None else (lambda s: None)))
    return llm, seen


def ok(content="Hola", finish="stop"):
    body = {"choices": [{"finish_reason": finish, "message": {"role": "assistant", "content": content}}]}
    return lambda req: httpx.Response(200, json=body)


def test_request_shape():
    llm, seen = make(ok())
    reply = llm.complete("Dime algo", model="anthropic/claude-sonnet-5.5", max_tokens=123)
    assert reply == LlmReply(text="Hola", stop="end")
    req = seen[0]
    assert req.method == "POST"
    assert str(req.url) == "https://openrouter.ai/api/v1/chat/completions"
    assert req.headers["authorization"] == f"Bearer {KEY}"
    assert json.loads(req.content) == {
        "model": "anthropic/claude-sonnet-5.5",
        "messages": [{"role": "user", "content": "Dime algo"}], "max_tokens": 123}


def test_default_timeout_is_180():
    assert OpenRouterLlm(KEY).client.timeout.read == 180.0


@pytest.mark.parametrize("finish,stop", [("stop", "end"), ("length", "max_tokens"),
                                         ("content_filter", "refusal"), ("tool_calls", "other"),
                                         (None, "other")])
def test_finish_reason_mapping(finish, stop):
    llm, _ = make(ok(finish=finish))
    assert llm.complete("p", model="m", max_tokens=1).stop == stop


def test_null_content_gives_empty_text():
    llm, _ = make(ok(content=None))
    assert llm.complete("p", model="m", max_tokens=1).text == ""


def test_list_content_parts_joined():
    parts = [{"type": "text", "text": "Hola "}, {"type": "image"}, {"type": "text", "text": "mundo"}]
    llm, _ = make(ok(content=parts))
    assert llm.complete("p", model="m", max_tokens=1).text == "Hola mundo"


def test_missing_choices_or_message_is_empty_reply():
    llm, _ = make(lambda r: httpx.Response(200, json={"choices": [{"finish_reason": "stop"}]}))
    assert llm.complete("p", model="m", max_tokens=1) == LlmReply(text="", stop="end")
    llm, _ = make(lambda r: httpx.Response(200, json={"choices": []}))
    assert llm.complete("p", model="m", max_tokens=1).text == ""


def test_error_body_with_http_200():
    llm, _ = make(lambda r: httpx.Response(200, json={"error": {"code": 429, "message": "rate limited"}}))
    with pytest.raises(LlmError, match="rate limited") as ei:
        llm.complete("p", model="m", max_tokens=1)
    assert KEY not in str(ei.value)


def test_non_2xx_raises_without_key():
    llm, _ = make(lambda r: httpx.Response(401, json={"error": {"message": "bad key"}},
                                           headers={"x-echo": KEY}))
    with pytest.raises(LlmError, match="401") as ei:
        llm.complete("p", model="m", max_tokens=1)
    assert KEY not in str(ei.value) and KEY not in repr(ei.value)


def test_non_json_body_raises_without_key():
    llm, _ = make(lambda r: httpx.Response(200, text="<html>" + KEY))
    with pytest.raises(LlmError) as ei:
        llm.complete("p", model="m", max_tokens=1)
    assert KEY not in str(ei.value)


def test_error_message_that_echoes_key_is_redacted():
    llm, _ = make(lambda r: httpx.Response(401, json={"error": {"message": f"invalid {KEY}"}}))
    with pytest.raises(LlmError) as ei:
        llm.complete("p", model="m", max_tokens=1)
    assert KEY not in str(ei.value)


def test_transport_error_wrapped_without_key():
    def boom(req):
        raise httpx.ConnectError("down " + KEY)
    llm, _ = make(boom)
    with pytest.raises(LlmError) as ei:
        llm.complete("p", model="m", max_tokens=1)
    assert KEY not in str(ei.value)


def test_anthropic_adapter_maps_sdk_shape():
    from types import SimpleNamespace as NS
    calls = []

    def create(**kw):
        calls.append(kw)
        return NS(content=[NS(type="thinking"), NS(text="Hola")], stop_reason="max_tokens")
    llm = AnthropicLlm(NS(messages=NS(create=create)))
    r = llm.complete("p", model="m", max_tokens=9)
    assert r == LlmReply(text="Hola", stop="max_tokens")
    assert calls[0] == {"model": "m", "max_tokens": 9, "messages": [{"role": "user", "content": "p"}]}
    for sdk, ours in [("end_turn", "end"), ("refusal", "refusal"), ("tool_use", "other")]:
        llm = AnthropicLlm(NS(messages=NS(create=lambda **kw: NS(content=[], stop_reason=sdk))))
        assert llm.complete("p", model="m", max_tokens=1) == LlmReply(text="", stop=ours)


def test_llm_from_config_requires_key_and_rejects_unknown(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    with pytest.raises(ValueError, match="OPENROUTER_API_KEY"):
        llm_from_config(Config(llm_provider="openrouter"))
    monkeypatch.setenv("OPENROUTER_API_KEY", KEY)
    assert isinstance(llm_from_config(Config(llm_provider="openrouter")), OpenRouterLlm)
    with pytest.raises(ValueError, match="foo"):
        llm_from_config(Config(llm_provider="foo"))


def test_finish_reason_error_raises_even_with_partial_text():
    llm, _ = make(ok(content="texto parcial", finish="error"))
    with pytest.raises(LlmError, match="error") as ei:
        llm.complete("p", model="m", max_tokens=1)
    assert "parcial" not in str(ei.value) and KEY not in str(ei.value)


def test_retries_503_then_succeeds():
    n = []

    def h(req):
        n.append(1)
        return httpx.Response(503, text="busy") if len(n) == 1 else ok()(req)
    sleeps = []
    llm, seen = make(h, sleeps)
    assert llm.complete("p", model="m", max_tokens=1).text == "Hola"
    assert len(seen) == 2 and sleeps == [0.5]


def test_gives_up_after_three_attempts_keeps_redaction():
    sleeps = []
    llm, seen = make(lambda r: httpx.Response(429, json={"error": {"message": f"slow {KEY}"}}), sleeps)
    with pytest.raises(LlmError, match="429") as ei:
        llm.complete("p", model="m", max_tokens=1)
    assert len(seen) == 3 and sleeps == [0.5, 2.0] and KEY not in str(ei.value)


def test_no_retry_on_401():
    llm, seen = make(lambda r: httpx.Response(401, json={"error": {"message": "bad"}}))
    with pytest.raises(LlmError, match="401"):
        llm.complete("p", model="m", max_tokens=1)
    assert len(seen) == 1


def test_retries_transport_error_then_gives_up_without_leak():
    def boom(req):
        raise httpx.ConnectError("down " + KEY)
    llm, seen = make(boom)
    with pytest.raises(LlmError) as ei:
        llm.complete("p", model="m", max_tokens=1)
    assert len(seen) == 3 and KEY not in str(ei.value)


def make_deepseek(handler):
    seen = []

    def wrapped(req):
        seen.append(req)
        return handler(req)
    llm = DeepSeekLlm(KEY, client=httpx.Client(transport=httpx.MockTransport(wrapped)),
                      sleep=lambda s: None)
    return llm, seen


def test_deepseek_request_shape_disables_thinking():
    llm, seen = make_deepseek(ok())
    assert llm.complete("Dime algo", model="deepseek-v4-pro", max_tokens=99) == LlmReply("Hola", "end")
    req = seen[0]
    assert str(req.url) == "https://api.deepseek.com/chat/completions"
    assert req.headers["authorization"] == f"Bearer {KEY}"
    assert json.loads(req.content) == {
        "model": "deepseek-v4-pro", "messages": [{"role": "user", "content": "Dime algo"}],
        "max_tokens": 99, "thinking": {"type": "disabled"}}


def test_openrouter_request_does_not_send_thinking():
    llm, seen = make(ok())
    llm.complete("p", model="m", max_tokens=1)
    assert "thinking" not in json.loads(seen[0].content)


@pytest.mark.parametrize("model,off", [("deepseek/deepseek-v4-pro-0813", True),
                                       ("~deepseek/deepseek-flash-latest", True),
                                       ("anthropic/claude-sonnet-5.5", False)])
def test_openrouter_disables_reasoning_only_for_deepseek(model, off):
    llm, seen = make(ok())
    llm.complete("p", model=model, max_tokens=1)
    assert json.loads(seen[0].content).get("reasoning") == ({"effort": "none"} if off else None)


@pytest.mark.parametrize("finish", ["insufficient_system_resource", "aborted"])
def test_deepseek_interrupted_generation_raises(finish):
    llm, _ = make_deepseek(ok(content="texto parcial", finish=finish))
    with pytest.raises(LlmError, match=finish) as ei:
        llm.complete("p", model="m", max_tokens=1)
    assert "DeepSeek" in str(ei.value) and "parcial" not in str(ei.value)


def test_deepseek_error_names_provider_and_redacts_key():
    llm, _ = make_deepseek(lambda req: httpx.Response(401, json={"error": {"message": f"bad {KEY}"}}))
    with pytest.raises(LlmError) as ei:
        llm.complete("p", model="m", max_tokens=1)
    assert "DeepSeek" in str(ei.value) and "401" in str(ei.value) and KEY not in str(ei.value)


def test_llm_from_config_deepseek_requires_its_own_key(monkeypatch):
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    with pytest.raises(ValueError, match="DEEPSEEK_API_KEY"):
        llm_from_config(Config(llm_provider="deepseek"))
    monkeypatch.setenv("DEEPSEEK_API_KEY", KEY)
    assert isinstance(llm_from_config(Config(llm_provider="deepseek")), DeepSeekLlm)
