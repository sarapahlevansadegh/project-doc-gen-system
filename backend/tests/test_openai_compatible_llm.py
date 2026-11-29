from types import SimpleNamespace

import pytest
from services.openai_compatible_llm import OpenAICompatibleLLM, endpoint_from_env


class FakeClient:
    def __init__(self, content):
        self.calls = []
        msg = SimpleNamespace(content=content)
        self._response = SimpleNamespace(choices=[SimpleNamespace(message=msg, finish_reason="stop")])
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        return self._response


def test_generate_sends_the_expected_request():
    fake = FakeClient("[]")
    llm = OpenAICompatibleLLM("http://x/v1", "k", "m", client=fake)
    assert llm.generate("hello", 123, 0.0) == "[]"
    call = fake.calls[0]
    assert call["model"] == "m" and call["max_tokens"] == 123
    assert call["messages"] == [{"role": "user", "content": "hello"}]


def test_empty_reply_is_an_error_not_silence():
    llm = OpenAICompatibleLLM("http://x/v1", "k", "m", client=FakeClient(None))
    with pytest.raises(RuntimeError, match="finish_reason=stop"):
        llm.generate("hello")


def test_min_interval_spaces_calls(monkeypatch):
    sleeps = []
    monkeypatch.setattr("services.openai_compatible_llm.time.sleep", sleeps.append)
    llm = OpenAICompatibleLLM("http://x/v1", "k", "m", min_interval=5.0, client=FakeClient("[]"))
    llm.generate("a")
    llm.generate("b")
    assert len(sleeps) == 1 and 0 < sleeps[0] <= 5.0


def test_endpoint_from_explicit_srs_variables():
    env = {"DOCGEN_SRS_BASE_URL": "http://x/v1", "DOCGEN_SRS_API_KEY": "k", "DOCGEN_SRS_MODEL": "m"}
    assert endpoint_from_env(env) == {"base_url": "http://x/v1", "api_key": "k", "model": "m"}


def test_endpoint_from_iteracompute_provider():
    env = {"LLM_PROVIDER": "IteraCompute", "ITERACOMPUTE_API_KEY": "k", "ITERACOMPUTE_MODEL": "m"}
    got = endpoint_from_env(env)
    assert got["base_url"] == "https://api.iteracompute.com/v1" and got["model"] == "m"
    env["DOCGEN_ITERACOMPUTE_BASE_URL"] = "http://other/v1"
    assert endpoint_from_env(env)["base_url"] == "http://other/v1"


def test_other_provider_uses_the_project_client_unless_any_provider():
    env = {"DOCGEN_LLM_PROVIDER": "openrouter", "ITERACOMPUTE_API_KEY": "k", "ITERACOMPUTE_MODEL": "m"}
    assert endpoint_from_env(env) is None
    assert endpoint_from_env(env, any_provider=True)["api_key"] == "k"


def test_missing_variables_are_named():
    with pytest.raises(ValueError, match="ITERACOMPUTE_MODEL"):
        endpoint_from_env({"LLM_PROVIDER": "iteracompute", "ITERACOMPUTE_API_KEY": "k"})
